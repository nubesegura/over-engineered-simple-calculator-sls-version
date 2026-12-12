#!/usr/bin/env python3
"""Read-only front checks shared by the deploy and destroy workflows.

Each check fails with a message that names the next step. Nothing is created or changed, and no
message contains an account id, an ARN or a bucket name (values are masked before they are printed).

    python aws/scripts/front_checks.py --env dev|prod [--bucket] [--profile P]

Always: (a) the baseline permissions boundary policy exists ("owner action: account baseline"),
(b) none of the stacks of the old layout (`legacyStacks` of the stack registry) exists in the
account. `--bucket` (deploy): (c) the SAM artifacts bucket named by SSM resolves, belongs to the
verified account and lives in us-east-2 ("owner action: account add-ons"). Every check runs even
after a failure. Exit code 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from iac_common import (
    AWS_ROOT,
    ENVIRONMENTS,
    ClientFactory,
    ScriptError,
    aws_error,
    error_code,
    make_client_factory,
    mask_line,
    print_line,
    read_json_object,
    redact,
    require_environment,
)

BUCKET_REGION = "us-east-2"
ADDONS_ACTION = "owner action: account add-ons"
BASELINE_ACTION = "owner action: account baseline"


class FrontCheckError(Exception):
    """A front check failed; the message names the next step."""


def _registry(aws_root: Path) -> dict[str, object]:
    return read_json_object(aws_root / "cloudformation" / "templates" / "stacks.json", "stack registry")


def _environment_entry(env: str, aws_root: Path) -> dict[str, str]:
    environments = _registry(aws_root).get("environments")
    entry = environments.get(env) if isinstance(environments, dict) else None
    if not isinstance(entry, dict) or not entry.get("region") or not entry.get("parameters"):
        raise FrontCheckError(f"environment '{env}' is not in the stack registry")
    return {str(key): str(value) for key, value in entry.items()}


def boundary_name(env: str, aws_root: Path = AWS_ROOT) -> str:
    """Parameters.PermissionsBoundaryName of the parameter file of the environment."""
    entry = _environment_entry(env, aws_root)
    path = aws_root / "cloudformation" / entry["parameters"]
    try:
        name = read_json_object(path, "parameter file")["Parameters"]["PermissionsBoundaryName"]
    except (ScriptError, KeyError, TypeError) as exc:
        raise FrontCheckError(f"{path.name}: cannot read Parameters.PermissionsBoundaryName") from exc
    if not isinstance(name, str) or not name:
        raise FrontCheckError(f"{path.name}: Parameters.PermissionsBoundaryName must be a non-empty string")
    return name


def check_legacy_layout(env: str, factory: ClientFactory, aws_root: Path = AWS_ROOT) -> None:
    """(b) None of the stacks of the old layout exists in the target account."""
    legacy = _registry(aws_root).get("legacyStacks")
    names = legacy.get(env) if isinstance(legacy, dict) else None
    if not names or not isinstance(names, list):
        raise FrontCheckError(
            f"the stack registry has no legacyStacks list for {env}: the old-layout check "
            "would pass without checking anything"
        )
    client = factory("cloudformation", _environment_entry(env, aws_root)["region"])
    found: list[str] = []
    for name in names:
        try:
            client.describe_stacks(StackName=str(name))
        except ClientError as exc:
            if error_code(exc) == "ValidationError" and "does not exist" in str(exc):
                continue
            raise FrontCheckError(f"cannot check the old layout: {name} ({error_code(exc)})") from exc
        found.append(str(name))
    if found:
        raise FrontCheckError(
            f"old layout found, stop: {', '.join(found)} exists in this account. Destroy the old "
            "stacks (or use a clean account) before running this workflow; nothing was changed"
        )


def check_boundary(factory: ClientFactory, account: str, name: str) -> None:
    """(a) The baseline permissions boundary policy exists (ARN built from the verified account)."""
    arn = f"arn:aws:iam::{account}:policy/{name}"
    try:
        factory("iam", BUCKET_REGION).get_policy(PolicyArn=arn)
    except ClientError as exc:
        if error_code(exc) == "NoSuchEntity":
            raise FrontCheckError(
                f"{BASELINE_ACTION}: the permissions boundary policy {name} does not exist in this account"
            ) from exc
        raise FrontCheckError(f"cannot read the permissions boundary ({error_code(exc)})") from exc


def _bucket_problem(factory: ClientFactory, account: str, bucket: str) -> str | None:
    s3 = factory("s3", BUCKET_REGION)
    try:
        s3.head_bucket(Bucket=bucket, ExpectedBucketOwner=account)
    except (ClientError, BotoCoreError) as exc:
        return f"head-bucket with the expected owner failed ({aws_error(exc)})"
    try:
        location = s3.get_bucket_location(Bucket=bucket).get("LocationConstraint")
    except (ClientError, BotoCoreError) as exc:
        return f"cannot read the bucket Region ({aws_error(exc)})"
    if location != BUCKET_REGION:
        return f"the bucket Region is not {BUCKET_REGION}"
    return None


def check_artifacts_bucket(
    factory: ClientFactory,
    account: str,
    parameter: str,
    on_name: Callable[[str], None] | None = None,
) -> None:
    """(c) The SAM artifacts bucket of the account (the name is never printed).

    `on_name` receives the name as soon as SSM returns it, before any call on the bucket, so a
    caller can mask it first.
    """
    try:
        bucket = str(factory("ssm", BUCKET_REGION).get_parameter(Name=parameter)["Parameter"]["Value"]).strip()
    except (ClientError, BotoCoreError, KeyError) as exc:
        label = aws_error(exc) if isinstance(exc, ClientError | BotoCoreError) else "KeyError"
        raise FrontCheckError(f"{ADDONS_ACTION}: SSM parameter {parameter} cannot be read ({label})") from exc
    if not bucket:
        raise FrontCheckError(f"{ADDONS_ACTION}: SSM parameter {parameter} is empty")
    if on_name:
        on_name(bucket)
    problem = _bucket_problem(factory, account, bucket)
    if problem:
        raise FrontCheckError(f"{ADDONS_ACTION}: {problem}")


def verified_account(factory: ClientFactory) -> str:
    try:
        return str(factory("sts", BUCKET_REGION).get_caller_identity()["Account"])
    except (ClientError, BotoCoreError, KeyError) as exc:
        raise FrontCheckError(f"cannot verify the caller identity ({type(exc).__name__})") from exc


def run_checks(
    env: str,
    factory: ClientFactory,
    *,
    bucket: bool = False,
    aws_root: Path = AWS_ROOT,
    on_bucket_name: Callable[[str], None] | None = None,
) -> tuple[list[str], list[str]]:
    """(passed check names, failure messages); every check runs even after a failure."""
    passed: list[str] = []
    failures: list[str] = []

    def attempt(label: str, check: Callable[[], object]) -> None:
        try:
            check()
        except (FrontCheckError, ScriptError) as exc:
            failures.append(str(exc))
        except (ClientError, BotoCoreError) as exc:
            failures.append(f"{label}: AWS call failed ({aws_error(exc)})")
        else:
            passed.append(label)

    try:
        account = verified_account(factory)
        boundary = boundary_name(env, aws_root)
    except (FrontCheckError, ScriptError) as exc:
        return passed, [str(exc)]
    attempt("permissions boundary", lambda: check_boundary(factory, account, boundary))
    attempt("old layout", lambda: check_legacy_layout(env, factory, aws_root))
    if bucket:
        parameter = str(_registry(aws_root)["artifactsBucketParameter"])
        attempt(
            "artifacts bucket",
            lambda: check_artifacts_bucket(factory, account, parameter, on_bucket_name),
        )
    return passed, failures


def main(
    argv: Sequence[str] | None = None,
    factory: ClientFactory | None = None,
    aws_root: Path = AWS_ROOT,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--env", required=True, choices=ENVIRONMENTS)
    parser.add_argument("--bucket", action="store_true", help="also check the SAM artifacts bucket")
    parser.add_argument("--profile")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        require_environment(args.env)
        passed, failures = run_checks(
            args.env,
            factory or make_client_factory(args.profile),
            bucket=args.bucket,
            aws_root=aws_root,
            on_bucket_name=lambda name: print_line(mask_line(name)),
        )
    except (ScriptError, KeyError) as exc:
        print(f"::error::{redact(str(exc))}", file=sys.stderr)
        return 1
    for label in passed:
        print(f"front check {label}: ok")
    for message in failures:
        print(f"::error::{redact(message)}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Read-only front checks of the Terraform state bucket (owned by the account baseline, never created here).

    python aws/scripts/tf_state_checks.py check-state-bucket --env dev|prod [--profile P]

The bucket name comes from SSM `/addons/org/tfstate/bucket-name` in the stack Region and is masked
(`::add-mask::`) before any call on the bucket. Checks: head-bucket, Region, versioning `Enabled`,
default encryption present, the four Block Public Access flags, a bucket policy statement that denies
`aws:SecureTransport = false`, and `list-objects-v2` on the repository state prefix (read and list).
Every check runs even after a failure. Any failure, including access denied or throttling after the
SDK retries, ends with exit code 1 and "owner action: account baseline". In prod each setting is also
reported by name for the prod preflight. Write and lock are not claimed proven: the first Terraform
`plan` proves them, and `map_state_error` names that failure. No message holds a bucket name or an id.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from iac_common import (
    ENVIRONMENTS,
    ClientFactory,
    ScriptError,
    aws_error,
    error_code,
    make_client_factory,
    mask_line,
    print_line,
    redact,
    require_environment,
)

STATE_REGION = "us-east-2"
BUCKET_PARAMETER = "/addons/org/tfstate/bucket-name"
# Same value as the key prefix of the generated backend in environments/root.hcl.
REPOSITORY = "over-engineered-simple-calculator-sls-version"
BASELINE_ACTION = "owner action: account baseline"
LOCK_DENIED_ACTION = "owner action: account baseline (state write or lock denied)"
PUBLIC_ACCESS_FLAGS = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
THROTTLE_CODES = frozenset({"Throttling", "ThrottlingException", "SlowDown", "RequestLimitExceeded", "TooManyRequests"})
_LOCK_OR_STATE_MARKERS = (
    "error acquiring the state lock",
    "error releasing the state lock",
    "failed to save state",
    "failed to load state",
    "error saving state",
    "error loading state",
    "state lock",
    ".tflock",
)
_DENIED_MARKERS = ("accessdenied", "access denied", "forbidden", "403")


class StateCheckError(Exception):
    """A state front check failed; the message names the next step and holds no value."""


def state_prefix(env: str) -> str:
    """The key prefix of the state of one environment (see root.hcl)."""
    require_environment(env)
    return f"{REPOSITORY}/{env}/"


def map_state_error(output: str) -> str | None:
    """The owner action for a lock or state access error printed by Terraform, or None for another error."""
    text = output.lower()
    if any(marker in text for marker in _LOCK_OR_STATE_MARKERS) and any(marker in text for marker in _DENIED_MARKERS):
        return LOCK_DENIED_ACTION
    return None


def _failure(label: str, exc: ClientError | BotoCoreError) -> StateCheckError:
    code = aws_error(exc)
    if isinstance(exc, ClientError) and error_code(exc) in THROTTLE_CODES:
        return StateCheckError(f"{BASELINE_ACTION}: {label} was throttled after the SDK retries ({code})")
    return StateCheckError(f"{BASELINE_ACTION}: {label} failed ({code})")


def read_bucket_name(factory: ClientFactory, on_name: Callable[[str], None]) -> str:
    """The state bucket name from SSM; `on_name` gets it first so the caller can mask it."""
    try:
        value = str(factory("ssm", STATE_REGION).get_parameter(Name=BUCKET_PARAMETER)["Parameter"]["Value"]).strip()
    except (ClientError, BotoCoreError, KeyError) as exc:
        label = aws_error(exc) if isinstance(exc, ClientError | BotoCoreError) else "KeyError"
        raise StateCheckError(f"{BASELINE_ACTION}: SSM parameter {BUCKET_PARAMETER} cannot be read ({label})") from exc
    if not value:
        raise StateCheckError(f"{BASELINE_ACTION}: SSM parameter {BUCKET_PARAMETER} is empty")
    on_name(value)
    return value


def _guarded(label: str, call: Callable[[], Any], missing_codes: frozenset[str] = frozenset()) -> Any:
    try:
        return call()
    except ClientError as exc:
        if error_code(exc) in missing_codes:
            raise StateCheckError(f"{BASELINE_ACTION}: {label} is not configured") from exc
        raise _failure(label, exc) from exc
    except BotoCoreError as exc:
        raise _failure(label, exc) from exc


def _check_head(s3: Any, bucket: str) -> None:
    _guarded("head-bucket", lambda: s3.head_bucket(Bucket=bucket))


def _check_region(s3: Any, bucket: str) -> None:
    location = _guarded("bucket Region", lambda: s3.get_bucket_location(Bucket=bucket)).get("LocationConstraint")
    if location != STATE_REGION:
        raise StateCheckError(f"{BASELINE_ACTION}: the bucket Region is not {STATE_REGION}")


def _check_versioning(s3: Any, bucket: str) -> None:
    status = _guarded("versioning", lambda: s3.get_bucket_versioning(Bucket=bucket)).get("Status")
    if status != "Enabled":
        raise StateCheckError(f"{BASELINE_ACTION}: versioning is not Enabled")


def _check_encryption(s3: Any, bucket: str) -> None:
    config = _guarded(
        "default encryption",
        lambda: s3.get_bucket_encryption(Bucket=bucket),
        frozenset({"ServerSideEncryptionConfigurationNotFoundError"}),
    )
    if not config.get("ServerSideEncryptionConfiguration", {}).get("Rules"):
        raise StateCheckError(f"{BASELINE_ACTION}: default encryption is not configured")


def _check_public_access(s3: Any, bucket: str) -> None:
    config = _guarded(
        "Block Public Access",
        lambda: s3.get_public_access_block(Bucket=bucket),
        frozenset({"NoSuchPublicAccessBlockConfiguration"}),
    ).get("PublicAccessBlockConfiguration", {})
    off = [flag for flag in PUBLIC_ACCESS_FLAGS if config.get(flag) is not True]
    if off:
        raise StateCheckError(f"{BASELINE_ACTION}: Block Public Access flags not enabled: {', '.join(off)}")


def _denies_insecure_transport(statement: object) -> bool:
    if not isinstance(statement, dict) or statement.get("Effect") != "Deny":
        return False
    condition = statement.get("Condition")
    flags = condition.get("Bool") if isinstance(condition, dict) else None
    value = flags.get("aws:SecureTransport") if isinstance(flags, dict) else None
    return str(value).lower() == "false"


def _check_tls_policy(s3: Any, bucket: str) -> None:
    document = _guarded(
        "bucket policy",
        lambda: s3.get_bucket_policy(Bucket=bucket),
        frozenset({"NoSuchBucketPolicy"}),
    ).get("Policy")
    try:
        policy = json.loads(document) if isinstance(document, str) else document
    except ValueError:
        policy = None
    statements = policy.get("Statement", []) if isinstance(policy, dict) else []
    if isinstance(statements, dict):
        statements = [statements]
    if not any(_denies_insecure_transport(statement) for statement in statements):
        raise StateCheckError(f"{BASELINE_ACTION}: no policy statement denies aws:SecureTransport = false")


def _check_list(s3: Any, bucket: str, prefix: str) -> None:
    _guarded("list-objects-v2 on the state prefix", lambda: s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1))


def run_checks(
    env: str,
    factory: ClientFactory,
    on_name: Callable[[str], None],
) -> tuple[list[str], list[str]]:
    """(passed setting names, failure messages); every bucket check runs even after a failure."""
    prefix = state_prefix(env)
    bucket = read_bucket_name(factory, on_name)
    s3 = factory("s3", STATE_REGION)
    checks: list[tuple[str, Callable[[], None]]] = [
        ("head-bucket", lambda: _check_head(s3, bucket)),
        ("bucket Region", lambda: _check_region(s3, bucket)),
        ("versioning Enabled", lambda: _check_versioning(s3, bucket)),
        ("default encryption", lambda: _check_encryption(s3, bucket)),
        ("Block Public Access flags", lambda: _check_public_access(s3, bucket)),
        ("TLS-only bucket policy", lambda: _check_tls_policy(s3, bucket)),
        ("read and list on the state prefix", lambda: _check_list(s3, bucket, prefix)),
    ]
    passed: list[str] = []
    failures: list[str] = []
    for label, check in checks:
        try:
            check()
        except StateCheckError as exc:
            failures.append(str(exc))
        else:
            passed.append(label)
    return passed, failures


def main(argv: Sequence[str] | None = None, factory: ClientFactory | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-state-bucket", help="read-only checks of the state bucket")
    check.add_argument("--env", required=True, choices=ENVIRONMENTS)
    check.add_argument("--profile")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    hidden: list[str] = []

    def on_name(name: str) -> None:
        hidden.append(name)
        print_line(mask_line(name))

    try:
        passed, failures = run_checks(args.env, factory or make_client_factory(args.profile), on_name)
    except (ScriptError, StateCheckError) as exc:
        print(f"::error::{redact(str(exc), tuple(hidden))}", file=sys.stderr)
        return 1
    for message in failures:
        print(f"::error::{redact(message, tuple(hidden))}", file=sys.stderr)
    if failures:
        return 1
    print("front check state bucket: ok")
    if args.env == "prod":
        for label in passed:
            print(f"prod preflight state bucket setting: {label}: ok")
    print("state write and lock: not proven by this check (the first plan of the deploy role proves them)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

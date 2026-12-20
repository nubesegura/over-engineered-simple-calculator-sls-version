#!/usr/bin/env python3
"""Read-only coexistence check: exactly one tool (CloudFormation or Terraform) owns an environment.

    python aws/scripts/tf_coexistence.py check --env dev|prod --tool cloudformation|terraform
        --event push|workflow_dispatch --mode deploy|review-only|destroy [--profile P]

CloudFormation owns an environment while its root stack exists in any status other than
`DELETE_COMPLETE` (not found counts as absent). Terraform owns it while a state object
`<repository>/<env>/**/terraform.tfstate` holds at least one managed resource; lock objects and any
other key are ignored, and an empty or data-only state counts as absent. The other tool present always
fails (`review-only` only prints it). The selected tool absent fails on `push` and on `destroy`
("nothing to destroy"), and passes on `workflow_dispatch`. A read error fails closed with
"owner action: account baseline"; the only fail-open case is a missing state-bucket SSM parameter in
the CloudFormation path (no Terraform state can exist without the bucket). Nothing is written, and no
message holds a bucket name, an id or an ARN.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from cfn_deploy import stack_status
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
)
from tf_state_checks import BASELINE_ACTION, BUCKET_PARAMETER, STATE_REGION, state_prefix

TOOLS = ("cloudformation", "terraform")
EVENTS = ("push", "workflow_dispatch")
MODES = ("deploy", "review-only", "destroy")
STATE_SUFFIX = "/terraform.tfstate"
MAX_LIST_PAGES = 50
MAX_STATE_BYTES = 64 * 1024 * 1024


class CoexistenceError(Exception):
    """The check cannot decide or the environment is not usable by the selected tool."""


def _closed(label: str, exc: Exception) -> CoexistenceError:
    code = aws_error(exc) if isinstance(exc, ClientError | BotoCoreError) else type(exc).__name__
    return CoexistenceError(f"{BASELINE_ACTION}: {label} failed ({code})")


def cloudformation_present(env: str, factory: ClientFactory) -> bool:
    """True while the root stack exists in any status other than DELETE_COMPLETE."""
    entry = read_json_object(AWS_ROOT / "cloudformation" / "templates" / "stacks.json", "stack registry")[
        "environments"
    ][env]
    try:
        status = stack_status(factory("cloudformation", entry["region"]), entry["rootStack"])
    except ScriptError as exc:
        raise CoexistenceError(f"{BASELINE_ACTION}: {exc}") from exc
    return status not in (None, "DELETE_COMPLETE")


def state_bucket(factory: ClientFactory) -> str | None:
    """The state bucket name (masked at once), or None when the SSM parameter does not exist."""
    try:
        value = str(factory("ssm", STATE_REGION).get_parameter(Name=BUCKET_PARAMETER)["Parameter"]["Value"]).strip()
    except ClientError as exc:
        if error_code(exc) == "ParameterNotFound":
            return None
        raise _closed("reading the state bucket parameter", exc) from exc
    except (BotoCoreError, KeyError) as exc:
        raise _closed("reading the state bucket parameter", exc) from exc
    if not value:
        raise CoexistenceError(f"{BASELINE_ACTION}: the state bucket parameter is empty")
    print_line(mask_line(value))
    return value


def _managed_count(s3: Any, bucket: str, key: str, size: int) -> int:
    if size > MAX_STATE_BYTES:
        raise CoexistenceError(f"{BASELINE_ACTION}: a state object is larger than {MAX_STATE_BYTES} bytes")
    try:
        document = json.load(s3.get_object(Bucket=bucket, Key=key)["Body"])
        resources = document["resources"]
        return sum(1 for item in resources if item.get("mode") == "managed")
    except (ClientError, BotoCoreError) as exc:
        raise _closed("reading a state object", exc) from exc
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise _closed("parsing a state object", exc) from exc


def terraform_present(env: str, factory: ClientFactory, bucket: str) -> bool:
    """True when a state object of the environment holds a managed resource."""
    s3 = factory("s3", STATE_REGION)
    prefix = state_prefix(env)
    token: str | None = None
    for _ in range(MAX_LIST_PAGES):
        arguments: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix}
        if token:
            arguments["ContinuationToken"] = token
        try:
            page = s3.list_objects_v2(**arguments)
        except (ClientError, BotoCoreError) as exc:
            raise _closed("listing the state prefix", exc) from exc
        for item in page.get("Contents", []):
            key = str(item.get("Key", ""))
            if key.endswith(STATE_SUFFIX) and _managed_count(s3, bucket, key, int(item.get("Size", 0))) > 0:
                return True
        token = page.get("NextContinuationToken")
        if not page.get("IsTruncated") or not token:
            return False
    raise CoexistenceError(f"{BASELINE_ACTION}: the state prefix has more than {MAX_LIST_PAGES} pages")


def evaluate(env: str, tool: str, event: str, mode: str, factory: ClientFactory) -> list[str]:
    """Information lines when the run may go on; CoexistenceError when it must stop."""
    other = "terraform" if tool == "cloudformation" else "cloudformation"
    bucket = state_bucket(factory)
    if bucket is None and tool == "terraform":
        raise CoexistenceError(f"{BASELINE_ACTION}: the state bucket parameter {BUCKET_PARAMETER} does not exist")
    present = {
        "cloudformation": cloudformation_present(env, factory),
        "terraform": bucket is not None and terraform_present(env, factory, bucket),
    }
    lines = [f"coexistence {env}: {name} {'present' if present[name] else 'absent'}" for name in TOOLS]
    if mode == "review-only":
        return [*lines, "coexistence: review-only applies nothing; the result above is information"]
    if present[other]:
        raise CoexistenceError(
            f"{other} already owns {env}: finish its destroy before using {tool} (next step: owner decision)"
        )
    if not present[tool]:
        if mode == "destroy":
            raise CoexistenceError(f"nothing to destroy: {tool} does not own {env}")
        if event == "push":
            raise CoexistenceError(f"first deploy of {tool} in {env} is manual: start Deploy by hand")
    return lines


def main(argv: Sequence[str] | None = None, factory: ClientFactory | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="read-only coexistence check")
    check.add_argument("--env", required=True, choices=ENVIRONMENTS)
    check.add_argument("--tool", required=True, choices=TOOLS)
    check.add_argument("--event", required=True, choices=EVENTS)
    check.add_argument("--mode", required=True, choices=MODES)
    check.add_argument("--profile")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        lines = evaluate(args.env, args.tool, args.event, args.mode, factory or make_client_factory(args.profile))
    except (ScriptError, CoexistenceError) as exc:
        print(f"::error::{redact(str(exc))}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

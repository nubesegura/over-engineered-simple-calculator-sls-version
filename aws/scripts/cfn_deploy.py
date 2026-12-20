#!/usr/bin/env python3
"""Deploy of the root stack with its nested stacks through one reviewed change set.

`deploy --env <env>` runs, in this order:

1. the front check of the certificate parameter (owner action when it is missing);
2. the assembly of parameters and tags (`cfn_params`), the packaging (`cfn_package`);
3. one root change set (`IncludeNestedStacks`), the integrity check of every nested template, the
   change set guard (`cfn_guard`, closed allow-list) and the execution of the root change set only;
4. the post-deploy steps (prod hardening, outputs, alias and web ACL checks).

`deploy --env dev --review-only` stops after the guard: it deletes the change set (and the empty
`REVIEW_IN_PROGRESS` root a first create leaves), executes nothing and runs no post-deploy step.

`destroy --env dev --mode plan|destroy` lists the root and nested stacks (no write call) or deletes
the root stack and waits for `DELETE_COMPLETE`; prod is refused.

Nothing prints an identifier: the job summary lists the action, logical id, type and replacement
of each change, and the values that hold an id are masked before any line can show them.

Exit codes: 0 done; 1 refused or failed (the message names the cause, never a value).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from botocore.exceptions import BotoCoreError, ClientError

import cfn_guard
import cfn_package
import cfn_params
from iac_common import (
    AWS_ROOT,
    ClientFactory,
    Emit,
    Runner,
    ScriptError,
    aws_error,
    default_runner,
    error_code,
    make_client_factory,
    mask_line,
    print_line,
    read_json_object,
    redact,
    require_environment,
)

CAPABILITIES = ["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM", "CAPABILITY_AUTO_EXPAND"]
OWNER_ACTION_CERTIFICATE = "owner action: apply shared-resources for {env}"
OK_TO_DEPLOY = frozenset({"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE", "IMPORT_COMPLETE"})
EMPTY_CHANGE_SET_REASONS = ("didn't contain changes", "No updates are to be performed")
DESTROY_MODES = ("plan", "destroy")
POLL_SECONDS = 15
MAX_POLLS = 240  # 60 minutes, the timeout of the deploy job
REASON_LIMIT = 300
TEMPLATES_DIR = Path("cloudformation") / "templates"
POLICY_MAP_KEY = "prodStackPolicies"
ROOT_POLICY_KEY = "root"
NESTED_POLICY_STACKS = ("DataStack", "SecurityStack")
STACK_TYPE = "AWS::CloudFormation::Stack"
ALLOW_ALL_POLICY = json.dumps(
    {"Statement": [{"Effect": "Allow", "Action": "Update:*", "Principal": "*", "Resource": "*"}]}
)
HANDED_OUTPUTS = ("ApiBaseUrl", "ApiRegionalDomainName")
# Configuration fields of the function that `live` must carry exactly like `$LATEST`.
ALIAS_FIELDS = (
    "Environment",
    "TracingConfig",
    "Layers",
    "Timeout",
    "Handler",
    "MemorySize",
    "Runtime",
    "Architectures",
    "LoggingConfig",
)
WAF_ASSOCIATED = "WAF associated"
NO_WAF = "no WAF (deviation APIGW-10-PROD-WAF)"

Sleep = Callable[[float], None]
Packager = Callable[..., cfn_package.PackageResult]


class ChangeSetGuard(Protocol):
    """Refuses a root change set that holds a forbidden change, nested stacks included.

    An implementation deletes the change set before it raises `ScriptError` that names the logical
    ids. `make_guard` builds the real one.
    """

    def __call__(self, cfn: Any, *, stack_name: str, change_set_name: str) -> None: ...


class GuardRefusalError(ScriptError):
    """The real guard refused; it has already deleted the change set (and the empty root)."""


@dataclass(frozen=True)
class DeployResult:
    """What the workflow needs: the two outputs and the job summary lines."""

    outputs: dict[str, str] = field(default_factory=dict)
    summary: list[str] = field(default_factory=list)
    executed: bool = False


@dataclass(frozen=True)
class _Target:
    env: str
    stack_name: str
    region: str
    certificate_parameter: str


_aws = aws_error


def _target(env: str, aws_root: Path) -> _Target:
    require_environment(env)
    stacks = read_json_object(aws_root / "cloudformation" / "templates" / "stacks.json", "stack registry")
    entry = stacks.get("environments", {}).get(env) or {}
    if not entry.get("rootStack") or not entry.get("region"):
        raise ScriptError(f"environment '{env}' is not in the stack registry")
    certificate = (stacks.get("certificateParameter") or {}).get(env)
    if not certificate:
        raise ScriptError(f"certificateParameter of {env} is missing in the stack registry")
    return _Target(env, str(entry["rootStack"]), str(entry["region"]), str(certificate))


def check_certificate(factory: ClientFactory, target: _Target) -> None:
    """The certificate of the custom domain must already exist (SSM name only, never read aloud)."""
    name = target.certificate_parameter
    try:
        factory("ssm", target.region).get_parameter(Name=name)
    except ClientError as exc:
        if error_code(exc) == "ParameterNotFound":
            raise ScriptError(OWNER_ACTION_CERTIFICATE.format(env=target.env)) from exc
        raise ScriptError(f"cannot read the certificate parameter: {_aws(exc)}") from exc
    except BotoCoreError as exc:
        raise ScriptError(f"cannot read the certificate parameter: {_aws(exc)}") from exc


def stack_status(cfn: Any, name: str) -> str | None:
    """The status of a stack, or None when it does not exist."""
    try:
        return str(cfn.describe_stacks(StackName=name)["Stacks"][0]["StackStatus"])
    except ClientError as exc:
        if error_code(exc) == "ValidationError" and "does not exist" in str(exc):
            return None
        raise ScriptError(f"cannot read the stack status: {_aws(exc)}") from exc
    except BotoCoreError as exc:
        raise ScriptError(f"cannot read the stack status: {_aws(exc)}") from exc


def wait_stack(cfn: Any, name: str, sleep: Sleep, accepted: frozenset[str]) -> str | None:
    """Poll until the stack leaves *_IN_PROGRESS; return the status, or None when it is gone."""
    for _ in range(MAX_POLLS):
        status = stack_status(cfn, name)
        if status is None or not status.endswith("_IN_PROGRESS"):
            if status is not None and status not in accepted:
                raise ScriptError(f"the stack ended in {status}")
            return status
        sleep(POLL_SECONDS)
    raise ScriptError("timed out waiting for the stack")


def _change_set_name(environ: Mapping[str, str]) -> str:
    run_id = environ.get("GITHUB_RUN_ID", "").strip() or f"local-{uuid.uuid4().hex[:8]}"
    attempt = environ.get("GITHUB_RUN_ATTEMPT", "").strip() or "1"
    return re.sub(r"[^A-Za-z0-9-]", "-", f"deploy-{run_id}-{attempt}")[:128]


def _prepare_stack(cfn: Any, target: _Target, sleep: Sleep, emit: Emit, review_only: bool = False) -> str:
    """The change set type for the current status; dev recovers a failed first create (never in a review)."""
    status = stack_status(cfn, target.stack_name)
    if status is None or status == "REVIEW_IN_PROGRESS":
        return "CREATE"
    if status in OK_TO_DEPLOY:
        return "UPDATE"
    if status == "ROLLBACK_COMPLETE":
        if review_only:
            raise ScriptError(
                f"{target.stack_name} is in ROLLBACK_COMPLETE; a review deletes nothing: run the deploy to recover it"
            )
        if target.env != "dev":
            raise ScriptError(
                f"{target.stack_name} is in ROLLBACK_COMPLETE; next step: the owner reviews the stack events "
                "and deletes it by hand, then runs the deploy again"
            )
        emit(f"{target.stack_name}: ROLLBACK_COMPLETE, deleting it to create it again (dev)")
        try:
            cfn.delete_stack(StackName=target.stack_name)
        except (ClientError, BotoCoreError) as exc:
            raise ScriptError(f"cannot delete the stack: {_aws(exc)}") from exc
        wait_stack(cfn, target.stack_name, sleep, frozenset({"DELETE_COMPLETE"}))
        return "CREATE"
    raise ScriptError(f"{target.stack_name} is in {status}: investigate it (read-only) before deploying again")


def _all_changes(cfn: Any, stack_name: str | None, change_set_name: str) -> tuple[str, str, list[dict[str, Any]]]:
    """Status, reason and every change of a change set (all pages).

    DescribeChangeSet has no IncludeNestedStacks input. The nested changes come from following the
    `ChangeSetId` of each nested stack change; that id is an ARN, so a nested call passes no stack name.
    """
    changes: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        arguments: dict[str, Any] = {"ChangeSetName": change_set_name}
        if stack_name:
            arguments["StackName"] = stack_name
        if token:
            arguments["NextToken"] = token
        page = cfn.describe_change_set(**arguments)
        changes.extend(page.get("Changes", []))
        token = page.get("NextToken")
        if not token:
            return str(page.get("Status", "")), str(page.get("StatusReason", "")), changes


def _wait_change_set(
    cfn: Any, stack_name: str, change_set_name: str, sleep: Sleep, hidden: tuple[str, ...] = ()
) -> str | None:
    """Wait for the change set; None means it holds no changes. `hidden` values never reach the message."""
    for _ in range(MAX_POLLS):
        try:
            status, reason, _ = _all_changes(cfn, stack_name, change_set_name)
        except (ClientError, BotoCoreError) as exc:
            raise ScriptError(f"cannot read the change set: {_aws(exc)}") from exc
        if status == "CREATE_COMPLETE":
            return "ready"
        if status == "FAILED":
            if any(text in reason for text in EMPTY_CHANGE_SET_REASONS):
                return None
            raise ScriptError(f"change set failed: {redact(reason, hidden)[:REASON_LIMIT]}")
        sleep(POLL_SECONDS)
    raise ScriptError("timed out waiting for the change set")


def _describe(change: Mapping[str, Any]) -> str:
    detail = change.get("ResourceChange", {})
    return (
        f"{detail.get('Action', '-')} {detail.get('LogicalResourceId', '-')} {detail.get('ResourceType', '-')}"
        f" replacement={detail.get('Replacement', '-')}"
    )


def change_summary(cfn: Any, stack_name: str, change_set_name: str) -> list[str]:
    """One line per change (action, logical id, type, replacement), nested stacks included."""
    lines: list[str] = []
    _, _, changes = _all_changes(cfn, stack_name, change_set_name)
    for change in changes:
        lines.append(_describe(change))
        detail = change.get("ResourceChange", {})
        if detail.get("ChangeSetId"):
            _, _, nested = _all_changes(cfn, None, str(detail["ChangeSetId"]))
            lines.extend(f"{detail.get('LogicalResourceId')}: {_describe(item)}" for item in nested)
    return lines


def _discard(cfn: Any, stack_name: str, change_set_name: str, kind: str) -> None:
    """Delete the change set and, after a first create, the empty stack it leaves behind."""
    try:
        cfn.delete_change_set(StackName=stack_name, ChangeSetName=change_set_name)
        if kind == "CREATE" and stack_status(cfn, stack_name) == "REVIEW_IN_PROGRESS":
            cfn.delete_stack(StackName=stack_name)
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot delete the change set: {_aws(exc)}") from exc


def _delete_review_shell(cfn: Any, stack_name: str) -> None:
    """Delete the stack only when it is the empty REVIEW_IN_PROGRESS shell a first create leaves."""
    try:
        if stack_status(cfn, stack_name) == "REVIEW_IN_PROGRESS":
            cfn.delete_stack(StackName=stack_name)
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot delete the empty stack: {_aws(exc)}") from exc


def make_guard(sleep: Sleep = time.sleep) -> ChangeSetGuard:
    """The change set guard of `cfn_guard`, as a `ChangeSetGuard`; a refusal also removes the empty root."""

    def guard(cfn: Any, *, stack_name: str, change_set_name: str) -> None:
        try:
            cfn_guard.check_root_change_set(cfn, stack_name, change_set_name, sleep)
        except cfn_guard.GuardRefusedError as exc:
            _delete_review_shell(cfn, stack_name)
            raise GuardRefusalError(
                f"the change set guard refused {stack_name} and the change set was deleted: "
                + "; ".join(redact(violation) for violation in exc.violations)
            ) from exc

    return guard


def _discard_quietly(cfn: Any, stack_name: str, change_set_name: str, kind: str) -> None:
    """Best-effort cleanup of a review that failed; the original error is the one to report."""
    try:
        _discard(cfn, stack_name, change_set_name, kind)
    except ScriptError as exc:
        print(f"cleanup after the refusal failed: {exc}", file=sys.stderr)


def _read_back(cfn: Any, stack_name: str) -> dict[str, Any]:
    stack: dict[str, Any] = cfn.describe_stacks(StackName=stack_name)["Stacks"][0]
    return stack


def _policy_files(aws_root: Path) -> dict[str, str]:
    """Logical id (`root`, `DataStack`, `SecurityStack`) -> policy file name, from the stack registry."""
    registry = read_json_object(aws_root / TEMPLATES_DIR / "stacks.json", "stack registry")
    mapping = registry.get(POLICY_MAP_KEY)
    wanted = (ROOT_POLICY_KEY, *NESTED_POLICY_STACKS)
    if not isinstance(mapping, dict) or any(not isinstance(mapping.get(key), str) for key in wanted):
        raise ScriptError(f"the stack registry lacks {POLICY_MAP_KEY} for: {', '.join(wanted)}")
    return {key: str(mapping[key]) for key in wanted}


def _read_policy(aws_root: Path, file_name: str) -> str:
    try:
        return (aws_root / TEMPLATES_DIR / file_name).read_text(encoding="utf-8")
    except OSError as exc:
        raise ScriptError(f"cannot read the stack policy file: {type(exc).__name__}") from exc


def _same_json(left: str, right: str, label: str) -> bool:
    try:
        return bool(json.loads(left) == json.loads(right))
    except ValueError as exc:
        raise ScriptError(f"the stack policy of {label} is not valid JSON") from exc


def _apply_policy(cfn: Any, stack: str, policy: str, label: str) -> None:
    """SetStackPolicy, then GetStackPolicy and compare; `label` (never the stack id) names the stack."""
    try:
        cfn.set_stack_policy(StackName=stack, StackPolicyBody=policy)
        applied = cfn.get_stack_policy(StackName=stack).get("StackPolicyBody", "")
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot set the stack policy of {label}: {_aws(exc)}") from exc
    if not applied or not _same_json(applied, policy, label):
        raise ScriptError(f"the stack policy of {label} read back differs from the versioned one")


def _nested_stack_ids(cfn: Any, root: str, logical_ids: Sequence[str]) -> dict[str, str]:
    """Physical stack ids of the nested stacks, by logical id; a missing one fails."""
    found: dict[str, str] = {}
    token: str | None = None
    try:
        while True:
            page = cfn.list_stack_resources(StackName=root, **({"NextToken": token} if token else {}))
            for item in page.get("StackResourceSummaries", []):
                if item.get("ResourceType") == STACK_TYPE and item.get("LogicalResourceId") in logical_ids:
                    found[str(item["LogicalResourceId"])] = str(item["PhysicalResourceId"])
            token = page.get("NextToken")
            if not token:
                break
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot list the nested stacks: {_aws(exc)}") from exc
    missing = [logical for logical in logical_ids if logical not in found]
    if missing:
        raise ScriptError(f"nested stack not found in the root stack: {', '.join(missing)}")
    return found


def harden_prod(cfn: Any, target: _Target, aws_root: Path) -> list[str]:
    """Termination protection, root policy and nested policies of the prod stacks, each read back."""
    files = _policy_files(aws_root)
    policy = _read_policy(aws_root, files[ROOT_POLICY_KEY])
    nested = {logical: _read_policy(aws_root, files[logical]) for logical in NESTED_POLICY_STACKS}
    try:
        cfn.update_termination_protection(StackName=target.stack_name, EnableTerminationProtection=True)
        if not _read_back(cfn, target.stack_name).get("EnableTerminationProtection"):
            raise ScriptError("termination protection is not on after it was set")
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot protect the root stack: {_aws(exc)}") from exc
    _apply_policy(cfn, target.stack_name, policy, "the root stack")
    ids = _nested_stack_ids(cfn, target.stack_name, NESTED_POLICY_STACKS)
    for logical in NESTED_POLICY_STACKS:
        _apply_policy(cfn, ids[logical], nested[logical], logical)
    return [
        "termination protection on, stack policy attached",
        "nested stack policies attached (DataStack, SecurityStack)",
    ]


def check_nested_policy(env: str, *, factory: ClientFactory, emit: Emit, aws_root: Path = AWS_ROOT) -> list[str]:
    """Dev rehearsal of the prod nested policies: set them, read them back, restore allow-all.

    The only write is SetStackPolicy on the dev nested stacks; allow-all is restored even when a
    policy is refused or differs, so dev stays destroyable.
    """
    if env != "dev":
        raise ScriptError("the nested policy rehearsal only runs on dev")
    target = _target(env, aws_root)
    files = _policy_files(aws_root)
    policies = {logical: _read_policy(aws_root, files[logical]) for logical in NESTED_POLICY_STACKS}
    cfn = factory("cloudformation", target.region)
    if stack_status(cfn, target.stack_name) is None:
        raise ScriptError(f"{target.stack_name} not found: deploy dev first")
    ids = _nested_stack_ids(cfn, target.stack_name, NESTED_POLICY_STACKS)
    lines: list[str] = []
    failure: ScriptError | None = None
    for logical in NESTED_POLICY_STACKS:
        try:
            _apply_policy(cfn, ids[logical], policies[logical], logical)
            lines.append(f"{logical}: prod policy set and read back")
        except ScriptError as exc:
            failure = failure or exc
    for logical in NESTED_POLICY_STACKS:
        try:
            _apply_policy(cfn, ids[logical], ALLOW_ALL_POLICY, logical)
            lines.append(f"{logical}: allow-all restored")
        except ScriptError as exc:
            failure = failure or exc
    if failure:
        raise failure
    for line in lines:
        emit(line)
    return lines


def read_outputs(cfn: Any, target: _Target, emit: Emit) -> tuple[dict[str, str], str]:
    """The two outputs for the workflow (the regional name masked) and the API id for the checks."""
    try:
        values = {
            str(item["OutputKey"]): str(item["OutputValue"])
            for item in _read_back(cfn, target.stack_name).get("Outputs", [])
        }
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot read the stack outputs: {_aws(exc)}") from exc
    missing = [key for key in (*HANDED_OUTPUTS, "ApiId") if not values.get(key)]
    if missing:
        raise ScriptError(f"the root stack lacks the outputs: {', '.join(missing)}")
    emit(mask_line(values["ApiRegionalDomainName"]))
    emit(mask_line(values["ApiId"]))
    return {key: values[key] for key in HANDED_OUTPUTS}, values["ApiId"]


def _function_names(cfn: Any, target: _Target) -> dict[str, str]:
    """Logical id -> function name of the application stack."""
    try:
        app = cfn.describe_stack_resource(StackName=target.stack_name, LogicalResourceId="AppStack")
        app_stack = str(app["StackResourceDetail"]["PhysicalResourceId"])
        names: dict[str, str] = {}
        token: str | None = None
        while True:
            page = cfn.list_stack_resources(StackName=app_stack, **({"NextToken": token} if token else {}))
            for item in page.get("StackResourceSummaries", []):
                if item.get("ResourceType") == "AWS::Lambda::Function":
                    names[str(item["LogicalResourceId"])] = str(item["PhysicalResourceId"])
            token = page.get("NextToken")
            if not token:
                return names
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot list the functions: {_aws(exc)}") from exc


def check_aliases(cfn: Any, lambda_client: Any, target: _Target) -> list[str]:
    """`live` must equal `$LATEST` on every field of ALIAS_FIELDS; the error names function and field."""
    return compare_aliases(lambda_client, _function_names(cfn, target))


def compare_aliases(lambda_client: Any, functions: Mapping[str, str]) -> list[str]:
    """Logical id -> function name; the same check serves the CloudFormation and the Terraform paths."""
    if not functions:
        raise ScriptError("no function found in the application stack")
    differences: list[str] = []
    for logical_id, name in functions.items():
        try:
            live = lambda_client.get_function_configuration(FunctionName=name, Qualifier="live")
            latest = lambda_client.get_function_configuration(FunctionName=name)
        except (ClientError, BotoCoreError) as exc:
            raise ScriptError(f"cannot read the configuration of {logical_id}: {_aws(exc)}") from exc
        differences.extend(
            f"{logical_id}.{field_name}"
            for field_name in ALIAS_FIELDS
            if live.get(field_name) != latest.get(field_name)
        )
    if differences:
        raise ScriptError(f"live differs from $LATEST: {', '.join(differences)}")
    return [f"aliases match $LATEST ({len(functions)} functions)"]


def check_web_acl(wafv2: Any, target: _Target, api_id: str, expected: str) -> list[str]:
    """The prod stage must carry exactly the expected web ACL, or none when none is expected."""
    # root.yaml passes EnvironmentType as the StageName of the application stack, so the stage is named like the env.
    stage_arn = f"arn:aws:apigateway:{target.region}::/restapis/{api_id}/stages/{target.env}"
    try:
        attached = str(wafv2.get_web_acl_for_resource(ResourceArn=stage_arn).get("WebACL", {}).get("ARN", ""))
    except ClientError as exc:
        if error_code(exc) != "WAFNonexistentItemException":
            raise ScriptError(f"cannot read the web ACL of the stage: {_aws(exc)}") from exc
        attached = ""
    except BotoCoreError as exc:
        raise ScriptError(f"cannot read the web ACL of the stage: {_aws(exc)}") from exc
    if expected and not attached:
        raise ScriptError("the stage has no web ACL but WebAclArn is set")
    if expected and attached != expected:
        raise ScriptError("the web ACL of the stage differs from WebAclArn")
    if not expected and attached:
        raise ScriptError("unexpected web ACL on the stage while WebAclArn is empty")
    return [WAF_ASSOCIATED if expected else NO_WAF]


def _post_deploy(
    target: _Target,
    *,
    cfn: Any,
    factory: ClientFactory,
    web_acl: str,
    emit: Emit,
    aws_root: Path,
) -> tuple[dict[str, str], list[str]]:
    lines: list[str] = []
    if target.env == "prod":
        lines += harden_prod(cfn, target, aws_root)
    outputs, api_id = read_outputs(cfn, target, emit)
    lines += check_aliases(cfn, factory("lambda", target.region), target)
    if target.env == "prod":
        lines += check_web_acl(factory("wafv2", target.region), target, api_id, web_acl)
    for line in lines:
        emit(line)
    return outputs, lines


def _review_and_execute(
    cfn: Any,
    target: _Target,
    name: str,
    kind: str,
    *,
    packaged_template: Path,
    s3: Any,
    guard: ChangeSetGuard,
    sleep: Sleep,
    emit: Emit,
    summary: list[str],
    review_only: bool = False,
    bucket: str = "",
) -> bool:
    """Wait for the change set, check it and execute it; False when nothing was executed.

    A review stops after the guard: the change set (and an empty first-create root) is deleted.
    """
    try:
        ready = _wait_change_set(cfn, target.stack_name, name, sleep, (bucket,) if bucket else ())
        lines = change_summary(cfn, target.stack_name, name) if ready else []
    except (ClientError, BotoCoreError) as exc:
        _discard_quietly(cfn, target.stack_name, name, kind)
        raise ScriptError(f"cannot read the change set: {_aws(exc)}") from exc
    except ScriptError:
        _discard_quietly(cfn, target.stack_name, name, kind)
        raise
    if ready is None:
        _discard(cfn, target.stack_name, name, kind)
        summary.append(f"{target.stack_name}: no changes")
        emit(summary[-1])
        return False
    for line in lines:
        emit(line)
    summary.extend(lines)
    try:
        # The guard waits for every nested change set, so the integrity check reads them only when ready.
        guard(cfn, stack_name=target.stack_name, change_set_name=name)
        cfn_package.verify_nested_integrity(
            cfn,
            s3,
            stack_name=target.stack_name,
            change_set_name=name,
            packaged_template=packaged_template,
            change_set_type=kind,
            bucket=bucket or None,
        )
    except GuardRefusalError:
        raise
    except ScriptError:
        _discard_quietly(cfn, target.stack_name, name, kind)
        raise
    if review_only:
        _discard(cfn, target.stack_name, name, kind)
        summary.append(f"{target.stack_name}: review only, change set deleted, nothing executed")
        emit(summary[-1])
        return False
    try:
        cfn.execute_change_set(StackName=target.stack_name, ChangeSetName=name)
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot execute the change set: {_aws(exc)}") from exc
    wait_stack(cfn, target.stack_name, sleep, frozenset({"CREATE_COMPLETE" if kind == "CREATE" else "UPDATE_COMPLETE"}))
    emit(f"{target.stack_name}: {kind.lower()} complete")
    return True


def deploy(
    env: str,
    *,
    environ: Mapping[str, str],
    factory: ClientFactory,
    runner: Runner,
    emit: Emit,
    sleep: Sleep,
    guard: ChangeSetGuard,
    packager: Packager = cfn_package.package,
    aws_root: Path = AWS_ROOT,
    review_only: bool = False,
) -> DeployResult:
    """Deploy one environment (or only review it); raises ScriptError on any refusal."""
    if review_only and env != "dev":
        raise ScriptError("review-only is only available for dev")
    target = _target(env, aws_root)
    check_certificate(factory, target)
    assembly = cfn_params.assemble(
        env,
        environ=environ,
        factory=factory,
        emit=emit,
        cloudformation_root=aws_root / "cloudformation",
    )
    packaged = packager(env, environ=environ, factory=factory, runner=runner, emit=emit, aws_root=aws_root)
    cfn = factory("cloudformation", target.region)
    kind = _prepare_stack(cfn, target, sleep, emit, review_only)

    name = _change_set_name(environ)
    try:
        cfn.create_change_set(
            StackName=target.stack_name,
            ChangeSetName=name,
            ChangeSetType=kind,
            TemplateBody=packaged.packaged_template.read_text(encoding="utf-8"),
            Parameters=[{"ParameterKey": k, "ParameterValue": v} for k, v in assembly.parameters.items()],
            Tags=[{"Key": k, "Value": v} for k, v in assembly.tags.items()],
            Capabilities=CAPABILITIES,
            IncludeNestedStacks=True,
        )
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot create the change set: {_aws(exc)}") from exc

    summary = list(assembly.summary)
    executed = _review_and_execute(
        cfn,
        target,
        name,
        kind,
        packaged_template=packaged.packaged_template,
        s3=factory("s3", target.region),
        guard=guard,
        sleep=sleep,
        emit=emit,
        summary=summary,
        review_only=review_only,
        bucket=packaged.bucket,
    )
    if review_only:
        return DeployResult(summary=summary)
    outputs, lines = _post_deploy(
        target, cfn=cfn, factory=factory, web_acl=assembly.parameters["WebAclArn"], emit=emit, aws_root=aws_root
    )
    return DeployResult(outputs=outputs, summary=[*summary, *lines], executed=executed)


def destroy(
    env: str,
    mode: str,
    *,
    factory: ClientFactory,
    emit: Emit,
    sleep: Sleep,
    aws_root: Path = AWS_ROOT,
) -> list[str]:
    """List (`plan`) or delete (`destroy`) the root stack of dev; prod is never destroyed here."""
    if env == "prod":
        raise ScriptError("destroy is refused for prod")
    if mode not in DESTROY_MODES:
        raise ScriptError(f"unknown mode '{mode}' (expected one of {', '.join(DESTROY_MODES)})")
    target = _target(env, aws_root)
    cfn = factory("cloudformation", target.region)
    status = stack_status(cfn, target.stack_name)
    if status is None:
        lines = [f"{target.stack_name}: not found, nothing to delete"]
    elif mode == "plan":
        lines = [f"{target.stack_name}: {status}", *_nested_status(cfn, target)]
    else:
        lines = _delete_root(cfn, target, sleep)
    for line in lines:
        emit(line)
    return lines


def _nested_status(cfn: Any, target: _Target) -> list[str]:
    """`<logical id>: <status>` of every nested stack (read-only; the stack ids are never printed)."""
    try:
        resources = cfn.list_stack_resources(StackName=target.stack_name).get("StackResourceSummaries", [])
        return [
            f"{item['LogicalResourceId']}: {stack_status(cfn, str(item['PhysicalResourceId'])) or 'DELETE_COMPLETE'}"
            for item in resources
            if item.get("ResourceType") == "AWS::CloudFormation::Stack"
        ]
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot list the nested stacks: {_aws(exc)}") from exc


def _delete_root(cfn: Any, target: _Target, sleep: Sleep) -> list[str]:
    try:
        cfn.delete_stack(StackName=target.stack_name)
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot delete the stack: {_aws(exc)}") from exc
    wait_stack(cfn, target.stack_name, sleep, frozenset({"DELETE_COMPLETE"}))
    return [f"{target.stack_name}: deleted"]


def _append(path: str | None, lines: Sequence[str]) -> None:
    """Append lines to a workflow file (job summary or step outputs) when the runner provides it."""
    if path:
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{line}\n" for line in lines)


def _output_lines(outputs: Mapping[str, str]) -> list[str]:
    """`key=value` lines for GITHUB_OUTPUT; a value with a line break could inject another output."""
    for key, value in outputs.items():
        if "\n" in value or "\r" in value:
            raise ScriptError(f"the output {key} holds a line break")
    return [f"{key}={value}" for key, value in outputs.items()]


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Runner = default_runner,
    factory: ClientFactory | None = None,
    guard: ChangeSetGuard | None = None,
    packager: Packager = cfn_package.package,
    sleep: Sleep = time.sleep,
    aws_root: Path = AWS_ROOT,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    deploy_parser = commands.add_parser("deploy", help="deploy the root stack")
    deploy_parser.add_argument("--env", required=True)
    deploy_parser.add_argument("--review-only", action="store_true", help="create, check and delete the change set")
    destroy_parser = commands.add_parser("destroy", help="list or delete the dev root stack")
    destroy_parser.add_argument("--env", required=True)
    destroy_parser.add_argument("--mode", choices=DESTROY_MODES, required=True)
    rehearsal_parser = commands.add_parser(
        "check-nested-policy", help="dev rehearsal of the prod nested stack policies (restores allow-all)"
    )
    rehearsal_parser.add_argument("--env", required=True)
    args = parser.parse_args(argv)
    environment = os.environ if environ is None else environ
    try:
        if args.command == "check-nested-policy":
            check_nested_policy(args.env, factory=factory or make_client_factory(), emit=print_line, aws_root=aws_root)
            return 0
        if args.command == "destroy":
            destroy(
                args.env,
                args.mode,
                factory=factory or make_client_factory(),
                emit=print_line,
                sleep=sleep,
                aws_root=aws_root,
            )
            return 0
        result = deploy(
            args.env,
            environ=environment,
            factory=factory or make_client_factory(),
            runner=runner,
            emit=print_line,
            sleep=sleep,
            guard=guard or make_guard(sleep),
            packager=packager,
            aws_root=aws_root,
            review_only=args.review_only,
        )
        _append(environment.get("GITHUB_STEP_SUMMARY"), result.summary)
        _append(environment.get("GITHUB_OUTPUT"), _output_lines(result.outputs))
    except ScriptError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        # Safety net: the message and arguments of these errors can hold ARNs, account ids or bucket names.
        print(f"failed: unexpected {type(exc).__name__} in the {args.command} step", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

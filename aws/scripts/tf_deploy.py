#!/usr/bin/env python3
"""Terraform deploy tooling driven through Terragrunt (design section 4.2 and steps 9 and 10).

`deploy --env <env> --mode <deploy|review-only>` plans each unit in dependency order (`plan -out=<unit>.tfplan`
under `$RUNNER_TEMP`, the human plan goes to a file and is never printed), runs the guard on the rendered plan and
only then applies that saved plan; the next unit starts after success. `review-only` plans and guards every unit
and applies nothing (mocks allowed, marked "preview"). `deploy` refuses `TG_ALLOW_MOCKS` and
`TG_PROTECTION_OVERRIDE`. Of the `edge/api` outputs only `ApiBaseUrl` is printed.
`TF_VAR_alert_email` is only inherited from the environment of this process; the script never reads or prints it.

`rehearse --env dev` is the dev rehearsal of the plan guard (criteria 6.6 and 10.5):

1. `terragrunt plan -replace=<history table>` in the `platform/data` unit;
2. `terragrunt plan -destroy -target=<KMS key>` in the `platform/security` unit;
3. each plan is rendered with `terragrunt show -json` and read by the guard (`tf_guard`, plain mode).

It passes only when the guard refuses both plans, and prints `passed:<guard digest 16 hex>:<commit 12 hex>`
(stdout and the job summary). The owner copies that value into the prod variable `PROD_TF_GUARD_REHEARSAL`
only when prod is switched. Nothing is ever applied: this module builds no `apply` command, and the plan files
live in a temporary folder that is removed afterwards. Only `dev` is accepted.

`destroy --env dev --mode <plan|destroy>` (task 5.5) walks the units in the reverse order. Per unit: the inventory of
the managed resources is read from the current state (`show -json` without a plan file, never from the plan that
is being checked), the saved plan `plan -destroy -out=<unit>.destroy.tfplan` is rendered and read by the guard in
destroy mode against that inventory, and in mode `destroy` only then `apply <unit>.destroy.tfplan` runs (never a
fresh `destroy`). The environment must carry `TG_DESTROY=true` (units read placeholder packages for destroy
plans only) and an empty `TF_VAR_alert_email`; mode `plan` applies nothing.

`post-deploy --env <env> [--profile P]` runs after the apply, read-only (design 4.2 step 10):

1. a refresh-only plan of each unit in JSON (`plan -refresh-only -json`): every warning diagnostic fails the job
   (the `check` blocks of the components fail as warnings; no allow-list). The machine-readable
   stream is used because the human output is not a contract and `apply` output is never kept;
2. every function's alias `live` equals `$LATEST` and, in prod, the web ACL state (shared code of `cfn_deploy`);
3. `CodeSha256` of the six functions and of the layer version equals the `object_sha256` of the manifest;
4. SNS subscriptions of the errors topic reduced to protocol and `Confirmed`/`PendingConfirmation` (the endpoint is
   never read); a pending one is a summary warning "confirm the e-mail".

`gate --env <env>` is the Terraform guard gate of the deploy workflow: in every environment the recomputed guard
digest must equal `POLICY_DIGEST`; in prod the variable `PROD_TF_GUARD_REHEARSAL` (`passed:<digest>:<commit>`)
must also carry that digest. The value is never printed.

Exit codes: 0 passed; 1 refused, failed or a plan was not refused by the guard (the message names the cause).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

import cfn_deploy
import tf_guard
import tf_package
from iac_common import (
    AWS_ROOT,
    ClientFactory,
    Emit,
    Runner,
    ScriptError,
    aws_error,
    default_runner,
    make_client_factory,
    print_line,
    read_json_object,
    redact,
    require_environment,
)

TERRAFORM_ROOT = AWS_ROOT / "terraform"
ENVIRONMENTS_ROOT = TERRAFORM_ROOT / "environments"
REHEARSAL_ENV = "dev"
REGION = "us-east-2"
MAX_SUBSCRIPTION_PAGES = 20
GUARD_DIGEST_LENGTH = 16
COMMIT_LENGTH = 12
_COMMIT = re.compile(r"[0-9a-f]{40}")

# Resource addresses inside the root module of each unit (the components have no `module.data.` prefix).
HISTORY_TABLE_ADDRESS = "module.table.aws_dynamodb_table.this"
KMS_KEY_ADDRESS = "module.kms_key.aws_kms_key.this"


@dataclass(frozen=True)
class Unit:
    """A Terragrunt unit: its name and its folder relative to the environment folder."""

    name: str
    path: str


# Dependency order of the five units (task 5.1 deploys in this order and destroys in the reverse order).
SECURITY = Unit("security", f"{REGION}/platform/security")
MESSAGING = Unit("messaging", f"{REGION}/platform/messaging")
DATA = Unit("data", f"{REGION}/platform/data")
FUNCTIONS = Unit("functions", f"{REGION}/services/functions")
API = Unit("api", f"{REGION}/edge/api")
UNIT_ORDER = (SECURITY, MESSAGING, DATA, FUNCTIONS, API)


_EMAIL_WORD = re.compile(r"\S*@\S*")
_STATE_ERROR = re.compile(
    r"state lock|acquiring the state|failed to (?:save|persist|write) state|\.tflock", re.IGNORECASE
)
_STATE_MESSAGE = "owner action: account baseline (state write or lock denied)"
_ERROR_PREFIX = re.compile(r"^\W*Error:\s*")
_TG_ERROR_LOG = re.compile(r"\bERROR\b")
_TG_CAUSE = re.compile(r"^\s*\*\s*(.+)")
_ABSOLUTE_PATH = re.compile(r"(?:/[\w.\-]+){2,}")
# Terraform output name -> name the workflow step output and the smoke test use (same as the CloudFormation path)
OUTPUT_KEYS = {"api_base_url": "ApiBaseUrl", "api_regional_domain_name": "ApiRegionalDomainName"}
FIRST_RUN_LINE = "state write and lock: proven by the deploy role"
REHEARSAL_VARIABLE = "PROD_TF_GUARD_REHEARSAL"
_REHEARSAL_VALUE = re.compile(r"passed:([0-9a-f]{16}):[0-9a-f]{12}")
_REFUSED_VARIABLES = ("TG_ALLOW_MOCKS", "TG_PROTECTION_OVERRIDE")
NEXT_DEPLOY_LINE = (
    "After the destroy, the next dev deploy with either tool is a manual dispatch; "
    "a push stops at the coexistence check."
)


def _clean(text: str) -> str:
    """Redact ARNs, 12-digit numbers and anything that holds an `@`."""
    return _EMAIL_WORD.sub("***", redact(text))


def _error_line(stderr: str) -> str:
    """Only the Terraform (or Terragrunt) error summary line, or the account-baseline message, redacted."""
    if _STATE_ERROR.search(stderr):
        return _STATE_MESSAGE
    for line in stderr.splitlines():
        if _ERROR_PREFIX.match(line):
            return _clean(_ERROR_PREFIX.sub("", line).strip(" │"))[:200]
    lines = stderr.splitlines()
    for index, line in enumerate(lines):
        if _TG_ERROR_LOG.search(line):
            following = [t for t in lines[index + 1 :] if t.strip()]
            inline = re.split(r"error occurred:", line, maxsplit=1)[1].strip() if "error occurred:" in line else ""
            cause = next((m.group(1) for t in following if (m := _TG_CAUSE.match(t))), None)
            text = inline or cause or (following[0].strip() if following else line.strip())
            return _clean(_ABSOLUTE_PATH.sub(lambda m: m.group(0).rsplit("/", 1)[-1], text))[:200]
    return "no error summary available"


class Terragrunt:
    """Builds the Terragrunt commands of one environment and runs them through the injected runner."""

    def __init__(self, env: str, runner: Runner, environments_root: Path = ENVIRONMENTS_ROOT) -> None:
        self._env = env
        self._runner = runner
        self._root = environments_root

    def unit_dir(self, unit: Unit) -> Path:
        return self._root / self._env / unit.path

    def _command(self, unit: Unit, *arguments: str) -> list[str]:
        return ["terragrunt", "--working-dir", str(self.unit_dir(unit)), "--non-interactive", *arguments]

    def _run(self, unit: Unit, what: str, *arguments: str) -> str:
        result = self._runner(self._command(unit, *arguments))
        if result.returncode != 0:
            raise ScriptError(
                f"{what} of the {unit.name} unit failed (exit {result.returncode}): {_error_line(result.stderr)}"
            )
        return result.stdout

    def plan(self, unit: Unit, plan_file: Path, *options: str) -> str:
        """`plan <options> -out=<file>`: writes the saved plan, applies nothing; returns the human plan."""
        return self._run(unit, "the plan", "plan", "-input=false", "-no-color", *options, f"-out={plan_file}")

    def apply(self, unit: Unit, plan_file: Path) -> None:
        """`apply <file>`: applies exactly the saved plan that the guard read; the output is dropped."""
        self._run(unit, "the apply", "apply", "-input=false", "-no-color", str(plan_file))

    def output_json(self, unit: Unit) -> str:
        """`output -json`: all outputs; the caller keeps only the allowed keys."""
        return self._run(unit, "the output read", "output", "-json")

    def refresh_json(self, unit: Unit) -> str:
        """`plan -refresh-only -json`: evaluates the `check` blocks against the real state; nothing is saved."""
        return self._run(
            unit, "the refresh plan", "plan", "-refresh-only", "-json", "-input=false", "-no-color", "-lock=false"
        )

    def state_json(self, unit: Unit) -> str:
        """`show -json` without a plan file: the current state, the source of the destroy inventory."""
        return self._run(unit, "the state read", "show", "-json", "-no-color")

    def show_json(self, unit: Unit, plan_file: Path) -> str:
        """`show -json <file>`: the plan as JSON, for the guard only (never printed)."""
        return self._run(unit, "the plan rendering", "show", "-json", "-no-color", str(plan_file))


def _guard_refusal(
    terragrunt: Terragrunt, unit: Unit, address: str, policy: tf_guard.Policy, options: list[str]
) -> str:
    """Plan the unit with `options`, run the guard on it and return the refusal line naming `address`.

    A plan that the guard allows, or that is refused without naming `address`, raises ScriptError.
    """
    with tempfile.TemporaryDirectory(prefix="tf-rehearsal-") as folder:
        plan_file = Path(folder) / f"{unit.name}.tfplan"
        terragrunt.plan(unit, plan_file, *options)
        rendered = terragrunt.show_json(unit, plan_file)
    try:
        changes = tf_guard.read_plan(io.BytesIO(rendered.encode("utf-8")))
    except tf_guard.GuardRefusedError as exc:
        raise ScriptError(
            f"the {unit.name} plan cannot be read by the guard: {redact('; '.join(exc.violations))}"
        ) from exc
    named = [v for v in tf_guard.check(changes, policy) if address in v]
    if not named:
        raise ScriptError(f"the guard did not refuse the plan of the {unit.name} unit for {address}")
    return named[0]


def guard_digest() -> str:
    """The recomputed digest of the guard policy and code; it must equal `POLICY_DIGEST`."""
    try:
        expected = tf_guard.POLICY_DIGEST_FILE.read_text(encoding="utf-8").strip()
        computed = tf_guard.policy_digest()
    except (OSError, tf_guard.GuardRefusedError) as exc:
        raise ScriptError("the guard digest cannot be computed") from exc
    if computed != expected:
        raise ScriptError("the guard digest differs from POLICY_DIGEST: regenerate it with a guard-change review")
    return computed[:GUARD_DIGEST_LENGTH]


def check_gate(env: str, environ: Mapping[str, str]) -> None:
    """Every environment: the guard digest equals `POLICY_DIGEST`; prod also needs the rehearsal of that digest."""
    digest = guard_digest()
    if env != "prod":
        return
    found = _REHEARSAL_VALUE.fullmatch(environ.get(REHEARSAL_VARIABLE, ""))
    if found is None:
        raise ScriptError(
            f"prod is blocked: set {REHEARSAL_VARIABLE} to the 'passed:<digest>:<commit>' line of the dev rehearsal"
        )
    if found.group(1) != digest:
        raise ScriptError(f"prod is blocked: {REHEARSAL_VARIABLE} was made for another guard version; rehearse again")


def commit_id(environ: Mapping[str, str], runner: Runner) -> str:
    """The commit under rehearsal (12 hex): `GITHUB_SHA` when set, else `git rev-parse HEAD`."""
    value = environ.get("GITHUB_SHA", "").strip().lower()
    if not value:
        result = runner(["git", "rev-parse", "HEAD"])
        value = result.stdout.strip().lower() if result.returncode == 0 else ""
    if not _COMMIT.fullmatch(value):
        raise ScriptError("the commit id cannot be determined")
    return value[:COMMIT_LENGTH]


def rehearse(
    env: str,
    *,
    runner: Runner = default_runner,
    emit: Emit = print_line,
    environ: Mapping[str, str] | None = None,
    environments_root: Path = ENVIRONMENTS_ROOT,
    policy: tf_guard.Policy | None = None,
) -> str:
    """Run the dev rehearsal and return `passed:<digest>:<commit>`; raises ScriptError unless both plans are refused."""
    if env != REHEARSAL_ENV:
        raise ScriptError(f"the guard rehearsal runs in '{REHEARSAL_ENV}' only, not '{env}'")
    settings = os.environ if environ is None else environ
    try:
        policy = policy or tf_guard.load_policy()
    except tf_guard.GuardRefusedError as exc:
        raise ScriptError(f"the guard policy is unusable: {redact('; '.join(exc.violations))}") from exc
    digest = guard_digest()
    commit = commit_id(settings, runner)
    terragrunt = Terragrunt(env, runner, environments_root)
    for unit, address, options in (
        (DATA, HISTORY_TABLE_ADDRESS, [f"-replace={HISTORY_TABLE_ADDRESS}"]),
        (SECURITY, KMS_KEY_ADDRESS, ["-destroy", f"-target={KMS_KEY_ADDRESS}"]),
    ):
        emit(f"REFUSED by the guard: {_guard_refusal(terragrunt, unit, address, policy, options)}")
    result = f"passed:{digest}:{commit}"
    emit(result)
    summary_file = settings.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        _write_summary(Path(summary_file), result)
    return result


def _write_summary(path: Path, result: str) -> None:
    try:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"### Guard rehearsal (dev)\n\n`{result}`\n")
    except OSError as exc:
        raise ScriptError(f"the job summary cannot be written ({type(exc).__name__})") from exc


def _first_run(changes: Sequence[tf_guard.Change]) -> bool:
    """A unit that only creates or reads has no earlier state: the first run of the environment."""
    return all(set(c.actions) <= {"create", "read", "no-op"} for c in changes)


def _api_outputs(raw: str) -> dict[str, str]:
    """Keep only `api_base_url` and `api_regional_domain_name`, renamed for the workflow; nothing else survives."""
    try:
        document = json.loads(raw)
        kept = {name: str(document[key]["value"]) for key, name in OUTPUT_KEYS.items()}
    except (ValueError, KeyError, TypeError) as exc:
        raise ScriptError("the API outputs cannot be read") from exc
    return kept


def deploy(
    env: str,
    mode: str,
    *,
    runner: Runner = default_runner,
    emit: Emit = print_line,
    environ: Mapping[str, str] | None = None,
    environments_root: Path = ENVIRONMENTS_ROOT,
    policy: tf_guard.Policy | None = None,
) -> list[str]:
    """Plan, guard and apply each unit in order; returns the summary lines. `review-only` applies nothing."""
    settings = os.environ if environ is None else environ
    if mode not in ("deploy", "review-only"):
        raise ScriptError(f"unknown mode '{mode}'")
    review = mode == "review-only"
    if review and env != REHEARSAL_ENV:
        raise ScriptError(f"review-only runs in '{REHEARSAL_ENV}' only, not '{env}'")
    refused = [v for v in _REFUSED_VARIABLES if settings.get(v) and (v == "TG_PROTECTION_OVERRIDE" or not review)]
    if refused:
        raise ScriptError(f"{', '.join(refused)} must not be set for this run")
    temp = settings.get("RUNNER_TEMP")
    if not temp:
        raise ScriptError("RUNNER_TEMP is not set: plan files live only there")
    try:
        policy = policy or tf_guard.load_policy()
    except tf_guard.GuardRefusedError as exc:
        raise ScriptError(f"the guard policy is unusable: {_clean('; '.join(exc.violations))}") from exc
    preview = " (preview)" if review and settings.get("TG_ALLOW_MOCKS") else ""
    terragrunt = Terragrunt(env, runner, environments_root)
    lines: list[str] = []
    with tempfile.TemporaryDirectory(prefix="tf-deploy-", dir=temp) as folder:
        for index, unit in enumerate(UNIT_ORDER):
            plan_file = Path(folder) / f"{unit.name}.tfplan"
            human = terragrunt.plan(unit, plan_file)
            (Path(folder) / f"{unit.name}.plan.txt").write_text(human, encoding="utf-8")
            try:
                changes = tf_guard.read_plan(io.BytesIO(terragrunt.show_json(unit, plan_file).encode("utf-8")))
            except tf_guard.GuardRefusedError as exc:
                raise ScriptError(
                    f"the {unit.name} plan cannot be read by the guard: {_clean('; '.join(exc.violations))}"
                ) from exc
            violations = tf_guard.check(changes, policy)
            if violations:
                raise ScriptError(f"the guard refused the {unit.name} plan: {_clean('; '.join(violations))}")
            if index == 0 and not review and _first_run(changes):
                lines.append(FIRST_RUN_LINE)
            if review:
                lines.append(f"{unit.name}: planned and allowed by the guard{preview}")
                continue
            terragrunt.apply(unit, plan_file)
            lines.append(f"{unit.name}: applied")
        if not review:
            outputs = _api_outputs(terragrunt.output_json(API))
            lines.append(f"ApiBaseUrl={_clean(outputs['ApiBaseUrl'])}")
            handover = settings.get("GITHUB_OUTPUT")
            if handover:
                _write_outputs(Path(handover), outputs)
    for line in lines:
        emit(line)
    summary_file = settings.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        _write_lines(Path(summary_file), f"Terraform {mode} ({env})", lines)
    return lines


def _state_resources(module: Mapping[str, Any]) -> list[dict[str, str]]:
    """Managed resources (`type`, `address`) of a state module and, recursively, of its child modules."""
    found = [
        {"type": str(item["type"]), "address": str(item["address"])}
        for item in module.get("resources", [])
        if item.get("mode") == "managed"
    ]
    for child in module.get("child_modules", []):
        found.extend(_state_resources(child))
    return found


def state_inventory(raw: str) -> dict[str, str]:
    """Address -> type of every managed resource in the `show -json` state of a unit (empty state: empty)."""
    try:
        document = json.loads(raw)
        root = (document.get("values") or {}).get("root_module") or {}
        return {item["address"]: item["type"] for item in _state_resources(root)}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ScriptError("the state of a unit cannot be read as an inventory") from exc


def destroy(
    env: str,
    mode: str,
    *,
    runner: Runner = default_runner,
    emit: Emit = print_line,
    environ: Mapping[str, str] | None = None,
    environments_root: Path = ENVIRONMENTS_ROOT,
    policy: tf_guard.Policy | None = None,
) -> list[str]:
    """Per unit in reverse order: saved destroy plan, guard in destroy mode and, in mode `destroy`, its apply."""
    settings = os.environ if environ is None else environ
    if env != REHEARSAL_ENV:
        raise ScriptError(f"only '{REHEARSAL_ENV}' can be destroyed here, not '{env}'")
    if mode not in ("plan", "destroy"):
        raise ScriptError(f"unknown mode '{mode}'")
    refused = [v for v in _REFUSED_VARIABLES if settings.get(v)]
    if refused:
        raise ScriptError(f"{', '.join(refused)} must not be set for this run")
    if settings.get("TG_DESTROY") != "true":
        raise ScriptError("TG_DESTROY must be 'true' for a destroy run")
    if settings.get("TF_VAR_alert_email"):
        raise ScriptError("TF_VAR_alert_email must be empty for a destroy run")
    temp = settings.get("RUNNER_TEMP")
    if not temp:
        raise ScriptError("RUNNER_TEMP is not set: plan files live only there")
    try:
        policy = policy or tf_guard.load_policy()
    except tf_guard.GuardRefusedError as exc:
        raise ScriptError(f"the guard policy is unusable: {_clean('; '.join(exc.violations))}") from exc
    terragrunt = Terragrunt(env, runner, environments_root)
    lines: list[str] = []
    with tempfile.TemporaryDirectory(prefix="tf-destroy-", dir=temp) as folder:
        for unit in reversed(UNIT_ORDER):
            inventory = state_inventory(terragrunt.state_json(unit))
            if not inventory:
                lines.append(f"{unit.name}: nothing in the state")
                continue
            plan_file = Path(folder) / f"{unit.name}.destroy.tfplan"
            human = terragrunt.plan(unit, plan_file, "-destroy")
            (Path(folder) / f"{unit.name}.destroy.plan.txt").write_text(human, encoding="utf-8")
            try:
                changes = tf_guard.read_plan(io.BytesIO(terragrunt.show_json(unit, plan_file).encode("utf-8")))
            except tf_guard.GuardRefusedError as exc:
                raise ScriptError(
                    f"the {unit.name} plan cannot be read by the guard: {_clean('; '.join(exc.violations))}"
                ) from exc
            violations = tf_guard.check(changes, policy, inventory)
            if violations:
                raise ScriptError(f"the guard refused the {unit.name} destroy plan: {_clean('; '.join(violations))}")
            if mode == "plan":
                lines.append(f"{unit.name}: {len(inventory)} resource(s) would be destroyed (allowed by the guard)")
                continue
            terragrunt.apply(unit, plan_file)
            lines.append(f"{unit.name}: destroyed {len(inventory)} resource(s)")
    if mode == "plan":
        lines.append("Nothing was destroyed.")
    lines.append(NEXT_DEPLOY_LINE)
    for line in lines:
        emit(line)
    summary_file = settings.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        _write_lines(Path(summary_file), f"Terraform destroy {mode} ({env})", lines)
    return lines


def _write_outputs(path: Path, outputs: Mapping[str, str]) -> None:
    """`key=value` lines for GITHUB_OUTPUT (the smoke test reads them); a line break could inject another output."""
    if any("\n" in value or "\r" in value for value in outputs.values()):
        raise ScriptError("an API output holds a line break")
    try:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in outputs.items())
    except OSError as exc:
        raise ScriptError("the API outputs cannot be handed over") from exc


def _write_lines(path: Path, title: str, lines: Sequence[str]) -> None:
    try:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"### {title}\n\n" + "".join(f"- {line}\n" for line in lines))
    except OSError as exc:
        raise ScriptError(f"the job summary cannot be written ({type(exc).__name__})") from exc


def failed_checks(stream: str) -> list[str]:
    """Every warning diagnostic of a `plan -json` stream, as redacted `summary: detail` texts (no allow-list)."""
    found: list[str] = []
    for line in stream.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        diagnostic = message.get("diagnostic") if isinstance(message, dict) else None
        if isinstance(diagnostic, dict) and diagnostic.get("severity") == "warning":
            found.append(_clean(f"{diagnostic['summary']}: {diagnostic.get('detail', '')}").strip()[:300])
    return found


def _read_outputs(terragrunt: Terragrunt, unit: Unit, keys: Sequence[str]) -> dict[str, Any]:
    try:
        document = json.loads(terragrunt.output_json(unit))
        return {key: document[key]["value"] for key in keys}
    except (ValueError, KeyError, TypeError) as exc:
        raise ScriptError(f"the {unit.name} outputs cannot be read") from exc


def _manifest(env: str, aws_root: Path) -> dict[str, str]:
    """Artifact name -> `object_sha256` of the manifest written by `tf_package.py upload`."""
    document = read_json_object(aws_root / tf_package.OUTPUT_DIR / f"artifacts-{env}.json", "manifest")
    try:
        return {str(name): str(item["object_sha256"]) for name, item in dict(document["artifacts"]).items()}
    except (KeyError, TypeError, ValueError) as exc:
        raise ScriptError("the manifest has no artifact checksums") from exc


def check_code_hashes(
    lambda_client: Any, functions: Mapping[str, str], layer_arn: str, expected: Mapping[str, str]
) -> str:
    """CodeSha256 of each function (alias `live`) and of the layer version must equal the manifest."""
    differences: list[str] = []
    try:
        for name, function_name in functions.items():
            live = lambda_client.get_function_configuration(FunctionName=function_name, Qualifier="live")
            if live.get("CodeSha256") != expected.get(name):
                differences.append(name)
        layer = lambda_client.get_layer_version_by_arn(Arn=layer_arn)
        if layer.get("Content", {}).get("CodeSha256") != expected.get(tf_package.LAYER_NAME):
            differences.append(tf_package.LAYER_NAME)
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot read the deployed code checksums: {aws_error(exc)}") from exc
    if differences:
        raise ScriptError(f"CodeSha256 differs from the manifest: {', '.join(differences)}")
    return f"CodeSha256 equals the manifest ({len(functions)} functions and the layer)"


def check_subscriptions(sns: Any, topic_arn: str) -> list[str]:
    """Protocol and state of each subscription; the endpoint is never read."""
    states: list[tuple[str, str]] = []
    token: str | None = None
    try:
        for _ in range(MAX_SUBSCRIPTION_PAGES):
            page = sns.list_subscriptions_by_topic(TopicArn=topic_arn, **({"NextToken": token} if token else {}))
            states.extend(
                (
                    str(item.get("Protocol")),
                    "PendingConfirmation" if item.get("SubscriptionArn") == "PendingConfirmation" else "Confirmed",
                )
                for item in page.get("Subscriptions", [])
            )
            token = page.get("NextToken")
            if not token:
                break
    except (ClientError, BotoCoreError) as exc:
        raise ScriptError(f"cannot read the subscriptions: {aws_error(exc)}") from exc
    lines = [f"alerts subscription: {protocol} {state}" for protocol, state in states]
    if any(state == "PendingConfirmation" for _, state in states):
        lines.append("warning: confirm the e-mail (the alerts subscription is PendingConfirmation)")
    return lines or ["alerts subscription: none"]


def post_deploy(
    env: str,
    *,
    runner: Runner = default_runner,
    factory: ClientFactory,
    emit: Emit = print_line,
    environ: Mapping[str, str] | None = None,
    environments_root: Path = ENVIRONMENTS_ROOT,
    aws_root: Path = AWS_ROOT,
    web_acl: str = "",
) -> list[str]:
    """Read-only checks after the apply; raises ScriptError on the first failing check."""
    require_environment(env)
    settings = os.environ if environ is None else environ
    terragrunt = Terragrunt(env, runner, environments_root)
    failures = [f"{unit.name}: {text}" for unit in UNIT_ORDER for text in failed_checks(terragrunt.refresh_json(unit))]
    if failures:
        raise ScriptError(f"{len(failures)} check warning(s): {'; '.join(failures)}")
    lines = [f"checks: no failed check block in {len(UNIT_ORDER)} units"]
    lambda_client = factory("lambda", REGION)
    produced = _read_outputs(terragrunt, FUNCTIONS, ("functions", "layer_version_arn"))
    functions = {str(k): str(v["function_name"]) for k, v in dict(produced["functions"]).items()}
    lines += cfn_deploy.compare_aliases(lambda_client, functions)
    lines.append(
        check_code_hashes(lambda_client, functions, str(produced["layer_version_arn"]), _manifest(env, aws_root))
    )
    if env == "prod":
        api = _read_outputs(terragrunt, API, ("api_id",))
        target = cfn_deploy._Target(env, "", REGION, "")
        lines += cfn_deploy.check_web_acl(factory("wafv2", REGION), target, str(api["api_id"]), web_acl)
    topic = _read_outputs(terragrunt, MESSAGING, ("error_topic_arn",))
    lines += check_subscriptions(factory("sns", REGION), str(topic["error_topic_arn"]))
    for line in lines:
        emit(line)
    summary_file = settings.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        _write_lines(Path(summary_file), f"Terraform post-deploy ({env})", lines)
    return lines


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Runner = default_runner,
    emit: Emit = print_line,
    environments_root: Path = ENVIRONMENTS_ROOT,
    factory: ClientFactory | None = None,
    aws_root: Path = AWS_ROOT,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    rehearse_parser = commands.add_parser("rehearse", help="dev rehearsal of the plan guard (never applies)")
    rehearse_parser.add_argument("--env", required=True)
    deploy_parser = commands.add_parser("deploy", help="plan, guard and apply each unit in order")
    deploy_parser.add_argument("--env", required=True)
    deploy_parser.add_argument("--mode", required=True, choices=("deploy", "review-only"))
    destroy_parser = commands.add_parser("destroy", help="saved destroy plan, guard and apply per unit (dev only)")
    destroy_parser.add_argument("--env", required=True)
    destroy_parser.add_argument("--mode", required=True, choices=("plan", "destroy"))
    gate_parser = commands.add_parser("gate", help="guard digest and prod rehearsal gate")
    gate_parser.add_argument("--env", required=True)
    post_parser = commands.add_parser("post-deploy", help="read-only checks after the apply")
    post_parser.add_argument("--env", required=True)
    post_parser.add_argument("--profile")
    args = parser.parse_args(argv)
    try:
        if args.command == "post-deploy":
            post_deploy(
                args.env,
                runner=runner,
                factory=factory or make_client_factory(args.profile),
                emit=emit,
                environ=environ,
                environments_root=environments_root,
                aws_root=aws_root,
            )
        elif args.command == "gate":
            check_gate(args.env, os.environ if environ is None else environ)
            emit(f"guard gate: ok ({args.env})")
        elif args.command == "deploy":
            deploy(args.env, args.mode, runner=runner, emit=emit, environ=environ, environments_root=environments_root)
        elif args.command == "destroy":
            destroy(args.env, args.mode, runner=runner, emit=emit, environ=environ, environments_root=environments_root)
        else:
            rehearse(args.env, runner=runner, emit=emit, environ=environ, environments_root=environments_root)
    except ScriptError as exc:
        emit(f"error: {redact(str(exc))}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

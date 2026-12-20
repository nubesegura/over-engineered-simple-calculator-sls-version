"""Environment values and runtime inputs of the Terragrunt tree (design 3.2 and 5.3).

Checks (text based, offline):

* ``env.hcl`` of every environment holds exactly the agreed locals, with the expected value types;
* runtime values (``AWS_ACCOUNT_ID``, ``COGNITO_*``, ``TG_STATE_BUCKET``) are read with ``get_env("<NAME>")`` and no
  second argument, no ``try()`` and no secrets file;
* the support e-mail is in no HCL file of the environments;
* no e-mail literal in ``aws/terraform``, ``.github`` and ``aws/scripts`` (a short list of files is excluded), and no
  placeholder account number.

Each check runs on a clean fixture tree and on planted variants made from it by one edit. The equality of ``env.hcl``
with the CloudFormation parameter files (Req 2.4) is **not** a CI test (backlog IB-06): ``one_time_equality_check`` is
run by hand (``python test_tf_envvalues.py``) and its result is recorded in the milestone report.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest

AT = "@"
PLACEHOLDER_ACCOUNT = "1" * 4 + "2" * 4 + "3" * 4

# Names of env.hcl (design 3.2): the CloudFormation parameters in snake case, the identity of the environment and the
# two runtime values read from the environment variables.
PARAMETER_LOCALS = (
    "log_retention_days",
    "kms_deletion_window_days",
    "table_point_in_time_recovery",
    "table_deletion_protection",
    "table_contributor_insights",
    "enable_xray",
    "api_throttling_rate_limit",
    "api_throttling_burst_limit",
    "cors_allow_origin",
    "api_domain_name",
    "event_archive_retention_days",
    "permissions_boundary_name",
    "web_acl_ssm_name",
)
RUNTIME_LOCALS = ("cognito_user_pool_id", "cognito_app_client_id")
IDENTITY_LOCALS = ("env", "aws_region")
EXPECTED_LOCALS = frozenset(PARAMETER_LOCALS + RUNTIME_LOCALS + IDENTITY_LOCALS)

INTEGER_LOCALS = frozenset(
    {
        "log_retention_days",
        "kms_deletion_window_days",
        "api_throttling_rate_limit",
        "api_throttling_burst_limit",
        "event_archive_retention_days",
    }
)
BOOLEAN_LOCALS = frozenset(
    {"table_point_in_time_recovery", "table_deletion_protection", "table_contributor_insights", "enable_xray"}
)
STRING_LOCALS = frozenset({"cors_allow_origin", "api_domain_name", "permissions_boundary_name", "env", "aws_region"})
NULLABLE_STRING_LOCALS = frozenset({"web_acl_ssm_name"})  # null (dev) or "" (prod), as in stacks.json

RUNTIME_READS = {
    "env.hcl": ("COGNITO_USER_POOL_ID", "COGNITO_APP_CLIENT_ID"),
    "root.hcl": ("TG_STATE_BUCKET", "AWS_ACCOUNT_ID"),
}
NO_DEFAULT_NAME = re.compile(r"(?:AWS_ACCOUNT_ID|COGNITO_[A-Z_]+|TG_STATE_BUCKET)")

SCAN_DIRS = ("aws/terraform", ".github", "aws/scripts")
SKIPPED_PARTS = frozenset(
    {"__pycache__", ".terraform", ".venv", "venv", "node_modules", ".pytest_cache", ".mypy_cache"}
)
FIXTURE_PREFIX = "aws/scripts/tests/fixtures/"  # planted data of the tests, never part of the product
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")

# Files that hold an address on purpose (reserved or invented, used to prove rejections or masking). Listed one by
# one so that a new address anywhere else fails.
EMAIL_EXCLUDED = frozenset(
    {
        "aws/terraform/modules/components/messaging/tests/messaging.tftest.hcl",
        "aws/terraform/modules/blocks/sns-topic/tests/sns_topic.tftest.hcl",
        "aws/scripts/cfn_params.py",
        "aws/scripts/tests/test_cfn_deploy.py",
        "aws/scripts/tests/test_cfn_params.py",
        "aws/scripts/tests/test_parity_snapshot.py",
        "aws/scripts/tests/test_tf_deploy.py",
    }
)
# The root test plants the placeholder account on purpose to prove the rule of ``root.hcl``.
PLACEHOLDER_EXCLUDED = frozenset({"aws/scripts/tests/terraform/test_tf_root.py"})

Check = Callable[[Path], list[str]]


class Expression(NamedTuple):
    """A value that is not a literal (for example a function call)."""

    text: str


Value = str | int | bool | None | Expression


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def code(text: str) -> str:
    """Text without full-line comments."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def environments_dir(root: Path) -> Path:
    return root / "aws" / "terraform" / "environments"


def environment_files(root: Path) -> list[Path]:
    """HCL files of the Terragrunt environments (lock files excluded)."""
    base = environments_dir(root)
    return sorted(
        p for p in base.rglob("*.hcl") if p.name != ".terraform.lock.hcl" and SKIPPED_PARTS.isdisjoint(p.parts)
    )


def scanned_files(root: Path) -> list[tuple[str, str]]:
    """``(relative path, text)`` of every text file under the scanned folders, fixtures excluded."""
    found: list[tuple[str, str]] = []
    for folder in SCAN_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            relative = path.relative_to(root).as_posix()
            if not SKIPPED_PARTS.isdisjoint(path.relative_to(root).parts) or relative.startswith(FIXTURE_PREFIX):
                continue
            try:
                found.append((relative, path.read_text(encoding="utf-8")))
            except UnicodeDecodeError:
                continue  # binary file
    return found


def parse_value(raw: str) -> Value:
    raw = raw.strip()
    if raw == "null":
        return None
    if raw in ("true", "false"):
        return raw == "true"
    if re.fullmatch(r"-?[0-9]+", raw):
        return int(raw)
    if re.fullmatch(r'"[^"$\\]*"', raw):
        return raw[1:-1]
    return Expression(raw)


def parse_locals(text: str) -> dict[str, Value]:
    """Top-level attributes of the ``locals`` block (two-space indent, as ``terragrunt hcl fmt`` writes them)."""
    values: dict[str, Value] = {}
    for line in code(text).splitlines():
        match = re.match(r"^  ([a-z][a-z0-9_]*)\s*=\s*(.+?)\s*$", line)
        if match:
            values[match.group(1)] = parse_value(match.group(2))
    return values


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def env_value_violations(root: Path) -> list[str]:
    """Names and types of the locals of every ``environments/<env>/env.hcl``."""
    problems: list[str] = []
    files = sorted(environments_dir(root).glob("*/env.hcl"))
    if not files:
        return ["no environments/<env>/env.hcl found"]
    for path in files:
        label = path.relative_to(root).as_posix()
        values = parse_locals(path.read_text(encoding="utf-8"))
        names = set(values)
        problems += [f"{label}: missing local {name}" for name in sorted(EXPECTED_LOCALS - names)]
        problems += [f"{label}: unexpected local {name}" for name in sorted(names - EXPECTED_LOCALS)]
        for name, value in values.items():
            if name in INTEGER_LOCALS and not (isinstance(value, int) and not isinstance(value, bool)):
                problems.append(f"{label}: {name} must be a number")
            elif name in BOOLEAN_LOCALS and not isinstance(value, bool):
                problems.append(f"{label}: {name} must be true or false")
            elif name in STRING_LOCALS and not isinstance(value, str):
                problems.append(f"{label}: {name} must be a string literal")
            elif name in NULLABLE_STRING_LOCALS and not (value is None or isinstance(value, str)):
                problems.append(f"{label}: {name} must be null or a string literal")
    return problems


def runtime_input_violations(root: Path) -> list[str]:
    """Runtime values come from ``get_env("<NAME>")`` with no default, no ``try()`` and no secrets file."""
    problems: list[str] = []
    files = environment_files(root)
    for path in files:
        label = path.relative_to(root).as_posix()
        body = code(path.read_text(encoding="utf-8"))
        for match in re.finditer(r'get_env\(\s*"(' + NO_DEFAULT_NAME.pattern + r')"\s*,', body):
            problems.append(f"{label}: get_env({match.group(1)}) has a second argument")
        for match in re.finditer(r"try\([^\n]*get_env\(\s*\"(" + NO_DEFAULT_NAME.pattern + r')"', body):
            problems.append(f"{label}: get_env({match.group(1)}) is wrapped in try()")
        if re.search(r"local_secrets|secrets\.yml", body):
            problems.append(f"{label}: secrets file fallback")
    for file_name, names in RUNTIME_READS.items():
        texts = [code(p.read_text(encoding="utf-8")) for p in files if p.name == file_name]
        if not texts:
            problems.append(f"no {file_name} found")
        for body in texts:
            problems += [
                f'{file_name}: get_env("{name}") not found' for name in names if f'get_env("{name}")' not in body
            ]
    return problems


def alert_email_violations(root: Path) -> list[str]:
    """The support e-mail is in no HCL file of the environments (it arrives as ``TF_VAR_alert_email`` only)."""
    problems = []
    for path in environment_files(root):
        if re.search(r"alert_email|SUPPORT_EMAIL", code(path.read_text(encoding="utf-8"))):
            problems.append(f"{path.relative_to(root).as_posix()}: refers to the support e-mail")
    return problems


def email_literal_violations(root: Path, excluded: frozenset[str] = EMAIL_EXCLUDED) -> list[str]:
    problems = []
    for relative, text in scanned_files(root):
        if relative not in excluded and EMAIL.search(text):
            problems.append(f"{relative}: e-mail literal")
    return problems


def placeholder_account_violations(root: Path, excluded: frozenset[str] = PLACEHOLDER_EXCLUDED) -> list[str]:
    problems = []
    for relative, text in scanned_files(root):
        if relative not in excluded and PLACEHOLDER_ACCOUNT in text:
            problems.append(f"{relative}: placeholder account number")
    return problems


CHECKS: dict[str, Check] = {
    "env-values": env_value_violations,
    "runtime-inputs": runtime_input_violations,
    "alert-email": alert_email_violations,
    "email-literals": email_literal_violations,
    "placeholder-account": placeholder_account_violations,
}

# One edit of the clean fixture per case: (check, file, old text, new text). Each result must trip its check.
PLANTS: dict[str, tuple[str, str, str, str]] = {
    "extra_local": ("env-values", "dev/env.hcl", "  enable_xray ", "  extra_setting = 1\n  enable_xray "),
    "missing_local": ("env-values", "prod/env.hcl", "  log_retention_days = 90\n", ""),
    "number_as_text": ("env-values", "dev/env.hcl", "log_retention_days = 14", 'log_retention_days = "14"'),
    "bool_as_text": ("env-values", "prod/env.hcl", "enable_xray        = true", 'enable_xray        = "true"'),
    "table_flag_removed": ("env-values", "dev/env.hcl", "  table_deletion_protection    = false\n", ""),
    "cognito_default": (
        "runtime-inputs",
        "dev/env.hcl",
        'get_env("COGNITO_USER_POOL_ID")',
        'get_env("COGNITO_USER_POOL_ID", "")',
    ),
    "cognito_try": (
        "runtime-inputs",
        "prod/env.hcl",
        'get_env("COGNITO_APP_CLIENT_ID")',
        'try(get_env("COGNITO_APP_CLIENT_ID"), "")',
    ),
    "cognito_not_read": ("runtime-inputs", "dev/env.hcl", 'get_env("COGNITO_APP_CLIENT_ID")', '"fixed"'),
    "secrets_file": ("runtime-inputs", "dev/env.hcl", "  env        = ", "  local_secrets = {}\n  env        = "),
    "state_bucket_default": (
        "runtime-inputs",
        "root.hcl",
        'get_env("TG_STATE_BUCKET")',
        'get_env("TG_STATE_BUCKET", "bucket")',
    ),
    "account_default": ("runtime-inputs", "root.hcl", 'get_env("AWS_ACCOUNT_ID")', 'get_env("AWS_ACCOUNT_ID", "x")'),
    "alert_email_local": (
        "alert-email",
        "dev/env.hcl",
        "  env        = ",
        '  alert_email = get_env("X")\n  env        = ',
    ),
    "alert_email_input": (
        "alert-email",
        "_envcommon/messaging.hcl",
        "terraform {",
        "inputs = {\n  alert_email = local.x\n}\n\nterraform {",
    ),
    "support_email_variable": (
        "alert-email",
        "prod/env.hcl",
        "  env        = ",
        '  mail = get_env("SUPPORT_EMAIL")\n  env        = ',
    ),
    "email_in_hcl": (
        "email-literals",
        "dev/env.hcl",
        "  env        = ",
        f'  mail = "ops{AT}mail.invalid"\n  env        = ',
    ),
    "email_in_script": ("email-literals", "../../scripts/tool.py", '"""', f'"""ops{AT}mail.invalid '),
    "email_in_workflow": (
        "email-literals",
        "../../../.github/workflows/ci.yml",
        "name: ci",
        f"name: ops{AT}mail.invalid",
    ),
    "placeholder_in_hcl": (
        "placeholder-account",
        "root.hcl",
        "locals {",
        f'locals {{\n  fallback = "{PLACEHOLDER_ACCOUNT}"',
    ),
    "placeholder_in_workflow": (
        "placeholder-account",
        "../../../.github/workflows/ci.yml",
        "on: push",
        f"on: push\nenv: {PLACEHOLDER_ACCOUNT}",
    ),
}


@pytest.fixture(scope="module")
def envvalues_clean(terraform_fixtures: Path) -> Path:
    return terraform_fixtures / "envvalues" / "clean"


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_check_passes_on_clean_fixture(name: str, envvalues_clean: Path) -> None:
    assert CHECKS[name](envvalues_clean) == []


@pytest.mark.parametrize("case", sorted(PLANTS))
def test_check_fails_on_planted_defect(case: str, envvalues_clean: Path, tmp_path: Path) -> None:
    check, relative, old, new = PLANTS[case]
    shutil.copytree(envvalues_clean, tmp_path / "tree")
    root = tmp_path / "tree"
    target = (environments_dir(root) / relative).resolve()
    text = target.read_text(encoding="utf-8")
    assert old in text, f"plant {case}: text to replace not found in {relative}"
    target.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
    problems = CHECKS[check](root)
    assert problems, f"plant {case} was not detected by {check}"


def test_every_check_has_a_plant() -> None:
    assert {check for check, *_ in PLANTS.values()} == set(CHECKS)


def test_listed_files_are_excluded_and_others_are_not(envvalues_clean: Path, tmp_path: Path) -> None:
    root = tmp_path / "tree"
    shutil.copytree(envvalues_clean, root)
    listed = root / "aws" / "scripts" / "listed.py"
    listed.write_text(f"ADDRESS = 'ops{AT}mail.invalid'\n", encoding="utf-8", newline="\n")
    assert email_literal_violations(root, frozenset({"aws/scripts/listed.py"})) == []
    assert email_literal_violations(root, frozenset()) == ["aws/scripts/listed.py: e-mail literal"]


def test_fixture_folder_is_not_scanned(envvalues_clean: Path, tmp_path: Path) -> None:
    root = tmp_path / "tree"
    shutil.copytree(envvalues_clean, root)
    planted = root / "aws" / "scripts" / "tests" / "fixtures" / "data.json"
    planted.parent.mkdir(parents=True)
    planted.write_text(f'{{"mail": "ops{AT}mail.invalid", "account": "{PLACEHOLDER_ACCOUNT}"}}\n', encoding="utf-8")
    assert email_literal_violations(root, frozenset()) == []
    assert placeholder_account_violations(root, frozenset()) == []


def test_parse_values() -> None:
    text = 'locals {\n  a = 1\n  b = true\n  c = "x"\n  d = null\n  # e = 5\n  f = get_env("X")\n  g = "a${b}"\n}\n'
    assert parse_locals(text) == {
        "a": 1,
        "b": True,
        "c": "x",
        "d": None,
        "f": Expression('get_env("X")'),
        "g": Expression('"a${b}"'),
    }


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_tree_is_clean(name: str, repo_root: Path) -> None:
    problems = CHECKS[name](repo_root)
    assert not problems, f"{len(problems)} violation(s):\n" + "\n".join(problems)


# ---------------------------------------------------------------------------
# One-time equality with the CloudFormation parameter files (Req 2.4, backlog IB-06). Not collected by pytest and not
# wired to CI: run ``python aws/scripts/tests/terraform/test_tf_envvalues.py`` by hand and record the result.
# ---------------------------------------------------------------------------

PARAMETER_MAP = {
    "LogRetentionDays": "log_retention_days",
    "KmsDeletionWindowDays": "kms_deletion_window_days",
    "TablePointInTimeRecovery": "table_point_in_time_recovery",
    "TableDeletionProtection": "table_deletion_protection",
    "TableContributorInsights": "table_contributor_insights",
    "EnableXRay": "enable_xray",
    "ApiThrottlingRateLimit": "api_throttling_rate_limit",
    "ApiThrottlingBurstLimit": "api_throttling_burst_limit",
    "CorsAllowOrigin": "cors_allow_origin",
    "ApiDomainName": "api_domain_name",
    "EventArchiveRetentionDays": "event_archive_retention_days",
    "PermissionsBoundaryName": "permissions_boundary_name",
    "EnvironmentType": "env",
}
CONSTANT_PARAMETERS = {"Context", "StrippedRegion"}  # in naming.hcl and in the region, not in env.hcl


def as_text(value: Value) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None or isinstance(value, Expression):
        return None if value is None else value.text
    return str(value)


def one_time_equality_check(root: Path) -> list[str]:  # pragma: no cover - run by hand, not in CI
    """Differences between every ``env.hcl`` and ``parameters/<env>-us-east-2.json`` (empty list = equal)."""
    differences: list[str] = []
    stacks = json.loads((root / "aws/cloudformation/templates/stacks.json").read_text(encoding="utf-8"))
    for env_file in sorted(environments_dir(root).glob("*/env.hcl")):
        env = env_file.parent.name
        values = parse_locals(env_file.read_text(encoding="utf-8"))
        parameters = json.loads(
            (root / f"aws/cloudformation/parameters/{env}-us-east-2.json").read_text(encoding="utf-8")
        )["Parameters"]
        for parameter, local in PARAMETER_MAP.items():
            if parameter not in parameters:
                differences.append(f"{env}: parameter {parameter} missing in the parameter file")
            elif parameters[parameter] != as_text(values.get(local)):
                differences.append(f"{env}: {local} differs from {parameter}")
        for parameter in sorted(set(parameters) - set(PARAMETER_MAP) - CONSTANT_PARAMETERS):
            differences.append(f"{env}: parameter {parameter} has no local")
        if parameters.get("StrippedRegion") != str(values.get("aws_region")).replace("-", ""):
            differences.append(f"{env}: aws_region differs from StrippedRegion")
        if values.get("web_acl_ssm_name") != stacks["webAclArnParameter"].get(env):
            differences.append(f"{env}: web_acl_ssm_name differs from webAclArnParameter of stacks.json")
    return differences


if __name__ == "__main__":  # pragma: no cover
    result = one_time_equality_check(Path(__file__).resolve().parents[4])
    print("\n".join(result) if result else "env.hcl equals the CloudFormation parameter files (dev, prod)")
    sys.exit(1 if result else 0)

"""Tests of ``environments/root.hcl``: backend, provider and protection profile.

Two kinds of test:

* text rules (always on) over the real ``root.hcl``; each rule has a planted variant made from the real file by one
  edit that must trip it;
* profile resolution (needs the ``terragrunt`` binary, offline): ``terragrunt render --format json`` on a small tree
  that includes the real ``root.hcl`` for the environments ``dev``, ``prod``, ``qa``, ``Dev`` and empty, with and
  without the override. No credentials and no network are used.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

TERRAGRUNT = shutil.which("terragrunt")
needs_terragrunt = pytest.mark.skipif(TERRAGRUNT is None, reason="terragrunt is not installed")

Rule = Callable[[str], list[str]]


def code(text: str) -> str:
    """Text without full-line comments."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


# ---------------------------------------------------------------------------
# Text rules
# ---------------------------------------------------------------------------


def rule_backend_is_plain(text: str) -> list[str]:
    body = code(text)
    problems = []
    if re.search(r"^\s*remote_state\s*\{", body, re.MULTILINE):
        problems.append("remote_state block: Terragrunt could create or modify the state bucket")
    if not re.search(r'^generate\s+"backend"\s*\{', body, re.MULTILINE):
        problems.append('no generate "backend" block')
    if 'backend "s3"' not in body:
        problems.append('generated backend is not a plain backend "s3"')
    for needle in ("encrypt      = true", "use_lockfile = true"):
        if needle not in body:
            problems.append(f"backend lacks {needle.split()[0]} = true")
    if re.search(r"s3_bucket_tags|backend[-_]bootstrap|skip_bucket|enable_lock_table", body):
        problems.append("bucket bootstrap or tagging option")
    if "over-engineered-simple-calculator-sls-version/${replace(path_relative_to_include()" not in body:
        problems.append("state key is not <repository>/<env>/<region>/<group>/<unit>/terraform.tfstate")
    return problems


def rule_no_fallback(text: str) -> list[str]:
    body = code(text)
    problems = []
    if not re.search(r'get_env\("TG_STATE_BUCKET"\)', body):
        problems.append("state bucket is not read from TG_STATE_BUCKET without a default")
    if not re.search(r'get_env\("AWS_ACCOUNT_ID"\)', body):
        problems.append("account is not read from AWS_ACCOUNT_ID without a default")
    for pattern, label in (
        (r'get_env\("(?:TG_STATE_BUCKET|AWS_ACCOUNT_ID)"\s*,', "get_env with a default"),
        (r"\b\d{12}\b", "12-digit literal"),
        (r"get_aws_account_id", "account looked up from credentials"),
        (r"local_secrets|secrets\.yml", "secrets file fallback"),
        (r"\btry\(\s*get_env|try\([^\n]*(?:ACCOUNT|STATE_BUCKET)", "try() fallback on an environment value"),
        (r"bckt-", "state bucket name built in the file"),
    ):
        if re.search(pattern, body):
            problems.append(label)
    return problems


def rule_provider_guard(text: str) -> list[str]:
    body = code(text)
    problems = []
    if not re.search(r'allowed_account_ids\s*=\s*\["\$\{local\.account_id\}"\]', body):
        problems.append("provider has no allowed_account_ids from the account local")
    if not re.search(r'account_id\s*=\s*get_env\("AWS_ACCOUNT_ID"\)', body):
        problems.append("account local is not read from AWS_ACCOUNT_ID")
    if re.search(r'alias\s*=\s*"us_east_1"', body):
        problems.append("us_east_1 provider alias")
    return problems


def rule_profile_expression(text: str) -> list[str]:
    body = code(text)
    problems = []
    if 'local.env == "dev" ? "disposable" : "strict"' not in body:
        problems.append('profile is not `env == "dev" ? "disposable" : "strict"`')
    if re.search(r'env\s*!=\s*"', body) or re.search(r'env\s*==\s*"(?:prod|qa|stg)', body):
        problems.append("profile written as a test for a non-dev environment")
    if "protection_profile" not in body.split("inputs", 1)[-1]:
        problems.append("protection_profile is not passed in the shared inputs")
    if 'get_env("TG_PROTECTION_OVERRIDE", "")' not in body or '"destroy-prod"' not in body:
        problems.append("override TG_PROTECTION_OVERRIDE=destroy-prod is missing")
    if "owner action: account baseline" not in body:
        problems.append("empty state bucket does not stop with the account baseline message")
    return problems


RULES: dict[str, Rule] = {
    "backend": rule_backend_is_plain,
    "fallback": rule_no_fallback,
    "provider": rule_provider_guard,
    "profile": rule_profile_expression,
}

# One edit of the real file per rule; each result must violate that rule.
PLANTS: dict[str, tuple[str, str, str]] = {
    "backend_remote_state": ("backend", 'generate "backend" {', 'remote_state {\n  generate "backend" {'),
    "backend_bucket_tags": ("backend", "use_lockfile = true", "use_lockfile = true\n    s3_bucket_tags = {}"),
    "backend_no_encrypt": ("backend", "encrypt      = true", "encrypt      = false"),
    "fallback_bucket_default": ("fallback", 'get_env("TG_STATE_BUCKET")', 'get_env("TG_STATE_BUCKET", "x")'),
    "fallback_placeholder_account": (
        "fallback",
        'get_env("AWS_ACCOUNT_ID")',
        'get_env("AWS_ACCOUNT_ID", "111122223333")',
    ),
    "fallback_lookup": ("fallback", 'get_env("AWS_ACCOUNT_ID")', "get_aws_account_id()"),
    "fallback_try": ("fallback", "profile_override = get_env", "profile_override = try(get_env"),
    "provider_no_account_ids": ("provider", 'allowed_account_ids = ["${local.account_id}"]', ""),
    "profile_inverted": (
        "profile",
        'local.env == "dev" ? "disposable" : "strict"',
        'local.env == "prod" ? "strict" : "disposable"',
    ),
    "profile_no_override": ("profile", 'get_env("TG_PROTECTION_OVERRIDE", "")', 'get_env("TG_OTHER", "")'),
    "profile_no_bucket_stop": ("profile", "owner action: account baseline", "bucket empty"),
}


@pytest.fixture(scope="module")
def root_text(tree_root: Path) -> str:
    return (tree_root / "environments" / "root.hcl").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted(RULES))
def test_root_passes_rule(name: str, root_text: str) -> None:
    assert RULES[name](root_text) == []


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_planted_root_fails_its_rule(plant: str, root_text: str) -> None:
    rule, old, new = PLANTS[plant]
    assert old in root_text, "the plant no longer matches root.hcl: update the test"
    assert RULES[rule](root_text.replace(old, new, 1)), plant


def test_comment_is_not_code() -> None:
    assert code("# remote_state {\nlocals {}") == "locals {}"


def env_profile_hits(tree_root: Path) -> list[str]:
    """Environment files that hold the protection profile (it belongs to root.hcl only)."""
    return [
        str(env_file.relative_to(tree_root))
        for env_file in sorted((tree_root / "environments").glob("*/env.hcl"))
        if "protection_profile" in code(env_file.read_text(encoding="utf-8"))
    ]


def bucket_creation_hits(tree_root: Path) -> list[str]:
    """Files of the tree with a construct that could create, tag or modify the state bucket."""
    pattern = re.compile(r"remote_state|s3_bucket_tags|backend-bootstrap|backend_bootstrap|aws_s3_bucket")
    return [
        str(p.relative_to(tree_root))
        for p in sorted(tree_root.rglob("*"))
        if p.suffix in {".hcl", ".tf"}
        and ".terra" not in str(p)
        and pattern.search(code(p.read_text(encoding="utf-8")))
    ]


def test_envs_do_not_hold_the_profile(tree_root: Path) -> None:
    assert env_profile_hits(tree_root) == []


def test_no_state_bucket_is_created_by_any_path(tree_root: Path) -> None:
    assert bucket_creation_hits(tree_root) == []


# ---------------------------------------------------------------------------
# Profile resolution (terragrunt render, offline)
# ---------------------------------------------------------------------------


def build_tree(base: Path, root_text: str, naming_text: str, env: str) -> Path:
    """A one-unit tree that includes the given root.hcl; returns the unit folder."""
    envs = base / "environments"
    folder = env or "empty"
    unit = envs / folder / "us-east-2" / "platform" / "security"
    unit.mkdir(parents=True)
    (envs / "root.hcl").write_text(root_text, encoding="utf-8", newline="\n")
    (envs / "naming.hcl").write_text(naming_text, encoding="utf-8", newline="\n")
    (envs / folder / "env.hcl").write_text(
        f'locals {{\n  env        = "{env}"\n  aws_region = "us-east-2"\n}}\n', encoding="utf-8"
    )
    (unit / "terragrunt.hcl").write_text(
        'include "root" {\n  path = find_in_parent_folders("root.hcl")\n}\n', encoding="utf-8"
    )
    return unit


def render(unit: Path, **env: str) -> subprocess.CompletedProcess[str]:
    assert TERRAGRUNT is not None
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("TG_", "AWS_"))}
    clean.update(
        {"TG_STATE_BUCKET": "bucket-for-tests", "AWS_ACCOUNT_ID": "000000000000", "AWS_EC2_METADATA_DISABLED": "true"}
    )
    clean.update(env)
    return subprocess.run(  # noqa: S603
        [TERRAGRUNT, "render", "--format", "json", "--non-interactive", "--no-color"],
        cwd=unit,
        env=clean,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture
def make_unit(tmp_path: Path, root_text: str, tree_root: Path) -> Callable[..., Path]:
    naming = (tree_root / "environments" / "naming.hcl").read_text(encoding="utf-8")
    counter = iter(range(1000))

    def make(env: str, text: str | None = None) -> Path:
        return build_tree(tmp_path / f"t{next(counter)}", text or root_text, naming, env)

    return make


def profile_of(result: subprocess.CompletedProcess[str]) -> str:
    assert result.returncode == 0, result.stderr[-600:]
    return str(json.loads(result.stdout)["inputs"]["protection_profile"])


@needs_terragrunt
@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ("dev", "disposable"),
        ("prod", "strict"),
        ("qa", "strict"),
        ("stg", "strict"),
        ("Dev", "strict"),
        ("dev2", "strict"),
        ("", "strict"),
    ],
)
def test_profile_resolution(env: str, expected: str, make_unit: Callable[..., Path]) -> None:
    assert profile_of(render(make_unit(env))) == expected


@needs_terragrunt
def test_override_on_prod_gives_release(make_unit: Callable[..., Path]) -> None:
    assert profile_of(render(make_unit("prod"), TG_PROTECTION_OVERRIDE="destroy-prod")) == "release"


@needs_terragrunt
def test_override_on_any_non_dev_environment_gives_release(make_unit: Callable[..., Path]) -> None:
    assert profile_of(render(make_unit("qa"), TG_PROTECTION_OVERRIDE="destroy-prod")) == "release"


@needs_terragrunt
def test_override_on_dev_is_refused(make_unit: Callable[..., Path]) -> None:
    result = render(make_unit("dev"), TG_PROTECTION_OVERRIDE="destroy-prod")
    assert result.returncode != 0
    assert "TG_PROTECTION_OVERRIDE refused" in result.stderr + result.stdout


@needs_terragrunt
@pytest.mark.parametrize("value", ["release", "prod", "disposable", "true"])
def test_other_override_values_are_refused(value: str, make_unit: Callable[..., Path]) -> None:
    result = render(make_unit("prod"), TG_PROTECTION_OVERRIDE=value)
    assert result.returncode != 0
    assert "TG_PROTECTION_OVERRIDE refused" in result.stderr + result.stdout


@needs_terragrunt
def test_empty_override_is_no_override(make_unit: Callable[..., Path]) -> None:
    assert profile_of(render(make_unit("prod"), TG_PROTECTION_OVERRIDE="")) == "strict"


@needs_terragrunt
def test_empty_state_bucket_stops_with_the_owner_action(make_unit: Callable[..., Path]) -> None:
    result = render(make_unit("dev"), TG_STATE_BUCKET="")
    assert result.returncode != 0
    assert "owner action: account baseline" in result.stderr + result.stdout


@needs_terragrunt
@pytest.mark.parametrize("variable", ["TG_STATE_BUCKET", "AWS_ACCOUNT_ID"])
def test_missing_variable_has_no_fallback(variable: str, make_unit: Callable[..., Path], tmp_path: Path) -> None:
    unit = make_unit("dev")
    assert TERRAGRUNT is not None
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TG_", "AWS_"))}
    env.update({"TG_STATE_BUCKET": "b", "AWS_ACCOUNT_ID": "000000000000"})
    del env[variable]
    result = subprocess.run(  # noqa: S603
        [TERRAGRUNT, "render", "--format", "json", "--non-interactive", "--no-color"],
        cwd=unit,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode != 0
    assert variable in result.stderr + result.stdout


@needs_terragrunt
def test_planted_inverted_profile_resolves_wrong(root_text: str, make_unit: Callable[..., Path]) -> None:
    rule, old, new = PLANTS["profile_inverted"]
    assert rule == "profile"
    planted = root_text.replace(old, new, 1)
    assert profile_of(render(make_unit("qa", planted))) == "disposable"


@needs_terragrunt
def test_generated_files_of_the_real_unit(make_unit: Callable[..., Path]) -> None:
    result = render(make_unit("prod"))
    generated = json.loads(result.stdout)["generate"]
    backend = generated["backend"]["contents"]
    assert 'bucket = "bucket-for-tests"' in backend
    assert "over-engineered-simple-calculator-sls-version/prod/us-east-2/platform/security/terraform.tfstate" in backend
    provider = generated["provider"]["contents"]
    assert 'allowed_account_ids = ["000000000000"]' in provider
    assert '"env-type"     = "prod"' in provider

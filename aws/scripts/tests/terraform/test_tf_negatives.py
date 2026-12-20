"""Planted-defect cases for assertions of the HCL control tests that the main fixtures do not reach.

Each case builds a small tree (or edits the real ``root.hcl`` text) with one defect and expects the check to name it.
Offline only.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_tf_controls import (  # type: ignore[import-not-found]
    LOCK_NAME,
    layout_violations,
    lock_violations,
    module_set_violations,
    packaging_violations,
    tag_violations,
    version_pin_violations,
)
from test_tf_root import RULES, bucket_creation_hits, env_profile_hits  # type: ignore[import-not-found]

# ---------------------------------------------------------------------------
# root.hcl rules: one edit of the real file per sub-assertion
# ---------------------------------------------------------------------------

BACKEND_KEY = "over-engineered-simple-calculator-sls-version/${replace(path_relative_to_include()"
ROOT_DEFECTS: dict[str, tuple[str, str | None, str, str]] = {
    # name: (rule, text to replace (None = append), replacement, expected problem)
    "no_lockfile": ("backend", "use_lockfile = true", "use_lockfile = false", "backend lacks use_lockfile"),
    "no_generate_backend": ("backend", 'generate "backend" {', 'generate "other" {', 'no generate "backend" block'),
    "not_s3": ("backend", 'backend "s3"', 'backend "local"', 'generated backend is not a plain backend "s3"'),
    "bootstrap_option": (
        "backend",
        "encrypt      = true",
        "encrypt = true\n  skip_bucket_creation = false",
        "bucket bootstrap",
    ),
    "state_key": ("backend", BACKEND_KEY, "other/${replace(path_relative_to_include()", "state key is not"),
    "bucket_without_env": ("fallback", 'get_env("TG_STATE_BUCKET")', '"fixed"', "state bucket is not read"),
    "account_without_env": ("fallback", 'get_env("AWS_ACCOUNT_ID")', '"fixed"', "account is not read"),
    "account_literal": ("fallback", None, '\nlocals {\n  x = "123456789012"\n}\n', "12-digit literal"),
    "secrets_file": ("fallback", None, "\nlocals {\n  x = local_secrets\n}\n", "secrets file fallback"),
    "bucket_name_built": ("fallback", None, '\nlocals {\n  x = "bckt-name"\n}\n', "state bucket name built"),
    "account_local_fixed": (
        "provider",
        'account_id = get_env("AWS_ACCOUNT_ID")',
        'account_id = "fixed"',
        "account local",
    ),
    "us_east_1_alias": ("provider", None, '\nprovider "aws" {\n  alias = "us_east_1"\n}\n', "us_east_1 provider alias"),
    "profile_not_equal_test": ("profile", None, '\nlocals {\n  x = local.env != "dev"\n}\n', "non-dev environment"),
    "profile_not_in_inputs": (
        "profile",
        "  protection_profile = local.protection_profile\n",
        "",
        "not passed in the shared",
    ),
    "override_value_missing": ("profile", '"destroy-prod"', '"other"', "override TG_PROTECTION_OVERRIDE"),
}


@pytest.fixture(scope="module")
def root_text(tree_root: Path) -> str:
    return (tree_root / "environments" / "root.hcl").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted(ROOT_DEFECTS))
def test_planted_root_defect_is_named(name: str, root_text: str) -> None:
    rule, old, new, expected = ROOT_DEFECTS[name]
    if old is None:
        planted = root_text + new
    else:
        assert old in root_text, "the plant no longer matches root.hcl: update the test"
        planted = root_text.replace(old, new, 1)
    problems = RULES[rule](planted)
    assert any(expected in p for p in problems), problems
    assert RULES[rule](root_text) == []


def test_environment_file_holding_the_profile_is_found(tmp_path: Path) -> None:
    (tmp_path / "environments" / "dev").mkdir(parents=True)
    (tmp_path / "environments" / "dev" / "env.hcl").write_text(
        'locals {\n  protection_profile = "strict"\n}\n', "utf-8"
    )
    (tmp_path / "environments" / "prod").mkdir()
    (tmp_path / "environments" / "prod" / "env.hcl").write_text("# protection_profile\nlocals {}\n", "utf-8")
    assert env_profile_hits(tmp_path) == ["environments/dev/env.hcl"]


@pytest.mark.parametrize(
    "text",
    [
        'remote_state {\n  backend = "s3"\n}\n',
        "inputs = {\n  s3_bucket_tags = {}\n}\n",
        'resource "aws_s3_bucket" "state" {}\n',
    ],
)
def test_construct_that_could_create_the_state_bucket_is_found(text: str, tmp_path: Path) -> None:
    (tmp_path / "unit.hcl").write_text(text, "utf-8")
    (tmp_path / "ok.hcl").write_text("# remote_state is only named in a comment\ninputs = {}\n", "utf-8")
    assert bucket_creation_hits(tmp_path) == ["unit.hcl"]


# ---------------------------------------------------------------------------
# Layout, module set, locks, versions, tags, packaging
# ---------------------------------------------------------------------------


def write(root: Path, relative: str, text: str = "") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_layout_without_environments_folder(tmp_path: Path) -> None:
    assert layout_violations(tmp_path) == ["environments/ is missing"]


def test_layout_without_region_folder(tmp_path: Path) -> None:
    write(tmp_path, "environments/dev/env.hcl")
    assert layout_violations(tmp_path) == ["environments: no <env>/<region> folder with env.hcl and region.hcl"]


def test_module_set_names_an_unexpected_module(tmp_path: Path) -> None:
    for name in ("versions.tf", "variables.tf", "outputs.tf", "main.tf", "README.md"):
        write(tmp_path, f"modules/blocks/demo/{name}")
        write(tmp_path, f"modules/blocks/extra/{name}")
    problems = module_set_violations(tmp_path, frozenset({"demo"}), frozenset())
    assert problems == ["modules/blocks: unexpected module extra"]


def test_lock_without_any_provider(tmp_path: Path) -> None:
    write(tmp_path, "environments/dev/us-east-2/platform/security/terragrunt.hcl")
    write(tmp_path, f"environments/dev/us-east-2/platform/security/{LOCK_NAME}", "# empty\n")
    assert lock_violations(tmp_path) == [
        f"environments/dev/us-east-2/platform/security/{LOCK_NAME}: lock has no provider"
    ]


PIN_MESSAGE = 'the aws provider must be pinned to ">= 6.37.0, < 7.0.0"'


def versions_text(terraform: str, provider: str) -> str:
    return (
        f'terraform {{\n  required_version = "{terraform}"\n  required_providers {{\n    aws = {{\n'
        f'      source  = "hashicorp/aws"\n      version = "{provider}"\n    }}\n  }}\n}}\n'
    )


@pytest.mark.parametrize(
    ("versions", "expected"),
    [
        (versions_text("~> 1.15", ">= 6.37.0, < 7.0.0"), 'required_version must be "~> 1.16"'),
        (versions_text("~> 1.16", "~> 5.0"), PIN_MESSAGE),
        (versions_text("~> 1.16", "~> 6.0"), PIN_MESSAGE),
        (versions_text("~> 1.16", ">= 6.0, < 7.0"), PIN_MESSAGE),
    ],
)
def test_version_pin_names_each_wrong_pin(versions: str, expected: str, tmp_path: Path) -> None:
    write(tmp_path, "modules/blocks/demo/versions.tf", versions)
    assert version_pin_violations(tmp_path) == [f"modules/blocks/demo/versions.tf: {expected}"]


def test_tags_without_root_hcl(tmp_path: Path) -> None:
    assert tag_violations(tmp_path, "demo-repository") == ["environments/root.hcl is missing"]


def test_tags_without_aws_provider_block(tmp_path: Path) -> None:
    tags = (
        'locals {\n  mandatory_tags = {\n    "team-owner" = "a"\n    "project-name" = "b"\n    "app-name" = "c"\n'
        '    "repo-name" = "demo-repository"\n    "env-type" = "dev"\n  }\n}\n'
    )
    write(tmp_path, "environments/root.hcl", tags)
    assert tag_violations(tmp_path, "demo-repository") == ["environments/root.hcl: no aws provider block"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('provider "archive" {}\n', "demo.tf: the archive provider is declared"),
        (
            'terraform {\n  required_providers {\n    archive = { source = "x" }\n  }\n}\n',
            "demo.tf: the archive provider is declared",
        ),
        ('resource "archive_file" "zip" {}\n', "demo.tf: archive_file.zip"),
    ],
)
def test_packaging_variants_are_found(text: str, expected: str, tmp_path: Path) -> None:
    write(tmp_path, "demo.tf", text)
    assert expected in packaging_violations(tmp_path)

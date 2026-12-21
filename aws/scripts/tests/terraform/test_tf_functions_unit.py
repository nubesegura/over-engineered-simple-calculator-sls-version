"""Tests of ``_envcommon/functions.hcl``: artifact manifest checks and the placeholder mode.

The real file is copied into a throw-away git tree with stub dependency units and a fake ``terraform`` executable
(``TG_TF_PATH``) that records the inputs it receives. Terragrunt runs for real and offline: an HCL guard stops the
run before the fake is called, and an accepted run shows which package references reached the module.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

TERRAGRUNT = shutil.which("terragrunt")
needs_terragrunt = pytest.mark.skipif(TERRAGRUNT is None, reason="terragrunt is not installed")

ENVCOMMON = "aws/terraform/environments/_envcommon/functions.hcl"
UNIT = "aws/terraform/environments/dev/us-east-2/services/functions"
NAMES = ["layer-base", "calc-add", "calc-sub", "calc-mul", "calc-div", "history-writer", "history-reader"]

ENV_HCL = """locals {
  env                       = "dev"
  aws_region                = "us-east-2"
  permissions_boundary_name = "boundary"
  enable_xray               = false
  log_retention_days        = 14
  cors_allow_origin         = "*"
  cognito_user_pool_id      = "pool"
  cognito_app_client_id     = "client"
}
"""

STUB_UNIT = 'terraform {\n  source = "${get_repo_root()}/aws/terraform//modules/components/functions"\n}\n'

FAKE_TERRAFORM = """#!/bin/sh
case "$1" in -version|--version|version) echo "Terraform v1.16.2"; exit 0;; esac
env | grep '^TF_VAR_layer_artifact=' >> "$FAKE_LOG"
echo "ARGS: $*" >> "$FAKE_LOG"
exit 0
"""

REFUSED = "TG_DESTROY refused"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def manifest(env: str = "dev", names: list[str] | None = None, prefix: str = "real") -> dict[str, object]:
    return {
        "env": env,
        "zlib": "1",
        "artifacts": {
            n: {"bucket": "bucket-for-tests", "key": f"{prefix}/{n}.zip", "object_sha256": "B" * 43 + "="}
            for n in (NAMES if names is None else names)
        },
    }


@pytest.fixture(scope="module")
def cache_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("tgcache")


class Tree:
    """A throw-away repository with the real ``functions.hcl`` and a unit that includes it."""

    def __init__(self, base: Path, cache: Path, envcommon_text: str) -> None:
        self.base = base
        self.cache = cache
        subprocess.run(["git", "init", "-q", str(base)], check=True, timeout=30)  # noqa: S603, S607
        write(base / ENVCOMMON, envcommon_text)
        write(base / "aws/terraform/modules/components/functions/main.tf", "")
        write(base / "aws/terraform/environments/dev/env.hcl", ENV_HCL)
        for group, unit in (("platform", "security"), ("platform", "messaging"), ("platform", "data")):
            write(base / f"aws/terraform/environments/dev/us-east-2/{group}/{unit}/terragrunt.hcl", STUB_UNIT)
        write(
            base / UNIT / "terragrunt.hcl",
            'include "envcommon" {\n  path = "${get_repo_root()}/' + ENVCOMMON + '"\n}\n',
        )
        fake = base / "fake-terraform"
        write(fake, FAKE_TERRAFORM)
        fake.chmod(0o755)
        self.log = base / "fake.log"

    def write_manifest(self, data: object, env: str = "dev") -> None:
        write(self.base / f"aws/.build/terraform/artifacts-{env}.json", json.dumps(data))

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        assert TERRAGRUNT is not None
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("TG_", "AWS_", "TF_"))}
        clean.update(
            {
                "FAKE_LOG": str(self.log),
                "TG_TF_PATH": str(self.base / "fake-terraform"),
                "TG_DOWNLOAD_DIR": str(self.cache),
            }
        )
        clean.update(env)
        return subprocess.run(  # noqa: S603
            [
                TERRAGRUNT,
                "run",
                "--non-interactive",
                "--no-color",
                "--experiment=optional-dependency-outputs",
                "--no-dependency-outputs",
                "--",
                *args,
            ],
            cwd=self.base / UNIT,
            env=clean,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )

    def layer_artifact(self) -> dict[str, str]:
        """The ``layer_artifact`` input that the fake terraform received (last call)."""
        lines = [x for x in self.log.read_text(encoding="utf-8").splitlines() if x.startswith("TF_VAR_layer_artifact=")]
        return dict(json.loads(lines[-1].split("=", 1)[1]))


@pytest.fixture
def tree(tmp_path: Path, cache_dir: Path, tree_root: Path) -> Tree:
    return Tree(tmp_path, cache_dir, (tree_root / "environments/_envcommon/functions.hcl").read_text(encoding="utf-8"))


def output(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout + result.stderr


# ---------------------------------------------------------------------------
# Manifest checks
# ---------------------------------------------------------------------------


@needs_terragrunt
def test_valid_manifest_reaches_the_module(tree: Tree) -> None:
    tree.write_manifest(manifest())
    result = tree.run("plan")
    assert result.returncode == 0, output(result)[-800:]
    assert tree.layer_artifact()["key"] == "real/layer-base.zip"


@needs_terragrunt
def test_manifest_of_another_environment_is_refused(tree: Tree) -> None:
    tree.write_manifest(manifest(env="prod"))
    result = tree.run("plan")
    assert result.returncode != 0
    assert "manifest env" in output(result)
    assert not tree.log.exists()


@needs_terragrunt
@pytest.mark.parametrize("missing", ["layer-base", "history-reader"])
def test_manifest_with_a_missing_name_is_refused(missing: str, tree: Tree) -> None:
    tree.write_manifest(manifest(names=[n for n in NAMES if n != missing]))
    result = tree.run("plan")
    assert result.returncode != 0
    assert "manifest artifacts" in output(result)
    assert missing in output(result)
    assert not tree.log.exists()


@needs_terragrunt
def test_manifest_with_an_extra_name_is_refused(tree: Tree) -> None:
    tree.write_manifest(manifest(names=[*NAMES, "calc-pow"]))
    result = tree.run("plan")
    assert result.returncode != 0
    assert "manifest artifacts" in output(result)
    assert "calc-pow" in output(result)
    assert not tree.log.exists()


@needs_terragrunt
def test_manifest_without_env_field_is_refused(tree: Tree) -> None:
    data = manifest()
    del data["env"]
    tree.write_manifest(data)
    result = tree.run("plan")
    assert result.returncode != 0
    assert "manifest env" in output(result)


@needs_terragrunt
def test_no_manifest_fails_without_a_placeholder(tree: Tree) -> None:
    result = tree.run("plan")
    assert result.returncode != 0
    assert not tree.log.exists()


# ---------------------------------------------------------------------------
# Placeholder mode (TG_DESTROY)
# ---------------------------------------------------------------------------


@needs_terragrunt
@pytest.mark.parametrize(
    "args",
    [
        ("plan", "-destroy"),
        ("plan", "-destroy", "-out=x"),
        ("apply", "x.destroy.tfplan"),
        ("apply", "-input=false", "x.destroy.tfplan"),
    ],
)
def test_destroy_commands_read_placeholders(args: tuple[str, ...], tree: Tree) -> None:
    result = tree.run(*args, TG_DESTROY="true")
    assert result.returncode == 0, output(result)[-800:]
    assert tree.layer_artifact()["key"] == "placeholder/layer-base.zip"


@needs_terragrunt
@pytest.mark.parametrize("args", [("apply",), ("apply", "-auto-approve"), ("destroy",), ("plan",), ("plan", "-out=x")])
def test_other_commands_with_tg_destroy_fail_before_any_work(args: tuple[str, ...], tree: Tree) -> None:
    tree.write_manifest(manifest())
    result = tree.run(*args, TG_DESTROY="true")
    assert result.returncode != 0
    assert REFUSED in output(result)
    assert not tree.log.exists()


@needs_terragrunt
def test_without_tg_destroy_a_saved_plan_apply_needs_the_manifest(tree: Tree) -> None:
    result = tree.run("apply", "x.tfplan")
    assert result.returncode != 0
    assert not tree.log.exists()


@needs_terragrunt
def test_false_tg_destroy_does_not_block_apply(tree: Tree) -> None:
    tree.write_manifest(manifest())
    result = tree.run("apply", TG_DESTROY="false")
    assert result.returncode == 0, output(result)[-800:]
    assert tree.layer_artifact()["key"] == "real/layer-base.zip"


@needs_terragrunt
def test_mock_validate_reads_placeholders(tree: Tree) -> None:
    result = tree.run("validate", TG_ALLOW_MOCKS="true")
    assert result.returncode == 0, output(result)[-800:]
    assert tree.layer_artifact()["key"] == "placeholder/layer-base.zip"

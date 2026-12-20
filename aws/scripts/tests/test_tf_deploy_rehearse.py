"""Tests of the dev guard rehearsal in tf_deploy.py (fake runner, no Terraform, no AWS)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

import tf_deploy
import tf_guard
from fakes import completed

SHA = "0123456789abcdef0123456789abcdef01234567"
TABLE = tf_deploy.HISTORY_TABLE_ADDRESS
KEY = tf_deploy.KMS_KEY_ADDRESS
FORMAT = re.compile(r"passed:[0-9a-f]{16}:[0-9a-f]{12}")


def plan_json(*changes: tuple[str, str, list[str]]) -> str:
    return json.dumps(
        {"resource_changes": [{"type": t, "address": a, "change": {"actions": acts}} for t, a, acts in changes]}
    )


TABLE_REPLACED = plan_json(("aws_dynamodb_table", TABLE, ["delete", "create"]))
KEY_DELETED = plan_json(("aws_kms_key", KEY, ["delete"]))
NOOP = plan_json(("aws_dynamodb_table", TABLE, ["no-op"]))


class TerragruntFake:
    """Answers `show -json` by the unit folder name; records every command."""

    def __init__(self, shows: dict[str, str], fail_on: str | None = None) -> None:
        self.shows = shows
        self.fail_on = fail_on
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if command[0] == "git":
            return completed(stdout=SHA + "\n")
        subcommand = next(a for a in command[3:] if not a.startswith("--"))
        unit = Path(command[2]).name
        if subcommand == self.fail_on:
            return completed(returncode=1, stderr="boom")
        return completed(stdout=self.shows[unit] if subcommand == "show" else "")


def run(runner: TerragruntFake, tmp_path: Path, environ: dict[str, str] | None = None) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = tf_deploy.main(
        ["rehearse", "--env", "dev"],
        environ={"GITHUB_SHA": SHA} if environ is None else environ,
        runner=runner,
        emit=lines.append,
        environments_root=tmp_path,
    )
    return code, lines


def refused_runner() -> TerragruntFake:
    return TerragruntFake({"data": TABLE_REPLACED, "security": KEY_DELETED})


def test_both_plans_refused_prints_the_bound_string(tmp_path: Path) -> None:
    code, lines = run(refused_runner(), tmp_path)
    assert code == 0
    digest = tf_guard.POLICY_DIGEST_FILE.read_text(encoding="utf-8").strip()
    assert lines[-1] == f"passed:{digest[:16]}:{SHA[:12]}"
    assert FORMAT.fullmatch(lines[-1])
    assert sum(line.startswith("REFUSED by the guard") for line in lines) == 2


def test_runner_builds_the_plan_and_show_commands(tmp_path: Path) -> None:
    runner = refused_runner()
    run(runner, tmp_path)
    data_dir = str(tmp_path / "dev" / "us-east-2" / "platform" / "data")
    key_dir = str(tmp_path / "dev" / "us-east-2" / "platform" / "security")
    plan_data, show_data, plan_key, show_key = (c for c in runner.commands if c[0] == "terragrunt")
    assert plan_data[:5] == ["terragrunt", "--working-dir", data_dir, "--non-interactive", "plan"]
    assert f"-replace={TABLE}" in plan_data
    assert plan_data[-1].startswith("-out=") and plan_data[-1].endswith("data.tfplan")
    assert show_data[4:7] == ["show", "-json", "-no-color"] and show_data[-1] == plan_data[-1][len("-out=") :]
    assert plan_key[2] == key_dir and "-destroy" in plan_key and f"-target={KEY}" in plan_key
    assert show_key[2] == key_dir


def test_apply_is_never_called(tmp_path: Path) -> None:
    runner = refused_runner()
    run(runner, tmp_path)
    words = {word for command in runner.commands for word in command}
    assert not words & {"apply", "destroy-all", "run-all"}
    assert [c[4] for c in runner.commands if c[0] == "terragrunt"] == ["plan", "show", "plan", "show"]


def test_summary_file_receives_the_result(tmp_path: Path) -> None:
    summary = tmp_path / "summary.md"
    code, lines = run(refused_runner(), tmp_path, {"GITHUB_SHA": SHA, "GITHUB_STEP_SUMMARY": str(summary)})
    assert code == 0
    assert lines[-1] in summary.read_text(encoding="utf-8")


@pytest.mark.parametrize("unit", ["data", "security"])
def test_a_plan_the_guard_allows_fails(tmp_path: Path, unit: str) -> None:
    shows = {"data": TABLE_REPLACED, "security": KEY_DELETED, unit: NOOP}
    code, lines = run(TerragruntFake(shows), tmp_path)
    assert code == 1
    assert not any(line.startswith("passed:") for line in lines)
    assert "did not refuse" in lines[-1]


def test_a_refusal_for_another_resource_does_not_count(tmp_path: Path) -> None:
    other = plan_json(("aws_dynamodb_table", "module.other.aws_dynamodb_table.this", ["delete"]))
    code, lines = run(TerragruntFake({"data": other, "security": KEY_DELETED}), tmp_path)
    assert code == 1
    assert "did not refuse" in lines[-1]


@pytest.mark.parametrize("subcommand", ["plan", "show"])
def test_a_failing_terragrunt_command_fails(tmp_path: Path, subcommand: str) -> None:
    code, lines = run(TerragruntFake({}, fail_on=subcommand), tmp_path)
    assert code == 1
    assert "failed (exit 1)" in lines[-1]
    assert "boom" not in lines[-1]


def test_unreadable_plan_fails(tmp_path: Path) -> None:
    code, lines = run(TerragruntFake({"data": "not json", "security": KEY_DELETED}), tmp_path)
    assert code == 1
    assert "cannot be read by the guard" in lines[-1]


@pytest.mark.parametrize("env", ["prod", "qa", "Dev", ""])
def test_non_dev_is_refused_before_any_command(tmp_path: Path, env: str) -> None:
    runner = refused_runner()
    lines: list[str] = []
    code = tf_deploy.main(
        ["rehearse", "--env", env],
        environ={"GITHUB_SHA": SHA},
        runner=runner,
        emit=lines.append,
        environments_root=tmp_path,
    )
    assert code == 1
    assert runner.commands == []
    assert "dev' only" in lines[-1]


def test_commit_comes_from_git_without_github_sha(tmp_path: Path) -> None:
    runner = refused_runner()
    code, lines = run(runner, tmp_path, {})
    assert code == 0
    assert lines[-1].endswith(f":{SHA[:12]}")
    assert runner.commands[0] == ["git", "rev-parse", "HEAD"]


def test_unknown_commit_fails(tmp_path: Path) -> None:
    code, lines = run(refused_runner(), tmp_path, {"GITHUB_SHA": "zz"})
    assert code == 1
    assert "commit id" in lines[-1]


def test_digest_matches_the_pinned_file() -> None:
    expected = tf_guard.POLICY_DIGEST_FILE.read_text(encoding="utf-8").strip()
    assert tf_guard.policy_digest() == expected
    assert tf_deploy.guard_digest() == expected[:16]


def test_digest_mismatch_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stale = tmp_path / "POLICY_DIGEST"
    stale.write_text("0" * 64, encoding="utf-8")
    monkeypatch.setattr(tf_guard, "POLICY_DIGEST_FILE", stale)
    runner = refused_runner()
    code, lines = run(runner, tmp_path)
    assert code == 1
    assert "differs from POLICY_DIGEST" in lines[-1]
    assert runner.commands == []


def test_addresses_exist_in_the_terraform_tree() -> None:
    components = tf_deploy.TERRAFORM_ROOT / "modules" / "components"
    assert 'module "table"' in (components / "data" / "main.tf").read_text(encoding="utf-8")
    assert 'module "kms_key"' in (components / "security" / "main.tf").read_text(encoding="utf-8")


def test_unit_order_and_folders_exist() -> None:
    assert [u.name for u in tf_deploy.UNIT_ORDER] == ["security", "messaging", "data", "functions", "api"]
    for unit in tf_deploy.UNIT_ORDER:
        assert (tf_deploy.ENVIRONMENTS_ROOT / "dev" / unit.path / "terragrunt.hcl").is_file()

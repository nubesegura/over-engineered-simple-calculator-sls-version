"""Errors that come from the operating system or another tool never put argv, ids or tracebacks in the log."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import cfn_build
import iac_common
import smoke_test as st
from fakes import FakeRunner, Output, completed
from iac_common import ScriptError

SECRET_BUCKET = "secret-bucket-fake"
ACCOUNT = "7" * 12
REAL_CLOUDFORMATION = Path(__file__).resolve().parents[2] / "cloudformation"


def assert_clean(text: str) -> None:
    for leaked in (SECRET_BUCKET, ACCOUNT, "Traceback", "arn:aws"):
        assert leaked not in text


def patch_run(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    def fake(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise error

    monkeypatch.setattr(subprocess, "run", fake)


def test_a_timeout_of_the_runner_names_the_tool_only(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_run(monkeypatch, subprocess.TimeoutExpired(["sam", "package", "--s3-bucket", SECRET_BUCKET], 1800))
    with pytest.raises(ScriptError, match="sam timed out") as raised:
        iac_common.default_runner(["/usr/bin/sam", "package", "--s3-bucket", SECRET_BUCKET])
    assert_clean(str(raised.value))


def test_a_missing_binary_names_the_tool_and_the_error_class_only(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_run(monkeypatch, FileNotFoundError(2, "No such file", f"/x/{SECRET_BUCKET}/sam"))
    with pytest.raises(ScriptError, match=r"sam could not be run \(FileNotFoundError\)") as raised:
        iac_common.default_runner(["sam", "--s3-bucket", SECRET_BUCKET])
    assert_clean(str(raised.value))


def test_the_runner_runs_a_real_command_with_the_output_captured() -> None:
    result = iac_common.default_runner(["python3", "-c", "print('ok')"])
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"


def test_curl_timeout_counts_as_a_failed_try_and_never_crashes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_run(monkeypatch, subprocess.TimeoutExpired(["curl", SECRET_BUCKET], 15))
    code = st.main(
        [
            "--domain",
            "api.example.org",
            "--regional-domain",
            f"{SECRET_BUCKET}.example.org",
            "--tries",
            "2",
            "--interval",
            "0",
        ]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out.count("failed: curl did not finish in time") == 2
    assert_clean(captured.out + captured.err)


def test_a_missing_curl_binary_is_a_named_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_run(monkeypatch, FileNotFoundError(2, "No such file", "curl"))
    with pytest.raises(st.SmokeTestError, match="FileNotFoundError"):
        st.run_curl(["curl", "--version"])


def test_an_unexpected_smoke_test_error_prints_a_neutral_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise ValueError(f"arn:aws:s3:::{SECRET_BUCKET} {ACCOUNT}")

    monkeypatch.setattr(st, "run_smoke_test", broken)
    assert st.main(["--domain", "a.example.org", "--regional-domain", "b.example.org"]) == 1
    captured = capsys.readouterr()
    assert "ValueError" in captured.err
    assert_clean(captured.out + captured.err)


# -- cfn_build -----------------------------------------------------------------------------------


@pytest.fixture
def aws_root(tmp_path: Path) -> Path:
    root = tmp_path / "aws"
    shutil.copytree(REAL_CLOUDFORMATION, root / "cloudformation")
    return root


ENVIRON = {"COGNITO_USER_POOL_ID": "pool-fake-value", "COGNITO_APP_CLIENT_ID": "client-fake-value"}


def test_a_failing_sub_step_shows_the_last_fifty_lines_of_its_stderr(aws_root: Path) -> None:
    stderr = "\n".join(f"line {number} account {ACCOUNT}" for number in range(1, 61))
    runner = FakeRunner()
    runner.results = [completed(1, stderr=stderr)]
    out = Output()
    with pytest.raises(ScriptError, match=r"build_layer.py failed \(exit 1\)"):
        cfn_build.build("dev", environ=ENVIRON, runner=runner, emit=out, aws_root=aws_root, python="py")
    assert "line 60 " in out.text
    assert "line 11 " in out.text
    assert "line 10 " not in out.text
    assert ACCOUNT not in out.text


def test_a_failing_sub_step_without_stderr_prints_nothing_extra(aws_root: Path) -> None:
    runner = FakeRunner()
    runner.results = [completed(2)]
    out = Output()
    with pytest.raises(ScriptError, match="exit 2"):
        cfn_build.build("dev", environ=ENVIRON, runner=runner, emit=out, aws_root=aws_root, python="py")
    assert out.lines == []


def test_a_copy_failure_is_a_named_error_without_the_path(aws_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise PermissionError(13, "denied", f"/work/{SECRET_BUCKET}")

    monkeypatch.setattr(shutil, "copytree", broken)
    with pytest.raises(ScriptError, match="PermissionError") as raised:
        cfn_build.build("dev", environ=ENVIRON, runner=FakeRunner(), emit=Output(), aws_root=aws_root, python="py")
    assert_clean(str(raised.value))


def test_an_unexpected_build_error_prints_a_neutral_message(aws_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def broken(command: list[str]) -> subprocess.CompletedProcess[str]:
        raise RuntimeError(f"arn:aws:s3:::{SECRET_BUCKET} {ACCOUNT}")

    code = cfn_build.main(["--env", "dev"], environ=ENVIRON, runner=broken, aws_root=aws_root)
    captured = capsys.readouterr()
    assert code == 1
    assert "RuntimeError" in captured.err
    assert_clean(captured.out + captured.err)

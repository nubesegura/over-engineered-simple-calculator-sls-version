"""Layer build: pip invocation, up-to-date marker and rebuild triggers."""

from __future__ import annotations

import hashlib
import subprocess
import subprocess as sp
from pathlib import Path
from typing import Any

import pytest

import build_layer


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[list[str]]:
    monkeypatch.setattr(build_layer, "LAYERS_DIR", tmp_path / "layers")
    recorded: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert kwargs["check"] is True
        recorded.append(cmd)
        Path(cmd[cmd.index("--target") + 1]).mkdir(parents=True)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(sp, "run", fake_run)
    return recorded


def _requirements(tmp_path: Path, text: str = "requests==2.0.0\n") -> Path:
    path = tmp_path / "requirements.txt"
    path.write_text(text, encoding="utf-8")
    return path


def test_build_runs_pip_for_lambda_platform_and_writes_marker(calls: list[list[str]], tmp_path: Path) -> None:
    req = _requirements(tmp_path)
    layer = build_layer.build("base", req)

    assert layer == tmp_path / "layers" / "base"
    assert len(calls) == 1
    cmd = calls[0]
    assert cmd[1:4] == ["-m", "pip", "install"]
    assert cmd[cmd.index("--requirement") + 1] == str(req)
    assert cmd[cmd.index("--target") + 1] == str(layer / "python")
    assert cmd[cmd.index("--python-version") + 1] == build_layer.PYTHON_VERSION
    assert cmd.count("--platform") == 2
    assert "manylinux_2_28_aarch64" in cmd
    assert "--only-binary=:all:" in cmd
    assert "--no-deps" in cmd
    expected = hashlib.sha256(build_layer.PYTHON_VERSION.encode() + req.read_bytes()).hexdigest()
    assert (layer / build_layer.MARKER_NAME).read_text() == expected


def test_second_build_with_same_requirements_is_skipped(
    calls: list[list[str]], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    req = _requirements(tmp_path)
    build_layer.build("base", req)
    build_layer.build("base", req)

    assert len(calls) == 1
    assert "is up to date" in capsys.readouterr().out


def test_changed_requirements_rebuild_and_clean_old_layer(calls: list[list[str]], tmp_path: Path) -> None:
    req = _requirements(tmp_path)
    layer = build_layer.build("base", req)
    stale = layer / "python" / "old_pkg.py"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("x", encoding="utf-8")

    req.write_text("requests==2.1.0\n", encoding="utf-8")
    build_layer.build("base", req)

    assert len(calls) == 2
    assert not stale.exists()


def test_python_version_change_rebuilds(
    calls: list[list[str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    req = _requirements(tmp_path)
    build_layer.build("base", req)
    monkeypatch.setattr(build_layer, "PYTHON_VERSION", "3.15")
    build_layer.build("base", req)

    assert len(calls) == 2
    assert calls[1][calls[1].index("--python-version") + 1] == "3.15"


def test_pip_failure_becomes_a_build_error_and_leaves_no_marker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(build_layer, "LAYERS_DIR", tmp_path / "layers")

    def failing(cmd: list[str], **kwargs: Any) -> None:
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(sp, "run", failing)
    with pytest.raises(build_layer.BuildError, match=r"pip install failed for layer 'base' \(exit code 1\)"):
        build_layer.build("base", _requirements(tmp_path))
    assert not (tmp_path / "layers" / "base" / build_layer.MARKER_NAME).exists()


def test_main_builds_with_an_absolute_requirements_file(calls: list[list[str]], tmp_path: Path) -> None:
    assert build_layer.main(["base", str(_requirements(tmp_path))]) == 0
    assert len(calls) == 1


def test_main_reports_a_pip_failure_without_the_command_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(build_layer, "LAYERS_DIR", tmp_path / "layers")

    def failing(cmd: list[str], **kwargs: Any) -> None:
        raise subprocess.CalledProcessError(2, cmd)

    monkeypatch.setattr(sp, "run", failing)
    assert build_layer.main(["base", str(_requirements(tmp_path))]) == 1
    err = capsys.readouterr().err
    assert "exit code 2" in err
    assert "--requirement" not in err


def test_main_reports_an_unreadable_requirements_file_by_type_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(build_layer, "LAYERS_DIR", tmp_path / "layers")
    missing = tmp_path / "missing-requirements.txt"
    assert build_layer.main(["base", str(missing)]) == 1
    err = capsys.readouterr().err
    assert "FileNotFoundError" in err
    assert "missing-requirements" not in err


def test_relative_requirements_resolve_against_the_repository_then_aws(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo, aws = tmp_path / "repo", tmp_path / "repo" / "aws"
    aws.mkdir(parents=True)
    (repo / "only-repo.txt").write_text("x", encoding="utf-8")
    (aws / "only-aws.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(build_layer, "REPO_ROOT", repo)
    monkeypatch.setattr(build_layer, "AWS_ROOT", aws)
    assert build_layer.resolve_requirements(Path("only-repo.txt")) == repo / "only-repo.txt"
    assert build_layer.resolve_requirements(Path("only-aws.txt")) == aws / "only-aws.txt"
    assert build_layer.resolve_requirements(Path("nowhere.txt")) == repo / "nowhere.txt"

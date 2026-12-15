"""Lambda packaging: handler plus calculator_core copied to the build directory."""

from __future__ import annotations

from pathlib import Path

import pytest

import package_lambda


@pytest.fixture
def tree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    services = tmp_path / "services"
    core = tmp_path / "core"
    (services / "calc-add").mkdir(parents=True)
    (services / "calc-add" / "handler.py").write_text("H", encoding="utf-8")
    (services / "calc-add" / "__pycache__").mkdir()
    (services / "calc-add" / "__pycache__" / "handler.pyc").write_text("c", encoding="utf-8")
    (services / "calc-add" / "calculator_core").mkdir()
    (services / "calc-add" / "calculator_core" / "stale.py").write_text("s", encoding="utf-8")
    core.mkdir()
    (core / "__init__.py").write_text("core", encoding="utf-8")
    monkeypatch.setattr(package_lambda, "SERVICES_DIR", services)
    monkeypatch.setattr(package_lambda, "CORE_DIR", core)
    monkeypatch.setattr(package_lambda, "BUILD_DIR", tmp_path / "build")
    return tmp_path


def test_package_copies_handler_and_core_without_noise(tree: Path) -> None:
    target = package_lambda.package("calc-add")

    assert target == tree / "build" / "calc-add"
    assert (target / "handler.py").read_text() == "H"
    assert (target / "calculator_core" / "__init__.py").read_text() == "core"
    assert not (target / "__pycache__").exists()
    assert not (target / "calculator_core" / "stale.py").exists()


def test_package_replaces_previous_build(tree: Path) -> None:
    target = package_lambda.package("calc-add")
    leftover = target / "leftover.txt"
    leftover.write_text("x", encoding="utf-8")

    package_lambda.package("calc-add")

    assert not leftover.exists()
    assert (target / "handler.py").is_file()


def test_unknown_service_exits_with_message(tree: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        package_lambda.package("nope")
    assert "Service 'nope' not found" in str(exc.value)
    assert not (tree / "build").exists()

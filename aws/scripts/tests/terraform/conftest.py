"""Shared fixtures of the HCL control tests.

Two kinds of test live in ``test_tf_controls.py``: fixture tests (each check runs on a clean fixture tree and on a
planted-defect fixture tree) and tree-level tests (the same checks on the real ``aws/terraform`` tree).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


@pytest.fixture(scope="session")
def tree_root(repo_root: Path) -> Path:
    """Real Terraform tree (holds ``modules/`` and ``environments/``)."""
    return repo_root / "aws" / "terraform"


@pytest.fixture(scope="session")
def terraform_fixtures() -> Path:
    return Path(__file__).resolve().parents[1] / "fixtures" / "terraform"


@pytest.fixture(scope="session")
def clean_tree(terraform_fixtures: Path) -> Path:
    return terraform_fixtures / "clean"


@pytest.fixture(scope="session")
def planted(terraform_fixtures: Path) -> Path:
    return terraform_fixtures / "planted"


@pytest.fixture(scope="session")
def repo_name(repo_root: Path) -> str:
    """Repository name from the remote, falling back to the folder name."""
    try:
        url = subprocess.run(  # noqa: S603
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()
    except OSError, subprocess.SubprocessError:
        return repo_root.name
    name = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return name.removesuffix(".git") or repo_root.name

"""Offline tests of the install_actionlint.sh and no_identifiers.sh CI scripts (spec 002, 5.4)."""

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

CI_DIR = Path(__file__).resolve().parents[1] / "ci"
INSTALL = CI_DIR / "install_actionlint.sh"
SCAN = CI_DIR / "no_identifiers.sh"
VERSION = "9.9.9"
TARBALL = f"actionlint_{VERSION}_linux_amd64.tar.gz"
# Obviously fake account ids: the first is allowed by value, the second is not.
ALLOWED_ID = "123456789012"
PLANTED_ID = "210987654321"
AREAS = ("aws/cloudformation", ".github/workflows", "docs")


def _release(directory: Path) -> str:
    """Write a fake release tarball into directory and return its SHA-256."""
    payload = b"#!/bin/sh\necho fake actionlint\n"
    info = tarfile.TarInfo("actionlint")
    info.size = len(payload)
    info.mode = 0o755
    path = directory / TARBALL
    with tarfile.open(path, "w:gz") as archive:
        archive.addfile(info, io.BytesIO(payload))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _install(release: Path, sha256: str, target: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "ACTIONLINT_BASE_URL": release.as_uri()}
    return subprocess.run(  # noqa: S603 - fixed argument list, no shell
        ["bash", str(INSTALL), VERSION, sha256, str(target)],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_matching_checksum_installs_the_binary(tmp_path: Path) -> None:
    release = tmp_path / "release"
    release.mkdir()
    target = tmp_path / "bin"

    result = _install(release, _release(release), target)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (target / "actionlint").is_file()


def test_tampered_tarball_installs_nothing(tmp_path: Path) -> None:
    release = tmp_path / "release"
    release.mkdir()
    pinned = _release(release)
    (release / TARBALL).write_bytes(b"tampered")
    target = tmp_path / "bin"

    result = _install(release, pinned, target)

    assert result.returncode == 1
    assert "Checksum mismatch" in result.stdout
    assert not target.exists()


@pytest.mark.parametrize("bad", ["", "abc", "A" * 64, "g" * 64, "0" * 63, "0" * 65])
def test_malformed_checksum_is_rejected_before_any_download(tmp_path: Path, bad: str) -> None:
    release = tmp_path / "missing-release"
    target = tmp_path / "bin"

    result = _install(release, bad, target)

    assert result.returncode == 1
    assert not target.exists()


def test_unreachable_release_installs_nothing(tmp_path: Path) -> None:
    release = tmp_path / "empty-release"
    release.mkdir()
    target = tmp_path / "bin"

    result = _install(release, "0" * 64, target)

    assert result.returncode != 0
    assert "Checksum mismatch" not in result.stdout
    assert not target.exists()


@pytest.mark.parametrize(
    ("args", "needle"),
    [([], "version"), (["1.0.0"], "expected SHA-256"), (["1.0.0", "0" * 64], "target directory")],
)
def test_missing_arguments_are_refused_with_the_usage_hint(args: list[str], needle: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        ["bash", str(INSTALL), *args],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 1
    assert needle in result.stderr


def _scan(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argument list, no shell
        ["bash", str(SCAN)],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """An otherwise empty repository with every scanned area present."""
    for area in AREAS:
        (tmp_path / area).mkdir(parents=True)
    return tmp_path


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8")


def test_clean_tree_passes(tree: Path) -> None:
    _write(tree, "aws/cloudformation/templates/a.yaml", "Value: !Ref Param")

    result = _scan(tree)

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_repository_tree_is_clean() -> None:
    root = Path(__file__).resolve().parents[2]

    result = _scan(root)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("relative", "text"),
    [
        ("aws/cloudformation/templates/x.yaml", f"Value: {PLANTED_ID}"),
        ("aws/cloudformation/parameters/x.json", f'{{"Account": "{PLANTED_ID}"}}'),
        ("aws/cloudformation/samconfig.toml", f'account = "{PLANTED_ID}"'),
        (".github/workflows/x.yml", f"run: echo {PLANTED_ID}"),
        ("docs/x.md", f"The account is {PLANTED_ID}."),
        ("aws/cloudformation/templates/g.yaml", f"Value: acct{PLANTED_ID}"),
        ("docs/near.md", "A near miss of a fake id: 123456789013"),
        ("docs/mixed.md", f"{ALLOWED_ID} next to {PLANTED_ID}"),
        ("aws/cloudformation/templates/a.yaml", f"Resource: arn:aws:iam::{PLANTED_ID}:role/x"),
        (".github/workflows/y.yml", f"role: arn:aws-us-gov:sns:us-east-2:{PLANTED_ID}:t"),
        ("aws/cloudformation/templates/b.yaml", "Resource: arn:aws:s3:::example-bucket"),
        ("aws/cloudformation/templates/c.yaml", 'Resource: !Sub "arn:${AWS::Partition}:s3:::b"'),
        ("docs/sub/no_identifiers.sh", f"X={PLANTED_ID}"),
    ],
)
def test_planted_identifier_fails(tree: Path, relative: str, text: str) -> None:
    _write(tree, relative, text)

    result = _scan(tree)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "found" in result.stdout


def test_family_fake_ids_and_patterns_pass(tree: Path) -> None:
    for fake in (
        "000000000000",
        ALLOWED_ID,
        "999999999999",
        "999988887777",
        "555555555555",
        "111122223333",
    ):
        _write(tree, f"docs/{fake}.md", f"ID={fake} A=arn:aws:iam::{fake}:role/x")
    _write(tree, "aws/cloudformation/a.yaml", 'AllowedPattern: "^arn:aws:iam::[0-9]{12}:role/x$"')
    _write(tree, "docs/hash.txt", "zh:" + "0123456789abcdef" * 4)

    result = _scan(tree)

    assert result.returncode == 0, result.stdout + result.stderr


def test_missing_area_fails_instead_of_passing(tree: Path) -> None:
    shutil.rmtree(tree / "docs")

    result = _scan(tree)

    assert result.returncode == 1
    assert "missing path or grep error" in result.stdout

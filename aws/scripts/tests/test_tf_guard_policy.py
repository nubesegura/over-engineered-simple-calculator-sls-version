"""Guard policy digest, its pinned value and the pull request label gate."""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import pytest

import tf_guard as guard

EVENTS = Path(__file__).parent / "fixtures" / "pr_events"
POLICY_FILES = ("allowlist.json", "denylist.json", "destroy-types.json")


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    """A private copy of the policy files and the guard code, to change one at a time."""
    for name in POLICY_FILES:
        shutil.copy(guard.GUARD_DIR / name, tmp_path / name)
    shutil.copy(guard.GUARD_CODE_FILE, tmp_path / "tf_guard.py")
    return tmp_path


def digest_of(folder: Path) -> str:
    return guard.policy_digest(
        folder / "allowlist.json", folder / "denylist.json", folder / "destroy-types.json", folder / "tf_guard.py"
    )


def test_the_pinned_digest_matches_the_guard_files() -> None:
    pinned = guard.POLICY_DIGEST_FILE.read_text(encoding="utf-8").strip()
    assert pinned == guard.policy_digest(), (
        "update aws/terraform/guard/POLICY_DIGEST (python aws/scripts/tf_guard.py digest)"
    )


def test_unchanged_copies_give_the_same_digest(copy: Path) -> None:
    assert digest_of(copy) == guard.policy_digest()


@pytest.mark.parametrize("name", [*POLICY_FILES, "tf_guard.py"])
def test_each_file_changed_alone_changes_the_digest(copy: Path, name: str) -> None:
    path = copy / name
    if name.endswith(".py"):
        path.write_bytes(path.read_bytes() + b"\n# changed\n")
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["note"] = "changed"
        path.write_text(json.dumps(data), encoding="utf-8")
    assert digest_of(copy) != guard.policy_digest()


def test_formatting_only_changes_keep_the_digest(copy: Path) -> None:
    path = copy / "denylist.json"
    path.write_text(path.read_text(encoding="utf-8").rstrip() + "\n\n", encoding="utf-8")
    assert digest_of(copy) == guard.policy_digest()


def test_an_unreadable_policy_file_is_an_error(copy: Path) -> None:
    (copy / "denylist.json").unlink()
    with pytest.raises(guard.GuardRefusedError):
        digest_of(copy)
    (copy / "tf_guard.py").unlink()
    (copy / "denylist.json").write_text("{}", encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError):
        digest_of(copy)


def test_the_digest_command_prints_the_hex_digest() -> None:
    lines: list[str] = []
    assert guard.main(["digest"], out=lines.append) == 0
    assert lines == [guard.policy_digest()]


GUARD_FILE = "aws/terraform/guard/allowlist.json"


def run_gate(event: str, changed: list[str]) -> tuple[int, list[str]]:
    lines: list[str] = []
    stdin = io.BytesIO("\n".join(changed).encode())
    code = guard.main(["label-gate", "--event", str(EVENTS / event)], stdin=stdin, out=lines.append)
    return code, lines


@pytest.mark.parametrize(
    "changed", [[GUARD_FILE], ["aws/scripts/tf_guard.py"], ["README.md", "aws/terraform/guard/POLICY_DIGEST"]]
)
def test_label_present_passes_a_guard_diff(changed: list[str]) -> None:
    assert run_gate("label_present.json", changed)[0] == 0


@pytest.mark.parametrize("event", ["label_absent.json", "no_labels.json"])
@pytest.mark.parametrize(
    "changed", [[GUARD_FILE], ["aws/scripts/tf_guard.py"], ["README.md", "aws/terraform/guard/POLICY_DIGEST"]]
)
def test_label_absent_fails_a_guard_diff(event: str, changed: list[str]) -> None:
    code, lines = run_gate(event, changed)
    assert code == 1
    assert "guard-change" in lines[0]


@pytest.mark.parametrize("event", ["label_present.json", "label_absent.json", "no_labels.json"])
def test_an_untouched_guard_needs_no_label(event: str) -> None:
    changed = [
        "aws/scripts/tf_guard_other.py",
        "aws/terraform/modules/x/main.tf",
        "aws/scripts/tests/test_tf_guard.py",
        "",
    ]
    assert run_gate(event, changed)[0] == 0


def test_a_non_pull_request_event_is_unusable() -> None:
    assert run_gate("push_event.json", [GUARD_FILE])[0] == 2


def test_a_missing_event_file_is_unusable() -> None:
    lines: list[str] = []
    code = guard.main(["label-gate", "--event", str(EVENTS / "missing.json")], stdin=io.BytesIO(b""), out=lines.append)
    assert code == 2


def test_labels_that_are_not_a_list_are_unusable() -> None:
    with pytest.raises(guard.GuardRefusedError):
        guard.label_violation({"pull_request": {"labels": "x"}}, [GUARD_FILE])

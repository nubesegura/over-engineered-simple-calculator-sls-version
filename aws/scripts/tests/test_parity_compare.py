"""Tests of the parity comparison: accepted differences are ignored, every other difference fails."""

from __future__ import annotations

import copy
import json
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import parity_compare as pc

FIXTURES = Path(__file__).parent / "fixtures" / "parity"
CFN = FIXTURES / "compare_cfn.json"
TF = FIXTURES / "compare_tf.json"


def _load(path: Path) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _write(tmp_path: Path, name: str, data: object) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _run(tmp_path: Path, terraform: list[dict[str, Any]], cfn: list[dict[str, Any]] | None = None) -> int:
    a = _write(tmp_path, "a.json", cfn if cfn is not None else _load(CFN))
    b = _write(tmp_path, "b.json", terraform)
    return pc.main([str(a), str(b)])


def _find(items: list[dict[str, Any]], rtype: str) -> dict[str, Any]:
    return next(item for item in items if item["type"] == rtype)


def test_identical_inventories_pass(tmp_path: Path) -> None:
    assert _run(tmp_path, _load(CFN)) == 0


def test_every_accepted_difference_is_ignored(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(tmp_path, _load(TF)) == 0
    assert "0 unaccepted" in capsys.readouterr().out


def test_without_the_rules_the_same_inventories_fail(tmp_path: Path) -> None:
    rules = _write(tmp_path, "rules.json", {"rules": []})
    a, b = _write(tmp_path, "a.json", _load(CFN)), _write(tmp_path, "b.json", _load(TF))
    assert pc.main([str(a), str(b), "--accepted", str(rules)]) == 1


@pytest.mark.parametrize(
    ("rtype", "mutate", "expected"),
    [
        ("cloudwatch_alarm", lambda i: i["attributes"].update(Threshold=10), "Threshold"),
        ("iam_role", lambda i: i["attributes"].pop("permissions_boundary"), "permissions_boundary"),
        (
            "sqs_queue",
            lambda i: i["attributes"]["RedrivePolicy"].update(maxReceiveCount=5),
            "RedrivePolicy.maxReceiveCount",
        ),
        ("lambda_function", lambda i: i["attributes"].update(Timeout=30), "Timeout"),
        (
            "lambda_function",
            lambda i: i["attributes"]["alias_policy"]["Statement"][0].update(Principal="x"),
            "alias_policy.Statement.0.Principal",
        ),
        ("cloudwatch_alarm", lambda i: i["tags"].pop("env-type"), "tags.env-type"),
        ("cloudwatch_alarm", lambda i: i["tags"].update({"env-type": "prod"}), "tags.env-type"),
    ],
)
def test_unlisted_difference_fails_and_is_listed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    rtype: str,
    mutate: Any,
    expected: str,
) -> None:
    terraform = _load(TF)
    mutate(_find(terraform, rtype))
    assert _run(tmp_path, terraform) == 1
    out = capsys.readouterr().out
    assert expected in out and "A=" in out and "B=" in out


def test_missing_mandatory_tag_fails_even_when_cfn_lacks_it_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfn, terraform = _load(CFN), _load(TF)
    for items in (cfn, terraform):
        _find(items, "cloudwatch_alarm")["tags"].pop("app-name")
    assert _run(tmp_path, terraform, cfn) == 1
    assert "tags.app-name" in capsys.readouterr().out


def test_tag_superset_is_accepted(tmp_path: Path) -> None:
    terraform = _load(CFN)
    _find(terraform, "sqs_queue")["tags"]["extra"] = "value"
    assert _run(tmp_path, terraform) == 0


def test_extra_resource_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    terraform = _load(TF)
    extra = copy.deepcopy(_find(terraform, "sqs_queue"))
    extra["name"] = "calc-dev-surplus"
    terraform.append(extra)
    assert _run(tmp_path, terraform) == 1
    assert "calc-dev-surplus" in capsys.readouterr().out


def test_missing_resource_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    terraform = [item for item in _load(TF) if item["type"] != "iam_role"]
    assert _run(tmp_path, terraform) == 1
    assert "iam_role" in capsys.readouterr().out


def test_missing_attribute_is_shown_as_absent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    terraform = _load(TF)
    del _find(terraform, "cloudwatch_alarm")["attributes"]["Period"]
    assert _run(tmp_path, terraform) == 1
    assert "<absent>" in capsys.readouterr().out


def test_wildcard_and_prefix_rules(tmp_path: Path) -> None:
    rules = _write(
        tmp_path,
        "rules.json",
        {"rules": [{"id": "T", "kind": "attribute", "type": "*", "path": "RedrivePolicy.*", "reason": "r"}]},
    )
    terraform = _load(CFN)
    _find(terraform, "sqs_queue")["attributes"]["RedrivePolicy"]["maxReceiveCount"] = 9
    a, b = _write(tmp_path, "a.json", _load(CFN)), _write(tmp_path, "b.json", terraform)
    assert pc.main([str(a), str(b), "--accepted", str(rules)]) == 0


def test_shipped_rules_cover_ad1_to_ad8() -> None:
    ids = {raw["id"] for raw in json.loads(pc.DEFAULT_ACCEPTED.read_text(encoding="utf-8"))["rules"]}
    assert ids == {f"AD-{n}" for n in range(1, 9)}
    assert pc.load_rules(pc.DEFAULT_ACCEPTED)


@pytest.mark.parametrize(
    "rules",
    [
        {"rules": [{"id": "X", "kind": "attribute", "type": "*", "path": "a", "reason": "r", "extra": "k"}]},
        {"rules": [{"id": "X", "kind": "unknown", "reason": "r"}]},
        {"rules": [{"id": "X", "kind": "attribute", "type": "*", "reason": "r"}]},
        {"rules": [{"id": "X", "kind": "tag", "type": "*", "reason": "r"}]},
        {"rules": [{"id": "X", "kind": "process", "reason": ""}]},
        {"rules": [], "other": 1},
        {"rules": ["text"]},
        [],
    ],
)
def test_loader_rejects_invalid_rules(tmp_path: Path, rules: object) -> None:
    with pytest.raises(pc.InputError):
        pc.load_rules(_write(tmp_path, "rules.json", rules))


@pytest.mark.parametrize(
    "inventory",
    [
        {"not": "a list"},
        [{"type": "t", "name": "n", "attributes": {}}],
        [{"type": "t", "name": "n", "attributes": [], "tags": {}}],
        [
            {"type": "t", "name": "n", "attributes": {}, "tags": {}},
            {"type": "t", "name": "n", "attributes": {}, "tags": {}},
        ],
    ],
)
def test_loader_rejects_invalid_inventory(tmp_path: Path, inventory: object) -> None:
    with pytest.raises(pc.InputError):
        pc.load_inventory(_write(tmp_path, "inv.json", inventory))


def test_invalid_input_exits_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert pc.main([str(bad), str(CFN)]) == 2
    assert pc.main([str(tmp_path / "missing.json"), str(CFN)]) == 2
    assert "error:" in capsys.readouterr().err


SNAPSHOT = FIXTURES / "snapshot_cfn_dev.json"


def test_real_snapshot_compared_with_itself_passes(tmp_path: Path) -> None:
    assert _run(tmp_path, _load(SNAPSHOT), _load(SNAPSHOT)) == 0


def _lower_period(item: dict[str, Any]) -> None:
    item["attributes"]["Period"] = 1


def _drop_boundary(item: dict[str, Any]) -> None:
    del item["attributes"]["permissions_boundary"]


def _drop_repo_tag(item: dict[str, Any]) -> None:
    del item["tags"]["repo-name"]


@pytest.mark.parametrize(
    ("rtype", "mutate", "expected"),
    [
        ("cloudwatch_alarm", _lower_period, "Period"),
        ("iam_role", _drop_boundary, "permissions_boundary"),
        ("iam_role", _drop_repo_tag, "tags.repo-name"),
    ],
)
def test_real_snapshot_with_planted_defect_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    rtype: str,
    mutate: Callable[[dict[str, Any]], None],
    expected: str,
) -> None:
    broken = _load(SNAPSHOT)
    mutate(_find(broken, rtype))
    assert _run(tmp_path, broken, _load(SNAPSHOT)) == 1
    assert expected in capsys.readouterr().out


def _zip(
    path: Path, files: dict[str, bytes], date: tuple[int, int, int, int, int, int] = (2020, 1, 1, 0, 0, 0)
) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, date_time=date), data)
        archive.writestr(zipfile.ZipInfo("pkg/", date_time=date), b"")
    return path


def _manifest_run(tmp_path: Path, a: object, b: object) -> int:
    inventory = _write(tmp_path, "inv.json", _load(CFN))
    first = a if isinstance(a, Path) else _write(tmp_path, "ma.json", a)
    second = b if isinstance(b, Path) else _write(tmp_path, "mb.json", b)
    return pc.main([str(inventory), str(inventory), "--package-manifests", str(first), str(second)])


def test_manifest_from_zip_ignores_metadata_and_order(tmp_path: Path) -> None:
    one = _zip(tmp_path / "one.zip", {"b.py": b"B", "a.py": b"A"})
    two = _zip(tmp_path / "two.zip", {"a.py": b"A", "b.py": b"B"}, date=(2024, 5, 6, 7, 8, 10))
    manifest = pc.build_manifest(one)
    assert list(manifest) == ["a.py", "b.py"]
    assert manifest == pc.build_manifest(two)
    assert _manifest_run(tmp_path, one, two) == 0


def test_equal_manifests_pass(tmp_path: Path) -> None:
    assert _manifest_run(tmp_path, {"a.py": "h1"}, {"a.py": "h1"}) == 0


def test_manifest_changed_missing_and_extra_files_fail(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = {"a.py": "h1", "b.py": "h2"}
    assert _manifest_run(tmp_path, base, {"a.py": "hX", "b.py": "h2"}) == 1
    assert _manifest_run(tmp_path, base, {"a.py": "h1"}) == 1
    assert _manifest_run(tmp_path, base, {**base, "c.py": "h3"}) == 1
    out = capsys.readouterr().out
    assert "package a.py" in out and "package b.py" in out and "package c.py" in out


def test_manifest_difference_does_not_print_file_contents(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one = _zip(tmp_path / "one.zip", {"a.py": b"top-secret-one"})
    two = _zip(tmp_path / "two.zip", {"a.py": b"top-secret-two"})
    assert _manifest_run(tmp_path, one, two) == 1
    assert "top-secret" not in capsys.readouterr().out


@pytest.mark.parametrize("manifest", [["a"], {"a.py": 1}, {"a.py": "h", "b.py": None}])
def test_bad_manifest_exits_two(tmp_path: Path, manifest: object) -> None:
    assert _manifest_run(tmp_path, manifest, {"a.py": "h"}) == 2


def test_bad_zip_exits_two(tmp_path: Path) -> None:
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    assert _manifest_run(tmp_path, broken, {"a.py": "h"}) == 2

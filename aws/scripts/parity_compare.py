#!/usr/bin/env python3
"""Compare two normalized inventories (CloudFormation A, Terraform B) and fail on every unaccepted difference.

Usage: python parity_compare.py <inventory A> <inventory B> [--accepted parity_accepted_differences.json]
Optional: --package-manifests A B compares the file content of two packages (AD-5), each a manifest
{relative path: sha256} in JSON or a .zip file the manifest is built from (zip metadata and order are ignored).
Exit code 0 when every difference is accepted, 1 when one is not, 2 when an input or the rules file is invalid.
No AWS call is made; the inventories are already masked.

Inventory: a JSON list of objects {type, name, attributes, tags}. Resources are matched by (type, name).
Attributes are flattened to dotted paths (list items by index). The accepted-differences file holds match rules:
  attribute: ignore the attributes at `path` (segments, "*" matches one segment, a prefix covers its subtree)
             of resources of `type` ("*" for any) and optional exact `name`;
  tag:       ignore tags by `tag_key` or `tag_prefix` on resources of `type`;
  process:   documents a difference that is not part of any resource (no effect on the comparison).
Tags: B may hold more tags than A; any resource with tags must carry the five mandatory tags in B.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_ACCEPTED = Path(__file__).resolve().parent / "parity_accepted_differences.json"
MANDATORY_TAGS = ("team-owner", "project-name", "app-name", "repo-name", "env-type")
ABSENT = "<absent>"
INVENTORY_KEYS = {"type", "name", "attributes", "tags"}
RULE_KEYS = {
    "attribute": ({"id", "kind", "type", "path", "reason"}, {"name"}),
    "tag": ({"id", "kind", "type", "reason"}, {"tag_key", "tag_prefix"}),
    "process": ({"id", "kind", "reason"}, set()),
}


class InputError(Exception):
    """An inventory or the accepted-differences file is malformed."""


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    type: str = "*"
    name: str | None = None
    path: tuple[str, ...] = ()
    tag_key: str | None = None
    tag_prefix: str | None = None


@dataclass(frozen=True)
class Difference:
    type: str
    name: str
    attribute: str
    a: Any
    b: Any

    def render(self) -> str:
        return f"{self.type} {self.name} {self.attribute}: A={json.dumps(self.a)} B={json.dumps(self.b)}"


def _parse_rule(raw: object, index: int) -> Rule:
    if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str):
        raise InputError(f"rule {index}: an object with a string 'kind' is required")
    kind = raw["kind"]
    if kind not in RULE_KEYS:
        raise InputError(f"rule {index}: unknown kind {kind!r}")
    required, optional = RULE_KEYS[kind]
    unknown = set(raw) - required - optional
    if unknown:
        raise InputError(f"rule {index}: unknown key(s) {sorted(unknown)}")
    missing = required - set(raw)
    if missing:
        raise InputError(f"rule {index}: missing key(s) {sorted(missing)}")
    if not all(isinstance(raw[key], str) and raw[key] for key in required | (optional & set(raw))):
        raise InputError(f"rule {index}: every value must be a non-empty string")
    if kind == "tag" and len(optional & set(raw)) != 1:
        raise InputError(f"rule {index}: exactly one of tag_key or tag_prefix is required")
    return Rule(
        id=raw["id"],
        kind=kind,
        type=raw.get("type", "*"),
        name=raw.get("name"),
        path=tuple(raw["path"].split(".")) if "path" in raw else (),
        tag_key=raw.get("tag_key"),
        tag_prefix=raw.get("tag_prefix"),
    )


def load_rules(path: Path) -> list[Rule]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InputError(f"accepted differences {path.name}: {error}") from error
    if not isinstance(data, dict) or set(data) != {"rules"} or not isinstance(data["rules"], list):
        raise InputError("accepted differences: expected an object with a single 'rules' list")
    return [_parse_rule(raw, index) for index, raw in enumerate(data["rules"])]


def load_inventory(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InputError(f"inventory {path.name}: {error}") from error
    if not isinstance(data, list):
        raise InputError(f"inventory {path.name}: expected a JSON list")
    resources: dict[tuple[str, str], dict[str, Any]] = {}
    for item in data:
        valid = (
            isinstance(item, dict)
            and set(item) == INVENTORY_KEYS
            and isinstance(item["type"], str)
            and isinstance(item["name"], str)
            and isinstance(item["attributes"], dict)
            and isinstance(item["tags"], dict)
        )
        if not valid:
            raise InputError(f"inventory {path.name}: every item needs exactly type, name, attributes, tags")
        key = (item["type"], item["name"])
        if key in resources:
            raise InputError(f"inventory {path.name}: duplicate resource {key[0]} {key[1]}")
        resources[key] = item
    return resources


def flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict) and value:
        pairs = [(str(key), item) for key, item in value.items()]
    elif isinstance(value, list) and value:
        pairs = [(str(index), item) for index, item in enumerate(value)]
    else:
        return {prefix: value}
    flat: dict[str, Any] = {}
    for key, item in pairs:
        flat.update(flatten(item, f"{prefix}.{key}" if prefix else key))
    return flat


def _applies(rule: Rule, rtype: str, name: str) -> bool:
    return rule.type in ("*", rtype) and rule.name in (None, name)


def _path_ignored(path: str, rules: list[Rule], rtype: str, name: str) -> bool:
    segments = path.split(".")
    for rule in rules:
        if rule.kind != "attribute" or not _applies(rule, rtype, name) or len(rule.path) > len(segments):
            continue
        if all(want in ("*", got) for want, got in zip(rule.path, segments, strict=False)):
            return True
    return False


def _tag_ignored(key: str, rules: list[Rule], rtype: str, name: str) -> bool:
    return any(
        rule.kind == "tag"
        and _applies(rule, rtype, name)
        and (key == rule.tag_key or (rule.tag_prefix is not None and key.startswith(rule.tag_prefix)))
        for rule in rules
    )


def _compare_attributes(
    rtype: str, name: str, a: dict[str, Any], b: dict[str, Any], rules: list[Rule]
) -> list[Difference]:
    flat_a, flat_b = flatten(a), flatten(b)
    found = []
    for path in sorted(set(flat_a) | set(flat_b)):
        left, right = flat_a.get(path, ABSENT), flat_b.get(path, ABSENT)
        if left != right and not _path_ignored(path, rules, rtype, name):
            found.append(Difference(rtype, name, path, left, right))
    return found


def _compare_tags(rtype: str, name: str, a: dict[str, Any], b: dict[str, Any], rules: list[Rule]) -> list[Difference]:
    tags_a = {k: v for k, v in a.items() if not _tag_ignored(k, rules, rtype, name)}
    tags_b = {k: v for k, v in b.items() if not _tag_ignored(k, rules, rtype, name)}
    found = [
        Difference(rtype, name, f"tags.{key}", tags_a[key], tags_b.get(key, ABSENT))
        for key in sorted(tags_a)
        if tags_b.get(key, ABSENT) != tags_a[key]
    ]
    if tags_a or tags_b:
        found.extend(
            Difference(rtype, name, f"tags.{key}", tags_a.get(key, ABSENT), ABSENT)
            for key in MANDATORY_TAGS
            if key not in tags_b and key not in tags_a
        )
    return found


def compare(
    inv_a: dict[tuple[str, str], dict[str, Any]], inv_b: dict[tuple[str, str], dict[str, Any]], rules: list[Rule]
) -> list[Difference]:
    found: list[Difference] = []
    for rtype, name in sorted(set(inv_a) | set(inv_b)):
        item_a, item_b = inv_a.get((rtype, name)), inv_b.get((rtype, name))
        if item_a is None or item_b is None:
            found.append(
                Difference(
                    rtype,
                    name,
                    "<resource>",
                    ABSENT if item_a is None else "present",
                    ABSENT if item_b is None else "present",
                )
            )
            continue
        found.extend(_compare_attributes(rtype, name, item_a["attributes"], item_b["attributes"], rules))
        found.extend(_compare_tags(rtype, name, item_a["tags"], item_b["tags"], rules))
    return found


def build_manifest(zip_path: Path) -> dict[str, str]:
    """Map every file of a zip to the sha256 of its content, in path order; metadata and directories are ignored."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = sorted(info.filename for info in archive.infolist() if not info.is_dir())
            return {name: hashlib.sha256(archive.read(name)).hexdigest() for name in names}
    except (OSError, zipfile.BadZipFile) as error:
        raise InputError(f"package {zip_path.name}: {error}") from error


def load_manifest(path: Path) -> dict[str, str]:
    if path.suffix == ".zip":
        return build_manifest(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InputError(f"manifest {path.name}: {error}") from error
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise InputError(f"manifest {path.name}: expected an object of path to sha256 text")
    return data


def compare_manifests(a: dict[str, str], b: dict[str, str]) -> list[Difference]:
    return [
        Difference("package", path, "sha256", a.get(path, ABSENT), b.get(path, ABSENT))
        for path in sorted(set(a) | set(b))
        if a.get(path) != b.get(path)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two normalized inventories.")
    parser.add_argument("inventory_a", type=Path, help="CloudFormation inventory")
    parser.add_argument("inventory_b", type=Path, help="Terraform inventory")
    parser.add_argument("--accepted", type=Path, default=DEFAULT_ACCEPTED)
    parser.add_argument("--package-manifests", nargs=2, type=Path, metavar=("A", "B"))
    args = parser.parse_args(argv)
    try:
        rules = load_rules(args.accepted)
        differences = compare(load_inventory(args.inventory_a), load_inventory(args.inventory_b), rules)
        if args.package_manifests:
            first, second = (load_manifest(path) for path in args.package_manifests)
            differences.extend(compare_manifests(first, second))
    except InputError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for difference in differences:
        print(difference.render())
    print(f"{len(differences)} unaccepted difference(s)")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())

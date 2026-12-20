"""Plan guard of the Terraform path (criteria 6.1, 6.2, 6.3, 6.5, 13.3 and 13.11, design section 4.2).

It reads `terraform show -json <unit>.tfplan` from a pipe and keeps only `resource_changes[].type`,
`.address` and `.change.actions`; every other field (`before`, `after`, `after_unknown`, `*_sensitive`,
`prior_state`, `configuration`, `variables`, `output_changes`) is never read, so no value can reach
the output. The summary holds the action, the address and the type of each resource.

Plain mode (deploy plans): `delete`, a replacement and `forget` are refused unless an entry of
`aws/terraform/guard/allowlist.json` matches the type, the exact address and the action `replace`.
The types of `denylist.json` are never allowed to be deleted, replaced or forgotten, and the types
of the removed pieces (design section 2) are refused in any action.

Destroy mode (destroy plans): every change must be a `delete` of a type of `destroy-types.json`, and
the addresses must be exactly the bound inventory passed in: an extra, a missing or a mistyped
address refuses the plan.

Usage (the plan comes from stdin):

    terraform show -json api.tfplan | python aws/scripts/tf_guard.py check
    terraform show -json api.destroy.tfplan | python aws/scripts/tf_guard.py check --destroy --inventory inventory.json
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from iac_common import AWS_ROOT, redact

GUARD_DIR = AWS_ROOT / "terraform" / "guard"
ALLOWLIST_FILE = GUARD_DIR / "allowlist.json"
DENYLIST_FILE = GUARD_DIR / "denylist.json"
DESTROY_TYPES_FILE = GUARD_DIR / "destroy-types.json"

POLICY_DIGEST_FILE = GUARD_DIR / "POLICY_DIGEST"
GUARD_CODE_FILE = Path(__file__).resolve()
GUARD_LABEL = "guard-change"
GUARD_PATH_PREFIX = "aws/terraform/guard/"
GUARD_CODE_PATH = "aws/scripts/tf_guard.py"

MAX_PLAN_BYTES = 64 * 1024 * 1024
MAX_CHANGES = 5000
MAX_REPORTED = 100
_ENTRY_KEYS = ("type", "address", "action", "reason")

# Types of the pieces removed from the Terraform tree (design section 2); they are owned by the account
# baseline, so a plan that holds one in any action is refused.
FORBIDDEN_TYPE_PATTERNS = (
    "aws_wafv2_web_acl",
    "aws_wafv2_web_acl_logging_configuration",
    "aws_backup_*",
    "aws_api_gateway_account",
    "aws_acm_certificate*",
    "aws_route53_record",
    "aws_route53_zone",
    "aws_s3_bucket*",
    "aws_cloudtrail*",
    "aws_config_*",
    "aws_guardduty_*",
    "aws_securityhub_*",
    "aws_iam_openid_connect_provider",
    "aws_iam_role_policy_attachment",
)

HARMLESS_ACTIONS = frozenset({"no-op", "read", "create", "update"})
REPLACE_ACTIONS = (("delete", "create"), ("create", "delete"))


class GuardRefusedError(Exception):
    """The plan was refused or an input is unusable; `violations` lists what is wrong, one entry each."""

    def __init__(self, violations: list[str]) -> None:
        super().__init__("; ".join(violations))
        self.violations = violations


@dataclass(frozen=True)
class Change:
    """The only three facts the guard keeps about a resource change."""

    type: str
    address: str
    actions: tuple[str, ...]


@dataclass(frozen=True)
class AllowEntry:
    type: str
    address: str


@dataclass(frozen=True)
class Policy:
    """The three policy files: allow-list, deny list and closed destroy-type list."""

    allowed: tuple[AllowEntry, ...]
    denied: frozenset[str]
    destroy_types: frozenset[str]


def _read_object(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GuardRefusedError([f"the guard policy file {path.name} cannot be read ({type(exc).__name__})"]) from exc
    if not isinstance(data, dict):
        raise GuardRefusedError([f"the guard policy file {path.name} is not a JSON object"])
    return data


def _type_list(path: Path) -> frozenset[str]:
    types = _read_object(path).get("types")
    if not isinstance(types, list) or not all(isinstance(t, str) and t for t in types):
        raise GuardRefusedError([f"the guard policy file {path.name} needs a list of type names in 'types'"])
    return frozenset(types)


def _allow_entries(path: Path) -> tuple[AllowEntry, ...]:
    entries = _read_object(path).get("entries")
    if not isinstance(entries, list):
        raise GuardRefusedError([f"the guard policy file {path.name} needs a list in 'entries'"])
    result: list[AllowEntry] = []
    for entry in entries:
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) and entry[k] for k in _ENTRY_KEYS):
            raise GuardRefusedError([f"an entry of {path.name} needs type, address, action and reason"])
        if entry["action"] != "replace":
            raise GuardRefusedError([f"an entry of {path.name} allows '{entry['action']}': only 'replace' is allowed"])
        result.append(AllowEntry(entry["type"], entry["address"]))
    return tuple(result)


def load_policy(
    allowlist: Path = ALLOWLIST_FILE, denylist: Path = DENYLIST_FILE, destroy_types: Path = DESTROY_TYPES_FILE
) -> Policy:
    """Read and check the policy files; any problem raises GuardRefusedError (nothing is allowed)."""
    policy = Policy(_allow_entries(allowlist), _type_list(denylist), _type_list(destroy_types))
    overlap = sorted({e.type for e in policy.allowed} & policy.denied)
    if overlap:
        raise GuardRefusedError([f"the allow-list holds denied types: {', '.join(overlap)}"])
    forbidden = sorted(e.type for e in policy.allowed if is_forbidden_type(e.type))
    if forbidden:
        raise GuardRefusedError([f"the allow-list holds forbidden types: {', '.join(forbidden)}"])
    return policy


def is_forbidden_type(resource_type: str) -> bool:
    """True for a type of the pieces removed from the tree (design section 2)."""
    return any(fnmatch.fnmatchcase(resource_type, pattern) for pattern in FORBIDDEN_TYPE_PATTERNS)


def parse_plan(document: Mapping[str, Any]) -> list[Change]:
    """Keep type, address and actions of each resource change; nothing else of the plan is read."""
    raw = document.get("resource_changes", [])
    if not isinstance(raw, list):
        raise GuardRefusedError(["the plan holds no list in resource_changes"])
    if len(raw) > MAX_CHANGES:
        raise GuardRefusedError([f"the plan holds more than {MAX_CHANGES} resource changes"])
    return [_parse_change(item) for item in raw]


def _parse_change(item: Any) -> Change:
    if not isinstance(item, Mapping):
        raise GuardRefusedError(["a resource change is not an object"])
    resource_type, address = item.get("type"), item.get("address")
    change = item.get("change")
    actions = change.get("actions") if isinstance(change, Mapping) else None
    if (
        not isinstance(resource_type, str)
        or not isinstance(address, str)
        or not isinstance(actions, list)
        or not all(isinstance(a, str) for a in actions)
        or not actions
    ):
        raise GuardRefusedError(["a resource change lacks a type, an address or actions"])
    return Change(resource_type, address, tuple(actions))


def read_plan(stream: Any, limit: int = MAX_PLAN_BYTES) -> list[Change]:
    """Parse the plan JSON from a binary stream (stdin), bounded in size."""
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise GuardRefusedError(["the plan is larger than the limit of the guard"])
    try:
        document = json.loads(data)
    except ValueError as exc:
        raise GuardRefusedError(["the plan is not valid JSON"]) from exc
    if not isinstance(document, dict):
        raise GuardRefusedError(["the plan is not a JSON object"])
    return parse_plan(document)


def action_name(actions: tuple[str, ...]) -> str:
    """One word for a list of actions: replace for the two replacement orders, else the actions joined."""
    return "replace" if actions in REPLACE_ACTIONS else "+".join(actions)


def _label(change: Change) -> str:
    return f"{action_name(change.actions)} {change.address} ({change.type})"


def plain_violations(changes: Sequence[Change], policy: Policy) -> list[str]:
    """The rule of plain mode, one entry per refused resource."""
    violations: list[str] = []
    for change in changes:
        if is_forbidden_type(change.type):
            violations.append(f"forbidden type: {_label(change)}")
        elif message := _action_violation(change, policy):
            violations.append(f"{message}: {_label(change)}")
    return violations


def _action_violation(change: Change, policy: Policy) -> str | None:
    actions = change.actions
    if set(actions) <= HARMLESS_ACTIONS and len(actions) == 1:
        return None
    if actions in REPLACE_ACTIONS:
        if change.type in policy.denied:
            return "replacement of a protected type"
        if AllowEntry(change.type, change.address) in policy.allowed:
            return None
        return "replacement is not allow-listed"
    if "forget" in actions:
        return "forget is not allowed"
    if actions == ("delete",):
        return "delete of a protected type" if change.type in policy.denied else "delete is not allowed"
    return "unknown action"


def destroy_violations(changes: Sequence[Change], inventory: Mapping[str, str], policy: Policy) -> list[str]:
    """The rule of destroy mode: only deletes, closed types, addresses equal to the bound inventory."""
    violations: list[str] = []
    seen: set[str] = set()
    for change in changes:
        if is_forbidden_type(change.type):
            violations.append(f"forbidden type: {_label(change)}")
        elif change.actions != ("delete",):
            violations.append(f"destroy plan holds a change that is not a delete: {_label(change)}")
        elif change.type not in policy.destroy_types:
            violations.append(f"type outside the destroy list: {_label(change)}")
        elif change.address not in inventory:
            violations.append(f"address outside the inventory: {_label(change)}")
        elif inventory[change.address] != change.type:
            violations.append(f"type differs from the inventory: {_label(change)}")
        elif change.address in seen:
            violations.append(f"address appears twice: {_label(change)}")
        seen.add(change.address)
    violations += [
        f"missing from the plan: {address} ({inventory[address]})" for address in sorted(set(inventory) - seen)
    ]
    return violations


def load_inventory(path: Path) -> dict[str, str]:
    """The bound inventory: a JSON list of objects with `type` and `address`; returns address -> type."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GuardRefusedError([f"the inventory cannot be read ({type(exc).__name__})"]) from exc
    if not isinstance(data, list):
        raise GuardRefusedError(["the inventory is not a JSON list"])
    inventory: dict[str, str] = {}
    for item in data:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("type"), str)
            or not isinstance(item.get("address"), str)
        ):
            raise GuardRefusedError(["an inventory entry needs a type and an address"])
        if item["address"] in inventory:
            raise GuardRefusedError(["the inventory repeats an address"])
        inventory[item["address"]] = item["type"]
    return inventory


def summary(changes: Sequence[Change]) -> list[str]:
    """One line per resource: action, address, type. No value of the plan is ever included."""
    return [redact(_label(change)) for change in sorted(changes, key=lambda c: (c.address, c.actions))]


def check(changes: Sequence[Change], policy: Policy, inventory: Mapping[str, str] | None = None) -> list[str]:
    """Violations of the plan: plain mode, or destroy mode when an inventory is given."""
    if inventory is None:
        return plain_violations(changes, policy)
    return destroy_violations(changes, inventory, policy)


def policy_digest(
    allowlist: Path = ALLOWLIST_FILE,
    denylist: Path = DENYLIST_FILE,
    destroy_types: Path = DESTROY_TYPES_FILE,
    code: Path = GUARD_CODE_FILE,
) -> str:
    """SHA-256 (hex) over the canonical JSON of the three policy files and the bytes of the guard code."""
    digest = hashlib.sha256()
    for path in (allowlist, denylist, destroy_types):
        canonical = json.dumps(_read_object(path), sort_keys=True, separators=(",", ":"))
        digest.update(f"{path.name}\0{canonical}\0".encode())
    try:
        digest.update(b"code\0" + code.read_bytes())
    except OSError as exc:
        raise GuardRefusedError([f"the guard code cannot be read ({type(exc).__name__})"]) from exc
    return digest.hexdigest()


def touches_guard(changed: Sequence[str]) -> bool:
    """True when any changed path belongs to the guard policy or the guard code."""
    return any(path.startswith(GUARD_PATH_PREFIX) or path == GUARD_CODE_PATH for path in changed)


def label_violation(event: Mapping[str, Any], changed: Sequence[str]) -> str | None:
    """Pull request gate: a diff that touches the guard needs the `guard-change` label."""
    pull_request = event.get("pull_request")
    if not isinstance(pull_request, dict):
        raise GuardRefusedError(["the event is not a pull request event"])
    labels = pull_request.get("labels", [])
    if not isinstance(labels, list):
        raise GuardRefusedError(["the pull request labels are not a list"])
    names = {label.get("name") for label in labels if isinstance(label, dict)}
    if touches_guard(changed) and GUARD_LABEL not in names:
        return f"the diff changes the guard policy or code: the pull request needs the label '{GUARD_LABEL}'"
    return None


def _run_label_gate(event_file: Path, stdin: Any, write: Any) -> int:
    try:
        event = json.loads(event_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        write(f"error: the event file cannot be read ({type(exc).__name__})")
        return 2
    changed = [line.strip() for line in stdin.read().decode("utf-8", "replace").splitlines() if line.strip()]
    try:
        violation = label_violation(event, changed)
    except GuardRefusedError as exc:
        for item in exc.violations:
            write(f"error: {item}")
        return 2
    if violation:
        write(f"REFUSED: {violation}")
        return 1
    write("guard label gate passed")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Plan guard of the Terraform path (plan JSON on stdin).")
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="check a plan read from stdin")
    check_parser.add_argument("--destroy", action="store_true", help="destroy mode (needs --inventory)")
    check_parser.add_argument("--inventory", type=Path, help="bound inventory (JSON list of type and address)")
    commands.add_parser("digest", help="print the digest of the guard policy and code")
    gate_parser = commands.add_parser("label-gate", help="check the PR label (changed paths on stdin)")
    gate_parser.add_argument("--event", type=Path, required=True, help="pull request event JSON")
    return parser


def main(argv: Sequence[str] | None = None, stdin: Any = None, out: Any = None) -> int:
    """Exit codes: 0 allowed, 1 refused, 2 unusable input."""
    args = _parser().parse_args(argv)
    stream = stdin if stdin is not None else sys.stdin.buffer
    write = out if out is not None else print
    if args.command == "label-gate":
        return _run_label_gate(args.event, stream, write)
    if args.command == "digest":
        try:
            write(policy_digest())
        except GuardRefusedError as exc:
            for violation in exc.violations:
                write(f"error: {violation}")
            return 2
        return 0
    try:
        if args.destroy != (args.inventory is not None):
            raise GuardRefusedError(["--destroy and --inventory go together"])
        policy = load_policy()
        inventory = load_inventory(args.inventory) if args.destroy else None
        changes = read_plan(stream)
    except GuardRefusedError as exc:
        for violation in exc.violations:
            write(f"error: {violation}")
        return 2
    violations = check(changes, policy, inventory)
    for line in summary(changes):
        write(line)
    for violation in violations[:MAX_REPORTED]:
        write(f"REFUSED: {redact(violation)}")
    if len(violations) > MAX_REPORTED:
        write(f"REFUSED: {len(violations) - MAX_REPORTED} more")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())

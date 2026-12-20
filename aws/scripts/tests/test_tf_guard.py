"""Tests of tf_guard.py on plan fixtures (no Terraform, no AWS access)."""

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

import tf_guard as guard

FIXTURES = Path(__file__).parent / "fixtures" / "plans"
DEPLOYMENT = ("aws_api_gateway_deployment", "module.rest_api.aws_api_gateway_deployment.this")
LAYER = ("aws_lambda_layer_version", "module.layer.aws_lambda_layer_version.this")
ASSOCIATION = ("aws_wafv2_web_acl_association", "module.rest_api.aws_wafv2_web_acl_association.this[0]")
SUBSCRIPTION = ("aws_sns_topic_subscription", "module.errors_topic.aws_sns_topic_subscription.email[0]")
TABLE = ("aws_dynamodb_table", "module.table.aws_dynamodb_table.this")
KEY = ("aws_kms_key", "module.kms_key.aws_kms_key.this")
REPLACE = ["delete", "create"]


def change(target: tuple[str, str], *actions: str) -> dict[str, Any]:
    return {"type": target[0], "address": target[1], "change": {"actions": list(actions)}}


def plan(*changes: dict[str, Any]) -> dict[str, Any]:
    return {"resource_changes": list(changes)}


def violations(*changes: dict[str, Any]) -> list[str]:
    return guard.check(guard.parse_plan(plan(*changes)), guard.load_policy())


def destroy(inventory: dict[str, str], *changes: dict[str, Any]) -> list[str]:
    return guard.check(guard.parse_plan(plan(*changes)), guard.load_policy(), inventory)


def test_plain_plan_without_destructive_change_passes() -> None:
    document = json.loads((FIXTURES / "plain_no_change.json").read_text(encoding="utf-8"))
    assert guard.check(guard.parse_plan(document), guard.load_policy()) == []


@pytest.mark.parametrize("actions", [["delete"], ["forget"], ["delete", "create"], ["create", "delete"]])
def test_destructive_changes_are_refused_with_the_address(actions: list[str]) -> None:
    result = violations(change(("aws_sqs_queue_policy", "module.q.aws_sqs_queue_policy.this"), *actions))
    assert len(result) == 1
    assert "module.q.aws_sqs_queue_policy.this" in result[0]


@pytest.mark.parametrize("target", [DEPLOYMENT, LAYER, ASSOCIATION, SUBSCRIPTION])
@pytest.mark.parametrize("actions", [["delete", "create"], ["create", "delete"]])
def test_allow_listed_replace_passes(target: tuple[str, str], actions: list[str]) -> None:
    assert violations(change(target, *actions)) == []


@pytest.mark.parametrize("target", [DEPLOYMENT, LAYER, ASSOCIATION, SUBSCRIPTION])
@pytest.mark.parametrize("action", ["delete", "forget"])
def test_allow_listed_address_with_delete_or_forget_fails(target: tuple[str, str], action: str) -> None:
    assert len(violations(change(target, action))) == 1


def test_replace_of_another_address_of_an_allowed_type_fails() -> None:
    other = (DEPLOYMENT[0], "module.other.aws_api_gateway_deployment.this")
    assert len(violations(change(other, *REPLACE))) == 1


@pytest.mark.parametrize("resource_type", sorted(guard.load_policy().denied))
@pytest.mark.parametrize("actions", [["delete"], ["forget"], REPLACE, ["create", "delete"]])
def test_denied_type_never_passes(resource_type: str, actions: list[str]) -> None:
    assert len(violations(change((resource_type, f"module.x.{resource_type}.this"), *actions))) == 1


def test_denied_type_may_be_created_or_updated() -> None:
    assert violations(change(TABLE, "create"), change(KEY, "update")) == []


@pytest.mark.parametrize(
    "resource_type",
    [
        "aws_wafv2_web_acl",
        "aws_wafv2_web_acl_logging_configuration",
        "aws_backup_vault",
        "aws_backup_plan",
        "aws_api_gateway_account",
        "aws_acm_certificate",
        "aws_acm_certificate_validation",
        "aws_route53_record",
        "aws_route53_zone",
        "aws_s3_bucket",
        "aws_cloudtrail",
        "aws_config_config_rule",
        "aws_guardduty_detector",
        "aws_securityhub_account",
        "aws_iam_openid_connect_provider",
        "aws_iam_role_policy_attachment",
    ],
)
def test_forbidden_type_fails_even_when_created(resource_type: str) -> None:
    result = violations(change((resource_type, f"module.x.{resource_type}.this"), "create"))
    assert result and result[0].startswith("forbidden type")


def test_unknown_action_is_refused() -> None:
    assert len(violations(change(TABLE, "teleport"))) == 1


def test_policy_lists_are_disjoint_and_never_allow_delete_or_forget() -> None:
    policy = guard.load_policy()
    assert not {e.type for e in policy.allowed} & policy.denied
    raw = json.loads(guard.ALLOWLIST_FILE.read_text(encoding="utf-8"))
    assert {e["action"] for e in raw["entries"]} == {"replace"}
    assert all(e["reason"] for e in raw["entries"])
    assert policy.denied <= policy.destroy_types


def test_load_policy_rejects_overlap_delete_entries_and_forbidden_types(tmp_path: Path) -> None:
    deny = tmp_path / "deny.json"
    deny.write_text(json.dumps({"types": [DEPLOYMENT[0]]}), encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError, match="denied types"):
        guard.load_policy(denylist=deny)
    entry = {"type": "aws_x", "address": "a", "action": "delete", "reason": "r"}
    bad = tmp_path / "allow.json"
    bad.write_text(json.dumps({"entries": [entry]}), encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError, match="only 'replace'"):
        guard.load_policy(allowlist=bad)
    bad.write_text(json.dumps({"entries": [{**entry, "type": "aws_s3_bucket", "action": "replace"}]}), encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError, match="forbidden types"):
        guard.load_policy(allowlist=bad)
    bad.write_text(json.dumps({"entries": [{"type": "aws_x"}]}), encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError, match="needs type"):
        guard.load_policy(allowlist=bad)


@pytest.mark.parametrize("content", ["not json", "[]", '{"types": "x"}'])
def test_load_policy_rejects_malformed_files(tmp_path: Path, content: str) -> None:
    broken = tmp_path / "deny.json"
    broken.write_text(content, encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError):
        guard.load_policy(denylist=broken)
    with pytest.raises(guard.GuardRefusedError):
        guard.load_policy(denylist=tmp_path / "missing.json")


INVENTORY = {TABLE[1]: TABLE[0], KEY[1]: KEY[0], DEPLOYMENT[1]: DEPLOYMENT[0]}


def test_destroy_plan_equal_to_the_inventory_passes() -> None:
    assert destroy(INVENTORY, change(TABLE, "delete"), change(KEY, "delete"), change(DEPLOYMENT, "delete")) == []


def test_destroy_fails_on_an_extra_address() -> None:
    extra = ("aws_sqs_queue", "module.q.aws_sqs_queue.this")
    result = destroy(INVENTORY, *(change(t, "delete") for t in (TABLE, KEY, DEPLOYMENT, extra)))
    assert result == [f"address outside the inventory: delete {extra[1]} ({extra[0]})"]


def test_destroy_fails_on_a_type_outside_the_list() -> None:
    odd = ("aws_ec2_instance", "module.vm.aws_ec2_instance.this")
    result = destroy({**INVENTORY, odd[1]: odd[0]}, *(change(t, "delete") for t in (TABLE, KEY, DEPLOYMENT, odd)))
    assert result == [f"type outside the destroy list: delete {odd[1]} ({odd[0]})"]


def test_destroy_fails_on_a_missing_address() -> None:
    result = destroy(INVENTORY, change(TABLE, "delete"), change(KEY, "delete"))
    assert result == [f"missing from the plan: {DEPLOYMENT[1]} ({DEPLOYMENT[0]})"]


def test_destroy_fails_when_the_type_differs_or_the_address_repeats() -> None:
    mistyped = (KEY[0], TABLE[1])
    assert "type differs" in destroy({TABLE[1]: TABLE[0]}, change(mistyped, "delete"))[0]
    twice = destroy({TABLE[1]: TABLE[0]}, change(TABLE, "delete"), change(TABLE, "delete"))
    assert twice == [f"address appears twice: delete {TABLE[1]} ({TABLE[0]})"]


@pytest.mark.parametrize("action", ["create", "update", "no-op", "read"])
def test_destroy_fails_on_a_change_that_is_not_a_delete(action: str) -> None:
    result = destroy({TABLE[1]: TABLE[0]}, change(TABLE, action))
    assert any("not a delete" in v for v in result)


def test_destroy_fails_on_a_forbidden_type() -> None:
    bucket = ("aws_s3_bucket", "module.b.aws_s3_bucket.this")
    assert destroy({bucket[1]: bucket[0]}, change(bucket, "delete"))[0].startswith("forbidden type")


def test_load_inventory(tmp_path: Path) -> None:
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps([{"type": TABLE[0], "address": TABLE[1]}]), encoding="utf-8")
    assert guard.load_inventory(path) == {TABLE[1]: TABLE[0]}
    for content in ("nope", "{}", '[{"type": 1}]', json.dumps([{"type": "t", "address": "a"}] * 2)):
        path.write_text(content, encoding="utf-8")
        with pytest.raises(guard.GuardRefusedError):
            guard.load_inventory(path)
    with pytest.raises(guard.GuardRefusedError):
        guard.load_inventory(tmp_path / "missing.json")


class Sentinel(Mapping[str, Any]):
    """A mapping that raises when any key other than the allowed ones is read or listed."""

    def __init__(self, data: dict[str, Any], allowed: set[str]) -> None:
        self._data, self._allowed = data, allowed

    def __getitem__(self, key: str) -> Any:
        if key not in self._allowed:
            raise AssertionError(f"the guard read '{key}'")
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("the guard listed the keys")

    def __len__(self) -> int:
        raise AssertionError("the guard measured the object")

    def __contains__(self, key: object) -> bool:
        raise AssertionError("the guard tested for a key")


def test_fields_other_than_type_address_and_actions_are_never_read() -> None:
    inner = Sentinel({"actions": ["delete"], "before": 1, "after": 1}, {"actions"})
    item = Sentinel({"type": TABLE[0], "address": TABLE[1], "change": inner}, {"type", "address", "change"})
    document = Sentinel({"resource_changes": [item]}, {"resource_changes"})
    assert guard.parse_plan(document) == [guard.Change(TABLE[0], TABLE[1], ("delete",))]


def run(document: str, *argv: str) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = guard.main(["check", *argv], stdin=io.BytesIO(document.encode()), out=lines.append)
    return code, lines


def test_output_holds_no_value_of_the_plan() -> None:
    code, lines = run((FIXTURES / "with_values_plan.json").read_text(encoding="utf-8"))
    text = "\n".join(lines)
    assert code == 1
    assert "@" not in text
    assert not re.search(r"\d{12}", text)
    assert "example-artifacts-bucket" not in text
    assert "replace module.errors_topic.aws_sns_topic_subscription.email[0] (aws_sns_topic_subscription)" in text
    assert f"REFUSED: delete of a protected type: delete {TABLE[1]} ({TABLE[0]})" in text


def test_main_exit_codes_and_destroy_mode(tmp_path: Path) -> None:
    clean = json.dumps(plan(change(TABLE, "delete")))
    assert run((FIXTURES / "plain_no_change.json").read_text(encoding="utf-8"))[0] == 0
    inventory = tmp_path / "inventory.json"
    inventory.write_text(json.dumps([{"type": TABLE[0], "address": TABLE[1]}]), encoding="utf-8")
    assert run(clean, "--destroy", "--inventory", str(inventory))[0] == 0
    assert run(clean)[0] == 1
    assert run(clean, "--destroy")[0] == 2
    assert run("not json")[0] == 2
    assert run("[]")[0] == 2
    assert run('{"resource_changes": 3}')[0] == 2
    assert run('{"resource_changes": [{"type": "t"}]}')[0] == 2
    assert run('{"resource_changes": ["x"]}')[0] == 2


def test_oversized_plan_is_refused_without_parsing() -> None:
    with pytest.raises(guard.GuardRefusedError, match="larger"):
        guard.read_plan(io.BytesIO(b" " * 20), limit=10)
    many = plan(*[change(TABLE, "no-op")] * (guard.MAX_CHANGES + 1))
    with pytest.raises(guard.GuardRefusedError, match="more than"):
        guard.parse_plan(many)


def test_refusals_are_capped() -> None:
    queue = ("aws_sqs_queue_policy", "module.q.aws_sqs_queue_policy.this")
    many = json.dumps(plan(*[change(queue, "delete")] * (guard.MAX_REPORTED + 5)))
    code, lines = run(many)
    assert code == 1
    assert lines[-1] == "REFUSED: 5 more"

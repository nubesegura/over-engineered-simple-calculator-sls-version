"""Tests of cfn_guard.py on fixture change sets (no AWS access)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

import cfn_guard as guard
from fakes import client_error

FIXTURES = Path(__file__).parent / "fixtures" / "changesets"
STACK = "root-stack"
ROOT = "root-cs"


class FixtureCfn:
    """Serves the pages of a fixture: the root by name, nested change sets by id."""

    def __init__(self, document: dict[str, Any], page_size: int = 2) -> None:
        self.sets: dict[str, list[dict[str, Any]]] = {ROOT: document["root"], **document["nested"]}
        self.page_size = page_size
        self.deleted: list[tuple[str, str]] = []
        self.described: list[str] = []
        self.status = "CREATE_COMPLETE"
        self.delete_error = False

    def describe_change_set(
        self, ChangeSetName: str, StackName: str | None = None, NextToken: str = "0"
    ) -> dict[str, Any]:
        self.described.append(ChangeSetName)
        if ChangeSetName not in self.sets:
            raise client_error("ChangeSetNotFound", "no", "DescribeChangeSet")
        start = int(NextToken)
        changes = self.sets[ChangeSetName]
        page: dict[str, Any] = {
            "Status": self.status,
            "Changes": changes[start : start + self.page_size],
        }
        if start + self.page_size < len(changes):
            page["NextToken"] = str(start + self.page_size)
        return page

    def delete_change_set(self, ChangeSetName: str, StackName: str) -> dict[str, Any]:
        if self.delete_error:
            raise client_error("AccessDenied", "no", "DeleteChangeSet")
        self.deleted.append((StackName, ChangeSetName))
        return {}


def load(name: str) -> FixtureCfn:
    return FixtureCfn(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


def refused(cfn: FixtureCfn) -> guard.GuardRefusedError:
    with pytest.raises(guard.GuardRefusedError) as caught:
        guard.check_root_change_set(cfn, STACK, ROOT)
    assert cfn.deleted == [(STACK, ROOT)]
    return caught.value


@pytest.mark.parametrize(
    "name",
    ["first_create", "layer_change", "route_change", "code_change", "timeout_change", "parameter_change", "acl_change"],
)
def test_allowed_change_sets_pass_and_are_not_deleted(name: str) -> None:
    cfn = load(name)
    assert guard.check_root_change_set(cfn, STACK, ROOT)
    assert cfn.deleted == []


def test_first_create_reads_every_nested_change_set_across_pages() -> None:
    cfn = load("first_create")
    guard.check_root_change_set(cfn, STACK, ROOT)
    assert cfn.described.count(ROOT) == 2
    expected = {f"nested-{n}" for n in ("SecurityStack", "MessagingStack", "DataStack", "AppStack")}
    assert expected <= set(cfn.described)


def test_a_layer_change_that_adds_every_version_pairs_every_remove() -> None:
    document = json.loads((FIXTURES / "layer_change.json").read_text(encoding="utf-8"))
    removes = [c for c in document["nested"]["nested-AppStack"] if c["ResourceChange"]["Action"] == "Remove"]
    assert len(removes) == 8  # layer, six versions, deployment
    assert guard.check_root_change_set(load("layer_change"), STACK, ROOT)


@pytest.mark.parametrize(
    ("name", "child", "logical"),
    [
        ("unpaired_remove", "AppStack", "CalcAddFunctionVersion"),
        ("prefix_mismatch", "AppStack", "CalcAddFunctionVersion"),
        ("type_mismatch", "AppStack", "CalcAddFunctionVersion"),
        ("non_matching_remove", "AppStack", "CalcAddFunction"),
        ("association_removed", "AppStack", "ApiWebAclAssociation"),
        ("association_remove_add", "AppStack", "ApiWebAclAssociation"),
        ("function_replacement", "AppStack", "HistoryWriterFunction"),
        ("two_removes_one_add", "AppStack", "CalcAddFunctionVersion"),
        ("bad_suffix", "AppStack", "CalcAddFunctionVersion"),
        ("data_replacement", "DataStack", "HistoryTable"),
        ("data_paired_remove", "DataStack", "BaseLayer"),
        ("conditional_replacement", "SecurityStack", "MainKmsKey"),
    ],
)
def test_forbidden_changes_refuse_the_root_and_delete_it(name: str, child: str, logical: str) -> None:
    error = refused(load(name))
    assert any(f"{child}/{logical}" in v for v in error.violations), error.violations


def test_an_unpaired_remove_says_what_is_missing() -> None:
    error = refused(load("unpaired_remove"))
    assert any("paired Add" in v for v in error.violations)


def test_the_association_replacement_passes_but_its_removal_is_refused() -> None:
    assert guard.check_root_change_set(load("acl_change"), STACK, ROOT)
    error = refused(load("association_removed"))
    assert any("Remove is not allowed" in v and "ApiWebAclAssociation" in v for v in error.violations)


def test_the_allow_list_does_not_apply_at_the_root() -> None:
    error = refused(load("root_association_pair"))
    assert any("Remove is not allowed" in v for v in error.violations)


def test_the_association_replacement_is_not_allowed_outside_the_scope() -> None:
    cfn = load("acl_change")
    cfn.sets[ROOT][0]["ResourceChange"].update(LogicalResourceId="DataStack", ChangeSetId="nested-DataStack")
    cfn.sets["nested-DataStack"] = cfn.sets.pop("nested-AppStack")
    error = refused(cfn)
    assert any("DataStack/ApiWebAclAssociation" in v for v in error.violations)


def test_nested_change_without_change_set_id_is_refused() -> None:
    error = refused(load("no_change_set_id"))
    assert any("AppStack" in v and "ChangeSetId" in v for v in error.violations)


def test_describe_error_in_a_child_is_refused() -> None:
    cfn = load("layer_change")
    del cfn.sets["nested-AppStack"]
    error = refused(cfn)
    assert any("AppStack" in v and "ChangeSetNotFound" in v for v in error.violations)


def test_describe_error_on_the_root_is_refused_and_deleted() -> None:
    cfn = load("code_change")
    del cfn.sets[ROOT]
    refused(cfn)


def test_a_nested_stack_inside_a_child_is_refused() -> None:
    cfn = load("code_change")
    inner = {
        "Type": "Resource",
        "ResourceChange": {
            "Action": "Add",
            "LogicalResourceId": "Deep",
            "ResourceType": guard.STACK_TYPE,
            "ChangeSetId": "deeper",
        },
    }
    cfn.sets["nested-AppStack"].append(inner)
    error = refused(cfn)
    assert any("AppStack/Deep" in v for v in error.violations)
    assert "deeper" not in cfn.described


@pytest.mark.parametrize(
    "change",
    [
        {"Action": "Import", "LogicalResourceId": "X", "ResourceType": "AWS::X::Y"},
        {"Action": "Dynamic", "LogicalResourceId": "X", "ResourceType": "AWS::X::Y"},
        {"Action": "Modify", "LogicalResourceId": "X", "ResourceType": "AWS::X::Y"},
        {"Action": "Modify", "Replacement": "True", "LogicalResourceId": "X", "ResourceType": "A"},
        {"Action": "Surprise", "LogicalResourceId": "X", "ResourceType": "AWS::X::Y"},
    ],
)
def test_root_level_changes_follow_the_same_rule(change: dict[str, Any]) -> None:
    cfn = load("first_create")
    cfn.sets[ROOT].append({"Type": "Resource", "ResourceChange": change})
    refused(cfn)


def test_unexpected_entry_is_refused() -> None:
    cfn = load("first_create")
    cfn.sets[ROOT].append({"Type": "Other"})
    refused(cfn)


def test_unsettled_change_set_is_refused() -> None:
    cfn = load("first_create")
    cfn.status = "FAILED"
    refused(cfn)


def test_pending_nested_change_set_is_waited_for() -> None:
    cfn = load("first_create")
    calls: list[float] = []
    original = cfn.describe_change_set

    def slow(ChangeSetName: str, **kwargs: Any) -> dict[str, Any]:
        page = original(ChangeSetName, **kwargs)
        if not calls and ChangeSetName == "nested-DataStack":
            calls.append(1)
            page["Status"] = "CREATE_PENDING"
        return page

    cfn.describe_change_set = slow  # type: ignore[method-assign,assignment]
    sleeps: list[float] = []
    guard.check_root_change_set(cfn, STACK, ROOT, sleeps.append)
    assert sleeps == [guard.POLL_SECONDS]


def test_wait_for_a_pending_change_set_is_bounded() -> None:
    cfn = load("first_create")
    cfn.status = "CREATE_PENDING"
    sleeps: list[float] = []
    with pytest.raises(guard.GuardRefusedError):
        guard.check_root_change_set(cfn, STACK, ROOT, sleeps.append)
    assert len(sleeps) == guard.TIMEOUT_SECONDS // guard.POLL_SECONDS


def test_a_failed_deletion_is_reported_in_the_refusal() -> None:
    cfn = load("data_replacement")
    cfn.delete_error = True
    with pytest.raises(guard.GuardRefusedError) as caught:
        guard.check_root_change_set(cfn, STACK, ROOT)
    assert any("could not be deleted" in v for v in caught.value.violations)


def test_endless_paging_is_bounded() -> None:
    cfn = load("first_create")

    def endless(ChangeSetName: str, **kwargs: Any) -> dict[str, Any]:
        return {"Status": "CREATE_COMPLETE", "Changes": [], "NextToken": "again"}

    cfn.describe_change_set = endless  # type: ignore[method-assign,assignment]
    with pytest.raises(guard.GuardRefusedError, match="too many pages"):
        guard.check_root_change_set(cfn, STACK, ROOT)


def test_default_pause_is_a_real_sleep_between_polls(monkeypatch: pytest.MonkeyPatch) -> None:
    cfn = load("first_create")
    cfn.status = "CREATE_PENDING"
    slept: list[float] = []
    monkeypatch.setattr(time, "sleep", slept.append)
    with pytest.raises(guard.GuardRefusedError):
        guard.describe_all(cfn, ROOT, STACK)
    assert slept == [guard.POLL_SECONDS] * (guard.TIMEOUT_SECONDS // guard.POLL_SECONDS)


def test_the_allow_list_data_holds_the_closed_set_of_design_section_5() -> None:
    rules = guard.load_allowlist()
    assert rules.scope == "AppStack"
    assert [r.type for r in rules.paired_removals] == [
        "AWS::Lambda::LayerVersion",
        "AWS::ApiGateway::Deployment",
        "AWS::Lambda::Version",
    ]
    assert [r.type for r in rules.replacements] == ["AWS::WAFv2::WebACLAssociation"]


@pytest.mark.parametrize(
    "content", ["not json", "{}", '{"scope": "A", "pairedRemovals": [{"type": "T", "idPattern": "("}]}']
)
def test_a_malformed_allow_list_refuses_everything_and_deletes_the_change_set(tmp_path: Path, content: str) -> None:
    broken = tmp_path / "allow.json"
    broken.write_text(content, encoding="utf-8")
    with pytest.raises(guard.GuardRefusedError, match="allow-list cannot be read"):
        guard.load_allowlist(broken)


def test_an_unreadable_allow_list_refuses_the_root_and_deletes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "ALLOWLIST_FILE", Path("missing-allow-list.json"))
    monkeypatch.setattr(guard.load_allowlist, "__defaults__", (Path("missing-allow-list.json"),))
    error = refused(load("code_change"))
    assert any("allow-list cannot be read" in v for v in error.violations)


ROLE_IDS = ("CalcAddRole", "CalcSubRole", "CalcMulRole", "CalcDivRole", "HistoryWriterRole", "HistoryReaderRole")


def _role_change(action: str, logical: str, replacement: str | None = None) -> dict[str, Any]:
    detail: dict[str, Any] = {"Action": action, "LogicalResourceId": logical, "ResourceType": "AWS::IAM::Role"}
    if replacement:
        detail["Replacement"] = replacement
    return {"Type": "Resource", "ResourceChange": detail}


def _app_change_set(changes: list[dict[str, Any]]) -> FixtureCfn:
    stack = {
        "Action": "Modify",
        "LogicalResourceId": "AppStack",
        "ResourceType": "AWS::CloudFormation::Stack",
        "Replacement": "False",
        "ChangeSetId": "nested-AppStack",
    }
    return FixtureCfn({"root": [{"Type": "Resource", "ResourceChange": stack}], "nested": {"nested-AppStack": changes}})


def test_a_first_create_with_the_six_explicit_function_roles_passes() -> None:
    cfn = _app_change_set([_role_change("Add", logical) for logical in ROLE_IDS])
    assert guard.check_root_change_set(cfn, STACK, ROOT)
    assert cfn.deleted == []


def test_a_policy_edit_of_a_function_role_passes_without_replacement() -> None:
    cfn = _app_change_set([_role_change("Modify", "HistoryWriterRole", "False")])
    assert guard.check_root_change_set(cfn, STACK, ROOT)


@pytest.mark.parametrize(
    "changes",
    [
        [_role_change("Modify", "CalcAddRole", "True")],
        [_role_change("Remove", "CalcAddRole")],
        [_role_change("Remove", "CalcAddRole"), _role_change("Add", "CalcAddRenamedRole")],
    ],
)
def test_a_role_rename_or_removal_is_refused(changes: list[dict[str, Any]]) -> None:
    error = refused(_app_change_set(changes))
    assert any("AppStack/CalcAddRole" in v for v in error.violations), error.violations

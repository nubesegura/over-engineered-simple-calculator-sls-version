"""Post-destroy check: expected leftovers (retained layer versions, key pending deletion) and failures."""

from __future__ import annotations

import argparse
import subprocess
import sys
from typing import Any

import pytest

import post_destroy_check
import tf_coexistence
from post_destroy_check import collect

ACCOUNT = "1" * 12
LAYER_ARN = f"arn:aws:lambda:us-east-2:{ACCOUNT}:layer:lyr-useast2-oecalc-base-dev:3"
KEY_ARN = f"arn:aws:kms:us-east-2:{ACCOUNT}:key/key-id-fake"
QUEUE_ARN = f"arn:aws:sqs:us-east-2:{ACCOUNT}:queue-fake"
ROOT = "stk-useast2-oecalc-sls-dev"
LAYER = "lyr-useast2-oecalc-base-dev"


class FakeAws:
    """Stands in for `aws()`: answers by command, records the commands."""

    def __init__(self) -> None:
        self.stack_status: str | None = None
        self.stack_error: str | None = None
        self.layer_versions: list[str] = []
        self.tagged: list[str] = []
        self.key_state = "PendingDeletion"
        self.denied: str | None = None
        self.commands: list[list[str]] = []
        self.schedules: dict[str, str | None] = {}  # name -> repo-name tag (None = untagged)
        self.families: dict[str, str | None] = {}  # family -> repo-name tag (None = untagged)

    def __call__(self, args: list[str], profile: str | None, region: str) -> dict[str, Any]:
        self.commands.append(args)
        if self.denied and args[0] == self.denied:
            raise RuntimeError(f"aws {args[0]} {args[1]} failed: AccessDenied")
        match args[:2]:
            case ["cloudformation", "describe-stacks"]:
                if self.stack_error:
                    raise RuntimeError(self.stack_error)
                if self.stack_status is None:
                    raise RuntimeError(
                        f"aws cloudformation describe-stacks failed: Stack with id {ROOT} does not exist"
                    )
                return {"Stacks": [{"StackStatus": self.stack_status}]}
            case ["lambda", "list-layer-versions"]:
                assert args[-1] == LAYER
                return {"LayerVersions": [{"LayerVersionArn": arn} for arn in self.layer_versions]}
            case ["resourcegroupstaggingapi", "get-resources"]:
                return {"ResourceTagMappingList": [{"ResourceARN": arn} for arn in self.tagged]}
            case ["kms", "describe-key"]:
                return {"KeyMetadata": {"KeyState": self.key_state}}
            case ["scheduler", "list-schedules"]:
                return {"Schedules": [{"Name": name, "Arn": f"arn:sched:{name}"} for name in self.schedules]}
            case ["scheduler", "list-tags-for-resource"]:
                repo = self.schedules[args[-1].removeprefix("arn:sched:")]
                return {"Tags": [] if repo is None else [{"Key": "repo-name", "Value": repo}]}
            case ["ecs", "list-task-definition-families"]:
                return {"families": list(self.families)}
            case ["ecs", "describe-task-definition"]:
                repo = self.families[args[3]]
                return {"tags": [] if repo is None else [{"key": "repo-name", "value": repo}]}
        return {}


@pytest.fixture
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> FakeAws:
    fake = FakeAws()
    monkeypatch.setattr(post_destroy_check, "aws", fake)
    return fake


def namespace() -> argparse.Namespace:
    return argparse.Namespace(
        repo_name="over-engineered-simple-calculator-sls-version",
        env="dev",
        profile=None,
        region="us-east-2",
        context="oecalc",
        tool="cloudformation",
    )


def test_nothing_left_after_a_clean_destroy(fake_aws: FakeAws) -> None:
    left, expected, stale, skipped = collect(namespace())
    assert (left, expected, stale, skipped) == ([], [], [], [])
    assert ["cloudformation", "describe-stacks", "--stack-name", ROOT] in fake_aws.commands


@pytest.mark.parametrize("status", ["DELETE_FAILED", "DELETE_IN_PROGRESS", "UPDATE_COMPLETE"])
def test_a_root_stack_that_still_exists_is_a_failure(fake_aws: FakeAws, status: str) -> None:
    fake_aws.stack_status = status
    left, _, _, _ = collect(namespace())
    assert left == [("cloudformation stack", f"{ROOT} ({status})")]


def test_a_deleted_root_stack_status_is_not_a_failure(fake_aws: FakeAws) -> None:
    fake_aws.stack_status = "DELETE_COMPLETE"
    assert collect(namespace())[0] == []


def test_retained_layer_versions_are_expected_leftovers(fake_aws: FakeAws) -> None:
    fake_aws.layer_versions = [LAYER_ARN, LAYER_ARN.replace(":3", ":2")]
    left, expected, _, _ = collect(namespace())
    assert left == []
    assert [item for item in expected if item[0].startswith("lambda layer version")] == [
        ("lambda layer version (retained)", f"lambda:layer:{LAYER}:3"),
        ("lambda layer version (retained)", f"lambda:layer:{LAYER}:2"),
    ]


def test_a_key_pending_deletion_is_expected_and_another_state_fails(fake_aws: FakeAws) -> None:
    fake_aws.tagged = [KEY_ARN]
    left, expected, _, _ = collect(namespace())
    assert left == []
    assert expected == [("kms key", "kms:key/key-id-fake (PendingDeletion)")]
    fake_aws.key_state = "Enabled"
    left, expected, _, _ = collect(namespace())
    assert left == [("kms key", "kms:key/key-id-fake (Enabled)")]
    assert expected == []


@pytest.mark.parametrize(
    ("present", "bucket", "left", "error"),
    [
        (False, "b", [], ""),
        (True, "b", [("terraform state", "a unit state still holds managed resources")], ""),
        (False, None, [], "cannot be proven"),
    ],
)
def test_terraform_mode_needs_every_state_empty_and_keeps_the_expected_leftovers(
    fake_aws: FakeAws, monkeypatch: pytest.MonkeyPatch, present: bool, bucket: str | None, left: list[Any], error: str
) -> None:
    monkeypatch.setattr(post_destroy_check, "make_client_factory", lambda profile: None)
    monkeypatch.setattr(tf_coexistence, "state_bucket", lambda factory: bucket)
    monkeypatch.setattr(tf_coexistence, "terraform_present", lambda env, factory, name: present)
    fake_aws.layer_versions, fake_aws.tagged = [LAYER_ARN], [KEY_ARN]
    args = namespace()
    args.tool = "terraform"
    if error:
        with pytest.raises(RuntimeError, match=error):
            collect(args)
        return
    found, expected, _, _ = collect(args)
    assert found == left and len(expected) == 2
    assert not [cmd for cmd in fake_aws.commands if cmd[0] == "cloudformation"]


def test_any_other_tagged_resource_fails(fake_aws: FakeAws) -> None:
    fake_aws.tagged = [QUEUE_ARN]
    left, _, _, _ = collect(namespace())
    assert left == [("tagged resource", "sqs:queue-fake")]


def test_schedules_and_task_definitions_are_not_read(fake_aws: FakeAws) -> None:
    """This repository creates neither; the family's container resources in the same account are not leftovers."""
    fake_aws.schedules = {"evs-useast2-oecalc-ecs-nat-on-dev": "another-repository"}
    fake_aws.families = {"ecst-useast2-oecalc-ecs-add-dev": "another-repository"}
    assert collect(namespace())[0] == []
    assert not [cmd for cmd in fake_aws.commands if cmd[0] in ("scheduler", "ecs")]


def test_a_denied_read_of_the_root_stack_stops_the_check(fake_aws: FakeAws) -> None:
    fake_aws.stack_error = "aws cloudformation describe-stacks failed: AccessDenied"
    with pytest.raises(RuntimeError, match="AccessDenied"):
        collect(namespace())


def test_a_denied_read_of_the_root_stack_is_not_a_clean_destroy(
    fake_aws: FakeAws, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_aws.stack_error = "aws cloudformation describe-stacks failed: AccessDenied"
    assert run_main(monkeypatch) == 2
    assert "LEFT OVER" not in capsys.readouterr().out


def test_a_denied_read_of_a_secondary_check_is_skipped_not_hidden(fake_aws: FakeAws) -> None:
    fake_aws.denied = "secretsmanager"
    _, _, _, skipped = collect(namespace())
    assert skipped == ["secrets"]


def test_another_read_error_stops_the_check(fake_aws: FakeAws) -> None:
    fake_aws.stack_error = "aws cloudformation describe-stacks failed: Throttling"
    with pytest.raises(RuntimeError, match="Throttling"):
        collect(namespace())


def run_main(monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(sys, "argv", ["post_destroy_check.py", "--repo-name", "repo-fake", "--env", "dev"])
    return post_destroy_check.main()


def test_exit_zero_with_expected_leftovers_listed_without_account_ids(
    fake_aws: FakeAws, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_aws.layer_versions = [LAYER_ARN]
    fake_aws.tagged = [KEY_ARN]
    assert run_main(monkeypatch) == 0
    output = capsys.readouterr().out
    assert "Expected residues (not an error): 2" in output
    assert "LEFT OVER: 0" in output
    assert ACCOUNT not in output


def test_exit_one_when_something_else_is_left(
    fake_aws: FakeAws, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_aws.tagged = [QUEUE_ARN]
    assert run_main(monkeypatch) == 1
    assert "LEFT OVER: 1" in capsys.readouterr().out


def test_exit_two_when_a_read_fails(
    fake_aws: FakeAws, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_aws.stack_error = "aws cloudformation describe-stacks failed: Throttling"
    assert run_main(monkeypatch) == 2
    assert "cannot complete the check" in capsys.readouterr().out


@pytest.mark.parametrize("error", [KeyError("secret-key-name"), OSError("/home/user/private/path")])
def test_an_unexpected_read_error_prints_only_its_type(
    fake_aws: FakeAws, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    def broken(args: list[str], profile: str | None, region: str) -> dict[str, Any]:
        raise error

    monkeypatch.setattr(post_destroy_check, "aws", broken)
    assert run_main(monkeypatch) == 2
    output = capsys.readouterr().out
    assert type(error).__name__ in output
    assert "secret-key-name" not in output
    assert "private" not in output


# aws() and is_stale() -------------------------------------------------------------------------------
def _completed(code: int, out: str = "", err: str = "") -> Any:
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


def test_aws_builds_the_command_and_parses_json(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        seen.append(cmd)
        return _completed(0, '{"a": 1}')

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert post_destroy_check.aws(["sts", "get-caller-identity"], "prof", "us-east-2") == {"a": 1}
    assert seen[0][-2:] == ["--profile", "prof"]


def test_aws_returns_an_empty_dict_for_empty_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kwargs: _completed(0, "  "))
    assert post_destroy_check.aws(["sts", "x"], None, "us-east-2") == {}


def test_aws_failure_hides_account_numbers_and_truncates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kwargs: _completed(255, err=f"denied {ACCOUNT} " + "x" * 400))
    with pytest.raises(RuntimeError, match="aws sts x failed") as caught:
        post_destroy_check.aws(["sts", "x"], None, "us-east-2")
    assert ACCOUNT not in str(caught.value)
    assert len(str(caught.value)) < 260


STALE_CASES = [
    ("arn:aws:ecs:us-east-2:1:task-definition/td:1", {"taskDefinitionArns": []}, True),
    ("arn:aws:ecs:us-east-2:1:cluster/c", {"clusters": [{"status": "INACTIVE"}]}, True),
    ("arn:aws:ecs:us-east-2:1:cluster/c", {"clusters": [{"status": "ACTIVE"}]}, False),
    ("arn:aws:ecs:us-east-2:1:service/c/s", {"services": []}, True),
    ("arn:aws:ecs:us-east-2:1:task/c/t", {"tasks": [{"lastStatus": "STOPPED"}]}, True),
    ("arn:aws:ec2:us-east-2:1:natgateway/nat-1", {"NatGateways": [{"State": "deleted"}]}, True),
    ("arn:aws:ec2:us-east-2:1:vpc-endpoint/vpce-1", {"VpcEndpoints": [{"State": "available"}]}, False),
    ("arn:aws:ec2:us-east-2:1:subnet/subnet-1", {"Subnets": []}, True),
    ("arn:aws:ec2:us-east-2:1:security-group-rule/sgr-1", {"SecurityGroupRules": [{"x": 1}]}, False),
    ("arn:aws:sqs:us-east-2:1:queue", {}, False),
]


@pytest.mark.parametrize(("arn", "answer", "stale"), STALE_CASES)
def test_is_stale_reads_the_state_of_the_resource(
    monkeypatch: pytest.MonkeyPatch, arn: str, answer: dict[str, Any], stale: bool
) -> None:
    post_destroy_check._CACHE.clear()
    monkeypatch.setattr(post_destroy_check, "aws", lambda args, profile, region: answer)
    assert post_destroy_check.is_stale(arn, None, "us-east-2") is stale


@pytest.mark.parametrize(("message", "stale"), [("NotFound", True), ("does not exist", True), ("Throttling", False)])
def test_is_stale_treats_only_a_missing_resource_error_as_gone(
    monkeypatch: pytest.MonkeyPatch, message: str, stale: bool
) -> None:
    def broken(args: list[str], profile: str | None, region: str) -> dict[str, Any]:
        raise RuntimeError(message)

    monkeypatch.setattr(post_destroy_check, "aws", broken)
    assert post_destroy_check.is_stale("arn:aws:ec2:us-east-2:1:vpc/vpc-1", None, "us-east-2") is stale

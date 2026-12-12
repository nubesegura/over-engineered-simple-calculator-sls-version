"""Tests of front_checks.py with fake AWS clients (no AWS access)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import EndpointConnectionError

import front_checks as fc
from fakes import FakeFactory, FakeSsm, client_error
from iac_common import ScriptError

REAL_CLOUDFORMATION = Path(__file__).resolve().parents[2] / "cloudformation"
ACCOUNT = "123456789012"
BOUNDARY = "iamp-useast2-baseline-boundary-org"
BOUNDARY_ARN = f"arn:aws:iam::{ACCOUNT}:policy/{BOUNDARY}"
BUCKET_PARAMETER = "/addons/org/sam-artifacts/bucket-name"
BUCKET_NAME = f"bckt-addons-sam-artifacts-org-{ACCOUNT}-us-east-2-an"
LEGACY = "oecalc-sls-backend-dev"


class FakeSts:
    def __init__(self, error: bool = False) -> None:
        self.error = error

    def get_caller_identity(self) -> dict[str, str]:
        if self.error:
            raise client_error("AccessDenied", "arn:aws:iam::" + ACCOUNT + ":role/x")
        return {"Account": ACCOUNT}


class FakeIam:
    def __init__(self, policies: set[str], error: str | None = None) -> None:
        self.policies = policies
        self.error = error
        self.requested: list[str] = []

    def get_policy(self, PolicyArn: str) -> dict[str, Any]:
        self.requested.append(PolicyArn)
        if self.error:
            raise client_error(self.error, operation="GetPolicy")
        if PolicyArn not in self.policies:
            raise client_error("NoSuchEntity", operation="GetPolicy")
        return {"Policy": {}}


class FakeCloudFormation:
    def __init__(self, existing: set[str] | None = None, error: str | None = None) -> None:
        self.existing = existing or set()
        self.error = error
        self.described: list[str] = []

    def describe_stacks(self, StackName: str) -> dict[str, Any]:
        self.described.append(StackName)
        if self.error:
            raise client_error(self.error, operation="DescribeStacks")
        if StackName not in self.existing:
            raise client_error("ValidationError", f"Stack with id {StackName} does not exist", "DescribeStacks")
        return {"Stacks": [{"StackName": StackName}]}


class FakeBucket:
    def __init__(self, location: str | None = "us-east-2", head_error: str | None = None) -> None:
        self.location = location
        self.head_error = head_error
        self.location_error: str | None = None
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def head_bucket(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("head_bucket", kwargs))
        if self.head_error:
            raise client_error(self.head_error, operation="HeadBucket")
        return {}

    def get_bucket_location(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_bucket_location", kwargs))
        if self.location_error:
            raise client_error(self.location_error, operation="GetBucketLocation")
        return {"LocationConstraint": self.location}


def factory(
    *,
    existing: set[str] | None = None,
    policies: set[str] | None = None,
    bucket: FakeBucket | None = None,
    parameters: dict[str, str] | None = None,
    sts: FakeSts | None = None,
) -> FakeFactory:
    return FakeFactory(
        sts=sts or FakeSts(),
        iam=FakeIam({BOUNDARY_ARN} if policies is None else policies),
        cloudformation=FakeCloudFormation(existing),
        ssm=FakeSsm({BUCKET_PARAMETER: BUCKET_NAME} if parameters is None else parameters),
        s3=bucket or FakeBucket(),
    )


@pytest.fixture
def aws_root(tmp_path: Path) -> Path:
    shutil.copytree(REAL_CLOUDFORMATION, tmp_path / "aws" / "cloudformation")
    return tmp_path / "aws"


def edit_registry(root: Path, update: Any) -> None:
    path = root / "cloudformation" / "templates" / "stacks.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    update(data)
    path.write_text(json.dumps(data), encoding="utf-8")


# (a) permissions boundary ------------------------------------------------------------------------
def test_the_boundary_policy_arn_is_built_from_the_verified_account() -> None:
    clients = factory()
    fc.check_boundary(clients, ACCOUNT, BOUNDARY)
    assert clients.clients["iam"].requested == [BOUNDARY_ARN]


def test_a_missing_boundary_is_an_owner_action() -> None:
    with pytest.raises(fc.FrontCheckError, match="owner action: account baseline"):
        fc.check_boundary(factory(policies=set()), ACCOUNT, BOUNDARY)


def test_another_boundary_error_names_the_code_only() -> None:
    clients = factory()
    clients.clients["iam"].error = "AccessDenied"
    with pytest.raises(fc.FrontCheckError, match="AccessDenied"):
        fc.check_boundary(clients, ACCOUNT, BOUNDARY)


def test_the_boundary_name_comes_from_the_parameter_file(aws_root: Path) -> None:
    assert fc.boundary_name("dev", aws_root) == BOUNDARY
    assert fc.boundary_name("prod", aws_root) == BOUNDARY


@pytest.mark.parametrize("value", ["", 3, None])
def test_an_invalid_boundary_name_is_refused(aws_root: Path, value: object) -> None:
    path = aws_root / "cloudformation" / "parameters" / "dev-us-east-2.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["Parameters"]["PermissionsBoundaryName"] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(fc.FrontCheckError, match="dev-us-east-2.json"):
        fc.boundary_name("dev", aws_root)


def test_a_parameter_file_without_the_boundary_key_is_refused(aws_root: Path) -> None:
    (aws_root / "cloudformation" / "parameters" / "dev-us-east-2.json").write_text("{}", encoding="utf-8")
    with pytest.raises(fc.FrontCheckError, match="PermissionsBoundaryName"):
        fc.boundary_name("dev", aws_root)


def test_an_environment_outside_the_registry_is_refused(aws_root: Path) -> None:
    with pytest.raises(fc.FrontCheckError, match="not in the stack registry"):
        fc.boundary_name("qa", aws_root)


# (b) old layout ------------------------------------------------------------------------------------
def test_absent_legacy_stacks_pass(aws_root: Path) -> None:
    clients = factory()
    fc.check_legacy_layout("dev", clients, aws_root)
    assert clients.clients["cloudformation"].described == [LEGACY]


def test_a_legacy_stack_stops_naming_it(aws_root: Path) -> None:
    with pytest.raises(fc.FrontCheckError) as caught:
        fc.check_legacy_layout("dev", factory(existing={LEGACY}), aws_root)
    assert LEGACY in str(caught.value)
    assert "old layout" in str(caught.value)
    assert "nothing was changed" in str(caught.value)


def test_the_legacy_stack_of_the_other_environment_is_ignored(aws_root: Path) -> None:
    fc.check_legacy_layout("dev", factory(existing={"oecalc-sls-backend-prod"}), aws_root)


def test_an_unreadable_old_layout_fails_closed(aws_root: Path) -> None:
    clients = factory()
    clients.clients["cloudformation"].error = "AccessDenied"
    with pytest.raises(fc.FrontCheckError, match="AccessDenied"):
        fc.check_legacy_layout("dev", clients, aws_root)


@pytest.mark.parametrize("empty", [[], None])
def test_an_empty_legacy_list_is_refused_instead_of_passing(aws_root: Path, empty: object) -> None:
    edit_registry(aws_root, lambda data: data["legacyStacks"].update(dev=empty))
    with pytest.raises(fc.FrontCheckError, match="no legacyStacks list for dev"):
        fc.check_legacy_layout("dev", factory(), aws_root)


# (c) artifacts bucket --------------------------------------------------------------------------------
def test_the_bucket_check_passes_and_masks_the_name_before_using_it() -> None:
    clients = factory()
    events: list[str] = []
    bucket = clients.clients["s3"]
    original = bucket.head_bucket

    def recording_head(**kwargs: Any) -> dict[str, Any]:
        events.append("head")
        return original(**kwargs)  # type: ignore[no-any-return]

    def record_mask(name: str) -> None:
        events.append("mask")

    bucket.head_bucket = recording_head
    fc.check_artifacts_bucket(clients, ACCOUNT, BUCKET_PARAMETER, on_name=record_mask)
    assert events == ["mask", "head"]
    assert bucket.calls[0][1] == {"Bucket": BUCKET_NAME, "ExpectedBucketOwner": ACCOUNT}
    assert ("ssm", "us-east-2") in clients.requested
    assert ("s3", "us-east-2") in clients.requested


def test_a_missing_ssm_parameter_is_an_owner_action_for_add_ons() -> None:
    with pytest.raises(fc.FrontCheckError, match=r"owner action: account add-ons.*ParameterNotFound"):
        fc.check_artifacts_bucket(factory(parameters={}), ACCOUNT, BUCKET_PARAMETER)


def test_an_empty_ssm_value_is_an_owner_action_for_add_ons() -> None:
    with pytest.raises(fc.FrontCheckError, match=r"owner action: account add-ons.*is empty"):
        fc.check_artifacts_bucket(factory(parameters={BUCKET_PARAMETER: " "}), ACCOUNT, BUCKET_PARAMETER)


def test_a_bucket_of_another_owner_is_refused_without_naming_it() -> None:
    with pytest.raises(fc.FrontCheckError) as caught:
        fc.check_artifacts_bucket(factory(bucket=FakeBucket(head_error="403")), ACCOUNT, BUCKET_PARAMETER)
    assert "owner action: account add-ons" in str(caught.value)
    assert "expected owner failed (403)" in str(caught.value)
    assert BUCKET_NAME not in str(caught.value)


def test_a_bucket_in_another_region_is_refused() -> None:
    with pytest.raises(fc.FrontCheckError, match="Region is not us-east-2"):
        fc.check_artifacts_bucket(factory(bucket=FakeBucket(location="eu-west-1")), ACCOUNT, BUCKET_PARAMETER)


def test_an_unreadable_bucket_region_is_refused() -> None:
    bucket = FakeBucket()
    bucket.location_error = "AccessDenied"
    with pytest.raises(fc.FrontCheckError, match=r"cannot read the bucket Region \(AccessDenied\)"):
        fc.check_artifacts_bucket(factory(bucket=bucket), ACCOUNT, BUCKET_PARAMETER)


def test_a_transport_error_on_the_bucket_names_the_class_only() -> None:
    class Broken(FakeBucket):
        def head_bucket(self, **kwargs: Any) -> dict[str, Any]:
            raise EndpointConnectionError(endpoint_url="https://" + BUCKET_NAME + ".s3.amazonaws.com")

    with pytest.raises(fc.FrontCheckError) as caught:
        fc.check_artifacts_bucket(factory(bucket=Broken()), ACCOUNT, BUCKET_PARAMETER)
    assert "EndpointConnectionError" in str(caught.value)
    assert BUCKET_NAME not in str(caught.value)


# run_checks and the command line -----------------------------------------------------------------------
def test_every_check_runs_even_after_a_failure(aws_root: Path) -> None:
    clients = factory(policies=set(), existing={LEGACY}, parameters={})
    passed, failures = fc.run_checks("dev", clients, bucket=True, aws_root=aws_root)
    assert passed == []
    assert len(failures) == 3
    assert any("account baseline" in f for f in failures)
    assert any("old layout" in f for f in failures)
    assert any("account add-ons" in f for f in failures)


def test_the_bucket_check_runs_only_when_asked(aws_root: Path) -> None:
    clients = factory()
    passed, failures = fc.run_checks("dev", clients, aws_root=aws_root)
    assert (passed, failures) == (["permissions boundary", "old layout"], [])
    assert ("ssm", "us-east-2") not in clients.requested


def test_an_identity_that_cannot_be_verified_stops_before_any_check(aws_root: Path) -> None:
    clients = factory(sts=FakeSts(error=True))
    passed, failures = fc.run_checks("dev", clients, aws_root=aws_root)
    assert passed == []
    assert failures == ["cannot verify the caller identity (ClientError)"]
    assert ("iam", "us-east-2") not in clients.requested


def test_an_unexpected_aws_error_in_a_check_names_the_code_only(aws_root: Path) -> None:
    class Failing(FakeIam):
        def get_policy(self, PolicyArn: str) -> dict[str, Any]:
            raise EndpointConnectionError(endpoint_url="https://iam.example.invalid")

    clients = factory()
    clients.clients["iam"] = Failing(set())
    passed, failures = fc.run_checks("dev", clients, aws_root=aws_root)
    assert failures == ["permissions boundary: AWS call failed (EndpointConnectionError)"]
    assert passed == ["old layout"]


def test_the_command_line_prints_ok_lines_and_masks_the_bucket_first(
    aws_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = fc.main(["--env", "dev", "--bucket"], factory(), aws_root)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines == [
        f"::add-mask::{BUCKET_NAME}",
        "front check permissions boundary: ok",
        "front check old layout: ok",
        "front check artifacts bucket: ok",
    ]


def test_the_command_line_prints_no_id_in_a_failure(aws_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clients = factory(policies=set())
    clients.clients["iam"].error = "AccessDenied"
    code = fc.main(["--env", "dev"], clients, aws_root)
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith("::error::")
    assert ACCOUNT not in captured.out + captured.err
    assert "arn:" not in captured.out + captured.err


def test_the_command_line_redacts_ids_a_message_might_hold(aws_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clients = factory()
    clients.clients["sts"] = FakeSts(error=True)
    assert fc.main(["--env", "dev"], clients, aws_root) == 1
    assert ACCOUNT not in capsys.readouterr().err


def test_an_unknown_environment_or_argument_exits_with_two() -> None:
    assert fc.main(["--env", "qa"], factory()) == 2
    assert fc.main([], factory()) == 2


def test_help_exits_with_zero() -> None:
    assert fc.main(["--help"], factory()) == 0


def test_a_broken_registry_ends_the_run_with_one_named_error(
    aws_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (aws_root / "cloudformation" / "templates" / "stacks.json").write_text("[]", encoding="utf-8")
    assert fc.main(["--env", "dev"], factory(), aws_root) == 1
    assert "stack registry" in capsys.readouterr().err


def test_a_missing_bucket_key_in_the_registry_ends_the_run(aws_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit_registry(aws_root, lambda data: data.pop("artifactsBucketParameter"))
    assert fc.main(["--env", "dev", "--bucket"], factory(), aws_root) == 1
    assert "::error::" in capsys.readouterr().err


def test_script_errors_are_reported_without_a_traceback(
    aws_root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise ScriptError("registry unreadable")

    monkeypatch.setattr(fc, "run_checks", boom)
    assert fc.main(["--env", "dev"], factory(), aws_root) == 1
    assert "registry unreadable" in capsys.readouterr().err

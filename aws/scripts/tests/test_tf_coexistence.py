"""Tests of tf_coexistence.py with fake AWS clients (no AWS access)."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest

import tf_coexistence as tc
from fakes import FakeFactory, FakeSsm, client_error
from tf_state_checks import BUCKET_PARAMETER, state_prefix

BUCKET = "bckt-fake-tfstate-bucket"
ENV = "dev"
STATE_KEY = f"{state_prefix(ENV)}us-east-2/platform/data/terraform.tfstate"
LOCK_KEY = f"{STATE_KEY}.tflock"
ONE = [{"mode": "managed", "type": "aws_sqs_queue"}]
DATA_ONLY = [{"mode": "data", "type": "aws_caller_identity"}]


class FakeS3:
    def __init__(self, objects: dict[str, Any], error: str | None = None) -> None:
        self.objects = objects
        self.error = error
        self.reads: list[str] = []

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        if self.error:
            raise client_error(self.error, f"{BUCKET} 123456789012", "ListObjectsV2")
        return {"Contents": [{"Key": key, "Size": 10} for key in self.objects]}

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.reads.append(kwargs["Key"])
        body = self.objects[kwargs["Key"]]
        return {"Body": io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())}


class FakeCfn:
    def __init__(self, status: str | None) -> None:
        self.status = status

    def describe_stacks(self, **kwargs: Any) -> dict[str, Any]:
        if self.status is None:
            raise client_error("ValidationError", f"Stack with id {kwargs['StackName']} does not exist")
        return {"Stacks": [{"StackStatus": self.status}]}


def factory(
    status: str | None = None,
    objects: dict[str, Any] | None = None,
    ssm: FakeSsm | None = None,
    s3_error: str | None = None,
) -> FakeFactory:
    ssm = ssm if ssm is not None else FakeSsm({BUCKET_PARAMETER: BUCKET})
    return FakeFactory(ssm=ssm, s3=FakeS3(objects or {}, s3_error), cloudformation=FakeCfn(status))


def state(resources: list[dict[str, str]]) -> dict[str, Any]:
    return {"version": 4, "resources": resources}


@pytest.mark.parametrize(
    ("objects", "present"),
    [
        ({LOCK_KEY: b"not json"}, False),
        ({STATE_KEY: state([])}, False),
        ({STATE_KEY: state(DATA_ONLY), f"{state_prefix(ENV)}other.json": b"x"}, False),
        ({STATE_KEY: state(DATA_ONLY + ONE)}, True),
    ],
)
def test_state_objects_count_only_managed_resources(objects: dict[str, Any], present: bool) -> None:
    assert tc.terraform_present(ENV, factory(objects=objects), BUCKET) is present


@pytest.mark.parametrize(
    ("status", "present"),
    [
        ("CREATE_COMPLETE", True),
        ("ROLLBACK_COMPLETE", True),
        ("ROLLBACK_FAILED", True),
        ("CREATE_FAILED", True),
        ("DELETE_FAILED", True),
        ("UPDATE_ROLLBACK_FAILED", True),
        ("REVIEW_IN_PROGRESS", True),
        ("DELETE_COMPLETE", False),
        (None, False),
    ],
)
def test_root_stack_status_decides_presence(status: str | None, present: bool) -> None:
    assert tc.cloudformation_present(ENV, factory(status=status)) is present


@pytest.mark.parametrize(
    "fake",
    [
        factory(s3_error="AccessDenied"),
        factory(s3_error="SlowDown"),
        factory(objects={STATE_KEY: b"{broken"}),
        factory(ssm=FakeSsm(errors={BUCKET_PARAMETER: "AccessDeniedException"})),
    ],
)
def test_read_errors_fail_closed_without_values(fake: FakeFactory, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        tc.main(
            ["check", "--env", ENV, "--tool", "terraform", "--event", "workflow_dispatch", "--mode", "deploy"], fake
        )
        == 1
    )
    err = capsys.readouterr().err
    assert "owner action: account baseline" in err
    assert BUCKET not in err
    assert "123456789012" not in err


def test_missing_bucket_parameter_passes_only_in_the_cloudformation_path() -> None:
    fake = factory(status="CREATE_COMPLETE", ssm=FakeSsm())
    assert (
        tc.main(["check", "--env", ENV, "--tool", "cloudformation", "--event", "push", "--mode", "deploy"], fake) == 0
    )
    assert (
        tc.main(
            ["check", "--env", ENV, "--tool", "terraform", "--event", "workflow_dispatch", "--mode", "deploy"], fake
        )
        == 1
    )


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
@pytest.mark.parametrize("mode", ["deploy", "review-only", "destroy"])
@pytest.mark.parametrize("tool", ["cloudformation", "terraform"])
@pytest.mark.parametrize(("cfn_present", "tf_present"), [(False, False), (True, False), (False, True), (True, True)])
def test_matrix(
    tool: str, mode: str, event: str, cfn_present: bool, tf_present: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = factory(
        status="CREATE_COMPLETE" if cfn_present else None,
        objects={STATE_KEY: state(ONE if tf_present else [])},
    )
    selected, other = (cfn_present, tf_present) if tool == "cloudformation" else (tf_present, cfn_present)
    if mode == "review-only":
        expected = 0
    elif other:
        expected = 1
    elif not selected:
        expected = 1 if mode == "destroy" or event == "push" else 0
    else:
        expected = 0
    assert tc.main(["check", "--env", ENV, "--tool", tool, "--event", event, "--mode", mode], fake) == expected
    captured = capsys.readouterr()
    if expected and not other and mode == "deploy":
        assert f"first deploy of {tool} in {ENV} is manual: start Deploy by hand" in captured.err
    assert BUCKET not in captured.err + captured.out.replace(f"::add-mask::{BUCKET}", "")

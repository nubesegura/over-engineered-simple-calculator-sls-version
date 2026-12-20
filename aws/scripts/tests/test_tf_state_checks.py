"""Tests of tf_state_checks.py with fake AWS clients (no AWS access)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import EndpointConnectionError

import tf_state_checks as sc
from fakes import FakeFactory, FakeSsm, client_error
from iac_common import ScriptError

ROOT_HCL = Path(__file__).resolve().parents[2] / "terraform" / "environments" / "root.hcl"
BUCKET = "bckt-fake-tfstate-bucket"
ACCOUNT = "123456789012"
TLS_POLICY = {
    "Statement": [
        {"Effect": "Deny", "Principal": "*", "Action": "s3:*", "Condition": {"Bool": {"aws:SecureTransport": "false"}}}
    ]
}


class FakeS3:
    """A compliant state bucket; `overrides` replaces the answer of a method, `errors` makes it fail."""

    def __init__(self, overrides: dict[str, Any] | None = None, errors: dict[str, str] | None = None) -> None:
        self.answers: dict[str, Any] = {
            "head_bucket": {},
            "get_bucket_location": {"LocationConstraint": "us-east-2"},
            "get_bucket_versioning": {"Status": "Enabled"},
            "get_bucket_encryption": {"ServerSideEncryptionConfiguration": {"Rules": [{"x": 1}]}},
            "get_public_access_block": {"PublicAccessBlockConfiguration": dict.fromkeys(sc.PUBLIC_ACCESS_FLAGS, True)},
            "get_bucket_policy": {"Policy": json.dumps(TLS_POLICY)},
            "list_objects_v2": {"KeyCount": 0},
        }
        self.answers.update(overrides or {})
        self.errors = errors or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _call(self, name: str, kwargs: dict[str, Any]) -> Any:
        self.calls.append((name, kwargs))
        if name in self.errors:
            raise client_error(self.errors[name], f"arn:aws:s3:::{BUCKET} {ACCOUNT}", name)
        return self.answers[name]

    def head_bucket(self, **kwargs: Any) -> Any:
        return self._call("head_bucket", kwargs)

    def get_bucket_location(self, **kwargs: Any) -> Any:
        return self._call("get_bucket_location", kwargs)

    def get_bucket_versioning(self, **kwargs: Any) -> Any:
        return self._call("get_bucket_versioning", kwargs)

    def get_bucket_encryption(self, **kwargs: Any) -> Any:
        return self._call("get_bucket_encryption", kwargs)

    def get_public_access_block(self, **kwargs: Any) -> Any:
        return self._call("get_public_access_block", kwargs)

    def get_bucket_policy(self, **kwargs: Any) -> Any:
        return self._call("get_bucket_policy", kwargs)

    def list_objects_v2(self, **kwargs: Any) -> Any:
        return self._call("list_objects_v2", kwargs)


def factory_for(s3: FakeS3, ssm: FakeSsm | None = None) -> FakeFactory:
    return FakeFactory(ssm=ssm or FakeSsm({sc.BUCKET_PARAMETER: BUCKET}), s3=s3)


def run(factory: FakeFactory, env: str = "dev") -> tuple[list[str], list[str], list[str]]:
    names: list[str] = []
    passed, failures = sc.run_checks(env, factory, names.append)
    return passed, failures, names


def test_prefix_equals_the_backend_key_prefix_of_root_hcl() -> None:
    match = re.search(r'key\s*=\s*"([^"$]+)/\$\{', ROOT_HCL.read_text(encoding="utf-8"))
    assert match is not None
    assert match.group(1) + "/dev/" == sc.state_prefix("dev")
    assert match.group(1) + "/prod/" == sc.state_prefix("prod")


def test_compliant_bucket_passes_and_lists_the_prefix() -> None:
    s3 = FakeS3()
    passed, failures, names = run(factory_for(s3))
    assert failures == []
    assert len(passed) == 7
    assert names == [BUCKET]
    listing = [kwargs for name, kwargs in s3.calls if name == "list_objects_v2"]
    assert listing[0]["Prefix"] == sc.state_prefix("dev")


def test_ssm_is_read_in_the_stack_region() -> None:
    factory = factory_for(FakeS3())
    run(factory)
    assert ("ssm", "us-east-2") in factory.requested


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"get_bucket_location": {"LocationConstraint": "us-west-2"}}, "Region"),
        ({"get_bucket_versioning": {"Status": "Suspended"}}, "versioning"),
        ({"get_bucket_versioning": {}}, "versioning"),
        ({"get_bucket_encryption": {"ServerSideEncryptionConfiguration": {"Rules": []}}}, "encryption"),
        (
            {"get_public_access_block": {"PublicAccessBlockConfiguration": {"BlockPublicAcls": True}}},
            "IgnorePublicAcls, BlockPublicPolicy, RestrictPublicBuckets",
        ),
        ({"get_bucket_policy": {"Policy": json.dumps({"Statement": []})}}, "SecureTransport"),
        ({"get_bucket_policy": {"Policy": "not json"}}, "SecureTransport"),
        (
            {
                "get_bucket_policy": {
                    "Policy": json.dumps(
                        {"Statement": {"Effect": "Allow", "Condition": {"Bool": {"aws:SecureTransport": "false"}}}}
                    )
                }
            },
            "SecureTransport",
        ),
    ],
)
def test_a_missing_setting_is_reported(override: dict[str, Any], fragment: str) -> None:
    passed, failures, _ = run(factory_for(FakeS3(override)))
    assert len(failures) == 1
    assert failures[0].startswith(sc.BASELINE_ACTION)
    assert fragment in failures[0]
    assert len(passed) == 6


def test_a_single_statement_object_in_the_policy_is_accepted() -> None:
    policy = json.dumps({"Statement": TLS_POLICY["Statement"][0]})
    _, failures, _ = run(factory_for(FakeS3({"get_bucket_policy": {"Policy": policy}})))
    assert failures == []


@pytest.mark.parametrize(
    "method",
    [
        "get_bucket_encryption",
        "get_public_access_block",
        "get_bucket_policy",
    ],
)
def test_not_configured_answers_name_the_setting(method: str) -> None:
    codes = {
        "get_bucket_encryption": "ServerSideEncryptionConfigurationNotFoundError",
        "get_public_access_block": "NoSuchPublicAccessBlockConfiguration",
        "get_bucket_policy": "NoSuchBucketPolicy",
    }
    _, failures, _ = run(factory_for(FakeS3(errors={method: codes[method]})))
    assert len(failures) == 1
    assert "is not configured" in failures[0]


@pytest.mark.parametrize(
    "method",
    [
        "head_bucket",
        "get_bucket_location",
        "get_bucket_versioning",
        "get_bucket_encryption",
        "get_public_access_block",
        "get_bucket_policy",
        "list_objects_v2",
    ],
)
def test_access_denied_stops_with_the_owner_action(method: str) -> None:
    passed, failures, _ = run(factory_for(FakeS3(errors={method: "AccessDenied"})))
    assert len(failures) == 1
    assert failures[0].startswith(sc.BASELINE_ACTION)
    assert "AccessDenied" in failures[0]
    assert len(passed) == 6


def test_throttling_after_retries_stops_with_the_owner_action() -> None:
    _, failures, _ = run(factory_for(FakeS3(errors={"list_objects_v2": "SlowDown"})))
    assert failures == [
        f"{sc.BASELINE_ACTION}: list-objects-v2 on the state prefix was throttled after the SDK retries (SlowDown)"
    ]


def test_a_network_error_is_a_failure_not_a_crash() -> None:
    class Broken(FakeS3):
        def head_bucket(self, **kwargs: Any) -> Any:
            raise EndpointConnectionError(endpoint_url=f"https://{BUCKET}.s3.amazonaws.com")

    _, failures, _ = run(factory_for(Broken()))
    assert failures == [f"{sc.BASELINE_ACTION}: head-bucket failed (EndpointConnectionError)"]


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_ssm_value_stops_before_any_bucket_call(value: str) -> None:
    s3 = FakeS3()
    with pytest.raises(sc.StateCheckError, match="is empty"):
        run(factory_for(s3, FakeSsm({sc.BUCKET_PARAMETER: value})))
    assert s3.calls == []


def test_unreadable_ssm_parameter_stops() -> None:
    with pytest.raises(sc.StateCheckError, match=r"cannot be read \(AccessDenied\)"):
        run(factory_for(FakeS3(), FakeSsm(errors={sc.BUCKET_PARAMETER: "AccessDenied"})))


def test_ssm_throttling_stops() -> None:
    with pytest.raises(sc.StateCheckError, match=r"\(ThrottlingException\)"):
        run(factory_for(FakeS3(), FakeSsm(errors={sc.BUCKET_PARAMETER: "ThrottlingException"})))


def test_malformed_ssm_answer_stops() -> None:
    class Odd:
        def get_parameter(self, **_: Any) -> dict[str, Any]:
            return {}

    with pytest.raises(sc.StateCheckError, match="KeyError"):
        sc.read_bucket_name(FakeFactory(ssm=Odd()), lambda _: None)


def test_unknown_environment_is_refused() -> None:
    with pytest.raises(ScriptError):
        sc.state_prefix("staging")


@pytest.mark.parametrize(
    "output",
    [
        "Error: Error acquiring the state lock\n  AccessDenied: Access Denied status code: 403",
        "Error: Failed to save state: AccessDenied",
        "Error: Failed to load state: operation error S3: GetObject, https response error StatusCode: 403",
    ],
)
def test_lock_and_state_access_errors_are_mapped(output: str) -> None:
    assert sc.map_state_error(output) == "owner action: account baseline (state write or lock denied)"


@pytest.mark.parametrize("output", ["Error: Invalid value for variable", "AccessDenied on lambda:CreateFunction", ""])
def test_other_errors_are_not_mapped(output: str) -> None:
    assert sc.map_state_error(output) is None


def test_main_dev_prints_masks_first_and_no_name(capsys: pytest.CaptureFixture[str]) -> None:
    assert sc.main(["check-state-bucket", "--env", "dev"], factory_for(FakeS3())) == 0
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert lines[0] == f"::add-mask::{BUCKET}"
    assert "front check state bucket: ok" in lines
    assert not any("preflight" in line for line in lines)
    assert any("not proven" in line for line in lines)
    assert BUCKET not in "\n".join(lines[1:]) + err


def test_main_prod_reports_each_setting_by_name(capsys: pytest.CaptureFixture[str]) -> None:
    assert sc.main(["check-state-bucket", "--env", "prod"], factory_for(FakeS3())) == 0
    out = capsys.readouterr().out
    reported = [line for line in out.splitlines() if line.startswith("prod preflight state bucket setting: ")]
    assert len(reported) == 7
    assert "versioning Enabled" in out


def test_main_failure_redacts_ids_and_names(capsys: pytest.CaptureFixture[str]) -> None:
    s3 = FakeS3(errors={"head_bucket": "AccessDenied"})
    assert sc.main(["check-state-bucket", "--env", "dev"], factory_for(s3)) == 1
    out, err = capsys.readouterr()
    assert "owner action: account baseline" in err
    assert BUCKET not in err + out.split("\n", 1)[1]
    assert ACCOUNT not in err + out


def test_main_empty_ssm_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    factory = factory_for(FakeS3(), FakeSsm({sc.BUCKET_PARAMETER: ""}))
    assert sc.main(["check-state-bucket", "--env", "dev"], factory) == 1
    assert "owner action: account baseline" in capsys.readouterr().err


def test_main_rejects_unknown_arguments() -> None:
    assert sc.main(["check-state-bucket", "--env", "qa"]) == 2
    assert sc.main(["--help"]) == 0

"""Parameter and tag assembly: required values, masking order, region match, prod WAF read."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import cfn_params
from fakes import FakeFactory, FakeSsm, Output
from iac_common import ScriptError

REAL_CLOUDFORMATION = Path(__file__).resolve().parents[2] / "cloudformation"
EMAIL = "ops@mail.invalid"
POOL = "pool-fake-value"
CLIENT = "client-fake-value"
WAF_NAME = "/addons/test/regional-web-acl-arn"
WAF_ARN = "arn:aws:wafv2:us-east-2:" + "1" * 12 + ":regional/webacl/name/id"
WAF_LINE = "prod without WAF (APIGW-10-PROD-WAF)"
SECRETS = (EMAIL, POOL, CLIENT, WAF_ARN)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    target = tmp_path / "cloudformation"
    shutil.copytree(REAL_CLOUDFORMATION, target)
    return target


@pytest.fixture
def environ() -> dict[str, str]:
    return {
        "SUPPORT_EMAIL": EMAIL,
        "COGNITO_USER_POOL_ID": POOL,
        "COGNITO_APP_CLIENT_ID": CLIENT,
        "AWS_REGION": "us-east-2",
    }


def set_waf_name(root: Path, name: str) -> None:
    path = root / "templates" / "stacks.json"
    data = json.loads(path.read_text())
    data["webAclArnParameter"]["prod"] = name
    path.write_text(json.dumps(data))


def assemble(
    root: Path,
    environ: dict[str, str],
    env: str = "dev",
    ssm: FakeSsm | None = None,
    out: Output | None = None,
    factory: FakeFactory | None = None,
) -> cfn_params.Assembly:
    return cfn_params.assemble(
        env,
        environ=environ,
        factory=factory or FakeFactory(ssm=ssm or FakeSsm()),
        emit=out or Output(),
        cloudformation_root=root,
    )


def refusal(root: Path, environ: dict[str, str], env: str = "dev", **kwargs: object) -> str:
    with pytest.raises(ScriptError) as raised:
        assemble(root, environ, env, **kwargs)  # type: ignore[arg-type]
    return str(raised.value)


def test_dev_adds_the_three_run_time_values_and_an_empty_web_acl(root: Path, environ: dict[str, str]) -> None:
    factory = FakeFactory(ssm=FakeSsm())
    result = assemble(root, environ, factory=factory)
    assert result.parameters["SupportEmail"] == EMAIL
    assert result.parameters["CognitoUserPoolId"] == POOL
    assert result.parameters["CognitoAppClientId"] == CLIENT
    assert result.parameters["WebAclArn"] == ""
    assert result.parameters["EnvironmentType"] == "dev"
    assert factory.requested == []


def test_stack_tags_come_from_the_parameter_file(root: Path, environ: dict[str, str]) -> None:
    result = assemble(root, environ)
    assert set(result.tags) == {
        "team-owner",
        "project-name",
        "app-name",
        "repo-name",
        "env-type",
    }
    assert result.tags["env-type"] == "dev"


def test_masks_come_first_and_cover_email_and_cognito_ids(root: Path, environ: dict[str, str]) -> None:
    out = Output()
    assemble(root, environ, out=out)
    assert out.lines[:3] == [
        f"::add-mask::{EMAIL}",
        f"::add-mask::{POOL}",
        f"::add-mask::{CLIENT}",
    ]


def test_masks_are_emitted_even_when_the_run_is_refused(root: Path, environ: dict[str, str]) -> None:
    environ["AWS_REGION"] = "eu-west-1"
    out = Output()
    refusal(root, environ, out=out)
    assert out.lines[:3] == [
        f"::add-mask::{EMAIL}",
        f"::add-mask::{POOL}",
        f"::add-mask::{CLIENT}",
    ]


@pytest.mark.parametrize("variable", ["SUPPORT_EMAIL", "COGNITO_USER_POOL_ID", "COGNITO_APP_CLIENT_ID"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_an_empty_value_fails_naming_only_the_variable(
    root: Path, environ: dict[str, str], variable: str, blank: str
) -> None:
    environ[variable] = blank
    message = refusal(root, environ)
    assert variable in message
    assert not any(secret in message for secret in SECRETS)


def test_every_missing_variable_is_named(root: Path, environ: dict[str, str]) -> None:
    for name in ("SUPPORT_EMAIL", "COGNITO_APP_CLIENT_ID"):
        del environ[name]
    message = refusal(root, environ)
    assert "SUPPORT_EMAIL" in message
    assert "COGNITO_APP_CLIENT_ID" in message
    assert "COGNITO_USER_POOL_ID" not in message


@pytest.mark.parametrize("example", ["alerts-dev@example.com", "Alerts-Dev@Example.com"])
def test_the_template_example_address_is_refused(root: Path, environ: dict[str, str], example: str) -> None:
    environ["SUPPORT_EMAIL"] = example
    message = refusal(root, environ)
    assert "SUPPORT_EMAIL" in message
    assert example.lower() not in message.lower()


@pytest.mark.parametrize(
    ("aws_region", "samconfig_region"),
    [("eu-west-1", "us-east-2"), ("us-east-2", "eu-west-1")],
)
def test_a_region_mismatch_fails_before_credentials_are_used(
    root: Path,
    environ: dict[str, str],
    aws_region: str,
    samconfig_region: str,
) -> None:
    environ["AWS_REGION"] = aws_region
    path = root / "samconfig.toml"
    path.write_text(path.read_text().replace('"us-east-2"', f'"{samconfig_region}"'))
    factory = FakeFactory(ssm=FakeSsm())
    message = refusal(root, environ, factory=factory)
    assert "region" in message.lower()
    assert factory.requested == []


def test_region_must_match_the_stripped_region_of_the_parameter_file(root: Path, environ: dict[str, str]) -> None:
    path = root / "parameters" / "dev-us-east-2.json"
    data = json.loads(path.read_text())
    data["Parameters"]["StrippedRegion"] = "euwest1"
    path.write_text(json.dumps(data))
    assert "StrippedRegion" in refusal(root, environ)


def test_a_missing_aws_region_fails_naming_it(root: Path, environ: dict[str, str]) -> None:
    del environ["AWS_REGION"]
    assert "AWS_REGION" in refusal(root, environ)


def test_an_unknown_environment_fails(root: Path, environ: dict[str, str]) -> None:
    assert "staging" in refusal(root, environ, "staging")


def test_a_missing_tag_fails(root: Path, environ: dict[str, str]) -> None:
    path = root / "parameters" / "dev-us-east-2.json"
    data = json.loads(path.read_text())
    del data["Tags"]["app-name"]
    path.write_text(json.dumps(data))
    assert "app-name" in refusal(root, environ)


def test_the_env_type_tag_must_equal_the_environment(root: Path, environ: dict[str, str]) -> None:
    path = root / "parameters" / "dev-us-east-2.json"
    data = json.loads(path.read_text())
    data["Tags"]["env-type"] = "prod"
    path.write_text(json.dumps(data))
    assert "env-type" in refusal(root, environ)


def test_prod_reads_the_web_acl_from_the_name_in_the_registry(root: Path, environ: dict[str, str]) -> None:
    set_waf_name(root, WAF_NAME)
    ssm = FakeSsm(values={WAF_NAME: WAF_ARN})
    out = Output()
    result = assemble(root, environ, "prod", ssm=ssm, out=out)
    assert result.parameters["WebAclArn"] == WAF_ARN
    assert ssm.calls == [{"Name": WAF_NAME}]
    assert f"::add-mask::{WAF_ARN}" in out.lines
    assert WAF_LINE not in out.lines
    assert out.lines.index(f"::add-mask::{WAF_ARN}") >= 3


def test_prod_parameter_not_found_means_no_web_acl_with_a_summary_line(root: Path, environ: dict[str, str]) -> None:
    set_waf_name(root, WAF_NAME)
    out = Output()
    result = assemble(root, environ, "prod", ssm=FakeSsm(), out=out)
    assert result.parameters["WebAclArn"] == ""
    assert WAF_LINE in out.lines
    assert result.summary == [WAF_LINE]


def test_prod_without_a_registered_name_reads_nothing(root: Path, environ: dict[str, str]) -> None:
    factory = FakeFactory(ssm=FakeSsm())
    result = assemble(root, environ, "prod", factory=factory)
    assert result.parameters["WebAclArn"] == ""
    assert result.summary == [WAF_LINE]
    assert factory.requested == []


@pytest.mark.parametrize("code", ["AccessDeniedException", "ThrottlingException"])
def test_prod_any_other_read_error_fails_with_the_code_only(root: Path, environ: dict[str, str], code: str) -> None:
    set_waf_name(root, WAF_NAME)
    message = refusal(root, environ, "prod", ssm=FakeSsm(errors={WAF_NAME: code}))
    assert code in message
    assert WAF_NAME not in message


def test_prod_refuses_a_value_that_is_not_a_regional_web_acl_arn(root: Path, environ: dict[str, str]) -> None:
    set_waf_name(root, WAF_NAME)
    bad = "arn:aws:wafv2:us-east-1:" + "2" * 12 + ":global/webacl/name/id"
    message = refusal(root, environ, "prod", ssm=FakeSsm(values={WAF_NAME: bad}))
    assert bad not in message
    assert "WebAclArn" in message


def test_the_web_acl_client_uses_the_region_of_the_environment(root: Path, environ: dict[str, str]) -> None:
    set_waf_name(root, WAF_NAME)
    factory = FakeFactory(ssm=FakeSsm(values={WAF_NAME: WAF_ARN}))
    assemble(root, environ, "prod", factory=factory)
    assert factory.requested == [("ssm", "us-east-2")]


def test_no_message_holds_a_value(root: Path, environ: dict[str, str]) -> None:
    set_waf_name(root, WAF_NAME)
    messages = [
        refusal(root, {**environ, "AWS_REGION": "eu-west-1"}),
        refusal(root, {**environ, "SUPPORT_EMAIL": "alerts-dev@example.com"}),
        refusal(root, environ, "prod", ssm=FakeSsm(errors={WAF_NAME: "AccessDeniedException"})),
    ]
    for message in messages:
        assert not any(secret in message for secret in SECRETS)

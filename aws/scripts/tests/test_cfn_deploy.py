"""Deploy core: front check, change set, integrity, guard, execution and the job summary."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

import cfn_deploy
import cfn_package
from fakes import (
    FakeDeployCfn,
    FakeFactory,
    FakeLambda,
    FakeRunner,
    FakeS3,
    FakeSsm,
    FakeWaf,
    Output,
    PassThroughGuardForTests,
    client_error,
)
from iac_common import ScriptError

REAL_CLOUDFORMATION = Path(__file__).resolve().parents[2] / "cloudformation"
ROOT_DEV = "stk-useast2-oecalc-sls-dev"
CERTIFICATE_NAME = "/oecalc/dev/api-certificate-arn"
BUCKET = "artifact-bucket-fake"
EMAIL = "ops@mail.invalid"
POOL = "pool-fake-value"
CLIENT = "client-fake-value"
ARN = "arn:aws:cloudformation:us-east-2:" + "1" * 12 + ":stack/x/y"
FUNCTIONS = ["CalcAdd", "CalcSub", "CalcMul", "CalcDiv", "HistoryWriter", "HistoryReader"]
BASE_URL = "https://api.example.invalid"
REGIONAL = "d-regional-fake.execute-api.example.invalid"
API_ID = "apiidfake1"
WAF_NAME = "/addons/test/regional-web-acl-arn"
WAF_ARN = "arn:aws:wafv2:us-east-2:" + "2" * 12 + ":regional/webacl/name/id"


class World:
    """Everything one deploy touches, with fakes."""

    def __init__(self, tmp_path: Path, cfn: FakeDeployCfn, ssm: FakeSsm) -> None:
        cfn.outputs = {"ApiBaseUrl": BASE_URL, "ApiRegionalDomainName": REGIONAL, "ApiId": API_ID, "KmsKeyArn": ARN}
        cfn.resources = [
            {
                "LogicalResourceId": f"{name}Function",
                "ResourceType": "AWS::Lambda::Function",
                "PhysicalResourceId": name,
            }
            for name in FUNCTIONS
        ] + [{"LogicalResourceId": "BaseLayer", "ResourceType": "AWS::Lambda::LayerVersion", "PhysicalResourceId": "x"}]
        self.lambda_client = FakeLambda(FUNCTIONS)
        self.waf = FakeWaf()
        self.aws_root = tmp_path / "aws"
        shutil.copytree(REAL_CLOUDFORMATION, self.aws_root / "cloudformation")
        self.cfn = cfn
        self.ssm = ssm
        self.out = Output()
        self.guard = PassThroughGuardForTests()
        self.sleeps: list[float] = []
        self.package_calls: list[int] = []
        self.s3 = FakeS3()
        self.environ = {
            "SUPPORT_EMAIL": EMAIL,
            "COGNITO_USER_POOL_ID": POOL,
            "COGNITO_APP_CLIENT_ID": CLIENT,
            "AWS_REGION": "us-east-2",
            "RUNNER_TEMP": str(tmp_path),
        }
        self.packaged = tmp_path / "packaged.yaml"

    def packager(self, env: str, **kwargs: Any) -> cfn_package.PackageResult:
        self.package_calls.append(len(self.ssm.calls))
        lines = ["Resources:"]
        for logical_id, change_set_id in self.cfn.nested:
            key = f"prefix/{logical_id}.template"
            lines += [
                f"  {logical_id}:",
                "    Type: AWS::CloudFormation::Stack",
                "    Properties:",
                f"      TemplateURL: https://{BUCKET}.s3.us-east-2.amazonaws.com/{key}",
            ]
            self.s3.objects.setdefault((BUCKET, key), str(self.cfn.templates[change_set_id]).encode("utf-8"))
        self.packaged.write_text("\n".join(lines) if self.cfn.nested else "Resources: {}\n", encoding="utf-8")
        return cfn_package.PackageResult(self.packaged, BUCKET)

    def run(self, env: str = "dev", guard: Any = None, review_only: bool = False) -> cfn_deploy.DeployResult:
        return cfn_deploy.deploy(
            env,
            environ=self.environ,
            factory=FakeFactory(
                **{
                    "ssm": self.ssm,
                    "cloudformation": self.cfn,
                    "lambda": self.lambda_client,
                    "wafv2": self.waf,
                    "s3": self.s3,
                }
            ),
            runner=FakeRunner(),
            emit=self.out,
            sleep=self.sleeps.append,
            guard=guard or self.guard,
            packager=self.packager,
            aws_root=self.aws_root,
            review_only=review_only,
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path, FakeDeployCfn(status=None), FakeSsm(values={CERTIFICATE_NAME: "certificate-value"}))


def test_first_create_path_order_and_arguments(world: World) -> None:
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    world.run()

    assert world.cfn.writes() == ["create_change_set", "execute_change_set"]
    calls = world.cfn.calls
    assert calls.index("create_change_set") < calls.index("execute_change_set")
    assert world.cfn.last_create["ChangeSetType"] == "CREATE"
    assert world.cfn.last_create["StackName"] == ROOT_DEV
    assert world.cfn.last_create["IncludeNestedStacks"] is True
    assert world.cfn.last_create["Capabilities"] == ["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM", "CAPABILITY_AUTO_EXPAND"]
    assert world.cfn.last_create["TemplateBody"] == world.packaged.read_text(encoding="utf-8")
    keys = {item["ParameterKey"] for item in world.cfn.last_create["Parameters"]}
    assert {"SupportEmail", "CognitoUserPoolId", "CognitoAppClientId", "WebAclArn", "EnvironmentType"} <= keys
    tags = {item["Key"]: item["Value"] for item in world.cfn.last_create["Tags"]}
    assert tags["env-type"] == "dev"
    assert set(tags) == {"team-owner", "project-name", "app-name", "repo-name", "env-type"}
    assert world.cfn.executed["ChangeSetName"] == world.cfn.last_create["ChangeSetName"]
    assert world.cfn.get_template_calls
    assert world.guard.calls == [(ROOT_DEV, world.cfn.last_create["ChangeSetName"])]


def test_the_certificate_is_checked_before_packaging(world: World) -> None:
    world.run()
    assert world.ssm.calls[0]["Name"] == CERTIFICATE_NAME
    assert world.package_calls == [1]


def test_an_existing_stack_is_updated(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.run()
    assert world.cfn.last_create["ChangeSetType"] == "UPDATE"


def test_the_change_set_name_uses_the_run_numbers(world: World) -> None:
    world.environ.update({"GITHUB_RUN_ID": "77", "GITHUB_RUN_ATTEMPT": "2"})
    world.run()
    assert world.cfn.last_create["ChangeSetName"] == "deploy-77-2"


def test_a_missing_certificate_parameter_stops_before_any_change(world: World) -> None:
    world.ssm = FakeSsm()
    with pytest.raises(ScriptError, match="owner action: apply shared-resources for dev"):
        world.run()
    assert world.package_calls == []
    assert world.cfn.calls == []


def test_another_certificate_read_error_fails_with_the_code_only(world: World) -> None:
    world.ssm = FakeSsm(errors={CERTIFICATE_NAME: "AccessDeniedException"})
    with pytest.raises(ScriptError, match="AccessDeniedException") as raised:
        world.run()
    assert "owner action" not in str(raised.value)


def test_an_empty_change_set_is_a_success_and_is_deleted(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = "The submitted information didn't contain changes. Submit different information."
    result = world.run()
    assert "execute_change_set" not in world.cfn.calls
    assert "delete_change_set" in world.cfn.calls
    assert not result.executed
    assert any("no changes" in line for line in result.summary)


def test_an_empty_first_create_also_removes_the_empty_stack(world: World) -> None:
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = "No updates are to be performed."
    world.run()
    assert world.cfn.calls.count("delete_stack") == 1


def test_a_failed_change_set_with_another_reason_fails_with_the_reason_redacted(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = "Template error in account " + "9" * 12
    with pytest.raises(ScriptError, match="change set failed") as raised:
        world.run()
    assert "9" * 12 not in str(raised.value)
    assert "execute_change_set" not in world.cfn.calls


def test_a_failed_change_set_reason_never_prints_an_arn_bucket_key_or_account(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = (
        "S3 error: Access Denied for https://fake-bucket.s3.us-east-2.amazonaws.com/fake/key.yaml "
        "role arn:aws:iam::999999999999:role/fake-role"
    )
    with pytest.raises(ScriptError, match="change set failed") as raised:
        world.run()
    message = str(raised.value)
    for leaked in ("fake-bucket", "fake/key", "arn:aws", "fake-role", "999999999999"):
        assert leaked not in message
    assert "Access Denied" in message


def test_dev_rollback_complete_is_deleted_then_created_again(world: World) -> None:
    world.cfn.status = "ROLLBACK_COMPLETE"
    world.run()
    calls = world.cfn.calls
    assert calls.index("delete_stack") < calls.index("create_change_set")
    assert world.cfn.deleted_stacks == [ROOT_DEV]
    assert world.cfn.last_create["ChangeSetType"] == "CREATE"


def test_prod_rollback_complete_stops_with_status_and_next_step(world: World) -> None:
    world.environ["AWS_REGION"] = "us-east-2"
    world.ssm = FakeSsm(values={"/oecalc/prod/api-certificate-arn": "certificate-value"})
    world.cfn.status = "ROLLBACK_COMPLETE"
    with pytest.raises(ScriptError, match=r"ROLLBACK_COMPLETE.*next step"):
        world.run("prod")
    assert world.cfn.writes() == []


def test_an_unsafe_status_is_refused(world: World) -> None:
    world.cfn.status = "UPDATE_ROLLBACK_FAILED"
    with pytest.raises(ScriptError, match="UPDATE_ROLLBACK_FAILED"):
        world.run()
    assert world.cfn.writes() == []


def test_a_nested_template_that_differs_is_refused_and_not_executed(world: World) -> None:
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    world.s3.objects[(BUCKET, "prefix/AppStack.template")] = b"changed"
    with pytest.raises(ScriptError, match="differs from the upload"):
        world.run()
    assert "execute_change_set" not in world.cfn.calls
    assert world.cfn.deleted


def test_a_refusal_of_the_guard_stops_before_execution(world: World) -> None:
    def refuse(cfn: Any, *, stack_name: str, change_set_name: str) -> None:
        raise ScriptError("guard refused")

    with pytest.raises(ScriptError, match="guard refused"):
        world.run(guard=refuse)
    assert "execute_change_set" not in world.cfn.calls


def test_the_summary_lists_action_logical_id_type_and_replacement_without_ids(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    world.cfn.cs_changes["nested-cs"] = [("Modify", "CalcAddFunction", "AWS::Lambda::Function", "False")]
    result = world.run()
    text = "\n".join(result.summary)
    assert "Modify Something AWS::Lambda::Function replacement=" in text
    assert "AppStack: Modify CalcAddFunction AWS::Lambda::Function replacement=False" in text
    for hidden in ("nested-cs", "changeset-id", "stack-id", EMAIL, POOL, CLIENT):
        assert hidden not in text
        assert hidden not in world.out.text.replace(f"::add-mask::{hidden}", "")


def test_a_failed_execution_names_the_status(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.exec_result = "UPDATE_ROLLBACK_COMPLETE"
    with pytest.raises(ScriptError, match="UPDATE_ROLLBACK_COMPLETE"):
        world.run()


def test_waiting_is_bounded(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.in_progress_polls = 10_000
    with pytest.raises(ScriptError, match="timed out"):
        world.run()
    assert len(world.sleeps) == cfn_deploy.MAX_POLLS


def test_a_create_error_names_the_code_only(world: World) -> None:
    def fail(**kwargs: Any) -> None:
        raise client_error("AccessDenied", ARN, "CreateChangeSet")

    world.cfn.create_change_set = fail  # type: ignore[method-assign, assignment]
    with pytest.raises(ScriptError, match="AccessDenied") as raised:
        world.run()
    assert ARN not in str(raised.value)


def test_unknown_environment_fails(world: World) -> None:
    with pytest.raises(ScriptError, match="unknown environment"):
        world.run("qa")


def test_the_command_line_installs_the_real_guard_when_none_is_given(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[Any] = []

    def fake_make_guard(sleep: Any) -> Any:
        built.append(sleep)
        return world.guard

    monkeypatch.setattr(cfn_deploy, "make_guard", fake_make_guard)
    code = run_main(world, ["deploy", "--env", "dev"], guard=None)
    assert code == 0
    assert len(built) == 1
    assert world.guard.calls


class RefusingRoot(FakeDeployCfn):
    """A change set whose nested change set removes the application function."""

    def describe_change_set(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs["ChangeSetName"] == "nested-app":
            remove = {
                "Action": "Remove",
                "LogicalResourceId": "CalcAddFunction",
                "ResourceType": "AWS::Lambda::Function",
            }
            return {"Status": "CREATE_COMPLETE", "Changes": [{"Type": "Resource", "ResourceChange": remove}]}
        stack = {
            "Action": "Modify",
            "LogicalResourceId": "AppStack",
            "ResourceType": "AWS::CloudFormation::Stack",
            "Replacement": "False",
            "ChangeSetId": "nested-app",
        }
        return {"Status": "CREATE_COMPLETE", "Changes": [{"Type": "Resource", "ResourceChange": stack}]}


def test_the_real_guard_refuses_names_the_logical_ids_and_removes_the_empty_root() -> None:
    cfn = RefusingRoot(status="REVIEW_IN_PROGRESS")
    with pytest.raises(ScriptError, match=r"AppStack/CalcAddFunction \(AWS::Lambda::Function\)") as caught:
        cfn_deploy.make_guard(lambda seconds: None)(cfn, stack_name=ROOT_DEV, change_set_name="cs")
    assert "was deleted" in str(caught.value)
    assert cfn.calls.count("delete_change_set") == 1
    assert cfn.deleted_stacks == [ROOT_DEV]


def test_the_real_guard_keeps_an_existing_stack_when_it_refuses() -> None:
    cfn = RefusingRoot(status="UPDATE_COMPLETE")
    with pytest.raises(ScriptError):
        cfn_deploy.make_guard(lambda seconds: None)(cfn, stack_name=ROOT_DEV, change_set_name="cs")
    assert cfn.deleted_stacks == []


def test_a_failure_to_delete_the_empty_root_names_the_code_only() -> None:
    cfn = RefusingRoot(status="REVIEW_IN_PROGRESS")

    def fail(**kwargs: Any) -> dict[str, Any]:
        raise client_error("AccessDenied", "arn:aws:cloudformation:us-east-2:" + "1" * 12 + ":stack/x/y")

    cfn.delete_stack = fail  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="AccessDenied") as caught:
        cfn_deploy.make_guard(lambda seconds: None)(cfn, stack_name=ROOT_DEV, change_set_name="cs")
    assert "1" * 12 not in str(caught.value)


def run_main(world: World, argv: list[str], guard: Any = ...) -> int:
    return cfn_deploy.main(
        argv,
        environ=world.environ,
        factory=FakeFactory(
            **{
                "ssm": world.ssm,
                "cloudformation": world.cfn,
                "lambda": world.lambda_client,
                "wafv2": world.waf,
                "s3": world.s3,
            }
        ),
        guard=world.guard if guard is ... else guard,
        packager=world.packager,
        sleep=lambda seconds: None,
        aws_root=world.aws_root,
    )


# review-only mode ---------------------------------------------------------------------------------
def test_a_review_never_executes_deletes_the_change_set_and_the_empty_root(world: World) -> None:
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    result = world.run(review_only=True)
    assert "execute_change_set" not in world.cfn.calls
    assert world.cfn.writes() == ["create_change_set", "delete_change_set", "delete_stack"]
    assert world.cfn.deleted_stacks == [ROOT_DEV]
    assert world.guard.calls
    assert world.cfn.get_template_calls
    assert not result.executed
    assert result.outputs == {}
    assert any("review only" in line for line in result.summary)
    assert any(line.startswith("Add ") or " AWS::" in line for line in result.summary)


def test_a_review_runs_no_post_deploy_step(world: World) -> None:
    world.run(review_only=True)
    assert "describe_stack_resource" not in world.cfn.calls
    assert not world.lambda_client.calls


def test_a_review_of_an_existing_stack_keeps_the_stack(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.run(review_only=True)
    assert world.cfn.writes() == ["create_change_set", "delete_change_set"]
    assert world.cfn.deleted_stacks == []


def test_a_review_removes_the_root_only_while_it_is_review_in_progress(world: World) -> None:
    world.cfn.status = "CREATE_COMPLETE"
    world.cfn.kind = "CREATE"
    cfn_deploy._discard(world.cfn, ROOT_DEV, "cs", "CREATE")
    assert world.cfn.deleted_stacks == []


def test_a_review_with_no_changes_is_cleaned_up_too(world: World) -> None:
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = "The submitted information didn't contain changes."
    result = world.run(review_only=True)
    assert world.cfn.writes() == ["create_change_set", "delete_change_set", "delete_stack"]
    assert not result.executed


def test_a_review_that_the_guard_refuses_is_cleaned_up_and_reported(world: World) -> None:
    def refuse(cfn: Any, *, stack_name: str, change_set_name: str) -> None:
        raise ScriptError("guard refused")

    with pytest.raises(ScriptError, match="guard refused"):
        world.run(guard=refuse, review_only=True)
    assert "execute_change_set" not in world.cfn.calls
    assert "delete_change_set" in world.cfn.calls
    assert world.cfn.deleted_stacks == [ROOT_DEV]


def test_the_guard_waits_for_the_nested_change_sets_before_their_templates_are_read(world: World) -> None:
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    world.s3.objects[(BUCKET, "prefix/AppStack.template")] = b"x"
    templates_read_at_guard: list[int] = []

    def guard(cfn: Any, *, stack_name: str, change_set_name: str) -> None:
        templates_read_at_guard.append(len(cfn.get_template_calls))

    world.run(guard=guard)
    assert templates_read_at_guard == [0]
    assert len(world.cfn.get_template_calls) == 1


def test_a_review_that_fails_the_integrity_check_is_cleaned_up(world: World) -> None:
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    world.s3.objects[(BUCKET, "prefix/AppStack.template")] = b"changed"
    with pytest.raises(ScriptError, match="differs from the upload"):
        world.run(review_only=True)
    assert "execute_change_set" not in world.cfn.calls
    assert "delete_change_set" in world.cfn.calls


def test_a_failed_cleanup_after_a_refused_review_does_not_hide_the_refusal(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(cfn: Any, *, stack_name: str, change_set_name: str) -> None:
        raise ScriptError("guard refused")

    world.cfn.delete_error = "AccessDenied"
    with pytest.raises(ScriptError, match="guard refused"):
        world.run(guard=refuse, review_only=True)
    assert "cleanup after the refusal failed" in capsys.readouterr().err


def test_a_review_does_not_recover_a_rolled_back_stack(world: World) -> None:
    world.cfn.status = "ROLLBACK_COMPLETE"
    with pytest.raises(ScriptError, match="a review deletes nothing"):
        world.run(review_only=True)
    assert world.cfn.writes() == []


def test_a_review_is_refused_for_prod_before_any_call(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    with pytest.raises(ScriptError, match="only available for dev"):
        built.run("prod", review_only=True)
    assert built.cfn.calls == []
    assert built.ssm.calls == []


def test_the_review_command_line_writes_the_summary_and_no_outputs(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    github_output = tmp_path / "output.txt"
    world.environ.update({"GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(github_output)})
    assert run_main(world, ["deploy", "--env", "dev", "--review-only"]) == 0
    assert "execute_change_set" not in world.cfn.calls
    assert "review only" in summary.read_text()
    assert github_output.read_text() == ""


def test_the_review_command_line_refuses_prod(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    built = prod_world(tmp_path)
    assert run_main(built, ["deploy", "--env", "prod", "--review-only"]) == 1
    assert "only available for dev" in capsys.readouterr().err


POLICY_FILES = {
    "root": "stack-policy-root-prod.json",
    "DataStack": "stack-policy-data-prod.json",
    "SecurityStack": "stack-policy-security-prod.json",
}
NESTED_IDS = {"DataStack": "data-stack-physical", "SecurityStack": "security-stack-physical"}
ALLOW_ALL = {"Statement": [{"Effect": "Allow", "Action": "Update:*", "Principal": "*", "Resource": "*"}]}


def policy_for(logical_id: str, protected: str) -> str:
    deny = {
        "Effect": "Deny",
        "Action": ["Update:Replace", "Update:Delete"],
        "Principal": "*",
        "Resource": [f"LogicalResourceId/{protected}"],
    }
    return json.dumps({"Statement": [ALLOW_ALL["Statement"][0], deny]})


def add_nested_policies(built: World) -> None:
    """The registry map, the two nested policy files and the nested stacks, as fixtures."""
    templates = built.aws_root / "cloudformation" / "templates"
    registry = json.loads((templates / "stacks.json").read_text(encoding="utf-8"))
    registry["prodStackPolicies"] = POLICY_FILES
    (templates / "stacks.json").write_text(json.dumps(registry), encoding="utf-8")
    (templates / POLICY_FILES["DataStack"]).write_text(policy_for("DataStack", "HistoryTable"), encoding="utf-8")
    (templates / POLICY_FILES["SecurityStack"]).write_text(policy_for("SecurityStack", "MainKmsKey"), encoding="utf-8")
    built.cfn.resources += [
        {"LogicalResourceId": logical, "ResourceType": "AWS::CloudFormation::Stack", "PhysicalResourceId": physical}
        for logical, physical in NESTED_IDS.items()
    ]


def prod_world(tmp_path: Path, waf: bool = False) -> World:
    values = {"/oecalc/prod/api-certificate-arn": "certificate-value"}
    if waf:
        values[WAF_NAME] = WAF_ARN
    built = World(tmp_path, FakeDeployCfn(status="UPDATE_COMPLETE"), FakeSsm(values=values))
    add_nested_policies(built)
    if waf:
        path = built.aws_root / "cloudformation" / "templates" / "stacks.json"
        data = json.loads(path.read_text())
        data["webAclArnParameter"]["prod"] = WAF_NAME
        path.write_text(json.dumps(data))
    return built


def test_dev_has_no_hardening(world: World) -> None:
    world.run()
    assert "set_stack_policy" not in world.cfn.calls
    assert "update_termination_protection" not in world.cfn.calls
    assert world.waf.calls == []


def test_prod_sets_the_stack_policy_and_termination_protection_and_reads_them_back(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.run("prod")
    expected = (REAL_CLOUDFORMATION / "templates" / "stack-policy-root-prod.json").read_text(encoding="utf-8")
    assert json.loads(built.cfn.stack_policy or "") == json.loads(expected)
    assert built.cfn.termination_protection is True
    calls = built.cfn.calls
    assert calls.index("set_stack_policy") < calls.index("get_stack_policy")


def test_prod_hardening_also_runs_after_an_empty_change_set(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.cfn.cs_status = "FAILED"
    built.cfn.cs_reason = "didn't contain changes"
    built.run("prod")
    assert "set_stack_policy" in built.cfn.calls


def test_a_termination_protection_that_did_not_stick_fails(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.cfn.update_termination_protection = lambda **kwargs: {}  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="termination protection"):
        built.run("prod")


def test_a_stack_policy_that_differs_on_read_back_fails(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.cfn.get_stack_policy = lambda **kwargs: {"StackPolicyBody": "{}"}  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="stack policy"):
        built.run("prod")


def test_a_hardening_error_names_the_code_only(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.cfn.protect_error = "AccessDenied"
    with pytest.raises(ScriptError, match="AccessDenied"):
        built.run("prod")


def test_only_the_two_outputs_reach_the_workflow_and_the_regional_name_is_masked(world: World) -> None:
    result = world.run()
    assert result.outputs == {"ApiBaseUrl": BASE_URL, "ApiRegionalDomainName": REGIONAL}
    assert f"::add-mask::{REGIONAL}" in world.out.lines
    assert API_ID not in "\n".join(result.summary)


def test_a_missing_output_fails_naming_it(world: World) -> None:
    del world.cfn.outputs["ApiRegionalDomainName"]
    with pytest.raises(ScriptError, match="ApiRegionalDomainName"):
        world.run()


def test_equal_aliases_pass_and_every_function_is_compared(world: World) -> None:
    result = world.run()
    assert len(world.lambda_client.calls) == 12
    assert ("CalcAdd", "live") in world.lambda_client.calls
    assert ("CalcAdd", None) in world.lambda_client.calls
    assert any("aliases match" in line for line in result.summary)


@pytest.mark.parametrize(
    "field_name",
    [
        "Environment",
        "TracingConfig",
        "Layers",
        "Timeout",
        "Handler",
        "MemorySize",
        "Runtime",
        "Architectures",
        "LoggingConfig",
    ],
)
def test_an_alias_difference_names_the_function_and_the_field_only(world: World, field_name: str) -> None:
    world.lambda_client.overrides[("CalcDiv", "live")] = {field_name: "stale-fake-value"}
    with pytest.raises(ScriptError, match=f"CalcDivFunction.{field_name}") as raised:
        world.run()
    assert "stale-fake-value" not in str(raised.value)


def test_a_difference_in_an_unlisted_field_is_ignored(world: World) -> None:
    world.lambda_client.overrides[("CalcDiv", "live")] = {"FunctionName": "other", "Version": "3"}
    world.run()


def test_an_application_stack_without_functions_fails(world: World) -> None:
    world.cfn.resources = []
    with pytest.raises(ScriptError, match="no function"):
        world.run()


def test_the_prod_web_acl_matches(tmp_path: Path) -> None:
    built = prod_world(tmp_path, waf=True)
    built.waf.attached = WAF_ARN
    result = built.run("prod")
    assert built.waf.calls == [f"arn:aws:apigateway:us-east-2::/restapis/{API_ID}/stages/prod"]
    assert "WAF associated" in result.summary
    assert WAF_ARN not in "\n".join(result.summary) + built.out.text.replace(f"::add-mask::{WAF_ARN}", "")


def test_a_different_web_acl_fails_without_printing_either_arn(tmp_path: Path) -> None:
    built = prod_world(tmp_path, waf=True)
    built.waf.attached = WAF_ARN.replace("name/id", "other/id")
    with pytest.raises(ScriptError, match="differs") as raised:
        built.run("prod")
    assert "arn:aws" not in str(raised.value)


def test_a_missing_web_acl_fails_when_one_is_expected(tmp_path: Path) -> None:
    built = prod_world(tmp_path, waf=True)
    with pytest.raises(ScriptError, match="no web ACL"):
        built.run("prod")


def test_an_unexpected_web_acl_fails_when_none_is_expected(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.waf.attached = WAF_ARN
    with pytest.raises(ScriptError, match="unexpected web ACL") as raised:
        built.run("prod")
    assert WAF_ARN not in str(raised.value)


def test_prod_without_a_web_acl_reports_the_deviation(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    result = built.run("prod")
    assert "no WAF (deviation APIGW-10-PROD-WAF)" in result.summary


def test_a_web_acl_error_names_the_code_only(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.waf.error = "AccessDeniedException"
    with pytest.raises(ScriptError, match="AccessDeniedException"):
        built.run("prod")


def test_the_missing_web_acl_error_of_the_service_means_none(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.waf.error = "WAFNonexistentItemException"
    result = built.run("prod")
    assert "no WAF (deviation APIGW-10-PROD-WAF)" in result.summary


def test_the_command_line_writes_the_summary_and_the_outputs(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    github_output = tmp_path / "output.txt"
    world.environ.update({"GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(github_output)})
    code = cfn_deploy.main(
        ["deploy", "--env", "dev"],
        environ=world.environ,
        factory=FakeFactory(
            **{
                "ssm": world.ssm,
                "cloudformation": world.cfn,
                "lambda": world.lambda_client,
                "wafv2": world.waf,
                "s3": world.s3,
            }
        ),
        guard=world.guard,
        packager=world.packager,
        sleep=lambda seconds: None,
        aws_root=world.aws_root,
    )
    assert code == 0
    assert github_output.read_text().splitlines() == [f"ApiBaseUrl={BASE_URL}", f"ApiRegionalDomainName={REGIONAL}"]
    assert "AWS::Lambda::Function" in summary.read_text()


def destroy_world(tmp_path: Path, status: str | None = "UPDATE_COMPLETE") -> World:
    built = World(tmp_path, FakeDeployCfn(status=status), FakeSsm())
    built.cfn.resources = [
        {"LogicalResourceId": name, "ResourceType": "AWS::CloudFormation::Stack", "PhysicalResourceId": f"{ARN}/{name}"}
        for name in ("SecurityStack", "MessagingStack", "DataStack", "AppStack")
    ]
    built.cfn.nested_status = {f"{ARN}/{name}": "CREATE_COMPLETE" for name in ("SecurityStack", "AppStack")}
    built.cfn.nested_status[f"{ARN}/MessagingStack"] = "UPDATE_COMPLETE"
    built.cfn.nested_status[f"{ARN}/DataStack"] = "CREATE_COMPLETE"
    return built


def run_destroy(built: World, env: str = "dev", mode: str = "plan") -> list[str]:
    return cfn_deploy.destroy(
        env,
        mode,
        factory=FakeFactory(cloudformation=built.cfn),
        emit=built.out,
        sleep=built.sleeps.append,
        aws_root=built.aws_root,
    )


def test_destroy_plan_lists_the_root_and_nested_stacks_and_writes_nothing(tmp_path: Path) -> None:
    built = destroy_world(tmp_path)
    lines = run_destroy(built)
    assert lines[0] == f"{ROOT_DEV}: UPDATE_COMPLETE"
    assert "SecurityStack: CREATE_COMPLETE" in lines
    assert "MessagingStack: UPDATE_COMPLETE" in lines
    assert "AppStack: CREATE_COMPLETE" in lines
    assert built.cfn.writes() == []
    assert ARN not in "\n".join(lines) + built.out.text


def test_destroy_plan_of_a_missing_stack_says_so(tmp_path: Path) -> None:
    built = destroy_world(tmp_path, status=None)
    assert run_destroy(built) == [f"{ROOT_DEV}: not found, nothing to delete"]
    assert built.cfn.writes() == []


def test_destroy_deletes_the_root_only_and_waits_for_the_deletion(tmp_path: Path) -> None:
    built = destroy_world(tmp_path)
    lines = run_destroy(built, mode="destroy")
    assert built.cfn.writes() == ["delete_stack"]
    assert built.cfn.deleted_stacks == [ROOT_DEV]
    assert built.sleeps
    assert lines[-1] == f"{ROOT_DEV}: deleted"


def test_destroy_of_a_missing_stack_deletes_nothing(tmp_path: Path) -> None:
    built = destroy_world(tmp_path, status=None)
    run_destroy(built, mode="destroy")
    assert built.cfn.writes() == []


def test_destroy_that_fails_names_the_status(tmp_path: Path) -> None:
    built = destroy_world(tmp_path)
    built.cfn.delete_status = "DELETE_FAILED"
    with pytest.raises(ScriptError, match="DELETE_FAILED"):
        run_destroy(built, mode="destroy")


def test_destroy_error_names_the_code_only(tmp_path: Path) -> None:
    built = destroy_world(tmp_path)

    def fail(**kwargs: Any) -> None:
        raise client_error("AccessDenied", ARN, "DeleteStack")

    built.cfn.delete_stack = fail  # type: ignore[method-assign, assignment]
    with pytest.raises(ScriptError, match="AccessDenied") as raised:
        run_destroy(built, mode="destroy")
    assert ARN not in str(raised.value)


@pytest.mark.parametrize("mode", ["plan", "destroy"])
def test_destroy_of_prod_is_refused_before_any_call(tmp_path: Path, mode: str) -> None:
    built = destroy_world(tmp_path)
    with pytest.raises(ScriptError, match="prod"):
        run_destroy(built, env="prod", mode=mode)
    assert built.cfn.calls == []


def test_destroy_with_an_unknown_mode_is_refused(tmp_path: Path) -> None:
    built = destroy_world(tmp_path)
    with pytest.raises(ScriptError, match="mode"):
        run_destroy(built, mode="apply")
    assert built.cfn.calls == []


def test_the_destroy_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    built = destroy_world(tmp_path)
    factory = FakeFactory(cloudformation=built.cfn)

    def run(argv: list[str]) -> int:
        return cfn_deploy.main(
            argv, environ=built.environ, factory=factory, aws_root=built.aws_root, sleep=built.sleeps.append
        )

    assert run(["destroy", "--env", "dev", "--mode", "plan"]) == 0
    assert f"{ROOT_DEV}: UPDATE_COMPLETE" in capsys.readouterr().out
    assert run(["destroy", "--env", "prod", "--mode", "destroy"]) == 1
    assert "prod" in capsys.readouterr().err


def set_registry(world: World, update: Any) -> None:
    path = world.aws_root / "cloudformation" / "templates" / "stacks.json"
    data = json.loads(path.read_text())
    update(data)
    path.write_text(json.dumps(data))


def test_the_certificate_name_comes_from_the_stack_registry(world: World) -> None:
    set_registry(world, lambda data: data["certificateParameter"].update(dev="/registry/name/from-file"))
    world.ssm = FakeSsm(values={"/registry/name/from-file": "certificate-value"})
    world.run()
    assert world.ssm.calls[0]["Name"] == "/registry/name/from-file"


@pytest.mark.parametrize("broken", ["absent", "empty", "no-env"])
def test_a_missing_certificate_key_in_the_registry_is_a_named_error(world: World, broken: str) -> None:
    def update(data: dict[str, Any]) -> None:
        if broken == "absent":
            del data["certificateParameter"]
        elif broken == "empty":
            data["certificateParameter"]["dev"] = ""
        else:
            del data["certificateParameter"]["dev"]

    set_registry(world, update)
    with pytest.raises(ScriptError, match="certificateParameter"):
        world.run()
    assert world.package_calls == []
    assert world.ssm.calls == []


# -- no raw traceback, ARN, account id or bucket name reaches the log ---------------------------

LEAKY = f"User arn:aws:iam::{'7' * 12}:role/x is not allowed on arn:aws:s3:::secret-bucket-fake"


def assert_clean(text: str) -> None:
    for leaked in ("7" * 12, "secret-bucket-fake", "arn:aws", "Traceback"):
        assert leaked not in text


def test_a_failing_nested_change_summary_names_the_code_only(world: World) -> None:
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    original = world.cfn.describe_change_set

    def describe(**kwargs: Any) -> dict[str, Any]:
        if kwargs["ChangeSetName"] == "nested-cs":
            raise client_error("AccessDenied", LEAKY, "DescribeChangeSet")
        return original(**kwargs)

    world.cfn.describe_change_set = describe  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="AccessDenied") as raised:
        world.run()
    assert_clean(str(raised.value))
    assert "execute_change_set" not in world.cfn.calls


def test_the_nested_changes_are_read_by_following_the_nested_change_set_id(world: World) -> None:
    world.cfn.status = "UPDATE_COMPLETE"
    world.cfn.nested = [("AppStack", "nested-cs")]
    world.cfn.templates["nested-cs"] = "x"
    world.cfn.cs_changes["nested-cs"] = [("Modify", "CalcAddFunction", "AWS::Lambda::Function", "False")]
    world.run()
    nested_calls = [call for call in world.cfn.describe_calls if call["ChangeSetName"] == "nested-cs"]
    assert nested_calls
    assert all("StackName" not in call and "IncludeNestedStacks" not in call for call in nested_calls)


def test_a_missing_stack_policy_file_names_the_error_class_only(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    (built.aws_root / "cloudformation" / "templates" / "stack-policy-root-prod.json").unlink()
    with pytest.raises(ScriptError, match="FileNotFoundError") as raised:
        built.run("prod")
    assert str(tmp_path) not in str(raised.value)


def test_an_unexpected_error_in_a_deploy_prints_a_neutral_message(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(env: str, **kwargs: Any) -> cfn_package.PackageResult:
        raise OSError(LEAKY)

    code = cfn_deploy.main(
        ["deploy", "--env", "dev"],
        environ=world.environ,
        factory=FakeFactory(ssm=world.ssm, cloudformation=world.cfn, s3=world.s3),
        guard=world.guard,
        packager=broken,
        sleep=lambda seconds: None,
        aws_root=world.aws_root,
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "OSError" in captured.err
    assert "deploy" in captured.err
    assert_clean(captured.out + captured.err)


def test_an_unexpected_error_in_a_destroy_prints_a_neutral_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    built = destroy_world(tmp_path)

    def broken(**kwargs: Any) -> dict[str, Any]:
        raise KeyError(LEAKY)

    built.cfn.describe_stacks = broken  # type: ignore[method-assign]
    code = cfn_deploy.main(
        ["destroy", "--env", "dev", "--mode", "plan"],
        environ=built.environ,
        factory=FakeFactory(cloudformation=built.cfn),
        aws_root=built.aws_root,
        sleep=lambda seconds: None,
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "KeyError" in captured.err
    assert_clean(captured.out + captured.err)


# quality gate items (QG-005, QG-009, QG-025, QG-027) -----------------------------------------------
def test_a_failed_change_set_reason_hides_the_bucket_the_arn_and_the_key(world: World) -> None:
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = f"Access denied to {BUCKET} for {ARN} at s3://other-bucket/some/key.template"
    with pytest.raises(ScriptError, match="change set failed") as caught:
        world.run()
    message = str(caught.value)
    assert BUCKET not in message
    assert "other-bucket" not in message
    assert "arn:aws" not in message
    assert "1" * 12 not in message


def test_a_failed_change_set_is_discarded_with_the_empty_root(world: World) -> None:
    world.cfn.cs_status = "FAILED"
    world.cfn.cs_reason = "something broke"
    with pytest.raises(ScriptError, match="change set failed"):
        world.run()
    assert "delete_change_set" in world.cfn.calls
    assert world.cfn.deleted_stacks == [ROOT_DEV]


def test_a_timed_out_change_set_is_discarded(world: World) -> None:
    world.cfn.cs_status = "CREATE_PENDING"
    with pytest.raises(ScriptError, match="timed out waiting for the change set"):
        world.run()
    assert "delete_change_set" in world.cfn.calls
    assert world.cfn.deleted_stacks == [ROOT_DEV]


def test_an_unreadable_change_set_is_discarded(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise client_error("AccessDenied")

    monkeypatch.setattr(world.cfn, "describe_change_set", broken)
    with pytest.raises(ScriptError, match="cannot read the change set"):
        world.run()
    assert "delete_change_set" in world.cfn.calls


def test_the_change_set_name_is_unique_per_local_run(world: World) -> None:
    first = cfn_deploy._change_set_name({})
    assert first.startswith("deploy-local-")
    assert first != cfn_deploy._change_set_name({})


def test_the_certificate_is_checked_before_the_parameters_are_assembled(world: World) -> None:
    world.ssm.values.clear()
    world.environ.pop("SUPPORT_EMAIL")
    with pytest.raises(ScriptError, match="owner action"):
        world.run()


def test_an_output_value_with_a_line_break_is_refused(world: World, tmp_path: Path) -> None:
    world.cfn.outputs["ApiBaseUrl"] = "https://api.example.invalid\nInjected=1"
    target = tmp_path / "github_output"
    world.environ["GITHUB_OUTPUT"] = str(target)
    assert run_main(world, ["deploy", "--env", "dev"]) == 1
    assert not target.exists()


def test_output_lines_reject_carriage_returns() -> None:
    with pytest.raises(ScriptError, match="ApiBaseUrl"):
        cfn_deploy._output_lines({"ApiBaseUrl": "a\rb"})
    assert cfn_deploy._output_lines({"k": "v"}) == ["k=v"]


def test_prod_sets_each_nested_policy_on_its_nested_stack_and_reads_it_back(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.run("prod")
    templates = built.aws_root / "cloudformation" / "templates"
    for logical, physical in NESTED_IDS.items():
        expected = json.loads((templates / POLICY_FILES[logical]).read_text(encoding="utf-8"))
        assert json.loads(built.cfn.nested_policies[physical]) == expected
    root_policy = json.loads((templates / POLICY_FILES["root"]).read_text(encoding="utf-8"))
    assert json.loads(built.cfn.stack_policy or "") == root_policy
    assert any("nested stack policies attached" in line for line in built.out.lines)


def test_the_nested_policies_are_applied_after_the_root_policy(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.run("prod")
    sets = [i for i, call in enumerate(built.cfn.calls) if call == "set_stack_policy"]
    assert len(sets) == 3
    assert built.cfn.calls.index("get_stack_policy") < sets[1]


def test_a_refused_nested_policy_fails_the_prod_job_without_an_id(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.cfn.policy_error[NESTED_IDS["DataStack"]] = "AccessDenied"
    with pytest.raises(ScriptError, match="DataStack.*AccessDenied") as raised:
        built.run("prod")
    assert NESTED_IDS["DataStack"] not in str(raised.value)


def test_a_nested_policy_that_differs_on_read_back_fails_the_prod_job(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    original = built.cfn.get_stack_policy

    def read(**kwargs: Any) -> dict[str, Any]:
        if kwargs["StackName"] == NESTED_IDS["SecurityStack"]:
            return {"StackPolicyBody": json.dumps(ALLOW_ALL)}
        return original(**kwargs)

    built.cfn.get_stack_policy = read  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="SecurityStack.*differs") as raised:
        built.run("prod")
    assert NESTED_IDS["SecurityStack"] not in str(raised.value)


def test_an_empty_nested_policy_read_back_fails_the_prod_job(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    original = built.cfn.get_stack_policy
    built.cfn.get_stack_policy = lambda **kw: {} if kw["StackName"] == NESTED_IDS["DataStack"] else original(**kw)  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="DataStack"):
        built.run("prod")


def test_a_missing_nested_stack_fails_the_prod_job_naming_the_logical_id(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    built.cfn.resources = [r for r in built.cfn.resources if r["LogicalResourceId"] != "SecurityStack"]
    with pytest.raises(ScriptError, match="SecurityStack"):
        built.run("prod")


def test_a_registry_without_the_policy_map_fails_the_prod_job(tmp_path: Path) -> None:
    built = prod_world(tmp_path)
    path = built.aws_root / "cloudformation" / "templates" / "stacks.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    del registry["prodStackPolicies"]
    path.write_text(json.dumps(registry), encoding="utf-8")
    with pytest.raises(ScriptError, match="prodStackPolicies"):
        built.run("prod")


def test_a_listing_error_of_the_nested_stacks_names_the_code_only(tmp_path: Path) -> None:
    built = prod_world(tmp_path)

    def fail(**kwargs: Any) -> dict[str, Any]:
        raise client_error("AccessDenied", ARN, "ListStackResources")

    built.cfn.list_stack_resources = fail  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="AccessDenied") as raised:
        built.run("prod")
    assert "1" * 12 not in str(raised.value)


def test_the_capabilities_include_named_iam(world: World) -> None:
    world.run()
    assert set(world.cfn.last_create["Capabilities"]) == {
        "CAPABILITY_IAM",
        "CAPABILITY_NAMED_IAM",
        "CAPABILITY_AUTO_EXPAND",
    }


def rehearsal_world(tmp_path: Path) -> World:
    built = World(tmp_path, FakeDeployCfn(status="UPDATE_COMPLETE"), FakeSsm())
    add_nested_policies(built)
    return built


def rehearse(built: World, env: str = "dev") -> list[str]:
    return cfn_deploy.check_nested_policy(
        env, factory=FakeFactory(cloudformation=built.cfn), emit=built.out, aws_root=built.aws_root
    )


def test_the_rehearsal_sets_the_prod_policies_reads_them_back_and_restores_allow_all(tmp_path: Path) -> None:
    built = rehearsal_world(tmp_path)
    seen: dict[str, str] = {}
    original = built.cfn.get_stack_policy

    def read(**kwargs: Any) -> dict[str, Any]:
        result: dict[str, Any] = original(**kwargs)
        seen.setdefault(kwargs["StackName"], result.get("StackPolicyBody", ""))
        return result

    built.cfn.get_stack_policy = read  # type: ignore[method-assign]
    lines = rehearse(built)
    assert "set_stack_policy" in built.cfn.calls
    for logical, physical in NESTED_IDS.items():
        assert "Deny" in seen[physical], logical
        assert json.loads(built.cfn.nested_policies[physical]) == ALLOW_ALL
    assert built.cfn.stack_policy is None
    assert "update_termination_protection" not in built.cfn.calls
    assert lines and all("physical" not in line for line in lines)


def test_the_rehearsal_is_refused_for_prod_before_any_call(tmp_path: Path) -> None:
    built = rehearsal_world(tmp_path)
    with pytest.raises(ScriptError, match="dev"):
        rehearse(built, "prod")
    assert built.cfn.calls == []


def test_the_rehearsal_restores_allow_all_even_when_the_read_back_differs(tmp_path: Path) -> None:
    built = rehearsal_world(tmp_path)
    original = built.cfn.get_stack_policy
    count = {"n": 0}

    def read(**kwargs: Any) -> dict[str, Any]:
        count["n"] += 1
        if count["n"] == 1:
            return {"StackPolicyBody": "{}"}
        return original(**kwargs)

    built.cfn.get_stack_policy = read  # type: ignore[method-assign]
    with pytest.raises(ScriptError, match="differs"):
        rehearse(built)
    for physical in NESTED_IDS.values():
        assert json.loads(built.cfn.nested_policies[physical]) == ALLOW_ALL


def test_a_refusal_in_the_rehearsal_fails_naming_the_code(tmp_path: Path) -> None:
    built = rehearsal_world(tmp_path)
    built.cfn.policy_error[NESTED_IDS["DataStack"]] = "AccessDenied"
    with pytest.raises(ScriptError, match="DataStack.*AccessDenied"):
        rehearse(built)


def test_the_rehearsal_of_a_missing_root_stack_fails(tmp_path: Path) -> None:
    built = rehearsal_world(tmp_path)
    built.cfn.status = None
    with pytest.raises(ScriptError, match="not found"):
        rehearse(built)


def test_the_rehearsal_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    built = rehearsal_world(tmp_path)
    code = cfn_deploy.main(
        ["check-nested-policy", "--env", "dev"],
        environ={},
        factory=FakeFactory(cloudformation=built.cfn),
        aws_root=built.aws_root,
    )
    assert code == 0
    assert built.cfn.nested_policies
    code = cfn_deploy.main(
        ["check-nested-policy", "--env", "prod"],
        environ={},
        factory=FakeFactory(cloudformation=built.cfn),
        aws_root=built.aws_root,
    )
    assert code == 1
    assert "refused" in capsys.readouterr().err


def test_a_guard_refusal_does_not_print_a_cleanup_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    refusing = World(tmp_path, RefusingRoot(status=None), FakeSsm(values={CERTIFICATE_NAME: "certificate-value"}))
    with pytest.raises(ScriptError, match="guard refused"):
        refusing.run(guard=cfn_deploy.make_guard(lambda seconds: None))
    assert refusing.cfn.calls.count("delete_change_set") == 1
    assert "cleanup" not in capsys.readouterr().err

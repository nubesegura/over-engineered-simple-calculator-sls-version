"""Snapshot tool: read-only calls, masking, ordering, counts on a CloudFormation-shaped fixture, output paths."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import parity_snapshot
from fakes import FakeRunner, client_error, completed
from iac_common import ScriptError
from parity_snapshot import Collector, Masker, Names, ReadOnlyClient, check_output_path, run

FIXTURES = Path(__file__).parent / "fixtures" / "parity"
ACCOUNT = "123456789012"
OTHER_ACCOUNT = "210987654321"
API_ID = "abc123def4"
KEY_ID = "1234abcd-12ab-34cd-56ef-1234567890ab"
BUCKET = "bkt-private-artifacts-example"
EMAIL = "someone.private@corp-example.net"
CLIENT_ID = "clientidprivate123"
TAGS = {
    "team-owner": "nube-segura",
    "project-name": "over-engineered-calculator",
    "app-name": "calc-api",
    "repo-name": "over-engineered-simple-calculator-sls-version",
}
REGION = "us-east-2"
SERVICES = ("calc-add", "calc-sub", "calc-mul", "calc-div", "history-writer", "history-reader")


def arn(service: str, resource: str, account: str = ACCOUNT, region: str = REGION) -> str:
    return f"arn:aws:{service}:{region}:{account}:{resource}"


def tag_list(env: str) -> list[dict[str, str]]:
    return [{"Key": key, "Value": value} for key, value in {**TAGS, "env-type": env}.items()]


class FakeClient:
    """Answers each method from a table and records every method name that was called."""

    def __init__(self, service: str, table: dict[str, Any], calls: list[str]) -> None:
        self._service = service
        self._table = table
        self._calls = calls

    def __getattr__(self, method: str) -> Callable[..., Any]:
        def call(**kwargs: Any) -> Any:
            self._calls.append(method)
            answer = self._table.get(f"{self._service}.{method}")
            if callable(answer):
                return answer(**kwargs)
            if isinstance(answer, Exception):
                raise answer
            if answer is None:
                raise client_error("ResourceNotFoundException", operation=method)
            return answer

        return call


class FakeAws:
    def __init__(self, table: dict[str, Any]) -> None:
        self.table = table
        self.calls: list[str] = []
        self.clients_made: list[tuple[str, str]] = []

    def __call__(self, service: str, region: str) -> FakeClient:
        self.clients_made.append((service, region))
        return FakeClient(service, self.table, self.calls)


def alarm_names(env: str) -> list[str]:
    names = [f"alrm-useast2-oecalc-{svc}-{kind}-{env}" for svc in SERVICES for kind in ("errors", "throttles")]
    names += [
        f"alrm-useast2-oecalc-{leaf}-{env}"
        for leaf in (
            "alerts-dlq-not-empty",
            "history-dlq-not-empty",
            "history-read-throttles",
            "history-write-throttles",
            "history-by-occurred-at-read-throttles",
            "history-by-occurred-at-write-throttles",
            "api-5xx",
        )
    ]
    if env == "prod":
        names.append(f"alrm-useast2-oecalc-api-4xx-{env}")
    return names


def method_detail(authorized: bool) -> dict[str, Any]:
    detail: dict[str, Any] = {
        "authorizationType": "COGNITO_USER_POOLS" if authorized else "NONE",
        "apiKeyRequired": False,
        "methodIntegration": {
            "type": "AWS_PROXY" if authorized else "MOCK",
            "httpMethod": "POST",
            "uri": f"arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/"
            f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:fnc-useast2-oecalc-calc-add-dev:live/invocations",
            "integrationResponses": {"200": {"responseParameters": {"x": "'*'"}}},
        },
        "methodResponses": {"200": {"responseParameters": {"method.response.header.x": False}}},
    }
    if authorized:
        detail.update(authorizerId="auth1", requestValidatorId="val1")
    return detail


def build_table(env: str) -> dict[str, Any]:
    """Responses of a CloudFormation-deployed environment (account, ids and e-mail are fakes)."""
    s, c = "useast2", "oecalc"
    names = Names.load(env)
    queue_arn = {name: arn("sqs", name) for name in names.queues}
    log_names = [f"/aws/lambda/fnc-{s}-{c}-{svc}-{env}" for svc in SERVICES]
    log_names += [f"/aws/apigateway/apig-{s}-{c}-{env}/access", f"API-Gateway-Execution-Logs_{API_ID}/{env}"]
    paths = {"/": [], "/add": ["POST", "OPTIONS"], "/history": ["GET"]}
    table: dict[str, Any] = {
        "kms.list_aliases": {"Aliases": [{"AliasName": names.alias, "TargetKeyId": KEY_ID}]},
        "kms.describe_key": {
            "KeyMetadata": {"KeyId": KEY_ID, "KeyState": "Enabled", "Enabled": True, "CreationDate": "x"}
        },
        "kms.get_key_rotation_status": {"KeyRotationEnabled": True},
        "kms.get_key_policy": {
            "Policy": json.dumps({"Statement": [{"Principal": {"AWS": arn("iam", "root", ACCOUNT, "")}}]})
        },
        "kms.list_resource_tags": {"Tags": []},
        "events.describe_event_bus": {
            "Arn": arn("events", f"event-bus/evb-{s}-{c}-{env}"),
            "Policy": json.dumps({"Statement": [{"Sid": "OnlyThisAccountPutsEvents"}]}),
        },
        "events.describe_archive": {
            "RetentionDays": 14,
            "State": "ENABLED",
            "EventSourceArn": arn("events", "event-bus/x"),
        },
        "events.list_rules": {
            "Rules": [
                {"Name": f"evr-{s}-{c}-internal-errors-{env}", "State": "ENABLED", "EventPattern": "{}"},
                {"Name": f"evr-{s}-{c}-calc-performed-{env}", "State": "ENABLED", "EventPattern": "{}"},
                {"Name": "evr-unrelated", "State": "ENABLED"},
            ]
        },
        "events.list_targets_by_rule": {
            "Targets": [{"Id": "SqsHistoryTarget", "Arn": queue_arn[names.queues[2]]}, {"Id": "A", "Arn": "x"}]
        },
        "events.list_tags_for_resource": {"Tags": tag_list(env)},
        "sns.list_topics": {"Topics": [{"TopicArn": arn("sns", f"sns-{s}-{c}-internal-errors-{env}")}]},
        "sns.get_topic_attributes": {"Attributes": {"Policy": "{}", "KmsMasterKeyId": KEY_ID}},
        "sns.list_subscriptions_by_topic": {
            "Subscriptions": [{"Protocol": "email", "Endpoint": EMAIL, "SubscriptionArn": "PendingConfirmation"}]
        },
        "sns.list_tags_for_resource": {"Tags": tag_list(env)},
        "sqs.get_queue_url": lambda QueueName: {
            "QueueUrl": f"https://sqs.{REGION}.amazonaws.com/{ACCOUNT}/{QueueName}"
        },
        "sqs.get_queue_attributes": {
            "Attributes": {"VisibilityTimeout": "60", "RedrivePolicy": '{"maxReceiveCount":3}'}
        },
        "sqs.list_queue_tags": {"Tags": {**TAGS, "env-type": env}},
        "dynamodb.describe_table": {
            "Table": {
                "TableArn": arn("dynamodb", f"table/tb-{s}-{c}-history-{env}"),
                "BillingModeSummary": {"BillingMode": "PAY_PER_REQUEST"},
                "KeySchema": [{"AttributeName": "id", "KeyType": "HASH"}],
                "AttributeDefinitions": [{"AttributeName": "id", "AttributeType": "S"}],
                "GlobalSecondaryIndexes": [{"IndexName": "by-occurred-at", "ItemCount": 3}],
                "SSEDescription": {"Status": "ENABLED", "KMSMasterKeyArn": arn("kms", f"key/{KEY_ID}")},
            }
        },
        "dynamodb.describe_continuous_backups": {
            "ContinuousBackupsDescription": {
                "PointInTimeRecoveryDescription": {"PointInTimeRecoveryStatus": "DISABLED"}
            }
        },
        "dynamodb.describe_contributor_insights": {"ContributorInsightsStatus": "DISABLED"},
        "dynamodb.list_tags_of_resource": {"Tags": tag_list(env)},
        "lambda.list_layer_versions": {
            "LayerVersions": [
                {"Version": 1, "Description": "Pinned common dependencies", "CompatibleRuntimes": ["python3.14"]},
                {"Version": 2, "Description": "Pinned common dependencies", "CompatibleRuntimes": ["python3.14"]},
            ]
        },
        "lambda.get_function_configuration": lambda FunctionName: {
            "FunctionArn": arn("lambda", f"function:{FunctionName}"),
            "Runtime": "python3.14",
            "Handler": "handler.handler",
            "MemorySize": 256,
            "CodeSha256": "volatile",
            "Role": arn("iam", f"role/{FunctionName.replace('fnc', 'iamr')}"),
            "Layers": [{"Arn": arn("lambda", f"layer:lyr-{s}-{c}-base-{env}:2")}],
            "Environment": {"Variables": {"ENVIRONMENT": env, "COGNITO_APP_CLIENT_ID": CLIENT_ID}},
        },
        "lambda.get_alias": {"Name": "live", "Description": "", "AliasArn": "x", "RevisionId": "r"},
        "lambda.list_event_source_mappings": {
            "EventSourceMappings": [{"BatchSize": 10, "EventSourceArn": queue_arn[names.queues[2]], "UUID": "u"}]
        },
        "lambda.get_policy": {"Policy": json.dumps({"Statement": [{"Sid": "invoke"}]})},
        "lambda.list_tags": {"Tags": {**TAGS, "env-type": env}},
        "iam.get_role": lambda RoleName: {
            "Role": {
                "Description": "Execution role",
                "MaxSessionDuration": 3600,
                "AssumeRolePolicyDocument": {"Statement": []},
                "PermissionsBoundary": {
                    "PermissionsBoundaryArn": arn("iam", "policy/iamp-useast2-baseline-boundary-org")
                },
            }
        },
        "iam.list_role_policies": lambda RoleName: {"PolicyNames": [RoleName.replace("iamr", "iamp")]},
        "iam.get_role_policy": {"PolicyDocument": {"Statement": [{"Sid": "WriteOwnLogs"}]}},
        "iam.list_attached_role_policies": {"AttachedPolicies": []},
        "iam.list_role_tags": {"Tags": tag_list(env)},
        "apigateway.get_rest_apis": {
            "items": [{"id": API_ID, "name": f"apig-{s}-{c}-{env}"}, {"id": "zzz", "name": "other"}]
        },
        "apigateway.get_rest_api": {
            "id": API_ID,
            "disableExecuteApiEndpoint": True,
            "endpointConfiguration": {"types": ["REGIONAL"]},
            "tags": {**TAGS, "env-type": env},
        },
        "apigateway.get_authorizers": {
            "items": [
                {
                    "id": "auth1",
                    "name": "CognitoAuth",
                    "type": "COGNITO_USER_POOLS",
                    "providerARNs": [arn("cognito-idp", "userpool/us-east-2_AbCdEf123")],
                }
            ]
        },
        "apigateway.get_request_validators": {
            "items": [{"id": "val1", "name": "body-only", "validateRequestBody": True}]
        },
        "apigateway.get_models": {"items": [{"id": "m", "name": "calculationrequest", "schema": "{}"}]},
        "apigateway.get_gateway_responses": {"items": [{"responseType": "DEFAULT_4XX", "responseParameters": {}}]},
        "apigateway.get_resources": {
            "items": [
                {"id": f"r{i}", "path": path, "resourceMethods": dict.fromkeys(methods, {})}
                for i, (path, methods) in enumerate(paths.items())
            ]
        },
        "apigateway.get_method": lambda restApiId, resourceId, httpMethod: method_detail(httpMethod != "OPTIONS"),
        "apigateway.get_stage": {
            "stageName": env,
            "tracingEnabled": False,
            "accessLogSettings": {
                "destinationArn": arn("logs", f"log-group:/aws/apigateway/apig-{s}-{c}-{env}/access")
            },
            "deploymentId": "volatile",
            "tags": {**TAGS, "env-type": env},
        },
        "apigateway.get_domain_name": {
            "domainName": names.api_domain,
            "securityPolicy": "TLS_1_2",
            "regionalCertificateArn": arn("acm", "certificate/11111111-2222-3333-4444-555555555555"),
            "regionalDomainName": "d-private.execute-api.example",
            "endpointConfiguration": {"types": ["REGIONAL"]},
        },
        "apigateway.get_base_path_mappings": {"items": [{"basePath": "(none)", "restApiId": API_ID, "stage": env}]},
        "logs.describe_log_groups": lambda logGroupNamePrefix: {
            "logGroups": [
                {"logGroupName": name, "arn": arn("logs", f"log-group:{name}:*"), "retentionInDays": 14}
                for name in log_names
                if name == logGroupNamePrefix
            ]
        },
        "logs.list_tags_for_resource": {"tags": {**TAGS, "env-type": env}},
        "cloudwatch.describe_alarms": {
            "MetricAlarms": [
                {
                    "AlarmName": name,
                    "AlarmArn": arn("cloudwatch", f"alarm:{name}"),
                    "MetricName": "Errors",
                    "Period": 60,
                    "Dimensions": [{"Name": "B", "Value": "2"}, {"Name": "A", "Value": "1"}],
                    "AlarmActions": [arn("sns", f"sns-{s}-{c}-internal-errors-{env}")],
                }
                for name in alarm_names(env)
            ]
            + [{"AlarmName": "alrm-useast2-oecalc-other-stack-qa", "AlarmArn": "x"}]
        },
        "cloudwatch.list_tags_for_resource": {"Tags": tag_list(env)},
        "ssm.describe_parameters": lambda ParameterFilters: {
            "Parameters": [
                {"Name": ParameterFilters[0]["Values"][0], "Type": "String", "Tier": "Standard", "Description": "d"}
            ]
        },
        "ssm.list_tags_for_resource": {"TagList": tag_list(env)},
        "resourcegroupstaggingapi.get_resources": {
            "ResourceTagMappingList": [
                {"ResourceARN": arn("sqs", names.queues[0])},
                {"ResourceARN": arn("sqs", names.queues[1])},
                {"ResourceARN": arn("lambda", "function:fnc-x")},
                {"ResourceARN": arn("kms", f"key/{KEY_ID}")},
            ]
        },
    }
    return table


def snapshot(env: str, table: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], FakeAws]:
    aws = FakeAws(table or build_table(env))
    return Collector(parity_snapshot.read_only_factory(aws), Names.load(env)).collect(), aws


def by_type(inventory: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [entry for entry in inventory if entry["type"] == kind]


# -- kms key id ------------------------------------------------------------------------------


def test_kms_key_calls_use_the_key_id_not_the_alias() -> None:
    """GetKeyRotationStatus, GetKeyPolicy and ListResourceTags reject an alias (InvalidArnException)."""
    table = build_table("dev")
    received: list[str] = []

    def key_only(answer: dict[str, Any]) -> Callable[..., Any]:
        def call(**kwargs: Any) -> Any:
            received.append(kwargs["KeyId"])
            if str(kwargs["KeyId"]).startswith("alias/"):
                raise client_error("InvalidArnException")
            return answer

        return call

    for method in ("get_key_rotation_status", "get_key_policy", "list_resource_tags"):
        table[f"kms.{method}"] = key_only(table[f"kms.{method}"])
    inventory, _ = snapshot("dev", table)
    assert received == [KEY_ID, KEY_ID, KEY_ID]
    assert by_type(inventory, "kms_key")[0]["attributes"]["rotation_enabled"] is True


def test_alarms_of_other_repositories_with_the_same_prefix_are_left_out() -> None:
    """The family shares the alrm-<region>-<context>- prefix in one account; only this repository's tag counts."""
    table = build_table("dev")
    foreign = "alrm-useast2-oecalc-ecs-add-cpu-dev"
    table["cloudwatch.describe_alarms"]["MetricAlarms"].append(
        {"AlarmName": foreign, "AlarmArn": arn("cloudwatch", f"alarm:{foreign}")}
    )
    own_tags = tag_list("dev")
    other_tags = [
        {"Key": item["Key"], "Value": "another-repository" if item["Key"] == "repo-name" else item["Value"]}
        for item in own_tags
    ]
    table["cloudwatch.list_tags_for_resource"] = lambda ResourceARN: {
        "Tags": other_tags if ResourceARN.endswith(foreign) else own_tags
    }
    inventory, _ = snapshot("dev", table)
    names = [entry["name"] for entry in by_type(inventory, "cloudwatch_alarm")]
    assert foreign not in names
    assert sorted(names) == sorted(alarm_names("dev"))


# -- read-only -------------------------------------------------------------------------------


def test_every_call_is_a_read() -> None:
    _, aws = snapshot("dev")
    assert aws.calls
    bad = [name for name in set(aws.calls) if not name.startswith(parity_snapshot.READ_PREFIXES)]
    assert bad == []


def test_read_only_client_refuses_a_write_before_it_reaches_the_client() -> None:
    reached: list[str] = []

    class Inner:
        def put_parameter(self, **kwargs: Any) -> None:
            reached.append("put")

        def get_parameter(self, **kwargs: Any) -> str:
            return "ok"

    client = ReadOnlyClient(Inner())
    assert client.get_parameter() == "ok"
    with pytest.raises(ScriptError, match="not a read"):
        client.put_parameter(Name="x")
    assert reached == []


def test_subscription_attributes_and_endpoint_are_never_read() -> None:
    inventory, aws = snapshot("dev")
    assert "get_subscription_attributes" not in aws.calls
    topic = by_type(inventory, "sns_topic")[0]
    assert topic["attributes"]["subscriptions"] == [{"protocol": "email", "state": "pending"}]


def test_other_failures_stop_the_run_with_the_code_only() -> None:
    table = build_table("dev")
    table["kms.describe_key"] = client_error("AccessDeniedException", message=f"secret {ACCOUNT}")
    with pytest.raises(ScriptError) as info:
        snapshot("dev", table)
    assert "AccessDeniedException" in str(info.value)
    assert ACCOUNT not in str(info.value)


def test_a_missing_resource_is_skipped_not_fatal() -> None:
    table = build_table("dev")
    table["dynamodb.describe_table"] = client_error("ResourceNotFoundException")
    inventory, _ = snapshot("dev")
    without, _ = snapshot("dev", table)
    assert by_type(inventory, "dynamodb_table") and not by_type(without, "dynamodb_table")


def test_paging_is_bounded() -> None:
    table = build_table("dev")
    table["kms.list_aliases"] = {"Aliases": [], "NextMarker": "again"}
    with pytest.raises(ScriptError, match="more than"):
        snapshot("dev", table)


# -- counts, ordering, masking ----------------------------------------------------------------


@pytest.mark.parametrize(("env", "alarms"), [("dev", 19), ("prod", 20)])
def test_counts_on_the_cloudformation_fixture(env: str, alarms: int) -> None:
    inventory, _ = snapshot(env)
    assert len(by_type(inventory, "cloudwatch_alarm")) == alarms
    assert len(by_type(inventory, "logs_log_group")) == 8
    assert len(by_type(inventory, "lambda_function")) == 6
    assert len(by_type(inventory, "iam_role")) == 6
    assert len(by_type(inventory, "sqs_queue")) == 3
    assert len(by_type(inventory, "apigateway_method")) == 3
    assert len(by_type(inventory, "ssm_parameter")) == 2
    assert by_type(inventory, "tagged_resources")[0]["attributes"]["count_by_kind"] == {
        "kms:key": 1,
        "lambda:function": 1,
        "sqs": 2,
    }


def test_entry_shape_and_stable_ordering() -> None:
    inventory, _ = snapshot("dev")
    assert all(set(entry) == {"type", "name", "attributes", "tags"} for entry in inventory)
    assert inventory == sorted(inventory, key=lambda entry: (entry["type"], entry["name"]))
    reversed_table = {key: value for key, value in reversed(list(build_table("dev").items()))}
    again, _ = snapshot("dev", reversed_table)
    assert again == inventory
    alarm = by_type(inventory, "cloudwatch_alarm")[0]
    assert alarm["attributes"]["dimensions"] == [{"Name": "A", "Value": "1"}, {"Name": "B", "Value": "2"}]


def test_volatile_fields_are_not_copied() -> None:
    text = json.dumps(snapshot("dev")[0])
    for volatile in ("CodeSha256", "RevisionId", "deploymentId", "CreationDate", "UUID"):
        assert volatile not in text


def test_nothing_that_identifies_the_account_reaches_the_inventory() -> None:
    text = json.dumps(snapshot("prod")[0])
    for secret in (ACCOUNT, API_ID, KEY_ID, EMAIL, CLIENT_ID, "AbCdEf123", "55555555", "d-private"):
        assert secret not in text
    assert "<account-id>" in text and "<api-id>" in text and "<key-id>" in text and "<certificate-arn>" in text


def test_masker_replaces_the_values_of_the_masking_fixture() -> None:
    raw = json.loads((FIXTURES / "snapshot_masking_input.json").read_text(encoding="utf-8"))
    expected = json.loads((FIXTURES / "snapshot_masking_expected.json").read_text(encoding="utf-8"))
    masker = Masker()
    masker.add("my-api-id-1", "<api-id>")
    assert masker.apply(raw) == expected
    flat = json.dumps(masker.apply(raw))
    for secret in (ACCOUNT, OTHER_ACCOUNT, EMAIL, BUCKET, "my-api-id-1"):
        assert secret not in flat


def test_inventory_matches_the_golden_file_of_dev() -> None:
    golden = json.loads((FIXTURES / "snapshot_cfn_dev.json").read_text(encoding="utf-8"))
    assert snapshot("dev")[0] == golden


# -- output path and run ----------------------------------------------------------------------


def repo_with(tmp_path: Path) -> Path:
    (tmp_path / "aws").mkdir()
    (tmp_path / "docs").mkdir()
    return tmp_path


def test_output_inside_aws_or_docs_is_refused(tmp_path: Path) -> None:
    repo = repo_with(tmp_path)
    runner = FakeRunner()
    for folder in ("aws", "docs"):
        with pytest.raises(ScriptError, match=f"inside {folder}/"):
            check_output_path(repo / folder / "x.json", runner, repo)
    assert runner.commands == []


def test_tracked_output_is_refused(tmp_path: Path) -> None:
    runner = FakeRunner()
    runner.results = [completed(0)]
    with pytest.raises(ScriptError, match="tracked"):
        check_output_path(repo_with(tmp_path) / "snap.json", runner, tmp_path)


def test_output_that_is_not_ignored_is_refused(tmp_path: Path) -> None:
    runner = FakeRunner()
    runner.results = [completed(1), completed(1)]
    with pytest.raises(ScriptError, match="not git-ignored"):
        check_output_path(repo_with(tmp_path) / "snap.json", runner, tmp_path)


def test_untracked_ignored_output_is_accepted(tmp_path: Path) -> None:
    runner = FakeRunner()
    runner.results = [completed(1), completed(0)]
    target = check_output_path(repo_with(tmp_path) / "specs" / "snap.json", runner, tmp_path)
    assert target.name == "snap.json"
    assert runner.commands[0][:3] == ["git", "-C", str(tmp_path)]


def test_output_outside_the_repository_is_accepted(tmp_path: Path) -> None:
    runner = FakeRunner()
    (tmp_path / "repo").mkdir()
    repo = repo_with(tmp_path / "repo")
    assert check_output_path(tmp_path / "elsewhere.json", runner, repo).name == "elsewhere.json"
    assert runner.commands == []


def test_run_writes_a_sorted_lf_file_and_refused_path_makes_no_aws_call(tmp_path: Path) -> None:
    aws = FakeAws(build_table("dev"))
    out = tmp_path / "snap.json"
    lines: list[str] = []
    assert run("dev", out, aws, FakeRunner(), lines.append) == 0
    data = out.read_bytes()
    assert b"\r" not in data and data.endswith(b"\n")
    assert json.loads(data) == snapshot("dev")[0]
    assert lines == [f"snapshot of dev: {len(json.loads(data))} entries written"]
    refused = FakeAws(build_table("dev"))
    with pytest.raises(ScriptError):
        run("dev", parity_snapshot.REPO_ROOT / "aws" / "x.json", refused, FakeRunner(), lines.append)
    assert refused.clients_made == []


def test_unknown_environment_is_refused() -> None:
    with pytest.raises(ScriptError, match="unknown environment"):
        Names.load("qa")


def test_main_reports_a_refusal_without_a_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    code = parity_snapshot.main(
        ["--env", "dev", "--profile", "p", "--out", str(parity_snapshot.REPO_ROOT / "docs" / "x.json")]
    )
    assert code == 1
    assert "refused the output path" in capsys.readouterr().err

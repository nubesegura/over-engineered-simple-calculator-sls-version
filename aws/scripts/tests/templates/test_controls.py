"""Control tests for the CloudFormation templates.

Each check is a small function that returns a list of violations. Every check
is tested twice: on the real templates (no violation) and on a planted defect
under ``fixtures/templates/controls`` (at least one violation). Offline only.
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

Template = dict[str, Any]
Loader = Callable[[str | Path], Template]

MANDATORY_TAGS = ("team-owner", "project-name", "app-name", "repo-name", "env-type")
FORBIDDEN_TYPE_PATTERNS = (
    r"AWS::WAFv2::WebACL",
    r"AWS::WAFv2::LoggingConfiguration",
    r"AWS::Backup::.*",
    r"AWS::ApiGateway::Account",
    r"AWS::CloudTrail::.*",
    r"AWS::Config::.*",
    r"AWS::GuardDuty::.*",
    r"AWS::SecurityHub::.*",
    r"AWS::AccessAnalyzer::.*",
    r"AWS::Macie::.*",
    r"AWS::Budgets::.*",
    r"AWS::Route53::.*",
    r"AWS::CertificateManager::.*",
    r"AWS::Cognito::.*",
    r"AWS::S3::Bucket",
    r"AWS::IAM::OIDCProvider",
)
STACK_NAMES = ("SecurityStack", "MessagingStack", "DataStack", "AppStack")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _resources(template: Template, resource_type: str | None = None) -> Iterator[tuple[str, dict[str, Any]]]:
    for logical_id, body in (template.get("Resources") or {}).items():
        if resource_type is None or body.get("Type") == resource_type:
            yield logical_id, body


def _props(body: dict[str, Any]) -> dict[str, Any]:
    return body.get("Properties") or {}


def _functions(template: Template) -> Iterator[tuple[str, dict[str, Any]]]:
    yield from _resources(template, "AWS::Serverless::Function")


def _global_function(template: Template) -> dict[str, Any]:
    return ((template.get("Globals") or {}).get("Function")) or {}


def _effective(template: Template, body: dict[str, Any], key: str) -> Any:
    props = _props(body)
    return props[key] if key in props else _global_function(template).get(key)


def _env_variable(template: Template, body: dict[str, Any], name: str) -> Any:
    local = ((_props(body).get("Environment") or {}).get("Variables")) or {}
    if name in local:
        return local[name]
    return (((_global_function(template).get("Environment")) or {}).get("Variables") or {}).get(name)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _statements(policy: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in _as_list(policy.get("Statement")) if isinstance(s, dict)]


def _flatten_statements(statements: list[Any]) -> list[tuple[dict[str, Any], str | None]]:
    """Statements of a policy, each with the condition name that guards it (Fn::If), if any."""
    found: list[tuple[dict[str, Any], str | None]] = []
    for item in statements:
        if isinstance(item, dict) and "Fn::If" in item:
            condition, then_branch, else_branch = item["Fn::If"]
            for branch in (then_branch, else_branch):
                if isinstance(branch, dict) and "Effect" in branch:
                    found.append((branch, str(condition)))
        elif isinstance(item, dict) and "Effect" in item:
            found.append((item, None))
    return found


def _role_of(template: Template, body: dict[str, Any]) -> dict[str, Any] | None:
    """The AWS::IAM::Role a function uses through ``Role: !GetAtt <Id>.Arn`` (None when it has none)."""
    role = _props(body).get("Role")
    if isinstance(role, dict) and "Fn::GetAtt" in role:
        target = _as_list(role["Fn::GetAtt"])[0]
        resource = (template.get("Resources") or {}).get(target)
        if isinstance(resource, dict) and resource.get("Type") == "AWS::IAM::Role":
            return resource
    return None


def _role_policy_statements(role: dict[str, Any]) -> list[tuple[dict[str, Any], str | None]]:
    found: list[tuple[dict[str, Any], str | None]] = []
    for policy in _as_list(_props(role).get("Policies")):
        document = (policy or {}).get("PolicyDocument") or {}
        found.extend(_flatten_statements(_as_list(document.get("Statement"))))
    return found


def _inline_policy_statements(template: Template, body: dict[str, Any]) -> list[dict[str, Any]]:
    """Statements of the role of a function."""
    role = _role_of(template, body)
    return [] if role is None else [statement for statement, _ in _role_policy_statements(role)]


def _ref_target(value: Any) -> str | None:
    if isinstance(value, dict) and set(value) == {"Ref"}:
        return str(value["Ref"])
    return None


def _sole_function(template: Template) -> list[tuple[str, dict[str, Any]]]:
    return list(_functions(template))


# --------------------------------------------------------------------------
# Checks (each returns a list of violations)
# --------------------------------------------------------------------------


def boundary_violations(template: Template) -> list[str]:
    """Every role carries a permissions boundary and every function uses an explicit role."""
    problems = [
        f"{logical_id}: role without PermissionsBoundary"
        for logical_id, body in _resources(template, "AWS::IAM::Role")
        if not _props(body).get("PermissionsBoundary")
    ]
    # With an explicit Role, SAM ignores PermissionsBoundary on the function: the boundary
    # lives on the role, so a function without its own role has no effective boundary.
    problems += [
        f"{logical_id}: function without an explicit Role"
        for logical_id, body in _functions(template)
        if _role_of(template, body) is None
    ]
    return problems


FUNCTION_ROLES = {
    "CalcAdd": "calc-add",
    "CalcSub": "calc-sub",
    "CalcMul": "calc-mul",
    "CalcDiv": "calc-div",
    "HistoryWriter": "history-writer",
    "HistoryReader": "history-reader",
}
LOG_ACTIONS = ("logs:CreateLogStream", "logs:PutLogEvents")
XRAY_ACTIONS = ("xray:PutTelemetryRecords", "xray:PutTraceSegments")
BOUNDARY_SUB = {"Fn::Sub": "arn:${AWS::Partition}:iam::${AWS::AccountId}:policy/${PermissionsBoundaryName}"}


def _expected_statements(prefix: str) -> dict[tuple[str, ...], str]:
    """Allowed action sets (sorted) of a function role and the kind of resource each one needs."""
    expected = {
        LOG_ACTIONS: "logs",
        XRAY_ACTIONS: "xray",
        ("events:PutEvents",): "bus",
    }
    if prefix == "HistoryWriter":
        expected[("sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ReceiveMessage")] = "queue"
        expected[("dynamodb:PutItem",)] = "table"
        expected[("kms:Decrypt", "kms:GenerateDataKey")] = "key"
    if prefix == "HistoryReader":
        expected[("dynamodb:Query",)] = "table-and-index"
        expected[("kms:Decrypt",)] = "key"
    return expected


def _via_services(statement: dict[str, Any]) -> set[str]:
    via = (statement.get("Condition") or {}).get("StringEquals", {}).get("kms:ViaService")
    services: set[str] = set()
    for value in _as_list(via):
        match = re.fullmatch(r"([a-z0-9]+)\.\$\{AWS::Region\}\.amazonaws\.com", str((value or {}).get("Fn::Sub", "")))
        if not match:
            return {"?"}
        services.add(match.group(1))
    return services


def _resource_problem(kind: str, prefix: str, resources: list[Any]) -> str | None:
    texts = [json.dumps(r, sort_keys=True) for r in resources]
    if kind == "logs":
        return (
            None if resources == [{"Fn::GetAtt": [f"{prefix}LogGroup", "Arn"]}] else "resource is not the own log group"
        )
    if kind == "xray":
        return None if resources == ["*"] else "resource is not *"
    needles = {
        "bus": "event-bus/${EventBusName}",
        "queue": ":sqs:${AWS::Region}:${AWS::AccountId}:${HistoryQueueName}",
        "table": ":table/${HistoryTableName}",
    }
    if kind in needles:
        ok = len(texts) == 1 and needles[kind] in texts[0] and not texts[0].endswith('/*"}')
        return None if ok else f"resource is not the {kind}"
    if kind == "table-and-index":
        ok = len(texts) == 2 and all(":table/${HistoryTableName}" in t for t in texts)
        ok = ok and any(t.endswith('/index/by-occurred-at"}') for t in texts)
        ok = ok and any(t.endswith('${HistoryTableName}"}') for t in texts)
        return None if ok else "resource is not the table and its by-occurred-at index"
    if kind == "key":
        return None if resources == [{"Ref": "KmsKeyArn"}] else "resource is not the key parameter"
    return f"unknown resource kind {kind}"


def role_violations(template: Template) -> list[str]:
    """One least-privilege role per function: name, boundary, trust, session, one inline policy."""
    problems: list[str] = []
    resources = template.get("Resources") or {}
    functions = dict(_functions(template))
    for prefix, short in FUNCTION_ROLES.items():
        role_id = f"{prefix}Role"
        function = functions.get(f"{prefix}Function")
        role = resources.get(role_id)
        if function is None or role is None or role.get("Type") != "AWS::IAM::Role":
            problems.append(f"{role_id}: function or role missing")
            continue
        if _props(function).get("Role") != {"Fn::GetAtt": [role_id, "Arn"]}:
            problems.append(f"{prefix}Function: Role is not !GetAtt {role_id}.Arn")
        props = _props(role)
        if "Policies" in _props(function):
            problems.append(f"{prefix}Function: Policies is set next to Role")
        if props.get("RoleName") != {"Fn::Sub": f"iamr-${{StrippedRegion}}-${{Context}}-{short}-${{EnvironmentType}}"}:
            problems.append(f"{role_id}: RoleName does not follow the naming convention")
        if props.get("PermissionsBoundary") != BOUNDARY_SUB:
            problems.append(f"{role_id}: PermissionsBoundary is not built from the parameter")
        if props.get("MaxSessionDuration") != 3600:
            problems.append(f"{role_id}: MaxSessionDuration is not 3600")
        if props.get("ManagedPolicyArns"):
            problems.append(f"{role_id}: managed policies attached")
        trust = _statements(props.get("AssumeRolePolicyDocument") or {})
        if len(trust) != 1 or not (
            trust[0].get("Effect") == "Allow"
            and trust[0].get("Principal") == {"Service": "lambda.amazonaws.com"}
            and trust[0].get("Action") == "sts:AssumeRole"
            and not trust[0].get("Condition")
        ):
            problems.append(f"{role_id}: trust is not only lambda.amazonaws.com sts:AssumeRole")
        policies = _as_list(props.get("Policies"))
        if len(policies) != 1:
            problems.append(f"{role_id}: expected exactly one inline policy")
            continue
        expected_name = {"Fn::Sub": f"iamp-${{StrippedRegion}}-${{Context}}-{short}-${{EnvironmentType}}"}
        if policies[0].get("PolicyName") != expected_name:
            problems.append(f"{role_id}: PolicyName does not follow the naming convention")
        expected = _expected_statements(prefix)
        seen: set[tuple[str, ...]] = set()
        for statement, condition in _role_policy_statements(role):
            actions = tuple(sorted(str(a) for a in _as_list(statement.get("Action"))))
            if statement.get("Effect") != "Allow" or "NotAction" in statement or "NotResource" in statement:
                problems.append(f"{role_id}: statement is not a plain Allow")
                continue
            if any(a == "*" or a.endswith(":*") for a in actions):
                problems.append(f"{role_id}: wildcard action {actions}")
            kind = expected.get(actions)
            if kind is None:
                problems.append(f"{role_id}: unexpected actions {actions}")
                continue
            seen.add(actions)
            resource_list = _as_list(statement.get("Resource"))
            if "*" in resource_list and kind != "xray":
                problems.append(f"{role_id}: * resource on {actions}")
            problem = _resource_problem(kind, prefix, resource_list)
            if problem:
                problems.append(f"{role_id}: {actions}: {problem}")
            if kind == "xray" and condition != "IsTracingEnabled":
                problems.append(f"{role_id}: X-Ray statement is not guarded by IsTracingEnabled")
            if kind != "xray" and condition is not None:
                problems.append(f"{role_id}: {actions} is conditional")
            if kind == "key":
                want = {"sqs", "dynamodb"} if prefix == "HistoryWriter" else {"dynamodb"}
                if _via_services(statement) != want:
                    problems.append(f"{role_id}: kms:ViaService is not {sorted(want)}")
        problems += [f"{role_id}: missing statement {a}" for a in expected if a not in seen]
    return problems


def tag_violations(parameter_files: dict[str, dict[str, Any]], repo_name: str) -> list[str]:
    """Five tags per parameter file, repo-name = repository, env-type = EnvironmentType."""
    problems: list[str] = []
    for env, content in parameter_files.items():
        tags = content.get("Tags") or {}
        for tag in MANDATORY_TAGS:
            if not str(tags.get(tag, "")).strip():
                problems.append(f"{env}: tag {tag} missing or empty")
        if tags.get("repo-name") and tags["repo-name"] != repo_name:
            problems.append(f"{env}: repo-name is not the repository name")
        environment = (content.get("Parameters") or {}).get("EnvironmentType")
        if tags.get("env-type") != environment:
            problems.append(f"{env}: env-type differs from EnvironmentType")
    return problems


def forbidden_type_violations(templates: dict[str, Template]) -> list[str]:
    """No resource of a type that the account baseline or add-ons own."""
    patterns = [re.compile(f"^{p}$") for p in FORBIDDEN_TYPE_PATTERNS]
    return [
        f"{name}: {logical_id} has forbidden type {body.get('Type')}"
        for name, template in templates.items()
        for logical_id, body in _resources(template)
        if any(p.match(str(body.get("Type"))) for p in patterns)
    ]


def writer_kms_violations(template: Template) -> list[str]:
    """The history writer role can decrypt with the key."""
    writers = [(i, b) for i, b in _functions(template) if i == "HistoryWriterFunction"]
    if not writers:
        return ["HistoryWriterFunction not found"]
    problems: list[str] = []
    for logical_id, body in writers:
        actions = {
            a
            for s in _inline_policy_statements(template, body)
            if s.get("Effect") == "Allow"
            for a in _as_list(s.get("Action"))
        }
        if "kms:Decrypt" not in actions:
            problems.append(f"{logical_id}: no kms:Decrypt statement")
    return problems


ALLOWED_VIA_SERVICES = {"sqs", "sns", "dynamodb"}


def _via_services_ok(via: Any) -> bool:
    """True when ViaService lists only the services that use the key, in this Region."""
    values = _as_list(via)
    if not values:
        return False
    for value in values:
        text = json.dumps(value)
        match = re.fullmatch(r'\{"Fn::Sub": "([a-z0-9]+)\.\$\{AWS::Region\}\.amazonaws\.com"\}', text)
        if not match or match.group(1) not in ALLOWED_VIA_SERVICES:
            return False
    return True


def key_policy_violations(template: Template) -> list[str]:
    """Key policy keeps IAM delegation and has bounded service principals."""
    keys = list(_resources(template, "AWS::KMS::Key"))
    if not keys:
        return ["no AWS::KMS::Key"]
    problems: list[str] = []
    for logical_id, body in keys:
        statements = _statements(_props(body).get("KeyPolicy") or {})
        has_usage = False
        for statement in statements:
            actions = [str(a) for a in _as_list(statement.get("Action"))]
            principal = statement.get("Principal") or {}
            if any(a == "kms:*" for a in actions):
                problems.append(f"{logical_id}: statement uses kms:*")
            if "AWS" in principal and "kms:Decrypt" in actions:
                via = (statement.get("Condition") or {}).get("StringEquals", {}).get("kms:ViaService")
                if _via_services_ok(via):
                    has_usage = True
                else:
                    problems.append(f"{logical_id}: usage statement without a bounded kms:ViaService")
            if "AWS" in principal and "kms:CreateGrant" in actions:
                cond = statement.get("Condition") or {}
                if cond.get("Bool", {}).get("kms:GrantIsForAWSResource") != "true":
                    problems.append(f"{logical_id}: CreateGrant without kms:GrantIsForAWSResource")
                if not _via_services_ok(cond.get("StringEquals", {}).get("kms:ViaService")):
                    problems.append(f"{logical_id}: CreateGrant without a bounded kms:ViaService")
            services = [str(s) for s in _as_list(principal.get("Service"))]
            for service in services:
                if service.split(".")[0] in {"sns", "sqs", "logs"}:
                    problems.append(f"{logical_id}: service principal {service} not allowed")
            if services and "SourceAccount" not in json.dumps(statement.get("Condition") or {}):
                problems.append(f"{logical_id}: service statement without aws:SourceAccount")
        if not has_usage:
            problems.append(f"{logical_id}: no usage statement for the account principal")
    return problems


def sqs_event_violations(template: Template) -> list[str]:
    """SQS event sources report partial batch failures with bounded concurrency."""
    problems: list[str] = []
    found = 0
    for logical_id, body in _functions(template):
        for name, event in (_props(body).get("Events") or {}).items():
            if event.get("Type") != "SQS":
                continue
            found += 1
            props = event.get("Properties") or {}
            if "ReportBatchItemFailures" not in _as_list(props.get("FunctionResponseTypes")):
                problems.append(f"{logical_id}.{name}: ReportBatchItemFailures missing")
            if (props.get("ScalingConfig") or {}).get("MaximumConcurrency") != 5:
                problems.append(f"{logical_id}.{name}: MaximumConcurrency is not 5")
    if not found:
        problems.append("no SQS event source found")
    return problems


def log_group_violations(template: Template) -> list[str]:
    """Function log groups are in the template, with retention, JSON format and no CMK."""
    problems: list[str] = []
    groups = dict(_resources(template, "AWS::Logs::LogGroup"))
    for logical_id, body in _functions(template):
        logging = _effective(template, body, "LoggingConfig") or {}
        target = _ref_target(logging.get("LogGroup"))
        if target is None or target not in groups:
            problems.append(f"{logical_id}: LoggingConfig.LogGroup is not a log group of the template")
        if logging.get("LogFormat") != "JSON":
            problems.append(f"{logical_id}: LogFormat is not JSON")
    for logical_id, body in groups.items():
        props = _props(body)
        if "KmsKeyId" in props:
            problems.append(f"{logical_id}: log group uses a customer managed key")
        if "RetentionInDays" not in props:
            problems.append(f"{logical_id}: log group without retention")
    return problems


def handler_violations(template: Template) -> list[str]:
    """Effective handler of every function is handler.handler."""
    return [
        f"{logical_id}: handler is {_effective(template, body, 'Handler')!r}"
        for logical_id, body in _functions(template)
        if _effective(template, body, "Handler") != "handler.handler"
    ]


def repository_backend_violations(template: Template) -> list[str]:
    """History functions use the dynamodb repository backend."""
    problems: list[str] = []
    history = [(i, b) for i, b in _functions(template) if i.startswith("History")]
    if not history:
        return ["no history function found"]
    for logical_id, body in history:
        value = _env_variable(template, body, "REPOSITORY_BACKEND")
        if value != "dynamodb":
            problems.append(f"{logical_id}: REPOSITORY_BACKEND is {value!r}")
    return problems


def _apis(template: Template) -> list[tuple[str, dict[str, Any]]]:
    return list(_resources(template, "AWS::Serverless::Api"))


def cors_violations(template: Template) -> list[str]:
    """Preflight needs no token and error responses carry the origin header."""
    apis = _apis(template)
    if not apis:
        return ["no AWS::Serverless::Api"]
    problems: list[str] = []
    for logical_id, body in apis:
        props = _props(body)
        auth = props.get("Auth") or {}
        if auth.get("AddDefaultAuthorizerToCorsPreflight") is not False:
            problems.append(f"{logical_id}: AddDefaultAuthorizerToCorsPreflight is not false")
        responses = props.get("GatewayResponses") or {}
        for name in ("DEFAULT_4XX", "DEFAULT_5XX"):
            headers = ((responses.get(name) or {}).get("ResponseParameters") or {}).get("Headers") or {}
            if "Access-Control-Allow-Origin" not in headers:
                problems.append(f"{logical_id}: {name} lacks Access-Control-Allow-Origin")
    return problems


def execute_api_violations(template: Template) -> list[str]:
    """The execute-api endpoint is disabled."""
    apis = _apis(template)
    if not apis:
        return ["no AWS::Serverless::Api"]
    return [
        f"{logical_id}: DisableExecuteApiEndpoint is not true"
        for logical_id, body in apis
        if _props(body).get("DisableExecuteApiEndpoint") is not True
    ]


def api_logging_violations(template: Template) -> list[str]:
    """Access log with retention, error-level execution log, no data trace, throttling."""
    apis = _apis(template)
    if not apis:
        return ["no AWS::Serverless::Api"]
    problems: list[str] = []
    for logical_id, body in apis:
        props = _props(body)
        destination = (props.get("AccessLogSetting") or {}).get("DestinationArn")
        group_id = None
        if isinstance(destination, dict) and "Fn::GetAtt" in destination:
            group_id = _as_list(destination["Fn::GetAtt"])[0]
        group = (template.get("Resources") or {}).get(group_id)
        if not group or group.get("Type") != "AWS::Logs::LogGroup":
            problems.append(f"{logical_id}: access log destination is not a log group of the template")
        elif "RetentionInDays" not in _props(group):
            problems.append(f"{logical_id}: access log group without retention")
        settings = props.get("MethodSettings") or []
        if not settings:
            problems.append(f"{logical_id}: no MethodSettings")
        for setting in settings:
            if setting.get("LoggingLevel") != "ERROR":
                problems.append(f"{logical_id}: LoggingLevel is not ERROR")
            if setting.get("DataTraceEnabled") is not False:
                problems.append(f"{logical_id}: DataTraceEnabled is not false")
            for key in ("ThrottlingRateLimit", "ThrottlingBurstLimit"):
                if key not in setting:
                    problems.append(f"{logical_id}: {key} missing")
    return problems


# ---- Rules (ProdInvariants, DevInvariants) --------------------------------


def _is_ref(node: Any, name: str) -> bool:
    return isinstance(node, dict) and node == {"Ref": name}


def _equals(assertion: Any, name: str, value: str) -> bool:
    if not isinstance(assertion, dict) or "Fn::Equals" not in assertion:
        return False
    left, right = assertion["Fn::Equals"]
    return (_is_ref(left, name) and right == value) or (_is_ref(right, name) and left == value)


def _not_equals(assertion: Any, name: str, value: str) -> bool:
    if not isinstance(assertion, dict) or "Fn::Not" not in assertion:
        return False
    return _equals(_as_list(assertion["Fn::Not"])[0], name, value)


def _contains_min(assertion: Any, name: str, minimum: int) -> bool:
    if not isinstance(assertion, dict) or "Fn::Contains" not in assertion:
        return False
    values, item = assertion["Fn::Contains"]
    if not _is_ref(item, name) or not isinstance(values, list) or not values:
        return False
    return all(str(v).isdigit() and int(v) >= minimum for v in values)


def _rule_assertions(template: Template, rule: str) -> tuple[Any, list[Any]]:
    body = (template.get("Rules") or {}).get(rule) or {}
    return body.get("RuleCondition"), [a.get("Assert") for a in body.get("Assertions") or []]


def invariants_violations(template: Template) -> list[str]:
    """Contents of ProdInvariants and DevInvariants."""
    problems: list[str] = []
    condition, asserts = _rule_assertions(template, "ProdInvariants")
    if not _equals(condition, "EnvironmentType", "prod"):
        problems.append("ProdInvariants: RuleCondition is not EnvironmentType = prod")
    checks: list[tuple[str, Callable[[Any], bool]]] = [
        (
            "TableDeletionProtection true",
            lambda a: _equals(a, "TableDeletionProtection", "true"),
        ),
        (
            "TablePointInTimeRecovery true",
            lambda a: _equals(a, "TablePointInTimeRecovery", "true"),
        ),
        (
            "TableContributorInsights true",
            lambda a: _equals(a, "TableContributorInsights", "true"),
        ),
        ("EnableXRay true", lambda a: _equals(a, "EnableXRay", "true")),
        (
            "KmsDeletionWindowDays 30",
            lambda a: _equals(a, "KmsDeletionWindowDays", "30"),
        ),
        (
            "LogRetentionDays list of 90 or more",
            lambda a: _contains_min(a, "LogRetentionDays", 90),
        ),
        (
            "CorsAllowOrigin not wildcard",
            lambda a: _not_equals(a, "CorsAllowOrigin", "*"),
        ),
    ]
    for label, matcher in checks:
        if not any(matcher(a) for a in asserts):
            problems.append(f"ProdInvariants: missing assertion {label}")
    condition, asserts = _rule_assertions(template, "DevInvariants")
    if not _equals(condition, "EnvironmentType", "dev"):
        problems.append("DevInvariants: RuleCondition is not EnvironmentType = dev")
    if not any(_equals(a, "TableDeletionProtection", "false") for a in asserts):
        problems.append("DevInvariants: missing assertion TableDeletionProtection false")
    if not any(_equals(a, "WebAclArn", "") for a in asserts):
        problems.append("DevInvariants: missing assertion WebAclArn empty")
    return problems


def _evaluate(node: Any, values: dict[str, str]) -> Any:
    if isinstance(node, list):
        return [_evaluate(n, values) for n in node]
    if isinstance(node, dict) and len(node) == 1:
        key, arg = next(iter(node.items()))
        if key == "Ref":
            return values[arg]
        args = _evaluate(arg, values)
        if key == "Fn::Equals":
            return args[0] == args[1]
        if key == "Fn::Not":
            return not args[0]
        if key == "Fn::Contains":
            return args[1] in args[0]
    return node


def rule_failures(template: Template, parameters: dict[str, Any], env: str) -> list[str]:
    """Evaluate every Rule of the root against one parameter file."""
    values = {
        name: str(spec["Default"]) for name, spec in (template.get("Parameters") or {}).items() if "Default" in spec
    }
    values.update({k: str(v) for k, v in parameters.items()})
    failures: list[str] = []
    for rule, body in (template.get("Rules") or {}).items():
        condition = body.get("RuleCondition")
        if condition is not None and not _evaluate(condition, values):
            continue
        for assertion in body.get("Assertions") or []:
            if not _evaluate(assertion["Assert"], values):
                failures.append(f"{env}: {rule}: {assertion.get('AssertDescription')}")
    return failures


def stack_policy_violations(policy: dict[str, Any], protected: tuple[str, ...] = STACK_NAMES) -> list[str]:
    """Stack policy allows updates and denies replace and delete of the protected logical ids."""
    problems: list[str] = []
    allows_updates = any(
        statement.get("Effect") == "Allow"
        and "Update:*" in _as_list(statement.get("Action"))
        and _as_list(statement.get("Resource")) == ["*"]
        for statement in _statements(policy)
    )
    if not allows_updates:
        problems.append("no statement allows Update:* on *")
    denied: set[str] = set()
    for statement in _statements(policy):
        if statement.get("Effect") != "Deny":
            continue
        actions = set(_as_list(statement.get("Action")))
        if {"Update:Replace", "Update:Delete"} <= actions:
            denied |= {str(r).removeprefix("LogicalResourceId/") for r in _as_list(statement.get("Resource"))}
    for name in protected:
        if name not in denied:
            problems.append(f"{name}: replace and delete not denied")
    return problems


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def controls(fixtures_dir: Path) -> Path:
    return fixtures_dir / "controls"


@pytest.fixture(scope="module")
def repo_name(repo_root: Path) -> str:
    """Repository name from the remote, falling back to the folder name."""
    try:
        url = subprocess.run(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()
    except OSError, subprocess.SubprocessError:
        return repo_root.name
    name = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return name.removesuffix(".git") or repo_root.name


@pytest.fixture(scope="module")
def all_templates(root_template: Template, nested_templates: dict[str, Template]) -> dict[str, Template]:
    return {"root": root_template, **nested_templates}


# --------------------------------------------------------------------------
# Tests on the real tree and on planted defects
# --------------------------------------------------------------------------


def test_boundary_on_tree(nested_templates: dict[str, Template], all_templates: dict[str, Template]) -> None:
    assert _sole_function(nested_templates["app"]), "app template has no function"
    for name, template in all_templates.items():
        assert boundary_violations(template) == [], name


def test_boundary_planted(cfn_load: Loader, controls: Path) -> None:
    problems = boundary_violations(cfn_load(controls / "boundary_missing.yaml"))
    assert sorted(problems) == [
        "BareFunction: function without an explicit Role",
        "PlainRole: role without PermissionsBoundary",
    ]


def test_tags_on_tree(parameter_files: dict[str, dict[str, Any]], repo_name: str) -> None:
    assert set(parameter_files) == {"dev", "prod"}
    assert tag_violations(parameter_files, repo_name) == []
    for env, content in parameter_files.items():
        assert content["Tags"]["env-type"] == env


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("tags_missing.json", "project-name"),
        ("tags_wrong_repo.json", "repo-name"),
        ("tags_wrong_env.json", "env-type"),
    ],
)
def test_tags_planted(controls: Path, fixture: str, expected: str) -> None:
    content = json.loads((controls / fixture).read_text(encoding="utf-8"))
    problems = tag_violations({"dev": content}, "REPO")
    assert any(expected in p for p in problems), problems


def test_forbidden_types_on_tree(all_templates: dict[str, Template]) -> None:
    assert forbidden_type_violations(all_templates) == []


def test_forbidden_types_planted(cfn_load: Loader, controls: Path) -> None:
    problems = forbidden_type_violations({"planted": cfn_load(controls / "forbidden_types.yaml")})
    assert len(problems) == 4
    assert not any("WebACLAssociation" in p for p in problems)


def test_web_acl_association_is_allowed(nested_templates: dict[str, Template]) -> None:
    types = {b["Type"] for _, b in _resources(nested_templates["app"])}
    assert "AWS::WAFv2::WebACLAssociation" in types
    assert forbidden_type_violations({"app": nested_templates["app"]}) == []


def test_writer_kms_on_tree(nested_templates: dict[str, Template]) -> None:
    assert writer_kms_violations(nested_templates["app"]) == []


def test_writer_kms_planted(cfn_load: Loader, controls: Path) -> None:
    assert writer_kms_violations(cfn_load(controls / "writer_without_decrypt.yaml"))


def test_key_policy_on_tree(nested_templates: dict[str, Template]) -> None:
    assert key_policy_violations(nested_templates["security"]) == []


def test_key_policy_planted(cfn_load: Loader, controls: Path) -> None:
    problems = key_policy_violations(cfn_load(controls / "key_policy_weak.yaml"))
    assert any("kms:*" in p for p in problems)
    assert any("sns.amazonaws.com" in p for p in problems)
    assert any("SourceAccount" in p for p in problems)
    assert any("usage statement" in p for p in problems)


def test_sqs_event_on_tree(nested_templates: dict[str, Template]) -> None:
    assert sqs_event_violations(nested_templates["app"]) == []


def test_sqs_event_planted(cfn_load: Loader, controls: Path) -> None:
    problems = sqs_event_violations(cfn_load(controls / "sqs_whole_batch.yaml"))
    assert len(problems) == 2


def test_log_groups_on_tree(nested_templates: dict[str, Template]) -> None:
    assert log_group_violations(nested_templates["app"]) == []
    assert len(_sole_function(nested_templates["app"])) == 6


def test_log_groups_planted(cfn_load: Loader, controls: Path) -> None:
    problems = log_group_violations(cfn_load(controls / "log_group_defects.yaml"))
    assert any("NoGroupFunction" in p for p in problems)
    assert any("customer managed key" in p for p in problems)
    assert any("without retention" in p for p in problems)


def test_handler_on_tree(nested_templates: dict[str, Template]) -> None:
    assert handler_violations(nested_templates["app"]) == []


def test_handler_planted(cfn_load: Loader, controls: Path) -> None:
    problems = handler_violations(cfn_load(controls / "handler_wrong.yaml"))
    assert len(problems) == 1
    assert "OverridingFunction" in problems[0]


def test_repository_backend_on_tree(nested_templates: dict[str, Template]) -> None:
    assert repository_backend_violations(nested_templates["app"]) == []


def test_repository_backend_planted(cfn_load: Loader, controls: Path) -> None:
    problems = repository_backend_violations(cfn_load(controls / "backend_wrong.yaml"))
    assert len(problems) == 2


def test_cors_on_tree(nested_templates: dict[str, Template]) -> None:
    assert cors_violations(nested_templates["app"]) == []


def test_cors_planted(cfn_load: Loader, controls: Path) -> None:
    problems = cors_violations(cfn_load(controls / "cors_preflight_defects.yaml"))
    assert len(problems) == 3


def test_execute_api_on_tree(nested_templates: dict[str, Template]) -> None:
    assert execute_api_violations(nested_templates["app"]) == []


def test_execute_api_planted(cfn_load: Loader, controls: Path) -> None:
    assert execute_api_violations(cfn_load(controls / "execute_api_enabled.yaml"))


def test_api_logging_on_tree(nested_templates: dict[str, Template]) -> None:
    assert api_logging_violations(nested_templates["app"]) == []


def test_api_logging_planted(cfn_load: Loader, controls: Path) -> None:
    problems = api_logging_violations(cfn_load(controls / "api_logging_defects.yaml"))
    assert any("retention" in p for p in problems)
    assert any("LoggingLevel" in p for p in problems)
    assert any("DataTraceEnabled" in p for p in problems)
    assert any("ThrottlingRateLimit" in p for p in problems)


def test_invariants_on_tree(root_template: Template) -> None:
    assert invariants_violations(root_template) == []


def test_invariants_planted(cfn_load: Loader, controls: Path) -> None:
    problems = invariants_violations(cfn_load(controls / "root_rules_weak.yaml"))
    for label in (
        "TablePointInTimeRecovery true",
        "TableContributorInsights true",
        "EnableXRay true",
        "KmsDeletionWindowDays 30",
        "LogRetentionDays list of 90 or more",
        "CorsAllowOrigin not wildcard",
        "WebAclArn empty",
    ):
        assert any(label.split(" ")[0] in p for p in problems), label
    assert not any("TableDeletionProtection" in p for p in problems)


def test_parameter_files_satisfy_rules(root_template: Template, parameter_files: dict[str, dict[str, Any]]) -> None:
    for env, content in parameter_files.items():
        assert rule_failures(root_template, content["Parameters"], env) == []


def test_rules_reject_a_weakened_prod_file(root_template: Template, parameter_files: dict[str, dict[str, Any]]) -> None:
    weakened = dict(parameter_files["prod"]["Parameters"])
    weakened["TablePointInTimeRecovery"] = "false"
    weakened["LogRetentionDays"] = "14"
    failures = rule_failures(root_template, weakened, "prod")
    assert len(failures) == 2


def test_dev_rule_rejects_a_web_acl(root_template: Template, parameter_files: dict[str, dict[str, Any]]) -> None:
    values = dict(parameter_files["dev"]["Parameters"])
    values["WebAclArn"] = "arn:aws:wafv2:us-east-2:ACCOUNT:regional/webacl/x/y"
    failures = rule_failures(root_template, values, "dev")
    assert len(failures) == 1


def test_stack_policy_on_tree(templates_dir: Path) -> None:
    policy = json.loads((templates_dir / "stack-policy-root-prod.json").read_text(encoding="utf-8"))
    assert stack_policy_violations(policy) == []


def test_stack_policy_planted(controls: Path) -> None:
    policy = json.loads((controls / "stack_policy_weak.json").read_text(encoding="utf-8"))
    assert len(stack_policy_violations(policy)) == 4


# --------------------------------------------------------------------------
# Extra negatives: one mutation of a deep copy of the real tree per branch
# --------------------------------------------------------------------------


def _first(template: Template, resource_type: str) -> dict[str, Any]:
    return next(body for _, body in _resources(template, resource_type))


@pytest.mark.parametrize("pattern", FORBIDDEN_TYPE_PATTERNS)
def test_every_forbidden_type_pattern_fires(pattern: str) -> None:
    concrete = pattern.replace(".*", "Thing")
    template = {"Resources": {"X": {"Type": concrete}}}
    problems = forbidden_type_violations({"t": template})
    assert problems == [f"t: X has forbidden type {concrete}"]


def test_forbidden_type_pattern_is_anchored() -> None:
    template = {"Resources": {"X": {"Type": "AWS::S3::BucketPolicy"}}}
    assert forbidden_type_violations({"t": template}) == []


def test_boundary_missing_on_one_role_of_the_tree(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    role = next(iter(_resources(bad, "AWS::IAM::Role")), None)
    if role is None:
        bad["Resources"]["R"] = {"Type": "AWS::IAM::Role", "Properties": {}}
    else:
        role[1]["Properties"].pop("PermissionsBoundary")
    assert any("role without" in p for p in boundary_violations(bad))


def test_function_without_an_explicit_role_is_reported(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    for _, body in _functions(bad):
        body["Properties"].pop("Role", None)
    problems = boundary_violations(bad)
    assert len([p for p in problems if "without an explicit Role" in p]) == 6


def test_function_role_pointing_to_a_missing_role_is_reported() -> None:
    template: dict[str, Any] = {
        "Resources": {
            "F": {"Type": "AWS::Serverless::Function", "Properties": {"Role": {"Fn::GetAtt": ["Nope", "Arn"]}}}
        }
    }
    assert boundary_violations(template) == ["F: function without an explicit Role"]


def test_tags_empty_value_and_missing_file_tags() -> None:
    files = {"dev": {"Parameters": {"EnvironmentType": "dev"}}}
    problems = tag_violations(files, "REPO")
    assert [p for p in problems if "missing or empty" in p] == [
        f"dev: tag {t} missing or empty" for t in MANDATORY_TAGS
    ]
    files["dev"]["Tags"] = {t: "  " for t in MANDATORY_TAGS}
    assert len([p for p in tag_violations(files, "REPO") if "empty" in p]) == 5


def test_tags_each_mandatory_tag_is_required(parameter_files: dict[str, dict[str, Any]], repo_name: str) -> None:
    for tag in MANDATORY_TAGS:
        bad = copy.deepcopy(parameter_files)
        del bad["prod"]["Tags"][tag]
        assert f"prod: tag {tag} missing or empty" in tag_violations(bad, repo_name)


def test_writer_missing_and_decrypt_only_in_deny(
    nested_templates: dict[str, Template],
) -> None:
    assert writer_kms_violations({"Resources": {}}) == ["HistoryWriterFunction not found"]
    bad = copy.deepcopy(nested_templates["app"])
    for statement, _ in _role_policy_statements(bad["Resources"]["HistoryWriterRole"]):
        if "kms:Decrypt" in _as_list(statement.get("Action")):
            statement["Effect"] = "Deny"
    assert writer_kms_violations(bad) == ["HistoryWriterFunction: no kms:Decrypt statement"]


def test_key_policy_without_key() -> None:
    assert key_policy_violations({"Resources": {}}) == ["no AWS::KMS::Key"]


@pytest.mark.parametrize("service", ["sns", "sqs", "logs"])
def test_key_policy_service_principals_are_rejected(nested_templates: dict[str, Template], service: str) -> None:
    bad = copy.deepcopy(nested_templates["security"])
    key = _first(bad, "AWS::KMS::Key")
    key["Properties"]["KeyPolicy"]["Statement"].append(
        {
            "Effect": "Allow",
            "Principal": {"Service": f"{service}.amazonaws.com"},
            "Action": "kms:Decrypt",
            "Resource": "*",
            "Condition": {"StringEquals": {"aws:SourceAccount": "x"}},
        }
    )
    problems = key_policy_violations(bad)
    assert len(problems) == 1
    assert f"{service}.amazonaws.com not allowed" in problems[0]


def test_key_policy_usage_statement_with_condition_does_not_count(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates["security"])
    key = _first(bad, "AWS::KMS::Key")
    for statement in key["Properties"]["KeyPolicy"]["Statement"]:
        if "kms:Decrypt" in _as_list(statement.get("Action")):
            statement["Condition"] = {"Bool": {"x": "y"}}
    assert any("usage statement" in p for p in key_policy_violations(bad))


def test_key_policy_usage_is_bounded_by_via_service(nested_templates: dict[str, Template]) -> None:
    key = _first(nested_templates["security"], "AWS::KMS::Key")
    statements = {s["Sid"]: s for s in key["Properties"]["KeyPolicy"]["Statement"]}
    for sid in ("KeyUsageByAccountPrincipals", "KeyGrantsForAwsResources"):
        via = statements[sid]["Condition"]["StringEquals"]["kms:ViaService"]
        assert [v["Fn::Sub"] for v in via] == [
            f"{s}.${{AWS::Region}}.amazonaws.com" for s in ("sqs", "sns", "dynamodb")
        ]
    assert statements["KeyGrantsForAwsResources"]["Condition"]["Bool"] == {"kms:GrantIsForAWSResource": "true"}
    assert "kms:CreateGrant" not in _as_list(statements["KeyUsageByAccountPrincipals"]["Action"])


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda c: c["StringEquals"].pop("kms:ViaService"), "usage statement without a bounded kms:ViaService"),
        (
            lambda c: c["StringEquals"].update({"kms:ViaService": [{"Fn::Sub": "logs.${AWS::Region}.amazonaws.com"}]}),
            "usage statement without a bounded kms:ViaService",
        ),
        (
            lambda c: c["StringEquals"].update({"kms:ViaService": ["sqs.us-east-2.amazonaws.com"]}),
            "usage statement without a bounded kms:ViaService",
        ),
    ],
)
def test_key_policy_planted_via_service_defects(
    nested_templates: dict[str, Template], mutate: Callable[[dict[str, Any]], Any], expected: str
) -> None:
    bad = copy.deepcopy(nested_templates["security"])
    statement = next(
        s
        for s in _first(bad, "AWS::KMS::Key")["Properties"]["KeyPolicy"]["Statement"]
        if s["Sid"] == "KeyUsageByAccountPrincipals"
    )
    mutate(statement["Condition"])
    assert any(expected in p for p in key_policy_violations(bad))


def test_key_policy_planted_grant_without_aws_resource_condition(nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(nested_templates["security"])
    for s in _first(bad, "AWS::KMS::Key")["Properties"]["KeyPolicy"]["Statement"]:
        if s["Sid"] == "KeyGrantsForAwsResources":
            del s["Condition"]["Bool"]
    assert any("CreateGrant without kms:GrantIsForAWSResource" in p for p in key_policy_violations(bad))


def test_sqs_event_none_found_and_single_defects(
    nested_templates: dict[str, Template],
) -> None:
    assert sqs_event_violations({"Resources": {}}) == ["no SQS event source found"]
    base = copy.deepcopy(nested_templates["app"])
    event = base["Resources"]["HistoryWriterFunction"]["Properties"]["Events"]
    props = next(e for e in event.values() if e["Type"] == "SQS")["Properties"]
    del props["FunctionResponseTypes"]
    problems = sqs_event_violations(base)
    assert len(problems) == 1 and "ReportBatchItemFailures missing" in problems[0]
    props["FunctionResponseTypes"] = ["ReportBatchItemFailures"]
    props["ScalingConfig"]["MaximumConcurrency"] = 50
    problems = sqs_event_violations(base)
    assert len(problems) == 1 and "MaximumConcurrency is not 5" in problems[0]


def test_log_group_log_format_and_retention_on_tree(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    for _, body in _functions(bad):
        body["Properties"]["LoggingConfig"]["LogFormat"] = "Text"
    problems = log_group_violations(bad)
    assert len([p for p in problems if "LogFormat is not JSON" in p]) == 6
    bad = copy.deepcopy(nested_templates["app"])
    group = _first(bad, "AWS::Logs::LogGroup")
    del group["Properties"]["RetentionInDays"]
    assert any("without retention" in p for p in log_group_violations(bad))


def test_log_group_reference_to_unknown_group(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    for _, body in _functions(bad):
        body["Properties"]["LoggingConfig"] = {
            "LogFormat": "JSON",
            "LogGroup": {"Ref": "Nope"},
        }
        break
    assert any("not a log group" in p for p in log_group_violations(bad))


def test_handler_wrong_on_tree_copy(nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    name, body = next(iter(_functions(bad)))
    body["Properties"]["Handler"] = "other.main"
    assert handler_violations(bad) == [f"{name}: handler is 'other.main'"]


def test_repository_backend_without_history_functions() -> None:
    assert repository_backend_violations({"Resources": {}}) == ["no history function found"]


@pytest.mark.parametrize("check", [cors_violations, execute_api_violations, api_logging_violations])
def test_api_checks_fail_without_an_api(check: Callable[[Template], list[str]]) -> None:
    assert check({"Resources": {}}) == ["no AWS::Serverless::Api"]


def test_cors_each_defect_on_tree_copy(nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    api = _first(bad, "AWS::Serverless::Api")["Properties"]
    api["Auth"]["AddDefaultAuthorizerToCorsPreflight"] = True
    assert len(cors_violations(bad)) == 1
    bad = copy.deepcopy(nested_templates["app"])
    api = _first(bad, "AWS::Serverless::Api")["Properties"]
    del api["GatewayResponses"]["DEFAULT_5XX"]
    problems = cors_violations(bad)
    assert len(problems) == 1 and "DEFAULT_5XX" in problems[0]


def test_execute_api_single_flip_on_tree_copy(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    _first(bad, "AWS::Serverless::Api")["Properties"]["DisableExecuteApiEndpoint"] = False
    assert len(execute_api_violations(bad)) == 1


def test_api_logging_single_defects_on_tree_copy(
    nested_templates: dict[str, Template],
) -> None:
    def mutated(mutate: Callable[[dict[str, Any]], None]) -> list[str]:
        bad = copy.deepcopy(nested_templates["app"])
        mutate(_first(bad, "AWS::Serverless::Api")["Properties"])
        return api_logging_violations(bad)

    assert any(
        "not a log group" in p for p in mutated(lambda a: a["AccessLogSetting"].update(DestinationArn="arn:aws:logs:x"))
    )
    assert any("no MethodSettings" in p for p in mutated(lambda a: a.pop("MethodSettings")))
    assert any(
        "ThrottlingBurstLimit missing" in p
        for p in mutated(lambda a: a["MethodSettings"][0].pop("ThrottlingBurstLimit"))
    )
    assert any("LoggingLevel" in p for p in mutated(lambda a: a["MethodSettings"][0].update(LoggingLevel="INFO")))
    assert any("DataTraceEnabled" in p for p in mutated(lambda a: a["MethodSettings"][0].update(DataTraceEnabled=True)))


def _drop_assertion(template: Template, rule: str, name: str) -> Template:
    bad = copy.deepcopy(template)
    body = bad["Rules"][rule]
    body["Assertions"] = [a for a in body["Assertions"] if name not in json.dumps(a["Assert"])]
    return bad


@pytest.mark.parametrize(
    ("rule", "name"),
    [
        ("ProdInvariants", "TableDeletionProtection"),
        ("ProdInvariants", "TablePointInTimeRecovery"),
        ("ProdInvariants", "TableContributorInsights"),
        ("ProdInvariants", "EnableXRay"),
        ("ProdInvariants", "KmsDeletionWindowDays"),
        ("ProdInvariants", "LogRetentionDays"),
        ("ProdInvariants", "CorsAllowOrigin"),
        ("DevInvariants", "TableDeletionProtection"),
        ("DevInvariants", "WebAclArn"),
    ],
)
def test_each_invariant_assertion_is_required(root_template: Template, rule: str, name: str) -> None:
    problems = invariants_violations(_drop_assertion(root_template, rule, name))
    assert len(problems) == 1
    assert problems[0].startswith(f"{rule}: missing assertion {name}")


@pytest.mark.parametrize(("rule", "env"), [("ProdInvariants", "prod"), ("DevInvariants", "dev")])
def test_invariant_rule_condition_is_checked(root_template: Template, rule: str, env: str) -> None:
    bad = copy.deepcopy(root_template)
    bad["Rules"][rule]["RuleCondition"] = {"Fn::Equals": [{"Ref": "EnvironmentType"}, "staging"]}
    assert invariants_violations(bad) == [f"{rule}: RuleCondition is not EnvironmentType = {env}"]


def test_invariant_with_wrong_value_is_not_accepted(root_template: Template) -> None:
    bad = copy.deepcopy(root_template)
    for assertion in bad["Rules"]["ProdInvariants"]["Assertions"]:
        if "KmsDeletionWindowDays" in json.dumps(assertion["Assert"]):
            assertion["Assert"] = {"Fn::Equals": [{"Ref": "KmsDeletionWindowDays"}, "7"]}
    assert invariants_violations(bad) == ["ProdInvariants: missing assertion KmsDeletionWindowDays 30"]


@pytest.mark.parametrize(
    ("override", "count"),
    [
        ({"TableDeletionProtection": "false"}, 1),
        ({"TableContributorInsights": "false"}, 1),
        ({"EnableXRay": "false"}, 1),
        ({"KmsDeletionWindowDays": "7"}, 1),
        ({"CorsAllowOrigin": "*"}, 1),
    ],
)
def test_rules_reject_each_weakened_prod_value(
    root_template: Template,
    parameter_files: dict[str, dict[str, Any]],
    override: dict[str, str],
    count: int,
) -> None:
    values = {**parameter_files["prod"]["Parameters"], **override}
    assert len(rule_failures(root_template, values, "prod")) == count


def test_dev_rule_rejects_deletion_protection(
    root_template: Template, parameter_files: dict[str, dict[str, Any]]
) -> None:
    values = {**parameter_files["dev"]["Parameters"], "TableDeletionProtection": "true"}
    assert len(rule_failures(root_template, values, "dev")) == 1


def test_stack_policy_partial_and_allow_statements_are_rejected() -> None:
    names = [f"LogicalResourceId/{n}" for n in STACK_NAMES]

    def policy(effect: str, actions: list[str], resources: list[str]) -> dict[str, Any]:
        return {
            "Statement": [
                {"Effect": "Allow", "Action": "Update:*", "Principal": "*", "Resource": "*"},
                {
                    "Effect": effect,
                    "Action": actions,
                    "Principal": "*",
                    "Resource": resources,
                },
            ]
        }

    assert stack_policy_violations(policy("Deny", ["Update:Replace", "Update:Delete"], names)) == []
    assert len(stack_policy_violations(policy("Deny", ["Update:Replace"], names))) == 4
    assert len(stack_policy_violations(policy("Deny", ["Update:Delete"], names))) == 4
    assert len(stack_policy_violations(policy("Allow", ["Update:Replace", "Update:Delete"], names))) == 4
    assert stack_policy_violations(policy("Deny", ["Update:Replace", "Update:Delete"], names[:3])) == [
        "AppStack: replace and delete not denied"
    ]
    assert len(stack_policy_violations({})) == 5


# --------------------------------------------------------------------------
# Explicit function roles (QG-002) and nested stack policies (QG-003)
# --------------------------------------------------------------------------


def test_roles_on_tree(nested_templates: dict[str, Template]) -> None:
    app = nested_templates["app"]
    assert role_violations(app) == []
    assert len(list(_resources(app, "AWS::IAM::Role"))) == 6
    assert "PermissionsBoundary" not in _global_function(app)
    for _, body in _functions(app):
        assert "Policies" not in _props(body)


def test_roles_have_no_star_resource_but_xray(nested_templates: dict[str, Template]) -> None:
    for _, role in _resources(nested_templates["app"], "AWS::IAM::Role"):
        for statement, condition in _role_policy_statements(role):
            if "*" in _as_list(statement.get("Resource")):
                assert sorted(_as_list(statement["Action"])) == list(XRAY_ACTIONS)
                assert condition == "IsTracingEnabled"


def test_writer_queue_arn_and_event_source_use_the_same_queue_name(
    nested_templates: dict[str, Template],
) -> None:
    queue = nested_templates["messaging"]["Resources"]["HistoryQueue"]["Properties"]["QueueName"]["Fn::Sub"]
    event = nested_templates["app"]["Resources"]["HistoryWriterFunction"]["Properties"]["Events"]["HistoryQueueEvent"]
    assert str(event["Properties"]["Queue"]["Fn::Sub"]).endswith(f":{queue}")
    assert nested_templates["messaging"]["Outputs"]["HistoryQueueName"]["Value"] == {
        "Fn::GetAtt": ["HistoryQueue", "QueueName"]
    }


def _plant_boundary_removed(role: dict[str, Any]) -> None:
    del role["Properties"]["PermissionsBoundary"]


def _plant_managed_policy(role: dict[str, Any]) -> None:
    role["Properties"]["ManagedPolicyArns"] = ["arn:aws:iam::aws:policy/AWSLambdaBasicExecutionRole"]


def _plant_wrong_name(role: dict[str, Any]) -> None:
    role["Properties"]["RoleName"] = {"Fn::Sub": "role-${EnvironmentType}"}


def _plant_long_session(role: dict[str, Any]) -> None:
    role["Properties"]["MaxSessionDuration"] = 43200


def _plant_extra_trust(role: dict[str, Any]) -> None:
    role["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]["Principal"]["Service"] = [
        "lambda.amazonaws.com",
        "ec2.amazonaws.com",
    ]


def _plant_star_resource(role: dict[str, Any]) -> None:
    role["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]["Resource"] = "*"


def _plant_star_action(role: dict[str, Any]) -> None:
    role["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]["Action"] = "logs:*"


def _plant_extra_action(role: dict[str, Any]) -> None:
    role["Properties"]["Policies"][0]["PolicyDocument"]["Statement"].append(
        {"Effect": "Allow", "Action": "s3:GetObject", "Resource": {"Fn::Sub": "arn:aws:s3:::b/*"}}
    )


def _plant_xray_unconditional(role: dict[str, Any]) -> None:
    statements = role["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
    statements[1] = statements[1]["Fn::If"][1]


def _plant_second_policy(role: dict[str, Any]) -> None:
    role["Properties"]["Policies"].append(copy.deepcopy(role["Properties"]["Policies"][0]))


def _plant_trust_condition(role: dict[str, Any]) -> None:
    role["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]["Condition"] = {"StringEquals": {"x": "y"}}


@pytest.mark.parametrize(
    ("plant", "fragment"),
    [
        (_plant_boundary_removed, "PermissionsBoundary is not built"),
        (_plant_managed_policy, "managed policies attached"),
        (_plant_wrong_name, "RoleName does not follow"),
        (_plant_long_session, "MaxSessionDuration"),
        (_plant_extra_trust, "trust is not only"),
        (_plant_trust_condition, "trust is not only"),
        (_plant_star_resource, "* resource on"),
        (_plant_star_action, "wildcard action"),
        (_plant_extra_action, "unexpected actions"),
        (_plant_xray_unconditional, "not guarded by IsTracingEnabled"),
        (_plant_second_policy, "exactly one inline policy"),
    ],
)
def test_role_planted_defects_on_every_role(
    nested_templates: dict[str, Template], plant: Callable[[dict[str, Any]], None], fragment: str
) -> None:
    for prefix in FUNCTION_ROLES:
        bad = copy.deepcopy(nested_templates["app"])
        plant(bad["Resources"][f"{prefix}Role"])
        problems = role_violations(bad)
        assert any(fragment in p and p.startswith(f"{prefix}Role") for p in problems), (prefix, problems)


def test_writer_role_defects(nested_templates: dict[str, Template]) -> None:
    def statements(template: Template) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = template["Resources"]["HistoryWriterRole"]["Properties"]["Policies"][0][
            "PolicyDocument"
        ]["Statement"]
        return found

    def by_action(template: Template, action: str) -> dict[str, Any]:
        return next(s for s in statements(template) if action in _as_list(s.get("Action")))

    bad = copy.deepcopy(nested_templates["app"])
    by_action(bad, "sqs:ReceiveMessage")["Action"].append("sqs:ChangeMessageVisibility")
    assert any("unexpected actions" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    by_action(bad, "sqs:ReceiveMessage")["Resource"] = {"Fn::Sub": "arn:aws:sqs:*:*:*"}
    assert any("not the queue" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    by_action(bad, "kms:Decrypt")["Condition"]["StringEquals"]["kms:ViaService"].pop()
    assert any("kms:ViaService" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    by_action(bad, "kms:Decrypt")["Resource"] = "*"
    assert any("* resource" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    statements(bad).remove(by_action(bad, "dynamodb:PutItem"))
    assert any("missing statement ('dynamodb:PutItem',)" in p for p in role_violations(bad))


def test_reader_role_defects(nested_templates: dict[str, Template]) -> None:
    def statements(template: Template) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = template["Resources"]["HistoryReaderRole"]["Properties"]["Policies"][0][
            "PolicyDocument"
        ]["Statement"]
        return found

    bad = copy.deepcopy(nested_templates["app"])
    query = next(s for s in statements(bad) if s.get("Action") == "dynamodb:Query")
    query["Resource"] = query["Resource"][:1]
    assert any("index" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    query = next(s for s in statements(bad) if s.get("Action") == "dynamodb:Query")
    query["Action"] = ["dynamodb:Query", "dynamodb:Scan"]
    assert any("unexpected actions" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    decrypt = next(s for s in statements(bad) if s.get("Action") == "kms:Decrypt")
    decrypt["Condition"]["StringEquals"]["kms:ViaService"] = {"Fn::Sub": "sqs.${AWS::Region}.amazonaws.com"}
    assert any("kms:ViaService" in p for p in role_violations(bad))


def test_function_role_wiring_defects(nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    bad["Resources"]["CalcAddFunction"]["Properties"]["Role"] = {"Fn::GetAtt": ["CalcSubRole", "Arn"]}
    assert any("CalcAddFunction: Role is not" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    bad["Resources"]["CalcAddFunction"]["Properties"]["Policies"] = ["AWSLambdaBasicExecutionRole"]
    assert any("Policies is set next to Role" in p for p in role_violations(bad))

    bad = copy.deepcopy(nested_templates["app"])
    del bad["Resources"]["CalcDivRole"]
    assert "CalcDivRole: function or role missing" in role_violations(bad)


def test_role_statement_with_deny_or_not_action_is_rejected(nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(nested_templates["app"])
    statement = bad["Resources"]["CalcAddRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]
    statement["NotResource"] = "x"
    assert any("not a plain Allow" in p for p in role_violations(bad))


STACK_POLICY_FILES = {
    "stack-policy-root-prod.json": (None, STACK_NAMES),
    "stack-policy-data-prod.json": ("data", ("HistoryTable",)),
    "stack-policy-security-prod.json": ("security", ("MainKmsKey", "MainKmsKeyAlias")),
}


@pytest.mark.parametrize("name", sorted(STACK_POLICY_FILES))
def test_prod_stack_policy_files_are_valid_and_protect_exactly_their_ids(
    templates_dir: Path, nested_templates: dict[str, Template], root_template: Template, name: str
) -> None:
    raw = (templates_dir / name).read_bytes()
    assert b"\r" not in raw
    policy = json.loads(raw.decode("utf-8"))
    template_name, protected = STACK_POLICY_FILES[name]
    assert stack_policy_violations(policy, protected) == []
    statements = _statements(policy)
    assert [s["Effect"] for s in statements] == ["Allow", "Deny"]
    assert all(s["Principal"] == "*" for s in statements)
    deny = statements[1]
    assert sorted(_as_list(deny["Action"])) == ["Update:Delete", "Update:Replace"]
    assert sorted(_as_list(deny["Resource"])) == sorted(f"LogicalResourceId/{i}" for i in protected)
    template = root_template if template_name is None else nested_templates[template_name]
    for logical_id in protected:
        assert logical_id in template["Resources"], f"{name}: {logical_id} not in the template"


def test_stacks_registry_maps_each_prod_policy_to_a_versioned_file(templates_dir: Path) -> None:
    registry = json.loads((templates_dir / "stacks.json").read_text(encoding="utf-8"))
    mapping = registry["prodStackPolicies"]
    assert mapping == {
        "root": "stack-policy-root-prod.json",
        "DataStack": "stack-policy-data-prod.json",
        "SecurityStack": "stack-policy-security-prod.json",
    }
    for file_name in mapping.values():
        assert (templates_dir / file_name).is_file()
    nested = {entry["logicalId"] for entry in registry["nestedStacks"]}
    assert set(mapping) - {"root"} <= nested


def test_data_and_security_policy_planted_defects(templates_dir: Path) -> None:
    data = json.loads((templates_dir / "stack-policy-data-prod.json").read_text(encoding="utf-8"))
    security = json.loads((templates_dir / "stack-policy-security-prod.json").read_text(encoding="utf-8"))

    wrong_id = copy.deepcopy(data)
    wrong_id["Statement"][1]["Resource"] = ["LogicalResourceId/HistoryTabel"]
    assert stack_policy_violations(wrong_id, ("HistoryTable",)) == ["HistoryTable: replace and delete not denied"]

    only_replace = copy.deepcopy(security)
    only_replace["Statement"][1]["Action"] = ["Update:Replace"]
    assert len(stack_policy_violations(only_replace, ("MainKmsKey", "MainKmsKeyAlias"))) == 2

    no_alias = copy.deepcopy(security)
    no_alias["Statement"][1]["Resource"] = ["LogicalResourceId/MainKmsKey"]
    assert stack_policy_violations(no_alias, ("MainKmsKey", "MainKmsKeyAlias")) == [
        "MainKmsKeyAlias: replace and delete not denied"
    ]

    no_allow = copy.deepcopy(data)
    no_allow["Statement"].pop(0)
    assert "no statement allows Update:* on *" in stack_policy_violations(no_allow, ("HistoryTable",))

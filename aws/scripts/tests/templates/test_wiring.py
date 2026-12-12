"""Cross-stack wiring tests of the root and nested templates (YAML only, no AWS).

Complements ``test_layout.py`` (parameters passed, GetAtt outputs, no exports, sizes) with the
checks of the closed webpage template tests that also apply here: names used by the root exist,
no create-only property is fed by a nested output (design section 4), the wiring follows the
design table without cycles, the permissions boundary is built from the parameter and passed to
every child that owns a role, packageable properties are local paths and the nested stacks keep
their explicit deletion policies.

Each rule returns a list of violations. The real templates must give an empty list; a planted
defect (a mutated copy of the real templates) must give the expected violation.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest

Template = dict[str, Any]
Templates = dict[str, Template]

ROOT = "root"
CHILDREN = ("security", "messaging", "data", "app")
STACK_OF = {"SecurityStack": "security", "MessagingStack": "messaging", "DataStack": "data", "AppStack": "app"}
PSEUDO_PREFIX = "AWS::"
SUB_VARIABLE = re.compile(r"\$\{([^}!]+)\}")
BOUNDARY_ARN = "arn:${AWS::Partition}:iam::${AWS::AccountId}:policy/${PermissionsBoundaryName}"

# createOnlyProperties (first path segment) of the resource types used by the children, copied from
# the cfn-lint schemas of the pinned cfn-lint (1.48.1, us-east-2) so the test needs no cfn-lint.
# SAM types map to what they generate; AWS::Serverless::Function adds the SQS event (see below).
CREATE_ONLY: dict[str, set[str]] = {
    "AWS::ApiGateway::BasePathMapping": {"BasePath", "DomainName"},
    "AWS::ApiGateway::DomainName": {"DomainName"},
    "AWS::CloudWatch::Alarm": {"AlarmName"},
    "AWS::DynamoDB::Table": {"ImportSourceSpecification", "TableName"},
    "AWS::IAM::Role": {"Path", "RoleName"},
    "AWS::Events::Archive": {"ArchiveName", "SourceArn"},
    "AWS::Events::EventBus": {"Name"},
    "AWS::Events::EventBusPolicy": {"EventBusName", "StatementId"},
    "AWS::Events::Rule": {"Name"},
    "AWS::KMS::Alias": {"AliasName"},
    "AWS::KMS::Key": set(),
    "AWS::Logs::LogGroup": {"LogGroupName"},
    "AWS::SNS::Topic": {"FifoTopic", "TopicName"},
    "AWS::SNS::TopicPolicy": set(),
    "AWS::SQS::Queue": {"FifoQueue", "QueueName"},
    "AWS::SQS::QueuePolicy": set(),
    "AWS::SSM::Parameter": {"Name"},
    "AWS::WAFv2::WebACLAssociation": {"ResourceArn", "WebACLArn"},
    # AWS::Lambda::Function; the SQS event adds EventSourceArn of AWS::Lambda::EventSourceMapping
    "AWS::Serverless::Function": {"FunctionName", "PackageType", "TenancyConfig", "EventSourceArn"},
    # AWS::ApiGateway::RestApi has none; the generated stage has StageName
    "AWS::Serverless::Api": {"StageName"},
    # AWS::Lambda::LayerVersion (ContentUri is its Content)
    "AWS::Serverless::LayerVersion": {
        "CompatibleArchitectures",
        "CompatibleRuntimes",
        "ContentUri",
        "Description",
        "LayerName",
        "LicenseInfo",
    },
}

# Properties that `sam package` uploads and rewrites (type -> property), the ones a child may hold.
PACKAGEABLE = {
    "AWS::Serverless::Function": "CodeUri",
    "AWS::Serverless::LayerVersion": "ContentUri",
    "AWS::Serverless::Api": "DefinitionUri",
    "AWS::Serverless::Application": "Location",
    "AWS::Lambda::Function": "Code",
    "AWS::Lambda::LayerVersion": "Content",
    "AWS::CloudFormation::Stack": "TemplateURL",
}

# Design section 4: consumer stack -> parameter -> producer output.
DESIGN_WIRING: dict[tuple[str, str], str] = {
    ("MessagingStack", "KmsKeyId"): "SecurityStack.Outputs.KmsKeyId",
    ("DataStack", "KmsKeyId"): "SecurityStack.Outputs.KmsKeyId",
    ("AppStack", "KmsKeyArn"): "SecurityStack.Outputs.KmsKeyArn",
    ("DataStack", "AlarmTopicArn"): "MessagingStack.Outputs.InternalErrorsTopicArn",
    ("AppStack", "AlarmTopicArn"): "MessagingStack.Outputs.InternalErrorsTopicArn",
    ("AppStack", "EventBusName"): "MessagingStack.Outputs.EventBusName",
    ("AppStack", "HistoryTableName"): "DataStack.Outputs.HistoryTableName",
    ("AppStack", "HistoryQueueName"): "MessagingStack.Outputs.HistoryQueueName",
}
# Producer before consumer: the creation order of the root.
DESIGN_ORDER = ("SecurityStack", "MessagingStack", "DataStack", "AppStack")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def walk(node: Any) -> Iterator[Any]:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def _getatt(node: Any) -> list[str] | None:
    """Long form of a GetAtt as [resource, attribute]; the loader already splits the short tag."""
    if not (isinstance(node, dict) and "Fn::GetAtt" in node):
        return None
    value = node["Fn::GetAtt"]
    if isinstance(value, str):
        return value.split(".", 1)
    return [str(part) for part in value]


def references(node: Any) -> set[str]:
    """Names used by Ref, Fn::Sub variables and Fn::GetAtt (first segment) under `node`."""
    names: set[str] = set()
    for item in walk(node):
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("Ref"), str):
            names.add(item["Ref"])
        sub = item.get("Fn::Sub")
        text = sub[0] if isinstance(sub, list) and sub else sub
        if isinstance(text, str):
            names.update(m.split(".")[0] for m in SUB_VARIABLE.findall(text))
        att = _getatt(item)
        if att:
            names.add(att[0])
    return names


def _stacks(root: Template) -> dict[str, dict[str, Any]]:
    return {
        lid: res for lid, res in root.get("Resources", {}).items() if res.get("Type") == "AWS::CloudFormation::Stack"
    }


def _passed(root: Template, stack: str) -> dict[str, Any]:
    return root["Resources"][stack]["Properties"].get("Parameters") or {}


def _output_target(value: Any) -> str | None:
    att = _getatt(value)
    return ".".join(att) if att else None


def _tainted(root: Template, stack: str) -> set[str]:
    """Child parameters whose value in the root comes from another nested stack's outputs."""
    return {
        name
        for name, value in _passed(root, stack).items()
        if any((att := _getatt(n)) is not None and att[1].startswith("Outputs.") for n in walk(value))
    }


def _global_function(template: Template) -> dict[str, Any]:
    return ((template.get("Globals") or {}).get("Function")) or {}


# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------


def check_root_only_stacks(templates: Templates) -> list[str]:
    """The root holds the four nested stacks and nothing else, and has no transform."""
    root = templates[ROOT]
    problems = [
        f"root: {lid} is {res.get('Type')}, not a nested stack"
        for lid, res in root.get("Resources", {}).items()
        if res.get("Type") != "AWS::CloudFormation::Stack"
    ]
    if set(_stacks(root)) != set(STACK_OF):
        problems.append(f"root: nested stacks are {sorted(_stacks(root))}, expected {sorted(STACK_OF)}")
    if "Transform" in root:
        problems.append("root: has a Transform (only AppStack carries it)")
    return problems


def check_root_references(templates: Templates) -> list[str]:
    """Names used by the root (stack parameters, outputs) are root parameters, pseudo parameters or stacks."""
    root = templates[ROOT]
    known = set(root.get("Parameters") or {}) | set(_stacks(root))
    problems: list[str] = []
    sections = {
        f"{lid} {name}": value
        for lid, res in _stacks(root).items()
        for name, value in (res["Properties"].get("Parameters") or {}).items()
    }
    sections.update({f"output {name}": out.get("Value") for name, out in (root.get("Outputs") or {}).items()})
    for label, value in sections.items():
        for name in sorted(references(value)):
            if name not in known and not name.startswith(PSEUDO_PREFIX):
                problems.append(f"root: {label} uses undefined name {name}")
    for node in walk(root):
        att = _getatt(node)
        if att is not None and att[0] not in _stacks(root):
            problems.append(f"root: GetAtt {'.'.join(att)} is not a nested stack")
    return problems


def check_dependencies(templates: Templates) -> list[str]:
    """Wiring equals design section 4; no cycle; no stack reads from AppStack."""
    root = templates[ROOT]
    problems: list[str] = []
    edges: dict[str, set[str]] = {lid: set() for lid in _stacks(root)}
    for consumer in _stacks(root):
        for name, value in _passed(root, consumer).items():
            for node in walk(value):
                att = _getatt(node)
                if att is not None and att[0] in edges:
                    edges[consumer].add(att[0])
                    if att[0] == "AppStack":
                        problems.append(f"{consumer}: {name} reads from AppStack")
    for (consumer, name), target in DESIGN_WIRING.items():
        if consumer not in _stacks(root):
            continue
        actual = _output_target(_passed(root, consumer).get(name))
        if actual != target:
            problems.append(f"{consumer}: {name} is {actual!r}, design says {target}")
    done: set[str] = set()
    pending = dict(edges)
    while pending:
        ready = [lid for lid, deps in pending.items() if deps <= done]
        if not ready:
            problems.append(f"cycle between nested stacks: {sorted(pending)}")
            break
        for lid in ready:
            done.add(lid)
            del pending[lid]
    position = {lid: i for i, lid in enumerate(DESIGN_ORDER)}
    for consumer, deps in edges.items():
        problems += [
            f"{consumer} depends on {dep}, which the design creates later"
            for dep in sorted(deps)
            if position.get(dep, 0) >= position.get(consumer, 0)
        ]
    return problems


def check_nested_stack_policies(templates: Templates) -> list[str]:
    """Every nested stack carries explicit DeletionPolicy and UpdateReplacePolicy Delete (design section 3)."""
    problems: list[str] = []
    for lid, res in _stacks(templates[ROOT]).items():
        for key in ("DeletionPolicy", "UpdateReplacePolicy"):
            if res.get(key) != "Delete":
                problems.append(f"{lid}: {key} is {res.get(key)!r}, expected Delete")
    return problems


def _create_only_inputs(res: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """(property, value) of the create-only properties of one child resource."""
    props = res.get("Properties") or {}
    only = CREATE_ONLY.get(res["Type"], set())
    for prop in sorted(only & set(props)):
        yield prop, props[prop]
    if res["Type"] == "AWS::Serverless::Function":
        for event in (props.get("Events") or {}).values():
            if event.get("Type") == "SQS":
                yield "EventSourceArn", (event.get("Properties") or {}).get("Queue")


def check_create_only(templates: Templates) -> list[str]:
    """No create-only property is fed by a nested stack output (design section 4)."""
    root = templates[ROOT]
    problems: list[str] = []
    for stack, child_name in STACK_OF.items():
        tainted = _tainted(root, stack)
        for rid, res in (templates[child_name].get("Resources") or {}).items():
            if res["Type"] not in CREATE_ONLY:
                problems.append(f"{child_name}:{rid}: type {res['Type']} has no create-only data")
                continue
            for prop, value in _create_only_inputs(res):
                used = references(value) & tainted
                if used:
                    problems.append(
                        f"{child_name}:{rid}.{prop} is create-only and fed by a nested output via {sorted(used)}"
                    )
    return problems


def _roles(template: Template) -> list[tuple[str, dict[str, Any], Any]]:
    """(logical id, resource, effective boundary) of every role: IAM roles and SAM functions with no Role."""
    found: list[tuple[str, dict[str, Any], Any]] = []
    for lid, res in (template.get("Resources") or {}).items():
        props = res.get("Properties") or {}
        if res["Type"] == "AWS::IAM::Role":
            found.append((lid, res, props.get("PermissionsBoundary")))
        elif res["Type"] == "AWS::Serverless::Function" and "Role" not in props:
            boundary = props.get("PermissionsBoundary", _global_function(template).get("PermissionsBoundary"))
            found.append((lid, res, boundary))
    return found


def check_boundary_wiring(templates: Templates) -> list[str]:
    """Boundary built from the parameter, declared in its template and passed by the root."""
    root = templates[ROOT]
    problems: list[str] = []
    for stack, child_name in STACK_OF.items():
        child = templates[child_name]
        roles = _roles(child)
        for lid, _res, boundary in roles:
            if boundary is None:
                problems.append(f"{child_name}:{lid}: no PermissionsBoundary")
            elif boundary != {"Fn::Sub": BOUNDARY_ARN}:
                problems.append(f"{child_name}:{lid}: PermissionsBoundary is not built from the parameter")
        if roles:
            if "PermissionsBoundaryName" not in (child.get("Parameters") or {}):
                problems.append(f"{child_name}: parameter PermissionsBoundaryName is not declared")
            if _passed(root, stack).get("PermissionsBoundaryName") != {"Ref": "PermissionsBoundaryName"}:
                problems.append(f"{stack}: PermissionsBoundaryName is not passed from the root parameter")
    if "PermissionsBoundaryName" not in (root.get("Parameters") or {}):
        problems.append("root: parameter PermissionsBoundaryName is not declared")
    return problems


def check_packageable_local(templates: Templates) -> list[str]:
    """Every packageable property of a child is a relative local path that sam package can upload."""
    problems: list[str] = []
    for child_name in CHILDREN:
        template = templates[child_name]
        for lid, res in (template.get("Resources") or {}).items():
            prop = PACKAGEABLE.get(res["Type"])
            if prop is None:
                continue
            value = (res.get("Properties") or {}).get(prop)
            if value is None and res["Type"] == "AWS::Serverless::Function":
                value = _global_function(template).get(prop)
            if value is None and res["Type"] != "AWS::Serverless::Function":
                continue  # optional (an API may carry an inline body instead)
            if not isinstance(value, str) or "://" in value or value.startswith("/"):
                problems.append(f"{child_name}:{lid}: {prop} {value!r} is not a relative local path")
        if "CodeUri" in _global_function(template):
            problems.append(f"{child_name}: Globals Function holds CodeUri")
    return problems


RULES: dict[str, Callable[[Templates], list[str]]] = {
    "root_only_stacks": check_root_only_stacks,
    "root_references": check_root_references,
    "dependencies": check_dependencies,
    "nested_stack_policies": check_nested_stack_policies,
    "create_only": check_create_only,
    "boundary_wiring": check_boundary_wiring,
    "packageable_local": check_packageable_local,
}


# --------------------------------------------------------------------------
# Real templates
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def real(root_template: Template, nested_templates: dict[str, Template]) -> Templates:
    return {ROOT: root_template, **nested_templates}


@pytest.mark.parametrize("rule", sorted(RULES))
def test_real_templates_satisfy_rule(real: Templates, rule: str) -> None:
    assert RULES[rule](real) == []


def test_every_child_resource_type_has_create_only_data(real: Templates) -> None:
    used = {res["Type"] for name in CHILDREN for res in real[name]["Resources"].values()}
    # SAM generated types are covered by the Serverless entries; plain types need their own
    assert used <= set(CREATE_ONLY)


def test_the_six_functions_are_found_so_the_boundary_check_is_not_vacuous(real: Templates) -> None:
    found = sorted(lid for lid, _res, _boundary in _roles(real["app"]))
    assert found == [
        "CalcAddRole",
        "CalcDivRole",
        "CalcMulRole",
        "CalcSubRole",
        "HistoryReaderRole",
        "HistoryWriterRole",
    ]
    assert all(not _roles(real[name]) for name in ("security", "messaging", "data"))


def test_only_the_app_stack_receives_the_boundary_name(real: Templates) -> None:
    holders = [lid for lid in STACK_OF if "PermissionsBoundaryName" in _passed(real[ROOT], lid)]
    assert holders == ["AppStack"]


def test_sqs_event_source_arn_is_rebuilt_from_naming_parameters(real: Templates) -> None:
    """Design section 4: EventSourceArn is create-only, so it is rebuilt, never read from an output."""
    function = real["app"]["Resources"]["HistoryWriterFunction"]
    queue = function["Properties"]["Events"]["HistoryQueueEvent"]["Properties"]["Queue"]
    assert references(queue) <= {
        "AWS::Partition",
        "AWS::Region",
        "AWS::AccountId",
        "EnvironmentType",
        "Context",
        "StrippedRegion",
    }
    assert queue["Fn::Sub"].endswith(":sqs-${StrippedRegion}-${Context}-history-${EnvironmentType}")
    queue_name = real["messaging"]["Resources"]["HistoryQueue"]["Properties"]["QueueName"]
    assert queue_name == {"Fn::Sub": "sqs-${StrippedRegion}-${Context}-history-${EnvironmentType}"}


# --------------------------------------------------------------------------
# Planted defects
# --------------------------------------------------------------------------


def _plant_unknown_root_name(t: Templates) -> None:
    t[ROOT]["Resources"]["DataStack"]["Properties"]["Parameters"]["Context"] = {"Ref": "NoSuchRootParam"}


def _plant_getatt_of_non_stack(t: Templates) -> None:
    t[ROOT]["Outputs"]["ApiId"]["Value"] = {"Fn::GetAtt": ["CalculatorApi", "RestApiId"]}


def _plant_extra_resource_in_root(t: Templates) -> None:
    t[ROOT]["Resources"]["Topic"] = {"Type": "AWS::SNS::Topic", "Properties": {}}


def _plant_transform_in_root(t: Templates) -> None:
    t[ROOT]["Transform"] = "AWS::Serverless-2016-10-31"


def _plant_wrong_wiring(t: Templates) -> None:
    params = t[ROOT]["Resources"]["DataStack"]["Properties"]["Parameters"]
    params["AlarmTopicArn"] = {"Fn::GetAtt": ["MessagingStack", "Outputs.EventBusArn"]}


def _plant_read_from_app(t: Templates) -> None:
    params = t[ROOT]["Resources"]["SecurityStack"]["Properties"]["Parameters"]
    params["KmsDeletionWindowDays"] = {"Fn::GetAtt": ["AppStack", "Outputs.ApiId"]}


def _plant_cycle_between_security_and_messaging(t: Templates) -> None:
    params = t[ROOT]["Resources"]["SecurityStack"]["Properties"]["Parameters"]
    params["KmsDeletionWindowDays"] = {"Fn::GetAtt": ["MessagingStack", "Outputs.EventBusName"]}


def _plant_nested_stack_without_policy(t: Templates) -> None:
    del t[ROOT]["Resources"]["DataStack"]["UpdateReplacePolicy"]


def _plant_nested_stack_retained(t: Templates) -> None:
    t[ROOT]["Resources"]["AppStack"]["DeletionPolicy"] = "Retain"


def _plant_create_only_from_output(t: Templates) -> None:
    props = t["app"]["Resources"]["HistoryWriterFunction"]["Properties"]
    props["FunctionName"] = {"Fn::Sub": "fnc-${HistoryQueueName}"}


def _plant_event_source_from_output(t: Templates) -> None:
    function = t["app"]["Resources"]["HistoryWriterFunction"]["Properties"]
    function["Events"]["HistoryQueueEvent"]["Properties"]["Queue"] = {
        "Fn::Sub": "arn:${AWS::Partition}:sqs:${AWS::Region}:${AWS::AccountId}:${HistoryQueueName}"
    }


def _plant_log_group_name_from_output(t: Templates) -> None:
    t["data"]["Resources"]["HistoryTable"]["Properties"]["TableName"] = {"Fn::Sub": "tbl-${KmsKeyId}"}


def _plant_unknown_type_in_child(t: Templates) -> None:
    t["data"]["Resources"]["Stream"] = {"Type": "AWS::Kinesis::Stream", "Properties": {}}


def _plant_role_without_boundary(t: Templates) -> None:
    del t["app"]["Resources"]["CalcAddRole"]["Properties"]["PermissionsBoundary"]


def _plant_hardcoded_boundary(t: Templates) -> None:
    t["app"]["Resources"]["CalcAddRole"]["Properties"]["PermissionsBoundary"] = (
        "arn:aws:iam::aws:policy/PowerUserAccess"
    )


def _plant_boundary_ignoring_parameter(t: Templates) -> None:
    t["app"]["Resources"]["CalcAddRole"]["Properties"]["PermissionsBoundary"] = {
        "Fn::Sub": "arn:${AWS::Partition}:iam::${AWS::AccountId}:policy/iamp-x-boundary"
    }


def _plant_boundary_name_not_passed(t: Templates) -> None:
    del t[ROOT]["Resources"]["AppStack"]["Properties"]["Parameters"]["PermissionsBoundaryName"]


def _plant_boundary_parameter_undeclared(t: Templates) -> None:
    del t["app"]["Parameters"]["PermissionsBoundaryName"]


def _plant_role_in_another_child(t: Templates) -> None:
    t["data"]["Resources"]["ExtraRole"] = {"Type": "AWS::IAM::Role", "Properties": {"AssumeRolePolicyDocument": {}}}


def _plant_role_overrides_boundary(t: Templates) -> None:
    t["app"]["Resources"]["CalcAddRole"]["Properties"]["PermissionsBoundary"] = "arn:aws:iam::aws:policy/Admin"


def _plant_remote_code_uri(t: Templates) -> None:
    t["app"]["Resources"]["CalcAddFunction"]["Properties"]["CodeUri"] = "s3://bucket/calc-add.zip"


def _plant_absolute_content_uri(t: Templates) -> None:
    t["app"]["Resources"]["BaseLayer"]["Properties"]["ContentUri"] = "/opt/layer"


def _plant_code_uri_in_globals(t: Templates) -> None:
    t["app"]["Globals"]["Function"]["CodeUri"] = "../../.build/x"


PLANTED: list[tuple[str, Callable[[Templates], None], str]] = [
    ("root_references", _plant_unknown_root_name, "root: DataStack Context uses undefined name NoSuchRootParam"),
    (
        "root_references",
        _plant_getatt_of_non_stack,
        "root: GetAtt CalculatorApi.RestApiId is not a nested stack",
    ),
    (
        "root_only_stacks",
        _plant_extra_resource_in_root,
        "root: Topic is AWS::SNS::Topic, not a nested stack",
    ),
    ("root_only_stacks", _plant_transform_in_root, "root: has a Transform (only AppStack carries it)"),
    (
        "dependencies",
        _plant_wrong_wiring,
        "DataStack: AlarmTopicArn is 'MessagingStack.Outputs.EventBusArn', design says "
        "MessagingStack.Outputs.InternalErrorsTopicArn",
    ),
    ("dependencies", _plant_read_from_app, "SecurityStack: KmsDeletionWindowDays reads from AppStack"),
    (
        "dependencies",
        _plant_cycle_between_security_and_messaging,
        "cycle between nested stacks: ['AppStack', 'DataStack', 'MessagingStack', 'SecurityStack']",
    ),
    (
        "dependencies",
        _plant_cycle_between_security_and_messaging,
        "SecurityStack depends on MessagingStack, which the design creates later",
    ),
    (
        "nested_stack_policies",
        _plant_nested_stack_without_policy,
        "DataStack: UpdateReplacePolicy is None, expected Delete",
    ),
    (
        "nested_stack_policies",
        _plant_nested_stack_retained,
        "AppStack: DeletionPolicy is 'Retain', expected Delete",
    ),
    (
        "create_only",
        _plant_create_only_from_output,
        "app:HistoryWriterFunction.FunctionName is create-only and fed by a nested output via ['HistoryQueueName']",
    ),
    (
        "create_only",
        _plant_event_source_from_output,
        "app:HistoryWriterFunction.EventSourceArn is create-only and fed by a nested output via ['HistoryQueueName']",
    ),
    (
        "create_only",
        _plant_log_group_name_from_output,
        "data:HistoryTable.TableName is create-only and fed by a nested output via ['KmsKeyId']",
    ),
    (
        "create_only",
        _plant_unknown_type_in_child,
        "data:Stream: type AWS::Kinesis::Stream has no create-only data",
    ),
    ("boundary_wiring", _plant_role_without_boundary, "app:CalcAddRole: no PermissionsBoundary"),
    (
        "boundary_wiring",
        _plant_hardcoded_boundary,
        "app:CalcAddRole: PermissionsBoundary is not built from the parameter",
    ),
    (
        "boundary_wiring",
        _plant_boundary_ignoring_parameter,
        "app:CalcAddRole: PermissionsBoundary is not built from the parameter",
    ),
    (
        "boundary_wiring",
        _plant_boundary_name_not_passed,
        "AppStack: PermissionsBoundaryName is not passed from the root parameter",
    ),
    (
        "boundary_wiring",
        _plant_boundary_parameter_undeclared,
        "app: parameter PermissionsBoundaryName is not declared",
    ),
    ("boundary_wiring", _plant_role_in_another_child, "data:ExtraRole: no PermissionsBoundary"),
    (
        "boundary_wiring",
        _plant_role_overrides_boundary,
        "app:CalcAddRole: PermissionsBoundary is not built from the parameter",
    ),
    (
        "packageable_local",
        _plant_remote_code_uri,
        "app:CalcAddFunction: CodeUri 's3://bucket/calc-add.zip' is not a relative local path",
    ),
    (
        "packageable_local",
        _plant_absolute_content_uri,
        "app:BaseLayer: ContentUri '/opt/layer' is not a relative local path",
    ),
    ("packageable_local", _plant_code_uri_in_globals, "app: Globals Function holds CodeUri"),
]


@pytest.mark.parametrize(
    ("rule", "plant", "expected"),
    PLANTED,
    ids=[f"{p[0]}-{p[1].__name__.removeprefix('_plant_')}-{i}" for i, p in enumerate(PLANTED)],
)
def test_planted_defect_is_caught(
    real: Templates, rule: str, plant: Callable[[Templates], None], expected: str
) -> None:
    broken = copy.deepcopy(real)
    plant(broken)
    assert expected in RULES[rule](broken)
    assert RULES[rule](real) == []  # the shared fixture was not touched

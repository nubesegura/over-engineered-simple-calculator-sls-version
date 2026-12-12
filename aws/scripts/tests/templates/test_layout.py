"""Layout tests of the root and nested templates: wiring, sizes, split parity.

Each rule is a small check function that returns a list of violations. The
tests run the check on the real tree (no violation) and on a planted defect
(at least one violation).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

Template = dict[str, Any]

# Parameters of the root template that no parameter file holds: GitHub values
# and the value read by the deploy script at run time.
EXTERNAL_ROOT_PARAMETERS = frozenset({"SupportEmail", "CognitoUserPoolId", "CognitoAppClientId", "WebAclArn"})

# Resources that were deliberately dropped when the single template was split
# (web ACL, its log group and logging, and the AWS Backup resources).
REMOVED_RESOURCES = frozenset(
    {
        "ApiWebAcl",
        "ApiWafLogGroup",
        "ApiWafLogging",
        "HistoryBackupVault",
        "HistoryBackupRole",
        "HistoryBackupPlan",
        "HistoryBackupSelection",
    }
)

ROOT_MAX_BYTES = 45_000
CHILD_MAX_BYTES = 1_000_000  # CloudFormation limit for a template stored in S3 is 1 MB

_NAME_KEYS = (
    "FunctionName",
    "TableName",
    "QueueName",
    "TopicName",
    "LayerName",
    "AliasName",
    "ArchiveName",
    "Name",
    "DomainName",
    "LogGroupName",
    "AlarmName",
)


def walk(node: Any) -> Iterator[Any]:
    """Yield every node (dicts, lists and scalars) of a loaded template."""
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def nested_stack_resources(root: Template) -> dict[str, Template]:
    return {
        lid: res for lid, res in root.get("Resources", {}).items() if res.get("Type") == "AWS::CloudFormation::Stack"
    }


def child_key(template_url: Any) -> str | None:
    """Return the child name ("app") for a TemplateURL such as nested/app.yaml."""
    if not isinstance(template_url, str):
        return None
    return Path(template_url).stem


def resource_name(resource: Template) -> Any:
    """Name of a resource, picked like the split-parity fixture was captured."""
    props = resource.get("Properties") or {}
    name: Any = None
    for key in _NAME_KEYS:
        if key in props:
            name = props[key]
            break
    if name is None:
        for tag in props.get("Tags") or []:
            if isinstance(tag, dict) and tag.get("Key") == "Name":
                name = tag.get("Value")
    if isinstance(name, dict) and "Fn::Sub" in name:
        name = name["Fn::Sub"]
    return name


# --------------------------------------------------------------------------
# Check functions
# --------------------------------------------------------------------------


def check_root_parameters_supplied(
    root: Template,
    parameter_files: dict[str, dict[str, Any]],
    external: frozenset[str] = EXTERNAL_ROOT_PARAMETERS,
) -> list[str]:
    """Every root parameter without a default has a source; no file key is unknown."""
    violations: list[str] = []
    params: Template = root.get("Parameters", {})
    for env, content in sorted(parameter_files.items()):
        supplied = set(content.get("Parameters", {}))
        for name, spec in params.items():
            if "Default" not in spec and name not in supplied and name not in external:
                violations.append(f"{env}: root parameter {name} has no default and no source")
        for name in sorted(supplied - set(params)):
            violations.append(f"{env}: parameter file holds {name}, which the root template does not declare")
    return violations


def check_child_parameters_passed(root: Template, nested: dict[str, Template]) -> list[str]:
    """Every child parameter without a default is passed; every passed name exists."""
    violations: list[str] = []
    for lid, res in nested_stack_resources(root).items():
        key = child_key(res.get("Properties", {}).get("TemplateURL"))
        child = nested.get(key) if key else None
        if child is None:
            violations.append(f"{lid}: no child template for {res.get('Properties', {}).get('TemplateURL')}")
            continue
        passed = set(res.get("Properties", {}).get("Parameters", {}) or {})
        declared: Template = child.get("Parameters", {})
        for name, spec in declared.items():
            if "Default" not in spec and name not in passed:
                violations.append(f"{lid}: child parameter {name} is not passed by the root")
        for name in sorted(passed - set(declared)):
            violations.append(f"{lid}: root passes {name}, which the child does not declare")
    return violations


def check_getatt_outputs(root: Template, nested: dict[str, Template]) -> list[str]:
    """Every GetAtt <NestedStack>.Outputs.<Key> points to an output of that child."""
    violations: list[str] = []
    stacks = nested_stack_resources(root)
    for node in walk(root):
        if not (isinstance(node, dict) and "Fn::GetAtt" in node):
            continue
        target = node["Fn::GetAtt"]
        if isinstance(target, str):
            target = target.split(".", 1)
        if len(target) != 2 or target[0] not in stacks:
            continue
        attribute = str(target[1])
        key = child_key(stacks[target[0]].get("Properties", {}).get("TemplateURL"))
        child = nested.get(key) if key else None
        if not attribute.startswith("Outputs."):
            violations.append(f"{target[0]}: GetAtt of {attribute} is not an Outputs.<Key> reference")
            continue
        output = attribute[len("Outputs.") :]
        if child is None or output not in child.get("Outputs", {}):
            violations.append(f"{target[0]}: output {output} does not exist in the child")
    return violations


def check_no_exports(templates: dict[str, Template]) -> list[str]:
    """No Export on an output and no ImportValue anywhere."""
    violations: list[str] = []
    for name, template in sorted(templates.items()):
        for out_name, out in (template.get("Outputs") or {}).items():
            if "Export" in out:
                violations.append(f"{name}: output {out_name} has an Export")
        if any(isinstance(n, dict) and "Fn::ImportValue" in n for n in walk(template)):
            violations.append(f"{name}: uses Fn::ImportValue")
    return violations


def check_sizes(
    sizes: dict[str, int],
    root_name: str = "root",
    root_max: int = ROOT_MAX_BYTES,
    child_max: int = CHILD_MAX_BYTES,
) -> list[str]:
    """The root body is below its limit and every child is below the S3 template limit."""
    violations: list[str] = []
    for name, size in sorted(sizes.items()):
        limit = root_max if name == root_name else child_max
        if size >= limit:
            violations.append(f"{name}: {size} bytes is not below {limit}")
    return violations


def check_split_parity(
    before: list[dict[str, Any]],
    nested: dict[str, Template],
    removed: frozenset[str] = REMOVED_RESOURCES,
) -> list[str]:
    """Each earlier resource lives in exactly one child with the same type and name."""
    violations: list[str] = []
    for entry in before:
        lid = entry["logicalId"]
        if lid in removed:
            continue
        homes = [n for n, t in nested.items() if lid in t.get("Resources", {})]
        if len(homes) != 1:
            violations.append(f"{lid}: found in {len(homes)} children ({', '.join(sorted(homes)) or 'none'})")
            continue
        resource = nested[homes[0]]["Resources"][lid]
        if resource.get("Type") != entry["type"]:
            violations.append(f"{lid}: type {resource.get('Type')} differs from {entry['type']}")
        if resource_name(resource) != entry["name"]:
            violations.append(f"{lid}: name {resource_name(resource)!r} differs from {entry['name']!r}")
    return violations


def check_removed_absent(nested: dict[str, Template], removed: frozenset[str] = REMOVED_RESOURCES) -> list[str]:
    """Resources that were dropped on purpose are not back in any child."""
    return [
        f"{name}: removed resource {lid} is present"
        for name, template in sorted(nested.items())
        for lid in sorted(removed & set(template.get("Resources", {})))
    ]


def check_template_urls(root: Template, base_dir: Path) -> list[str]:
    """Every TemplateURL is a relative path of an existing file."""
    violations: list[str] = []
    for lid, res in nested_stack_resources(root).items():
        url = res.get("Properties", {}).get("TemplateURL")
        if not isinstance(url, str) or "://" in url or Path(url).is_absolute():
            violations.append(f"{lid}: TemplateURL {url!r} is not a relative local path")
        elif not (base_dir / url).is_file():
            violations.append(f"{lid}: TemplateURL {url} does not exist")
    return violations


# --------------------------------------------------------------------------
# Tests on the real tree
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def before_split(repo_root: Path) -> list[dict[str, Any]]:
    path = repo_root / "aws" / "scripts" / "tests" / "fixtures" / "template_ids_before_split.json"
    return json.loads(path.read_text(encoding="utf-8"))["resources"]  # type: ignore[no-any-return]


def test_root_parameters_are_supplied(root_template: Template, parameter_files: dict[str, Any]) -> None:
    assert check_root_parameters_supplied(root_template, parameter_files) == []


def test_child_parameters_are_passed(root_template: Template, nested_templates: dict[str, Template]) -> None:
    assert check_child_parameters_passed(root_template, nested_templates) == []


def test_getatt_outputs_exist(root_template: Template, nested_templates: dict[str, Template]) -> None:
    assert check_getatt_outputs(root_template, nested_templates) == []
    # The wiring is real: the root reads outputs of every kind of child.
    used = [n for n in walk(root_template) if isinstance(n, dict) and "Fn::GetAtt" in n]
    assert len(used) >= 10


def test_no_export_or_import(root_template: Template, nested_templates: dict[str, Template]) -> None:
    assert check_no_exports({"root": root_template, **nested_templates}) == []


def test_template_sizes(templates_dir: Path) -> None:
    sizes = {"root": (templates_dir / "root.yaml").stat().st_size}
    for path in (templates_dir / "nested").glob("*.yaml"):
        sizes[path.stem] = path.stat().st_size
    assert len(sizes) == 5
    assert check_sizes(sizes) == []


def test_split_parity(before_split: list[dict[str, Any]], nested_templates: dict[str, Template]) -> None:
    assert len(before_split) > 20
    assert check_split_parity(before_split, nested_templates) == []
    assert check_removed_absent(nested_templates) == []


def test_template_urls_exist(root_template: Template, templates_dir: Path) -> None:
    assert len(nested_stack_resources(root_template)) == 4
    assert check_template_urls(root_template, templates_dir) == []


def test_old_single_template_is_gone(repo_root: Path) -> None:
    assert not (repo_root / "aws" / "cloudformation" / "template.yaml").exists()


# --------------------------------------------------------------------------
# Loader
# --------------------------------------------------------------------------


def test_loader_expands_short_tags(cfn_load: Any, fixtures_dir: Path) -> None:
    data = cfn_load(fixtures_dir / "layout" / "tags_sample.yaml")
    props = data["Resources"]["Sample"]["Properties"]
    assert props["TopicName"] == {"Fn::Sub": "sns-${Name}"}
    assert props["DisplayName"] == {"Fn::GetAtt": ["Other", "Outputs.Key"]}
    assert props["KmsMasterKeyId"] == {"Fn::GetAtt": ["Other", "Arn"]}
    value = props["Tags"][0]["Value"]
    assert value["Fn::If"][0] == "IsProd"
    assert value["Fn::If"][1] == {"Ref": "Name"}
    assert value["Fn::If"][2]["Fn::Join"][1][1] == {"Fn::Select": [0, {"Fn::Split": [",", "a,b"]}]}


# --------------------------------------------------------------------------
# Planted defects
# --------------------------------------------------------------------------


def test_defect_root_parameter_without_source(root_template: Template, parameter_files: dict[str, Any]) -> None:
    bad = copy.deepcopy(root_template)
    bad["Parameters"]["NewRequired"] = {"Type": "String"}
    assert any("NewRequired" in v for v in check_root_parameters_supplied(bad, parameter_files))


def test_defect_parameter_file_with_unknown_key(root_template: Template, parameter_files: dict[str, Any]) -> None:
    bad = copy.deepcopy(parameter_files)
    bad["prod"]["Parameters"]["EnableWaf"] = "true"
    assert any("EnableWaf" in v for v in check_root_parameters_supplied(root_template, bad))


def test_defect_child_parameter_not_passed(root_template: Template, nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(root_template)
    del bad["Resources"]["DataStack"]["Properties"]["Parameters"]["KmsKeyId"]
    assert any("KmsKeyId" in v for v in check_child_parameters_passed(bad, nested_templates))


def test_defect_root_passes_unknown_parameter(root_template: Template, nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["SecurityStack"]["Properties"]["Parameters"]["Ghost"] = "x"
    assert any("Ghost" in v for v in check_child_parameters_passed(bad, nested_templates))


def test_defect_getatt_of_missing_output(root_template: Template, nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["DataStack"]["Properties"]["Parameters"]["KmsKeyId"] = {
        "Fn::GetAtt": ["SecurityStack", "Outputs.NoSuchKey"]
    }
    assert any("NoSuchKey" in v for v in check_getatt_outputs(bad, nested_templates))


def test_defect_getatt_of_plain_attribute(root_template: Template, nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(root_template)
    bad["Outputs"]["ApiId"]["Value"] = {"Fn::GetAtt": ["AppStack", "StackId"]}
    assert check_getatt_outputs(bad, nested_templates)


def test_defect_export_in_child(cfn_load: Any, fixtures_dir: Path) -> None:
    bad = cfn_load(fixtures_dir / "layout" / "child_with_export.yaml")
    violations = check_no_exports({"child": bad})
    assert any("Export" in v for v in violations)
    assert any("ImportValue" in v for v in violations)


def test_defect_import_value_in_root(root_template: Template) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["DataStack"]["Properties"]["Parameters"]["KmsKeyId"] = {"Fn::ImportValue": "key"}
    assert check_no_exports({"root": bad})


def test_defect_oversized_templates() -> None:
    assert check_sizes({"root": 45_000, "app": 10})
    assert check_sizes({"root": 10, "app": 1_000_000})
    assert check_sizes({"root": 44_999, "app": 999_999}) == []


def test_defect_resource_missing_from_children(
    before_split: list[dict[str, Any]], nested_templates: dict[str, Template]
) -> None:
    bad = copy.deepcopy(nested_templates)
    del bad["data"]["Resources"]["HistoryTable"]
    assert any(v.startswith("HistoryTable:") for v in check_split_parity(before_split, bad))


def test_defect_resource_in_two_children(
    before_split: list[dict[str, Any]], nested_templates: dict[str, Template]
) -> None:
    bad = copy.deepcopy(nested_templates)
    bad["app"]["Resources"]["HistoryTable"] = copy.deepcopy(bad["data"]["Resources"]["HistoryTable"])
    assert any("2 children" in v for v in check_split_parity(before_split, bad))


def test_defect_resource_type_changed(
    before_split: list[dict[str, Any]], nested_templates: dict[str, Template]
) -> None:
    bad = copy.deepcopy(nested_templates)
    bad["messaging"]["Resources"]["HistoryQueue"]["Type"] = "AWS::SNS::Topic"
    assert any(v.startswith("HistoryQueue:") and "type" in v for v in check_split_parity(before_split, bad))


def test_defect_resource_renamed(before_split: list[dict[str, Any]], nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(nested_templates)
    bad["data"]["Resources"]["HistoryTable"]["Properties"]["TableName"] = "tb-renamed"
    assert any(v.startswith("HistoryTable:") and "name" in v for v in check_split_parity(before_split, bad))


def test_defect_removed_resource_comes_back(
    nested_templates: dict[str, Template],
) -> None:
    bad = copy.deepcopy(nested_templates)
    bad["data"]["Resources"]["HistoryBackupVault"] = {"Type": "AWS::Backup::BackupVault"}
    assert any("HistoryBackupVault" in v for v in check_removed_absent(bad))


def test_defect_removed_list_is_what_exempts(
    before_split: list[dict[str, Any]], nested_templates: dict[str, Template]
) -> None:
    extra = [
        *before_split,
        {"logicalId": "ApiWebAcl", "type": "AWS::WAFv2::WebACL", "name": None},
    ]
    assert check_split_parity(extra, nested_templates) == []
    assert check_split_parity(extra, nested_templates, removed=frozenset())


def test_defect_template_url_missing(root_template: Template, templates_dir: Path) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["AppStack"]["Properties"]["TemplateURL"] = "nested/missing.yaml"
    assert any("does not exist" in v for v in check_template_urls(bad, templates_dir))


def test_defect_template_url_not_local(root_template: Template, templates_dir: Path) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["AppStack"]["Properties"]["TemplateURL"] = "https://example.invalid/app.yaml"
    assert any("not a relative local path" in v for v in check_template_urls(bad, templates_dir))


def test_defect_root_points_to_unknown_child(root_template: Template, nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["AppStack"]["Properties"]["TemplateURL"] = "nested/ghost.yaml"
    assert any(
        v.startswith("AppStack: no child template") for v in check_child_parameters_passed(bad, nested_templates)
    )


def test_defect_getatt_on_unknown_child_output_key(
    root_template: Template,
) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["DataStack"]["Properties"]["Parameters"]["KmsKeyId"] = {
        "Fn::GetAtt": ["SecurityStack", "Outputs.KeyId"]
    }
    assert any("KeyId" in v for v in check_getatt_outputs(bad, {}))


def test_defect_each_root_and_child_size_limit() -> None:
    assert check_sizes({"root": 45_001}) == ["root: 45001 bytes is not below 45000"]
    assert check_sizes({"app": 45_001}) == []
    assert len(check_sizes({"root": 1, "a": 2_000_000, "b": 1_000_000})) == 2


def test_defect_getatt_string_form_is_checked(root_template: Template, nested_templates: dict[str, Template]) -> None:
    bad = copy.deepcopy(root_template)
    bad["Resources"]["DataStack"]["Properties"]["Parameters"]["KmsKeyId"] = {
        "Fn::GetAtt": "SecurityStack.Outputs.Missing"
    }
    assert any("Missing" in v for v in check_getatt_outputs(bad, nested_templates))


def test_defect_import_value_in_child_and_export_in_root(
    root_template: Template, nested_templates: dict[str, Template]
) -> None:
    bad_root = copy.deepcopy(root_template)
    first = next(iter(bad_root["Outputs"]))
    bad_root["Outputs"][first]["Export"] = {"Name": "x"}
    assert check_no_exports({"root": bad_root}) == [f"root: output {first} has an Export"]
    bad_child = copy.deepcopy(nested_templates["app"])
    bad_child["Resources"]["Z"] = {"Properties": {"A": {"Fn::ImportValue": "k"}}}
    assert check_no_exports({"app": bad_child}) == ["app: uses Fn::ImportValue"]

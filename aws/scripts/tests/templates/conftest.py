"""Shared fixtures for the CloudFormation template tests.

The loader turns the CloudFormation short-form tags into the long-form
dictionaries, so tests can walk a template as plain data. Offline only.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

NESTED_NAMES = ("security", "messaging", "data", "app")

# Tags whose long form has no "Fn::" prefix.
_PLAIN_TAGS = frozenset({"Ref", "Condition"})


class _CfnLoader(yaml.SafeLoader):
    """Safe YAML loader that understands the CloudFormation short tags."""


def _construct(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    raise yaml.constructor.ConstructorError(None, None, "unsupported node", node.start_mark)


def _tag_constructor(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node) -> Any:
    value = _construct(loader, node)
    if tag_suffix == "GetAtt" and isinstance(value, str):
        # The dotted form "Resource.Attribute" splits at the first dot only,
        # because attribute names such as "Outputs.Key" contain dots.
        value = value.split(".", 1)
    key = tag_suffix if tag_suffix in _PLAIN_TAGS else f"Fn::{tag_suffix}"
    return {key: value}


_CfnLoader.add_multi_constructor("!", _tag_constructor)


def load_cfn(path: str | Path) -> dict[str, Any]:
    """Load a CloudFormation template (YAML or JSON) into long-form dictionaries."""
    with open(path, encoding="utf-8") as handle:
        data = yaml.load(handle, Loader=_CfnLoader)  # noqa: S506  (subclass of SafeLoader)
    if not isinstance(data, dict):
        raise TypeError(f"{path} is not a mapping")
    return data


@pytest.fixture(scope="session")
def cfn_load() -> Callable[[str | Path], dict[str, Any]]:
    return load_cfn


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


@pytest.fixture(scope="session")
def templates_dir(repo_root: Path) -> Path:
    return repo_root / "aws" / "cloudformation" / "templates"


@pytest.fixture(scope="session")
def fixtures_dir(repo_root: Path) -> Path:
    return repo_root / "aws" / "scripts" / "tests" / "fixtures" / "templates"


@pytest.fixture(scope="session")
def root_template(templates_dir: Path) -> dict[str, Any]:
    return load_cfn(templates_dir / "root.yaml")


@pytest.fixture(scope="session")
def nested_templates(templates_dir: Path) -> dict[str, dict[str, Any]]:
    return {name: load_cfn(templates_dir / "nested" / f"{name}.yaml") for name in NESTED_NAMES}


@pytest.fixture(scope="session")
def parameter_files(repo_root: Path) -> dict[str, dict[str, Any]]:
    folder = repo_root / "aws" / "cloudformation" / "parameters"
    result: dict[str, dict[str, Any]] = {}
    for env in ("dev", "prod"):
        path = folder / f"{env}-us-east-2.json"
        result[env] = json.loads(path.read_text(encoding="utf-8"))
    return result

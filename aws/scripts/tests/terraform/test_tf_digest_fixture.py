"""The CONFIG_DIGEST fixture of the functions component test equals the CloudFormation build digest."""

from __future__ import annotations

import re
from pathlib import Path

import cfn_build

COMPONENT_TEST = Path("modules/components/functions/tests/functions.tftest.hcl")
DIGEST_LITERAL = re.compile(r'output\.config_digest == "([0-9a-f]{10})"')


def _variable(text: str, name: str) -> str:
    match = re.search(rf'^\s*{name}\s*=\s*"([^"]*)"', text, re.MULTILINE)
    assert match, f"{name} not found in the component test"
    return match.group(1)


def test_fixture_digest_is_what_the_build_script_computes(tree_root: Path) -> None:
    text = (tree_root / COMPONENT_TEST).read_text(encoding="utf-8")
    parameters = {
        "EnvironmentType": _variable(text, "env_type"),
        "Context": _variable(text, "context"),
        "StrippedRegion": _variable(text, "region_code"),
        "CorsAllowOrigin": _variable(text, "cors_allow_origin"),
        "EnableXRay": "true",
        "PermissionsBoundaryName": _variable(text, "permissions_boundary_name"),
    }
    variables = {
        "COGNITO_USER_POOL_ID": _variable(text, "cognito_user_pool_id"),
        "COGNITO_APP_CLIENT_ID": _variable(text, "cognito_app_client_id"),
    }
    expected = cfn_build.compute_digest(parameters, variables)
    assert "enable_xray               = true" in text
    assert set(DIGEST_LITERAL.findall(text)) == {expected}


def test_fixture_digest_changes_when_one_input_differs(tree_root: Path) -> None:
    text = (tree_root / COMPONENT_TEST).read_text(encoding="utf-8")
    literal = DIGEST_LITERAL.search(text)
    assert literal
    changed = cfn_build.compute_digest(
        {
            "EnvironmentType": "dev",
            "Context": "demo",
            "StrippedRegion": "useast2",
            "CorsAllowOrigin": "https://other.example.com",
            "EnableXRay": "true",
            "PermissionsBoundaryName": "iamp-useast2-baseline-boundary-org",
        },
        {"COGNITO_USER_POOL_ID": "us-east-2_Example1", "COGNITO_APP_CLIENT_ID": "exampleclient0123"},
    )
    assert changed != literal.group(1)

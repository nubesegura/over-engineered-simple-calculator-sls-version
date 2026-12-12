"""Assembly of the root stack parameters and stack tags for one environment.

Static values and tags come from `cloudformation/parameters/<env>-us-east-2.json`. Three values
come from the environment at run time (`SUPPORT_EMAIL`, `COGNITO_USER_POOL_ID`,
`COGNITO_APP_CLIENT_ID`) and, in prod only, the regional web ACL ARN is read from the SSM name in
the stack registry. Nothing is printed except `::add-mask::` lines (emitted first, for every
value that holds an id or an address) and the summary line of a prod without web ACL.

Every refusal names a variable, a parameter or an error code, never a value.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from iac_common import (
    CLOUDFORMATION_ROOT,
    ClientFactory,
    Emit,
    ScriptError,
    error_code,
    mask_line,
    read_json_object,
    require_environment,
)

# Variable -> parameter of the root template. Order is the order of the mask lines.
RUN_TIME_VALUES = {
    "SUPPORT_EMAIL": "SupportEmail",
    "COGNITO_USER_POOL_ID": "CognitoUserPoolId",
    "COGNITO_APP_CLIENT_ID": "CognitoAppClientId",
}
EXAMPLE_ALERT_ADDRESS = "alerts-dev@example.com"
REQUIRED_TAGS = ("team-owner", "project-name", "app-name", "repo-name", "env-type")
WEB_ACL_ARN = re.compile(r"^arn:aws:wafv2:us-east-2:[0-9]{12}:regional/webacl/.+$")
NO_WAF_SUMMARY = "prod without WAF (APIGW-10-PROD-WAF)"


@dataclass(frozen=True)
class Assembly:
    """Parameters and tags for the root change set, and lines for the job summary."""

    parameters: dict[str, str]
    tags: dict[str, str]
    summary: list[str]


def _samconfig_region(root: Path, env: str) -> str:
    try:
        data = tomllib.loads((root / "samconfig.toml").read_text(encoding="utf-8"))
        return str(data[env]["global"]["parameters"]["region"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ScriptError(f"cannot read the region of {env} from samconfig.toml") from exc


def _check_region(environ: Mapping[str, str], root: Path, env: str, stripped: str) -> None:
    runner_region = environ.get("AWS_REGION", "").strip()
    if not runner_region:
        raise ScriptError("AWS_REGION is empty")
    if runner_region != _samconfig_region(root, env):
        raise ScriptError("region mismatch: AWS_REGION differs from the samconfig.toml region")
    if runner_region.replace("-", "") != stripped:
        raise ScriptError("region mismatch: AWS_REGION differs from StrippedRegion")


def _run_time_values(environ: Mapping[str, str]) -> dict[str, str]:
    values = {name: environ.get(name, "").strip() for name in RUN_TIME_VALUES}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ScriptError(f"empty or missing: {', '.join(missing)}")
    if values["SUPPORT_EMAIL"].casefold() == EXAMPLE_ALERT_ADDRESS:
        raise ScriptError("SUPPORT_EMAIL is the example alert address of the template")
    return values


def _web_acl_arn(
    env: str, stacks: Mapping[str, Any], factory: ClientFactory, emit: Emit, region: str
) -> tuple[str, list[str]]:
    """The regional web ACL ARN of prod, or empty (with a summary line) when none is published."""
    if env != "prod":
        return "", []
    name = (stacks.get("webAclArnParameter") or {}).get("prod") or ""
    if not name:
        emit(NO_WAF_SUMMARY)
        return "", [NO_WAF_SUMMARY]
    try:
        value = str(factory("ssm", region).get_parameter(Name=name)["Parameter"]["Value"])
    except ClientError as exc:
        if error_code(exc) == "ParameterNotFound":
            emit(NO_WAF_SUMMARY)
            return "", [NO_WAF_SUMMARY]
        raise ScriptError(f"cannot read WebAclArn: {error_code(exc) or 'ClientError'}") from exc
    except (BotoCoreError, KeyError) as exc:
        raise ScriptError(f"cannot read WebAclArn: {type(exc).__name__}") from exc
    emit(mask_line(value))
    if not WEB_ACL_ARN.match(value):
        raise ScriptError("WebAclArn is not a regional web ACL ARN of us-east-2")
    return value, []


def _tags(parameter_file: Mapping[str, Any], env: str) -> dict[str, str]:
    tags = parameter_file.get("Tags")
    if not isinstance(tags, dict):
        raise ScriptError("the parameter file has no Tags object")
    missing = [name for name in REQUIRED_TAGS if not tags.get(name)]
    if missing:
        raise ScriptError(f"missing tags: {', '.join(missing)}")
    if tags["env-type"] != env:
        raise ScriptError(f"tag env-type must be {env}")
    return {name: str(value) for name, value in tags.items()}


def assemble(
    env: str,
    *,
    environ: Mapping[str, str],
    factory: ClientFactory,
    emit: Emit,
    cloudformation_root: Path = CLOUDFORMATION_ROOT,
) -> Assembly:
    """Validate the run-time inputs and return the parameters and tags of one environment."""
    # Masks first: whatever happens next, no later line can leak these values.
    for variable in RUN_TIME_VALUES:
        value = environ.get(variable, "").strip()
        if value:
            emit(mask_line(value))
    require_environment(env)
    values = _run_time_values(environ)

    stacks = read_json_object(cloudformation_root / "templates" / "stacks.json", "stack registry")
    entry = stacks.get("environments", {}).get(env) or {}
    parameter_file = read_json_object(cloudformation_root / str(entry.get("parameters", "")), "parameter file")
    file_parameters = parameter_file.get("Parameters")
    if not isinstance(file_parameters, dict):
        raise ScriptError("the parameter file has no Parameters object")
    _check_region(environ, cloudformation_root, env, str(file_parameters.get("StrippedRegion")))
    tags = _tags(parameter_file, env)

    web_acl, summary = _web_acl_arn(env, stacks, factory, emit, str(entry.get("region", "")))
    parameters = {name: str(value) for name, value in file_parameters.items()}
    for variable, parameter in RUN_TIME_VALUES.items():
        parameters[parameter] = values[variable]
    parameters["WebAclArn"] = web_acl
    return Assembly(parameters=parameters, tags=tags, summary=summary)

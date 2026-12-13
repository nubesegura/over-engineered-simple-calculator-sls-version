"""Helpers shared by the CloudFormation deploy scripts.

Nothing here reads credentials or prints a value: clients, the command runner and the output
function are injected by the callers, so the scripts run against fakes in tests.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

AWS_ROOT = Path(__file__).resolve().parents[1]
CLOUDFORMATION_ROOT = AWS_ROOT / "cloudformation"
STACKS_FILE = CLOUDFORMATION_ROOT / "templates" / "stacks.json"
PARAMETERS_DIR = CLOUDFORMATION_ROOT / "parameters"
SAMCONFIG_FILE = CLOUDFORMATION_ROOT / "samconfig.toml"
ENVIRONMENTS = ("dev", "prod")

# (service name, region) -> client. Tests pass a factory that returns fakes.
ClientFactory = Callable[[str, str], Any]
# Runs one command and returns its result. Tests pass a fake that records the commands.
Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]
# Writes one line of output. Tests collect the lines.
Emit = Callable[[str], None]

RUNNER_TIMEOUT_SECONDS = 1800
_ACCOUNT_ID = re.compile(r"\b\d{12}\b")
_ARN = re.compile(r"arn:aws[a-z-]*:\S*")
_S3_URI = re.compile(r"s3://\S*")
_S3_HTTPS_URL = re.compile(r"https?://(?:[\w.-]+\.)?s3[\w.-]*\.amazonaws\.com(?:\.cn)?\S*")


class ScriptError(Exception):
    """A script refused or failed; the message names the cause and never holds a value."""


def default_runner(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell, capturing its output, with a bounded time.

    A timeout or a missing binary becomes a ScriptError that names the tool only: the argument
    list can hold a bucket name and is never echoed.
    """
    tool = Path(command[0]).name if command else "command"
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=RUNNER_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise ScriptError(f"{tool} timed out") from exc
    except OSError as exc:
        raise ScriptError(f"{tool} could not be run ({type(exc).__name__})") from exc


def make_client_factory(profile: str | None = None) -> ClientFactory:
    """Real boto3 clients with bounded timeouts and standard retries."""
    session = boto3.Session(profile_name=profile)
    config = Config(
        retries={"mode": "standard", "max_attempts": 5},
        connect_timeout=5,
        read_timeout=60,
    )

    def factory(service: str, region: str) -> Any:
        return session.client(service, region_name=region, config=config)

    return factory


def error_code(exc: ClientError) -> str:
    """The AWS error code of a ClientError, or an empty string."""
    return str(exc.response.get("Error", {}).get("Code", ""))


def aws_error(exc: ClientError | BotoCoreError) -> str:
    """The error code of a ClientError or the class name of another botocore error; never the message."""
    if isinstance(exc, ClientError):
        return error_code(exc) or "ClientError"
    return type(exc).__name__


def read_json_object(path: Path, what: str) -> dict[str, Any]:
    """A JSON file that must hold an object; the error names the file, not its content."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScriptError(f"cannot read {what} ({path.name}): {type(exc).__name__}") from exc
    if not isinstance(data, dict):
        raise ScriptError(f"{what} ({path.name}) is not a JSON object")
    return data


def require_environment(env: str) -> None:
    """Fail with a named error for an environment that is not dev or prod."""
    if env not in ENVIRONMENTS:
        raise ScriptError(f"unknown environment '{env}' (expected one of {', '.join(ENVIRONMENTS)})")


def mask_line(value: str) -> str:
    """The workflow command that hides a value from the logs."""
    return f"::add-mask::{value}"


def print_line(line: str) -> None:
    """Print one line at once: a mask command must reach the runner before any line it hides."""
    print(line, flush=True)


def redact(text: str, hidden: tuple[str, ...] = ()) -> str:
    """Hide the given values, ARNs, S3 URLs and any 12-digit number in text that comes from another tool."""
    for value in hidden:
        if value:
            text = text.replace(value, "***")
    for pattern in (_ARN, _S3_URI, _S3_HTTPS_URL):
        text = pattern.sub("***", text)
    return _ACCOUNT_ID.sub("************", text)

#!/usr/bin/env python3
"""Offline build of the templates: code packages, build copy and configuration digest.

1. Builds the dependency layer and the service packages into the folders that the application
   template references (`aws/.build/layers/<name>` and `aws/.build/lambdas/<service>`), by running
   `build_layer.py` and `package_lambda.py`.
2. Copies the templates to `aws/.build/templates`. The copy sits at the same depth as the original
   under `aws/`, so the relative `CodeUri` and `ContentUri` paths still resolve to the outputs.
3. Writes the configuration digest into the copy of the application template. The digest is the
   first 10 hex characters of the SHA-256 of the canonical JSON of the function-affecting values of
   the environment, so a change of one of them publishes a new function version.

The next build overwrites the copy: build the environment that is about to be packaged.

Usage (repository root; the Cognito values come from the environment, never from arguments):

    COGNITO_USER_POOL_ID=... COGNITO_APP_CLIENT_ID=... python aws/scripts/cfn_build.py --env dev

Exit codes: 0 done; 1 refused or failed (the message names the cause, never a value).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from iac_common import (
    AWS_ROOT,
    Emit,
    Runner,
    ScriptError,
    default_runner,
    print_line,
    read_json_object,
    redact,
    require_environment,
)

PLACEHOLDER = "CONFIG_DIGEST_PLACEHOLDER"
DIGEST_LENGTH = 10
STDERR_TAIL_LINES = 50
BUILD_ROOT = Path(".build")
TEMPLATES_COPY = BUILD_ROOT / "templates"

# Values of the parameter file that reach a function property (environment variable, tracing,
# role boundary, resource names). Values that come from nested stack outputs change only when a
# resource is replaced, which the change set guard refuses.
DIGEST_PARAMETERS = (
    "EnvironmentType",
    "Context",
    "StrippedRegion",
    "CorsAllowOrigin",
    "EnableXRay",
    "PermissionsBoundaryName",
)
# Parameter of the template -> variable that holds it at run time.
DIGEST_VARIABLES = {
    "CognitoUserPoolId": "COGNITO_USER_POOL_ID",
    "CognitoAppClientId": "COGNITO_APP_CLIENT_ID",
}

_LAYER_REFERENCE = re.compile(r"ContentUri:\s*\S*\.build/layers/([\w.-]+)")
_SERVICE_REFERENCE = re.compile(r"CodeUri:\s*\S*\.build/lambdas/([\w.-]+)")


@dataclass(frozen=True)
class BuildResult:
    """Where the build copy is and the digest that was written into it."""

    templates_dir: Path
    digest: str


def compute_digest(parameters: Mapping[str, str], variables: Mapping[str, str]) -> str:
    """First 10 hex of the SHA-256 of the canonical JSON of the function-affecting values."""
    inputs: dict[str, str] = {}
    for name in DIGEST_PARAMETERS:
        value = parameters.get(name)
        if value is None or str(value) == "":
            raise ScriptError(f"missing digest input: parameter {name}")
        inputs[name] = str(value)
    for name, variable in DIGEST_VARIABLES.items():
        value = variables.get(variable, "")
        if not value:
            raise ScriptError(f"missing digest input: variable {variable}")
        inputs[name] = value
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:DIGEST_LENGTH]


def _read_text(path: Path, what: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScriptError(f"cannot read {what} ({path.name}): {type(exc).__name__}") from exc


def _run(runner: Runner, command: list[str], emit: Emit) -> None:
    """Run one build sub-step; on failure show the tail of its stderr (these steps handle no secrets)."""
    result = runner(command)
    if result.returncode != 0:
        tail = redact("\n".join((result.stderr or "").splitlines()[-STDERR_TAIL_LINES:]))
        if tail.strip():
            emit(tail)
        raise ScriptError(f"{Path(command[1]).name} failed (exit {result.returncode})")


def build(
    env: str,
    *,
    environ: Mapping[str, str],
    runner: Runner,
    emit: Emit,
    aws_root: Path = AWS_ROOT,
    python: str = sys.executable,
) -> BuildResult:
    """Run the whole build for one environment and return the build copy and its digest."""
    require_environment(env)
    cloudformation = aws_root / "cloudformation"
    stacks = read_json_object(cloudformation / "templates" / "stacks.json", "stack registry")
    entry = stacks.get("environments", {}).get(env)
    if not isinstance(entry, dict) or "parameters" not in entry:
        raise ScriptError(f"environment '{env}' is not in the stack registry")
    parameters_file = read_json_object(cloudformation / entry["parameters"], "parameter file")
    parameters = parameters_file.get("Parameters")
    if not isinstance(parameters, dict):
        raise ScriptError("the parameter file has no Parameters object")

    # Inputs are validated before the slow steps, so a missing value fails at once.
    digest = compute_digest(parameters, environ)

    source = cloudformation / "templates"
    app_text = _read_text(source / "nested" / "app.yaml", "application template")
    layers = _LAYER_REFERENCE.findall(app_text)
    services = _SERVICE_REFERENCE.findall(app_text)
    if not layers or not services:
        raise ScriptError("the application template references no layer or service package")
    if PLACEHOLDER not in app_text:
        raise ScriptError(f"{PLACEHOLDER} not found in the application template")

    scripts = aws_root / "scripts"
    for layer in dict.fromkeys(layers):
        requirements = aws_root / "src" / "requirements.txt"
        _run(runner, [python, str(scripts / "build_layer.py"), layer, str(requirements)], emit)
    for service in dict.fromkeys(services):
        _run(runner, [python, str(scripts / "package_lambda.py"), service], emit)

    target = aws_root / TEMPLATES_COPY
    built = target / "nested" / "app.yaml"
    try:
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(source, target)
        built.write_bytes(app_text.replace(PLACEHOLDER, digest).encode("utf-8"))
    except OSError as exc:
        raise ScriptError(f"cannot write the build copy: {type(exc).__name__}") from exc
    emit(f"Build ready for {env}: templates copied, configuration digest {digest}")
    return BuildResult(templates_dir=target, digest=digest)


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Runner = default_runner,
    aws_root: Path = AWS_ROOT,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--env", required=True, help="dev or prod")
    args = parser.parse_args(argv)
    try:
        build(
            args.env,
            environ=os.environ if environ is None else environ,
            runner=runner,
            emit=print_line,
            aws_root=aws_root,
        )
    except ScriptError as exc:
        print(f"build refused: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        # Safety net: no traceback, and no message or arguments, can reach the job log.
        print(f"build failed: unexpected {type(exc).__name__} in the build step", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

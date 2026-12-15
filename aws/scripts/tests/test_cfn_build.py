"""Offline build: layer and service packaging, build copy of the templates, configuration digest."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

import cfn_build
from fakes import FakeRunner, Output, completed
from iac_common import ScriptError

REAL_CLOUDFORMATION = Path(__file__).resolve().parents[2] / "cloudformation"
USER_POOL = "pool-fake-value"
APP_CLIENT = "client-fake-value"
SERVICES = [
    "calc-add",
    "calc-sub",
    "calc-mul",
    "calc-div",
    "history-writer",
    "history-reader",
]


@pytest.fixture
def aws_root(tmp_path: Path) -> Path:
    """A copy of the real templates and parameter files under a temporary aws/ folder."""
    root = tmp_path / "aws"
    shutil.copytree(REAL_CLOUDFORMATION, root / "cloudformation")
    return root


@pytest.fixture
def environ() -> dict[str, str]:
    return {"COGNITO_USER_POOL_ID": USER_POOL, "COGNITO_APP_CLIENT_ID": APP_CLIENT}


def build(
    aws_root: Path,
    environ: dict[str, str],
    env: str = "dev",
    runner: FakeRunner | None = None,
    out: Output | None = None,
) -> cfn_build.BuildResult:
    return cfn_build.build(
        env,
        environ=environ,
        runner=runner or FakeRunner(),
        emit=out or Output(),
        aws_root=aws_root,
        python="python-under-test",
    )


def app_text(aws_root: Path) -> Path:
    return aws_root / "cloudformation" / "templates" / "nested" / "app.yaml"


def test_commands_run_layer_first_then_each_service(aws_root: Path, environ: dict[str, str]) -> None:
    runner = FakeRunner()
    build(aws_root, environ, runner=runner)
    scripts = aws_root / "scripts"
    requirements = aws_root / "src" / "requirements.txt"
    assert runner.commands[0] == [
        "python-under-test",
        str(scripts / "build_layer.py"),
        "base",
        str(requirements),
    ]
    assert runner.commands[1:] == [["python-under-test", str(scripts / "package_lambda.py"), name] for name in SERVICES]


def test_build_copy_keeps_the_relative_depth_of_the_outputs(aws_root: Path, environ: dict[str, str]) -> None:
    result = build(aws_root, environ)
    app = result.templates_dir / "nested" / "app.yaml"
    text = app.read_text(encoding="utf-8")
    targets = {
        (app.parent / line.split(": ", 1)[1].strip()).resolve()
        for line in text.splitlines()
        if line.strip().startswith(("CodeUri:", "ContentUri:"))
    }
    expected = {(aws_root / ".build" / "lambdas" / name).resolve() for name in SERVICES}
    expected.add((aws_root / ".build" / "layers" / "base").resolve())
    assert targets == expected
    assert (result.templates_dir / "root.yaml").is_file()
    assert (result.templates_dir / "nested" / "security.yaml").is_file()


def test_digest_is_the_first_ten_hex_of_the_canonical_json_hash(aws_root: Path, environ: dict[str, str]) -> None:
    result = build(aws_root, environ)
    values = json.loads((aws_root / "cloudformation" / "parameters" / "dev-us-east-2.json").read_text())["Parameters"]
    inputs = {name: values[name] for name in cfn_build.DIGEST_PARAMETERS}
    inputs["CognitoUserPoolId"] = USER_POOL
    inputs["CognitoAppClientId"] = APP_CLIENT
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":"))
    assert result.digest == hashlib.sha256(canonical.encode()).hexdigest()[:10]
    assert len(result.digest) == 10


def test_digest_literal_replaces_the_placeholder_in_the_copy_only(aws_root: Path, environ: dict[str, str]) -> None:
    result = build(aws_root, environ)
    built = (result.templates_dir / "nested" / "app.yaml").read_text(encoding="utf-8")
    assert f"CONFIG_DIGEST: {result.digest}" in built
    assert cfn_build.PLACEHOLDER not in built
    assert cfn_build.PLACEHOLDER in app_text(aws_root).read_text(encoding="utf-8")


def test_digest_is_stable_for_equal_inputs(aws_root: Path, environ: dict[str, str]) -> None:
    assert build(aws_root, environ).digest == build(aws_root, environ).digest


def test_digest_changes_when_one_environment_value_changes(aws_root: Path, environ: dict[str, str]) -> None:
    first = build(aws_root, environ).digest
    changed = {**environ, "COGNITO_APP_CLIENT_ID": "another-client"}
    assert build(aws_root, changed).digest != first


def test_digest_changes_when_one_parameter_file_value_changes(aws_root: Path, environ: dict[str, str]) -> None:
    first = build(aws_root, environ).digest
    path = aws_root / "cloudformation" / "parameters" / "dev-us-east-2.json"
    data = json.loads(path.read_text())
    data["Parameters"]["CorsAllowOrigin"] = "https://other.invalid"
    path.write_text(json.dumps(data))
    assert build(aws_root, environ).digest != first


def test_digest_differs_between_environments(aws_root: Path, environ: dict[str, str]) -> None:
    assert build(aws_root, environ, "dev").digest != build(aws_root, environ, "prod").digest


def test_missing_placeholder_fails_and_names_it(aws_root: Path, environ: dict[str, str]) -> None:
    path = app_text(aws_root)
    path.write_text(
        path.read_text(encoding="utf-8").replace(cfn_build.PLACEHOLDER, "fixed"),
        encoding="utf-8",
    )
    with pytest.raises(ScriptError, match="CONFIG_DIGEST_PLACEHOLDER"):
        build(aws_root, environ)


@pytest.mark.parametrize("variable", ["COGNITO_USER_POOL_ID", "COGNITO_APP_CLIENT_ID"])
def test_missing_input_value_fails_naming_the_variable_only(
    aws_root: Path, environ: dict[str, str], variable: str
) -> None:
    environ[variable] = ""
    with pytest.raises(ScriptError) as raised:
        build(aws_root, environ)
    message = str(raised.value)
    assert variable in message
    assert USER_POOL not in message
    assert APP_CLIENT not in message


def test_missing_parameter_file_value_fails_naming_it(aws_root: Path, environ: dict[str, str]) -> None:
    path = aws_root / "cloudformation" / "parameters" / "dev-us-east-2.json"
    data = json.loads(path.read_text())
    del data["Parameters"]["EnableXRay"]
    path.write_text(json.dumps(data))
    with pytest.raises(ScriptError, match="EnableXRay"):
        build(aws_root, environ)


def test_unknown_environment_fails_before_any_command(aws_root: Path, environ: dict[str, str]) -> None:
    runner = FakeRunner()
    with pytest.raises(ScriptError, match="staging"):
        build(aws_root, environ, "staging", runner=runner)
    assert runner.commands == []


def test_a_failing_command_stops_the_build_without_printing_its_output(aws_root: Path, environ: dict[str, str]) -> None:
    runner = FakeRunner()
    runner.results = [completed(0), completed(1, stderr=f"secret {USER_POOL}")]
    out = Output()
    with pytest.raises(ScriptError, match=r"package_lambda\.py.*exit 1") as raised:
        build(aws_root, environ, runner=runner, out=out)
    assert USER_POOL not in str(raised.value)
    assert len(runner.commands) == 2


def test_nothing_that_holds_an_input_is_printed(aws_root: Path, environ: dict[str, str]) -> None:
    out = Output()
    build(aws_root, environ, out=out)
    assert USER_POOL not in out.text
    assert APP_CLIENT not in out.text


def test_missing_templates_fail_with_a_named_error(tmp_path: Path, environ: dict[str, str]) -> None:
    with pytest.raises(ScriptError):
        build(tmp_path / "aws", environ)


def test_main_builds_with_the_environment_variables(
    aws_root: Path, environ: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = cfn_build.main(
        ["--env", "dev"],
        environ=environ,
        runner=FakeRunner(),
        aws_root=aws_root,
    )
    assert code == 0
    assert "digest" in capsys.readouterr().out


def test_main_reports_a_refusal_with_exit_code_one(aws_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cfn_build.main(["--env", "dev"], environ={}, runner=FakeRunner(), aws_root=aws_root)
    assert code == 1
    assert "COGNITO_USER_POOL_ID" in capsys.readouterr().err

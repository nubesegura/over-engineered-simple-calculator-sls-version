"""Tests of `tf_deploy.py deploy` (fake runner, no Terraform, no AWS)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

import tf_deploy
from fakes import client_error, completed

CREATE = {
    "resource_changes": [{"type": "aws_sqs_queue", "address": "aws_sqs_queue.q", "change": {"actions": ["create"]}}]
}
UPDATE = {
    "resource_changes": [{"type": "aws_sqs_queue", "address": "aws_sqs_queue.q", "change": {"actions": ["update"]}}]
}
BAD = {
    "resource_changes": [
        {"type": "aws_dynamodb_table", "address": "module.table.x", "change": {"actions": ["delete", "create"]}}
    ]
}
OUTPUTS = {
    "api_base_url": {"value": "https://api.example.test"},
    "api_regional_domain_name": {"value": "d.example.test"},
    "api_id": {"value": "abc"},
    "Bucket": {"value": "secret-bucket-name"},
}


class Fake:
    def __init__(self, plan: Mapping[str, object] = CREATE, bad_unit: str = "", stderr: str = "") -> None:
        self.plan, self.bad_unit, self.stderr = plan, bad_unit, stderr
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        unit, sub = Path(command[2]).name, next(a for a in command[3:] if not a.startswith("--"))
        if self.stderr and sub == "plan":
            return completed(returncode=1, stderr=self.stderr)
        if sub == "show":
            return completed(stdout=json.dumps(BAD if unit == self.bad_unit else self.plan))
        return completed(stdout=json.dumps(OUTPUTS) if sub == "output" else "human plan")

    def subs(self) -> list[str]:
        return [next(a for a in c[3:] if not a.startswith("--")) for c in self.commands]


def run(fake: Fake, tmp_path: Path, mode: str = "deploy", **env: str) -> tuple[int, list[str]]:
    lines: list[str] = []
    environ = {"RUNNER_TEMP": str(tmp_path / "tmp"), "GITHUB_STEP_SUMMARY": str(tmp_path / "sum.md"), **env}
    (tmp_path / "tmp").mkdir(exist_ok=True)
    code = tf_deploy.main(
        ["deploy", "--env", "dev", "--mode", mode],
        environ=environ,
        runner=fake,
        emit=lines.append,
        environments_root=tmp_path,
    )
    return code, lines


def test_units_in_order_apply_after_guard_outputs_reduced_first_run(tmp_path: Path) -> None:
    fake = Fake()
    code, lines = run(fake, tmp_path)
    assert code == 0
    units = [Path(c[2]).name for c in fake.commands if "apply" in c]
    assert units == [u.path.rsplit("/", 1)[1] for u in tf_deploy.UNIT_ORDER]
    for unit in {Path(c[2]).name for c in fake.commands}:
        own = [s for c, s in zip(fake.commands, fake.subs(), strict=True) if Path(c[2]).name == unit]
        assert own[:3] == ["plan", "show", "apply"] or unit == "api"
    out = "\n".join(lines) + (tmp_path / "sum.md").read_text(encoding="utf-8")
    assert "ApiBaseUrl=https://api.example.test" in out and "d.example.test" not in out
    assert "ApiId" not in out and "secret-bucket-name" not in out
    assert tf_deploy.FIRST_RUN_LINE in out


def test_guard_refusal_stops_before_apply_and_names_address(tmp_path: Path) -> None:
    fake = Fake(bad_unit="messaging")
    code, lines = run(fake, tmp_path)
    assert code == 1 and "module.table.x" in lines[-1]
    assert fake.subs().count("apply") == 1


def test_review_only_never_applies_and_marks_preview(tmp_path: Path) -> None:
    fake = Fake()
    code, lines = run(fake, tmp_path, "review-only", TG_ALLOW_MOCKS="true")
    assert code == 0 and "apply" not in fake.subs() and "output" not in fake.subs()
    assert all("(preview)" in line for line in lines)


def test_plan_files_only_under_runner_temp(tmp_path: Path) -> None:
    fake = Fake()
    run(fake, tmp_path)
    plans = [a for c in fake.commands for a in c if a.startswith("-out=")]
    assert plans and all(p.startswith(f"-out={tmp_path / 'tmp'}") for p in plans)
    assert not list((tmp_path / "tmp").iterdir())


@pytest.mark.parametrize("name", ["TG_ALLOW_MOCKS", "TG_PROTECTION_OVERRIDE"])
def test_deploy_refuses_mocks_and_override(tmp_path: Path, name: str) -> None:
    fake = Fake()
    code, lines = run(fake, tmp_path, **{name: "true"})
    assert code == 1 and name in lines[-1] and not fake.commands


def test_error_line_is_redacted(tmp_path: Path) -> None:
    err = "│ Error: denied for a@b.io in 123456789012 on arn:aws:iam::123456789012:role/x\n│ more"
    code, lines = run(Fake(stderr=err), tmp_path)
    assert code == 1
    assert not any(t in lines[-1] for t in ("@", "123456789012", "arn:aws")) and "denied" in lines[-1]


def test_terragrunt_error_falls_back_to_the_cause_line(tmp_path: Path) -> None:
    err = (
        "12:00:01.123 ERROR  error occurred:\n\n"
        '* resolving dependency "security" outputs: /work/x/dev/security detected no outputs\n'
    )
    code, lines = run(Fake(stderr=err), tmp_path)
    assert code == 1 and "detected no outputs" in lines[-1] and "/work" not in lines[-1]
    inline = "12:00:01 ERROR  error occurred: dependency x detected no outputs\n\nIf this dependency is read\n"
    _, lines = run(Fake(stderr=inline), tmp_path)
    assert "detected no outputs" in lines[-1] and "If this" not in lines[-1]


def test_state_lock_error_maps_to_baseline_message(tmp_path: Path) -> None:
    code, lines = run(Fake(stderr="Error: Error acquiring the state lock: AccessDenied"), tmp_path)
    assert code == 1 and "owner action: account baseline" in lines[-1]


def test_update_plan_is_not_first_run(tmp_path: Path) -> None:
    _, lines = run(Fake(plan=UPDATE), tmp_path)
    assert tf_deploy.FIRST_RUN_LINE not in lines


# post-deploy ------------------------------------------------------------------------------------------
MANIFEST = {"layer-base": "L=", "calc-add": "A=", "calc-sub": "B="}
FUNCTIONS = {"calc-add": {"function_name": "fn-add"}, "calc-sub": {"function_name": "fn-sub"}}
WARNING = {
    "type": "diagnostic",
    "diagnostic": {"severity": "warning", "summary": "Check block assertion failed", "detail": "Key is off"},
}


class PostRunner:
    def __init__(self, stream: str = "") -> None:
        self.stream = stream

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        unit = Path(command[2]).name
        if "-refresh-only" in command:
            return completed(stdout=self.stream if unit == "data" else '{"type":"version"}\n')
        outputs = {
            "functions": {
                "functions": {"value": FUNCTIONS},
                "layer_version_arn": {"value": "arn:aws:lambda:x:1:layer:l:1"},
            },
            "messaging": {"error_topic_arn": {"value": "arn:aws:sns:x:1:t"}},
            "api": {"api_id": {"value": "abc"}},
        }
        return completed(stdout=json.dumps(outputs[unit]))


class PostLambda:
    def __init__(self, live: str = "A=", layer: str = "L=", drift: bool = False) -> None:
        self.live, self.layer, self.drift = live, layer, drift

    def get_function_configuration(self, FunctionName: str, Qualifier: str | None = None) -> dict[str, object]:
        return {
            "Timeout": 3 if self.drift and Qualifier else 4,
            "CodeSha256": self.live if FunctionName == "fn-add" else "B=",
        }

    def get_layer_version_by_arn(self, Arn: str) -> dict[str, object]:
        return {"Content": {"CodeSha256": self.layer}}


class PostSns:
    def __init__(self, arn: str = "subscription-arn") -> None:
        self.arn = arn

    def list_subscriptions_by_topic(self, TopicArn: str) -> dict[str, object]:
        return {"Subscriptions": [{"Protocol": "email", "Endpoint": "me@private.io", "SubscriptionArn": self.arn}]}


class PostWaf:
    def get_web_acl_for_resource(self, ResourceArn: str) -> dict[str, object]:
        raise client_error("WAFNonexistentItemException")


def post(tmp_path: Path, stream: str = "", env: str = "dev", **clients: Any) -> tuple[int, list[str]]:
    (tmp_path / ".build" / "terraform").mkdir(parents=True, exist_ok=True)
    manifest = {"artifacts": {n: {"object_sha256": h, "key": "secret-key"} for n, h in MANIFEST.items()}}
    (tmp_path / ".build" / "terraform" / f"artifacts-{env}.json").write_text(json.dumps(manifest), encoding="utf-8")
    services = {"lambda": PostLambda(), "sns": PostSns(), "wafv2": PostWaf(), **clients}
    lines: list[str] = []
    code = tf_deploy.main(
        ["post-deploy", "--env", env],
        runner=PostRunner(stream),
        emit=lines.append,
        environ={},
        environments_root=tmp_path,
        factory=lambda service, region: services[service],
        aws_root=tmp_path,
    )
    return code, lines


def test_post_deploy_passes_and_prints_no_endpoint_or_arn(tmp_path: Path) -> None:
    code, lines = post(tmp_path, env="prod")
    out = "\n".join(lines)
    assert code == 0 and "aliases match" in out and "CodeSha256 equals" in out and "no WAF" in out
    assert "email Confirmed" in out and not any(t in out for t in ("private.io", "arn:", "secret-key"))


@pytest.mark.parametrize(
    ("stream", "clients", "message"),
    [
        (json.dumps(WARNING), {}, "data: Check block assertion failed"),
        ("", {"lambda": PostLambda(drift=True)}, "live differs from $LATEST"),
        ("", {"lambda": PostLambda(live="X=")}, "differs from the manifest: calc-add"),
        ("", {"lambda": PostLambda(layer="X=")}, "differs from the manifest: layer-base"),
    ],
)
def test_post_deploy_fails_each_check(tmp_path: Path, stream: str, clients: dict[str, Any], message: str) -> None:
    code, lines = post(tmp_path, stream, **clients)
    assert code == 1 and message in lines[-1]


def test_a_pending_subscription_is_a_warning_not_a_failure(tmp_path: Path) -> None:
    code, lines = post(tmp_path, sns=PostSns("PendingConfirmation"))
    assert code == 0 and "warning: confirm the e-mail" in "\n".join(lines)


@pytest.mark.parametrize(
    ("env", "value", "message"),
    [
        ("prod", f"passed:{'a' * 16}:{'b' * 12}", ""),
        ("dev", "", ""),
        ("prod", f"passed:{'c' * 16}:{'b' * 12}", "another guard version"),
        ("prod", "", "is blocked"),
        ("prod", "passed:abc", "is blocked"),
    ],
)
def test_the_guard_gate_needs_the_matching_rehearsal_in_prod(
    monkeypatch: pytest.MonkeyPatch, env: str, value: str, message: str
) -> None:
    monkeypatch.setattr(tf_deploy, "guard_digest", lambda: "a" * 16)
    lines: list[str] = []
    code = tf_deploy.main(["gate", "--env", env], environ={"PROD_TF_GUARD_REHEARSAL": value}, emit=lines.append)
    assert code == (1 if message else 0)
    assert message in "".join(lines)
    assert value == "" or value not in "".join(lines)


def test_the_api_outputs_are_handed_to_github_output(tmp_path: Path) -> None:
    out = tmp_path / "out.txt"
    run(Fake(), tmp_path, GITHUB_OUTPUT=str(out))
    assert out.read_text(encoding="utf-8").splitlines() == [
        "ApiBaseUrl=https://api.example.test",
        "ApiRegionalDomainName=d.example.test",
    ]


TABLE = "aws_dynamodb_table"


class DestroyFake:
    """State per unit (the table lives in `data` only); the destroy plan deletes exactly what the state holds."""

    def __init__(self, extra_in_plan: bool = False) -> None:
        self.extra = extra_in_plan
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        unit, sub = Path(command[2]).name, next(a for a in command[3:] if not a.startswith("--"))
        held = [{"mode": "managed", "type": TABLE, "address": "module.table.aws_dynamodb_table.this"}]
        if sub == "show" and command[-1] == "-no-color":
            if unit != "data":
                return completed(stdout=json.dumps({"format_version": "1.0"}))
            return completed(stdout=json.dumps({"values": {"root_module": {"child_modules": [{"resources": held}]}}}))
        if sub == "show":
            deleted = [{"type": r["type"], "address": r["address"], "change": {"actions": ["delete"]}} for r in held]
            if self.extra:
                deleted.append(
                    {"type": "aws_sqs_queue", "address": "aws_sqs_queue.q", "change": {"actions": ["delete"]}}
                )
            return completed(stdout=json.dumps({"resource_changes": deleted}))
        return completed(stdout="human plan")

    def subs(self) -> list[str]:
        return [next(a for a in c[3:] if not a.startswith("--")) for c in self.commands]


def destroy_run(fake: DestroyFake, tmp_path: Path, mode: str, env: str = "dev", **extra: str) -> tuple[int, list[str]]:
    lines: list[str] = []
    environ = {"RUNNER_TEMP": str(tmp_path), "TG_DESTROY": "true", "TF_VAR_alert_email": "", **extra}
    code = tf_deploy.main(
        ["destroy", "--env", env, "--mode", mode],
        environ=environ,
        runner=fake,
        emit=lines.append,
        environments_root=tmp_path,
    )
    return code, lines


def test_destroy_plan_applies_nothing_and_destroy_applies_saved_plan_in_reverse_order(tmp_path: Path) -> None:
    fake = DestroyFake()
    code, lines = destroy_run(fake, tmp_path, "plan")
    assert code == 0 and "apply" not in fake.subs()
    assert [Path(c[2]).name for c in fake.commands if "-destroy" in c] == ["data"]
    assert any("data: 1 resource(s) would be destroyed" in line for line in lines)
    fake = DestroyFake()
    code, lines = destroy_run(fake, tmp_path, "destroy")
    assert code == 0
    assert [Path(c[2]).name for c in fake.commands if c[-1] == "-no-color"] == [
        "api",
        "functions",
        "data",
        "messaging",
        "security",
    ]
    assert fake.subs()[3:7] == ["plan", "show", "apply", "show"]
    applied = next(c for c in fake.commands if "apply" in c)
    assert applied[-1].endswith("data.destroy.tfplan") and "destroy" not in applied[3:5]


@pytest.mark.parametrize(
    ("kwargs", "env", "message"),
    [
        ({}, "prod", "only 'dev'"),
        ({"TG_DESTROY": ""}, "dev", "TG_DESTROY"),
        ({"TF_VAR_alert_email": "someone@calc-fixture.dev"}, "dev", "TF_VAR_alert_email"),
        ({"TG_PROTECTION_OVERRIDE": "destroy-prod"}, "dev", "TG_PROTECTION_OVERRIDE"),
    ],
)
def test_destroy_refuses_prod_and_a_wrong_environment(
    tmp_path: Path, kwargs: dict[str, str], env: str, message: str
) -> None:
    fake = DestroyFake()
    code, lines = destroy_run(fake, tmp_path, "destroy", env, **kwargs)
    assert code == 1 and message in lines[0] and fake.commands == []


def test_destroy_guard_refuses_an_address_outside_the_state_inventory(tmp_path: Path) -> None:
    fake = DestroyFake(extra_in_plan=True)
    code, lines = destroy_run(fake, tmp_path, "destroy")
    assert code == 1 and "aws_sqs_queue.q" in lines[0] and "apply" not in fake.subs()


def test_the_next_deploy_is_manual_line_is_always_present(tmp_path: Path) -> None:
    for mode in ("plan", "destroy"):
        _, lines = destroy_run(DestroyFake(), tmp_path, mode)
        assert tf_deploy.NEXT_DEPLOY_LINE in lines and "either tool" in lines[-1] and "manual dispatch" in lines[-1]

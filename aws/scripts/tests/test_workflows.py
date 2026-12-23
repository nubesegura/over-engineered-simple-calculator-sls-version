"""Structure of the deploy and destroy workflows: guards, ordering, pins and trigger rules."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
WORKFLOWS = REPO / ".github" / "workflows"
# security-scan.yml is generated from the rules repository (rules commit af230a1).
# Update this pin only after a regeneration.
SECURITY_SCAN_SHA256 = "2201d1e6ea6ab6993378234822e33ecfe3e6c7be82aa6dc1dbf4ad877fee2ee5"
FORBIDDEN_WORDS = re.compile(r"terraform|terragrunt|route53_zone_id|milestone|\bspec\b", re.IGNORECASE)
PINNED_ACTION = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
GATE = "github.event_name == 'workflow_dispatch'"
ACTION = REPO / ".github" / "actions" / "front-checks" / "action.yml"
FRONT_CHECKS_USE = "./.github/actions/front-checks"
LOCKS = REPO / "aws" / "scripts" / "locks"
TOOL_PACKAGES = re.compile(r"(?<![\w/-])(cfn-lint|aws-sam-cli|checkov)(?![\w-])")


def load(name: str) -> dict[Any, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def action_steps() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["runs"]["steps"]
    return found


def text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def steps(name: str, job: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = load(name)["jobs"][job]["steps"]
    return found


def step_index(job_steps: list[dict[str, Any]], needle: str) -> int:
    for index, step in enumerate(job_steps):
        if needle in step.get("run", "") or needle in step.get("name", ""):
            return index
    raise AssertionError(f"no step mentions {needle!r}")


def normalized(expression: str) -> str:
    return re.sub(r"\s+", " ", expression).strip()


@pytest.mark.parametrize("name", ["deploy.yml", "destroy-dev.yml"])
class TestSharedRules:
    def test_default_selector_and_reject_step_comes_first(self, name: str) -> None:
        job = next(iter(load(name)["jobs"].values()))
        assert job["env"]["IAC_TOOL"] == "${{ vars.IAC_TOOL || 'cloudformation' }}"
        first = job["steps"][0]
        assert "uses" not in first
        assert "IAC_TOOL" in first["run"]
        assert "::error::" in first["run"]
        assert "exit 1" in first["run"]

    @pytest.mark.parametrize(("value", "code"), [("cloudformation", 0), ("terraform", 1), ("Terraform", 1), ("x", 1)])
    def test_the_reject_step_behaves_as_written(self, name: str, value: str, code: int) -> None:
        if value == "terraform":
            code = 0
        job = next(iter(load(name)["jobs"].values()))
        first = job["steps"][0]
        assert "if" not in first
        done = subprocess.run(  # noqa: S603
            ["bash", "-e", "-c", first["run"]],  # noqa: S607
            env={"IAC_TOOL": value, "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert done.returncode == code
        assert ("::error::" in done.stdout) == (code == 1)
        if code == 1:
            assert "cloudformation" in done.stdout and "terraform" in done.stdout

    def test_no_forbidden_words_or_removed_inputs(self, name: str) -> None:
        assert name in ("deploy.yml", "destroy-dev.yml") or FORBIDDEN_WORDS.search(text(name)) is None

    def test_every_action_is_pinned_by_commit(self, name: str) -> None:
        for job in load(name)["jobs"].values():
            for step in job["steps"]:
                if "uses" in step and not step["uses"].startswith("./"):
                    assert PINNED_ACTION.match(step["uses"]), step["uses"]

    def test_oidc_only_where_it_is_used(self, name: str) -> None:
        assert load(name)["permissions"] == {"id-token": "write", "contents": "read"}

    def test_scripts_install_runtime_pins_only(self, name: str) -> None:
        body = text(name)
        assert "--require-hashes -r aws/scripts/locks/requirements-runtime.txt" in body
        assert "requirements-dev.txt" not in body


class TestDeploy:
    def job(self) -> dict[str, Any]:
        found: dict[str, Any] = load("deploy.yml")["jobs"]["deploy"]
        return found

    def test_timeout_and_concurrency(self) -> None:
        job = self.job()
        assert job["timeout-minutes"] == 60
        assert job["concurrency"] == {"group": "iac-${{ inputs.environment }}", "cancel-in-progress": False}

    def test_sam_cli_is_installed_from_its_hash_lock_in_its_own_venv(self) -> None:
        body = text("deploy.yml")
        assert "--require-hashes -r aws/scripts/locks/requirements-sam.txt" in body
        assert "sam-venv" in body
        assert "SAM_CLI_VERSION" not in body

    def test_python_version_is_pinned(self) -> None:
        assert load("deploy.yml")["env"]["PYTHON_VERSION"] == "3.14"

    def test_the_offline_build_and_the_mode_check_precede_the_front_checks(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        front = step_index(job_steps, "Front checks")
        assert job_steps[front]["uses"] == FRONT_CHECKS_USE
        assert step_index(job_steps, "Validate the mode") < front
        assert step_index(job_steps, "Validate Cognito configuration") < step_index(job_steps, "cfn_build.py") < front
        assert "Configure AWS Credentials" not in [s.get("name") for s in job_steps]

    def test_the_front_checks_get_the_deploy_inputs(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        given = job_steps[step_index(job_steps, "Front checks")]["with"]
        assert given["check-bucket"] == "true"
        assert given["support-email-set"] == "${{ secrets.SUPPORT_EMAIL != '' }}"
        assert given["role-arn"] == "${{ secrets.ROLE_ARN }}"
        assert given["account-id"] == "${{ secrets.AWS_ACCOUNT_ID }}"
        assert given["aws-region"] == "${{ vars.AWS_REGION }}"
        assert given["role-session-name"] == "gha-${{ inputs.environment }}-${{ github.run_id }}"

    def test_the_cognito_names_are_checked_without_printing_values(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        run = job_steps[step_index(job_steps, "Validate Cognito configuration")]["run"]
        assert "COGNITO_USER_POOL_ID" in run and "COGNITO_APP_CLIENT_ID" in run
        assert 'echo "$' not in run

    def test_scripts_run_in_order_after_the_front_checks(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        front = step_index(job_steps, "Front checks")
        deploy = step_index(job_steps, "cfn_deploy.py deploy")
        smoke = step_index(job_steps, "smoke_test.py")
        assert step_index(job_steps, "cfn_build.py") < front < deploy < smoke
        assert "--env" in job_steps[deploy]["run"]

    def test_support_email_is_scoped_to_the_deploy_step(self) -> None:
        job = self.job()
        assert "SUPPORT_EMAIL" not in job["env"]
        deploy = steps("deploy.yml", "deploy")[step_index(steps("deploy.yml", "deploy"), "cfn_deploy.py deploy")]
        assert deploy["env"]["SUPPORT_EMAIL"] == "${{ secrets.SUPPORT_EMAIL }}"
        assert deploy["env"]["AWS_REGION"] == "${{ vars.AWS_REGION }}"

    def test_masks_come_before_any_step_that_can_print_parameters(self) -> None:
        # The script that assembles the parameters emits the mask lines first; nothing else may echo them.
        job_steps = steps("deploy.yml", "deploy")
        deploy = step_index(job_steps, "cfn_deploy.py deploy")
        for step in job_steps[:deploy]:
            run = step.get("run", "")
            assert "$SUPPORT_EMAIL" not in run and "${SUPPORT_EMAIL" not in run
            assert "set -x" not in run
            assert "env |" not in run and "printenv" not in run

    def test_smoke_test_receives_the_handed_outputs_and_origin(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        deploy_step = job_steps[step_index(job_steps, "cfn_deploy.py deploy")]
        smoke = job_steps[step_index(job_steps, "smoke_test.py")]
        assert deploy_step["id"] == "deploy"
        assert "steps.deploy.outputs.ApiBaseUrl" in smoke["env"]["API_BASE_URL"]
        assert "steps.deploy.outputs.ApiRegionalDomainName" in smoke["env"]["REGIONAL_DOMAIN"]
        for flag in ("--domain", "--regional-domain", "--origin"):
            assert flag in smoke["run"]
        assert "CorsAllowOrigin" in smoke["run"]

    def test_only_the_scripts_deploy(self) -> None:
        body = text("deploy.yml")
        assert "sam deploy" not in body
        assert "aws cloudformation" not in body


class TestTerraformPath:
    """The state-backed path of deploy.yml: selected by IAC_TOOL, same environment, triggers and secrets by name."""

    CFN_WORDS = ("cfn_", "sam ", "check-nested-policy", "requirements-sam")
    TF_WORDS = ("tf_deploy", "tf_package", "terragrunt", "setup-iac", "build_layer.py", "package_lambda.py")

    def tool_of(self, step: dict[str, Any]) -> str:
        found = re.findall(r"env\.IAC_TOOL == '(\w+)'", str(step.get("if", "")))
        return found[0] if found else ""

    def test_each_path_has_only_its_own_steps(self) -> None:
        for step in steps("deploy.yml", "deploy"):
            body = str(step.get("run", "")) + str(step.get("uses", ""))
            if self.tool_of(step) != "cloudformation":
                assert not any(word in body for word in self.CFN_WORDS), step["name"]
            if self.tool_of(step) != "terraform":
                assert not any(word in body for word in self.TF_WORDS), step["name"]
        assert {self.tool_of(s) for s in steps("deploy.yml", "deploy")} == {"", "cloudformation", "terraform"}

    def test_the_terraform_path_order_and_the_shared_environment_settings(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        order = [
            "Check the guard gate",
            "Build packages (zips",
            "Front checks (state-backed)",
            "Coexistence check",
            "Read the state bucket name",
            "Upload packages",
            "Plan, guard and apply",
            "Post-deploy checks",
            "smoke_test.py",
        ]
        indexes = [step_index(job_steps, name) for name in order]
        assert indexes == sorted(indexes)
        assert indexes[0] > step_index(job_steps, "Setup IaC tooling")
        front = job_steps[step_index(job_steps, "Front checks (state-backed)")]
        assert front["with"]["check-state"] == "true" and front["with"]["check-bucket"] == "true"
        assert front["with"]["role-arn"] == "${{ secrets.ROLE_ARN }}"
        assert step_index(job_steps, "Coexistence check") > step_index(job_steps, "Front checks")
        assert '--tool "$IAC_TOOL"' in job_steps[step_index(job_steps, "Coexistence check")]["run"]
        setup = job_steps[step_index(job_steps, "Setup IaC tooling")]["with"]
        assert setup == {"terraform-version": "1.16.2", "terragrunt-version": "1.1.5"}
        job = load("deploy.yml")["jobs"]["deploy"]
        assert job["environment"] == "${{ inputs.environment }}"

    @pytest.mark.parametrize(("name", "job"), [("deploy.yml", "deploy"), ("destroy-dev.yml", "destroy")])
    def test_block_pins_are_checked_before_the_credentials(self, name: str, job: str) -> None:
        job_steps = steps(name, job)
        index = step_index(job_steps, "ci_local.sh terraform-pins")
        assert job_steps[index]["if"] == "${{ env.IAC_TOOL == 'terraform' }}"
        assert index < step_index(job_steps, "Front checks (state-backed)")

    def test_mocks_are_allowed_only_for_review_only(self) -> None:
        step = steps("deploy.yml", "deploy")[step_index(steps("deploy.yml", "deploy"), "Plan, guard and apply")]
        assert step["env"]["TG_ALLOW_MOCKS"] == "${{ inputs.mode == 'review-only' && 'true' || '' }}"

    def test_the_support_email_reaches_one_step_only_and_masked_first(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        holders = [s for s in job_steps if "secrets.SUPPORT_EMAIL" in str(s.get("env", ""))]
        terraform = [s for s in holders if self.tool_of(s) == "terraform"]
        assert [s["env"]["TF_VAR_alert_email"] for s in terraform] == ["${{ secrets.SUPPORT_EMAIL }}"]
        assert (
            terraform[0]["run"]
            .lstrip()
            .startswith('if [ -n "$TF_VAR_alert_email" ]; then echo "::add-mask::$TF_VAR_alert_email"')
        )
        assert "secrets.SUPPORT_EMAIL" not in str(load("deploy.yml")["jobs"]["deploy"]["env"])
        for step in job_steps:
            assert "secrets.SUPPORT_EMAIL" not in str(step.get("run", ""))
            assert "GITHUB_ENV" not in str(step.get("run", "")) or "SUPPORT_EMAIL" not in str(step.get("run", ""))

    def test_no_new_trigger_and_no_protection_override_in_any_workflow(self) -> None:
        assert list(load("deploy.yml")[True]) == ["workflow_call"]
        assert list(load("deploy-dev.yml")[True]) == ["push", "workflow_dispatch"]
        assert list(load("deploy-prod.yml")[True]) == ["push", "workflow_dispatch"]
        for path in [*WORKFLOWS.glob("*.yml"), *(REPO / ".github" / "actions").glob("*/action.yml")]:
            assert "TG_PROTECTION_OVERRIDE" not in path.read_text(encoding="utf-8"), path.name

    def test_the_plan_file_is_never_uploaded_or_exported(self) -> None:
        body = text("deploy.yml")
        assert "upload-artifact" not in body and ".tfplan" not in body
        assert "$RUNNER_TEMP" not in body.split("Plan, guard and apply")[1].split("Post-deploy checks")[0]

    def test_the_state_bucket_name_is_masked_where_it_is_read(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        run = job_steps[step_index(job_steps, "Read the state bucket name")]["run"]
        assert run.index("::add-mask::$BUCKET") < run.index("GITHUB_ENV")
        assert 'echo "$BUCKET"' not in run

    def test_the_terraform_path_hands_its_outputs_to_the_same_smoke_test(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        smoke = job_steps[step_index(job_steps, "smoke_test.py")]
        assert "steps.deploy_tf.outputs.ApiBaseUrl" in smoke["env"]["API_BASE_URL"]
        assert "steps.deploy_tf.outputs.ApiRegionalDomainName" in smoke["env"]["REGIONAL_DOMAIN"]
        assert "if" in smoke and self.tool_of(smoke) == ""


class TestReviewOnlyMode:
    def test_only_deploy_dev_offers_the_mode_input(self) -> None:
        dispatch = load("deploy-dev.yml")[True]["workflow_dispatch"]["inputs"]["mode"]
        assert dispatch["options"] == ["deploy", "review-only"]
        assert dispatch["default"] == "deploy"
        assert dispatch["type"] == "choice"
        prod = load("deploy-prod.yml")
        assert "inputs" not in (prod[True]["workflow_dispatch"] or {})
        assert "mode" not in prod["jobs"]["deploy"].get("with", {})

    def test_dev_passes_the_mode_and_defaults_to_deploy_on_push(self) -> None:
        passed = load("deploy-dev.yml")["jobs"]["deploy"]["with"]
        assert passed["mode"] == "${{ inputs.mode || 'deploy' }}"
        assert passed["environment"] == "dev"

    def test_prod_needs_the_rehearsal_evidence_before_any_credential(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        gate = job_steps[step_index(job_steps, "Require the nested policy rehearsal")]
        assert normalized(gate["if"]) == "${{ inputs.environment == 'prod' && env.IAC_TOOL == 'cloudformation' }}"
        assert gate["env"]["REHEARSAL"] == "${{ vars.PROD_NESTED_POLICY_REHEARSAL }}"
        assert "${{" not in gate["run"]
        assert '"$REHEARSAL" != "passed"' in gate["run"]
        assert "exit 1" in gate["run"]
        assert step_index(job_steps, "Require the nested policy rehearsal") < step_index(job_steps, "Front checks")

    def test_dev_runs_the_rehearsal_after_a_successful_deploy(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        rehearsal = job_steps[step_index(job_steps, "check-nested-policy --env dev")]
        assert normalized(rehearsal["if"]) == (
            "${{ inputs.environment == 'dev' && inputs.mode == 'deploy' && env.IAC_TOOL == 'cloudformation' }}"
        )
        assert step_index(job_steps, "cfn_deploy.py deploy") < step_index(job_steps, "check-nested-policy --env dev")

    def test_the_reusable_workflow_defaults_to_deploy(self) -> None:
        mode = load("deploy.yml")[True]["workflow_call"]["inputs"]["mode"]
        assert mode["default"] == "deploy"
        assert mode["required"] is False

    def test_the_mode_is_validated_and_refused_for_prod_before_any_credential(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        check = job_steps[step_index(job_steps, "Validate the mode")]
        assert step_index(job_steps, "Validate the mode") < step_index(job_steps, "Front checks")
        assert 'review-only)\n    if [ "$TARGET" != "dev" ]' in check["run"]
        assert "exit 1" in check["run"]

    def test_review_only_reaches_the_script_flag_and_skips_the_smoke_test(self) -> None:
        job_steps = steps("deploy.yml", "deploy")
        deploy = job_steps[step_index(job_steps, "cfn_deploy.py deploy")]
        assert deploy["env"]["MODE"] == "${{ inputs.mode }}"
        assert "--review-only" in deploy["run"]
        smoke = job_steps[step_index(job_steps, "smoke_test.py")]
        assert normalized(smoke["if"]) == "${{ inputs.mode == 'deploy' }}"


class TestDestroy:
    def job(self) -> dict[str, Any]:
        found: dict[str, Any] = load("destroy-dev.yml")["jobs"]["destroy"]
        return found

    def test_the_terraform_path_is_gated_ordered_and_holds_no_secret_in_its_step(self) -> None:
        job_steps = steps("destroy-dev.yml", "destroy")
        request = step_index(job_steps, "Validate the request")
        setup = step_index(job_steps, "Setup IaC tooling")
        front = step_index(job_steps, "Front checks (state-backed)")
        coexist = step_index(job_steps, "Coexistence check")
        bucket = step_index(job_steps, "Read the state bucket name")
        run = step_index(job_steps, "tf_deploy.py destroy")
        assert request < setup < front < coexist < bucket < run
        assert job_steps[front]["with"]["check-state"] == "true"
        assert "--mode destroy" in job_steps[coexist]["run"] and '--tool "$IAC_TOOL"' in job_steps[coexist]["run"]
        assert "::add-mask::" in job_steps[bucket]["run"]
        assert normalized(job_steps[run]["if"]) == "${{ env.IAC_TOOL == 'terraform' }}"
        given = job_steps[run]["env"]
        assert given["TF_VAR_alert_email"] == "" and given["TG_DESTROY"] == "true"
        assert given["MODE"] == "${{ inputs.mode }}"
        assert "SUPPORT_EMAIL" not in str(job_steps) and "TG_STATE_BUCKET" not in str(given)
        check = job_steps[step_index(job_steps, "post_destroy_check.py")]
        assert '--tool "$IAC_TOOL"' in check["run"] and check["if"] == "${{ inputs.mode == 'destroy' }}"

    def test_concurrency_shares_the_dev_group(self) -> None:
        assert self.job()["concurrency"] == {"group": "iac-dev", "cancel-in-progress": False}

    def test_modes_and_confirmation(self) -> None:
        inputs = load("destroy-dev.yml")[True]["workflow_dispatch"]["inputs"]
        assert inputs["mode"]["options"] == ["plan", "destroy"]
        assert inputs["mode"]["default"] == "plan"
        request = steps("destroy-dev.yml", "destroy")[
            step_index(steps("destroy-dev.yml", "destroy"), "Validate the request")
        ]
        assert "refs/heads/develop" in request["run"]
        assert "REPO_NAME" in request["run"]
        assert self.job()["environment"] == "dev"

    def test_prod_is_never_targeted(self) -> None:
        body = text("destroy-dev.yml")
        assert "--env dev" in body
        assert "--env prod" not in body

    def test_destroy_script_then_post_destroy_check(self) -> None:
        job_steps = steps("destroy-dev.yml", "destroy")
        account = step_index(job_steps, "Front checks")
        destroy = step_index(job_steps, "cfn_deploy.py destroy")
        check = step_index(job_steps, "post_destroy_check.py")
        assert account < destroy < check
        assert "--mode" in job_steps[destroy]["run"]
        assert job_steps[check]["if"] == "${{ inputs.mode == 'destroy' }}"

    def test_sam_is_not_needed_and_the_request_check_precedes_the_front_checks(self) -> None:
        job_steps = steps("destroy-dev.yml", "destroy")
        front = step_index(job_steps, "Front checks")
        assert job_steps[front]["uses"] == FRONT_CHECKS_USE
        assert step_index(job_steps, "Validate the request") < front
        assert "Setup SAM CLI" not in [s.get("name") for s in job_steps]

    def test_the_front_checks_of_a_destroy_skip_the_bucket_and_the_email(self) -> None:
        job_steps = steps("destroy-dev.yml", "destroy")
        given = job_steps[step_index(job_steps, "Front checks")]["with"]
        assert given["environment"] == "dev"
        assert "check-bucket" not in given
        assert "support-email-set" not in given
        assert given["role-session-name"] == "gha-destroy-dev-${{ github.run_id }}"


class TestCallers:
    @pytest.mark.parametrize("name", ["deploy-dev.yml", "deploy-prod.yml"])
    def test_dispatch_always_runs_ci_and_deploy(self, name: str) -> None:
        jobs = load(name)["jobs"]
        expected = normalized(f"{GATE} || (vars.RUN_CI_ON_GITHUB != 'false' && vars.DEPLOY_ON_PUSH == 'true')")
        for job in ("ci", "deploy"):
            assert normalized(jobs[job]["if"]) == expected
        assert jobs["deploy"]["needs"] == "ci"

    @pytest.mark.parametrize("name", ["deploy-dev.yml", "deploy-prod.yml"])
    def test_push_keeps_both_variables(self, name: str) -> None:
        condition = load(name)["jobs"]["deploy"]["if"]
        assert "vars.RUN_CI_ON_GITHUB != 'false'" in condition
        assert "vars.DEPLOY_ON_PUSH == 'true'" in condition

    @pytest.mark.parametrize("name", ["deploy-dev.yml", "deploy-prod.yml"])
    def test_deploy_receives_the_environment_secrets_by_name(self, name: str) -> None:
        # An environment secret the caller does not pass resolves to an empty string in the called workflow (no error),
        # so each one is passed by name; `secrets: inherit` would also hand over the repository scan tokens.
        assert load(name)["jobs"]["deploy"]["secrets"] == {
            "ROLE_ARN": "${{ secrets.ROLE_ARN }}",
            "AWS_ACCOUNT_ID": "${{ secrets.AWS_ACCOUNT_ID }}",
            "SUPPORT_EMAIL": "${{ secrets.SUPPORT_EMAIL }}",
        }
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*secrets:\s*inherit", text, re.MULTILINE)

    def test_deploy_declares_the_secrets_it_reads(self) -> None:
        declared = load("deploy.yml")[True]["workflow_call"]["secrets"]
        assert declared["ROLE_ARN"]["required"] is True
        assert declared["AWS_ACCOUNT_ID"]["required"] is True
        assert declared["SUPPORT_EMAIL"]["required"] is False
        text = (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8")
        used = set(re.findall(r"secrets(?:\.|\[')([A-Za-z0-9_]+)", text))
        assert used == set(declared)

    def test_ci_called_from_a_dispatch_does_not_skip_its_jobs(self) -> None:
        for job_name, job in load("ci.yml")["jobs"].items():
            assert normalized(job["if"]) == f"vars.RUN_CI_ON_GITHUB != 'false' || {GATE}", job_name

    def test_security_scan_is_untouched(self) -> None:
        digest = hashlib.sha256((WORKFLOWS / "security-scan.yml").read_bytes()).hexdigest()
        assert digest == SECURITY_SCAN_SHA256


class TestCloudCiGates:
    @pytest.mark.parametrize("name", ["aws-ci.yml", "azure-ci.yml"])
    def test_dispatch_never_skips_the_ci_jobs(self, name: str) -> None:
        for job_name, job in load(name)["jobs"].items():
            assert normalized(job["if"]) == f"vars.RUN_CI_ON_GITHUB != 'false' || {GATE}", job_name


class TestAwsCi:
    """Pinned tools, offline CloudFormation checks and the scripts job of aws-ci.yml."""

    NAME = "aws-ci.yml"

    def job_text(self, job: str) -> str:
        return "\n".join(
            step.get("run", "") + "\n" + str(step.get("uses", "")) + "\n" + str(step.get("env", ""))
            for step in steps(self.NAME, job)
        )

    @pytest.mark.parametrize(
        ("lock", "pins"),
        [
            ("sam", ["aws-sam-cli==1.167.0"]),
            ("cfn", ["cfn-lint==1.53.3", "aws-sam-cli==1.167.0"]),
            ("checkov", ["checkov==3.4.14"]),
        ],
    )
    def test_tool_pins_and_locks(self, lock: str, pins: list[str]) -> None:
        source = (LOCKS / f"{lock}.in").read_text(encoding="utf-8").split()
        assert source == pins
        body = (LOCKS / f"requirements-{lock}.txt").read_text(encoding="utf-8")
        for pin in pins:
            assert f"\n{pin} \\\n" in body
        requirement_lines = re.findall(r"^[A-Za-z0-9_.\-\[\]]+==\S+ \\$", body, re.MULTILINE)
        hashed = re.findall(r"^[A-Za-z0-9_.\-\[\]]+==\S+ \\\n    --hash=sha256:", body, re.MULTILINE)
        assert requirement_lines
        assert len(hashed) == len(requirement_lines)

    def test_tools_install_from_hash_locks_in_separate_venvs(self) -> None:
        body = self.job_text("cloudformation")
        assert "--require-hashes -r aws/scripts/locks/requirements-cfn.txt" in body
        assert "--require-hashes -r aws/scripts/locks/requirements-checkov.txt" in body
        assert "cfn-venv" in body and "checkov-venv" in body

    def test_cloudformation_job_has_no_credentials_step(self) -> None:
        job_steps = steps(self.NAME, "cloudformation")
        assert not [s for s in job_steps if "configure-aws-credentials" in str(s.get("uses", ""))]
        assert "secrets." not in self.job_text("cloudformation")
        assert "role-to-assume" not in text(self.NAME)
        assert "id-token" not in str(load(self.NAME)["permissions"])
        assert load(self.NAME)["permissions"] == {"contents": "read"}

    def test_cloudformation_job_dummy_values_only(self) -> None:
        for step in steps(self.NAME, "cloudformation"):
            for key, value in step.get("env", {}).items():
                if key.startswith("AWS_"):
                    assert value in {"us-east-2", "dummy"}, key

    def test_lint_validate_and_checkov_cover_root_and_every_child(self) -> None:
        job_steps = steps(self.NAME, "cloudformation")
        lint = job_steps[step_index(job_steps, "cfn-lint --regions")]["run"]
        validate = job_steps[step_index(job_steps, "sam validate")]["run"]
        checkov = job_steps[step_index(job_steps, "checkov -d")]["run"]
        for run in (lint, validate):
            assert "aws/cloudformation/templates/root.yaml" in run
            assert "aws/cloudformation/templates/nested/*.yaml" in run
        assert "--regions us-east-2" in lint
        assert "sam validate --lint" in validate
        assert "--framework cloudformation" in checkov
        assert "aws/cloudformation/templates" in checkov

    def test_offline_build_precedes_sam_build_of_the_built_root(self) -> None:
        job_steps = steps(self.NAME, "cloudformation")
        build = step_index(job_steps, "cfn_build.py")
        sam = step_index(job_steps, "sam build")
        assert build < sam
        assert job_steps[build]["run"].strip() == "python aws/scripts/cfn_build.py --env dev"
        assert "--template-file aws/.build/templates/root.yaml" in job_steps[sam]["run"]
        assert "sam package" not in text(self.NAME)
        assert "sam deploy" not in text(self.NAME)

    def test_cloudformation_job_has_a_timeout(self) -> None:
        assert load(self.NAME)["jobs"]["cloudformation"]["timeout-minutes"] == 20

    def test_terraform_job_calls_the_shared_script_without_credentials(self) -> None:
        body = self.job_text("iac")
        for job in ("terraform-fmt", "terraform-validate", "terraform-test"):
            assert f"bash scripts/ci_local.sh {job}" in body
        assert "configure-aws-credentials" not in body and "secrets." not in body
        script = (REPO / "scripts" / "ci_local.sh").read_text(encoding="utf-8")
        assert "set -euo pipefail" in script
        for command in (
            "terraform fmt -check -recursive",
            "terragrunt hcl fmt --check",
            "init -backend=false",
            "TG_ALLOW_MOCKS=true",
            'terraform -chdir="$dir" test',
        ):
            assert command in script, command
        assert not re.search(r"\b(apply|destroy)\b|terragrunt (plan|apply)", script)

    def test_scripts_job_runs_the_shared_script_from_the_repository_root(self) -> None:
        job = load(self.NAME)["jobs"]["scripts"]
        assert job["timeout-minutes"] == 15
        assert "pip install -r requirements-dev.txt" in self.job_text("scripts")
        step = steps(self.NAME, "scripts")[step_index(steps(self.NAME, "scripts"), "ci_local.sh scripts")]
        assert step["working-directory"] == "."
        script = (REPO / "scripts" / "ci_local.sh").read_text(encoding="utf-8")
        for command in ("ruff check .", "ruff format --check .", "mypy .", "pytest"):
            assert command in script

    def test_scripts_job_cache_paths_exist(self) -> None:
        setup = steps(self.NAME, "scripts")[step_index(steps(self.NAME, "scripts"), "Setup Python")]
        for path in setup["with"]["cache-dependency-path"].split():
            assert (REPO / path).is_file(), path

    def test_guard_label_step_runs_on_pull_requests_after_the_tests(self) -> None:
        job_steps = steps(self.NAME, "scripts")
        step = job_steps[step_index(job_steps, "Guard change label")]
        assert step_index(job_steps, "Guard change label") > step_index(job_steps, "ci_local.sh scripts")
        assert step["if"] == "github.event_name == 'pull_request'"
        assert step["working-directory"] == "."
        assert step["env"] == {"BASE_SHA": "${{ github.event.pull_request.base.sha }}"}
        assert "tf_guard.py label-gate --event" in step["run"]
        assert "${{" not in step["run"]
        assert "contents" in load(self.NAME)["permissions"] and len(load(self.NAME)["permissions"]) == 1

    @pytest.mark.parametrize("job", ["python", "cloudformation", "scripts"])
    def test_third_party_actions_are_pinned(self, job: str) -> None:
        for step in steps(self.NAME, job):
            if "uses" in step:
                assert PINNED_ACTION.match(step["uses"]), step["uses"]

    def test_ci_calls_the_cloud_workflows(self) -> None:
        jobs = load("ci.yml")["jobs"]
        assert jobs["aws-ci"]["uses"] == "./.github/workflows/aws-ci.yml"
        assert jobs["azure-ci"]["uses"] == "./.github/workflows/azure-ci.yml"


class TestGitignore:
    def test_terraform_plan_and_state_patterns_stay_ignored(self) -> None:
        lines = (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in (
            "**/*.tfplan",
            "**/tfplan",
            "**/*.tfplan.json",
            "**/*.destroy.tfplan",
            "**/plan*.json",
            "**/terraform.tfstate.d/",
            "**/.terraform.tfstate.lock.info",
            "**/tfplan-*.txt",
        ):
            assert pattern in lines, pattern


class TestRepositoryWideRules:
    def test_no_workflow_references_the_removed_single_template(self) -> None:
        assert not (REPO / "aws" / "cloudformation" / "template.yaml").exists()
        for path in sorted(WORKFLOWS.glob("*.yml")):
            body = path.read_text(encoding="utf-8")
            assert "cloudformation/template.yaml" not in body, path.name

    def test_no_workflow_references_a_missing_script(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for script in re.findall(r"aws/scripts/([\w]+\.py)", path.read_text(encoding="utf-8")):
                assert (REPO / "aws" / "scripts" / script).is_file(), f"{path.name}: {script}"

    def test_referenced_parameter_files_exist(self) -> None:
        for env in ("dev", "prod"):
            assert (REPO / "aws" / "cloudformation" / "parameters" / f"{env}-us-east-2.json").is_file()
        assert "parameters/${TARGET}-us-east-2.json" in text("deploy.yml")

    @pytest.mark.parametrize("name", ["deploy.yml", "destroy-dev.yml"])
    def test_no_terraform_deploy_commands_remain(self, name: str) -> None:
        body = text(name)
        assert not re.search(r"terragrunt\s+(plan|apply|destroy|output|run)", body, re.IGNORECASE)
        assert "ROUTE53_ZONE_ID" not in body


class TestFrontChecksAction:
    def test_steps_run_in_the_documented_order(self) -> None:
        names = [step["name"] for step in action_steps()]
        assert names == [
            "Validate branch for the environment",
            "Validate environment configuration",
            "Configure AWS Credentials",
            "Verify target AWS account",
            "Front checks",
            "State bucket front checks",
        ]

    def test_branch_decides_the_environment(self) -> None:
        run = action_steps()[0]["run"]
        assert "dev:refs/heads/develop | prod:refs/heads/main" in run
        assert "exit 1" in run

    def test_configuration_check_prints_names_only_and_pins_the_region(self) -> None:
        step = action_steps()[1]
        assert "us-east-2" in step["run"]
        assert "'AWS_REGION' is not set" in step["run"]
        assert "'$secret' is not set" in step["run"]
        assert "'SUPPORT_EMAIL' is not set" in step["run"]
        assert step["env"]["SUPPORT_EMAIL_SET"] == "${{ inputs.support-email-set }}"

    def test_credentials_are_pinned_and_last_one_hour(self) -> None:
        step = action_steps()[2]
        assert PINNED_ACTION.match(step["uses"])
        assert step["with"]["role-duration-seconds"] == 3600
        assert step["with"]["role-session-name"] == "${{ inputs.role-session-name }}"

    def test_account_check_uses_the_secret_masks_first_and_never_prints_the_id(self) -> None:
        step = action_steps()[3]
        assert step["env"]["EXPECTED_ACCOUNT"] == "${{ inputs.account-id }}"
        run = step["run"]
        assert run.index("::add-mask::$ACTUAL_ACCOUNT") < run.index("!=")
        echoes = [line.strip() for line in run.splitlines() if line.strip().startswith("echo")]
        for line in echoes:
            assert line.startswith('echo "::add-mask::$ACTUAL_ACCOUNT"') or "$ACTUAL_ACCOUNT" not in line, line

    def test_the_script_runs_last_with_the_bucket_flag_only_on_request(self) -> None:
        step = action_steps()[4]
        assert "aws/scripts/front_checks.py" in step["run"]
        assert "--bucket" in step["run"]
        assert step["env"]["CHECK_BUCKET"] == "${{ inputs.check-bucket }}"

    def test_no_forbidden_words_and_no_secret_values_in_the_action(self) -> None:
        body = ACTION.read_text(encoding="utf-8")
        assert FORBIDDEN_WORDS.search(body) is None
        assert "secrets." not in body


class TestAccountCheckAndDestroyDetails:
    def test_destroy_confirm_input_is_optional_text(self) -> None:
        confirm = load("destroy-dev.yml")[True]["workflow_dispatch"]["inputs"]["confirm"]
        assert confirm["type"] == "string"
        assert confirm["required"] is False

    def test_destroy_request_check_compares_confirm_with_the_repository_name(self) -> None:
        job_steps = steps("destroy-dev.yml", "destroy")
        request = job_steps[step_index(job_steps, "Validate the request")]
        assert request["env"]["REPO_NAME"] == "${{ github.event.repository.name }}"
        assert '"$CONFIRM" != "$REPO_NAME"' in request["run"]

    def test_destroy_dev_has_no_prod_environment_or_trigger_other_than_dispatch(self) -> None:
        data = load("destroy-dev.yml")
        assert list(data[True]) == ["workflow_dispatch"]
        assert data["jobs"]["destroy"]["environment"] == "dev"


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")))
def test_tool_packages_are_never_installed_without_hashes(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        if "pip install" in line or "venv_pip" in line:
            assert not TOOL_PACKAGES.search(line), f"{path.name}: unlocked tool install: {line.strip()}"


def test_the_runtime_lock_is_hashed_and_matches_requirements_txt() -> None:
    body = (LOCKS / "requirements-runtime.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^([A-Za-z0-9_.\-]+==\S+) \\$", body, re.MULTILINE)
    assert pins
    assert len(re.findall(r"^    --hash=sha256:", body, re.MULTILINE)) >= len(pins)
    source = (LOCKS / "runtime.in").read_text(encoding="utf-8").split()
    assert source == ["boto3==1.44.23", "PyYAML==6.0.4"]
    plain = (REPO / "aws" / "scripts" / "requirements.txt").read_text(encoding="utf-8")
    wanted = {m.lower() for m in re.findall(r"^([A-Za-z0-9_.\-]+==\S+)$", plain, re.MULTILINE)}
    assert wanted == {pin.lower() for pin in pins}


def test_the_deploy_scripts_requirements_include_pyyaml_at_runtime() -> None:
    runtime = (REPO / "aws" / "scripts" / "requirements.txt").read_text(encoding="utf-8")
    dev = (REPO / "aws" / "scripts" / "requirements-dev.txt").read_text(encoding="utf-8")
    assert re.search(r"^PyYAML==", runtime, re.MULTILINE)
    assert "-r requirements.txt" in dev
    assert not re.search(r"^PyYAML==", dev, re.MULTILINE)

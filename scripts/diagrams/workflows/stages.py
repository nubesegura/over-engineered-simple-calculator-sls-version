# ruff: noqa: E501 - page text: each sentence stays on one line so a change shows as one line in a diff
"""Workflow files and stages of the pipeline page: one stage is one job of .github/workflows (or a part of a long job).

Each task names the YAML steps it covers; build.py checks them against the real workflow files.
"""

from typing import Any


def task(
    t: str, do: str, steps: str | list[str], i: str | None = None, always: bool = False
) -> dict[str, Any]:
    d: dict[str, Any] = {"t": t, "do": do, "steps": steps if isinstance(steps, list) else [steps]}
    if i:
        d["if"] = i
    if always:
        d["always"] = True
    return d


def stage(
    file: str, job: str, name: str, meta: str, summary: str, tasks: list[dict[str, Any]]
) -> dict[str, Any]:
    return dict(file=file, job=job, name=name, meta=meta, summary=summary, tasks=tasks)


PROD = "inputs.environment == prod"
DEPLOY = "inputs.mode == deploy"
REHEARSE = "inputs.environment == dev and inputs.mode == deploy"
DESTROY = "inputs.mode == destroy"
FRONT = "Front checks"
RUN = "Deploy"
TF_FRONT = "Front checks (state-backed)"
TF_RUN = "Plan, guard and apply"
TF_X = "Plan or destroy (state-backed)"
COEX = "Coexistence check"
DM = "runs only if manual run or (vars.RUN_CI_ON_GITHUB != false and vars.DEPLOY_ON_PUSH == true) (job deploy of deploy-dev.yml / deploy-prod.yml); ubuntu-latest, 60 min, environment: dev|prod, concurrency iac-<env>"
XM = "ubuntu-latest, 120 min, environment: dev, concurrency iac-dev (shared with Deploy DEV)"
SCAN = "Scan with the custom rules"
RULES_READY = "the rules token is available"
SNYK_OFF = "vars.SKIP_SNYK != 'false'"


def scan_setup(checkout: str) -> list[dict[str, Any]]:
    """First tasks of every security-scan job that runs the pinned tools."""
    return [
        task(
            "Check out, set up Python",
            "Gets the code without keeping the credentials, and Python 3.14.",
            [checkout, "Set up Python"],
        ),
        task(
            "Install the scan tools",
            "pip install --require-hashes of .github/security-scan/requirements-scan.txt.",
            "Install the scan tools",
        ),
    ]


def py_stage(cloud: str, file: str) -> dict[str, Any]:
    folder = cloud.lower()
    return stage(
        file,
        "python",
        f"{cloud} Python",
        f"ubuntu-latest, Python 3.14, working directory {folder}/src/calculator_core",
        f"Checks the {cloud} copy of the calculator code (calculator_core and the six service handlers). No cloud access.",
        [
            task(
                "Check out, set up Python",
                "Gets the code and Python 3.14 with the pip cache.",
                ["Checkout Repository", "Setup Python"],
            ),
            task(
                "Install dependencies",
                f"pip installs {folder}/src/requirements.txt and calculator_core with its dev extras.",
                "Install Dependencies",
            ),
            task(
                "Run ruff lint and format",
                f"ruff check and ruff format --check on {folder}/src.",
                "Ruff (lint and format)",
            ),
            task(
                "Run mypy (strict)",
                "Types of calculator_core, then of every services/*/handler.py one by one.",
                "Mypy (strict)",
            ),
            task(
                "Check hexagonal layers",
                "import-linter enforces the domain, application and adapter boundaries.",
                "Import Linter (hexagonal layers)",
            ),
            task(
                "Run pytest, coverage 85%",
                "Unit, adapter and entrypoint tests; coverage under 85 percent fails the job.",
                "Pytest (coverage >= 85%)",
            ),
        ],
    )


stages = {
    "gov": stage(
        "ci.yml",
        "governance",
        "Governance and DLP",
        "ubuntu-latest",
        "Five repository rules checked with git, grep and the file system. No cloud access.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Reject sensitive files",
                "Fails when git ls-files lists a file ending in .env, secrets.yml, .pem or .key.",
                "Verify No Sensitive Files Staged",
            ),
            task(
                "Reject tracked ignored files",
                "Fails when git tracks a file that matches a rule of .gitignore, such as a local working file.",
                "Verify No Ignored Files Are Tracked",
            ),
            task(
                "Check segregated docs",
                "Fails when docs/architecture-infrastructure.md or docs/architecture-security.md is missing.",
                "Verify Architecture Segregation",
            ),
            task(
                "Check Dependabot paths",
                "Fails when a directory listed in .github/dependabot.yml (directory or directories, globs included) does not exist.",
                "Verify Dependabot Directories Exist",
            ),
            task(
                "Reject account ids and ARNs",
                "scripts/ci/no_identifiers.sh: a 12-digit account id or an ARN with an account in aws/cloudformation, .github/workflows or docs fails the job; only the known fake ids pass.",
                "No identifiers",
            ),
        ],
    ),
    "lint": stage(
        "ci.yml",
        "actionlint",
        "Workflow lint",
        "ubuntu-latest, actionlint 1.7.12",
        "Lints every workflow file with actionlint, which runs shellcheck on each run block. No cloud access.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Run actionlint, shellcheck",
                "scripts/ci/install_actionlint.sh downloads the pinned release and checks its SHA-256, then actionlint lints .github/workflows.",
                "actionlint",
            ),
        ],
    ),
    "docs": stage(
        "ci.yml",
        "docs",
        "Docs",
        "ubuntu-latest, Python 3.14",
        "Checks the diagram builders of scripts/ and that every committed diagram is what its builder gives. No cloud access.",
        [
            task(
                "Check out, set up Python",
                "Gets the code and Python 3.14 with the pip cache.",
                ["Checkout Repository", "Setup Python"],
            ),
            task(
                "Install dependencies",
                "pip installs scripts/requirements-dev.txt (pytest, ruff, PyYAML).",
                "Install Dependencies",
            ),
            task(
                "Run ruff lint and format",
                "ruff check and ruff format --check on scripts.",
                "Ruff (lint and format)",
            ),
            task(
                "Check diagrams are current",
                "pytest scripts/tests runs every diagram builder with --check: the workflows page, the architecture page and docs/architect_layers.drawio must equal what the builders give.",
                "Pytest (diagram builders --check)",
            ),
        ],
    ),
    "aws_py": py_stage("AWS", "aws-ci.yml"),
    "aws_iac": stage(
        "aws-ci.yml",
        "iac",
        "AWS IaC",
        "ubuntu-latest, 20 min, Terraform 1.16.2, Terragrunt 1.1.5, no AWS credentials",
        "Format, convention, validate and test checks of the Terraform modules and Terragrunt units, through scripts/ci_local.sh. Nothing is planned and no cloud is reached.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Install Terraform, Terragrunt",
                "Composite action setup-iac: pinned Terraform, Terragrunt downloaded and checked against its SHA256SUMS.",
                "Setup IaC Tooling",
            ),
            task(
                "Check Terraform format",
                "ci_local.sh terraform-fmt: terraform fmt -check -recursive on aws/terraform and terragrunt hcl fmt --check in aws/terraform/environments.",
                "Terraform and Terragrunt Format",
            ),
            task(
                "Check tags and S3 state",
                'root.hcl must hold team-owner, project-name, app-name, repo-name and env-type, repo-name must equal the repository name, and it must declare backend = "s3".',
                "Validate mandatory tags and S3 remote state in root.hcl",
            ),
            task(
                "Check block source pins",
                "ci_local.sh terraform-pins (block_pins.py): every module source is a shared block at a release tag whose commit matches block-pins.txt, or a local component.",
                "Block source pins",
            ),
            task(
                "Validate every module and unit",
                "ci_local.sh terraform-validate: init -backend=false and validate of each component in a clean copy, then terragrunt validate of every unit with mocked dependency outputs and placeholder values; a changed committed lock file fails.",
                "Terraform Validate (every module and unit)",
            ),
            task(
                "Test every module",
                "ci_local.sh terraform-test: terraform test of each component in a clean copy, with mocked providers.",
                "Terraform Test (every module)",
            ),
        ],
    ),
    "aws_cfn": stage(
        "aws-ci.yml",
        "cloudformation",
        "AWS CloudFormation",
        "ubuntu-latest, 20 min, Python 3.14, no AWS credentials",
        "Offline checks of the root and nested templates of aws/cloudformation/templates, then an offline build. No cloud access.",
        [
            task(
                "Check out, set up Python",
                "Gets the code and Python 3.14.",
                ["Checkout Repository", "Setup Python"],
            ),
            task(
                "Install the pinned tools",
                "Two venvs installed with --require-hashes from aws/scripts/locks: cfn-lint and SAM CLI in one, Checkov in the other.",
                "Install Pinned Tools",
            ),
            task(
                "Run cfn-lint",
                "cfn-lint on templates/root.yaml and templates/nested/*.yaml, region us-east-2.",
                "cfn-lint",
            ),
            task(
                "Run sam validate --lint",
                "sam validate --lint on the root template and each nested template, with dummy credentials.",
                "SAM Validate (lint)",
            ),
            task(
                "Run Checkov",
                "checkov on aws/cloudformation/templates (framework cloudformation); the skips are declared in each resource Metadata.",
                "Checkov",
            ),
            task(
                "Offline build",
                "aws/scripts/cfn_build.py --env dev with example Cognito values: layer, function packages and the build copy of the templates in aws/.build.",
                "Offline Build (packages and templates)",
            ),
            task(
                "SAM build of the root",
                "sam build of aws/.build/templates/root.yaml into a temporary folder.",
                "SAM Build (built root template)",
            ),
        ],
    ),
    "aws_scripts": stage(
        "aws-ci.yml",
        "scripts",
        "AWS deploy scripts",
        "ubuntu-latest, 15 min, Python 3.14, working directory aws/scripts",
        "Checks the deploy and destroy scripts of aws/scripts. No cloud access.",
        [
            task(
                "Check out, set up Python",
                "Gets the code and Python 3.14 with the pip cache.",
                ["Checkout Repository", "Setup Python"],
            ),
            task(
                "Install dependencies",
                "pip installs aws/scripts/requirements-dev.txt.",
                "Install Dependencies",
            ),
            task(
                "Ruff, mypy, pytest (85%)",
                "ci_local.sh scripts: ruff check, ruff format --check, mypy (strict) and pytest of aws/scripts; coverage under 85 percent fails the job.",
                "Ruff, Mypy (strict) and Pytest (coverage >= 85%)",
            ),
            task(
                "Guard change label",
                "Pull requests only: tf_guard.py label-gate reads the changed paths against the base commit; a diff that touches the guard policy or code needs the label guard-change.",
                "Guard change label",
                "github.event_name == pull_request",
            ),
        ],
    ),
    "az_py": py_stage("Azure", "azure-ci.yml"),
    "az_iac": stage(
        "azure-ci.yml",
        "iac",
        "Azure IaC",
        "ubuntu-latest, Terraform 1.16.2, Terragrunt 1.1.5",
        "Format and remote-state checks of the Azure Terragrunt files. No cloud access.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Install Terraform, Terragrunt",
                "Composite action setup-iac: pinned Terraform, Terragrunt checked against its SHA256SUMS.",
                "Setup IaC Tooling",
            ),
            task(
                "Check Terragrunt format",
                "terragrunt hcl fmt --check in azure/terraform/environments.",
                "Terragrunt HCL Format",
            ),
            task(
                "Check azurerm remote state",
                'root.hcl must declare backend = "azurerm".',
                "Validate Azure Blob remote state",
            ),
        ],
    ),
    "d_guard": stage(
        "deploy.yml",
        "deploy",
        "Guards and build",
        DM,
        "First part of the single deploy job, CloudFormation path (IAC_TOOL unset or cloudformation). It starts only on a manual run, or on a push when the repository variable DEPLOY_ON_PUSH is 'true'. The guards and the offline build run before any AWS credentials exist; the steps of the Terraform path are skipped.",
        [
            task(
                "Reject other IAC_TOOL values",
                "IAC_TOOL (GitHub variable, default cloudformation) must be cloudformation or terraform; any other value stops the job. Unset it to use the default.",
                "Reject an unsupported IaC selector",
            ),
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Check the mode",
                "Input mode must be deploy or review-only, and review-only exists for dev only.",
                "Validate the mode",
            ),
            task(
                "Require the dev rehearsal",
                "Prod only: the prod environment variable PROD_NESTED_POLICY_REHEARSAL must be 'passed' (set by the owner after a dev rehearsal passed); otherwise prod is blocked.",
                "Require the nested policy rehearsal",
                PROD,
            ),
            task(
                "Check the Cognito variables",
                "COGNITO_USER_POOL_ID and COGNITO_APP_CLIENT_ID of the GitHub environment must be set; only the missing names are printed.",
                "Validate Cognito configuration",
            ),
            task(
                "Set up Python, script deps",
                "Python 3.14 and a venv with the hash-locked runtime pins of aws/scripts/locks/requirements-runtime.txt.",
                ["Setup Python", "Install script dependencies"],
            ),
            task(
                "Install the SAM CLI",
                "SAM CLI from the hash-locked aws/scripts/locks/requirements-sam.txt, in its own venv.",
                "Setup SAM CLI",
            ),
            task(
                "Build packages and templates",
                "aws/scripts/cfn_build.py --env <env>: base layer, function packages and the build copy of the templates, offline.",
                "Build packages and templates",
            ),
        ],
    ),
    "d_front": stage(
        "deploy.yml",
        "deploy",
        "Front checks and login",
        DM,
        "Second part of the deploy job: the composite action front-checks (shared with Destroy DEV) checks the branch and the configuration, assumes the deployment role through OIDC and runs the read-only front checks.",
        [
            task(
                "Check branch matches env",
                "Only develop may run dev and only main may run prod; anything else stops the job.",
                FRONT,
            ),
            task(
                "Check variables and secrets",
                "AWS_REGION must be us-east-2, and ROLE_ARN, AWS_ACCOUNT_ID and SUPPORT_EMAIL must be set; only the missing names are printed.",
                FRONT,
            ),
            task(
                "Assume the role (OIDC)",
                "configure-aws-credentials assumes ROLE_ARN for one hour with the session gha-<env>-<run id>.",
                FRONT,
            ),
            task(
                "Verify the AWS account",
                "The account id is masked in the log and must equal AWS_ACCOUNT_ID; otherwise the job stops before any change.",
                FRONT,
            ),
            task(
                "Boundary, old stacks, bucket",
                "aws/scripts/front_checks.py --bucket (read-only): the baseline permissions boundary exists, no stack of the old layout exists, and the SAM artifacts bucket named in SSM resolves in this account and us-east-2.",
                FRONT,
            ),
            task(
                "Coexistence check",
                "tf_coexistence.py check (read-only): exactly one tool owns the environment. A Terraform state with managed resources fails; in review-only the result is information only.",
                COEX,
            ),
        ],
    ),
    "t_guard": stage(
        "deploy.yml",
        "deploy",
        "Terraform: guards, build",
        DM,
        "First part of the deploy job, Terraform path (IAC_TOOL = terraform): the CloudFormation steps are skipped. The guards, the guard gate and the offline package build run before any AWS credentials exist.",
        [
            task(
                "Reject other IAC_TOOL values",
                "IAC_TOOL must be cloudformation or terraform; any other value stops the job.",
                "Reject an unsupported IaC selector",
            ),
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Check the mode",
                "Input mode must be deploy or review-only, and review-only exists for dev only.",
                "Validate the mode",
            ),
            task(
                "Check the Cognito variables",
                "COGNITO_USER_POOL_ID and COGNITO_APP_CLIENT_ID of the GitHub environment must be set; only the missing names are printed.",
                "Validate Cognito configuration",
            ),
            task(
                "Set up Python, script deps",
                "Python 3.14 and a venv with the hash-locked runtime pins of aws/scripts/locks/requirements-runtime.txt.",
                ["Setup Python", "Install script dependencies"],
            ),
            task(
                "Install Terraform, Terragrunt",
                "Composite action setup-iac: Terraform 1.16.2 and Terragrunt 1.1.5, checked against their checksums.",
                "Setup IaC tooling",
            ),
            task(
                "Check block source pins",
                "ci_local.sh terraform-pins, before any credential: every block source is at a release tag whose commit matches block-pins.txt.",
                "Block source pins",
            ),
            task(
                "Check the guard gate",
                "tf_deploy.py gate (offline): the guard digest must equal POLICY_DIGEST; prod also needs PROD_TF_GUARD_REHEARSAL to carry that digest (set by the owner from the dev rehearsal). The value is never printed.",
                "Check the guard gate",
            ),
            task(
                "Build packages and digests",
                "build_layer.py, package_lambda.py per service, then tf_package.py build: deterministic zips of the layer and each function, with a content digest each.",
                "Build packages (zips and content digests)",
            ),
        ],
    ),
    "t_front": stage(
        "deploy.yml",
        "deploy",
        "Terraform: checks, upload",
        DM,
        "Second part of the deploy job, Terraform path: the composite action front-checks with the state bucket checks, the coexistence check, then the packages are uploaded.",
        [
            task(
                "Check branch matches env",
                "Only develop may run dev and only main may run prod; anything else stops the job.",
                TF_FRONT,
            ),
            task(
                "Check variables and secrets",
                "AWS_REGION must be us-east-2, and ROLE_ARN, AWS_ACCOUNT_ID and SUPPORT_EMAIL must be set; only the missing names are printed.",
                TF_FRONT,
            ),
            task(
                "Assume the role, check account",
                "configure-aws-credentials assumes ROLE_ARN for one hour (session gha-<env>-<run id>); the masked account id must equal AWS_ACCOUNT_ID.",
                TF_FRONT,
            ),
            task(
                "Boundary, old stacks, buckets",
                "front_checks.py --bucket, then tf_state_checks.py check-state-bucket (read-only): Region, versioning, encryption, public access block, TLS-only policy and list on the state prefix of the repository.",
                TF_FRONT,
            ),
            task(
                "Coexistence check",
                "tf_coexistence.py check (read-only): a CloudFormation root stack of the environment fails; no Terraform state fails on a push (the first deploy is a manual run). In review-only the result is information only.",
                COEX,
            ),
            task(
                "Read the state bucket name",
                "From SSM /addons/org/tfstate/bucket-name; masked at once and passed on as TG_STATE_BUCKET.",
                "Read the state bucket name",
            ),
            task(
                "Upload the packages",
                "tf_package.py upload: each zip stored once under its digest key (never overwritten), and the manifest the units read.",
                "Upload packages",
            ),
        ],
    ),
    "t_apply": stage(
        "deploy.yml",
        "deploy",
        "Terraform: plan and apply",
        DM,
        "Last part of the deploy job, Terraform path: aws/scripts/tf_deploy.py plans, guards and applies each Terragrunt unit in dependency order, then the read-only post-deploy checks and the smoke test run.",
        [
            task(
                "Plan each unit",
                "tf_deploy.py deploy: terragrunt plan -out=<unit>.tfplan under RUNNER_TEMP (never printed or uploaded); SUPPORT_EMAIL arrives masked as TF_VAR_alert_email.",
                TF_RUN,
            ),
            task(
                "Guard each plan",
                "tf_guard reads the rendered plan; a refused plan stops the job before its apply. Review-only plans and guards every unit and applies nothing.",
                TF_RUN,
            ),
            task(
                "Apply the saved plan",
                "terragrunt apply of exactly the plan the guard read; the next unit starts after success. ApiBaseUrl and ApiRegionalDomainName go to the smoke test.",
                TF_RUN,
                DEPLOY,
            ),
            task(
                "Post-deploy checks",
                "tf_deploy.py post-deploy (read-only): refresh-only plans with no failed check block, aliases live, code hashes equal the manifest, e-mail subscription state.",
                "Post-deploy checks",
                DEPLOY,
            ),
            task(
                "Smoke test: 401 and CORS",
                "aws/scripts/smoke_test.py through the regional endpoint: POST without a token must answer 401, OPTIONS must carry the CORS header.",
                "Smoke test",
                DEPLOY,
            ),
            task(
                "Rehearse the plan guard",
                "Dev only: tf_deploy.py rehearse plans a replace of the history table and a destroy of the KMS key; the guard must refuse both, nothing is applied. It prints the passed:<digest>:<commit> evidence for PROD_TF_GUARD_REHEARSAL.",
                "Rehearse the plan guard (tf_deploy.py rehearse --env dev)",
                REHEARSE,
            ),
        ],
    ),
    "d_apply": stage(
        "deploy.yml",
        "deploy",
        "Change set and smoke test",
        DM,
        "Last part of the deploy job: aws/scripts/cfn_deploy.py deploys the root stack and its nested stacks through one reviewed change set, then the smoke test calls the API without a token.",
        [
            task(
                "Check the certificate param",
                "The SSM parameter of the API certificate (written by shared-resources) must exist; otherwise the owner action is named and the job stops.",
                RUN,
            ),
            task(
                "Assemble parameters, package",
                "cfn_params: parameters and tags of parameters/<env>-us-east-2.json plus the Cognito values and SUPPORT_EMAIL (masked). cfn_package: sam build and sam package to the artifacts bucket, prefix <repository>/<env>.",
                RUN,
            ),
            task(
                "Create one root change set",
                "One change set of stk-useast2-oecalc-sls-<env> with its nested stacks (IncludeNestedStacks).",
                RUN,
            ),
            task(
                "Guard the change set",
                "cfn_guard waits for every nested change set: Add is allowed, Modify only without replacement; Remove, Import or a replacement refuses the whole change set, except the closed allow-list of AppStack.",
                RUN,
            ),
            task(
                "Check nested integrity",
                "The SHA-256 of every nested template in the change set must equal the uploaded object; any difference deletes the change set and stops. Review-only deletes the change set here.",
                RUN,
            ),
            task(
                "Execute the root change set",
                "Executes the root change set only (the nested change sets follow it).",
                RUN,
                DEPLOY,
            ),
            task(
                "Post-deploy checks",
                "Prod hardening, the stack outputs ApiBaseUrl and ApiRegionalDomainName for the next step, the function alias check and, in prod, the web ACL check.",
                RUN,
                DEPLOY,
            ),
            task(
                "Smoke test: 401 and CORS",
                "aws/scripts/smoke_test.py through the regional endpoint: POST without a token must answer 401, OPTIONS must carry the CORS header (10 tries, 15 s apart).",
                "Smoke test",
                DEPLOY,
            ),
            task(
                "Rehearse nested policies",
                "Dev only: cfn_deploy.py check-nested-policy sets the prod nested stack policies, reads them back and restores allow-all. A pass is the evidence for PROD_NESTED_POLICY_REHEARSAL.",
                "Rehearse nested stack policies (cfn_deploy.py check-nested-policy --env dev)",
                REHEARSE,
            ),
        ],
    ),
    "x_guard": stage(
        "destroy-dev.yml",
        "destroy",
        "Guards and front checks",
        XM,
        "First part of the destroy job, CloudFormation path (IAC_TOOL unset or cloudformation): the request, the configuration and the account are checked, with the same front checks as the deployment, before any stack is read.",
        [
            task(
                "Reject other IAC_TOOL values",
                "IAC_TOOL (default cloudformation) must be cloudformation or terraform; any other value stops the job.",
                "Reject an unsupported IaC selector",
            ),
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Check branch and confirm",
                "Only develop is accepted; in mode destroy the input confirm must equal the repository name.",
                "Validate the request",
            ),
            task(
                "Set up Python, script deps",
                "Python 3.14 and a venv with the hash-locked runtime pins of aws/scripts/locks/requirements-runtime.txt.",
                ["Setup Python", "Install script dependencies"],
            ),
            task(
                "Check branch matches env",
                "Front checks action: only develop may run dev.",
                FRONT,
            ),
            task(
                "Check variables and secrets",
                "AWS_REGION must be us-east-2, and ROLE_ARN and AWS_ACCOUNT_ID must be set.",
                FRONT,
            ),
            task(
                "Assume the role (OIDC)",
                "configure-aws-credentials assumes ROLE_ARN for one hour (session gha-destroy-dev-<run id>).",
                FRONT,
            ),
            task(
                "Verify the AWS account",
                "The account id is masked in the log and must equal AWS_ACCOUNT_ID.",
                FRONT,
            ),
            task(
                "Boundary and old stacks",
                "aws/scripts/front_checks.py (read-only): the baseline permissions boundary exists and no stack of the old layout exists.",
                FRONT,
            ),
        ],
    ),
    "x_run": stage(
        "destroy-dev.yml",
        "destroy",
        "Plan or destroy",
        XM,
        "Second part of the destroy job: the coexistence check, then aws/scripts/cfn_deploy.py destroy --env dev works on the root stack stk-useast2-oecalc-sls-dev and its nested stacks.",
        [
            task(
                "Coexistence check",
                "tf_coexistence.py check --mode destroy (read-only): a Terraform state with managed resources fails, and no root stack fails with nothing to destroy.",
                COEX,
            ),
            task(
                "List the stacks (plan)",
                "Mode plan: lists the status of the root stack and of each nested stack, with no write call, and says nothing was destroyed.",
                "Plan or destroy",
                "inputs.mode == plan",
            ),
            task(
                "Delete the root stack",
                "Mode destroy: deletes the root stack (CloudFormation deletes the nested stacks with it) and waits for DELETE_COMPLETE.",
                "Plan or destroy",
                DESTROY,
            ),
            task(
                "Tell the next step",
                "Notice in the log and the summary: run Deploy DEV of shared-resources so Route 53 drops the weighted record, and set API_WEIGHT_SLS to 0.",
                "Closing notice for the owner",
                DESTROY,
            ),
            task(
                "Check nothing is left",
                "aws/scripts/post_destroy_check.py (read-only, 4 retries 60 s apart): tagged resources, untagged kinds and the root stack of the repository; known residues are labelled; exit 1 when something unexpected is left.",
                "Verify nothing is left behind",
                DESTROY,
            ),
        ],
    ),
    "tx_guard": stage(
        "destroy-dev.yml",
        "destroy",
        "Terraform: guards, checks",
        XM,
        "First part of the destroy job, Terraform path (IAC_TOOL = terraform): the CloudFormation steps are skipped. The request, the tools, the configuration, the account and the state bucket are checked before any state is read.",
        [
            task(
                "Reject other IAC_TOOL values",
                "IAC_TOOL must be cloudformation or terraform; any other value stops the job.",
                "Reject an unsupported IaC selector",
            ),
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Check branch and confirm",
                "Only develop is accepted; in mode destroy the input confirm must equal the repository name.",
                "Validate the request",
            ),
            task(
                "Set up Python, script deps",
                "Python 3.14 and a venv with the hash-locked runtime pins of aws/scripts/locks/requirements-runtime.txt.",
                ["Setup Python", "Install script dependencies"],
            ),
            task(
                "Install Terraform, Terragrunt",
                "Composite action setup-iac: Terraform 1.16.2 and Terragrunt 1.1.5, checked against their checksums.",
                "Setup IaC tooling",
            ),
            task(
                "Check block source pins",
                "ci_local.sh terraform-pins, before any credential: every block source is at a release tag whose commit matches block-pins.txt.",
                "Block source pins",
            ),
            task(
                "Check branch and variables",
                "Front checks action: only develop may run dev; AWS_REGION must be us-east-2, and ROLE_ARN and AWS_ACCOUNT_ID must be set.",
                TF_FRONT,
            ),
            task(
                "Assume the role, check account",
                "configure-aws-credentials assumes ROLE_ARN for one hour (session gha-destroy-dev-<run id>); the masked account id must equal AWS_ACCOUNT_ID.",
                TF_FRONT,
            ),
            task(
                "Boundary, old stacks, state",
                "front_checks.py and tf_state_checks.py check-state-bucket (read-only): permissions boundary, no old layout, and the settings of the state bucket.",
                TF_FRONT,
            ),
        ],
    ),
    "tx_run": stage(
        "destroy-dev.yml",
        "destroy",
        "Terraform: plan or destroy",
        XM,
        "Second part of the destroy job, Terraform path: aws/scripts/tf_deploy.py destroy --env dev walks the units in reverse order with a saved destroy plan and the guard in destroy mode.",
        [
            task(
                "Coexistence check",
                "tf_coexistence.py check --mode destroy (read-only): a CloudFormation root stack fails, and no Terraform state fails with nothing to destroy.",
                COEX,
            ),
            task(
                "Read the state bucket name",
                "From SSM /addons/org/tfstate/bucket-name; masked at once and passed on as TG_STATE_BUCKET.",
                "Read the state bucket name",
            ),
            task(
                "Plan and guard each unit",
                "Per unit, in reverse order: inventory from the current state, saved plan -destroy under RUNNER_TEMP, guard in destroy mode. No secret reaches this step; mode plan stops here.",
                TF_X,
            ),
            task(
                "Apply the saved destroy plan",
                "Mode destroy: terragrunt apply of exactly the saved destroy plan the guard read (never a fresh destroy).",
                TF_X,
                DESTROY,
            ),
            task(
                "Tell the next step",
                "Notice in the log and the summary: run Deploy DEV of shared-resources so Route 53 drops the weighted record, and set API_WEIGHT_SLS to 0.",
                "Closing notice for the owner",
                DESTROY,
            ),
            task(
                "Check nothing is left",
                "aws/scripts/post_destroy_check.py --tool terraform (read-only, 4 retries 60 s apart): exit 1 when something unexpected of the repository is left.",
                "Verify nothing is left behind",
                DESTROY,
            ),
        ],
    ),
    "scan": stage(
        "custom-rules-scan.yml",
        "custom-rules-scan",
        "Custom rules scan",
        "ubuntu-latest, 15 min; runs the rules tool of nubesegura-checkov-custom-rules at v1.2.1 (pinned by commit); SCAN_DIRECTORY = aws",
        "Scans aws/ with only the organization custom Checkov controls of the target environment and blocks on a failure without a valid exception. Pull requests from Dependabot or from a fork get no secrets, so the job is skipped for them. No AWS access.",
        [
            task(
                "Check out this repository",
                "Gets this repository into app/, without keeping the credentials.",
                "Check out this repository",
            ),
            task(
                "Check out rules (read token)",
                "Clones the private rules repository at the pinned commit of v1.2.1 with the secret CHECKOV_RULES_READ_TOKEN; a missing or invalid token fails here.",
                "Check out the rules",
            ),
            task(
                "Set up Python 3.12",
                "Python 3.12 with the pip cache of the rules requirements.",
                "Set up Python",
            ),
            task(
                "Install Checkov 3.4.12",
                "pip install of the requirements of the rules repository (Checkov 3.4.12).",
                "Install Checkov",
            ),
            task(
                "Resolve the environment",
                "custom_scan resolve-env: on a pull request the target branch decides, on a push the pushed branch. develop = dev, main = prod.",
                "Resolve the environment",
            ),
            task(
                "Scan with env controls only",
                "custom_scan scan runs Checkov on aws/ with only the custom controls of the environment (dev: SC-AWS-S3-001, 003; prod: 001 to 004); built-in checks do not run. A file Checkov cannot parse stops the scan with an error.",
                SCAN,
            ),
            task(
                "Match central exceptions",
                "A FAILED result, or a REJECTED-SKIP (an inline Checkov skip is not accepted), becomes EXCEPTED only with a valid entry in exceptions.yaml of the rules repository at the pinned commit; an expired entry blocks again.",
                SCAN,
            ),
            task(
                "Write summary, give verdict",
                "Job summary with the rules version, branch, environment and PASSED / FAILED / EXCEPTED / REJECTED-SKIP counts; any FAILED or REJECTED-SKIP left fails the job. No applicable control or no matching resource is green.",
                SCAN,
            ),
        ],
    ),
    "ss_drift": stage(
        "security-scan.yml",
        "drift",
        "Template drift",
        "ubuntu-latest, 10 min, Python 3.14; secret CHECKOV_RULES_READ_TOKEN",
        "Checks that the generated files of the security scan equal the output of the shared template at the pinned commit.",
        [
            task(
                "Check the rules token",
                "Token available: continue. Not available on a pull request (Dependabot or fork): a warning, the next steps are skipped and the job passes. Not available on a push, the schedule or a manual run: the job fails.",
                "Check that the rules token is available",
            ),
            task(
                "Check out both repositories",
                "This repository, and the rules repository at the pinned commit with the read token.",
                ["Check out the repository", "Check out the rules at the pinned commit"],
                RULES_READY,
            ),
            task(
                "Set up Python and generator",
                "Python 3.14 and the hash-pinned dependencies of the template generator.",
                ["Set up Python", "Install the generator dependencies"],
                RULES_READY,
            ),
            task(
                "Compare with the template",
                "generate --check lists the generated files that differ from the template; any difference fails the job.",
                "Compare this copy with the template output",
                RULES_READY,
            ),
        ],
    ),
    "ss_pip": stage(
        "security-scan.yml",
        "pip-audit",
        "pip-audit",
        "ubuntu-latest, 30 min, Python 3.14, no secrets",
        "Looks for known vulnerabilities in every Python dependency manifest of the repository.",
        [
            *scan_setup("Check out the repository"),
            task(
                "Audit every manifest",
                "pip-audit on each manifest. A known vulnerability without a reviewed exception (reason and expiry date, at most 90 days) or an audit that cannot finish fails the job.",
                "Audit every dependency manifest",
            ),
            task(
                "Report that Snyk is skipped",
                "A notice and a summary line say that Snyk is skipped and how to turn it on.",
                "Report that Snyk is skipped",
                SNYK_OFF,
            ),
        ],
    ),
    "ss_snyk": stage(
        "security-scan.yml",
        "snyk",
        "Snyk Open Source",
        "runs only if vars.SKIP_SNYK == false, after pip-audit passes; ubuntu-latest, 45 min, Python 3.14; secret SNYK_TOKEN",
        "Tests every Python dependency manifest with Snyk. Opt-in: skipped unless SKIP_SNYK is 'false'. Without its token, Snyk warns and passes.",
        [
            *scan_setup("Check out the repository"),
            task(
                "Test every manifest",
                "Downloads the pinned Snyk CLI (SHA-256 checked), installs each manifest in a throwaway environment and tests it. A high, critical or unknown severity, or an unexpected error, fails the job; medium and low are only listed. No token, a rejected token or a used-up quota only warns.",
                "Test every dependency manifest",
            ),
        ],
    ),
    "ss_leaks": stage(
        "security-scan.yml",
        "gitleaks",
        "gitleaks",
        "ubuntu-latest, 20 min, Python 3.14, no secrets",
        "Looks for secrets in the commits of the event; the values are redacted.",
        [
            *scan_setup("Check out the repository with its full history"),
            task(
                "Scan the commits",
                "Pinned gitleaks. Pull request: its own commits. Push: the pushed commits (full history for a new branch). Schedule and manual run: full history. It reports file, line, commit and rule, never the value; any finding fails the job.",
                "Scan the commits of this event",
            ),
        ],
    ),
    "ss_dep": stage(
        "security-scan.yml",
        "dependabot-coverage",
        "Dependabot coverage",
        "ubuntu-latest, 10 min, Python 3.14, no secrets",
        "Checks that .github/dependabot.yml covers every folder with a manifest and follows the shared settings.",
        [
            *scan_setup("Check out the repository"),
            task(
                "Check the Dependabot file",
                "Every manifest folder is covered or listed as a known limitation, every configured folder exists, and the file keeps the shared settings: one weekly group, one entry per ecosystem, one open pull request, a group for security updates.",
                "Check the Dependabot configuration",
            ),
        ],
    ),
}

files = {
    "ci.yml": {
        "role": "Repository governance (sensitive files, ignored files, segregated docs, Dependabot paths, account ids), workflow lint, the diagram checks and the entry point of both cloud quality gates. A newer pull request run cancels the older one. It never reaches a cloud.",
        "triggers": [
            "pull request to develop or main",
            "called by deploy-dev.yml and deploy-prod.yml",
        ],
    },
    "aws-ci.yml": {
        "role": "Quality gate of the AWS tree: Python code, Terraform and Terragrunt checks, CloudFormation templates and the deploy scripts. It has no trigger of its own: pull requests and deployments reach it through ci.yml.",
        "triggers": [
            "called by ci.yml (pull request, or a deployment through deploy-dev.yml / deploy-prod.yml)",
        ],
    },
    "azure-ci.yml": {
        "role": "Quality gate of the Azure tree: Python code and Terragrunt format. Pull requests reach it through ci.yml, so it runs once.",
        "triggers": [
            "push to develop or main touching azure/** or .github/workflows/azure-*",
            "called by ci.yml (no paths filter then)",
        ],
    },
    "deploy-dev.yml": {
        "role": "Entry point of dev: runs CI, then the reusable deployment with environment dev; both jobs run only on a manual run, or on a push when RUN_CI_ON_GITHUB is not 'false' and DEPLOY_ON_PUSH is 'true'.",
        "triggers": [
            "push to develop (both jobs skipped unless DEPLOY_ON_PUSH = 'true')",
            "manual (input mode: deploy or review-only); the branch check accepts develop only",
        ],
    },
    "deploy-prod.yml": {
        "role": "Entry point of prod: runs CI, then the reusable deployment with environment prod; both jobs run only on a manual run, or on a push when RUN_CI_ON_GITHUB is not 'false' and DEPLOY_ON_PUSH is 'true'.",
        "triggers": [
            "push to main (both jobs skipped unless DEPLOY_ON_PUSH = 'true')",
            "manual (no inputs); the branch check accepts main only",
        ],
    },
    "deploy.yml": {
        "role": "The reusable deployment (one job). The variable IAC_TOOL picks the path (unset = cloudformation): guards, offline build, front checks with the OIDC login and the coexistence check, then either one reviewed change set of the root stack and its nested stacks (aws/scripts/cfn_deploy.py) or plan, guard and apply per Terragrunt unit (aws/scripts/tf_deploy.py); then the smoke test and, in dev, the rehearsal of that path.",
        "triggers": [
            "called by deploy-dev.yml (dev) and deploy-prod.yml (prod) when their job condition is true"
        ],
    },
    "destroy-dev.yml": {
        "role": "Manual teardown of dev: plan by default, typed confirmation to destroy. IAC_TOOL picks the path: the CloudFormation root stack and its nested stacks, or the Terragrunt units in reverse order with a guarded saved destroy plan. prod has no destroy workflow.",
        "triggers": ["manual (inputs mode, confirm), from develop only"],
    },
    "custom-rules-scan.yml": {
        "role": "Organization custom Checkov rules on aws/: runs the rules tool of the rules repository at v1.2.1. It runs beside CI and the deployments.",
        "triggers": [
            "push to develop or main",
            "pull request to develop or main (skipped for Dependabot and forks)",
        ],
    },
    "security-scan.yml": {
        "role": "Security scan of the dependencies and the git history as five jobs: template drift, pip-audit, gitleaks and Dependabot coverage in parallel, and Snyk Open Source after pip-audit only when the variable SKIP_SNYK is 'false'. Generated from the shared template of the rules repository. A newer commit on a pull request cancels the older run.",
        "triggers": [
            "pull request to develop or main",
            "push to develop or main",
            "weekly schedule (Monday 06:00 UTC, default branch)",
            "manual (no inputs)",
        ],
    },
}

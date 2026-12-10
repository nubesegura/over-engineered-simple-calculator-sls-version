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


TF = "vars.IAC_TOOL == terraform"
CFN = "vars.IAC_TOOL == cloudformation"
DESTROY = "inputs.mode == destroy"
DM = "runs only if manual run or vars.DEPLOY_ON_PUSH == true (job deploy of deploy-dev.yml / deploy-prod.yml); ubuntu-latest, environment: dev|prod, concurrency deploy-<env>"
XM = "ubuntu-latest, 120 min, environment: dev, concurrency deploy-dev (shared with Deploy DEV)"
SCAN = "Scan with the custom rules"
RULES_READY = "the rules token is available"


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
        "Four repository rules checked with git and the file system. No cloud access.",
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
        "ubuntu-latest, Terraform 1.16.2, Terragrunt 1.1.5",
        "Format and convention checks of the Terraform modules and Terragrunt files, then the SAM template. Nothing is planned and no cloud is reached.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Install Terraform, Terragrunt",
                "Composite action setup-iac: pinned Terraform, Terragrunt downloaded and checked against its SHA256SUMS.",
                "Setup IaC Tooling",
            ),
            task(
                "Check Terraform format",
                "terraform fmt -check on aws/terraform/modules.",
                "Terraform Format",
            ),
            task(
                "Check Terragrunt format",
                "terragrunt hcl fmt --check in aws/terraform/environments.",
                "Terragrunt HCL Format",
            ),
            task(
                "Check mandatory tags",
                "root.hcl must hold team-owner, project-name, app-name, repo-name and env-type, and repo-name must equal the repository name.",
                "Validate mandatory tags in root.hcl",
            ),
            task(
                "Check S3 remote state",
                'root.hcl must declare backend = "s3".',
                "Validate S3 remote state",
            ),
            task(
                "Install cfn-lint",
                "pip install cfn-lint; the SAM CLI comes with the runner image.",
                "Setup SAM CLI and cfn-lint",
            ),
            task(
                "Validate the SAM template",
                "sam validate --lint, then cfn-lint, on aws/cloudformation/template.yaml.",
                "Validate SAM Template",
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
        "Guards and login",
        DM,
        "First part of the single deploy job. It starts only on a manual run, or on a push when the repository variable DEPLOY_ON_PUSH is 'true'. Every guard runs before any change, then the job assumes the deployment role of the environment through OIDC.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Check branch matches env",
                "Only develop may deploy dev and only main may deploy prod; anything else stops the job.",
                "Validate branch for the environment",
            ),
            task(
                "Check IAC_TOOL",
                "The GitHub environment variable IAC_TOOL must be terraform or cloudformation; empty or other values stop the job.",
                "Validate IaC Engine Selector",
            ),
            task(
                "Check variables and secrets",
                "AWS_REGION, ROLE_ARN, SUPPORT_EMAIL, AWS_ACCOUNT_ID and the two Cognito variables must be set; with terraform also ROUTE53_ZONE_ID (custom domain) and aws_region of env.hcl equal to AWS_REGION.",
                "Validate environment configuration",
            ),
            task(
                "Set up Python 3.14",
                "Python for the Terragrunt hooks that package the Lambdas and build the layer.",
                "Setup Python (Lambda packaging and layer build hooks)",
            ),
            task(
                "Assume the role (OIDC)",
                "configure-aws-credentials assumes ROLE_ARN with a short-lived session gha-<env>-<run id>.",
                "Configure AWS Credentials",
            ),
            task(
                "Verify the AWS account",
                "The account id is masked in the log and must equal AWS_ACCOUNT_ID; otherwise the job stops before any change.",
                "Verify target AWS account",
            ),
        ],
    ),
    "d_apply": stage(
        "deploy.yml",
        "deploy",
        "Apply and smoke test",
        DM,
        "Second part of the deploy job: exactly one engine runs, chosen by IAC_TOOL, then the smoke test calls the API without a token.",
        [
            task(
                "Install Terraform, Terragrunt",
                "Composite action setup-iac (pinned versions, checksum-verified Terragrunt).",
                "Setup IaC Tooling (Terraform & Terragrunt)",
                TF,
            ),
            task(
                "Terragrunt plan (all units)",
                "terragrunt run --all plan in aws/terraform/environments/<env>/us-east-2; the hooks run package_lambda.py and build_layer.py. The plan is shown, not saved.",
                "Terragrunt Plan",
                TF,
            ),
            task(
                "Terragrunt apply (all units)",
                "terragrunt run --all apply of the same folder, units in dependency order (platform, services, edge).",
                "Terragrunt Apply",
                TF,
            ),
            task(
                "SAM build",
                "sam build --cached --parallel in aws/cloudformation.",
                "SAM Build",
                CFN,
            ),
            task(
                "SAM deploy (one stack)",
                "sam deploy --config-env <env>: stack oecalc-sls-backend-<env> with the parameters of samconfig.toml, no change set confirmation.",
                "SAM Deploy",
                CFN,
            ),
            task(
                "Smoke test: 401 without token",
                "POST /add without a token must return 401 (10 tries, 15 s apart). Terraform: every URL of api_base_urls. SAM: the URL of the ApiBaseUrl output.",
                "Smoke test",
            ),
        ],
    ),
    "x_guard": stage(
        "destroy-dev.yml",
        "destroy",
        "Guards and login",
        XM,
        "First part of the destroy job: the request, the configuration and the account are checked before anything is read from the Terraform state.",
        [
            task("Check out the code", "Gets the repository.", "Checkout Repository"),
            task(
                "Check branch and confirm",
                "Only develop is accepted; in mode destroy the input confirm must equal the repository name.",
                "Validate the request",
            ),
            task(
                "Check variables and secrets",
                "AWS_REGION, ROLE_ARN and AWS_ACCOUNT_ID must be set, and AWS_REGION must equal aws_region of dev/env.hcl.",
                "Validate environment configuration",
            ),
            task(
                "Assume the role (OIDC)",
                "configure-aws-credentials assumes ROLE_ARN (session gha-destroy-dev-<run id>).",
                "Configure AWS Credentials",
            ),
            task(
                "Verify the AWS account",
                "The account id is masked in the log and must equal AWS_ACCOUNT_ID.",
                "Verify target AWS account",
            ),
        ],
    ),
    "x_run": stage(
        "destroy-dev.yml",
        "destroy",
        "Plan and destroy",
        XM,
        "Second part of the destroy job. It works on the Terragrunt units of dev/us-east-2.",
        [
            task(
                "Install Terraform, Terragrunt", "Composite action setup-iac.", "Setup IaC Tooling"
            ),
            task(
                "Plan the destruction",
                "terragrunt run --all plan -destroy (lock timeout 300 s), saved to a temporary text file.",
                "Plan the destruction",
            ),
            task(
                "Write the summary",
                "Adds the plan lines per unit and the first 150 resources to the run summary; in mode plan it says nothing was destroyed.",
                "Summary of what would be destroyed",
            ),
            task(
                "Destroy all units",
                "terragrunt run --all destroy -auto-approve, units in reverse dependency order.",
                "Destroy",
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
                "aws/scripts/post_destroy_check.py (read-only, 4 retries 60 s apart): tagged resources, schedules, roles, secrets, KMS keys and log groups of the repository; exit 1 when something unexpected is left.",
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
        ],
    ),
    "ss_snyk": stage(
        "security-scan.yml",
        "snyk",
        "Snyk Open Source",
        "ubuntu-latest, 45 min, Python 3.14; public repository: runs on every event; secret SNYK_TOKEN",
        "Tests every Python dependency manifest with Snyk. Without its token, Snyk warns and passes.",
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
        "role": "Repository governance (sensitive files, ignored files, segregated docs, Dependabot paths), the diagram checks and the entry point of both cloud quality gates. A newer pull request run cancels the older one. It never reaches a cloud.",
        "triggers": [
            "pull request to develop or main",
            "called by deploy-dev.yml and deploy-prod.yml",
        ],
    },
    "aws-ci.yml": {
        "role": "Quality gate of the AWS tree: Python code, Terraform and Terragrunt format and conventions, SAM template. Pull requests reach it through ci.yml, so it runs once.",
        "triggers": [
            "push to develop or main touching aws/**, .github/workflows/aws-* or deploy*.yml",
            "called by ci.yml (no paths filter then)",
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
        "role": "Entry point of dev: runs CI, then the reusable deployment with environment dev; both jobs run only on a manual run or when DEPLOY_ON_PUSH is 'true'.",
        "triggers": [
            "push to develop (both jobs skipped unless DEPLOY_ON_PUSH = 'true')",
            "manual: always deploys (the deploy guard accepts develop only)",
        ],
    },
    "deploy-prod.yml": {
        "role": "Entry point of prod: runs CI, then the reusable deployment with environment prod; both jobs run only on a manual run or when DEPLOY_ON_PUSH is 'true'.",
        "triggers": [
            "push to main (both jobs skipped unless DEPLOY_ON_PUSH = 'true')",
            "manual: always deploys (the deploy guard accepts main only)",
        ],
    },
    "deploy.yml": {
        "role": "The reusable deployment (one job): guards, OIDC login, then Terragrunt or SAM depending on IAC_TOOL, then a smoke test.",
        "triggers": [
            "called by deploy-dev.yml (dev) and deploy-prod.yml (prod) when their job condition is true"
        ],
    },
    "destroy-dev.yml": {
        "role": "Manual teardown of the Terragrunt units of dev: plan by default, typed confirmation to destroy. prod has no destroy workflow.",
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
        "role": "Security scan of the dependencies and the git history as five parallel jobs: template drift, pip-audit, Snyk Open Source, gitleaks and Dependabot coverage. Generated from the shared template of the rules repository. A newer commit on a pull request cancels the older run.",
        "triggers": [
            "pull request to develop or main",
            "push to develop or main",
            "weekly schedule (Monday 06:00 UTC, default branch)",
            "manual (no inputs)",
        ],
    },
}

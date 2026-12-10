# ruff: noqa: E501 - page text: each sentence stays on one line so a change shows as one line in a diff
"""Scenarios of the pipeline page: which stages run, in which order and how each one ends, per trigger.

Failure scenarios follow the YAML and the scripts it calls.
"""

from typing import Any

from stages import files, stages

sc: list[dict[str, Any]] = []

TF_SKIP = [3, 4]  # SAM build and deploy do not run with IAC_TOOL=terraform
CFN_SKIP = [0, 1, 2]  # Terraform setup, plan and apply do not run with IAC_TOOL=cloudformation
PLAN_SKIP = [3, 4, 5]  # destroy, notice and post-destroy check run only in mode destroy


def ci(
    via: str, fail: str | None = None, at: int | None = None, note: str | None = None
) -> list[dict[str, Any]]:
    """The jobs of ci.yml: governance, docs and the two called gates (all parallel, no needs)."""
    inner = "ci.yml" if via == "ci.yml" else f"ci.yml (from {via})"
    out: list[dict[str, Any]] = []
    for i, s, lane, v in (
        ("gov", "gov", 0, via),
        ("awspy", "aws_py", 1, inner),
        ("awsiac", "aws_iac", 2, inner),
        ("azpy", "az_py", 3, inner),
        ("aziac", "az_iac", 4, inner),
        ("docs", "docs", 5, via),
    ):
        d: dict[str, Any] = {"id": i, "stage": s, "lane": lane, "via": v}
        if i == fail:
            d.update(outcome="failed", failAt=at, note=note)
        out.append(d)
    return out


def ci_all(via: str, outcome: str, note: str) -> list[dict[str, Any]]:
    """The jobs of ci.yml when none of them finishes (skipped or canceled)."""
    return [{**d, "outcome": outcome, "note": note} for d in ci(via)]


CI_LAST = ["gov", "awspy", "awsiac", "azpy", "aziac", "docs"]


def dep(
    via: str,
    tool: str = "terraform",
    fail: str | None = None,
    at: int | None = None,
    note: str | None = None,
    outcome: str | None = None,
    guard_note: str | None = None,
) -> list[dict[str, Any]]:
    """The two parts of the deploy job of deploy.yml, after every job of ci.yml."""
    g: dict[str, Any] = {
        "id": "dguard",
        "stage": "d_guard",
        "lane": 0,
        "after": CI_LAST,
        "via": via,
    }
    a: dict[str, Any] = {
        "id": "dapply",
        "stage": "d_apply",
        "lane": 0,
        "after": ["dguard"],
        "via": via,
    }
    a["skip"] = TF_SKIP if tool == "terraform" else CFN_SKIP
    g["note"] = (
        guard_note
        or "Every guard passes; the job now holds a short-lived session of the deployment role."
    )
    if outcome:  # the whole job never runs (CI failed, push without deploy, run cancelled)
        g.update(outcome=outcome, note=note)
        a.update(outcome="skipped", note="Never starts.")
        a.pop("skip")
    elif fail == "guard":
        g.update(outcome="failed", failAt=at, note=note)
        a.update(outcome="skipped", note="The job stopped in its first part.")
        a.pop("skip")
    elif fail == "apply":
        a.update(outcome="failed", failAt=at, note=note)
    else:
        a["note"] = note or (
            "Terragrunt plans and applies every unit, then the smoke test gets 401 on each prefix."
            if tool == "terraform"
            else "SAM builds and deploys the stack oecalc-sls-backend-<env>, then the smoke test gets 401."
        )
    return [g, a]


def add(
    id: str,
    group: str,
    title: str,
    desc: str,
    res: str,
    ttype: str,
    tt: str,
    ref: str,
    inputs: list[str],
    entry: str,
    st: list[dict[str, Any]],
) -> None:
    sc.append(
        dict(
            id=id,
            group=group,
            title=title,
            desc=desc,
            result=res,
            trigger=dict(type=ttype, title=tt, ref=ref, inputs=inputs, entry=entry),
            stages=st,
        )
    )


# ----------------------------------------------------------------------------- CI
G_CI = "Pull requests and pushes (CI)"


def pr(id: str, title: str, desc: str, res: str, st: list[dict[str, Any]]) -> None:
    add(id, G_CI, title, desc, res, "pr", "Pull request", "to develop or main", [], "ci.yml", st)


pr(
    "pr-green",
    "Pull request, all green",
    "A pull request to develop or main. ci.yml calls both cloud gates, whatever the change, and each gate runs once. The custom rules scan and the security scan start beside it (last groups).",
    "All green; nothing is deployed.",
    ci("ci.yml"),
)
add(
    "push-aws",
    G_CI,
    "Push touching aws/**",
    "A push to develop or main that changes aws/**, .github/workflows/aws-* or deploy*.yml, for example the merge of a pull request.",
    "Green; this workflow deploys nothing.",
    "push",
    "Push (paths aws/**)",
    "develop or main",
    [],
    "aws-ci.yml",
    [
        {"id": "awspy", "stage": "aws_py", "lane": 0, "via": "aws-ci.yml"},
        {"id": "awsiac", "stage": "aws_iac", "lane": 1, "via": "aws-ci.yml"},
    ],
)
add(
    "push-azure",
    G_CI,
    "Push touching azure/**",
    "A push to develop or main that changes azure/** or .github/workflows/azure-*.",
    "Green; nothing is deployed.",
    "push",
    "Push (paths azure/**)",
    "develop or main",
    [],
    "azure-ci.yml",
    [
        {"id": "azpy", "stage": "az_py", "lane": 0, "via": "azure-ci.yml"},
        {"id": "aziac", "stage": "az_iac", "lane": 1, "via": "azure-ci.yml"},
    ],
)
pr(
    "pr-secret",
    "Sensitive file committed",
    "The change adds a file whose name ends in .env, secrets.yml, .pem or .key.",
    "Red; the other jobs still finish. The file must leave the git index (and its secret be rotated).",
    ci("ci.yml", "gov", 1, "git ls-files finds the file; the job fails and prints its name."),
)
pr(
    "pr-ignored",
    "Ignored file committed",
    "The change adds by force a file that .gitignore excludes, for example a local working file.",
    "Red; the other jobs still finish. Remove the file from the git index.",
    ci("ci.yml", "gov", 2, "git ls-files lists a tracked file that matches .gitignore."),
)
pr(
    "pr-docs",
    "Architecture docs removed",
    "docs/architecture-infrastructure.md or docs/architecture-security.md was deleted or renamed.",
    "Red; the other jobs still finish.",
    ci("ci.yml", "gov", 3, "One of the two segregated architecture documents is missing."),
)
pr(
    "pr-dependabot",
    "Dependabot path missing",
    "A directory listed in .github/dependabot.yml was moved or deleted, so Dependabot would skip it without a warning.",
    "Red; the other jobs still finish. Fix the path in dependabot.yml.",
    ci("ci.yml", "gov", 4, "The job prints every listed directory that does not exist."),
)
pr(
    "pr-diagrams",
    "Diagram out of date",
    "A workflow, the SAM template or the diagram data changed, but the committed page or draw.io file was not rebuilt. Moving a YAML step also changes the workflows page (line numbers).",
    "Red; the other jobs still finish. Run the builder named in the error and commit its output.",
    ci("ci.yml", "docs", 3, "A builder --check finds the committed output stale."),
)
pr(
    "pr-awspy",
    "AWS tests or coverage fail",
    "A test of aws/src/calculator_core fails, or coverage drops under 85 percent. ruff, mypy and import-linter fail the same box earlier.",
    "Red; the other jobs still finish.",
    ci("ci.yml", "awspy", 5, "pytest fails or coverage is under 85 percent."),
)
pr(
    "pr-tags",
    "Mandatory tag missing",
    "root.hcl of aws/terraform/environments lost a mandatory tag, or repo-name differs from the repository name.",
    "Red; the SAM template is not validated in this run.",
    ci("ci.yml", "awsiac", 4, "The tag check fails; the later tasks of the job do not run."),
)
pr(
    "pr-sam",
    "SAM template invalid",
    "aws/cloudformation/template.yaml breaks a sam validate --lint or cfn-lint rule.",
    "Red; the other jobs still finish.",
    ci("ci.yml", "awsiac", 7, "sam validate or cfn-lint rejects the template."),
)
pr(
    "pr-azure",
    "Azure gate fails",
    "The Azure Terragrunt files are not formatted, or root.hcl lost the azurerm backend.",
    "Red, even when the change only touches AWS: ci.yml always calls the Azure gate.",
    ci("ci.yml", "aziac", 2, "terragrunt hcl fmt --check finds unformatted files."),
)

pr(
    "pr-update",
    "New commit while CI still runs",
    "A new commit reaches an open pull request while the checks of the previous commit still run.",
    "The older CI run, with the gates it called, is canceled; a new run starts for the new commit (not drawn).",
    ci_all("ci.yml", "canceled", "Canceled: a newer commit replaced this run."),
)

# ----------------------------------------------------------------------------- Deploy DEV
# The caller jobs `ci` and `deploy` of deploy-dev.yml and deploy-prod.yml run only when
# github.event_name == 'workflow_dispatch' || vars.DEPLOY_ON_PUSH == 'true'.
G_DEV = "Deploy DEV"
GATE_OFF = "Skipped: the job condition is false (a push, and the repository variable DEPLOY_ON_PUSH is not 'true')."


def entry(
    group: str,
    file: str,
    branch: str,
    id: str,
    title: str,
    desc: str,
    res: str,
    st: list[dict[str, Any]],
    tool: str,
    trig: str,
    ref: str | None,
) -> None:
    """trig: manual (always deploys), push-on (DEPLOY_ON_PUSH = 'true'), push-off (skipped)."""
    inputs = [f"IAC_TOOL = {tool}"] if trig != "push-off" else []
    if trig != "manual":
        inputs.insert(
            0,
            f"DEPLOY_ON_PUSH = {'true' if trig == 'push-on' else 'not true'} (repository variable)",
        )
    manual = trig == "manual"
    add(
        id,
        group,
        title,
        desc,
        res,
        "manual" if manual else "push",
        "Run workflow (manual)" if manual else f"Push to {branch}",
        ref or branch,
        inputs,
        file,
        st,
    )


def dev(
    id: str,
    title: str,
    desc: str,
    res: str,
    st: list[dict[str, Any]],
    tool: str = "terraform",
    trig: str = "manual",
    ref: str | None = None,
) -> None:
    entry(G_DEV, "deploy-dev.yml", "develop", id, title, desc, res, st, tool, trig, ref)


V = "deploy-dev.yml"
dev(
    "dev-push",
    "Push to develop, no deploy",
    "A push to develop while the repository variable DEPLOY_ON_PUSH is not 'true'. The jobs ci and deploy have the same condition, so both are skipped.",
    "Nothing runs and nothing is deployed. To deploy, run Deploy DEV by hand from develop.",
    ci_all(V, "skipped", GATE_OFF) + dep(V, outcome="skipped", note=GATE_OFF),
    trig="push-off",
)
dev(
    "dev-push-on",
    "Push to develop, deploy on push",
    "A push to develop with the repository variable DEPLOY_ON_PUSH = 'true'. IAC_TOOL of the dev GitHub environment is terraform.",
    "dev is updated by Terragrunt and answers 401 without a token on every prefix.",
    ci(V) + dep(V, "terraform"),
    trig="push-on",
)
dev(
    "dev-tf",
    "Manual run, Terragrunt",
    "Run workflow on Deploy DEV from develop. A manual run always deploys, whatever DEPLOY_ON_PUSH says.",
    "dev is updated by Terragrunt and answers 401 without a token on every prefix.",
    ci(V) + dep(V, "terraform"),
)
dev(
    "dev-cfn",
    "Manual run, SAM",
    "The same run with IAC_TOOL = cloudformation in the dev GitHub environment.",
    "dev is the SAM stack oecalc-sls-backend-dev; the smoke test calls the URL of the stack output.",
    ci(V) + dep(V, "cloudformation"),
    tool="cloudformation",
)
dev(
    "dev-ci",
    "CI fails, nothing deployed",
    "A manual run (or a push with DEPLOY_ON_PUSH = 'true') whose AWS tests fail inside ci.yml.",
    "The deploy job never starts; dev keeps the previous version.",
    ci(V, "awspy", 5, "pytest fails.")
    + dep(V, outcome="skipped", note="Skipped: it needs every job of ci.yml."),
)
dev(
    "dev-tool",
    "IAC_TOOL not set",
    "The dev GitHub environment has no IAC_TOOL variable, or a value other than terraform and cloudformation.",
    "Red before any AWS call. Set IAC_TOOL in the environment and run again.",
    ci(V) + dep(V, fail="guard", at=2, note="The engine selector rejects the value."),
    tool="(empty)",
)
dev(
    "dev-config",
    "Variable or secret missing",
    "For example SUPPORT_EMAIL or one of the two Cognito variables copied from the web page repository is empty.",
    "Red before any AWS call; the log names every missing value.",
    ci(V)
    + dep(V, fail="guard", at=3, note="The configuration check lists what is missing and stops."),
)
dev(
    "dev-branch",
    "Manual run from another branch",
    "Run workflow on Deploy DEV from a feature branch. CI runs; the deploy job starts in the dev environment but the branch guard refuses it.",
    "Red; the dev role is never assumed.",
    ci(V) + dep(V, fail="guard", at=1, note="refs/heads/<branch> cannot deploy dev."),
    ref="feature branch",
)
dev(
    "dev-account",
    "Credentials of another account",
    "ROLE_ARN points to a role of another account than AWS_ACCOUNT_ID.",
    "Red after the login, before any change.",
    ci(V)
    + dep(
        V,
        fail="guard",
        at=6,
        note="The session belongs to a different account; the log shows no account id.",
    ),
)
dev(
    "dev-apply",
    "Terragrunt apply fails",
    "A unit fails during apply (for example the certificate parameter of the shared edge is missing).",
    "Red. Units applied before the failure stay applied. Fix and run again.",
    ci(V)
    + dep(
        V,
        fail="apply",
        at=2,
        note="terragrunt run --all apply stops at the failing unit; the smoke test does not run.",
    ),
)
dev(
    "dev-sam",
    "SAM deploy fails",
    "With IAC_TOOL = cloudformation the change set of the stack fails (for example the certificate parameter does not resolve).",
    "Red. CloudFormation rolls the stack back to its previous state; the smoke test does not run.",
    ci(V)
    + dep(
        V, "cloudformation", fail="apply", at=4, note="sam deploy reports the failed stack update."
    ),
    tool="cloudformation",
)
dev(
    "dev-smoke",
    "Smoke test does not get 401",
    "The apply worked but POST /add without a token keeps answering something other than 401 after 10 tries (DNS not ready, authorizer missing).",
    "Red; the new version stays deployed.",
    ci(V) + dep(V, fail="apply", at=5, note="Ten tries, 15 seconds apart, never return 401."),
)
dev(
    "dev-queued",
    "Waiting run replaced",
    "Two more deploying runs start (manual, or pushes with DEPLOY_ON_PUSH = 'true') while a deployment of dev runs. concurrency deploy-dev never cancels the running job, but only one run may wait: the older waiting one is cancelled.",
    "The running deployment finishes, the newest run deploys after it, the middle one never deploys.",
    ci(V) + dep(V, outcome="canceled", note="Cancelled while waiting for the deploy-dev group."),
)

# ----------------------------------------------------------------------------- Deploy PROD
G_PROD = "Deploy PROD"


def prod(
    id: str,
    title: str,
    desc: str,
    res: str,
    st: list[dict[str, Any]],
    tool: str = "terraform",
    trig: str = "manual",
    ref: str | None = None,
) -> None:
    entry(G_PROD, "deploy-prod.yml", "main", id, title, desc, res, st, tool, trig, ref)


P = "deploy-prod.yml"
prod(
    "prod-push",
    "Push to main, no deploy",
    "A merge to main while the repository variable DEPLOY_ON_PUSH is not 'true'. The jobs ci and deploy have the same condition, so both are skipped.",
    "Nothing runs and nothing is deployed. To deploy, run Deploy PROD by hand from main.",
    ci_all(P, "skipped", GATE_OFF) + dep(P, outcome="skipped", note=GATE_OFF),
    trig="push-off",
)
prod(
    "prod-push-on",
    "Push to main, deploy on push",
    "A merge to main with DEPLOY_ON_PUSH = 'true'. CI runs first, then the deployment.",
    "prod is updated by Terragrunt; the smoke test gets 401 on every prefix.",
    ci(P) + dep(P, "terraform"),
    trig="push-on",
)
prod(
    "prod-tf",
    "Manual run, Terragrunt",
    "Run workflow on Deploy PROD from main. A manual run always deploys, whatever DEPLOY_ON_PUSH says.",
    "prod is updated by Terragrunt; the smoke test gets 401 on every prefix.",
    ci(P) + dep(P, "terraform"),
)
prod(
    "prod-cfn",
    "Manual run, SAM",
    "The same with IAC_TOOL = cloudformation in the prod environment.",
    "prod is the SAM stack oecalc-sls-backend-prod.",
    ci(P) + dep(P, "cloudformation"),
    tool="cloudformation",
)
prod(
    "prod-branch",
    "Manual run from develop",
    "Run workflow on Deploy PROD from develop. CI runs; the branch guard then refuses the deployment.",
    "Red; the prod role is never assumed.",
    ci(P) + dep(P, fail="guard", at=1, note="refs/heads/develop cannot deploy prod."),
    ref="develop",
)

# ----------------------------------------------------------------------------- Destroy DEV
G_X = "Destroy DEV"


def x(
    id: str,
    title: str,
    desc: str,
    res: str,
    mode: str,
    confirm: str,
    ref: str = "develop",
    fail: str | None = None,
    at: int | None = None,
    note: str | None = None,
) -> None:
    g: dict[str, Any] = {
        "id": "xg",
        "stage": "x_guard",
        "lane": 0,
        "via": "destroy-dev.yml",
        "note": "The request, the configuration and the account pass.",
    }
    r: dict[str, Any] = {
        "id": "xr",
        "stage": "x_run",
        "lane": 0,
        "after": ["xg"],
        "via": "destroy-dev.yml",
    }
    if mode == "plan":
        r["skip"] = PLAN_SKIP
        r["note"] = "Only the plan and the summary run; nothing is destroyed."
    else:
        r["note"] = "Every unit is destroyed, then the read-only check finds nothing left."
    if fail == "guard":
        g.update(outcome="failed", failAt=at, note=note)
        r = {
            "id": "xr",
            "stage": "x_run",
            "lane": 0,
            "after": ["xg"],
            "via": "destroy-dev.yml",
            "outcome": "skipped",
            "note": "Never starts.",
        }
    elif fail == "run":
        r.update(outcome="failed", failAt=at, note=note)
    add(
        id,
        G_X,
        title,
        desc,
        res,
        "manual",
        "Run workflow (manual)",
        ref,
        [f"mode = {mode}", f"confirm = {confirm}"],
        "destroy-dev.yml",
        [g, r],
    )


x(
    "x-plan",
    "Plan only (default)",
    "Run workflow with the default mode plan.",
    "The run summary lists what would be destroyed. Nothing is touched.",
    "plan",
    "(empty)",
)
x(
    "x-destroy",
    "Destroy, confirmed",
    "Mode destroy with the repository name typed in confirm. Teardown order across repositories: backends first, then the web page, then shared-resources.",
    "The Terragrunt units of dev are gone; the summary asks to refresh the shared edge and set API_WEIGHT_SLS to 0.",
    "destroy",
    "<repository name>",
)
x(
    "x-confirm",
    "Wrong confirmation text",
    "Mode destroy, but confirm is empty or not the repository name.",
    "Red before any AWS call. Nothing is touched.",
    "destroy",
    "(wrong)",
    fail="guard",
    at=1,
    note="confirm does not equal the repository name.",
)
x(
    "x-branch",
    "Run from another branch",
    "Run workflow from any branch other than develop.",
    "Red before any AWS call.",
    "destroy",
    "<repository name>",
    ref="feature branch",
    fail="guard",
    at=1,
    note="Only develop can destroy dev.",
)
x(
    "x-fail",
    "Destroy fails midway",
    "terragrunt destroy fails on one unit (for example a lock held longer than 300 seconds).",
    "Red. Units destroyed before the failure stay destroyed; the notice and the check do not run. Run again.",
    "destroy",
    "<repository name>",
    fail="run",
    at=3,
    note="The destroy stops at the failing unit.",
)
x(
    "x-left",
    "Something is left behind",
    "The destroy succeeded but the read-only check still finds resources of the repository.",
    "Red; the summary lists every leftover, to be removed by hand.",
    "destroy",
    "<repository name>",
    fail="run",
    at=5,
    note="post_destroy_check.py exits 1 after its retries.",
)

# ----------------------------------------------------------------------------- Custom rules scan
# One job of this repository that runs the rules tool of the rules repository at a pinned commit (v1.2.1). It runs on
# its own, in parallel with the other workflows of the same push or pull request; no workflow needs it.
G_SCAN = "Custom rules scan"
TOKEN = "secret CHECKOV_RULES_READ_TOKEN"  # noqa: S105 - names the secret; holds no value


def scan(
    id: str,
    title: str,
    desc: str,
    res: str,
    ttype: str,
    tt: str,
    ref: str,
    note: str,
    token: str = "set",  # noqa: S107 - page label (set or missing), not a credential
    at: int | None = None,
) -> None:
    st: dict[str, Any] = {
        "id": "scan",
        "stage": "scan",
        "lane": 0,
        "via": "custom-rules-scan.yml",
        "note": note,
    }
    if at is not None:
        st.update(outcome="failed", failAt=at)
    add(
        id,
        G_SCAN,
        title,
        desc,
        res,
        ttype,
        tt,
        ref,
        ["SCAN_DIRECTORY = aws", f"{TOKEN} = {token}"],
        "custom-rules-scan.yml",
        [st],
    )


scan(
    "scan-pr-dev",
    "Pull request to develop (dev)",
    "Every pull request to develop. The target branch decides the environment: develop = dev, so the controls SC-AWS-S3-001 and SC-AWS-S3-003 run.",
    "Green: no resource of aws/ matches these controls. CI runs beside it.",
    "pr",
    "Pull request",
    "to develop",
    "Rules v1.2.1, environment dev, controls SC-AWS-S3-001 and SC-AWS-S3-003; no matching resource, so the scan passes.",
)
scan(
    "scan-push-main",
    "Push to main (prod)",
    "A merge to main. The pushed branch decides the environment: main = prod, so SC-AWS-S3-001 to SC-AWS-S3-004 run.",
    "Green: no resource of aws/ matches these controls.",
    "push",
    "Push to main",
    "main",
    "Environment prod, controls SC-AWS-S3-001 to SC-AWS-S3-004; no matching resource, so the scan passes.",
)
scan(
    "scan-blocked",
    "S3 bucket without the controls",
    "If a change adds an aws_s3_bucket under aws/ without its aws_s3_bucket_public_access_block (or silences the control with an inline checkov:skip).",
    "Red check on the pull request. An accepted failure needs an exception with a reason and an expiry date in the rules repository.",
    "pr",
    "Pull request",
    "to develop",
    "SC-AWS-S3-001 and SC-AWS-S3-003 report FAILED (or REJECTED-SKIP for an inline skip) and no valid exception covers them: the job fails.",
    at=7,
)
scan(
    "scan-token",
    "Read token missing or invalid",
    "The secret CHECKOV_RULES_READ_TOKEN is not set, has expired or cannot read the private rules repository.",
    "Red before any scan: nothing was checked. Store a valid read-only token in the secret and run the job again.",
    "pr",
    "Pull request",
    "to develop or main",
    "The checkout of the rules repository fails; Python, Checkov and the scan never run.",
    token="(missing or expired)",  # noqa: S106 - page label, not a credential
    at=1,
)
scan(
    "scan-parse",
    "IaC file cannot be parsed",
    "A file under aws/ that Checkov cannot read, for example a broken .tf file.",
    "Red with an error, not a pass: an unreadable file cannot hide a failure (fails closed).",
    "push",
    "Push to develop",
    "develop",
    "Checkov reports a parsing error and the scan stops.",
    at=5,
)

st_skip: dict[str, Any] = {
    "id": "scan",
    "stage": "scan",
    "lane": 0,
    "via": "custom-rules-scan.yml",
    "outcome": "skipped",
    "note": "Skipped: the job condition is false for pull requests from Dependabot or from a fork.",
}
add(
    "scan-bot",
    G_SCAN,
    "PR from Dependabot or a fork",
    "GitHub gives no secrets to these pull requests, and the rules are checked out with one, so the job is skipped.",
    "Skipped. The scan runs on the push to develop or main after the merge.",
    "pr",
    "Pull request",
    "from Dependabot or a fork",
    ["no repository secrets in this run"],
    "custom-rules-scan.yml",
    [st_skip],
)

# ----------------------------------------------------------------------------- Security scan
# Five parallel jobs, generated from the shared template of the rules repository.
G_SEC = "Security scan"
NO_TOKEN = "Without its token, Snyk warns and passes."  # noqa: S105 - page text, not a credential


def sec(
    id: str,
    title: str,
    desc: str,
    res: str,
    over: dict[str, dict[str, Any]] | None = None,
    ttype: str = "pr",
    tt: str = "Pull request",
    ref: str = "to develop or main",
    inputs: list[str] | None = None,
) -> None:
    """over: extra keys (outcome, failAt, skip, note) per job: drift, pip, snyk, leaks, dep."""
    st = [
        {
            "id": k,
            "stage": f"ss_{k}",
            "lane": n,
            "via": "security-scan.yml",
            **(over or {}).get(k, {}),
        }
        for n, k in enumerate(("drift", "pip", "snyk", "leaks", "dep"))
    ]
    add(id, G_SEC, title, desc, res, ttype, tt, ref, inputs or [], "security-scan.yml", st)


def red(at: int, note: str) -> dict[str, Any]:
    return {"outcome": "failed", "failAt": at, "note": note}


OTHERS = "Red; the other four jobs still finish."
BOT_SKIP = {
    "skip": [1, 2, 3],
    "note": "The rules token is not available: the job warns, skips the comparison and passes.",
}

sec(
    "sec-pr",
    "Pull request, all green",
    "Every pull request to develop or main. The five jobs run in parallel, beside CI and the custom rules scan.",
    "Five green jobs.",
    {"leaks": {"note": "Scans only the commits of the pull request."}},
)
sec(
    "sec-push",
    "Push to develop or main",
    "Every push to develop or main, for example the merge of a pull request.",
    "Five green jobs.",
    {"leaks": {"note": "Scans the commits of the push."}},
    "push",
    "Push or merge",
    "develop or main",
)
sec(
    "sec-week",
    "Weekly schedule",
    "Every Monday at 06:00 UTC on the default branch. It finds new advisories even when no code changed.",
    "Five green jobs, or red when an advisory was published for a dependency in use.",
    {"leaks": {"note": "Scans the full history."}},
    "schedule",
    "Monday 06:00 UTC",
    "develop (default branch)",
)
sec(
    "sec-manual",
    "Manual run",
    "Run workflow on the security scan. It has no inputs.",
    "The same five jobs as the schedule, on the chosen branch.",
    {"leaks": {"note": "Scans the full history."}},
    "manual",
    "Run workflow (manual)",
    "the chosen branch",
)
sec(
    "sec-bot",
    "PR from Dependabot or a fork",
    "GitHub gives no repository secrets to these pull requests.",
    "Green with warnings; the full checks run on the push after the merge.",
    {"drift": BOT_SKIP, "snyk": {"note": NO_TOKEN}},
    ref="from Dependabot or a fork",
    inputs=["no repository secrets in this run"],
)
sec(
    "sec-nosnyk",
    "Snyk without its token",
    "The secret SNYK_TOKEN is not available to the run.",
    "Green with a warning: the other four jobs still check the change.",
    {"snyk": {"note": NO_TOKEN}},
    inputs=["SNYK_TOKEN not available"],
)
sec(
    "sec-leak",
    "gitleaks finds a secret",
    "A commit of the pull request holds something that looks like a secret.",
    OTHERS
    + " The summary gives file, line, commit and rule, never the value. A real secret is rotated.",
    {"leaks": red(2, "gitleaks reports a finding.")},
)
sec(
    "sec-vuln",
    "Vulnerable Python package",
    "A package of a dependency manifest has a known vulnerability without a reviewed exception.",
    OTHERS + " Update the package, or add a reviewed exception with an expiry date.",
    {"pip": red(2, "pip-audit reports a vulnerability.")},
)
sec(
    "sec-snyk",
    "Snyk finds a high severity",
    "Snyk reports a high or critical severity in a dependency. Medium and low are only listed.",
    OTHERS + " The summary lists the package and its upgrade path.",
    {"snyk": red(2, "A high or critical severity blocks.")},
)
sec(
    "sec-drift",
    "Generated file edited by hand",
    "A generated file of the security scan no longer equals the output of the shared template.",
    OTHERS + " Regenerate the files from the template.",
    {"drift": red(3, "generate --check finds a difference.")},
)
sec(
    "sec-token",
    "Push without the rules token",
    "On a push, the schedule or a manual run the secret CHECKOV_RULES_READ_TOKEN must be available.",
    OTHERS + " Store a valid read-only token and run again.",
    {"drift": red(0, "The rules token is not available and this is not a pull request.")},
    "push",
    "Push or merge",
    "develop or main",
    ["CHECKOV_RULES_READ_TOKEN not available"],
)
sec(
    "sec-cover",
    "Folder not in dependabot.yml",
    "The change adds a dependency manifest in a folder that .github/dependabot.yml does not cover.",
    OTHERS + " Add the folder to dependabot.yml.",
    {"dep": red(2, "A folder with a manifest is not covered.")},
)
sec(
    "sec-update",
    "New commit while it still runs",
    "A new commit reaches an open pull request while the scan of the previous commit still runs.",
    "The older run is canceled; a new run starts for the new commit (not drawn).",
    {
        k: {"outcome": "canceled", "note": "Canceled: a newer commit replaced this run."}
        for k in ("drift", "pip", "snyk", "leaks", "dep")
    },
)

DATA: dict[str, Any] = {
    "title": "Serverless version: GitHub Actions pipelines",
    "subtitle": "Nine workflows: CI, AWS CI, Azure CI, Deploy DEV, Deploy PROD, the reusable deployment, Destroy DEV, the Custom rules scan and the Security scan",
    "asOf": "2026-12-11",
    "source": ".github/workflows/*.yml, .github/actions/setup-iac, aws/scripts/ and scripts/; .github/security-scan/; the rules tool of nubesegura-checkov-custom-rules at v1.2.1",
    "files": files,
    "stages": stages,
    "scenarios": sc,
}

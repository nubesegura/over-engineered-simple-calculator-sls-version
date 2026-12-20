# ruff: noqa: E501 - page text: each sentence stays on one line so a change shows as one line in a diff
"""Scenarios of the pipeline page: which stages run, in which order and how each one ends, per trigger.

Failure scenarios follow the YAML and the scripts it calls.
"""

from typing import Any

from stages import files, stages

sc: list[dict[str, Any]] = []

GUARD_DEV_SKIP = [3]  # the prod rehearsal requirement runs only for prod
APPLY_REVIEW_SKIP = [
    5,
    6,
    7,
    8,
]  # review-only: no execution, no post-deploy, no smoke test, no rehearsal
APPLY_PROD_SKIP = [8]  # the nested policy rehearsal runs only in dev
PLAN_SKIP = [2, 3, 4]  # delete, notice and post-destroy check run only in mode destroy
DESTROY_SKIP = [1]  # the stack list runs only in mode plan
TF_APPLY_REVIEW_SKIP = [
    2,
    3,
    4,
    5,
]  # review-only: no apply, no post-deploy, no smoke test, no rehearsal
TF_APPLY_PROD_SKIP = [5]  # the plan guard rehearsal runs only in dev
TF_PLAN_SKIP = [3, 4, 5]  # apply, notice and post-destroy check run only in mode destroy
SCRIPTS_NO_PR_SKIP = [3]  # the guard change label runs only on pull requests


def ci(
    via: str, fail: str | None = None, at: int | None = None, note: str | None = None
) -> list[dict[str, Any]]:
    """The jobs of ci.yml: governance, actionlint, docs and the two called gates (all parallel, no needs)."""
    inner = "ci.yml" if via == "ci.yml" else f"ci.yml (from {via})"
    out: list[dict[str, Any]] = []
    for i, s, lane, v in (
        ("gov", "gov", 0, via),
        ("lint", "lint", 1, via),
        ("awspy", "aws_py", 2, inner),
        ("awsiac", "aws_iac", 3, inner),
        ("awscfn", "aws_cfn", 4, inner),
        ("awsscr", "aws_scripts", 5, inner),
        ("azpy", "az_py", 6, inner),
        ("aziac", "az_iac", 7, inner),
        ("docs", "docs", 8, via),
    ):
        d: dict[str, Any] = {"id": i, "stage": s, "lane": lane, "via": v}
        if i == "awsscr" and via != "ci.yml":
            d["skip"] = SCRIPTS_NO_PR_SKIP
        if i == fail:
            d.update(outcome="failed", failAt=at, note=note)
        out.append(d)
    return out


def ci_all(via: str, outcome: str, note: str) -> list[dict[str, Any]]:
    """The jobs of ci.yml when none of them finishes (skipped or canceled)."""
    return [{**d, "outcome": outcome, "note": note} for d in ci(via)]


CI_LAST = ["gov", "lint", "awspy", "awsiac", "awscfn", "awsscr", "azpy", "aziac", "docs"]


def dep(
    via: str,
    env: str = "dev",
    mode: str = "deploy",
    fail: str | None = None,
    at: int | None = None,
    note: str | None = None,
    outcome: str | None = None,
    tool: str = "cloudformation",
) -> list[dict[str, Any]]:
    """The three parts of the deploy job of deploy.yml, after every job of ci.yml.

    fail: guard, front or apply (the part that fails at task index `at`).
    tool: the IAC_TOOL path (cloudformation or terraform); each path has its own three stages.
    """
    tf = tool == "terraform"
    g: dict[str, Any] = {
        "id": "dguard",
        "stage": "t_guard" if tf else "d_guard",
        "lane": 0,
        "after": CI_LAST,
        "via": via,
    }
    f: dict[str, Any] = {
        "id": "dfront",
        "stage": "t_front" if tf else "d_front",
        "lane": 0,
        "after": ["dguard"],
        "via": via,
    }
    a: dict[str, Any] = {
        "id": "dapply",
        "stage": "t_apply" if tf else "d_apply",
        "lane": 0,
        "after": ["dfront"],
        "via": via,
    }
    if env == "dev" and not tf:
        g["skip"] = GUARD_DEV_SKIP
    if mode == "review-only":
        a["skip"] = TF_APPLY_REVIEW_SKIP if tf else APPLY_REVIEW_SKIP
    elif env == "prod":
        a["skip"] = TF_APPLY_PROD_SKIP if tf else APPLY_PROD_SKIP
    g["note"] = "Every guard passes and the offline build is ready; no AWS credentials exist yet."
    f["note"] = (
        "The job now holds a one-hour session of the deployment role of the verified account."
    )
    never = {"outcome": "skipped", "note": "Never starts."}
    if outcome:  # the whole job never runs (CI failed, push without deploy, run cancelled)
        g = {**{k: v for k, v in g.items() if k != "skip"}, "outcome": outcome, "note": note}
        f = {**{k: v for k, v in f.items() if k != "skip"}, **never}
        a = {**{k: v for k, v in a.items() if k != "skip"}, **never}
    elif fail == "guard":
        g.update(outcome="failed", failAt=at, note=note)
        f.update(never)
        a = {**{k: v for k, v in a.items() if k != "skip"}, **never}
    elif fail == "front":
        f.update(outcome="failed", failAt=at, note=note)
        a = {**{k: v for k, v in a.items() if k != "skip"}, **never}
    elif fail == "apply":
        a.update(outcome="failed", failAt=at, note=note)
    else:
        a["note"] = note or (
            "Every unit plan passes the guard and is applied, the post-deploy checks pass and the smoke test gets 401."
            if tf
            else "The change set passes the guard and the integrity check, runs, and the smoke test gets 401."
        )
    return [g, f, a]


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
    "push-azure",
    G_CI,
    "Push touching azure/**",
    "A push to develop or main that changes azure/** or .github/workflows/azure-*. aws-ci.yml has no push trigger: on a push the AWS gate runs only inside a deployment.",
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
    "Red; the later checks of the job do not run; the other jobs still finish.",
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
    "pr-ids",
    "Account id in a versioned file",
    "A template, parameter file, workflow or document holds a 12-digit account id or an ARN with an account.",
    "Red; the other jobs still finish. Replace the value with a placeholder.",
    ci("ci.yml", "gov", 5, "no_identifiers.sh prints the file and line of each hit."),
)
pr(
    "pr-diagrams",
    "Diagram out of date",
    "A workflow, a CloudFormation template or the diagram data changed, but the committed page or draw.io file was not rebuilt. Moving a YAML step also changes the workflows page (line numbers).",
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
    "Red; the later tasks of the job do not run; the other jobs still finish.",
    ci("ci.yml", "awsiac", 3, "The tag check fails; the later tasks of the job do not run."),
)
pr(
    "pr-cfn",
    "Template breaks cfn-lint",
    "The root template or a nested template of aws/cloudformation/templates breaks a cfn-lint rule.",
    "Red; sam validate, Checkov and the build of the job do not run; the other jobs still finish.",
    ci("ci.yml", "awscfn", 2, "cfn-lint rejects the template."),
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
# github.event_name == 'workflow_dispatch' || (vars.RUN_CI_ON_GITHUB != 'false' && vars.DEPLOY_ON_PUSH == 'true').
G_DEV = "Deploy DEV"
GATE_OFF = "Skipped: the job condition is false (a push, and the repository variable DEPLOY_ON_PUSH is not 'true' or RUN_CI_ON_GITHUB is 'false')."


def entry(
    group: str,
    file: str,
    branch: str,
    id: str,
    title: str,
    desc: str,
    res: str,
    st: list[dict[str, Any]],
    mode: str | None,
    trig: str,
    ref: str | None,
) -> None:
    """trig: manual (always deploys), push-on (DEPLOY_ON_PUSH = 'true'), push-off (skipped)."""
    inputs = [f"mode = {mode}"] if mode and trig == "manual" else []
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
    mode: str = "deploy",
    trig: str = "manual",
    ref: str | None = None,
) -> None:
    entry(G_DEV, "deploy-dev.yml", "develop", id, title, desc, res, st, mode, trig, ref)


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
    "A push to develop with the repository variable DEPLOY_ON_PUSH = 'true'. The mode is deploy.",
    "The root stack of dev and its nested stacks are updated, the smoke test passes and the nested policy rehearsal runs.",
    ci(V) + dep(V),
    trig="push-on",
)
dev(
    "dev-deploy",
    "Manual run, deploy",
    "Run workflow on Deploy DEV from develop with the default mode deploy. A manual run always deploys, whatever DEPLOY_ON_PUSH says.",
    "dev is updated through one reviewed change set; the smoke test gets 401 and the CORS header; the rehearsal passes.",
    ci(V) + dep(V),
)
dev(
    "dev-review",
    "Manual run, review only",
    "Run workflow on Deploy DEV with mode review-only: the change set is created and checked, nothing is executed.",
    "Green; the job summary lists the changes, the change set is deleted and dev keeps its version.",
    ci(V)
    + dep(
        V,
        mode="review-only",
        note="The guard and the integrity check pass; the change set is deleted and nothing runs after it.",
    ),
    mode="review-only",
)
dev(
    "dev-tf-deploy",
    "Terraform path, deploy",
    "Run workflow on Deploy DEV with the variable IAC_TOOL = terraform and mode deploy. The CloudFormation steps are skipped; the packages are built offline, uploaded, and every Terragrunt unit is planned, guarded and applied in order.",
    "dev is updated unit by unit; the post-deploy checks and the smoke test pass; the plan guard rehearsal prints the evidence line for prod.",
    ci(V) + dep(V, tool="terraform"),
)
dev(
    "dev-tf-review",
    "Terraform path, review only",
    "IAC_TOOL = terraform and mode review-only: every unit is planned and guarded, nothing is applied.",
    "Green; dev keeps its version.",
    ci(V)
    + dep(
        V,
        mode="review-only",
        tool="terraform",
        note="Every plan passes the guard; nothing is applied and nothing runs after it.",
    ),
    mode="review-only",
)
dev(
    "dev-tf-guard",
    "Terraform plan refused",
    "IAC_TOOL = terraform; the plan of a unit would replace or destroy a protected resource.",
    "Red; that unit is not applied (earlier units stay applied) and dev keeps the rest of its version.",
    ci(V)
    + dep(
        V,
        tool="terraform",
        fail="apply",
        at=1,
        note="The guard refuses the saved plan of the unit.",
    ),
)
dev(
    "dev-coexist",
    "Both tools own dev",
    "The selected tool is CloudFormation, but a Terraform state of dev still holds managed resources (or the reverse with IAC_TOOL = terraform).",
    "Red, read-only, before any change: exactly one tool may own the environment.",
    ci(V) + dep(V, fail="front", at=5, note="tf_coexistence.py finds the other tool present."),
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
    "IAC_TOOL set to another value",
    "The variable IAC_TOOL holds a value other than cloudformation or terraform, for example a typo.",
    "Red before any AWS call. Unset IAC_TOOL (the default is cloudformation) or fix the value and run again.",
    ci(V) + dep(V, fail="guard", at=0, note="The selector check rejects the value."),
)
dev(
    "dev-cognito",
    "Cognito variable missing",
    "One of the two Cognito variables copied from the web page repository is empty in the dev GitHub environment.",
    "Red before any AWS call; the log names every missing variable.",
    ci(V) + dep(V, fail="guard", at=4, note="The Cognito check lists what is missing and stops."),
)
dev(
    "dev-branch",
    "Manual run from another branch",
    "Run workflow on Deploy DEV from a feature branch. CI runs and the offline build is done; the branch check of the front checks refuses it.",
    "Red; the dev role is never assumed.",
    ci(V) + dep(V, fail="front", at=0, note="refs/heads/<branch> cannot run dev."),
    ref="feature branch",
)
dev(
    "dev-config",
    "Variable or secret missing",
    "For example SUPPORT_EMAIL or ROLE_ARN is not set in the dev GitHub environment, or AWS_REGION is not us-east-2.",
    "Red before any AWS call; the log names every missing value.",
    ci(V)
    + dep(V, fail="front", at=1, note="The configuration check lists what is missing and stops."),
)
dev(
    "dev-account",
    "Credentials of another account",
    "ROLE_ARN points to a role of another account than AWS_ACCOUNT_ID.",
    "Red after the login, before any change.",
    ci(V)
    + dep(
        V,
        fail="front",
        at=3,
        note="The session belongs to a different account; the log shows no account id.",
    ),
)
dev(
    "dev-front",
    "Account baseline not ready",
    "The baseline permissions boundary or the SAM artifacts bucket of the account add-ons is missing, or a stack of the old layout still exists.",
    "Red, read-only: every front check runs and names the owner action.",
    ci(V) + dep(V, fail="front", at=4, note="front_checks.py reports each failed check."),
)
dev(
    "dev-guard",
    "Change set refused",
    "The change set would remove or replace a resource outside the closed allow-list of AppStack.",
    "Red; the change set is not executed and dev keeps its version. The owner reviews the change.",
    ci(V) + dep(V, fail="apply", at=3, note="cfn_guard refuses the whole root change set."),
)
dev(
    "dev-smoke",
    "Smoke test fails",
    "The change set ran but POST without a token does not answer 401, or OPTIONS lacks the CORS header, after 10 tries (a 403 points to a missing base path mapping or a WAF block).",
    "Red; the new version stays deployed and the rehearsal does not run.",
    ci(V) + dep(V, fail="apply", at=7, note="Ten tries, 15 seconds apart, never pass both checks."),
)
dev(
    "dev-queued",
    "Waiting run replaced",
    "Two more deploying runs start while a deployment of dev runs. concurrency iac-dev never cancels the running job, but only one run may wait: the older waiting one is cancelled.",
    "The running deployment finishes, the newest run deploys after it, the middle one never deploys.",
    ci(V) + dep(V, outcome="canceled", note="Cancelled while waiting for the iac-dev group."),
)

# ----------------------------------------------------------------------------- Deploy PROD
G_PROD = "Deploy PROD"


def prod(
    id: str,
    title: str,
    desc: str,
    res: str,
    st: list[dict[str, Any]],
    trig: str = "manual",
    ref: str | None = None,
) -> None:
    entry(G_PROD, "deploy-prod.yml", "main", id, title, desc, res, st, None, trig, ref)


P = "deploy-prod.yml"
prod(
    "prod-push",
    "Push to main, no deploy",
    "A merge to main while the repository variable DEPLOY_ON_PUSH is not 'true'. The jobs ci and deploy have the same condition, so both are skipped.",
    "Nothing runs and nothing is deployed. To deploy, run Deploy PROD by hand from main.",
    ci_all(P, "skipped", GATE_OFF) + dep(P, "prod", outcome="skipped", note=GATE_OFF),
    trig="push-off",
)
prod(
    "prod-push-on",
    "Push to main, deploy on push",
    "A merge to main with DEPLOY_ON_PUSH = 'true' and PROD_NESTED_POLICY_REHEARSAL = 'passed'. CI runs first, then the deployment.",
    "prod is updated through one reviewed change set; the smoke test passes.",
    ci(P) + dep(P, "prod"),
    trig="push-on",
)
prod(
    "prod-manual",
    "Manual run",
    "Run workflow on Deploy PROD from main. A manual run always deploys, whatever DEPLOY_ON_PUSH says: Deploy PROD has no mode input, so prod has no review-only run (deploy.yml refuses it for prod). The prod environment provides its secrets and, when configured, its approval.",
    "prod is updated through one reviewed change set, then termination protection and the root, DataStack and SecurityStack policies; no web ACL for the API stage is published yet (job summary: prod without WAF; the web portal has its own WAF); the smoke test passes with the web page origin.",
    ci(P) + dep(P, "prod"),
)
prod(
    "prod-tf",
    "Terraform path, manual run",
    "Run workflow on Deploy PROD from main with IAC_TOOL = terraform in the prod environment and PROD_TF_GUARD_REHEARSAL carrying the current guard digest.",
    "prod is updated unit by unit through guarded saved plans; the post-deploy checks and the smoke test pass.",
    ci(P) + dep(P, "prod", tool="terraform"),
)
prod(
    "prod-tf-gate",
    "Terraform guard gate closed",
    "IAC_TOOL = terraform and PROD_TF_GUARD_REHEARSAL is unset or carries another guard digest than the one recomputed.",
    "Red before any AWS call. Run the dev deploy, copy its rehearsal line into the variable and run again.",
    ci(P)
    + dep(
        P, "prod", tool="terraform", fail="guard", at=6, note="tf_deploy.py gate refuses the run."
    ),
)
prod(
    "prod-rehearsal",
    "Rehearsal not recorded",
    "PROD_NESTED_POLICY_REHEARSAL is not 'passed': the dev rehearsal of the nested stack policies has not been recorded by the owner.",
    "Red before any AWS call. Deploy dev, check the rehearsal step, then set the variable.",
    ci(P)
    + dep(P, "prod", fail="guard", at=3, note="Prod is blocked until the rehearsal is recorded."),
)
prod(
    "prod-branch",
    "Manual run from develop",
    "Run workflow on Deploy PROD from develop. CI runs; the branch check of the front checks then refuses the deployment.",
    "Red; the prod role is never assumed.",
    ci(P) + dep(P, "prod", fail="front", at=0, note="refs/heads/develop cannot run prod."),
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
    tool: str = "cloudformation",
) -> None:
    tf = tool == "terraform"
    g: dict[str, Any] = {
        "id": "xg",
        "stage": "tx_guard" if tf else "x_guard",
        "lane": 0,
        "via": "destroy-dev.yml",
        "note": "The request, the configuration and the account pass.",
    }
    r: dict[str, Any] = {
        "id": "xr",
        "stage": "tx_run" if tf else "x_run",
        "lane": 0,
        "after": ["xg"],
        "via": "destroy-dev.yml",
    }
    if mode == "plan":
        r["skip"] = TF_PLAN_SKIP if tf else PLAN_SKIP
        r["note"] = (
            "Every unit gets a guarded destroy plan; nothing is destroyed."
            if tf
            else "Only the list of stacks runs; nothing is destroyed."
        )
    elif tf:
        r["note"] = (
            "Each unit applies its guarded saved destroy plan, then the read-only check finds nothing left."
        )
    else:
        r["skip"] = DESTROY_SKIP
        r["note"] = (
            "The root stack and its nested stacks are deleted, then the read-only check finds nothing left."
        )
    if fail == "guard":
        g.update(outcome="failed", failAt=at, note=note)
        r = {
            "id": "xr",
            "stage": "tx_run" if tf else "x_run",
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
    "The log lists the root stack and each nested stack with its status. Nothing is touched.",
    "plan",
    "(empty)",
)
x(
    "x-destroy",
    "Destroy, confirmed",
    "Mode destroy with the repository name typed in confirm. Teardown order across repositories: backends first, then the web page, then shared-resources.",
    "The root stack of dev and its nested stacks are gone; the summary asks to refresh the shared edge and set API_WEIGHT_SLS to 0.",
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
    at=2,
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
    at=2,
    note="Only develop can destroy dev.",
)
x(
    "x-fail",
    "Destroy fails",
    "The deletion of the root stack does not reach DELETE_COMPLETE (for example a resource CloudFormation cannot delete).",
    "Red. Resources deleted before the failure stay deleted; the notice and the check do not run. Fix and run again.",
    "destroy",
    "<repository name>",
    fail="run",
    at=2,
    note="The stack deletion fails or times out.",
)
x(
    "x-left",
    "Something is left behind",
    "The destroy succeeded but the read-only check still finds resources of the repository.",
    "Red; the summary lists every leftover, to be removed by hand.",
    "destroy",
    "<repository name>",
    fail="run",
    at=4,
    note="post_destroy_check.py exits 1 after its retries.",
)
x(
    "x-tf-plan",
    "Terraform path, plan only",
    "IAC_TOOL = terraform, default mode plan.",
    "Each unit gets a saved destroy plan read by the guard; nothing is applied.",
    "plan",
    "(empty)",
    tool="terraform",
)
x(
    "x-tf-destroy",
    "Terraform path, destroy",
    "IAC_TOOL = terraform, mode destroy with the repository name typed in confirm.",
    "Every unit of dev is destroyed from its guarded saved plan; the summary asks to refresh the shared edge and set API_WEIGHT_SLS to 0.",
    "destroy",
    "<repository name>",
    tool="terraform",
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
SNYK_SKIPPED: dict[str, Any] = {
    "outcome": "skipped",
    "note": "SKIP_SNYK is not 'false' (unset means skip); pip-audit reports it.",
}
SNYK_ON = "variable SKIP_SNYK = false"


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
    over = {"snyk": SNYK_SKIPPED, **(over or {})}
    st = [
        {
            "id": k,
            "stage": f"ss_{k}",
            "lane": n,
            "via": "security-scan.yml",
            **({"after": ["pip"]} if k == "snyk" else {}),
            **over.get(k, {}),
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
    "Every pull request to develop or main. Four jobs run in parallel, beside CI and the custom rules scan; Snyk is opt-in.",
    "Four green jobs; Snyk skipped.",
    {"leaks": {"note": "Scans only the commits of the pull request."}},
)
sec(
    "sec-push",
    "Push to develop or main",
    "Every push to develop or main, for example the merge of a pull request.",
    "Four green jobs; Snyk skipped.",
    {"leaks": {"note": "Scans the commits of the push."}},
    "push",
    "Push or merge",
    "develop or main",
)
sec(
    "sec-week",
    "Weekly schedule",
    "Every Monday at 06:00 UTC on the default branch. It finds new advisories even when no code changed.",
    "Four green jobs (five with SKIP_SNYK = false), or red when an advisory was published for a dependency in use.",
    {"leaks": {"note": "Scans the full history."}},
    "schedule",
    "Monday 06:00 UTC",
    "develop (default branch)",
)
sec(
    "sec-manual",
    "Manual run",
    "Run workflow on the security scan. It has no inputs.",
    "The same jobs as the schedule, on the chosen branch.",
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
    inputs=["no repository secrets in this run", SNYK_ON],
)
sec(
    "sec-nosnyk",
    "Snyk without its token",
    "The secret SNYK_TOKEN is not available to the run.",
    "Green with a warning: the other four jobs still check the change.",
    {"snyk": {"note": NO_TOKEN}},
    inputs=[SNYK_ON, "SNYK_TOKEN not available"],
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
    {
        "pip": red(2, "pip-audit reports a vulnerability."),
        "snyk": {"outcome": "skipped", "note": "Snyk never runs after a failed pip-audit."},
    },
)
sec(
    "sec-snyk",
    "Snyk finds a high severity",
    "Snyk reports a high or critical severity in a dependency. Medium and low are only listed.",
    OTHERS + " The summary lists the package and its upgrade path.",
    {"snyk": red(2, "A high or critical severity blocks.")},
    inputs=[SNYK_ON],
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
        **{
            k: {"outcome": "canceled", "note": "Canceled: a newer commit replaced this run."}
            for k in ("drift", "pip", "leaks", "dep")
        },
        "snyk": {"outcome": "skipped", "note": "Never started: it waits for pip-audit."},
    },
)

DATA: dict[str, Any] = {
    "title": "Serverless version: GitHub Actions pipelines",
    "subtitle": "Nine workflows: CI, AWS CI, Azure CI, Deploy DEV, Deploy PROD, the reusable deployment, Destroy DEV, the Custom rules scan and the Security scan",
    "asOf": "2026-12-19",
    "source": ".github/workflows/*.yml, .github/actions/setup-iac and front-checks, aws/scripts/ and scripts/; .github/security-scan/; the rules tool of nubesegura-checkov-custom-rules at v1.2.1",
    "files": files,
    "stages": stages,
    "scenarios": sc,
}

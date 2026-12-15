# ruff: noqa: E501 - diagram text: each label or sentence stays on one line so a change shows as one line in a diff
"""Dev and prod differences of the backend, read from the repository (shared by the two draw.io builders).

Values come from aws/cloudformation/parameters/{dev,prod}-us-east-2.json and templates/stacks.json; the other
rows restate what the templates, the stack policies and the deploy workflows define (source column). Nothing here
is read from AWS.
"""

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CFN = REPO / "aws" / "cloudformation"
PARAMS = {
    env: json.loads((CFN / "parameters" / f"{env}-us-east-2.json").read_text(encoding="utf-8"))[
        "Parameters"
    ]
    for env in ("dev", "prod")
}
STACKS = json.loads((CFN / "templates" / "stacks.json").read_text(encoding="utf-8"))
PROD_POLICIES = STACKS["prodStackPolicies"]
NESTED = {n["logicalId"]: n["template"] for n in STACKS["nestedStacks"]}


def _resources(template: str) -> list[tuple[str, str, str]]:
    """(logical id, type, condition) of every resource of a template, by a line scan (no YAML tags needed)."""
    text = (CFN / template).read_text(encoding="utf-8")
    body = text.split("\nResources:\n", 1)[1].split("\nOutputs:\n", 1)[0]
    found = []
    for block in re.split(r"\n(?=  [A-Za-z0-9]+:\s*\n)", "\n" + body):
        m = re.match(r"\s*([A-Za-z0-9]+):\s*\n((?:    .*\n?|\s*\n)*)", block)
        if not m:
            continue
        typ = re.search(r"^    Type: (\S+)", m.group(2), re.M)
        cond = re.search(r"^    Condition: (\S+)", m.group(2), re.M)
        if typ:
            found.append((m.group(1), typ.group(1), cond.group(1) if cond else ""))
    return found


RESOURCES = {logical: _resources(tpl) for logical, tpl in NESTED.items()}


def count(stack: str, rtype: str = "", env: str = "dev") -> int:
    """Template resources of a nested stack (optionally of one type) that exist in env (IsProd/HasWebAcl aware)."""
    n = 0
    for _, typ, cond in RESOURCES[stack]:
        if rtype and typ != rtype:
            continue
        if cond == "IsProd" and env != "prod":
            continue
        if cond == "HasWebAcl":
            continue  # no web ACL is published (stacks.json webAclArnParameter is empty)
        n += 1
    return n


ALARM = "AWS::CloudWatch::Alarm"
ALARMS = {env: sum(count(s, ALARM, env) for s in NESTED) for env in ("dev", "prod")}


def _on(v: str) -> str:
    return "on" if v == "true" else "off"


def rows() -> list[tuple[str, str, str, str]]:
    p, q = PARAMS["dev"], PARAMS["prod"]
    waf = STACKS["webAclArnParameter"].get("prod") or ""
    return [
        ("Setting", "dev", "prod", "Source"),
        (
            "Branch and workflow",
            "develop, Deploy DEV",
            "main, Deploy PROD",
            "deploy-dev.yml, deploy-prod.yml",
        ),
        (
            "Deploy modes",
            "deploy or review-only",
            "deploy only (no review-only)",
            "deploy.yml 'Validate the mode'",
        ),
        (
            "Root stack",
            STACKS["environments"]["dev"]["rootStack"],
            STACKS["environments"]["prod"]["rootStack"],
            "stacks.json",
        ),
        (
            "API custom domain",
            p["ApiDomainName"],
            q["ApiDomainName"],
            "parameters/dev|prod-us-east-2.json",
        ),
        ("CORS allowed origin", p["CorsAllowOrigin"], q["CorsAllowOrigin"], "parameters"),
        (
            "Stage throttling (rate / burst)",
            f"{p['ApiThrottlingRateLimit']} / {p['ApiThrottlingBurstLimit']}",
            f"{q['ApiThrottlingRateLimit']} / {q['ApiThrottlingBurstLimit']}",
            "parameters",
        ),
        (
            "API web ACL association (not the web portal)",
            "never (DevInvariants)",
            "when published" + ("" if waf else "; none yet (APIGW-10-PROD-WAF)"),
            "app.yaml HasWebAcl, stacks.json",
        ),
        ("X-Ray tracing", _on(p["EnableXRay"]), _on(q["EnableXRay"]), "parameters, ProdInvariants"),
        ("Log retention (days)", p["LogRetentionDays"], q["LogRetentionDays"], "parameters"),
        (
            "Event archive retention (days)",
            p["EventArchiveRetentionDays"],
            q["EventArchiveRetentionDays"],
            "parameters",
        ),
        (
            "KMS deletion window (days)",
            p["KmsDeletionWindowDays"],
            q["KmsDeletionWindowDays"],
            "parameters",
        ),
        (
            "Table PITR / deletion protection",
            f"{_on(p['TablePointInTimeRecovery'])} / {_on(p['TableDeletionProtection'])}",
            f"{_on(q['TablePointInTimeRecovery'])} / {_on(q['TableDeletionProtection'])}",
            "parameters, data.yaml",
        ),
        (
            "Contributor Insights (table, index)",
            _on(p["TableContributorInsights"]),
            _on(q["TableContributorInsights"]),
            "parameters, data.yaml",
        ),
        (
            "Alarms",
            str(ALARMS["dev"]),
            f"{ALARMS['prod']} (adds API 4XX)",
            "app.yaml IsProd, data.yaml, messaging.yaml",
        ),
        (
            "Stack policies",
            "none (nested allow-all after rehearsal)",
            "root, " + ", ".join(k for k in PROD_POLICIES if k != "root"),
            "stack-policy-*-prod.json, cfn_deploy.py",
        ),
        ("Termination protection", "off", "on", "cfn_deploy.py harden_prod"),
        (
            "Prod gate / rehearsal",
            "rehearses the nested policies",
            "PROD_NESTED_POLICY_REHEARSAL = passed",
            "deploy.yml",
        ),
        (
            "Destroy workflow",
            "Destroy DEV (plan, typed confirm)",
            "none (refused)",
            "destroy-dev.yml",
        ),
        (
            "Cost ceiling per month (design)",
            "5 USD",
            "10 USD",
            "design 002, budgets in the account baseline",
        ),
    ]


def env_table(d, y: int, x: int = 40) -> int:
    """Draws the table at y across the canvas of d; returns the y below it."""
    data = rows()
    w = d.w - 2 * x
    cw = [560, 660, 700, w - 560 - 660 - 700]
    rh = 34
    h = 60 + rh * len(data) + 30
    d.box(
        "envtable",
        x,
        y,
        w,
        h,
        "Dev and prod: what differs (same templates, different parameters and workflow)",
        fill="#f8fafc",
        stroke=d.navy,
        fs=16,
    )
    for r, row in enumerate(data):
        cx = x + 20
        for c, text in enumerate(row):
            head = r == 0
            fill = "#e8eef6" if head else ("#ffffff" if r % 2 else "#f3f6fa")
            if not head and c == 2:
                fill = "#fff4e5"
            d.box(
                f"cell{r}_{c}",
                cx,
                y + 50 + r * rh,
                cw[c] - (40 if c == 3 else 0),
                rh,
                text,
                fill=fill,
                stroke="#c8d2de",
                sw=1,
                valign="middle",
                fs=13,
                bold=head or c == 0,
                arc=0,
                extra="spacingTop=0;spacingBottom=0;",
            )
            cx += cw[c]
    d.text(
        "envnote",
        x + 20,
        y + 50 + rh * len(data) + 4,
        w - 40,
        18,
        "Prod column shaded. The builder reads the values from the parameter files, stacks.json and the "
        "templates; nothing is read from AWS.",
        fs=12,
        fcolor="#ED7100",
    )
    return y + h

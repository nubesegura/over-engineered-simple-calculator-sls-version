# ruff: noqa: E501 - diagram text: each label or sentence stays on one line so a change shows as one line in a diff
"""Layers diagram of the serverless backend, drawn from the CloudFormation templates and the deploy workflows.

Sources: aws/cloudformation/templates (root.yaml, nested/*.yaml, stacks.json, stack-policy-*-prod.json),
aws/cloudformation/parameters/{dev,prod}-us-east-2.json, .github/workflows/deploy*.yml and aws/scripts/cfn_deploy.py.
The table "dev and prod" reads its values from the two parameter files and stacks.json, so a changed parameter
changes the diagram (and --check fails until it is rebuilt).
Usage (from the repository root):
    python scripts/diagrams/architect_layers.py [<docs-dir> [<html-dir>]] [--png]
    python scripts/diagrams/architect_layers.py --check    exit 1 when the committed file is stale
Writes <docs-dir>/architect_layers.drawio (default: docs/ of the repository), the viewer page in
<html-dir> (a temporary folder) and, with --png, <docs-dir>/architect_layers.png.
Seven lanes on one shared column grid, text-only boxes, numbered arrows. Needs drawio_lib.py next to
this file.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drawio_lib import GREY, Diagram  # noqa: E402
from env_differences import env_table  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
args = [a for a in sys.argv[1:] if not a.startswith("--")]
W = 2840
d = Diagram("sls layers", W, 2600, cloud="aws")
d.title_bar(
    "Calculator, serverless version - layered view (dev and prod: one AWS account each, us-east-2, "
    "no VPC)"
)

# name, tint, height
LANES = [
    ("Client", "user", 180),
    ("Edge, identity and API", "net", 180),
    ("Compute", "compute", 180),
    ("Data and messaging", "db", 180),
    ("Alerts and observability", "mgmt", 180),
    ("Platform (not on the request path)", "storage", 180),
    ("Delivery (GitHub Actions)", ("#eef4fb", "#147EBA"), 300),
]
TOP, GAP = 110, 20
COL = {c: 380 + 500 * i for i, c in enumerate("ABCDE")}
BW, BH = 400, 100
PROD_TAG = "PROD ONLY"
DEV_TAG = "DEV ONLY"

Y = []
_y = TOP
for _, _, h in LANES:
    Y.append(_y)
    _y += h + GAP


def lane_y(i):
    return Y[i]


def lane_h(i):
    return LANES[i][2]


def mid(i):
    return lane_y(i) + lane_h(i) / 2


def cx(col):
    return COL[col] + BW / 2


stroke = [d.lane(f"lane{i}", lane_y(i), h, name, tint) for i, (name, tint, h) in enumerate(LANES)]


def node(cid, lane, col, title, role, dy=None, **kw):
    y = lane_y(lane) + ((lane_h(lane) - BH) / 2 if dy is None else dy)
    d.node(
        cid,
        COL[col],
        y,
        kw.pop("w", BW),
        BH,
        title,
        role,
        stroke=kw.pop("stroke", stroke[lane]),
        **kw,
    )


def ext(cid, lane, col, title, role, **kw):
    """Grey dashed box: another repository, the account baseline or the add-ons."""
    node(cid, lane, col, title, role, stroke=GREY, dashed=True, **kw)


# ---- lane 0: client ----------------------------------------------------------------------
BX, BWIDE = COL["A"], COL["C"] + BW - COL["A"]
node(
    "browser",
    0,
    "A",
    "Browser (web page repository)",
    "sends the Cognito ID token in Authorization",
    w=BWIDE,
)

# ---- lane 1: edge, identity and API ------------------------------------------------------
ext("r53", 1, "A", "Route 53 weighted record", "shared-resources repository")
ext("pool", 1, "B", "Cognito user pool", "web page repository, one per environment")
node("api", 1, "C", "API Gateway REST API", "custom domain TLS 1.2, Cognito authorizer")
ext(
    "waf",
    1,
    "D",
    f"API web ACL ({PROD_TAG})",
    "add-ons; not the web portal; none yet",
)

# ---- lane 2: compute ---------------------------------------------------------------------
node("reader", 2, "B", "history-reader", "GET history, query on the index")
node("calc", 2, "C", "calc-add, calc-sub, calc-mul, calc-div", "check claims, compute, put events")
node("writer", 2, "E", "history-writer", "batches of 10, conditional put")

# ---- lane 3: data and messaging ----------------------------------------------------------
node("table", 3, "B", "History table", "DynamoDB on demand, index by-occurred-at")
node("bus", 3, "C", "Event bus and archive", "EventBridge, rules calc-performed, internal-errors")
node("queue", 3, "D", "History queue and DLQ", "SQS, 3 receives, then the DLQ")

# ---- lane 4: alerts and observability ----------------------------------------------------
node("logs", 4, "A", "Log groups (8)", "6 functions, API access and execution")
ext("mail", 4, "B", "Alert recipient", "e-mail subscription, owner")
node("topic", 4, "C", "Errors topic and alerts DLQ", "SNS e-mail, KMS encrypted")
node("alarms", 4, "D", "CloudWatch alarms", "19 in dev, 20 in prod (API 4XX)")
node("xray", 4, "E", f"X-Ray tracing ({PROD_TAG})", "functions and API stage", dashed=True)

# ---- lane 5: platform --------------------------------------------------------------------
node("stack", 5, "A", "Root stack and 4 nested stacks", "Security, Messaging, Data, App")
node("kms", 5, "B", "Workload key", "KMS, rotation on; table, queues, topic")
node("ssm", 5, "C", "Published target", "SSM dns-name and hosted-zone-id")
node("roles", 5, "D", "Function roles (6)", "one per function, baseline boundary")
ext("base", 5, "E", "Account baseline and add-ons", "boundary, deploy role, artifacts bucket")

# ---- lane 6: delivery --------------------------------------------------------------------
node(
    "dev",
    6,
    "A",
    "Deploy DEV (develop)",
    "mode deploy or review-only",
    dy=40,
)
node(
    "prod",
    6,
    "A",
    "Deploy PROD (main)",
    "deploy only; rehearsal must be 'passed'",
    dy=160,
)
node("build", 6, "B", "Build and front checks", "cfn_build, OIDC role, account check", dy=100)
node("guard", 6, "C", "Change set and guard", "root + nested, integrity, cfn_guard", dy=100)
node("exec", 6, "D", "Execute and post-deploy", "prod: policies, termination protection", dy=100)
node("smoke", 6, "E", "Smoke test", "401 without token; dev: policy rehearsal", dy=100)

# ---- arrows (drawn in story order) -------------------------------------------------------
UP = -0.5
at = lambda col: round((cx(col) - BX) / BWIDE, 4)  # noqa: E731
gap12 = lane_y(2) - GAP / 2
d.edge("browser", "r53", (at("A"), 1), (0.5, 0), num="auto", lp=UP)
d.edge("browser", "api", (at("C"), 1), (0.5, 0), num="auto", lp=UP)
d.edge("api", "pool", (0, 0.5), (1, 0.5), num="auto", kind="trust")
d.edge("waf", "api", (0, 0.5), (1, 0.5), num="auto", kind="external")
d.edge("api", "calc", (0.5, 1), (0.5, 0), num="auto", lp=UP)
d.edge(
    "api",
    "reader",
    (0.15, 1),
    (0.5, 0),
    [(COL["C"] + BW * 0.15, gap12), (cx("B"), gap12)],
    num="auto",
    lp=0.5,
)
d.edge("calc", "bus", (0.5, 1), (0.5, 0), num="auto", kind="event", lp=UP)
d.edge("bus", "queue", (1, 0.5), (0, 0.5), num="auto", kind="event")
d.edge(
    "queue", "writer", (0.5, 0), (0, 0.5), [(cx("D"), mid(2))], num="auto", kind="event", lp=-0.3
)
low = lane_y(3) + lane_h(3) - 20
d.edge("writer", "table", (0.5, 1), (0.5, 1), [(cx("E"), low), (cx("B"), low)], num="auto", lp=0.3)
d.edge("reader", "table", (0.5, 1), (0.5, 0), num="auto", lp=UP)
d.edge("bus", "topic", (0.5, 1), (0.5, 0), num="auto", kind="alert", lp=0.6)
d.edge("alarms", "topic", (0, 0.5), (1, 0.5), num="auto", kind="alert")
d.edge("topic", "mail", (0, 0.5), (1, 0.5), num="auto", kind="alert")
corr = COL["B"] - 50
y_build = lane_y(6) + 100
d.edge(
    "dev",
    "build",
    (1, 0.5),
    (0, 0.25),
    [(corr, lane_y(6) + 90), (corr, y_build + 25)],
    num="auto",
    kind="control",
)
d.edge(
    "prod",
    "build",
    (1, 0.5),
    (0, 0.75),
    [(corr, lane_y(6) + 210), (corr, y_build + 75)],
    num="auto",
    kind="control",
)
d.edge("build", "guard", (1, 0.5), (0, 0.5), num="auto", kind="control")
d.edge("guard", "exec", (1, 0.5), (0, 0.5), num="auto", kind="control")
d.edge("exec", "smoke", (1, 0.5), (0, 0.5), num="auto", kind="control")

bottom = d.legend(
    40,
    lane_y(len(LANES) - 1) + lane_h(len(LANES) - 1) + 30,
    W - 80,
    [
        (None, "Request path"),
        (
            1,
            "The browser resolves the shared API host name; Route 53 (shared-resources) picks a backend by weight.",
        ),
        (
            2,
            "HTTPS to the custom domain of this backend, mapped to the REST API stage of the environment.",
        ),
        (
            3,
            "The authorizer verifies the ID token against the user pool of the environment (dashed: trust).",
        ),
        (
            4,
            f"{PROD_TAG}: a regional web ACL of the add-ons for the calculator API (the REST API stage, not the web portal, which has its own WAF in its own repository) is "
            "associated with the stage when its ARN is published; none is published yet, so the prod API runs under "
            "deviation APIGW-10-PROD-WAF. Dev never has one.",
        ),
        (
            5,
            "POST add, sub, mul and div invoke their function; the function checks token_use and aud.",
        ),
        (6, "GET history invokes history-reader."),
        (None, "Asynchronous path and alerts"),
        (
            7,
            "Each calculation puts CalculationPerformed (errors put InternalErrorOccurred) on the bus.",
        ),
        (
            8,
            "Rule calc-performed delivers the event to the history queue (retries, then the history DLQ).",
        ),
        (9, "The queue invokes history-writer in batches of 10."),
        (10, "history-writer stores each calculation once (conditional put on the id)."),
        (11, "history-reader queries the index by-occurred-at, newest first, page by page."),
        (
            12,
            "Rule internal-errors publishes to the errors topic; undeliverable events go to the alerts DLQ.",
        ),
        (
            13,
            "Every alarm (functions, API 5XX, table throttles, DLQs; API 4XX in prod) notifies the topic.",
        ),
        (
            14,
            "The topic e-mails the alert address (SupportEmail, a NoEcho parameter from a GitHub secret).",
        ),
        (None, "Delivery (dev and prod differ)"),
        (
            15,
            f"Deploy DEV from develop, mode deploy or review-only ({DEV_TAG}: review-only stops after "
            "the guard and executes nothing).",
        ),
        (
            16,
            "Deploy PROD from main: deploy only (no mode input; deploy.yml refuses review-only for prod), "
            "blocked until PROD_NESTED_POLICY_REHEARSAL is 'passed'.",
        ),
        (
            17,
            "After the offline build, the OIDC role of the GitHub environment and the account check: one root "
            "change set with the nested stacks, the template integrity check and the guard.",
        ),
        (
            18,
            "Execute; prod then attaches the root, DataStack and SecurityStack policies and termination "
            "protection, and checks the aliases and the web ACL state.",
        ),
        (
            19,
            "Smoke test (401 without a token, CORS); dev then rehearses the prod nested stack policies.",
        ),
    ],
    notes=[
        "Drawn from aws/cloudformation/templates (root.yaml, nested/*.yaml, stacks.json), the parameter files "
        "of dev and prod, .github/workflows/deploy*.yml and aws/scripts/cfn_deploy.py. Grey dashed boxes belong "
        "to other repositories, the account baseline or the add-ons. Dashed boxes marked PROD ONLY exist only "
        "in prod. Platform boxes are not wired: the key encrypts the table, the queues and the topic; the App "
        "stack publishes the SSM target that shared-resources reads.",
        "architect_components.drawio shows the same system with official icons, stack by stack.",
    ],
    title="Flow legend and notes",
)

# ---- dev and prod table (shared with the components diagram) ----------------------------
d.h = env_table(d, bottom + 30) + 40

PAGE = REPO / "docs" / "architect_layers.drawio"
if "--check" in sys.argv:
    # Compare what the builder gives with the committed diagram; writes nothing.
    fresh = d.xml().replace("\r\n", "\n").encode("utf-8")  # same order as Diagram.write
    errors = [f for f in d.validate() if f[0] == "ERROR"]
    if errors or not PAGE.is_file() or PAGE.read_bytes() != fresh:
        print(
            f"FAIL docs/architect_layers.drawio is stale or invalid {errors}: "
            "run python scripts/diagrams/architect_layers.py docs <tmp> --png"
        )
        sys.exit(1)
    print("OK docs/architect_layers.drawio is up to date")
    sys.exit(0)
d.write(
    args[0] if args else REPO / "docs",
    "architect_layers",
    png=(Path(args[0]) / "architect_layers.png")
    if "--png" in sys.argv and args
    else "--png" in sys.argv,
    html_dir=args[1] if len(args) > 1 else None,
)
print("ok", "arrows", sorted(set(d.numbers)))

# ruff: noqa: E501 - diagram text: each label or sentence stays on one line so a change shows as one line in a diff
"""Components diagram of the serverless backend, drawn from the CloudFormation templates.

Sources: aws/cloudformation/templates (root.yaml, nested/*.yaml, stacks.json), the parameter files of dev and prod,
.github/workflows/deploy*.yml and aws/scripts/cfn_deploy.py. Icons are the official AWS Architecture Icons kept
byte for byte in scripts/diagrams/architecture/icons/ (embedded, never redrawn or recoloured).
Usage (from the repository root):
    python scripts/diagrams/architect_components.py [<docs-dir> [<html-dir>]] [--png]
    python scripts/diagrams/architect_components.py --check    exit 1 when the committed file is stale
Writes <docs-dir>/architect_components.drawio (default: docs/ of the repository), the viewer page in <html-dir>
(a temporary folder) and, with --png, <docs-dir>/architect_components.png. Needs drawio_lib.py and
env_differences.py next to this file.
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drawio_lib import GREY, Diagram  # noqa: E402
from env_differences import ALARM, ALARMS, NESTED, RESOURCES, STACKS, count, env_table  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ICON_DIR = Path(__file__).resolve().parent / "architecture" / "icons"
args = [a for a in sys.argv[1:] if not a.startswith("--")]

W = 3000
d = Diagram("sls components", W, 3000, cloud="aws")
d.title_bar(
    "Calculator, serverless version - AWS components (dev and prod: same templates, one account each)",
    subtitle="Dashed outline = prod only. Grey dashed = other repository, account baseline or add-ons. "
    "Orange = what one stack deploys.",
)


def svg(key):
    data = (ICON_DIR / f"{key}.svg").read_bytes()
    return "data:image/svg+xml," + base64.b64encode(data).decode("ascii")


def ic(cid, x, y, key, cat, label, lab="below"):
    d.icon(cid, x, y, svg(key), cat, label, lab=lab)


def prod_only(cid, x, y, w=170, h=150):
    """Dashed outline around a prod-only icon (drawn before the icon)."""
    d.box(cid, x - w / 2, y - 55, w, h, "", fill="none", stroke=d.cat["sec"], dashed=True, sw=2)


def tpl(stack):
    return NESTED[stack].split("/")[-1]


def n_res(stack):
    return len(RESOURCES[stack])


# ---- grid ---------------------------------------------------------------------------------------------
ACT = 170  # actors column
X_DOM, X_API = 640, 880
X_CALC = [1100, 1240, 1380, 1520]
X_GRP = (1020, 1620)  # calc group box
X_BUS = (X_GRP[0] + X_GRP[1]) // 2  # 1320
X_WRITER, X_READER = 1800, 2260
X_ARCH, X_RCP, X_Q = 1080, 1560, 1800
X_BAND = (2580, 2780)
X_KMS = 2770
R_TOP = 220  # other repositories band
R1, R2 = 640, 900  # App rows
B_ROWS = (600, 780, 960)  # App cross-cutting column
M1, M2 = 1260, 1480  # Messaging and Data rows
R_BASE = 1820  # account baseline row

# ---- containers ---------------------------------------------------------------------------------------
d.container(
    "other",
    360,
    130,
    1000,
    230,
    "Other repositories (not deployed here)",
    kind="external",
    title="bottom",
)
d.container(
    "account",
    360,
    380,
    2600,
    1620,
    "AWS account of the environment: dev account or prod account (no VPC)",
    kind="account",
    title="bottom",
)
d.container("region", 380, 410, 2560, 1560, "Region us-east-2", kind="region")
d.container(
    "root",
    400,
    440,
    2520,
    1240,
    f"Root stack {STACKS['environments']['dev']['rootStack'].removesuffix('-dev')}-&lt;env&gt; "
    "(root.yaml: 4 nested stacks)",
    kind="stack",
    align="right",
)
d.container(
    "app",
    420,
    480,
    2480,
    620,
    f"AppStack ({tpl('AppStack')}, {n_res('AppStack')} resources)",
    kind="stack",
    align="right",
)
d.container(
    "msg",
    420,
    1140,
    1620,
    500,
    f"MessagingStack ({tpl('MessagingStack')}, {n_res('MessagingStack')} resources)",
    kind="stack",
    title="bottom",
)
d.container(
    "data",
    2080,
    1140,
    380,
    500,
    f"DataStack ({tpl('DataStack')}, {n_res('DataStack')})",
    kind="stack",
    title="bottom",
)
d.container(
    "sec",
    2500,
    1140,
    400,
    500,
    f"SecurityStack ({tpl('SecurityStack')}, {n_res('SecurityStack')})",
    kind="stack",
    title="bottom",
)
d.container("grp", X_GRP[0], 570, X_GRP[1] - X_GRP[0], 150, "", kind="band")
d.container(
    "cross",
    2480,
    520,
    400,
    560,
    "Per function and API, not wired",
    kind="band",
    title="bottom",
)
d.container(
    "base",
    400,
    1720,
    1300,
    230,
    "Account baseline and add-ons (same account, not deployed here)",
    kind="external",
    title="bottom",
)

# ---- prod-only outlines (before the icons) -------------------------------------------------------------
d.box("po_assoc", 665, R2 - 55, 275, 150, "", fill="none", stroke=d.cat["sec"], dashed=True, sw=2)
prod_only("po_waf", X_API, R_BASE)
prod_only("po_xray", X_BAND[1], B_ROWS[2], w=180)

# ---- actors -------------------------------------------------------------------------------------------
ic("browser", ACT, R1, "client-light", "user", "Browser<br>(web page)")
ic("mail", ACT, M2, "sns-email-notification", "integ", "Alert e-mail<br>(SupportEmail)")
ic("gh", ACT, R_BASE, "git-repository-light", "user", "GitHub Actions<br>(generic icon)")

# ---- other repositories -------------------------------------------------------------------------------
ic("r53", 440, R_TOP, "route-53", "net", "Route 53 weighted<br>shared-resources")
ic(
    "cert",
    X_DOM,
    R_TOP,
    "ssm-parameter-store",
    "mgmt",
    "api-certificate-arn<br>shared-resources",
    lab="above",
)
ic("pool", X_API, R_TOP, "cognito", "sec", "Cognito user pool<br>web page repository", lab="above")

# ---- AppStack -----------------------------------------------------------------------------------------
ic(
    "dom",
    X_DOM,
    R1,
    "api-gateway-endpoint",
    "net",
    "Custom domain<br>TLS 1.2, regional",
    lab="below",
)
ic("api", X_API, R1, "api-gateway", "net", "apig-useast2-<br>oecalc-&lt;env&gt;")
for i, op in enumerate(("add", "sub", "mul", "div")):
    ic(f"fn_{op}", X_CALC[i], 625, "lambda-function", "compute", f"calc-{op}")
ic("writer", X_WRITER, R1, "lambda-function", "compute", "history-writer<br>batch 10", lab="left")
ic(
    "reader",
    X_READER,
    R1,
    "lambda-function",
    "compute",
    "history-reader<br>query index",
    lab="right",
)
ic("ssm", 540, R2, "ssm-parameter-store", "mgmt", "api-backends/sls/<br>dns-name, zone id")
ic("assoc", X_API, R2, "waf", "sec", "API WebACLAssociation<br>prod, when published", lab="left")
app_alarms = count("AppStack", ALARM, "dev")
ic(
    "roles",
    X_BAND[0],
    B_ROWS[0],
    "iam-role",
    "sec",
    "Roles (6), boundary<br>iamr-...-&lt;fn&gt;-&lt;env&gt;",
)
ic("logs", X_BAND[1], B_ROWS[0], "cloudwatch-logs", "mgmt", "Log groups (8)<br>14 d dev, 90 d prod")
ic("ver", X_BAND[0], B_ROWS[1], "lambda", "compute", "Versions and<br>alias live (6)")
ic("layer", X_BAND[1], B_ROWS[1], "lambda", "compute", "Base layer<br>lyr-...-base-&lt;env&gt;")
ic(
    "alarms",
    X_BAND[0],
    B_ROWS[2],
    "cloudwatch-alarm",
    "mgmt",
    f"Alarms {app_alarms} dev,<br>{app_alarms + 1} prod (API 4XX)",
)
d.box(
    "xray",
    X_BAND[1] - 75,
    B_ROWS[2] - 35,
    150,
    70,
    "X-Ray tracing<br>prod only",
    fill="#ffffff",
    stroke=GREY,
    sw=1,
    valign="middle",
    align="center",
    fs=13,
    bold=False,
)

# ---- MessagingStack -----------------------------------------------------------------------------------
ic("dlqalarms", 600, M1, "cloudwatch-alarm", "mgmt", "DLQ alarms (2)")
ic("arch", X_ARCH, M1, "eventbridge", "integ", "Event archive<br>14 d dev, 30 d prod")
ic(
    "bus",
    X_BUS,
    M1,
    "eventbridge-custom-event-bus",
    "integ",
    "evb-useast2-<br>oecalc-&lt;env&gt;",
    lab="right",
)
ic("rcp", X_RCP, M1, "eventbridge-rule", "integ", "Rule<br>calc-performed")
ic("queue", X_Q, M1, "sqs-queue", "integ", "History queue<br>KMS, 4 days", lab="right")
ic("topic", X_ARCH, M2, "sns-topic", "integ", "Errors topic<br>KMS encrypted")
ic("rie", X_BUS, M2, "eventbridge-rule", "integ", "Rule<br>internal-errors")
ic("adlq", X_RCP, M2, "sqs-queue", "integ", "Alerts DLQ<br>14 days")
ic("hdlq", X_Q, M2, "sqs-queue", "integ", "History DLQ<br>14 days")

# ---- DataStack and SecurityStack ----------------------------------------------------------------------
ic("table", X_READER, M1, "dynamodb-table", "db", "tb-useast2-oecalc-<br>history-&lt;env&gt;")
ic(
    "talarms",
    X_READER,
    M2,
    "cloudwatch-alarm",
    "mgmt",
    f"Throttle alarms ({count('DataStack', ALARM)})",
)
ic("kms", X_KMS, M1, "kms", "sec", "Key and alias<br>rotation on")

# ---- account baseline and add-ons ---------------------------------------------------------------------
ic("role", X_DOM, R_BASE, "iam-role", "sec", "Deploy role (OIDC)<br>per environment")
ic("waf", X_API, R_BASE, "waf", "sec", "API web ACL (regional)<br>prod, not published")
ic("bucket", 1240, R_BASE, "s3-bucket", "storage", "Artifacts bucket<br>add-ons")

# ---- arrows (story order) -----------------------------------------------------------------------------
H = 39  # half icon
d.edge("browser", "r53", (0.5, 0), (0, 0.5), [(ACT, R_TOP)], num="auto")
d.edge("browser", "dom", (1, 0.5), (0, 0.5), num="auto", lp=-0.6)
d.edge("cert", "dom", (0.5, 1), (0.5, 0), num="auto", kind="event", lp=0.55)
d.edge("dom", "api", (1, 0.5), (0, 0.5), num="auto")
d.edge(
    "api",
    "pool",
    (0.3, 0),
    (0.5, 1),
    [(X_API - 0.2 * 78 + 0.0, R_TOP + H)],
    num="auto",
    kind="trust",
    lp=0.55,
)
d.edge("waf", "assoc", (0.5, 0), (0.5, 1), num="auto", kind="external", lp=0.3)
d.edge(
    "assoc",
    "api",
    (1, 0.5),
    (1, 0.85),
    [(950, R2), (950, R1 - H + 0.85 * 78)],
    num="auto",
    kind="external",
)
d.edge("api", "grp", (1, 0.5), (0, (R1 - 570) / 150), num="auto")
y_top = 545
d.edge(
    "api",
    "reader",
    (0.8, 0),
    (0.5, 0),
    [(X_API - H + 0.8 * 78, y_top), (X_READER, y_top)],
    num="auto",
    lp=0.2,
)
d.edge("grp", "bus", (0.5, 1), (0.5, 0), num="auto", kind="event", lp=0.4)
d.edge("bus", "arch", (0, 0.5), (1, 0.5), num="auto", kind="replication")
d.edge("bus", "rcp", (1, 0.15), (0, 0.15), num="auto", kind="event", lp=0.45)
d.edge("rcp", "queue", (1, 0.5), (0, 0.5), num="auto", kind="event")
d.edge("queue", "writer", (0.5, 0), (0.5, 1), num="auto", kind="event", lp=0.3)
d.edge("queue", "hdlq", (0.5, 1), (0.5, 0), num="auto", kind="event")
x_corr = 2060
d.edge(
    "writer",
    "table",
    (1, 0.5),
    (0, 0.25),
    [(x_corr, R1), (x_corr, M1 - H + 0.25 * 78)],
    num="auto",
    lp=0.1,
)
d.edge("reader", "table", (0.5, 1), (0.5, 0), num="auto", lp=0.3)
d.edge("bus", "rie", (0.5, 1), (0.5, 0), num="auto", kind="event")
d.edge("rie", "topic", (0, 0.5), (1, 0.5), num="auto", kind="alert")
d.edge("rie", "adlq", (1, 0.5), (0, 0.5), num="auto", kind="alert")
y_low = 1585
d.edge(
    "alarms",
    "topic",
    (1, 0.5),
    (0.5, 1),
    [(2650, B_ROWS[2]), (2650, y_low), (X_ARCH, y_low)],
    num="auto",
    kind="alert",
    lp=-0.2,
)
d.edge("topic", "mail", (0, 0.5), (1, 0.5), num="auto", kind="alert", lp=0.3)
d.edge("gh", "role", (1, 0.5), (0, 0.5), num="auto", kind="trust", lp=-0.4)
d.edge("gh", "root", (0.5, 0), (0, 0.9677), [(ACT, 1640)], num="auto", kind="control", lp=-0.5)
d.edge("bucket", "root", (0.5, 0), (0.3333, 1), num="auto", kind="control")

bottom = d.legend(
    40,
    2030,
    W - 80,
    [
        (None, "Request"),
        (
            1,
            "The browser resolves the shared API host name; the weighted record of shared-resources picks a backend.",
        ),
        (2, "HTTPS to the regional custom domain (TLS 1.2); the execute-api endpoint is disabled."),
        (
            3,
            "At deploy time the custom domain resolves the certificate ARN from SSM (written by shared-resources).",
        ),
        (4, "The base path mapping sends the domain root to the stage dev or prod."),
        (
            5,
            "The Cognito authorizer verifies the ID token against the pool of the environment (trust).",
        ),
        (
            (6, 7),
            "Prod only: the regional web ACL of the add-ons for the calculator API (not the web portal, which has its own WAF in its own repository) is associated with the "
            "REST API stage when its ARN is published; none is published yet (deviation APIGW-10-PROD-WAF, review by "
            "2027-03-31). Dev never has one.",
        ),
        (
            8,
            "POST add, sub, mul, div invoke their function (alias live); each checks token_use and aud.",
        ),
        (9, "GET history invokes history-reader."),
        (None, "Events, history and alerts"),
        (
            10,
            "Each calculation puts CalculationPerformed; unexpected errors put InternalErrorOccurred.",
        ),
        (11, "The archive keeps a copy of every event: 14 days in dev, 30 in prod."),
        (
            (12, 13),
            "Rule calc-performed sends the event to the history queue (retries, then the history DLQ).",
        ),
        (
            14,
            "The queue invokes history-writer in batches of 10 (max concurrency 5, partial failures).",
        ),
        (15, "After 3 receives a message moves to the history DLQ (14 days)."),
        (16, "history-writer stores each calculation once (conditional put on the id)."),
        (17, "history-reader queries the index by-occurred-at, newest first."),
        (
            (18, 19),
            "Rule internal-errors publishes to the errors topic, encrypted with the workload key.",
        ),
        (20, "Events the rule cannot deliver go to the alerts DLQ."),
        (
            21,
            f"Every alarm notifies the topic: {ALARMS['dev']} in dev, {ALARMS['prod']} in prod (function errors and "
            "throttles, API 5XX, API 4XX in prod, table and index throttles, two DLQ not empty).",
        ),
        (22, "The topic e-mails the alert address (NoEcho parameter from a GitHub secret)."),
        (None, "Delivery"),
        (23, "GitHub Actions assumes the deploy role of the environment through OIDC."),
        (
            24,
            "One reviewed root change set with the nested stacks (guard, integrity check). Dev: deploy or "
            "review-only. Prod: deploy only, then stack policies and termination protection.",
        ),
        (
            25,
            "The packaged templates and code come from the add-ons artifacts bucket (prefix per environment).",
        ),
    ],
    notes=[
        "Drawn from aws/cloudformation/templates and the parameter files of dev and prod. Each environment is "
        "its own account with the same stacks; only the dashed prod-only parts and the values in the table "
        "below differ. Not wired: the workload key encrypts the table, the three queues and the topic (log "
        "groups use the service key); each function has its own role with the baseline permissions boundary; "
        "the App stack publishes the SSM parameters dns-name and hosted-zone-id that shared-resources reads "
        "for its weighted record. The Lambda permissions, the API deployment and stage, and the event source "
        "mapping are generated from the template and not drawn. X-Ray has no icon in the repository icon "
        "set: a text box is used. GitHub has no official AWS icon: a generic repository icon is used.",
        "Not created here: the API web ACL, WAF logging, AWS Backup, the API Gateway account role, the boundary, the "
        "deploy role, the artifacts bucket, the certificate and DNS records, the Cognito pool, the budgets.",
    ],
    title="Legend and notes",
)
d.h = env_table(d, bottom + 30) + 40

PAGE = REPO / "docs" / "architect_components.drawio"
if "--check" in sys.argv:
    fresh = d.xml().replace("\r\n", "\n").encode("utf-8")
    errors = [f for f in d.validate() if f[0] == "ERROR"]
    if errors or not PAGE.is_file() or PAGE.read_bytes() != fresh:
        print(
            f"FAIL docs/architect_components.drawio is stale or invalid {errors}: "
            "run python scripts/diagrams/architect_components.py docs <tmp> --png"
        )
        sys.exit(1)
    print("OK docs/architect_components.drawio is up to date")
    sys.exit(0)
d.write(
    args[0] if args else REPO / "docs",
    "architect_components",
    png=(Path(args[0]) / "architect_components.png")
    if "--png" in sys.argv and args
    else "--png" in sys.argv,
    html_dir=args[1] if len(args) > 1 else None,
)
print("ok", "arrows", sorted(set(d.numbers)))

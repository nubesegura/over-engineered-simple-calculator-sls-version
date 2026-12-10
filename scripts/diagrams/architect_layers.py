"""Layers diagram of the serverless backend, drawn from the SAM template.

Source: aws/cloudformation/template.yaml.
Usage (from the repository root):
    python scripts/diagrams/architect_layers.py [<docs-dir> [<html-dir>]] [--png]
    python scripts/diagrams/architect_layers.py --check    exit 1 when the committed file is stale
Writes <docs-dir>/architect_layers.drawio (default: docs/ of the repository), the viewer page in
<html-dir> (a temporary folder) and, with --png, <docs-dir>/architect_layers.png.
Five lanes on one shared column grid, text-only boxes, numbered arrows. Needs drawio_lib.py next to
this file.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drawio_lib import GREY, Diagram  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
W = 2500
d = Diagram("sls layers", W, 1600, cloud="aws")
d.title_bar(
    "Calculator, serverless version - layered view (one AWS account per environment, us-east-2, "
    "no VPC)"
)

LANES = [
    ("Client", "user"),
    ("Edge, identity and API", "net"),
    ("Compute", "compute"),
    ("Data and messaging", "db"),
    ("Platform", "mgmt"),
]
TOP, LANE_H, GAP = 110, 180, 20
COL = {"A": 380, "B": 920, "C": 1460, "D": 2000}
BW, BH = 400, 100


def lane_y(i):
    return TOP + i * (LANE_H + GAP)


def mid(i):
    return lane_y(i) + LANE_H / 2


def cx(col):
    return COL[col] + BW / 2


stroke = [d.lane(f"lane{i}", lane_y(i), LANE_H, name, tint) for i, (name, tint) in enumerate(LANES)]


def node(cid, lane, col, title, role, **kw):
    d.node(
        cid,
        COL[col],
        lane_y(lane) + (LANE_H - BH) / 2,
        kw.pop("w", BW),
        BH,
        title,
        role,
        stroke=kw.pop("stroke", stroke[lane]),
        **kw,
    )


BX, BWIDE = COL["A"], COL["C"] + BW - COL["A"]
node(
    "browser",
    0,
    "A",
    "Browser (web page repository)",
    "sends the Cognito ID token in Authorization",
    w=BWIDE,
)
node(
    "gha",
    0,
    "D",
    "GitHub Actions",
    "deploy.yml: sam build, sam deploy (OIDC)",
    stroke=GREY,
    dashed=True,
)
node(
    "r53",
    1,
    "A",
    "Route 53 weighted record",
    "shared-resources repository",
    stroke=GREY,
    dashed=True,
)
node("api", 1, "B", "API Gateway REST API", "custom domain TLS 1.2, Cognito authorizer")
node("pool", 1, "C", "Cognito user pool", "web page repository", stroke=GREY, dashed=True)
node("reader", 2, "A", "history-reader", "GET history, read-only on the table")
node("calc", 2, "B", "calc-add, calc-sub, calc-mul, calc-div", "check claims, compute, put events")
node("writer", 2, "D", "history-writer", "batches of 10, conditional put")
node("table", 3, "A", "History table", "DynamoDB on demand, index by-occurred-at")
node("bus", 3, "B", "Event bus and archive", "EventBridge, two rules")
node("queue", 3, "C", "History queue and DLQ", "SQS, 3 receives, then the DLQ")
node("ssm", 4, "A", "Published target", "SSM dns-name and hosted-zone-id")
node("topic", 4, "B", "Errors topic", "SNS e-mail, alerts DLQ")
node("kms", 4, "C", "Workload key", "KMS, rotation on")
node("stack", 4, "D", "One SAM stack", "oecalc-sls-backend-dev or -prod")

UP = -0.5
at = lambda col: round((cx(col) - BX) / BWIDE, 4)  # noqa: E731
gap12 = lane_y(2) - GAP / 2
d.edge("browser", "r53", (at("A"), 1), (0.5, 0), num="auto", lp=UP)
d.edge("browser", "api", (at("B"), 1), (0.5, 0), num="auto", lp=UP)
d.edge("api", "pool", (1, 0.5), (0, 0.5), num="auto", kind="trust")
d.edge("api", "calc", (0.5, 1), (0.5, 0), num="auto", lp=UP)
d.edge(
    "api",
    "reader",
    (0.15, 1),
    (0.5, 0),
    [(COL["B"] + BW * 0.15, gap12), (cx("A"), gap12)],
    num="auto",
    lp=0.5,
)
d.edge("calc", "bus", (0.5, 1), (0.5, 0), num="auto", kind="event", lp=UP)
d.edge("bus", "queue", (1, 0.5), (0, 0.5), num="auto", kind="event")
d.edge(
    "queue", "writer", (0.5, 0), (0, 0.5), [(cx("C"), mid(2))], num="auto", kind="event", lp=-0.3
)
low = lane_y(3) + LANE_H - 20
d.edge("writer", "table", (0.5, 1), (0.5, 1), [(cx("D"), low), (cx("A"), low)], num="auto")
d.edge("reader", "table", (0.5, 1), (0.5, 0), num="auto", lp=UP)
d.edge("bus", "topic", (0.5, 1), (0.5, 0), num="auto", kind="alert", lp=0.4)

bottom = d.legend(
    40,
    lane_y(len(LANES)) + 10,
    W - 80,
    [
        (
            1,
            "The browser resolves the shared API host name; Route 53 (shared-resources) picks a "
            "backend by weight.",
        ),
        (
            2,
            "HTTPS to the custom domain of this backend, mapped to the REST API stage of the "
            "environment.",
        ),
        (3, "The authorizer verifies the ID token against the user pool (dashed: trust)."),
        (
            4,
            "POST add, sub, mul and div invoke their function; the function checks token_use and "
            "aud.",
        ),
        (5, "GET history invokes history-reader."),
        (
            6,
            "Each calculation puts CalculationPerformed (and errors put InternalErrorOccurred) on "
            "the bus.",
        ),
        (7, "Rule calc-performed delivers the event to the history queue."),
        (8, "The queue invokes history-writer in batches of 10."),
        (9, "history-writer stores each calculation once (conditional put on the id)."),
        (10, "history-reader queries the index, newest first, page by page."),
        (
            11,
            "Rule internal-errors publishes to the errors topic, which e-mails the alert address.",
        ),
    ],
    notes=[
        "Drawn from aws/cloudformation/template.yaml (the SAM engine of deploy.yml). Platform "
        "lane: the workload key encrypts the table, the queues and the topic; the stack publishes "
        "the SSM target that "
        "shared-resources reads; GitHub Actions deploys the stack. Grey dashed boxes belong to "
        "other repositories.",
        "architect_components.drawio shows the components of the Terraform engine (aws/terraform).",
    ],
    title="Flow legend and notes",
)
d.h = bottom + 40

REPO = Path(__file__).resolve().parents[2]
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
    png="--png" in sys.argv,
    html_dir=args[1] if len(args) > 1 else None,
)
print("ok", "arrows", sorted(set(d.numbers)))

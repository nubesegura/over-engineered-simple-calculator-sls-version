# ruff: noqa: E501 - page text: each sentence stays on one line so a change shows as one line in a diff
"""Scenes of the architecture page: nodes, edges and the steps of each scenario, drawn from what the code defines.

Each node and edge belongs to one scene (its id starts with the scene prefix). build.py hides everything else at
the start of a scene, so every scene can place its own nodes in the shared zones of layout.py.
Every claim in a caption must be traceable to aws/cloudformation/ (templates/root.yaml, templates/nested/,
stacks.json, parameters/), aws/scripts/, aws/src/ or .github/workflows/; the README lists the sources.
"""

from typing import Any

from layout import COL, OTH, OUT, X

NODES: dict[str, dict[str, Any]] = {}
EDGES: dict[str, dict[str, Any]] = {}
SCENES: list[dict[str, Any]] = []
_scene = ""


def begin(scene_id: str) -> None:
    global _scene
    _scene = scene_id


def node(
    nid: str,
    slot: dict[str, int],
    kind: str,
    icon: str,
    title: str,
    sub: str,
    detail: str,
    **kw: Any,
) -> None:
    if nid in NODES:
        raise ValueError(f"duplicate node {nid}")
    NODES[nid] = {
        **slot,
        "kind": kind,
        "icon": icon,
        "title": title,
        "sub": sub,
        "detail": detail,
        "scene": _scene,
        **kw,
    }


def edge(eid: str, a: str, b: str, kind: str, label: str = "", **kw: Any) -> None:
    if eid in EDGES:
        raise ValueError(f"duplicate edge {eid}")
    e: dict[str, Any] = {"from": a, "to": b, "kind": kind, "scene": _scene, **kw}
    if label:
        e["label"] = label
    EDGES[eid] = e


def scene(
    tab: str,
    desc: str,
    steps: list[dict[str, Any]],
    late: tuple[str, ...] = (),
    start: dict[str, Any] | None = None,
) -> None:
    SCENES.append(
        {
            "id": _scene,
            "tab": tab,
            "desc": desc,
            "steps": steps,
            "late": list(late),
            "startDelta": start or {},
        }
    )


def step(title: str, text: str, **kw: Any) -> dict[str, Any]:
    return {"title": title, "text": text, **kw}


FN = "Python 3.14, arm64, 256 MB, the shared base layer, a new version and the alias live on every change (Globals of nested/app.yaml); timeout 5 s for the calc functions, 10 s for the history functions."
BROWSER = "The web page of the web page repository, running in the browser. It sends the Cognito ID token of the signed-in user in the Authorization header."
COGNITO = "User pool of the web page repository. API Gateway verifies the ID tokens against it (authorizer CognitoAuth, header Authorization). The pool id reaches the template as the parameter CognitoUserPoolId."
API = "AWS::Serverless::Api CalculatorApi, apig-useast2-oecalc-<env>, stage <env>. Default authorizer CognitoAuth on every method, CORS for GET, POST and OPTIONS, X-Ray only when EnableXRay is true (prod). Throttling 20/40 requests per second in dev, 50/100 in prod. The SAM transform creates the deployment and the stage."
DOMAIN = "AWS::ApiGateway::DomainName ApiCustomDomain: regional endpoint, TLS_1_2, certificate ARN resolved from SSM /oecalc/<env>/api-certificate-arn. ApiDomainName is required because the execute-api endpoint is disabled: api.over-engineered-simple-calculator.dev.nube-segura.com in dev, api.over-engineered-simple-calculator.nube-segura.com in prod."
BUS = "AWS::Events::EventBus evb-useast2-oecalc-<env>. Its policy lets only principals of this account put events; an archive keeps every event."
TABLE = "tb-useast2-oecalc-history-<env>: on demand, hash key id, index by-occurred-at (record_type, occurred_at_id), encrypted with the workload key. Point-in-time recovery, deletion protection and Contributor Insights only in prod (DataStack)."

# =====================================================================================================
# 1. Calculation request
# =====================================================================================================
begin("request")
node("r_browser", OUT(300), "client", "client-light", "Browser", "with ID token", BROWSER)
node(
    "r_r53",
    OTH(130),
    "edge",
    "route-53",
    "Route 53",
    "weighted DNS",
    "Owned by the shared-resources repository. One weighted alias record per backend; this backend is registered as sls through the two SSM parameters it publishes (scene 7).",
)
node("r_cog", OTH(440), "auth", "cognito", "Cognito pool", "web page repo", COGNITO)
node(
    "r_dom",
    COL(0, 300),
    "edge",
    "api-gateway-endpoint",
    "Custom domain",
    "TLS 1.2, regional",
    DOMAIN,
)
node("r_api", COL(0, 440), "edge", "api-gateway", "REST API", "stage <env>", API)
for nid, op, y in (
    ("r_add", "add", 140),
    ("r_sub", "sub", 240),
    ("r_mul", "mul", 340),
    ("r_div", "div", 440),
):
    node(
        nid,
        COL(1, y),
        "compute",
        "lambda-function",
        f"calc-{op}",
        "Lambda function",
        f"fnc-useast2-oecalc-calc-{op}-<env>, handler of aws/src/services/calc-{op}. Paths POST /{op}, /api/v1/{op} and /api/sls/v1/{op}. {FN} Its own role iamr-useast2-oecalc-calc-{op}-<env> (baseline permissions boundary) may only write its log group, put events on the bus and, in prod, write X-Ray traces.",
    )
node("r_bus", COL(2, 290), "data", "eventbridge-custom-event-bus", "Event bus", "custom bus", BUS)
edge("r_br_r53", "r_browser", "r_r53", "call", "DNS", fromSide="t", toSide="l", labelAt=0.3)
edge("r_br_dom", "r_browser", "r_dom", "call", "HTTPS 443", fromSide="r", toSide="l", labelAt=0.2)
edge("r_dom_api", "r_dom", "r_api", "call", "base path", fromSide="b", toSide="t")
edge(
    "r_api_cog",
    "r_api",
    "r_cog",
    "call",
    "check token",
    fromSide="b",
    toSide="b",
    fromAt=0.3,
    via=[[424, 540], [266, 540]],
    labelAt=0.62,
)
for nid, at, x in (("r_add", 0.15, 570), ("r_sub", 0.3, 585), ("r_mul", 0.4, 600)):
    edge(
        f"r_api_{nid[2:]}",
        "r_api",
        nid,
        "call",
        "",
        fromSide="r",
        toSide="l",
        fromAt=at,
        via=[[x, 440 + 56 * at], [x, NODES[nid]["y"] + 28]],
    )
edge("r_api_div", "r_api", "r_div", "call", "", fromSide="r", toSide="l")
for nid, to_at, x in (
    ("r_add", 0.2, 850),
    ("r_sub", 0.4, 866),
    ("r_mul", 0.6, 866),
    ("r_div", 0.8, 850),
):
    ty = 290 + 56 * to_at
    edge(
        f"r_{nid[2:]}_bus",
        nid,
        "r_bus",
        "event",
        "PutEvents" if nid == "r_add" else "",
        fromSide="r",
        toSide="l",
        toAt=to_at,
        via=[[x, NODES[nid]["y"] + 28], [x, ty]],
        labelAt=0.25,
    )
scene(
    "1. Calculation",
    "A calculation from the browser to a function and back, as nested/app.yaml (AppStack) and the calc handlers define it; dev and prod differ only in the CORS origin, throttling and X-Ray. Route 53 and Cognito belong to other repositories.",
    [
        step(
            "The browser looks up the API name",
            "The web page calls the API host name of its environment. Route 53, owned by shared-resources, answers with the custom domain of the backend that has weight.",
            flow=["r_br_r53", "~r_br_r53"],
        ),
        step(
            "HTTPS to the custom domain",
            "The request reaches the regional custom domain (TLS 1.2) with the ID token in the Authorization header. The base path mapping sends the domain root to the stage of the environment.",
            flow=["r_br_dom", "r_dom_api"],
        ),
        step(
            "API Gateway checks the token",
            "The default authorizer CognitoAuth verifies the token against the user pool of the web page repository. A missing or invalid token never reaches a function (scene 4).",
            flow=["r_api_cog", "~r_api_cog"],
            pulse=["r_api"],
        ),
        step(
            "The path picks the function",
            "POST /add, /api/v1/add or /api/sls/v1/add all invoke calc-add through a Lambda proxy integration; the claims of the token travel in the request context.",
            flow=["r_api_add"],
        ),
        step(
            "The function checks and computes",
            "calc-add requires token_use = id and aud = COGNITO_APP_CLIENT_ID, then validates the operands (at most 1e15 in absolute value, at most 15 decimals) and computes the result.",
            pulse=["r_add"],
        ),
        step(
            "It publishes CalculationPerformed",
            "Before answering, the function puts a CalculationPerformed event (source calculator.core) on the bus. If that fails, the client gets a 500 instead of a result that would never reach the history (scene 5).",
            flow=["r_add_bus"],
        ),
        step(
            "200 with the result",
            "The answer goes back through API Gateway with the CORS origin of the environment (* in dev, the web page origin in prod) and backend sls.",
            flow=["~r_api_add", "~r_dom_api", "~r_br_dom"],
        ),
        step(
            "sub, mul and div work the same",
            "Each operation is its own function with the same code base, the same layer and the same permission: put events on the bus, nothing else.",
            flow=[["r_api_sub", "r_api_mul", "r_api_div"], ["r_sub_bus", "r_mul_bus", "r_div_bus"]],
        ),
    ],
)

# =====================================================================================================
# 2. Recording the history
# =====================================================================================================
begin("history")
node(
    "h_calc",
    COL(0, 200),
    "compute",
    "lambda-function",
    "calc functions",
    "add, sub, mul, div",
    "The four calc functions of scene 1. Each one puts one CalculationPerformed event per successful calculation, with the request id as correlation id.",
)
node("h_bus", COL(1, 200), "data", "eventbridge-custom-event-bus", "Event bus", "custom bus", BUS)
node(
    "h_arch",
    COL(1, 360),
    "data",
    "eventbridge",
    "Event archive",
    "14 or 30 days",
    "AWS::Events::Archive evba-useast2-oecalc-<env>: a copy of every event of the bus, kept 14 days in dev and 30 in prod (EventArchiveRetentionDays). No archive icon exists: the EventBridge service icon is used.",
)
node(
    "h_rule",
    COL(2, 200),
    "ops",
    "eventbridge-rule",
    "calc-performed",
    "event rule",
    "AWS::Events::Rule evr-useast2-oecalc-calc-performed-<env>: source calculator.core and detail-type CalculationPerformed go to the history queue.",
)
node(
    "h_q",
    COL(3, 200),
    "data",
    "sqs-queue",
    "History queue",
    "KMS, 4 days",
    "sqs-useast2-oecalc-history-<env>: 4 days retention, visibility 60 s, encrypted with the workload key, redrive to the history DLQ after 3 receives. Its policy lets EventBridge send and denies plain HTTP.",
)
node(
    "h_w",
    COL(3, 360),
    "compute",
    "lambda-function",
    "history-writer",
    "batch of 10",
    f"fnc-useast2-oecalc-history-writer-<env>, aws/src/services/history-writer. {FN} Its own role may consume the history queue, put items in the table, put error events and decrypt the queue and the table through the workload key.",
)
node("h_tb", COL(2, 360), "data", "dynamodb-table", "History table", "on demand", TABLE)
node(
    "h_kms",
    COL(3, 520),
    "auth",
    "kms",
    "Workload key",
    "rotation on",
    "AWS::KMS::Key MainKmsKey, alias alias/kms-useast2-oecalc-<env>: yearly rotation, deletion window 7 days in dev and 30 in prod. It encrypts the table, the three queues and the errors topic; its policy allows use only through SQS, SNS and DynamoDB of this account and lets EventBridge and CloudWatch alarms write to them. Log groups use the service key.",
)
edge("h_calc_bus", "h_calc", "h_bus", "event", "PutEvents")
edge("h_bus_arch", "h_bus", "h_arch", "data", "copy", fromSide="b", toSide="t")
edge("h_bus_rule", "h_bus", "h_rule", "event", "match")
edge("h_rule_q", "h_rule", "h_q", "event", "send")
edge("h_q_w", "h_q", "h_w", "event", "poll", fromSide="b", toSide="t")
edge("h_w_tb", "h_w", "h_tb", "call", "put", fromSide="l", toSide="r")
scene(
    "2. History write",
    "How every calculation reaches the history table: an event, a rule, a queue and a writer function. Nothing here is on the request path; the client already has its answer.",
    [
        step(
            "An event on the bus",
            "Each successful calculation leaves one CalculationPerformed event on the custom bus of the environment.",
            flow=["h_calc_bus"],
        ),
        step(
            "The archive keeps a copy",
            "The archive stores every event of the bus for 14 days in dev and 30 in prod, so events can be replayed after an incident.",
            flow=["h_bus_arch"],
        ),
        step(
            "The rule matches the event",
            "Rule calc-performed matches source calculator.core and detail-type CalculationPerformed; other events, such as the internal errors of scene 5, are ignored here.",
            flow=["h_bus_rule"],
        ),
        step(
            "The rule sends it to the queue",
            "The queue policy accepts only EventBridge and HTTPS. The message waits up to 4 days, encrypted with the workload key.",
            flow=["h_rule_q"],
        ),
        step(
            "Lambda polls the queue",
            "The SQS event source of history-writer hands it up to 10 messages per invocation.",
            flow=["h_q_w"],
        ),
        step(
            "A conditional write",
            "The writer unwraps the event detail and puts the item only if its id is new. A message delivered twice ends as duplicate, never as two rows.",
            flow=["h_w_tb"],
        ),
        step(
            "Everything at rest is encrypted",
            "The queue, the table and the errors topic use the customer managed workload key of the environment; rotation is on.",
            pulse=["h_kms", "h_q", "h_tb"],
        ),
    ],
)

# =====================================================================================================
# 3. Reading the history
# =====================================================================================================
begin("read")
node("q_browser", OUT(250), "client", "client-light", "Browser", "with ID token", BROWSER)
node("q_cog", OTH(380), "auth", "cognito", "Cognito pool", "web page repo", COGNITO)
node("q_api", COL(0, 250), "edge", "api-gateway", "REST API", "stage <env>", API)
node(
    "q_reader",
    COL(1, 250),
    "compute",
    "lambda-function",
    "history-reader",
    "read only",
    f"fnc-useast2-oecalc-history-reader-<env>, aws/src/services/history-reader. Paths GET /history, /api/v1/history and /api/sls/v1/history. {FN} Its own role may query the table and its index (decrypting through the workload key) and put error events.",
)
node(
    "q_gsi",
    COL(2, 250),
    "data",
    "dynamodb-global-secondary-index",
    "by-occurred-at",
    "newest first",
    "Global secondary index of the history table: hash record_type (always calculation), range occurred_at_id (UTC timestamp, then the id). All attributes are projected.",
)
node("q_tb", COL(2, 400), "data", "dynamodb-table", "History table", "on demand", TABLE)
edge("q_br_api", "q_browser", "q_api", "call", "GET history")
edge("q_api_cog", "q_api", "q_cog", "call", "check token", fromSide="b", toSide="r", labelAt=0.7)
edge("q_api_rd", "q_api", "q_reader", "call")
edge("q_rd_gsi", "q_reader", "q_gsi", "call", "query")
edge("q_tb_gsi", "q_tb", "q_gsi", "data", "index copy", fromSide="t", toSide="b")
scene(
    "3. History read",
    "The history page of the browser: one query on the index of the table, newest first, one page at a time.",
    [
        step(
            "GET history with a token",
            "The browser calls GET /api/v1/history with optional limit and cursor. The custom domain and DNS work as in scene 1.",
            flow=["q_br_api"],
        ),
        step(
            "The same authorizer",
            "API Gateway verifies the ID token against the pool before any function runs.",
            flow=["q_api_cog", "~q_api_cog"],
        ),
        step(
            "history-reader checks the claims",
            "The function requires token_use = id and the app client of the environment, then reads limit (20 by default) and the opaque cursor.",
            flow=["q_api_rd"],
        ),
        step(
            "One query on the index",
            "It queries by-occurred-at for record_type calculation, newest first, asking for one item more than the limit to know whether a next page exists.",
            flow=["q_rd_gsi", "~q_rd_gsi"],
        ),
        step(
            "The index follows the table",
            "DynamoDB copies every new item into the index by itself; the writer of scene 2 never writes the index directly.",
            flow=["q_tb_gsi"],
        ),
        step(
            "A page and a cursor",
            "The answer lists the calculations and, when more exist, an opaque cursor for the next page. A bad limit or cursor gets 400.",
            flow=["~q_api_rd", "~q_br_api"],
        ),
    ],
)

# =====================================================================================================
# 4. Rejected requests
# =====================================================================================================
begin("reject")
node(
    "x_browser",
    OUT(250),
    "client",
    "client-light",
    "Browser",
    "or any caller",
    "Any HTTPS client of the API host name: the web page, a script, the smoke test of the deployment.",
)
node("x_cog", OTH(380), "auth", "cognito", "Cognito pool", "web page repo", COGNITO)
node("x_api", COL(0, 250), "edge", "api-gateway", "REST API", "authorizer", API)
node(
    "x_add",
    COL(1, 250),
    "compute",
    "lambda-function",
    "calc-add",
    "Lambda function",
    "Stands for any of the five API functions: calc-add, calc-sub, calc-mul, calc-div and history-reader share the same inbound adapter.",
)
edge("x_br_api", "x_browser", "x_api", "call", "request")
edge("x_api_cog", "x_api", "x_cog", "call", "check token", fromSide="b", toSide="r", labelAt=0.7)
edge("x_api_add", "x_api", "x_add", "call")
scene(
    "4. Rejected requests",
    "What the API refuses and who refuses it: API Gateway before any function runs, or the function itself.",
    [
        step(
            "No token: 401 from API Gateway",
            "Without an Authorization header the authorizer answers 401 and no function runs. The smoke test of every deployment relies on exactly this answer.",
            flow=["x_br_api", "!x_api_add", "~x_br_api"],
            labels={"x_br_api": "401"},
        ),
        step(
            "Expired or foreign token: 401",
            "A token that is expired, badly signed or issued by another user pool fails the check against the pool; again no function runs.",
            flow=["x_br_api", "x_api_cog", "~x_api_cog", "!x_api_add", "~x_br_api"],
            labels={"x_br_api": "401"},
        ),
        step(
            "Wrong kind of token: 401 from the function",
            "An access token, or an ID token of another app client of the same pool, passes the authorizer. The function then requires token_use = id and aud = COGNITO_APP_CLIENT_ID and answers 401; the claims are never logged.",
            flow=["x_br_api", "x_api_add", "~x_api_add", "~x_br_api"],
            labels={"x_br_api": "401", "x_api_add": "claims"},
        ),
        step(
            "Bad input: 400, no alert",
            "Not a number, a missing field, an operand above 1e15 or with more than 15 decimals, or a division by zero: the function answers 400 with an error code and logs a warning. No alert is sent.",
            flow=["x_br_api", "x_api_add", "~x_api_add", "~x_br_api"],
            labels={"x_br_api": "400", "x_api_add": "invalid"},
        ),
    ],
)

# =====================================================================================================
# 5. Internal failure and alert
# =====================================================================================================
begin("failure")
node("f_browser", OUT(160), "client", "client-light", "Browser", "with ID token", BROWSER)
node("f_api", COL(0, 160), "edge", "api-gateway", "REST API", "stage <env>", API)
node(
    "f_add",
    COL(1, 160),
    "compute",
    "lambda-function",
    "calc-add",
    "Lambda function",
    "Stands for any calc function. Its error notifier is EventBridge (ERROR_NOTIFIER = eventbridge in the template Globals) and its role may put events on the bus.",
)
node("f_bus", COL(2, 280), "data", "eventbridge-custom-event-bus", "Event bus", "custom bus", BUS)
node(
    "f_rule",
    COL(3, 280),
    "ops",
    "eventbridge-rule",
    "internal-errors",
    "event rule",
    "AWS::Events::Rule evr-useast2-oecalc-internal-errors-<env>: source calculator.errors and detail-type InternalErrorOccurred go to the errors topic; retries for up to 24 hours (185 attempts), then the alerts DLQ.",
)
node(
    "f_topic",
    COL(3, 120),
    "ops",
    "sns-topic",
    "Errors topic",
    "KMS encrypted",
    "sns-useast2-oecalc-internal-errors-<env>, encrypted with the workload key. Its policy lets EventBridge and CloudWatch alarms of this account publish and denies plain HTTP. One e-mail subscription to the SupportEmail parameter.",
)
node(
    "f_adlq",
    COL(3, 440),
    "data",
    "sqs-queue",
    "Alerts DLQ",
    "14 days",
    "sqs-useast2-oecalc-alerts-dlq-<env>: events the rule could not deliver to the topic, kept 14 days, encrypted with the workload key.",
)
node(
    "f_mail",
    OUT(50),
    "client",
    "sns-email-notification",
    "Alert e-mail",
    "SupportEmail",
    "The address of the SupportEmail parameter of the template.",
)
edge("f_br_api", "f_browser", "f_api", "call", "request")
edge("f_api_add", "f_api", "f_add", "call")
edge(
    "f_add_bus",
    "f_add",
    "f_bus",
    "event",
    "error event",
    fromSide="r",
    toSide="l",
    toAt=0.3,
    via=[[870, 188], [870, 296.8]],
    labelAt=0.5,
)
edge("f_bus_rule", "f_bus", "f_rule", "event", "match")
edge("f_rule_topic", "f_rule", "f_topic", "alert", "publish", fromSide="t", toSide="b")
edge(
    "f_topic_mail",
    "f_topic",
    "f_mail",
    "alert",
    "e-mail",
    fromSide="t",
    toSide="r",
    via=[[X(3, "c"), 78]],
    labelAt=0.5,
)
edge(
    "f_rule_dlq", "f_rule", "f_adlq", "alert", "undelivered", fromSide="b", toSide="t", state="off"
)
scene(
    "5. Internal failure",
    "An unexpected error in a calculation function: the client gets a generic 500 and the owner gets an e-mail through the bus, a rule and the errors topic.",
    [
        step(
            "Something unexpected fails",
            "A calculation function hits an error it did not expect. Its adapter catches every exception that is not an input or token error.",
            flow=["f_br_api", "f_api_add"],
            nodes={"f_add": {"badge": "ERROR", "bk": "bad"}},
        ),
        step(
            "The client gets a generic 500",
            "The answer says only INTERNAL_ERROR and the request id; the stack trace stays in the function log.",
            flow=["~f_api_add", "~f_br_api"],
            labels={"f_br_api": "500"},
        ),
        step(
            "An error event on the bus",
            "The error notifier puts InternalErrorOccurred (source calculator.errors) on the same bus.",
            flow=["f_add_bus"],
        ),
        step(
            "The rule sends it to the topic",
            "Rule internal-errors matches the event and publishes it to the errors topic, which is encrypted with the workload key.",
            flow=["f_bus_rule", "f_rule_topic"],
        ),
        step(
            "The owner gets an e-mail",
            "The topic e-mails its subscription, the address of the SupportEmail parameter.",
            flow=["f_topic_mail"],
        ),
        step(
            "Undelivered alerts are kept",
            "If the topic cannot be reached, EventBridge retries for up to 24 hours and then puts the event in the alerts DLQ, kept 14 days.",
            edges={"f_rule_dlq": "on"},
            flow=["f_rule_dlq"],
        ),
    ],
    late=("f_rule_dlq",),
)

# =====================================================================================================
# 6. Retries and dead letters
# =====================================================================================================
begin("retry")
node(
    "d_owner",
    OUT(440),
    "client",
    "user-light",
    "Owner",
    "by hand",
    "The owner of the environment, with the AWS CLI. The redrive command is the one of docs/technical.md.",
)
node(
    "d_rule",
    COL(0, 250),
    "ops",
    "eventbridge-rule",
    "calc-performed",
    "event rule",
    "The rule of scene 2.",
)
node(
    "d_q",
    COL(1, 250),
    "data",
    "sqs-queue",
    "History queue",
    "visibility 60 s",
    "sqs-useast2-oecalc-history-<env>: a message returns to the queue 60 s after a failed receive; after 3 receives it moves to the history DLQ.",
)
node(
    "d_w",
    COL(2, 250),
    "compute",
    "lambda-function",
    "history-writer",
    "batch of 10",
    "The function of scene 2: up to 10 messages per invocation, at most 5 at a time, 10 s timeout.",
)
node("d_tb", COL(3, 250), "data", "dynamodb-table", "History table", "on demand", TABLE)
node(
    "d_dlq",
    COL(1, 440),
    "data",
    "sqs-queue",
    "History DLQ",
    "14 days",
    "sqs-useast2-oecalc-history-dlq-<env>: messages received 3 times without success, kept 14 days, encrypted with the workload key.",
)
edge("d_rule_q", "d_rule", "d_q", "event", "send", labelAt=0.25)
edge("d_q_w", "d_q", "d_w", "event", "poll")
edge("d_w_tb", "d_w", "d_tb", "call", "put")
edge(
    "d_q_dlq",
    "d_q",
    "d_dlq",
    "event",
    "3 receives",
    fromSide="b",
    toSide="t",
    fromAt=0.2,
    toAt=0.2,
    state="off",
)
edge("d_own_dlq", "d_owner", "d_dlq", "control", "move task", state="off")
edge(
    "d_dlq_q",
    "d_dlq",
    "d_q",
    "data",
    "back",
    fromSide="t",
    toSide="b",
    fromAt=0.8,
    toAt=0.8,
    state="off",
)
scene(
    "6. Retries and DLQ",
    "What happens when the history path fails: retries, the dead-letter queue, duplicates and the manual redrive.",
    [
        step(
            "A batch reaches the writer",
            "The rule delivers each event to the queue; Lambda hands the writer up to 10 messages at a time.",
            flow=["d_rule_q", "d_q_w"],
        ),
        step(
            "A crashed invocation is retried",
            "If the whole invocation fails (an exception at start-up, the 10 s timeout), the batch becomes visible again after 60 s and is received again.",
            nodes={"d_w": {"badge": "CRASH", "bk": "bad"}},
            flow=["d_q_w", "~d_q_w"],
        ),
        step(
            "After 3 receives: the DLQ",
            "A message received 3 times without success moves to the history DLQ and stays there 14 days.",
            nodes={"d_w": {"badge": ""}},
            edges={"d_q_dlq": "on"},
            flow=["d_q_dlq"],
        ),
        step(
            "Duplicates are harmless",
            "A message received more than once is written with a condition on its id; the second write ends as duplicate.",
            flow=["d_q_w", "d_w_tb"],
        ),
        step(
            "Redrive by hand",
            "After fixing the cause, the owner moves the messages back with aws sqs start-message-move-task (docs/technical.md).",
            edges={"d_own_dlq": "on", "d_dlq_q": "on"},
            flow=["d_own_dlq", "d_dlq_q"],
        ),
    ],
    late=("d_q_dlq", "d_own_dlq", "d_dlq_q"),
)

# =====================================================================================================
# 7. Registration at the shared API edge
# =====================================================================================================
begin("edge")
node(
    "e_acm",
    OTH(40),
    "auth",
    "certificate-manager",
    "Certificate",
    "ACM, shared",
    "Regional ACM certificate of the API host names, owned by the shared-resources repository.",
)
node(
    "e_cert",
    OTH(130),
    "ops",
    "ssm-parameter-store",
    "Cert ARN",
    "SSM parameter",
    "/oecalc/<env>/api-certificate-arn, written by shared-resources. It must exist before the first deployment; the deploy script checks it before anything else.",
)
node(
    "e_r53",
    OTH(450),
    "edge",
    "route-53",
    "Route 53",
    "weighted alias",
    "Owned by shared-resources. It reads the two parameters of every backend and builds one weighted alias record each; the weight of this backend is API_WEIGHT_SLS of that repository.",
)
node("e_browser", OUT(260), "client", "client-light", "Browser", "API host name", BROWSER)
node(
    "e_cfn",
    COL(1, 120),
    "ops",
    "cloudformation",
    "CloudFormation",
    "stack deploy",
    "The deployment of AppStack, nested in stk-useast2-oecalc-sls-<env> (scenes 8 and 9).",
)
node(
    "e_dom",
    COL(1, 260),
    "edge",
    "api-gateway-endpoint",
    "Custom domain",
    "TLS 1.2, regional",
    DOMAIN,
)
node("e_api", COL(2, 260), "edge", "api-gateway", "REST API", "stage <env>", API)
node(
    "e_p1",
    COL(0, 400),
    "ops",
    "ssm-parameter-store",
    "dns-name",
    "published",
    "AWS::SSM::Parameter TargetDnsNameParameter: /oecalc/<env>/api-backends/sls/dns-name = regional domain name of the custom domain.",
)
node(
    "e_p2",
    COL(0, 500),
    "ops",
    "ssm-parameter-store",
    "hosted-zone-id",
    "published",
    "AWS::SSM::Parameter TargetHostedZoneIdParameter: /oecalc/<env>/api-backends/sls/hosted-zone-id = regional hosted zone of the custom domain.",
)
edge("e_acm_cert", "e_acm", "e_cert", "data", "ARN", fromSide="b", toSide="t")
edge(
    "e_cert_cfn",
    "e_cert",
    "e_cfn",
    "event",
    "resolve",
    fromSide="r",
    toSide="l",
    toAt=0.6,
    labelAt=0.4,
)
edge("e_cfn_dom", "e_cfn", "e_dom", "control", "creates", fromSide="b", toSide="t")
edge("e_dom_api", "e_dom", "e_api", "call", "base path")
edge("e_dom_p1", "e_dom", "e_p1", "data", "", fromSide="b", toSide="r", fromAt=0.3)
edge("e_dom_p2", "e_dom", "e_p2", "data", "", fromSide="b", toSide="r", fromAt=0.6)
edge("e_p1_r53", "e_p1", "e_r53", "event", "", fromSide="l", toSide="r", toAt=0.3)
edge("e_p2_r53", "e_p2", "e_r53", "event", "", fromSide="l", toSide="r", toAt=0.7)
edge("e_br_r53", "e_browser", "e_r53", "call", "DNS", fromSide="b", toSide="l", labelAt=0.3)
edge("e_br_dom", "e_browser", "e_dom", "call", "HTTPS", labelAt=0.15)
scene(
    "7. Shared API edge",
    "How this backend joins the shared API host name: it reads the certificate of shared-resources and publishes its own regional target for the weighted record.",
    [
        step(
            "shared-resources owns the certificate",
            "The other repository issues the regional certificate of the API host names and writes its ARN in SSM under /oecalc/<env>/api-certificate-arn.",
            flow=["e_acm_cert"],
        ),
        step(
            "The stack resolves it at deploy time",
            "The custom domain reads the ARN through a dynamic SSM reference while CloudFormation deploys the stack. Without the parameter the deploy script stops before any change.",
            flow=["e_cert_cfn", "e_cfn_dom"],
        ),
        step(
            "The domain maps to the stage",
            "The base path mapping sends the root of the custom domain to the REST API stage of the environment.",
            flow=["e_dom_api"],
        ),
        step(
            "The stack publishes its target",
            "Two SSM parameters hold the regional domain name and hosted zone of the custom domain, under /oecalc/<env>/api-backends/sls/.",
            flow=[["e_dom_p1", "e_dom_p2"]],
        ),
        step(
            "shared-resources builds the record",
            "The other repository reads them and keeps one weighted alias record per backend; its weight for sls decides how much traffic reaches this backend.",
            flow=[["e_p1_r53", "e_p2_r53"]],
        ),
        step(
            "Callers follow the weight",
            "A browser resolves the shared host name and, when this backend is chosen, reaches this custom domain directly.",
            flow=["e_br_r53", "~e_br_r53", "e_br_dom"],
        ),
    ],
)

# =====================================================================================================
# 8. Deployment to dev and 9. deployment to prod (same reusable workflow, different gates and steps)
# =====================================================================================================
GH = "Workflow deploy.yml, called by {caller} on a manual run, or on a push to {branch} when the repository variable DEPLOY_ON_PUSH is 'true'. The GitHub environment {env} holds ROLE_ARN, AWS_ACCOUNT_ID, SUPPORT_EMAIL and the Cognito variables. No official GitHub icon: generic repository icon."
ROLE = "ROLE_ARN of the GitHub environment {env}, assumed through OIDC for one hour. The role, its OIDC trust and the permissions boundary belong to the account baseline, not to this repository."
BUCKET = "Artifacts bucket of the add-ons (name in SSM /addons/org/sam-artifacts/bucket-name), same account. cfn_package uploads the packaged templates and code under over-engineered-simple-calculator-sls-version/{env}."
CHANGESET = "One root change set with IncludeNestedStacks, capabilities IAM, named IAM and auto expand. cfn_package checks that every nested template in it is the one uploaded; cfn_guard refuses any removal, replacement or unknown change outside a closed allow-list."
STACKSET = "stk-useast2-oecalc-sls-{env} and its nested stacks SecurityStack, MessagingStack, DataStack and AppStack (67 resources in the templates; scene 10)."


def deploy_nodes(px: str, env: str, caller: str, branch: str) -> None:
    node(
        f"{px}_gh",
        OUT(250),
        "ops",
        "git-repository-light",
        "GitHub",
        f"Deploy {env.upper()}",
        GH.format(caller=caller, branch=branch, env=env),
    )
    node(
        f"{px}_role",
        OTH(400),
        "auth",
        "iam-role",
        "Deploy role",
        f"{env} account",
        ROLE.format(env=env),
    )
    node(
        f"{px}_s3",
        COL(0, 120),
        "data",
        "s3-bucket",
        "Artifacts",
        "add-ons bucket",
        BUCKET.format(env=env),
    )
    node(
        f"{px}_cfn", COL(0, 250), "ops", "cloudformation", "Change set", "root + nested", CHANGESET
    )
    node(
        f"{px}_stack",
        COL(1, 250),
        "ops",
        "cfn-stack",
        "Root stack",
        f"sls-{env}",
        STACKSET.format(env=env),
    )
    node(f"{px}_api", COL(2, 250), "edge", "api-gateway", "REST API", f"stage {env}", API)
    node(
        f"{px}_fn",
        COL(2, 380),
        "compute",
        "lambda-function",
        "Six functions",
        "alias live",
        "calc-add, calc-sub, calc-mul, calc-div, history-reader and history-writer with the base layer and one explicit role each. Every change publishes a version; the post-deploy check requires the alias live to match $LATEST.",
    )
    edge(
        f"{px}_gh_role",
        f"{px}_gh",
        f"{px}_role",
        "event",
        "OIDC",
        fromSide="b",
        toSide="l",
        fromAt=0.3,
        labelAt=0.3,
    )
    edge(
        f"{px}_gh_s3",
        f"{px}_gh",
        f"{px}_s3",
        "control",
        "package",
        fromSide="t",
        toSide="l",
        labelAt=0.6,
    )
    edge(f"{px}_gh_cfn", f"{px}_gh", f"{px}_cfn", "control", "change set", labelAt=0.75)
    edge(f"{px}_s3_cfn", f"{px}_s3", f"{px}_cfn", "data", "templates", fromSide="b", toSide="t")
    edge(f"{px}_cfn_stack", f"{px}_cfn", f"{px}_stack", "control", "execute", state="off")
    edge(f"{px}_stack_api", f"{px}_stack", f"{px}_api", "control", "", state="off")
    edge(
        f"{px}_stack_fn",
        f"{px}_stack",
        f"{px}_fn",
        "control",
        "",
        fromSide="b",
        toSide="l",
        state="off",
    )
    edge(
        f"{px}_gh_api",
        f"{px}_gh",
        f"{px}_api",
        "call",
        "no token: 401",
        fromSide="b",
        toSide="r",
        fromAt=0.7,
        via=[[125.2, 620], [1130, 620], [1130, 278]],
        labelAt=0.45,
        state="off",
    )


begin("deploy")
deploy_nodes("p", "dev", "deploy-dev.yml", "develop")
node(
    "p_pol",
    COL(1, 120),
    "ops",
    "cfn-stack",
    "Rehearsal",
    "policies, dev only",
    "cfn_deploy.py check-nested-policy --env dev: sets the prod stack policies on the dev DataStack and SecurityStack, reads them back and restores allow-all. A pass is the evidence the owner records as PROD_NESTED_POLICY_REHEARSAL = passed for prod.",
)
edge(
    "p_pol_stack",
    "p_pol",
    "p_stack",
    "control",
    "set, restore",
    fromSide="b",
    toSide="t",
    state="off",
)
scene(
    "8. Deploy dev",
    "Deploy DEV from develop: the only environment with a review-only mode and with the nested stack policy rehearsal. Same reusable workflow as prod (deploy.yml); see workflows-flow-animation.html for every job and step.",
    [
        step(
            "A run starts, mode deploy or review-only",
            "A manual run of Deploy DEV picks the mode (deploy by default, or review-only); a push to develop deploys only when DEPLOY_ON_PUSH is 'true'. The checks of ci.yml run first.",
            pulse=["p_gh"],
            nodes={"p_gh": {"badge": "DEV", "bk": "info"}},
        ),
        step(
            "Guards before any credential",
            "The job checks IAC_TOOL, the mode and the Cognito variables of the dev environment, then builds the packages and templates offline.",
            pulse=["p_gh"],
        ),
        step(
            "Short-lived credentials in the dev account",
            "The front checks assume ROLE_ARN through OIDC, require the account to equal AWS_ACCOUNT_ID and the branch to be develop, and read the boundary, the old layout and the bucket.",
            flow=["p_gh_role", "~p_gh_role"],
        ),
        step(
            "Templates and code to the add-ons bucket",
            "cfn_package uploads the root and nested templates and the code under the dev prefix of the artifacts bucket.",
            flow=["p_gh_s3"],
        ),
        step(
            "One change set, checked twice",
            "A single root change set covers the four nested stacks. The integrity check compares every nested template with the uploaded one, and the guard refuses removals and replacements.",
            flow=["p_gh_cfn", "p_s3_cfn"],
            pulse=["p_cfn"],
        ),
        step(
            "Review-only stops here",
            "In mode review-only the change set is deleted after the guard: nothing is executed, no smoke test and no rehearsal run. The owner reads the change list in the job summary.",
            nodes={"p_cfn": {"badge": "REVIEW", "bk": "warn"}},
            pulse=["p_cfn"],
        ),
        step(
            "Mode deploy: execute",
            "The root change set is executed; CloudFormation updates the nested stacks in order and rolls back on failure. Then the aliases are checked and ApiBaseUrl is handed to the smoke test.",
            nodes={"p_cfn": {"badge": ""}},
            edges={"p_cfn_stack": "on", "p_stack_api": "on", "p_stack_fn": "on"},
            flow=["p_cfn_stack", ["p_stack_api", "p_stack_fn"]],
        ),
        step(
            "Smoke test: 401 without a token",
            "The smoke test posts to /add without a token through the dev custom domain and expects 401, and checks the CORS preflight (origin * in dev).",
            edges={"p_gh_api": "on"},
            flow=["p_gh_api", "~p_gh_api"],
        ),
        step(
            "Rehearsal of the prod stack policies",
            "Dev only: the prod policies are set on the dev DataStack and SecurityStack, read back and replaced by allow-all, so dev stays destroyable. Prod refuses to deploy until this has passed.",
            edges={"p_pol_stack": "on"},
            flow=["p_pol_stack"],
        ),
    ],
    late=("p_gh_api", "p_cfn_stack", "p_stack_api", "p_stack_fn", "p_pol_stack"),
)

begin("deployprod")
deploy_nodes("g", "prod", "deploy-prod.yml", "main")
node(
    "g_pol",
    COL(1, 120),
    "ops",
    "cfn-stack",
    "Stack policies",
    "prod only",
    "Versioned policies stack-policy-root-prod.json, -data-prod.json and -security-prod.json: no replacement or deletion of the four nested stacks, of HistoryTable and of the key and its alias. cfn_deploy.py sets each one and reads it back, and turns on termination protection.",
)
node(
    "g_waf",
    COL(3, 250),
    "auth",
    "waf",
    "API web ACL",
    "add-ons, prod",
    "Regional web ACL of the add-ons for this REST API stage (not the web portal, which has its own WAF in its own repository). Only its association belongs to AppStack (condition HasWebAcl). The SSM name of its ARN is empty in stacks.json, so the prod API runs without WAF under deviation APIGW-10-PROD-WAF (review by 2027-03-31); the post-deploy check requires no web ACL on the stage until one is published.",
)
edge(
    "g_pol_stack",
    "g_pol",
    "g_stack",
    "control",
    "deny replace",
    fromSide="b",
    toSide="t",
    state="off",
)
edge("g_waf_api", "g_waf", "g_api", "event", "not published", state="idle")
scene(
    "9. Deploy prod",
    "Deploy PROD from main: deploy only (there is no review-only run in prod), behind the rehearsal gate, then hardened and checked. Same reusable workflow as dev.",
    [
        step(
            "A run starts, deploy only",
            "A manual run of Deploy PROD from main, or a push to main when DEPLOY_ON_PUSH is 'true'. Deploy PROD has no mode input, and deploy.yml refuses review-only for prod.",
            pulse=["g_gh"],
            nodes={"g_gh": {"badge": "PROD", "bk": "warn"}},
        ),
        step(
            "The rehearsal gate",
            "Prod is blocked unless the prod environment variable PROD_NESTED_POLICY_REHEARSAL is 'passed' (set by the owner after the dev rehearsal). Then the Cognito variables are checked and the build runs offline.",
            pulse=["g_gh"],
        ),
        step(
            "Short-lived credentials in the prod account",
            "OIDC into the role of the prod environment; the account must equal AWS_ACCOUNT_ID and only main may run prod.",
            flow=["g_gh_role", "~g_gh_role"],
        ),
        step(
            "No API web ACL to attach yet",
            "The parameters read the web ACL ARN from the SSM name in stacks.json. That name is empty, so WebAclArn stays empty and the job summary says prod without WAF (APIGW-10-PROD-WAF): the API stage has no web ACL; the web portal keeps its own WAF.",
            pulse=["g_waf"],
            edges={"g_waf_api": "idle"},
            nodes={"g_waf": {"badge": "NONE YET", "bk": "idle"}},
        ),
        step(
            "Package, change set, integrity, guard",
            "Same as dev: templates and code to the prod prefix of the bucket, one root change set, the integrity check and the guard.",
            flow=["g_gh_s3", "g_gh_cfn", "g_s3_cfn"],
        ),
        step(
            "Execute",
            "The change set is executed on stk-useast2-oecalc-sls-prod; a failure rolls the nested stacks back.",
            edges={"g_cfn_stack": "on", "g_stack_api": "on", "g_stack_fn": "on"},
            flow=["g_cfn_stack", ["g_stack_api", "g_stack_fn"]],
        ),
        step(
            "Hardening",
            "Termination protection on the root stack, then the root, DataStack and SecurityStack policies, each read back and compared with the versioned file.",
            edges={"g_pol_stack": "on"},
            flow=["g_pol_stack"],
            nodes={"g_stack": {"badge": "PROTECTED", "bk": "ok"}},
        ),
        step(
            "Post-deploy checks",
            "The aliases must match $LATEST, and the stage must carry exactly the expected web ACL: none today. A stray association fails the run.",
            pulse=["g_fn", "g_api"],
        ),
        step(
            "Smoke test with the prod origin",
            "401 without a token through the prod custom domain, and the CORS preflight must allow the web page origin only.",
            edges={"g_gh_api": "on"},
            flow=["g_gh_api", "~g_gh_api"],
        ),
    ],
    late=("g_gh_api", "g_cfn_stack", "g_stack_api", "g_stack_fn", "g_pol_stack"),
    start={"nodes": {"g_waf": {"mode": "standby"}}},
)

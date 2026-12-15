# ruff: noqa: E501 - diagram text: each label or sentence stays on one line so a change shows as one line in a diff
"""Builds docs/stacks-map.html: every resource of the stacks, per environment, and where each one is drawn.

Usage (from the repository root):
    python scripts/diagrams/stacks_map/build.py            write docs/stacks-map.html
    python scripts/diagrams/stacks_map/build.py --check    exit 1 when the committed page is not what the sources give
    python scripts/diagrams/stacks_map/build.py --live FILE --out FILE
                                                           internal copy with a live overlay (a JSON file made
                                                           outside the repository); never write it under docs/

Sources: aws/cloudformation/templates (root.yaml, nested/*.yaml, stacks.json, stack-policy-*-prod.json), the
parameter files of dev and prod, the purpose of each resource and the node that shows it on the scenario page
(scripts/diagrams/architecture/stacks.py) and the boxes of the two draw.io diagrams (WHERE below). Dev and prod come
from the same templates: an item is "prod only" when its condition is IsProd, "not created yet" when its condition
needs a value that stacks.json does not publish, and "settings differ" when it reads a parameter whose dev and prod
values differ or a prod stack policy protects it. Nothing is read from AWS unless --live is given. Needs PyYAML.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CFN = REPO / "aws" / "cloudformation"
PAGE = REPO / "docs" / "stacks-map.html"
ICON_DIR = HERE.parent / "architecture" / "icons"
sys.path.insert(0, str(HERE.parent / "architecture"))
from stacks import RESOURCES  # noqa: E402

AS_OF = "2026-12-15"
PRIVACY = (
    (r"(?<!\d)\d{12}(?!\d)", "12-digit number"),
    (r"[\w.+-]+@[\w-]+\.\w{2,}", "email"),
    (r"arn:aws[\w-]*:[\w-]*:[\w-]*:\d+", "ARN with an account"),
)
SCENE = {
    "r": "1. Calculation",
    "h": "2. History write",
    "q": "3. History read",
    "x": "4. Rejected requests",
    "f": "5. Internal failure",
    "d": "6. Retries and DLQ",
    "e": "7. Shared API edge",
    "p": "8. Deploy dev",
    "g": "9. Deploy prod",
    "s": "10. Stacks",
}
ICON_BY_TYPE = {
    "AWS::KMS::Key": "kms",
    "AWS::KMS::Alias": "kms",
    "AWS::Events::EventBus": "eventbridge-custom-event-bus",
    "AWS::Events::EventBusPolicy": "eventbridge-custom-event-bus",
    "AWS::Events::Archive": "eventbridge",
    "AWS::Events::Rule": "eventbridge-rule",
    "AWS::SNS::Topic": "sns-topic",
    "AWS::SNS::TopicPolicy": "sns-topic",
    "AWS::SQS::Queue": "sqs-queue",
    "AWS::SQS::QueuePolicy": "sqs-queue",
    "AWS::DynamoDB::Table": "dynamodb-table",
    "AWS::Serverless::LayerVersion": "lambda",
    "AWS::Serverless::Api": "api-gateway",
    "AWS::Serverless::Function": "lambda-function",
    "AWS::ApiGateway::DomainName": "api-gateway-endpoint",
    "AWS::ApiGateway::BasePathMapping": "api-gateway-endpoint",
    "AWS::SSM::Parameter": "ssm-parameter-store",
    "AWS::CloudWatch::Alarm": "cloudwatch-alarm",
    "AWS::Logs::LogGroup": "cloudwatch-logs",
    "AWS::IAM::Role": "iam-role",
    "AWS::WAFv2::WebACLAssociation": "waf",
}
GROUP_BY_TYPE = {
    "KMS": "Encryption",
    "Events": "EventBridge",
    "SNS": "Alerts",
    "SQS": "Queues",
    "DynamoDB": "Table",
    "Serverless": "API and functions",
    "ApiGateway": "API and functions",
    "SSM": "Published target",
    "CloudWatch": "Alarms",
    "Logs": "Logs",
    "IAM": "Roles",
    "WAFv2": "Web ACL",
}


# ---------------------------------------------------------------- where each resource is drawn
def where(logical: str, rtype: str) -> tuple[str, str]:
    """(layers box, components icon) for a resource of the templates, from architect_*.py."""
    fn = re.match(r"(Calc(Add|Sub|Mul|Div)|HistoryWriter|HistoryReader)", logical)
    fname = ""
    if fn:
        base = fn.group(1)
        fname = {"HistoryWriter": "history-writer", "HistoryReader": "history-reader"}.get(
            base, "calc-" + base[4:].lower()
        )
    t = rtype.split("::")[1]
    if t == "KMS":
        return "Workload key (Platform)", "Key and alias (SecurityStack)"
    if logical in ("MainEventBus", "MainEventBusPolicy"):
        return "Event bus and archive", "evb-useast2-oecalc-<env>"
    if logical == "MainEventArchive":
        return "Event bus and archive", "Event archive"
    if logical == "CalculationPerformedRule":
        return "Event bus and archive (rules)", "Rule calc-performed"
    if logical == "InternalErrorsRule":
        return "Event bus and archive (rules)", "Rule internal-errors"
    if t == "SNS":
        return "Errors topic and alerts DLQ", "Errors topic"
    if logical.startswith("AlertsDlq") and t == "SQS":
        return "Errors topic and alerts DLQ", "Alerts DLQ"
    if logical.startswith("HistoryDlq") and t == "SQS":
        return "History queue and DLQ", "History DLQ"
    if logical.startswith("HistoryQueue"):
        return "History queue and DLQ", "History queue"
    if t == "CloudWatch":
        if "Dlq" in logical:
            return "CloudWatch alarms", "DLQ alarms (2), MessagingStack"
        if (
            logical.startswith(("HistoryRead", "HistoryWrite", "HistoryByOccurredAt"))
            and "Throttles" in logical
            and not fname
        ):
            return "CloudWatch alarms", "Throttle alarms (4), DataStack"
        return "CloudWatch alarms", "Alarms (AppStack column)"
    if t == "DynamoDB":
        return "History table", "tb-useast2-oecalc-history-<env>"
    if logical == "BaseLayer":
        return "not drawn (part of every function)", "Base layer"
    if t == "Serverless" and logical.endswith("Function"):
        box = "calc-add, calc-sub, calc-mul, calc-div" if fname.startswith("calc") else fname
        return box, fname + " (with versions and alias live)"
    if logical == "CalculatorApi":
        return "API Gateway REST API", "apig-useast2-oecalc-<env>"
    if t == "ApiGateway":
        return "API Gateway REST API (custom domain)", "Custom domain"
    if t == "SSM":
        return "Published target (Platform)", "api-backends/sls/ (SSM)"
    if t == "IAM":
        return "Function roles (6) (Platform)", "Roles (6) (AppStack column)"
    if t == "Logs":
        return "Log groups (8)", "Log groups (8) (AppStack column)"
    if t == "WAFv2":
        return "API web ACL (PROD ONLY)", "API WebACLAssociation (dashed, prod)"
    return "not drawn", "not drawn"


def short_title(logical: str) -> str:
    """Two or three words for a tile; the logical id stays in the note."""
    fixed = {
        "Api5xxAlarm": "API 5XX alarm",
        "Api4xxAlarm": "API 4XX alarm",
        "ApiAccessLogGroup": "API access logs",
        "ApiExecutionLogGroup": "API execution logs",
        "HistoryReadThrottlesAlarm": "Table read throttles",
        "HistoryWriteThrottlesAlarm": "Table write throttles",
        "HistoryByOccurredAtReadThrottlesAlarm": "Index read throttles",
        "HistoryByOccurredAtWriteThrottlesAlarm": "Index write throttles",
        "AlertsDlqNotEmptyAlarm": "Alerts DLQ alarm",
        "HistoryDlqNotEmptyAlarm": "History DLQ alarm",
        "CalculatorApi": "REST API",
        "ApiWebAclAssociation": "API web ACL association",
        "TargetDnsNameParameter": "dns-name parameter",
        "TargetHostedZoneIdParameter": "hosted-zone-id parameter",
    }
    if logical in fixed:
        return fixed[logical]
    m = re.match(r"(Calc(?:Add|Sub|Mul|Div)|HistoryWriter|HistoryReader)(.*)$", logical)
    if m:
        name = re.sub(r"(?<!^)([A-Z])", r"-\1", m.group(1)).lower()
        rest = {
            "Function": "",
            "Role": " role",
            "LogGroup": " logs",
            "ErrorsAlarm": " errors alarm",
            "ThrottlesAlarm": " throttles alarm",
        }.get(m.group(2), " " + m.group(2))
        return name + rest
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", logical).replace("Dlq", "DLQ").replace("Kms", "KMS")
    return words.removeprefix("Main ")


# ---------------------------------------------------------------- templates
class CfnLoader(yaml.SafeLoader):
    """Safe loader that keeps the CloudFormation short tags as {"Fn::X": value}."""


def _tag(loader: yaml.SafeLoader, suffix: str, node: yaml.Node) -> Any:
    name = "Ref" if suffix == "Ref" else f"Fn::{suffix}"
    if isinstance(node, yaml.ScalarNode):
        return {name: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {name: loader.construct_sequence(node, deep=True)}
    return {name: loader.construct_mapping(node, deep=True)}  # type: ignore[arg-type]


CfnLoader.add_multi_constructor("!", _tag)


def load(path: Path) -> dict[str, Any]:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=CfnLoader)  # noqa: S506 - safe loader


def reads(body: Any, name: str) -> bool:
    text = json.dumps(body)
    return f'{{"Ref": "{name}"}}' in text or "${" + name + "}" in text


def model() -> dict[str, Any]:
    registry = json.loads((CFN / "templates" / "stacks.json").read_text(encoding="utf-8"))
    params = {
        env: json.loads((CFN / "parameters" / f"{env}-us-east-2.json").read_text(encoding="utf-8"))[
            "Parameters"
        ]
        for env in ("dev", "prod")
    }
    differ = sorted(
        k
        for k in params["dev"]
        if params["dev"][k] != params["prod"].get(k) and k != "EnvironmentType"
    )
    protected: dict[str, str] = {}
    for file in registry["prodStackPolicies"].values():
        policy = json.loads((CFN / "templates" / file).read_text(encoding="utf-8"))
        for st in policy["Statement"]:
            if st["Effect"] == "Deny":
                for r in st["Resource"]:
                    protected[r.split("/", 1)[1]] = file
    stacks = []
    for n in registry["nestedStacks"]:
        tpl = load(CFN / n["template"])
        conds = {
            c: [k for k in params["dev"] if reads(v, k)]
            for c, v in (tpl.get("Conditions") or {}).items()
        }
        glob = (tpl.get("Globals") or {}).get("Function", {})
        stacks.append(
            {
                "logical": n["logicalId"],
                "file": n["template"],
                "resources": tpl["Resources"],
                "conditions": conds,
                "globals": glob,
            }
        )
    return {
        "registry": registry,
        "params": params,
        "differ": differ,
        "protected": protected,
        "stacks": stacks,
    }


def items_from(m: dict[str, Any], err: list[str]) -> list[dict[str, Any]]:
    waf_published = bool(m["registry"]["webAclArnParameter"].get("prod"))
    items: list[dict[str, Any]] = []
    for st in m["stacks"]:
        sid = st["logical"].removesuffix("Stack").lower()
        for logical, body in st["resources"].items():
            rtype = body["Type"]
            if logical not in RESOURCES:
                err.append(f"{logical}: no purpose in architecture/stacks.py RESOURCES")
                continue
            desc, node = RESOURCES[logical]
            cond = body.get("Condition", "")
            scope: Any = [body.get("Properties", {})]
            if rtype == "AWS::Serverless::Function":
                scope.append(st["globals"])
            text = json.dumps(scope)
            used = set(re.findall(r'"Fn::If": \["(\w+)"', text))
            via = {p for c in used for p in st["conditions"].get(c, [])}
            diffs = [p for p in m["differ"] if reads(scope, p) or p in via]
            if logical in m["protected"]:
                diffs.append(f"prod stack policy ({m['protected'][logical]})")
            if cond == "IsProd":
                env, where_in = "prod", [f"prod-{sid}"]
            elif cond == "HasWebAcl":
                env, where_in = ("prod" if waf_published else "notyet"), [f"prod-{sid}"]
            else:
                env, where_in = ("differs" if diffs else "same"), [f"dev-{sid}", f"prod-{sid}"]
            layers, comp = where(logical, rtype)
            drawn = "comp" if not comp.startswith("not") else "none"
            if (
                "(" in comp
                and drawn == "comp"
                and any(w in comp for w in ("(2)", "(4)", "(6)", "(8)", "column"))
            ):
                drawn = "group"
            scene = SCENE.get(node.split("_", 1)[0], "") if node else ""
            icon = ICON_BY_TYPE.get(rtype)
            if not icon:
                err.append(f"{logical}: no icon for {rtype}")
                continue
            note = [f"Layers: {layers}.", f"Components: {comp}."]
            if scene:
                note.append(f"Scenario page: scene {scene}.")
            if diffs:
                note.append("Differs in prod: " + ", ".join(dict.fromkeys(diffs)) + ".")
            if cond:
                note.append(
                    f"Condition {cond}"
                    + (
                        "; no web ACL for the API is published yet (the web portal has its own WAF)."
                        if cond == "HasWebAcl" and not waf_published
                        else "."
                    )
                )
            items.append(
                {
                    "title": short_title(logical),
                    "logical": logical,
                    "desc": desc,
                    "in": where_in,
                    "group": GROUP_BY_TYPE.get(rtype.split("::")[1], rtype.split("::")[1]),
                    "icon": icon,
                    "stack": sid,
                    "env": env,
                    "drawn": drawn,
                    "status": "notyet" if env == "notyet" else "iac",
                    "type": rtype,
                    "note": " ".join(note),
                }
            )
    return items


EXTERNAL = [
    (
        "Cognito user pool",
        "One pool and app client per environment; its ids reach the root stack as parameters from GitHub environment variables.",
        "Identity",
        "cognito",
        "Cognito user pool (web page repository)",
    ),
    (
        "Route 53 weighted record",
        "Shared API host name; reads the two published SSM parameters of AppStack.",
        "Edge",
        "route-53",
        "Route 53 weighted (shared-resources)",
    ),
    (
        "Certificate ARN parameter",
        "/oecalc/<env>/api-certificate-arn, written by shared-resources and resolved by the custom domain.",
        "Edge",
        "ssm-parameter-store",
        "api-certificate-arn (shared-resources)",
    ),
    (
        "Artifacts bucket",
        "Add-ons bucket that receives the packaged templates and code under the prefix of each environment.",
        "Delivery",
        "s3-bucket",
        "Artifacts bucket (add-ons)",
    ),
    (
        "Deploy role",
        "Role of the GitHub environment, assumed through OIDC; with the permissions boundary of every function role.",
        "Delivery",
        "iam-role",
        "Deploy role (OIDC)",
    ),
    (
        "API web ACL",
        "Regional web ACL for the calculator API (REST API stage), prod only, from the add-ons; not published yet (deviation APIGW-10-PROD-WAF). It is not the web portal, which has its own WAF in its own repository.",
        "Edge",
        "waf",
        "API web ACL (regional, prod, not published)",
    ),
]


def externals() -> list[dict[str, Any]]:
    out = []
    for title, desc, group, icon, comp in EXTERNAL:
        prod_only = title == "API web ACL"
        out.append(
            {
                "title": title,
                "desc": desc,
                "in": ["outside"],
                "group": group,
                "icon": icon,
                "stack": "outside",
                "env": "notyet" if prod_only else "same",
                "drawn": "ext",
                "status": "notyet" if prod_only else "ext",
                "type": "outside this repository",
                "note": f"Components: {comp}. Grey dashed box in both draw.io diagrams.",
            }
        )
    return out


# ---------------------------------------------------------------- page
def js(value: Any) -> str:
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            key = k if re.fullmatch(r"[A-Za-z_$][\w$]*", k) else json.dumps(k)
            parts.append(f"{key}:{js(v)}")
        return "{" + ", ".join(parts) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(js(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def note_of(item: dict[str, Any]) -> str:
    head = item["type"] + (f", logical id {item['logical']}" if item.get("logical") else "")
    return head + ". " + item["note"]


def render(live: dict[str, Any] | None = None) -> tuple[bytes, list[str], str]:
    err: list[str] = []
    m = model()
    items = items_from(m, err) + externals()
    roots = {env: m["registry"]["environments"][env]["rootStack"] for env in ("dev", "prod")}
    counts = {
        env: sum(
            1
            for i in items
            if f"{env}-app" in i["in"] or any(x.startswith(env + "-") for x in i["in"])
        )
        for env in ("dev", "prod")
    }
    alarms = {
        env: sum(
            1
            for i in items
            if i["type"] == "AWS::CloudWatch::Alarm"
            and any(x.startswith(env + "-") for x in i["in"])
        )
        for env in ("dev", "prod")
    }
    if live:
        for it in items:
            extra = []
            for env in ("dev", "prod"):
                hit = live.get(env, {}).get("resources", {}).get(it.get("logical", ""))
                if hit:
                    extra.append(f"{env}: {hit}")
            if extra:
                it["note"] += " LIVE " + "; ".join(extra) + "."
    stack_label = {
        "security": "SecurityStack",
        "messaging": "MessagingStack",
        "data": "DataStack",
        "app": "AppStack",
    }

    def account(env: str) -> dict[str, Any]:
        sub = f"{counts[env]} resources from the templates, {alarms[env]} alarms"
        if live and live.get(env, {}).get("summary"):
            sub += "; " + live[env]["summary"]
        return {
            "id": env,
            "label": f"{env} account",
            "sub": sub,
            "icon": "region",
            "children": [
                {
                    "id": f"{env}-root",
                    "label": roots[env],
                    "sub": "root stack: "
                    + (
                        "stack policy, termination protection"
                        if env == "prod"
                        else "no stack policy, destroyable"
                    ),
                    "icon": "cfn-stack",
                    "children": [
                        {
                            "id": f"{env}-{k}",
                            "label": v,
                            "sub": f"{roots[env]}-{v}-<generated>",
                            "icon": "cfn-stack",
                        }
                        for k, v in stack_label.items()
                    ],
                }
            ],
        }

    containers = [
        {
            "id": "outside",
            "label": "Other repositories, account baseline and add-ons",
            "sub": "consumed here, not deployed by this repository",
        },
        account("dev"),
        account("prod"),
    ]
    dims = {
        "stack": {
            "label": "Stack",
            "cats": {
                "security": ["SecurityStack", "c4"],
                "messaging": ["MessagingStack", "c7"],
                "data": ["DataStack", "c9"],
                "app": ["AppStack", "c2"],
                "outside": ["Outside this repository", "c8"],
            },
        },
        "env": {
            "label": "Dev and prod",
            "cats": {
                "same": ["Both, same settings", "c3"],
                "differs": ["Both, settings differ", "c5"],
                "prod": ["Prod only", "c7"],
                "notyet": ["Prod only, not created yet", "c8"],
            },
        },
        "drawn": {
            "label": "Drawn in the diagrams",
            "cats": {
                "comp": ["Own icon in the components diagram", "c1"],
                "group": ["Grouped icon (count) in the components diagram", "c6"],
                "none": ["Not drawn (named in the notes)", "c8"],
                "ext": ["Grey dashed box (other owner)", "c9"],
            },
        },
        "status": {
            "label": "Created by",
            "cats": {
                "iac": ["This repository's templates", "c3"],
                "notyet": ["Not created yet", "c8"],
                "ext": ["Another repository or the baseline", "c9"],
            },
        },
    }
    status = {
        "dim": "status",
        "border": {"iac": "solid", "notyet": "dashed", "ext": "dotted"},
        "faded": ["notyet"],
    }
    order = ["security", "messaging", "data", "app", "outside"]
    lst = {
        "label": "Deploy order",
        "by": "stack",
        "groups": [
            [
                "outside",
                "Before the stacks",
                "Other repositories and the account baseline must exist first: certificate ARN, Cognito pool, artifacts bucket, deploy role.",
            ],
            [
                "security",
                "1. SecurityStack",
                "The workload key encrypts the queues, the topic and the table of the next stacks.",
            ],
            [
                "messaging",
                "2. MessagingStack",
                "Bus, queues and the errors topic; the topic ARN goes to the alarms of Data and App.",
            ],
            ["data", "3. DataStack", "The history table; its name goes to the functions of App."],
            ["app", "4. AppStack", "API, functions, roles, logs, alarms and the published target."],
        ],
    }
    items.sort(key=lambda i: (order.index(i["stack"]), i["group"], i["title"]))
    icon_keys = sorted({i["icon"] for i in items} | {"region", "cfn-stack"})
    icons = {
        k: "data:image/svg+xml;base64,"
        + base64.b64encode((ICON_DIR / f"{k}.svg").read_bytes()).decode("ascii")
        for k in icon_keys
    }
    meta = {
        "title": "Calculator, serverless version: stacks map"
        + (" (internal, live overlay)" if live else ""),
        "lede": (
            "Every resource of the root and nested CloudFormation stacks, in the dev and the prod account, with "
            'where it is drawn: layers diagram, components diagram and scenario page. Switch "Color by" to read '
            "the same resources by stack, by dev and prod, or by diagram."
        ),
        "asOf": AS_OF if not live else live.get("asOf", AS_OF),
        "source": "aws/cloudformation/templates (root.yaml, nested/*.yaml, stacks.json, stack policies), parameters/dev|prod-us-east-2.json, scripts/diagrams (architect_*.py, architecture/stacks.py)"
        + (" and read-only AWS describe calls (internal copy)" if live else ""),
        "howDiagram": (
            "Each account holds the root stack and its four nested stacks; each tile is one resource of a template. "
            "Tiles that exist only in prod sit only in the prod account. Dashed and faded = not created yet; dotted = "
            "owned elsewhere. Select a tile for its purpose and where it is drawn."
        ),
        "howList": "The resources in deploy order, one group per nested stack.",
    }
    data = "".join(
        [
            f"const META = {js(meta)};\n",
            f"const ICONS = {js(icons)};\n",
            f"const DIMENSIONS = {js(dims)};\n",
            f"const STATUS = {js(status)};\n",
            f"const CONTAINERS = {js(containers)};\n",
            f"const LIST = {js(lst)};\n",
            "const ITEMS = [\n"
            + "".join(
                f"  {js({k: v for k, v in i.items() if k not in ('type', 'logical')} | {'note': note_of(i)})},\n"
                for i in items
            )
            + "];\n\n",
        ]
    )
    if not live:
        text_only = data.split("const ICONS", 1)[0] + data.split("const DIMENSIONS", 1)[1]
        for pattern, what in PRIVACY:
            found = re.search(pattern, text_only)
            if found:
                err.append(f"privacy: {what} found: {found.group()}")
    engine = (HERE / "engine.html").read_text(encoding="utf-8")
    start = engine.index("const META = {")
    end = engine.index("/* =====", start)
    head = engine[:start].replace("<title>Explorer map</title>", f"<title>{meta['title']}</title>")
    note = "// Generated by scripts/diagrams/stacks_map/build.py from the templates; do not edit by hand.\n"
    html = head + note + data + engine[end:]
    summary = f"items={len(items)} dev={counts['dev']} prod={counts['prod']} alarms dev={alarms['dev']} prod={alarms['prod']}"
    return html.replace("\r\n", "\n").encode("utf-8"), err, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=PAGE)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--live", type=Path, help="JSON overlay with live data (internal copy only)"
    )
    args = parser.parse_args(argv)
    live = json.loads(args.live.read_text(encoding="utf-8")) if args.live else None
    if live and args.out.resolve().is_relative_to((REPO / "docs").resolve()):
        print(
            "FAIL a live overlay never goes under docs/; use --out ai-related-docs/diagrams/stacks-map-internal.html"
        )
        return 1
    page, err, summary = render(live)
    if err:
        print("\n".join("FAIL " + e for e in err))
        return 1
    if args.check:
        if PAGE.is_file() and PAGE.read_bytes() == page:
            print(f"OK {PAGE.relative_to(REPO)} is up to date ({summary})")
            return 0
        print(
            f"FAIL {PAGE.relative_to(REPO)} is stale: run python scripts/diagrams/stacks_map/build.py"
        )
        return 1
    args.out.write_bytes(page)
    print(f"OK {args.out} {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

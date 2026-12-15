"""Builds docs/architecture-scenarios.html from the scene and stack data, icons/ and engine.html.

Usage (from the repository root):
    python scripts/diagrams/architecture/build.py            write the page
    python scripts/diagrams/architecture/build.py --check    exit 1 when the committed page is not
                                                             what the sources give
    python scripts/diagrams/architecture/build.py --out FILE write the page somewhere else

Before writing, the data is checked against the real stacks: every resource of the root template
and of the nested templates listed in aws/cloudformation/templates/stacks.json must have one row in
stacks.py (and no row may name a resource that does not exist), the root stack names come from
stacks.json, the links drawn to other repositories must be found in the templates, and the scenes
must be consistent (nodes and edges of the scene, at most 14 visible nodes and 9 steps, known
icons, no private data). Needs PyYAML.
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
from layout import NODE, SIZE, ZONES
from scenes import EDGES, NODES, SCENES
from stacks import LINKS, OTHER, RESOURCES, STACKS, STEPS

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PAGE = REPO / "docs" / "architecture-scenarios.html"
CFN_DIR = REPO / "aws" / "cloudformation"
AS_OF = "2026-12-15"
SOURCES = (
    "aws/cloudformation/templates (root.yaml, nested/, stacks.json) and parameters/, "
    "aws/src (handlers and "
    "calculator_core adapters), "
    ".github/workflows/deploy*.yml, docs/technical.md"
)
LIMITS = {"nodes": 14, "steps": 9, "title": 18}
PRIVACY = (
    (r"(?<!\d)\d{12}(?!\d)", "12-digit number"),
    (r"[\w.+-]+@[\w-]+\.\w{2,}", "email"),
    (r"arn:aws[\w-]*:[\w-]*:[\w-]*:\d+", "ARN with an account"),
)
KINDS = {
    "call": "synchronous call",
    "event": "event or trust",
    "data": "data copy",
    "control": "control plane or deployment",
    "alert": "alert or deny",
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
    "AWS::CloudFormation::Stack": "cfn-stack",
    "AWS::CloudWatch::Alarm": "cloudwatch-alarm",
    "AWS::Logs::LogGroup": "cloudwatch-logs",
    "AWS::IAM::Role": "iam-role",
    "AWS::WAFv2::WebACLAssociation": "waf",
}
GROUP_BY_SERVICE = {
    "KMS": "KMS",
    "Events": "EventBridge",
    "SNS": "SNS",
    "SQS": "SQS",
    "DynamoDB": "DynamoDB",
    "Serverless": "Lambda and API Gateway (SAM transform)",
    "ApiGateway": "API Gateway",
    "SSM": "Systems Manager",
    "CloudFormation": "CloudFormation (nested stacks)",
    "CloudWatch": "CloudWatch alarms",
    "Logs": "CloudWatch Logs",
    "IAM": "IAM",
    "WAFv2": "WAF",
}
CONDITIONS = {
    "IsProd": "Prod only (condition IsProd).",
    "HasWebAcl": (
        "Prod only, when the add-ons publish a regional web ACL for this API "
        "(condition HasWebAcl); "
        "none is published yet. Not the web portal, which has its own WAF."
    ),
}
NAME_KEYS = (
    "Name",
    "AliasName",
    "ArchiveName",
    "TopicName",
    "QueueName",
    "TableName",
    "LayerName",
    "FunctionName",
)


# ---------------------------------------------------------------- template
class CfnLoader(yaml.SafeLoader):
    """Safe loader that keeps the CloudFormation short tags as {"Fn::X": value}."""


def _tag(loader: yaml.SafeLoader, suffix: str, node: yaml.Node) -> Any:
    name = "Ref" if suffix == "Ref" else f"Fn::{suffix}"
    if isinstance(node, yaml.ScalarNode):
        value: Any = loader.construct_scalar(node)
        if suffix == "GetAtt":
            value = str(value).split(".", 1)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)  # type: ignore[arg-type]
    return {name: value}


CfnLoader.add_multi_constructor("!", _tag)


def template_files(repo: Path) -> list[Path]:
    """The root template and the nested templates of the stack registry, in deploy order."""
    cfn = repo / "aws" / "cloudformation"
    registry = json.loads((cfn / "templates" / "stacks.json").read_text(encoding="utf-8"))
    root = registry["environments"]["dev"]["template"]
    return [cfn / root, *(cfn / n["template"] for n in registry["nestedStacks"])]


def read_stack(repo: Path) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    """Resources of the root and nested templates (one merged template), root stack name per
    environment (stacks.json) and the naming values of the dev parameters."""
    cfn = repo / "aws" / "cloudformation"
    resources: dict[str, Any] = {}
    for f in template_files(repo):
        part = yaml.load(f.read_text(encoding="utf-8"), Loader=CfnLoader)  # noqa: S506 - safe
        for logical, body in (part.get("Resources") or {}).items():
            if logical in resources:
                raise ValueError(f"{logical} is defined in more than one template")
            resources[logical] = {**body, "_file": f.relative_to(cfn).as_posix()}
    registry = json.loads((cfn / "templates" / "stacks.json").read_text(encoding="utf-8"))
    names = {env: registry["environments"][env]["rootStack"] for env in ("dev", "prod")}
    params = json.loads((cfn / "parameters" / "dev-us-east-2.json").read_text(encoding="utf-8"))
    p = params["Parameters"]
    values = {"StrippedRegion": p["StrippedRegion"], "Context": p["Context"]}
    return {"Resources": resources}, names, values


def resource_name(props: dict[str, Any], stack: str, values: dict[str, str]) -> str:
    """Deployed name with <env>, or "" when the template lets the service or SAM choose it."""
    raw: Any = None
    for key in NAME_KEYS:
        if key in props:
            raw = props[key]
            break
    if isinstance(raw, dict) and isinstance(raw.get("Fn::Sub"), str):
        raw = raw["Fn::Sub"]
    if not isinstance(raw, str):
        return ""
    subs = {
        **values,
        "EnvironmentType": "<env>",
        "AWS::AccountId": "<account-id>",
        "AWS::StackName": stack,
    }
    name = re.sub(r"\$\{([^}]+)\}", lambda m: subs.get(m.group(1), m.group(0)), raw)
    return "" if "${" in name else name


# ---------------------------------------------------------------- stacks scene and table
def build_stacks(
    template: dict[str, Any], names: dict[str, str], values: dict[str, str], err: list[str]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Nodes, edges and the scene of the Stacks tab, and the STACKS table (one card per stack)."""
    root = names["dev"].removesuffix("-dev") + "-<env>"
    if names["prod"] != root.replace("<env>", "prod"):
        err.append(f"stacks.json: root stack names do not follow one pattern: {names}")
    res: dict[str, Any] = template.get("Resources", {})
    files = {f.relative_to(CFN_DIR).as_posix() for f in template_files(REPO)}
    nodes: dict[str, Any] = {}
    for st in STACKS:
        if st["file"] not in files:
            err.append(f"stacks.py STACKS[{st['id']}]: {st['file']} is not in stacks.json")
        mine = [k for k, v in res.items() if v["_file"] == st["file"]]
        nodes[f"s_{st['id']}"] = {
            **st["slot"],
            "kind": "ops",
            "icon": "cfn-stack",
            "title": st["title"],
            "sub": st["sub"].replace("stk-...-sls-<env>", "root, per env"),
            "detail": f"{st['name'].format(root=root)}\n{st['desc']}\nTemplate: aws/cloudformation/"
            f"{st['file']} ({len(mine)} resources; full list in the table below).",
            "badge": "CFN",
            "bk": "info",
            "scene": "stacks",
        }
    missing_files = files - {st["file"] for st in STACKS}
    if missing_files:
        err.append(f"stacks.py STACKS lacks a card for {sorted(missing_files)}")
    for oid, o in OTHER.items():
        kind = "ops" if o.get("zone") == "aws" else "client"
        nodes[oid] = {**o["slot"], "kind": kind, "icon": "cfn-stack", "scene": "stacks"}
        nodes[oid].update({k: o[k] for k in ("title", "sub", "detail")})
    text = "\n".join(f.read_text(encoding="utf-8") for f in template_files(REPO))
    edges: dict[str, Any] = {}
    for eid, link in LINKS.items():
        if link["check"] and link["check"] not in text:
            err.append(
                f"stacks.py LINKS[{eid}]: '{link['check']}' is not in the templates; the link no "
                "longer exists"
            )
        edges[eid] = {k: v for k, v in link.items() if k != "check"} | {
            "scene": "stacks",
            "state": "off",
        }
    steps: list[dict[str, Any]] = []
    lit: list[str] = []
    for step in STEPS:
        delta: dict[str, Any] = {
            "title": step["title"],
            "text": step["text"],
            "edges": dict.fromkeys(lit, "off"),
        }
        delta["edges"].update(dict.fromkeys(step["edges"], "on"))
        if step["edges"]:
            delta["flow"] = [step["edges"]]
        delta["pulse"] = step["pulse"]
        if step.get("prodBadges"):
            delta["nodes"] = {
                f"s_{st['id']}": {"badge": st["prod"], "bk": "warn"}
                for st in STACKS
                if st.get("prod")
            }
        elif steps and STEPS[len(steps) - 1].get("prodBadges"):
            delta["nodes"] = {f"s_{st['id']}": {"badge": "CFN", "bk": "info"} for st in STACKS}
        steps.append(delta)
        lit = step["edges"]
    scene = {
        "id": "stacks",
        "tab": "10. Stacks",
        "desc": (
            "What is deployed: one CloudFormation root stack per environment (one AWS account "
            "each) with four nested stacks, named in aws/cloudformation/templates/stacks.json. "
            "The dashed "
            "lines are the values passed between stacks and repositories; the table below lists "
            "every resource of each template, with dev or prod names."
        ),
        "steps": steps,
        "late": [],
        "startDelta": {},
    }

    missing, extra = sorted(set(res) - set(RESOURCES)), sorted(set(RESOURCES) - set(res))
    if missing:
        err.append(f"stacks.py RESOURCES lacks {missing}: describe every resource of the templates")
    if extra:
        err.append(f"stacks.py RESOURCES names resources that are not in the templates: {extra}")
    table: list[dict[str, Any]] = []
    for st in STACKS:
        rows: list[dict[str, Any]] = []
        for logical, body in res.items():
            if logical not in RESOURCES or body["_file"] != st["file"]:
                continue
            rtype = body["Type"]
            desc, where = RESOURCES[logical]
            icon = ICON_BY_TYPE.get(rtype)
            if not icon:
                err.append(f"{logical}: no icon for type {rtype}; add it to ICON_BY_TYPE")
                continue
            cond = body.get("Condition")
            row: dict[str, Any] = {
                "group": GROUP_BY_SERVICE.get(rtype.split("::")[1], rtype.split("::")[1]),
                "icon": icon,
                "logical": logical,
                "type": rtype,
                "desc": desc
                + (f" {CONDITIONS.get(cond, 'Condition: ' + str(cond) + '.')}" if cond else ""),
            }
            name = resource_name(body.get("Properties", {}) or {}, root, values)
            if name:
                row["name"] = name
            if where:
                row["node"] = where
            rows.append(row)
        order = list(dict.fromkeys(r["group"] for r in rows))
        rows.sort(key=lambda r: order.index(r["group"]))
        table.append(
            {
                "id": f"stk-{st['id']}",
                "title": st["title"],
                "tool": "CFN",
                "icon": "cfn-stack",
                "name": st["name"].format(root=root),
                "desc": f"{st['desc']} Template: aws/cloudformation/{st['file']}.",
                "node": f"s_{st['id']}",
                "scene": "stacks",
                "resources": rows,
            }
        )
    return nodes, edges, scene, table


# ---------------------------------------------------------------- scenes
def check_and_states(
    nodes: dict[str, Any],
    edges: dict[str, Any],
    scenes: list[dict[str, Any]],
    table: list[dict[str, Any]],
    err: list[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Validates the scenes and returns STATES and the SCENES of the page (without build-only
    keys)."""
    zones = {z["id"] for z in ZONES}
    for nid, n in nodes.items():
        w = n.get("w", NODE[0])
        room = w - (58 if n.get("icon") else 20)
        if len(n["title"]) > LIMITS["title"] or len(n["title"]) * 7.8 > room:
            err.append(
                f"node {nid}: title '{n['title']}' does not fit a {w} wide box; shorten it or "
                "widen the box"
            )
        for line in str(n.get("sub", "")).split("\n"):
            if len(line) * 6.6 > room:
                err.append(f"node {nid}: sub '{line}' does not fit a {w} wide box")
        if n.get("zone") and n["zone"] not in zones:
            err.append(f"node {nid}: unknown zone {n['zone']}")
        if not n.get("detail"):
            err.append(f"node {nid}: detail missing")
    for eid, e in edges.items():
        for end in ("from", "to"):
            if e[end] not in nodes:
                err.append(f"edge {eid}: {end} {e[end]} is not a node")
            elif nodes[e[end]]["scene"] != e["scene"]:
                err.append(f"edge {eid}: {end} {e[end]} belongs to another scene")
        if e["kind"] not in KINDS:
            err.append(f"edge {eid}: unknown kind {e['kind']}")
    states: dict[str, Any] = {}
    out: list[dict[str, Any]] = []
    ids = [s["id"] for s in scenes]
    if len(set(ids)) != len(ids):
        err.append(f"duplicate scene ids: {ids}")
    for sc in scenes:
        sid = sc["id"]
        mine_n = {k for k, n in nodes.items() if n["scene"] == sid}
        mine_e = {k for k, e in edges.items() if e["scene"] == sid}
        if len(sc["steps"]) > LIMITS["steps"]:
            err.append(f"scene {sid}: {len(sc['steps'])} steps (limit {LIMITS['steps']})")
        if len(mine_n) > LIMITS["nodes"]:
            err.append(f"scene {sid}: {len(mine_n)} nodes (limit {LIMITS['nodes']})")
        start: dict[str, Any] = {
            "nodes": {k: {"mode": "hidden"} for k in nodes if k not in mine_n},
            "edges": {k: "off" for k in edges if k not in mine_e or k in sc["late"]},
            "labels": {},
        }
        for k, v in sc["startDelta"].get("nodes", {}).items():
            start["nodes"][k] = {**start["nodes"].get(k, {}), **v}
        start["edges"].update(sc["startDelta"].get("edges", {}))
        states[sid] = start
        used: set[str] = set()
        for i, st in enumerate(sc["steps"]):
            tag = f"scene {sid} step {i + 1}"
            refs_n = set(st.get("nodes", {})) | set(st.get("pulse", [])) | set(st.get("alarm", []))
            refs_e = set(st.get("edges", {})) | set(st.get("labels", {}))
            for item in st.get("flow", []):
                for raw in item if isinstance(item, list) else [item]:
                    refs_e.add(raw.lstrip("~!"))
            for k in refs_n - mine_n:
                err.append(f"{tag}: node {k} is not a node of this scene")
            for k in refs_e - mine_e:
                err.append(f"{tag}: edge {k} is not an edge of this scene")
            used |= refs_e
            if not st.get("title") or not st.get("text"):
                err.append(f"{tag}: title and text are required")
        for k in sorted(mine_e - used):
            err.append(f"scene {sid}: edge {k} is never used by a step")
        out.append(
            {k: v for k, v in sc.items() if k not in ("late", "startDelta")} | {"start": sid}
        )
    first_scene: dict[str, str] = {}
    for sc in scenes:
        for k, n in nodes.items():
            if n["scene"] == sc["id"]:
                first_scene.setdefault(k, sc["id"])
    for st in table:
        for r in st["resources"]:
            if r.get("node"):
                if r["node"] not in nodes:
                    err.append(f"table {st['id']}.{r['logical']}: node {r['node']} does not exist")
                else:
                    r["scene"] = first_scene[r["node"]]
            elif r.get("zone") and r["zone"] not in zones:
                err.append(f"table {st['id']}.{r['logical']}: zone {r['zone']} does not exist")
    return states, out


# ---------------------------------------------------------------- output
def js(value: Any) -> str:
    """JavaScript literal: identifier keys unquoted (so the checker sees `icon:"key"`), JSON
    values."""
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            key = k if re.fullmatch(r"[A-Za-z_$][\w$]*", k) else json.dumps(k)
            parts.append(f"{key}:{js(v)}")
        return "{" + ", ".join(parts) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(js(v) for v in value) + "]"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return json.dumps(value, ensure_ascii=False)


def block(name: str, value: dict[str, Any] | list[Any]) -> str:
    items = value.items() if isinstance(value, dict) else enumerate(value)
    lines = []
    for k, v in items:
        lines.append(f"  {js(v)}," if isinstance(value, list) else f"  {js({k: v})[1:-1]},")
    o, c = ("[", "]") if isinstance(value, list) else ("{", "}")
    return f"const {name} = {o}\n" + "\n".join(lines) + f"\n{c};\n"


def render(repo: Path) -> tuple[bytes, list[str], str]:
    err: list[str] = []
    template, names, values = read_stack(repo)
    s_nodes, s_edges, s_scene, table = build_stacks(template, names, values, err)
    count = f"{len(template.get('Resources', {}))} resources in the templates"
    if count not in NODES["p_stack"]["detail"]:
        err.append(f"scenes.py p_stack: the detail must say '{count}'")
    strip = ("scene", "pos")
    nodes = {**NODES, **s_nodes}
    edges = {**EDGES, **s_edges}
    scenes = [*SCENES, s_scene]
    states, page_scenes = check_and_states(nodes, edges, scenes, table, err)

    used_icons = {n["icon"] for n in nodes.values()} | {z["icon"] for z in ZONES if z.get("icon")}
    used_icons |= {st["icon"] for st in table} | {
        r["icon"] for st in table for r in st["resources"]
    }
    icons: dict[str, str] = {}
    for key in sorted(used_icons):
        f = HERE / "icons" / f"{key}.svg"
        if not f.is_file():
            err.append(
                f"icon {key}: {f.relative_to(repo)} missing (copy it from the official pack, see "
                "README)"
            )
            continue
        icons[key] = "data:image/svg+xml;base64," + base64.b64encode(f.read_bytes()).decode("ascii")
    extra = sorted(p.stem for p in (HERE / "icons").glob("*.svg") if p.stem not in used_icons)
    if extra:
        err.append(f"icons not used by the page (remove them): {extra}")

    meta = {
        "title": "Calculator, serverless version: scenarios",
        "subtitle": (
            "How a calculation, its history, a failure and a release travel through the root and "
            "nested CloudFormation stacks of aws/cloudformation, in dev and in prod. GitHub has no "
            "official AWS icon: a generic AWS icon is used and named in its box."
        ),
        "asOf": AS_OF,
        "source": SOURCES,
        "envs": ["dev", "prod"],
        "size": SIZE,
        "node": NODE,
    }
    data = "".join(
        [
            block("META", meta),
            block("ICONS", icons),
            block(
                "KINDS",
                {k: v for k, v in KINDS.items() if any(e["kind"] == k for e in edges.values())},
            ),
            block("ZONES", ZONES),
            block(
                "NODES",
                {k: {a: b for a, b in v.items() if a not in strip} for k, v in nodes.items()},
            ),
            block(
                "EDGES",
                {k: {a: b for a, b in v.items() if a not in strip} for k, v in edges.items()},
            ),
            block("STATES", states),
            block("SCENES", page_scenes),
            block("STACKS", table),
        ]
    )
    text_only = data.split("const ICONS", 1)[0] + data.split("const KINDS", 1)[1]
    for pattern, what in PRIVACY:
        found = re.search(pattern, text_only)
        if found:
            err.append(f"privacy: {what} found: {found.group()}")

    engine = (HERE / "engine.html").read_text(encoding="utf-8")
    start = engine.index("\nconst META = {") + 1
    end = engine.index("/* =====", engine.index("// STACKS (optional)"))
    head = engine[:start].replace(
        "<title>Scenario animation</title>", f"<title>{meta['title']}</title>"
    )
    note = (
        "// Generated by scripts/diagrams/architecture/build.py"
        " from scenes.py, stacks.py and the templates.\n"
    )
    html = head + note + data + "\n" + engine[end:]
    summary = (
        f"scenes={len(page_scenes)} steps={sum(len(s['steps']) for s in page_scenes)} "
        f"nodes={len(nodes)} "
        f"edges={len(edges)} stacks={len(table)} "
        f"resources={sum(len(s['resources']) for s in table)} icons={len(icons)}"
    )
    return html.replace("\r\n", "\n").encode("utf-8"), err, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--out", type=Path, default=PAGE, help="where to write the page (default: %(default)s)"
    )
    parser.add_argument(
        "--check", action="store_true", help="compare with the committed page instead of writing"
    )
    args = parser.parse_args(argv)
    page, err, summary = render(REPO)
    if err:
        print("\n".join("FAIL " + e for e in err))
        return 1
    if args.check:
        if PAGE.is_file() and PAGE.read_bytes() == page:
            print(f"OK {PAGE.relative_to(REPO)} is up to date ({summary})")
            return 0
        print(
            f"FAIL {PAGE.relative_to(REPO)} is stale: run python "
            "scripts/diagrams/architecture/build.py"
        )
        return 1
    args.out.write_bytes(page)
    print(f"OK {args.out} {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

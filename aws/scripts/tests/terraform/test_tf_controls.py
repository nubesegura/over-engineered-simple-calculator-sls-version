"""HCL control tests of the Terraform tree (modules and environments).

Each rule is a small check function that returns a list of violations. Every check is tested twice:

* on fixtures (always on): a clean fixture tree gives no violation and a planted-defect fixture tree under
  ``fixtures/terraform/planted`` gives one violation per planted defect;
* on the real ``aws/terraform`` tree: the check fails with a readable list of the violations.

The checks read the text of the files (comments removed, strings and braces tracked); no HCL parser is needed.
Offline only.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from block_pins import BLOCK as BLOCK_SOURCE

Check = Callable[[Path], list[str]]

MANDATORY_TAGS = ("team-owner", "project-name", "app-name", "repo-name", "env-type")

# Design section 2: types that no module of this workload may declare (patterns on the resource type).
FORBIDDEN_TYPE_PATTERNS = (
    r"aws_wafv2_web_acl",
    r"aws_wafv2_web_acl_logging_configuration",
    r"aws_backup_.*",
    r"aws_api_gateway_account",
    r"aws_acm_certificate.*",
    r"aws_route53_.*",
    r"aws_s3_bucket",
    r"aws_cloudtrail.*",
    r"aws_config_.*",
    r"aws_guardduty_.*",
    r"aws_securityhub_.*",
    r"aws_iam_openid_connect_provider",
)
ATTACHMENT_TYPES = ("aws_iam_role_policy_attachment", "aws_iam_policy_attachment")

ROLE_NAME_PATTERN = re.compile(
    r'^"iamr-\$\{[^}]*region_code[^}]*\}-\$\{[^}]*context[^}]*\}-.+-\$\{[^}]*env_type[^}]*\}"$'
)

# Constants of this workload and environment names, never in a reusable module.
SLS_CONSTANT_PATTERNS = {
    "workload name": re.compile(r"oecalc|over-engineered|calc-api|nube-segura"),
    "account id": re.compile(r"(?<![0-9A-Za-z])[0-9]{12}(?![0-9A-Za-z])"),
    "region literal": re.compile(r"(?<![A-Za-z0-9-])(?:us|eu|ap|sa|ca|me|af)-[a-z]+-[0-9](?![0-9])"),
    "domain": re.compile(r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|dev|app)\b"),
}
DOMAIN_ALLOWED = ("amazonaws.com", "amazon.com")
ENV_LITERAL = re.compile(r'"(?:dev|prod|qa|stg|staging|test)"')
STRICT_TEST = re.compile(r'(?:==|!=)\s*"strict"|"strict"\s*(?:==|!=)')
TEXT_ATTRIBUTES = ("description", "error_message")


# ---------------------------------------------------------------------------
# Small HCL text helpers
# ---------------------------------------------------------------------------


def strip_comments(text: str) -> str:
    """Remove ``#``, ``//`` and ``/* */`` comments that are outside double-quoted strings."""
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch == "#" or text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 1
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _match_brace(text: str, open_index: int) -> int:
    """Index of the brace that closes the one at ``open_index`` (strings are skipped)."""
    depth = 0
    in_string = False
    i = open_index
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text) - 1


def blocks(text: str, kind: str, *, labels: int) -> Iterator[tuple[tuple[str, ...], str]]:
    """Yield (labels, body) of every block ``kind "a" "b" { ... }`` of a comment-free text."""
    pattern = re.compile(rf"(?m)^[ \t]*{kind}" + r'[ \t]+"([^"]+)"' * labels + r"[ \t]*\{")
    for match in pattern.finditer(text):
        start = match.end() - 1
        yield tuple(match.groups()), text[start + 1 : _match_brace(text, start)]


def top_level(body: str) -> str:
    """Body without the content of nested braces, so ``name =`` of a nested block is not read."""
    out: list[str] = []
    depth = 0
    in_string = False
    i = 0
    while i < len(body):
        ch = body[i]
        if in_string:
            if depth == 0:
                out.append(ch)
            if ch == "\\" and i + 1 < len(body):
                if depth == 0:
                    out.append(body[i + 1])
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            if depth == 0:
                out.append(ch)
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            out.append(ch)
        i += 1
    return "".join(out)


def attribute(body: str, name: str) -> str | None:
    """Value text of a top-level attribute, or None when the attribute is absent."""
    match = re.search(rf"(?m)^[ \t]*{name}[ \t]*=[ \t]*(.*)$", top_level(body))
    return match.group(1).strip() if match else None


def read(path: Path) -> str:
    return strip_comments(path.read_text(encoding="utf-8"))


def module_files(root: Path, suffix: str = ".tf") -> list[Path]:
    return sorted((root / "modules").rglob(f"*{suffix}")) if (root / "modules").is_dir() else []


def all_files(root: Path) -> list[Path]:
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and p.suffix in {".tf", ".hcl"}
        and ".terraform" not in p.parts
        and ".terragrunt-cache" not in p.parts
    )


def resources(root: Path) -> Iterator[tuple[Path, str, str, str]]:
    """Yield (file, type, name, body) of every resource of the modules."""
    for path in module_files(root):
        for (rtype, rname), body in blocks(read(path), "resource", labels=2):
            yield path, rtype, rname, body


def where(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


# ---------------------------------------------------------------------------
# Checks (each returns the list of violations)
# ---------------------------------------------------------------------------


def role_boundary_violations(root: Path) -> list[str]:
    """Every ``aws_iam_role`` sets ``permissions_boundary`` from a variable, the policy data source or the ARN local."""
    problems = []
    for path, rtype, rname, body in resources(root):
        if rtype != "aws_iam_role":
            continue
        value = attribute(body, "permissions_boundary")
        if value is None:
            problems.append(f"{where(root, path)}: aws_iam_role.{rname} has no permissions_boundary")
        elif not any(ref in value for ref in ("var.", "data.aws_iam_policy.", "local.boundary_policy_arn")):
            problems.append(
                f"{where(root, path)}: aws_iam_role.{rname} permissions_boundary is not read from a variable"
            )
    return problems


def managed_policy_violations(root: Path) -> list[str]:
    """No attachment resource and no ``managed_policy_arns``: roles carry inline policies only."""
    problems = []
    for path, rtype, rname, body in resources(root):
        if rtype in ATTACHMENT_TYPES:
            problems.append(f"{where(root, path)}: {rtype}.{rname} attaches a managed policy")
        if rtype == "aws_iam_role" and attribute(body, "managed_policy_arns") is not None:
            problems.append(f"{where(root, path)}: aws_iam_role.{rname} sets managed_policy_arns")
    return problems


def role_name_violations(root: Path) -> list[str]:
    """Role names follow ``iamr-<region code>-<context>-<service>-<env>`` built from the naming variables."""
    problems = []
    for path, rtype, rname, body in resources(root):
        if rtype != "aws_iam_role":
            continue
        value = attribute(body, "name")
        if value is None or not ROLE_NAME_PATTERN.match(value):
            problems.append(
                f"{where(root, path)}: aws_iam_role.{rname} name {value!r} is not iamr-<region>-<context>-...-<env>"
            )
    return problems


def tag_violations(root: Path, repo_name: str) -> list[str]:
    """``root.hcl`` carries the five tags (repo-name = repository) in every ``aws`` provider ``default_tags``."""
    root_hcl = root / "environments" / "root.hcl"
    if not root_hcl.is_file():
        return ["environments/root.hcl is missing"]
    text = read(root_hcl)
    problems = []
    tag_map = re.search(r"mandatory_tags\s*=\s*\{(.*?)\n\s*\}", text, re.DOTALL)
    tag_text = tag_map.group(1) if tag_map else ""
    for key in MANDATORY_TAGS:
        if not re.search(rf'"{key}"\s*=', tag_text):
            problems.append(f"environments/root.hcl: mandatory_tags has no {key}")
    repo_value = re.search(r'"repo-name"\s*=\s*"([^"]*)"', tag_text)
    if repo_value is None or repo_value.group(1) != repo_name:
        problems.append(f"environments/root.hcl: repo-name is not the repository name ({repo_name})")
    providers = list(blocks(text, "provider", labels=1))
    if not any(labels == ("aws",) for labels, _ in providers):
        problems.append("environments/root.hcl: no aws provider block")
    for index, (labels, body) in enumerate(providers, start=1):
        if labels != ("aws",):
            continue
        defaults = next((b for _, b in blocks(body, "default_tags", labels=0)), None)
        if defaults is None:
            problems.append(f"environments/root.hcl: aws provider #{index} has no default_tags")
            continue
        problems.extend(
            f"environments/root.hcl: aws provider #{index} default_tags has no {key}"
            for key in MANDATORY_TAGS
            if not re.search(rf'"{key}"\s*=', defaults)
        )
    for path in module_files(root):
        if any(labels == ("aws",) for labels, _ in blocks(read(path), "provider", labels=1)):
            problems.append(f"{where(root, path)}: a module declares its own aws provider (tags come from root.hcl)")
    return problems


def forbidden_type_violations(root: Path) -> list[str]:
    """No resource or data of the forbidden list (account-wide and edge pieces owned elsewhere)."""
    problems = []
    for path, rtype, rname, _ in resources(root):
        if any(re.fullmatch(pattern, rtype) for pattern in FORBIDDEN_TYPE_PATTERNS):
            problems.append(f"{where(root, path)}: forbidden resource {rtype}.{rname}")
    return problems


def packaging_violations(root: Path) -> list[str]:
    """No ``archive_file`` and no ``archive`` provider: artifacts are built and uploaded outside Terraform."""
    problems = []
    for path in all_files(root):
        text = read(path)
        for match in re.finditer(r'(?:data|resource)\s+"archive_file"\s+"([^"]+)"', text):
            problems.append(f"{where(root, path)}: archive_file.{match.group(1)}")
        if re.search(r'hashicorp/archive|provider\s+"archive"|\barchive\s*=\s*\{', text):
            problems.append(f"{where(root, path)}: the archive provider is declared")
    return problems


def prevent_destroy_violations(root: Path) -> list[str]:
    """``prevent_destroy`` would block the controlled destroy; protection comes from the profile."""
    return [
        f"{where(root, path)}: prevent_destroy"
        for path in all_files(root)
        if re.search(r"\bprevent_destroy\b", read(path))
    ]


def _code_lines(text: str) -> Iterator[str]:
    """Lines of a comment-free module text without the prose attributes (description, error_message)."""
    for line in text.splitlines():
        if line.strip().split("=")[0].strip() not in TEXT_ATTRIBUTES:
            yield line


def constant_violations(root: Path) -> list[str]:
    """Modules hold no workload constant (name, account, region, domain, pool id) and no environment literal."""
    problems = []
    for path in module_files(root):
        for code in _code_lines(read(path)):
            line = BLOCK_SOURCE.sub("", code)  # the pinned block URL is not a workload domain
            for label, pattern in SLS_CONSTANT_PATTERNS.items():
                for match in pattern.finditer(line):
                    if label == "domain" and any(match.group(0).endswith(ok) for ok in DOMAIN_ALLOWED):
                        continue
                    problems.append(f"{where(root, path)}: {label} {match.group(0)!r}")
            problems.extend(
                f"{where(root, path)}: environment literal {match.group(0)}" for match in ENV_LITERAL.finditer(line)
            )
    return problems


def strict_test_violations(root: Path) -> list[str]:
    """Module text never tests the protection profile against ``"strict"`` with ``==`` or ``!=``."""
    return [
        f'{where(root, path)}: compares with "strict": {line.strip()}'
        for path in module_files(root)
        for line in _code_lines(read(path))
        if STRICT_TEST.search(line)
    ]


# ---------------------------------------------------------------------------
# Layout checks (design section 3.2): units, locks, modules, variables
# ---------------------------------------------------------------------------

LOCK_NAME = ".terraform.lock.hcl"
CACHE_PARTS = {".terraform", ".terragrunt-cache"}
# The blocks live in the shared repository (see block_pins.py): none is kept here.
EXPECTED_BLOCKS: frozenset[str] = frozenset()
EXPECTED_COMPONENTS = frozenset({"security", "messaging", "data", "functions", "api"})
EXPECTED_UNITS = frozenset(
    {"platform/security", "platform/messaging", "platform/data", "services/functions", "edge/api"}
)
MODULE_FILES = ("versions.tf", "variables.tf", "outputs.tf", "main.tf", "README.md")
LITERAL_IN_INPUT = {
    "ARN literal": re.compile(r"arn:aws[a-z-]*:"),
    "account id": re.compile(r"(?<![0-9A-Za-z])[0-9]{12}(?![0-9A-Za-z])"),
}


def _is_cache(path: Path) -> bool:
    return any(part in CACHE_PARTS for part in path.parts)


def unit_dirs(root: Path) -> list[Path]:
    """Folders of ``environments`` that hold a ``terragrunt.hcl`` (one per unit)."""
    env = root / "environments"
    if not env.is_dir():
        return []
    return sorted(p.parent for p in env.rglob("terragrunt.hcl") if not _is_cache(p))


def parse_lock(text: str) -> dict[str, tuple[str, frozenset[str], int]]:
    """Provider -> (version, h1 hashes, number of zh hashes) of a dependency lock file."""
    found: dict[str, tuple[str, frozenset[str], int]] = {}
    for (source,), body in blocks(strip_comments(text), "provider", labels=1):
        version = re.search(r'version\s*=\s*"([^"]+)"', body)
        found[source] = (
            version.group(1) if version else "",
            frozenset(re.findall(r'"(h1:[^"]+)"', body)),
            len(re.findall(r'"zh:[^"]+"', body)),
        )
    return found


def lock_violations(root: Path) -> list[str]:
    """One lock per unit, none elsewhere, each with a platform hash (``h1:``) and the registry hashes (``zh:``).

    The platform of an ``h1:`` hash cannot be read from the file, so the check compares the hashes of every unit
    for the same provider version: locks generated with ``terraform providers lock -platform=linux_amd64`` on any
    machine are equal, a lock made on another platform differs.
    """
    problems: list[str] = []
    units = unit_dirs(root)
    unit_set = set(units)
    locks = {p.parent: p for p in sorted(root.rglob(LOCK_NAME)) if not _is_cache(p.relative_to(root))}
    problems.extend(f"{where(root, unit)}: unit has no {LOCK_NAME}" for unit in units if unit not in locks)
    problems.extend(
        f"{where(root, lock)}: lock file in a folder that is not a unit"
        for folder, lock in locks.items()
        if folder not in unit_set
    )
    reference: dict[tuple[str, str], tuple[Path, frozenset[str]]] = {}
    for unit in units:
        lock = locks.get(unit)
        if lock is None:
            continue
        providers = parse_lock(lock.read_text(encoding="utf-8"))
        if not providers:
            problems.append(f"{where(root, lock)}: lock has no provider")
        for source, (version, h1, zh_count) in providers.items():
            if not h1 or zh_count == 0:
                problems.append(
                    f"{where(root, lock)}: {source} has no linux_amd64 hashes "
                    "(generate with terraform providers lock -platform=linux_amd64)"
                )
                continue
            first = reference.setdefault((source, version), (lock, h1))
            if first[1] != h1:
                problems.append(
                    f"{where(root, lock)}: {source} {version} platform hashes differ from {where(root, first[0])} "
                    "(not generated for linux_amd64)"
                )
    return problems


def layout_violations(root: Path, expected: frozenset[str] = EXPECTED_UNITS) -> list[str]:
    """Every ``environments/<env>/<region>`` holds exactly the expected units (same tree in each environment)."""
    problems: list[str] = []
    env_dir = root / "environments"
    if not env_dir.is_dir():
        return ["environments/ is missing"]
    regions = sorted(
        p
        for env in env_dir.iterdir()
        if env.is_dir() and (env / "env.hcl").is_file()
        for p in env.iterdir()
        if p.is_dir() and (p / "region.hcl").is_file()
    )
    if not regions:
        problems.append("environments: no <env>/<region> folder with env.hcl and region.hcl")
    for region in regions:
        found = {p.parent.relative_to(region).as_posix() for p in region.rglob("terragrunt.hcl") if not _is_cache(p)}
        problems.extend(f"{where(root, region)}: missing unit {unit}" for unit in sorted(expected - found))
        problems.extend(f"{where(root, region)}: unexpected unit {unit}" for unit in sorted(found - expected))
    return problems


def _without_mocks(text: str) -> str:
    """Text without the ``mock_outputs = { ... }`` bodies (mocks may hold placeholder values)."""
    out: list[str] = []
    position = 0
    for match in re.finditer(r"mock_outputs\s*=\s*\{", text):
        if match.start() < position:
            continue
        end = _match_brace(text, match.end() - 1)
        out.append(text[position : match.start()])
        position = end + 1
    out.append(text[position:])
    return "".join(out)


def dependency_literal_violations(root: Path) -> list[str]:
    """Unit inputs never hold a hand-copied ARN or account id: they come from ``dependency`` outputs."""
    env_dir = root / "environments"
    if not env_dir.is_dir():
        return []
    files = sorted(
        p
        for p in env_dir.rglob("*.hcl")
        if p.name not in {"root.hcl", "env.hcl", "region.hcl", LOCK_NAME} and not _is_cache(p)
    )
    problems: list[str] = []
    for path in files:
        for line in _without_mocks(read(path)).splitlines():
            for label, pattern in LITERAL_IN_INPUT.items():
                problems.extend(
                    f"{where(root, path)}: {label} {m.group(0)!r} in {line.strip()[:60]!r}"
                    for m in pattern.finditer(line)
                )
    return problems


def module_dirs(root: Path) -> dict[str, list[Path]]:
    result: dict[str, list[Path]] = {}
    for tier in ("blocks", "components"):
        base = root / "modules" / tier
        result[tier] = sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    return result


def module_set_violations(
    root: Path,
    blocks_expected: frozenset[str] = EXPECTED_BLOCKS,
    components_expected: frozenset[str] = EXPECTED_COMPONENTS,
) -> list[str]:
    """The two tiers hold exactly the expected modules, each with its five standard files."""
    problems: list[str] = []
    dirs = module_dirs(root)
    for tier, expected in (("blocks", blocks_expected), ("components", components_expected)):
        found = {p.name for p in dirs[tier]}
        problems.extend(f"modules/{tier}: missing module {name}" for name in sorted(expected - found))
        problems.extend(f"modules/{tier}: unexpected module {name}" for name in sorted(found - expected))
        for folder in dirs[tier]:
            problems.extend(
                f"{where(root, folder)}: missing {name}" for name in MODULE_FILES if not (folder / name).is_file()
            )
    return problems


def version_pin_violations(root: Path) -> list[str]:
    """Every module pins Terraform ``~> 1.16`` and the AWS provider ``>= 6.37.0, < 7.0.0``."""
    problems = []
    for folder in (p for paths in module_dirs(root).values() for p in paths):
        versions = folder / "versions.tf"
        if not versions.is_file():
            continue
        text = read(versions)
        if not re.search(r'required_version\s*=\s*"~>\s*1\.16"', text):
            problems.append(f'{where(root, versions)}: required_version must be "~> 1.16"')
        if not re.search(r'source\s*=\s*"hashicorp/aws"\s*\n\s*version\s*=\s*">=\s*6\.37\.0,\s*<\s*7\.0\.0"', text):
            problems.append(f'{where(root, versions)}: the aws provider must be pinned to ">= 6.37.0, < 7.0.0"')
    return problems


def variable_violations(root: Path) -> list[str]:
    """Every variable has a type and a description; every one that is not a bool also has a validation."""
    problems = []
    for folder in (p for paths in module_dirs(root).values() for p in paths):
        path = folder / "variables.tf"
        if not path.is_file():
            continue
        for (name,), body in blocks(read(path), "variable", labels=1):
            variable_type = attribute(body, "type")
            if variable_type is None:
                problems.append(f"{where(root, path)}: variable {name} has no type")
            if attribute(body, "description") is None:
                problems.append(f"{where(root, path)}: variable {name} has no description")
            if variable_type != "bool" and not re.search(r"(?m)^\s*validation\s*\{", body):
                problems.append(f"{where(root, path)}: variable {name} has no validation")
    return problems


# ---------------------------------------------------------------------------
# Fixture tests (always on): clean tree passes, planted defects fail
# ---------------------------------------------------------------------------

REPO_FIXTURE = "demo-repository"

SIMPLE_CHECKS: dict[str, tuple[Check, str, int]] = {
    # check name: (check, planted fixture folder, number of planted defects)
    "role_boundary": (role_boundary_violations, "iam_boundary", 2),
    "managed_policies": (managed_policy_violations, "iam_attachments", 3),
    "role_name": (role_name_violations, "role_name", 3),
    "forbidden_types": (forbidden_type_violations, "forbidden_types", 15),
    "packaging": (packaging_violations, "packaging", 2),
    "prevent_destroy": (prevent_destroy_violations, "prevent_destroy", 1),
    "constants": (constant_violations, "sls_constants", 7),
    "environment_literals": (constant_violations, "env_literals", 2),
    "strict_test": (strict_test_violations, "strict_test", 2),
}


@pytest.mark.parametrize("name", sorted(SIMPLE_CHECKS))
def test_check_passes_on_clean_fixture(name: str, clean_tree: Path) -> None:
    check, _, _ = SIMPLE_CHECKS[name]
    assert check(clean_tree) == []


@pytest.mark.parametrize("name", sorted(SIMPLE_CHECKS))
def test_check_fails_on_planted_defect(name: str, planted: Path) -> None:
    check, folder, count = SIMPLE_CHECKS[name]
    problems = check(planted / folder)
    assert len(problems) == count, "\n".join(problems)


LAYOUT_EXPECTED = frozenset({"platform/security"})
MODULES_EXPECTED = frozenset({"demo"})

LAYOUT_CHECKS: dict[str, tuple[Check, str, int]] = {
    "units_have_a_lock": (lock_violations, "lock_missing", 1),
    "no_lock_outside_a_unit": (lock_violations, "lock_outside", 1),
    "lock_has_linux_amd64_hashes": (lock_violations, "lock_platform", 1),
    "locks_agree_on_platform": (lock_violations, "lock_mismatch", 1),
    "dependency_literals": (dependency_literal_violations, "dependency_literal", 3),
    "versions": (version_pin_violations, "module_versions", 2),
    "variables": (variable_violations, "variable_rules", 6),
}


@pytest.mark.parametrize("name", sorted(LAYOUT_CHECKS))
def test_layout_check_passes_on_clean_fixture(name: str, clean_tree: Path) -> None:
    check, _, _ = LAYOUT_CHECKS[name]
    assert check(clean_tree) == []


@pytest.mark.parametrize("name", sorted(LAYOUT_CHECKS))
def test_layout_check_fails_on_planted_defect(name: str, planted: Path) -> None:
    check, folder, count = LAYOUT_CHECKS[name]
    problems = check(planted / folder)
    assert len(problems) == count, "\n".join(problems)


def test_layout_passes_on_clean_fixture(clean_tree: Path) -> None:
    assert layout_violations(clean_tree, LAYOUT_EXPECTED) == []
    assert module_set_violations(clean_tree, MODULES_EXPECTED, frozenset()) == []


def test_layout_fails_on_planted_defect(planted: Path) -> None:
    problems = layout_violations(planted / "layout", LAYOUT_EXPECTED)
    assert sorted(problems) == [
        "environments/dev/us-east-2: unexpected unit services/calc-add",
        "environments/prod/us-east-2: missing unit platform/security",
    ], "\n".join(problems)


def test_module_set_fails_on_planted_defect(planted: Path) -> None:
    problems = module_set_violations(planted / "module_files", MODULES_EXPECTED, frozenset({"api"}))
    assert sorted(problems) == [
        "modules/blocks/demo: missing README.md",
        "modules/blocks/demo: missing outputs.tf",
        "modules/blocks/demo: missing variables.tf",
        "modules/blocks/demo: missing versions.tf",
        "modules/components: missing module api",
    ], "\n".join(problems)


def test_mock_outputs_may_hold_placeholders(clean_tree: Path) -> None:
    """The clean fixture keeps an ARN and an account id inside ``mock_outputs`` only."""
    text = (clean_tree / "environments/_envcommon/security.hcl").read_text(encoding="utf-8")
    assert "arn:aws" in text
    assert "arn:aws" not in _without_mocks(strip_comments(text))


def test_lock_parser_reads_hashes() -> None:
    lock = (
        'provider "registry.terraform.io/hashicorp/aws" {\n  version = "6.1.0"\n'
        '  hashes = [\n    "h1:abc=",\n    "zh:def",\n  ]\n}\n'
    )
    assert parse_lock(lock) == {"registry.terraform.io/hashicorp/aws": ("6.1.0", frozenset({"h1:abc="}), 1)}


def test_tags_pass_on_clean_fixture(clean_tree: Path) -> None:
    assert tag_violations(clean_tree, REPO_FIXTURE) == []


@pytest.mark.parametrize(
    ("folder", "expected"),
    [
        ("tags_missing", "has no app-name"),
        ("tags_repo", "repo-name is not the repository name"),
        ("tags_provider", "has no default_tags"),
    ],
)
def test_tags_fail_on_planted_defect(folder: str, expected: str, planted: Path) -> None:
    problems = tag_violations(planted / folder, REPO_FIXTURE)
    assert any(expected in p for p in problems), "\n".join(problems)


def test_tags_fail_on_incomplete_default_tags(planted: Path) -> None:
    problems = tag_violations(planted / "tags_provider", REPO_FIXTURE)
    assert any("#2 default_tags has no project-name" in p for p in problems), "\n".join(problems)


def test_tags_fail_on_module_provider(planted: Path) -> None:
    problems = tag_violations(planted / "tags_provider", REPO_FIXTURE)
    assert any("a module declares its own aws provider" in p for p in problems), "\n".join(problems)


def test_comments_are_ignored_by_every_check(clean_tree: Path) -> None:
    """The clean fixture names forbidden things inside comments only; no check may read them."""
    text = (clean_tree / "modules/blocks/demo/main.tf").read_text(encoding="utf-8")
    assert "aws_backup_vault" in text
    assert "aws_backup_vault" not in strip_comments(text)


def test_strings_keep_hash_and_slashes() -> None:
    assert strip_comments('a = "x # y // z" # tail') == 'a = "x # y // z" '


def test_nested_name_is_not_a_top_level_attribute() -> None:
    body = 'name = "a"\ninline_policy {\n  name = "b"\n}\n'
    assert attribute(body, "name") == '"a"'
    assert attribute('inline_policy {\n  name = "b"\n}\n', "name") is None


# ---------------------------------------------------------------------------
# Tree-level tests: the same checks on the real tree
# ---------------------------------------------------------------------------

TREE_CHECKS = {
    "2.2-forbidden-types": forbidden_type_violations,
    "2.2-packaging": packaging_violations,
    "2.2-prevent-destroy": prevent_destroy_violations,
    "2.3-role-boundary": role_boundary_violations,
    "2.3-managed-policies": managed_policy_violations,
    "2.3-role-name": role_name_violations,
    "2.3-constants": constant_violations,
    "2.3-strict-test": strict_test_violations,
    "2.3-locks": lock_violations,
    "2.3-dependency-literals": dependency_literal_violations,
    "2.3-module-set": module_set_violations,
    "2.3-versions": version_pin_violations,
    "2.3-variables": variable_violations,
    "2.3-layout": layout_violations,
}


@pytest.mark.parametrize("name", sorted(TREE_CHECKS))
def test_tree_is_clean(name: str, tree_root: Path) -> None:
    problems = TREE_CHECKS[name](tree_root)
    assert not problems, f"{len(problems)} violation(s):\n" + "\n".join(problems)


def test_tree_tags(tree_root: Path, repo_name: str) -> None:
    problems = tag_violations(tree_root, repo_name)
    assert not problems, f"{len(problems)} violation(s):\n" + "\n".join(problems)

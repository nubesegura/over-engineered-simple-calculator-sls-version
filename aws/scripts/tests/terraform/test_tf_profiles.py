"""Protection profile rules of the components (design 4.1, requirements 6.4 and 6.5).

Two groups of checks over the real ``aws/terraform/modules/components`` tree, each with planted variants made from
the real files by one edit:

* rules: the variables of the four components validate ``protection_profile`` against ``disposable``, ``strict`` and
  ``release``, enable every strict rule with ``!= "disposable"`` (never ``"strict"``), lift only the table deletion
  protection for ``release``, and the API component builds the 4XX alarm only outside ``disposable``;
* fixtures: each component test file holds the negative runs that the task requires (each strict rule broken, the
  release negatives, the disposable negatives). The runs themselves are executed by ``terraform test``.

Offline only; no Terraform binary is needed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_tf_controls import (  # type: ignore[import-not-found]
    attribute,
    blocks,
    read,
    strict_test_violations,
    top_level,
)

COMPONENTS = ("security", "data", "functions", "api")
PROFILES = ("disposable", "strict", "release")

# Variables whose validation is lifted outside the disposable profile (rule: variable, kind of rule).
STRICT_RULES: dict[str, tuple[str, ...]] = {
    "security": ("kms_deletion_window_days",),
    "data": ("point_in_time_recovery", "contributor_insights", "deletion_protection"),
    "functions": ("enable_xray", "log_retention_days", "cors_allow_origin"),
    "api": ("enable_xray", "log_retention_days", "cors_allow_origin"),
}
# The one rule that the release profile lifts.
RELEASE_LIFTED = {("data", "deletion_protection")}
DELETION_RELEASE = 'contains(["disposable", "release"], var.protection_profile)'
SET_CHECK = 'contains(["disposable", "strict", "release"], var.protection_profile)'


def components_dir(tree: Path) -> Path:
    return tree / "modules" / "components"


def variable_validations(text: str, name: str) -> list[str]:
    """Conditions of the validation blocks of one variable (empty when the variable is absent)."""
    for (var_name,), body in blocks(text, "variable", labels=1):
        if var_name == name:
            return [attribute(v, "condition") or "" for _, v in blocks(body, "validation", labels=0)]
    return []


def rule_conditions(text: str, name: str) -> list[str]:
    return [c for c in variable_validations(text, name) if "var.protection_profile" in c]


def profile_rule_violations(tree: Path) -> list[str]:
    """Validations of ``variables.tf`` and the 4XX alarm condition of the API component."""
    problems: list[str] = []
    for component in COMPONENTS:
        path = components_dir(tree) / component / "variables.tf"
        text = read(path)
        label = f"{component}/variables.tf"
        if SET_CHECK not in " ".join(variable_validations(text, "protection_profile")):
            problems.append(f"{label}: protection_profile is not validated against disposable, strict and release")
        for variable in STRICT_RULES[component]:
            conditions = rule_conditions(text, variable)
            if not conditions:
                problems.append(f"{label}: {variable} has no rule driven by protection_profile")
            for condition in conditions:
                if '"strict"' in condition:
                    problems.append(f'{label}: {variable} compares with "strict"')
                if '"disposable"' not in condition:
                    problems.append(f'{label}: {variable} rule does not test "disposable"')
                if '"release"' in condition and (component, variable) not in RELEASE_LIFTED:
                    problems.append(f'{label}: {variable} lifts a rule for "release"')
        if component == "data":
            conditions = rule_conditions(text, "deletion_protection")
            if not any(DELETION_RELEASE in c for c in conditions):
                problems.append(f"{label}: deletion_protection does not lift the strict rule for release only")
            if not any("!var.deletion_protection" in c and '"disposable"' in c for c in conditions):
                problems.append(f"{label}: deletion_protection is not refused in the disposable profile")
    problems.extend(api_rule_violations(tree))
    return problems


def api_rule_violations(tree: Path) -> list[str]:
    path = components_dir(tree) / "api"
    problems: list[str] = []
    variables = read(path / "variables.tf")
    if not any('"disposable"' in c and 'web_acl_arn == ""' in c for c in rule_conditions(variables, "web_acl_arn")):
        problems.append('api/variables.tf: web_acl_arn is not required empty in the "disposable" profile')
    if any("length(var.domain_name) > 0" in c for c in rule_conditions(variables, "domain_name")):
        problems.append("api/variables.tf: domain_name rule depends on the profile")
    if not any("length(var.domain_name) > 0" in c for c in variable_validations(variables, "domain_name")):
        problems.append("api/variables.tf: domain_name is not required in every profile")
    main = read(path / "main.tf")
    if not re.search(r'var\.protection_profile\s*==\s*"disposable"\s*\?\s*null\s*:\s*var\.client_error_alarm', main):
        problems.append('api/main.tf: the 4XX alarm is not built under every profile except "disposable"')
    return problems


# ---------------------------------------------------------------------------
# Fixture coverage: the negative runs of the component tests
# ---------------------------------------------------------------------------


def component_runs(tree: Path, component: str) -> list[tuple[str, str | None, tuple[str, ...]]]:
    """(profile, variable set to a value, expected failures) of every run of the component test file."""
    path = next((components_dir(tree) / component / "tests").glob("*.tftest.hcl"))
    runs = []
    base = re.search(r"(?ms)^variables\s*\{(.*?)^\}", read(path))
    base_profile = _profile(base.group(1)) if base else None
    for (_,), body in blocks(read(path), "run", labels=1):
        overrides = next((v for _, v in blocks(body, "variables", labels=0)), "")
        profile = _profile(overrides) or base_profile or ""
        failures = re.search(r"expect_failures\s*=\s*\[(.*?)\]", top_level(body), re.S)
        names = tuple(re.findall(r"var\.(\w+)", failures.group(1))) if failures else ()
        runs.append((profile, overrides, names))
    return runs


def _profile(text: str) -> str | None:
    match = re.search(r'protection_profile\s*=\s*"(\w+)"', text)
    return match.group(1) if match else None


def coverage_violations(tree: Path) -> list[str]:
    problems: list[str] = []
    for component in COMPONENTS:
        runs = component_runs(tree, component)
        failing = {(profile, name) for profile, _, names in runs for name in names}
        for variable in STRICT_RULES[component]:
            if ("strict", variable) not in failing:
                problems.append(f"{component}: no strict run in which {variable} fails")
            if (component, variable) not in RELEASE_LIFTED and ("release", variable) not in failing:
                problems.append(f"{component}: no release run in which {variable} fails")
        if not any(name == "protection_profile" for _, _, names in runs for name in names):
            problems.append(f"{component}: no run in which an unknown profile fails")
    data = {(p, n) for p, _, ns in component_runs(tree, "data") for n in ns}
    if ("disposable", "deletion_protection") not in data:
        problems.append("data: no disposable run in which deletion_protection on fails")
    api = {(p, n) for p, _, ns in component_runs(tree, "api") for n in ns}
    if ("disposable", "web_acl_arn") not in api:
        problems.append("api: no disposable run in which a web ACL fails")
    for variable in ("domain_name",):
        for profile in ("disposable", "strict"):
            if (profile, variable) not in api:
                problems.append(f"api: no {profile} run in which {variable} fails")
    if not any(
        p == "release" and not names and re.search(r"deletion_protection\s*=\s*false", o or "")
        for p, o, names in component_runs(tree, "data")
    ):
        problems.append("data: no release run that passes with deletion_protection off")
    if not any(
        p == "release" and not names and "web_acl_arn" in (o or "") for p, o, names in component_runs(tree, "api")
    ):
        problems.append("api: no release run that passes with a web ACL set")
    return problems


# ---------------------------------------------------------------------------
# Tests on the real tree
# ---------------------------------------------------------------------------


def test_profile_rules_hold_on_the_real_tree(tree_root: Path) -> None:
    assert profile_rule_violations(tree_root) == []


def test_profile_fixtures_cover_every_rule(tree_root: Path) -> None:
    assert coverage_violations(tree_root) == []


def test_no_module_compares_with_strict(tree_root: Path) -> None:
    assert strict_test_violations(tree_root) == []


def test_every_profile_is_exercised_by_each_component(tree_root: Path) -> None:
    for component in COMPONENTS:
        seen = {profile for profile, _, _ in component_runs(tree_root, component)}
        assert {"strict", "release"} <= seen, component


# ---------------------------------------------------------------------------
# Planted variants: one edit of the real files each
# ---------------------------------------------------------------------------


def copy_components(tree: Path, target: Path) -> Path:
    for component in COMPONENTS:
        src = components_dir(tree) / component
        dst = components_dir(target) / component
        (dst / "tests").mkdir(parents=True)
        for rel in ("variables.tf", "main.tf"):
            (dst / rel).write_text((src / rel).read_text(encoding="utf-8"), encoding="utf-8")
        for test in (src / "tests").glob("*.tftest.hcl"):
            (dst / "tests" / test.name).write_text(test.read_text(encoding="utf-8"), encoding="utf-8")
    return target


def edit(root: Path, component: str, name: str, old: str, new: str) -> None:
    path = components_dir(root) / component / name
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{component}/{name}: {old!r} not found"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


RULE_DEFECTS = {
    "set_without_release": (
        "data",
        "variables.tf",
        '["disposable", "strict", "release"]',
        '["disposable", "strict"]',
        "against",
    ),
    "strict_compare": (
        "functions",
        "variables.tf",
        'var.protection_profile == "disposable" || var.enable_xray',
        'var.protection_profile != "strict" || var.enable_xray',
        "compares with",
    ),
    "release_lifts_pitr": (
        "data",
        "variables.tf",
        'var.protection_profile == "disposable" || var.point_in_time_recovery',
        'contains(["disposable", "release"], var.protection_profile) || var.point_in_time_recovery',
        "lifts a rule",
    ),
    "release_not_lifted": (
        "data",
        "variables.tf",
        'contains(["disposable", "release"], var.protection_profile) || var.deletion_protection',
        'var.protection_profile == "disposable" || var.deletion_protection',
        "does not lift",
    ),
    "disposable_allows_protection": (
        "data",
        "variables.tf",
        'var.protection_profile != "disposable" || !var.deletion_protection',
        "true",
        "not refused",
    ),
    "web_acl_free": (
        "api",
        "variables.tf",
        'var.protection_profile != "disposable" || var.web_acl_arn == ""',
        "true",
        "web_acl_arn",
    ),
    "domain_by_profile": (
        "api",
        "variables.tf",
        "length(var.domain_name) > 0",
        'var.protection_profile == "disposable" || length(var.domain_name) > 0',
        "domain_name",
    ),
    "alarm_always": (
        "api",
        "main.tf",
        'var.protection_profile == "disposable" ? null : var.client_error_alarm',
        "var.client_error_alarm",
        "4XX alarm",
    ),
    "window_any": (
        "security",
        "variables.tf",
        'var.protection_profile == "disposable" || var.kms_deletion_window_days == 30',
        "true",
        "no rule driven",
    ),
}


@pytest.mark.parametrize("name", sorted(RULE_DEFECTS))
def test_planted_rule_defect_is_found(name: str, tree_root: Path, tmp_path: Path) -> None:
    component, file, old, new, expected = RULE_DEFECTS[name]
    root = copy_components(tree_root, tmp_path)
    edit(root, component, file, old, new)
    problems = profile_rule_violations(root)
    assert any(expected in p for p in problems), problems


def test_copy_without_edit_is_clean(tree_root: Path, tmp_path: Path) -> None:
    root = copy_components(tree_root, tmp_path)
    assert profile_rule_violations(root) == []
    assert coverage_violations(root) == []


def drop_run(root: Path, component: str, run_name: str) -> None:
    path = next((components_dir(root) / component / "tests").glob("*.tftest.hcl"))
    text = path.read_text(encoding="utf-8")
    match = re.search(rf'(?ms)^run "{run_name}" \{{.*?^\}}\n', text)
    assert match, run_name
    path.write_text(text.replace(match.group(0), "", 1), encoding="utf-8")


MISSING_RUNS = {
    "strict_pitr": ("data", "strict_requires_recovery", "no strict run in which point_in_time_recovery"),
    "strict_contributor": (
        "data",
        "strict_requires_contributor_insights",
        "no strict run in which contributor_insights",
    ),
    "release_pitr": ("data", "release_requires_recovery", "no release run in which point_in_time_recovery"),
    "release_contributor": (
        "data",
        "release_requires_contributor_insights",
        "no release run in which contributor_insights",
    ),
    "release_tracing_functions": ("functions", "release_requires_tracing", "no release run in which enable_xray"),
    "release_logs_api": ("api", "release_requires_90_days_of_logs", "no release run in which log_retention_days"),
    "release_cors_api": ("api", "release_rejects_wildcard_origin", "no release run in which cors_allow_origin"),
    "release_window": (
        "security",
        "release_requires_the_long_window",
        "no release run in which kms_deletion_window_days",
    ),
    "strict_window": ("security", "short_window_is_refused_outside_the_disposable_profile", "no strict run"),
    "disposable_protection": ("data", "disposable_refuses_deletion_protection", "no disposable run"),
    "disposable_web_acl": ("api", "disposable_has_no_web_acl", "no disposable run in which a web ACL"),
    "domain_strict": ("api", "domain_name_is_required_when_strict", "no strict run in which domain_name"),
    "release_passes_data": (
        "data",
        "release_lifts_deletion_protection_only",
        "no release run that passes with deletion_protection off",
    ),
    "release_web_acl": (
        "api",
        "release_accepts_a_web_acl_and_keeps_the_4xx_alarm",
        "no release run that passes with a web ACL",
    ),
    "unknown_profile": ("functions", "unknown_profile_is_refused", "unknown profile"),
}


@pytest.mark.parametrize("name", sorted(MISSING_RUNS))
def test_missing_negative_run_is_found(name: str, tree_root: Path, tmp_path: Path) -> None:
    component, run_name, expected = MISSING_RUNS[name]
    root = copy_components(tree_root, tmp_path)
    drop_run(root, component, run_name)
    problems = coverage_violations(root)
    assert any(expected in p for p in problems), problems

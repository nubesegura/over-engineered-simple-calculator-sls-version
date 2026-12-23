"""The block source pins: the check of the CI step run against a throwaway tag repository."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import block_pins

REPO = Path(__file__).resolve().parents[3]
BLOCK_URL = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/sqs-queue"

PINNED = f'module "a" {{\n  source = "{BLOCK_URL}?ref=v9.9.9"\n}}\n'
# `source` as an event field, in the forms the messaging component uses: not a module source.
PINNED += """variable "event" {
  type = object({ source = string, detail_type = string })
}
locals {
  event = { source = "calculator.core", detail_type = "CalculationPerformed" }
  same  = local.pattern == { source = ["calculator.core"], detail-type = ["CalculationPerformed"] }
  pattern = {
    source = [var.event.source]
  }
}
"""
BAD_SOURCES = {
    "indexed-list": 'module "b" {\n  source = ["./mod"][0]\n}\n',
    "branch-ref": f'module "b" {{\n  source = "{BLOCK_URL}?ref=main"\n}}\n',
    "local-path": 'module "b" {\n  source = "../../blocks/sqs-queue"\n}\n',
    "one-line-block": 'module "b" { source = "git::https://example.com/evil.git//x?ref=main" }\n',
    "quote-in-comment": 'module "b" {\n  source = var.s # "hashicorp/aws"\n}\n',
    "comment-before-equals": 'module "b" {\n  source /* x */ = "../x"\n}\n',
    "event-field-in-comment": 'module "b" {\n  source = "../x" # , detail_type = "y"\n}\n',
    # A match that starts in a comment must not swallow the real source lines that follow it.
    "comment-swallows-sources": (
        f'module "b" {{\n  source = "{BLOCK_URL}?ref=v9.9.9" # source /*\n}}\n'
        f'module "c" {{\n  source = "{BLOCK_URL}?ref=main"\n}} # */ =\n'
    ),
    # The line starts inside a block comment: the pinned text is hidden and `./y` is what Terraform loads.
    "pinned-text-in-block-comment": (
        f'module "b" {{\n  /*\n  source = "{BLOCK_URL}?ref=v9.9.9" # */ source = "./y"\n}}\n'
    ),
    # U+2028 does not end a line in HCL: it must not make the check read a line inside a comment.
    "unicode-line-separator": (
        f'module "b" {{\n  source = "{BLOCK_URL}?ref=v9.9.9" # \u2028\u2028\u2028'
        f'source = "{BLOCK_URL}?ref=v9.9.9"\n}}\n'
        'module "c" {\n  source = "./y"\n}\n'
    ),
}


@pytest.mark.parametrize("case", ["pinned", "moved-tag", "tf-json", "no-blocks", *BAD_SOURCES])
def test_block_source_pins(tmp_path: Path, case: str) -> None:
    remote = tmp_path / "remote"
    git = ["git", "-C", str(remote), "-c", "user.name=t", "-c", "user.email=none"]
    remote.mkdir()
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "a"], ["tag", "-a", "-m", "v", "v9.9.9"]):
        subprocess.run([*git, *args], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    if case == "moved-tag":
        for args in (["commit", "-q", "--allow-empty", "-m", "b"], ["tag", "-f", "-a", "-m", "v", "v9.9.9"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
    component = tmp_path / "aws/terraform/modules/components/demo"
    component.mkdir(parents=True)
    (component / "main.tf").write_text("" if case == "no-blocks" else PINNED, encoding="utf-8")
    if case in BAD_SOURCES:
        (component / "bad.tf").write_text(BAD_SOURCES[case], encoding="utf-8")
    if case == "tf-json":
        (component / "bad.tf.json").write_text("{}", encoding="utf-8")
    (tmp_path / "aws/terraform/block-pins.txt").write_text(f"v9.9.9 {sha}\n", encoding="utf-8")
    assert block_pins.main(tmp_path, str(remote)) == (0 if case == "pinned" else 1)


def test_repository_sources_are_blocks_at_a_recorded_release() -> None:
    """Offline half of the check on the real tree; the tag commit is compared by the CI step."""
    tree = REPO / "aws" / "terraform"
    refs, problems = block_pins.scan(tree)
    assert problems == []
    recorded = {line.split()[0] for line in (tree / "block-pins.txt").read_text(encoding="utf-8").splitlines() if line}
    assert refs <= recorded

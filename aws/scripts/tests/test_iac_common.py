"""Redaction of free text that comes from AWS or other tools."""

from __future__ import annotations

import pytest

from iac_common import redact


@pytest.mark.parametrize(
    "text",
    [
        "arn:aws:iam::123456789012:role/fake-role",
        "arn:aws-cn:s3:::fake-bucket/fake/key",
        "arn:aws-us-gov:sns:us-gov-west-1:1:fake",
        "s3://fake-bucket/fake/key.yaml",
        "https://fake-bucket.s3.us-east-2.amazonaws.com/fake/key.yaml",
        "https://fake-bucket.s3.amazonaws.com/fake/key.yaml",
        "https://s3.us-east-2.amazonaws.com/fake-bucket/fake/key.yaml",
        "https://s3-us-west-2.amazonaws.com/fake-bucket/fake/key.yaml",
    ],
)
def test_sensitive_patterns_are_masked(text: str) -> None:
    result = redact(f"failed on {text} please retry")
    assert "fake" not in result
    assert "arn:aws" not in result
    assert "amazonaws" not in result
    assert result.startswith("failed on ***")
    assert result.endswith("please retry")


def test_known_values_and_account_ids_are_masked() -> None:
    assert redact("bucket fake-artifacts and 123456789012", ("fake-artifacts", "")) == "bucket *** and ************"


def test_normal_text_is_kept() -> None:
    text = "Template format error: Unresolved resource dependencies [Table] at https://example.com/docs"
    assert redact(text) == text

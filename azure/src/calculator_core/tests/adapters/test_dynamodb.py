"""DynamoDB adapter against botocore Stubber: checks the exact request without touching AWS.

Verifying against a real table (key schema, GSI ordering) belongs to integration tests
with DynamoDB Local or moto, which are not part of this unit suite.
"""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import boto3
import pytest
from botocore.stub import Stubber

from calculator_core.adapters.outbound.persistence.dynamodb_repository import (
    HISTORY_INDEX,
    DynamoDbCalculationRepository,
    _decode_cursor,
    _encode_cursor,
    _to_item,
)
from calculator_core.application.errors import InfrastructureError, InvalidQueryError
from calculator_core.domain.calculation import Calculation
from calculator_core.domain.operation import Operation
from tests.fakes import FIXED_ID, FIXED_NOW

TABLE = "oecalc-test-history"
CALC = Calculation(
    id=FIXED_ID,
    operation=Operation.DIV,
    operand_a=Decimal("10"),
    operand_b=Decimal("0.3"),
    result=Decimal("33.33333333333333333333333333"),
    occurred_at=FIXED_NOW,
    correlation_id="corr-1",
)


def _client() -> Any:
    return boto3.client(
        "dynamodb", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x"
    )


def _calc(n: int) -> Calculation:
    return Calculation(
        id=UUID(int=n),
        operation=Operation.ADD,
        operand_a=Decimal("1"),
        operand_b=Decimal("2"),
        result=Decimal("3"),
        occurred_at=FIXED_NOW,
    )


def _query_params(limit: int, **extra: Any) -> dict[str, Any]:
    return {
        "TableName": TABLE,
        "IndexName": HISTORY_INDEX,
        "KeyConditionExpression": "record_type = :record_type",
        "ExpressionAttributeValues": {":record_type": {"S": "calculation"}},
        "ScanIndexForward": False,
        "Limit": limit,
        **extra,
    }


def test_save_is_a_conditional_put_with_the_item_layout() -> None:
    client = _client()
    with Stubber(client) as stub:
        stub.add_response(
            "put_item",
            {},
            {
                "TableName": TABLE,
                "Item": _to_item(CALC),
                "ConditionExpression": "attribute_not_exists(id)",
            },
        )
        assert DynamoDbCalculationRepository(TABLE, client).save(CALC) is True
        stub.assert_no_pending_responses()

    item = _to_item(CALC)
    assert item["id"] == {"S": str(FIXED_ID)}
    assert item["occurred_at_id"] == {"S": f"2026-01-01T12:00:00.000000Z#{FIXED_ID}"}
    # Stored as a string: more than DynamoDB's 38 significant digits survive intact.
    assert item["result"] == {"S": "33.33333333333333333333333333"}


def test_duplicate_message_is_ignored() -> None:
    client = _client()
    with Stubber(client) as stub:
        stub.add_client_error("put_item", "ConditionalCheckFailedException")
        assert DynamoDbCalculationRepository(TABLE, client).save(CALC) is False


def test_save_failure_becomes_infrastructure_error() -> None:
    client = _client()
    with Stubber(client) as stub:
        stub.add_client_error("put_item", "ProvisionedThroughputExceededException")
        with pytest.raises(InfrastructureError):
            DynamoDbCalculationRepository(TABLE, client).save(CALC)


def test_list_recent_queries_the_index_and_builds_next_cursor() -> None:
    client = _client()
    rows = [_to_item(_calc(n)) for n in (3, 2, 1)]
    with Stubber(client) as stub:
        stub.add_response("query", {"Items": rows}, _query_params(limit=3))
        page = DynamoDbCalculationRepository(TABLE, client).list_recent(limit=2, cursor=None)

    assert [c.id for c in page.items] == [UUID(int=3), UUID(int=2)]
    assert page.items[0] == _calc(3)
    assert page.next_cursor is not None
    assert _decode_cursor(page.next_cursor) == (FIXED_NOW, UUID(int=2))


def test_cursor_becomes_exclusive_start_key() -> None:
    client = _client()
    last = _calc(2)
    start_key = {k: _to_item(last)[k] for k in ("id", "record_type", "occurred_at_id")}
    with Stubber(client) as stub:
        stub.add_response(
            "query",
            {"Items": [_to_item(_calc(1))]},
            _query_params(limit=3, ExclusiveStartKey=start_key),
        )
        page = DynamoDbCalculationRepository(TABLE, client).list_recent(
            limit=2, cursor=_encode_cursor(last)
        )

    assert [c.id for c in page.items] == [UUID(int=1)]
    assert page.next_cursor is None


def test_query_failure_becomes_infrastructure_error() -> None:
    client = _client()
    with Stubber(client) as stub:
        stub.add_client_error("query", "InternalServerError")
        with pytest.raises(InfrastructureError):
            DynamoDbCalculationRepository(TABLE, client).list_recent(limit=5, cursor=None)


def test_sort_key_is_utc_and_fixed_width() -> None:
    later_in_other_zone = datetime(2026, 1, 1, 8, 0, 1, tzinfo=UTC).astimezone()
    early = _to_item(_calc(1))["occurred_at_id"]["S"]
    late = _to_item(replace(_calc(1), occurred_at=later_in_other_zone))["occurred_at_id"]["S"]

    assert late.startswith("2026-01-01T08:00:01.000000Z#")
    assert len(early) == len(late)


def test_cursor_round_trip_and_invalid_cursor() -> None:
    assert _decode_cursor(_encode_cursor(CALC)) == (FIXED_NOW, FIXED_ID)
    with pytest.raises(InvalidQueryError):
        _decode_cursor("definitely-not-base64-json")

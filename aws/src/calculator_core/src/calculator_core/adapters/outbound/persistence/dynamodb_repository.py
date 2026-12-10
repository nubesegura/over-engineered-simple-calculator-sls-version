"""`CalculationRepository` backed by the DynamoDB history table (`modules/dynamodb-table`).

Item layout (low-level client, every attribute typed explicitly):
- `id` (S): table hash key. `save` is a conditional put on it, so it is idempotent
  (SQS delivers at least once).
- `record_type` (S, always "calculation") + `occurred_at_id` (S, "<UTC timestamp>#<id>"):
  hash and range key of the `by-occurred-at` GSI that serves the newest-first history.
  The fixed-width UTC timestamp makes the lexicographic order chronological, and the
  `id` suffix breaks ties exactly like `ORDER BY occurred_at DESC, id DESC`.
- Operands and result are stored as strings: DynamoDB numbers hold at most 38
  significant digits, while the domain only bounds the magnitude of the operands.

Table, attribute and index names must match `environments/common/data.hcl`.
"""

import base64
import binascii
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from calculator_core.application.errors import InfrastructureError, InvalidQueryError
from calculator_core.application.ports.outbound import HistoryPage
from calculator_core.domain.calculation import Calculation
from calculator_core.domain.operation import Operation

HISTORY_INDEX = "by-occurred-at"
RECORD_TYPE = "calculation"


class DynamoDbCalculationRepository:
    def __init__(self, table_name: str, client: Any | None = None) -> None:
        self.table_name = table_name
        self.client = client or boto3.client("dynamodb")

    def save(self, calculation: Calculation) -> bool:
        try:
            self.client.put_item(
                TableName=self.table_name,
                Item=_to_item(calculation),
                ConditionExpression="attribute_not_exists(id)",
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False  # Already recorded: the same message was delivered again.
            raise InfrastructureError("Error saving calculation", error) from error
        except BotoCoreError as error:
            raise InfrastructureError("Error saving calculation", error) from error
        return True

    def list_recent(self, limit: int, cursor: str | None) -> HistoryPage:
        request: dict[str, Any] = {
            "TableName": self.table_name,
            "IndexName": HISTORY_INDEX,
            "KeyConditionExpression": "record_type = :record_type",
            "ExpressionAttributeValues": {":record_type": {"S": RECORD_TYPE}},
            "ScanIndexForward": False,
            # One extra item tells whether a next page exists.
            "Limit": limit + 1,
        }
        if cursor:
            request["ExclusiveStartKey"] = _key(*_decode_cursor(cursor))

        try:
            rows: list[dict[str, Any]] = self.client.query(**request)["Items"]
        except (BotoCoreError, ClientError) as error:
            raise InfrastructureError("Error listing calculations", error) from error

        items = [_to_calculation(row) for row in rows[:limit]]
        next_cursor = _encode_cursor(items[-1]) if len(rows) > limit else None
        return HistoryPage(items=items, next_cursor=next_cursor)


def _sort_key(occurred_at: datetime, calculation_id: UUID) -> str:
    timestamp = occurred_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return f"{timestamp}#{calculation_id}"


def _key(occurred_at: datetime, calculation_id: UUID) -> dict[str, dict[str, str]]:
    """Full key of an index entry (table key + GSI key), as `ExclusiveStartKey` requires."""
    return {
        "id": {"S": str(calculation_id)},
        "record_type": {"S": RECORD_TYPE},
        "occurred_at_id": {"S": _sort_key(occurred_at, calculation_id)},
    }


def _to_item(calculation: Calculation) -> dict[str, dict[str, str]]:
    item = {
        **_key(calculation.occurred_at, calculation.id),
        "operation": {"S": calculation.operation.value},
        "operand_a": {"S": str(calculation.operand_a)},
        "operand_b": {"S": str(calculation.operand_b)},
        "result": {"S": str(calculation.result)},
        "occurred_at": {"S": calculation.occurred_at.isoformat()},
    }
    if calculation.correlation_id is not None:
        item["correlation_id"] = {"S": calculation.correlation_id}
    return item


def _to_calculation(item: dict[str, Any]) -> Calculation:
    correlation_id = item.get("correlation_id")
    return Calculation(
        id=UUID(item["id"]["S"]),
        operation=Operation(item["operation"]["S"]),
        operand_a=Decimal(item["operand_a"]["S"]),
        operand_b=Decimal(item["operand_b"]["S"]),
        result=Decimal(item["result"]["S"]),
        occurred_at=datetime.fromisoformat(item["occurred_at"]["S"]),
        correlation_id=correlation_id["S"] if correlation_id else None,
    )


def _encode_cursor(last: Calculation) -> str:
    payload = json.dumps({"t": last.occurred_at.isoformat(), "id": str(last.id)})
    return base64.urlsafe_b64encode(payload.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(payload["t"]), UUID(payload["id"])
    except (ValueError, KeyError, TypeError, binascii.Error) as error:
        raise InvalidQueryError("Invalid cursor.") from error

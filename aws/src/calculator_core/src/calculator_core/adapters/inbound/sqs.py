"""Inbound adapter for SQS (event source mapping with ReportBatchItemFailures).

Each message is processed independently: the failed ones are returned in
`batchItemFailures` so SQS retries them and, after `maxReceiveCount`, moves them to
the DLQ. No SNS notification is sent here: the DLQ alarm covers that case.
"""

import json
import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from calculator_core.adapters.serialization import truncate_for_log
from calculator_core.application.ports.inbound import RecordCalculationCommand
from calculator_core.application.use_cases.record_calculation import RecordCalculation
from calculator_core.domain.errors import InvalidInputError
from calculator_core.domain.operation import Operation

logger = logging.getLogger(__name__)

CorrelationIdSetter = Callable[[str | None], None]


class MessageValidationError(InvalidInputError):
    """The message does not match the CalculationPerformed schema."""

    code = "INVALID_MESSAGE"


def _ignore_correlation_id(_: str | None) -> None:
    return None


class HistoryWriterSqsAdapter:
    def __init__(
        self,
        use_case: RecordCalculation,
        set_correlation_id: CorrelationIdSetter | None = None,
    ) -> None:
        """`set_correlation_id` adds the message's correlation id to the log context
        (e.g. Powertools `Logger.set_correlation_id`), so a request can be followed from
        the API to the history table. The core stays free of logging libraries.
        """
        self._use_case = use_case
        self._set_correlation_id = set_correlation_id or _ignore_correlation_id

    def handle(self, event: Mapping[str, Any]) -> dict[str, list[dict[str, str]]]:
        failures: list[dict[str, str]] = []
        try:
            for record in event.get("Records", []):
                message_id = record["messageId"]
                self._set_correlation_id(None)
                logger.info(
                    "Processing message %s: body=%r", message_id, truncate_for_log(record["body"])
                )
                try:
                    command = _to_command(record["body"])
                    self._set_correlation_id(command.correlation_id)
                    stored = self._use_case.execute(command)
                    logger.info(
                        "Message %s outcome=%s calculation_id=%s",
                        message_id,
                        "stored" if stored else "duplicate",
                        command.calculation_id,
                    )
                except Exception as error:
                    logger.exception("Message %s outcome=failed error=%r", message_id, error)
                    failures.append({"itemIdentifier": message_id})
        finally:
            # Warm starts reuse the logger: don't leak the last id into the next invocation.
            self._set_correlation_id(None)
        return {"batchItemFailures": failures}


def _to_command(raw_body: str) -> RecordCalculationCommand:
    try:
        body = json.loads(raw_body)
        # Messages arrive wrapped in the EventBridge envelope; the payload is in "detail".
        detail = body.get("detail", body)
        return RecordCalculationCommand(
            calculation_id=UUID(detail["calculation_id"]),
            operation=Operation(detail["operation"]),
            operand_a=Decimal(detail["operand_a"]),
            operand_b=Decimal(detail["operand_b"]),
            result=Decimal(detail["result"]),
            occurred_at=datetime.fromisoformat(detail["occurred_at"]),
            correlation_id=detail.get("correlation_id"),
        )
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError) as error:
        raise MessageValidationError(f"Invalid CalculationPerformed message: {error!r}") from error

import json
import logging
from decimal import Decimal
from typing import Any

import pytest

from calculator_core.adapters.inbound.sqs import HistoryWriterSqsAdapter
from calculator_core.adapters.outbound.events.eventbridge_publisher import to_detail
from calculator_core.adapters.outbound.persistence.in_memory_repository import (
    InMemoryCalculationRepository,
)
from calculator_core.application.errors import InfrastructureError
from calculator_core.application.use_cases.record_calculation import RecordCalculation
from calculator_core.domain.calculation import Calculation
from calculator_core.domain.events import CalculationPerformed
from tests.fakes import FIXED_ID, FIXED_NOW


def _eventbridge_envelope(detail: dict[str, Any]) -> str:
    return json.dumps(
        {"source": "calculator.core", "detail-type": "CalculationPerformed", "detail": detail}
    )


def _valid_detail() -> dict[str, Any]:
    # Built with the same serializer the publisher uses: producer/consumer contract.
    event = CalculationPerformed(
        calculation_id=FIXED_ID,
        operation="div",
        operand_a=Decimal("10"),
        operand_b=Decimal("4"),
        result=Decimal("2.5"),
        occurred_at=FIXED_NOW,
        correlation_id="corr-1",
    )
    return to_detail(event)


def test_valid_and_poison_messages_are_processed_independently() -> None:
    repo = InMemoryCalculationRepository()
    adapter = HistoryWriterSqsAdapter(RecordCalculation(repo))
    event = {
        "Records": [
            {"messageId": "ok", "body": _eventbridge_envelope(_valid_detail())},
            {"messageId": "bad-json", "body": "{"},
            {
                "messageId": "bad-op",
                "body": _eventbridge_envelope({**_valid_detail(), "operation": "pow"}),
            },
            {
                "messageId": "missing",
                "body": _eventbridge_envelope({"calculation_id": str(FIXED_ID)}),
            },
        ]
    }

    response = adapter.handle(event)

    assert response == {
        "batchItemFailures": [
            {"itemIdentifier": "bad-json"},
            {"itemIdentifier": "bad-op"},
            {"itemIdentifier": "missing"},
        ]
    }
    saved = repo.calculations[str(FIXED_ID)]
    assert saved.result == Decimal("2.5")
    assert saved.occurred_at == FIXED_NOW
    assert saved.correlation_id == "corr-1"


def test_infrastructure_failure_marks_message_for_retry() -> None:
    class DownRepository(InMemoryCalculationRepository):
        def save(self, calculation: Calculation) -> bool:
            raise InfrastructureError("db down")

    adapter = HistoryWriterSqsAdapter(RecordCalculation(DownRepository()))
    event = {"Records": [{"messageId": "m1", "body": _eventbridge_envelope(_valid_detail())}]}

    assert adapter.handle(event) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}


def test_each_message_correlation_id_reaches_the_log_context() -> None:
    seen: list[str | None] = []
    use_case = RecordCalculation(InMemoryCalculationRepository())
    adapter = HistoryWriterSqsAdapter(use_case, set_correlation_id=seen.append)
    event = {
        "Records": [
            {"messageId": "ok", "body": _eventbridge_envelope(_valid_detail())},
            {"messageId": "bad-json", "body": "{"},
        ]
    }

    adapter.handle(event)

    # Reset before each message (a poison message must not inherit the previous id)
    # and after the batch (warm starts reuse the logger).
    assert seen == [None, "corr-1", None, None]


def _messages(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    return [(r.levelno, r.getMessage()) for r in caplog.records]


def test_stored_and_duplicate_records_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="calculator_core")
    adapter = HistoryWriterSqsAdapter(RecordCalculation(InMemoryCalculationRepository()))
    body = _eventbridge_envelope(_valid_detail())

    adapter.handle({"Records": [{"messageId": "m1", "body": body}]})
    adapter.handle({"Records": [{"messageId": "m2", "body": body}]})

    assert _messages(caplog) == [
        (logging.INFO, f"Processing message m1: body={body!r}"),
        (logging.INFO, f"Message m1 outcome=stored calculation_id={FIXED_ID}"),
        (logging.INFO, f"Processing message m2: body={body!r}"),
        (logging.INFO, f"Message m2 outcome=duplicate calculation_id={FIXED_ID}"),
    ]


def test_failed_records_are_logged_with_the_error_and_stack_trace(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="calculator_core")
    adapter = HistoryWriterSqsAdapter(RecordCalculation(InMemoryCalculationRepository()))

    response = adapter.handle({"Records": [{"messageId": "bad", "body": "{"}]})

    assert response == {"batchItemFailures": [{"itemIdentifier": "bad"}]}
    failed = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(failed) == 1
    assert failed[0].getMessage().startswith("Message bad outcome=failed error=")
    assert failed[0].exc_info is not None


def test_long_record_bodies_are_truncated_in_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="calculator_core")
    adapter = HistoryWriterSqsAdapter(RecordCalculation(InMemoryCalculationRepository()))

    adapter.handle({"Records": [{"messageId": "big", "body": "x" * 5000}]})

    processing = caplog.records[0].getMessage()
    assert processing.endswith("...(truncated)'")
    assert len(processing) < 2100

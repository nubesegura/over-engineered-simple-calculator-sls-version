"""Inbound ports: the (already typed) data each use case is invoked with.

Inbound adapters (API Gateway, SQS) are responsible for converting the raw event
payload into these objects; use cases never see JSON.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from calculator_core.domain.operation import Operation


@dataclass(frozen=True)
class PerformCalculationCommand:
    operation: Operation
    operand_a: Decimal
    operand_b: Decimal
    correlation_id: str | None = None


@dataclass(frozen=True)
class RecordCalculationCommand:
    calculation_id: UUID
    operation: Operation
    operand_a: Decimal
    operand_b: Decimal
    result: Decimal
    occurred_at: datetime
    correlation_id: str | None = None


@dataclass(frozen=True)
class ListHistoryQuery:
    limit: int = 20
    cursor: str | None = None

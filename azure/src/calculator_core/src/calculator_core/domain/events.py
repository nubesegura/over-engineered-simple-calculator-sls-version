from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True, kw_only=True)
class DomainEvent:
    """Domain event. It knows nothing about EventBridge or how it is serialized."""

    schema_version: str = "1.0"


@dataclass(frozen=True, kw_only=True)
class CalculationPerformed(DomainEvent):
    calculation_id: UUID
    operation: str
    operand_a: Decimal
    operand_b: Decimal
    result: Decimal
    occurred_at: datetime
    correlation_id: str | None = None

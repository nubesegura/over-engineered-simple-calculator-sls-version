"""Outbound ports: what the use cases NEED from the outside world.

They are interfaces (`typing.Protocol`), not implementations, so their methods have no
body: the docstring describes the contract and each adapter in `adapters/outbound`
implements it for a concrete technology (EventBridge, DynamoDB, SNS, in-memory...).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from calculator_core.domain.calculation import Calculation
from calculator_core.domain.events import DomainEvent


@dataclass(frozen=True)
class HistoryPage:
    items: list[Calculation]
    next_cursor: str | None


@dataclass(frozen=True)
class InternalErrorReport:
    service: str
    environment: str
    error_type: str
    error_message: str
    correlation_id: str | None


class EventPublisher(Protocol):
    def publish(self, event: DomainEvent) -> None:
        """Publish a domain event.

        Must raise `InfrastructureError` if the event was not published.
        """


class CalculationRepository(Protocol):
    def save(self, calculation: Calculation) -> bool:
        """Persist a calculation. Idempotent by `calculation.id` (SQS delivers at least once).

        Returns True if it was stored, False if it was already recorded (duplicate delivery).
        """

    def list_recent(self, limit: int, cursor: str | None) -> HistoryPage:
        """Return the most recent calculations first.

        `cursor` is opaque to the use case: only the adapter knows how to read it.
        Raises `InvalidQueryError` if the cursor is not valid.
        """


class ErrorNotifier(Protocol):
    def notify(self, error: InternalErrorReport) -> None:
        """Notify an internal error. Must NEVER raise."""


class Clock(Protocol):
    def now(self) -> datetime:
        """Current date and time in UTC."""


class IdGenerator(Protocol):
    def new_id(self) -> UUID:
        """New unique identifier."""

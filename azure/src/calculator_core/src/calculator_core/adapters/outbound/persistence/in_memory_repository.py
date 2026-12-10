from calculator_core.application.errors import InvalidQueryError
from calculator_core.application.ports.outbound import HistoryPage
from calculator_core.domain.calculation import Calculation


class InMemoryCalculationRepository:
    """For local development and tests. The cursor is simply an offset."""

    def __init__(self) -> None:
        self.calculations: dict[str, Calculation] = {}

    def save(self, calculation: Calculation) -> bool:
        # Idempotent by id, like the conditional put of the DynamoDB adapter.
        if str(calculation.id) in self.calculations:
            return False
        self.calculations[str(calculation.id)] = calculation
        return True

    def list_recent(self, limit: int, cursor: str | None) -> HistoryPage:
        ordered = sorted(
            self.calculations.values(), key=lambda c: (c.occurred_at, str(c.id)), reverse=True
        )
        try:
            start = int(cursor) if cursor else 0
        except ValueError as error:
            raise InvalidQueryError("Invalid cursor.") from error

        end = start + limit
        next_cursor = str(end) if end < len(ordered) else None
        return HistoryPage(items=ordered[start:end], next_cursor=next_cursor)

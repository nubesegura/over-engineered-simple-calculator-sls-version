"""Domain and use cases: no AWS, no network, only in-memory fakes."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import UUID

import pytest

from calculator_core.adapters.outbound.events.in_memory_publisher import InMemoryEventPublisher
from calculator_core.adapters.outbound.persistence.in_memory_repository import (
    InMemoryCalculationRepository,
)
from calculator_core.application.errors import InfrastructureError, InvalidQueryError
from calculator_core.application.ports.inbound import (
    ListHistoryQuery,
    PerformCalculationCommand,
    RecordCalculationCommand,
)
from calculator_core.application.use_cases.list_history import ListHistory
from calculator_core.application.use_cases.perform_calculation import PerformCalculation
from calculator_core.application.use_cases.record_calculation import RecordCalculation
from calculator_core.domain.calculation import Calculation
from calculator_core.domain.errors import (
    AuthenticationError,
    DivisionByZeroError,
    InvalidInputError,
    InvalidOperandError,
    ResultOutOfRangeError,
)
from calculator_core.domain.events import CalculationPerformed
from calculator_core.domain.operation import Operation
from tests.fakes import FIXED_ID, FIXED_NOW, FailingPublisher, FixedClock, FixedIdGenerator

# --- Domain ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operation", "a", "b", "expected"),
    [
        (Operation.ADD, "5", "3", "8"),
        (Operation.SUB, "5", "3", "2"),
        (Operation.MUL, "5", "3", "15"),
        (Operation.DIV, "6", "3", "2"),
        (Operation.ADD, "0.1", "0.2", "0.3"),  # Decimal: no floating-point errors
        (Operation.SUB, "-1", "-1", "0"),
    ],
)
def test_operation_strategy(operation: Operation, a: str, b: str, expected: str) -> None:
    assert operation.calculate(Decimal(a), Decimal(b)) == Decimal(expected)


@pytest.mark.parametrize("zero", ["0", "-0", "0.000"])
def test_division_by_zero_is_a_domain_error(zero: str) -> None:
    with pytest.raises(DivisionByZeroError) as error:
        Operation.DIV.calculate(Decimal("5"), Decimal(zero))
    assert error.value.code == "DIVISION_BY_ZERO"


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1e16", "-1e16"])
def test_invalid_operands_are_rejected(bad: str) -> None:
    with pytest.raises(InvalidOperandError):
        Operation.ADD.calculate(Decimal(bad), Decimal("1"))


@pytest.mark.parametrize("too_precise", ["1e-16", "1e-5000000", "0E-30", "1.0000000000000000"])
def test_operands_with_too_many_decimal_places_are_rejected(too_precise: str) -> None:
    with pytest.raises(InvalidOperandError, match="decimal places"):
        Operation.ADD.calculate(Decimal(too_precise), Decimal("1"))


def test_operand_limits_keep_results_small() -> None:
    smallest = Decimal("0.000000000000001")
    largest = Decimal("1e15")

    assert Operation.DIV.calculate(largest, smallest) == Decimal("1e30")
    assert Operation.DIV.calculate(smallest, largest) == Decimal("1e-30")


def test_arithmetic_overflow_is_a_domain_error() -> None:
    with localcontext(Emax=10), pytest.raises(ResultOutOfRangeError) as error:
        Operation.MUL.calculate(Decimal("1e6"), Decimal("1e6"))
    assert error.value.code == "RESULT_OUT_OF_RANGE"


# --- PerformCalculation ----------------------------------------------------------------


def test_perform_calculation_returns_calculation_and_publishes_event() -> None:
    publisher = InMemoryEventPublisher()
    use_case = PerformCalculation(publisher, FixedClock(), FixedIdGenerator())

    calculation = use_case.execute(
        PerformCalculationCommand(Operation.ADD, Decimal("10"), Decimal("5"), "corr-1")
    )

    assert calculation.id == FIXED_ID
    assert calculation.result == Decimal("15")
    assert calculation.occurred_at == FIXED_NOW
    assert publisher.events == [
        CalculationPerformed(
            calculation_id=FIXED_ID,
            operation="add",
            operand_a=Decimal("10"),
            operand_b=Decimal("5"),
            result=Decimal("15"),
            occurred_at=FIXED_NOW,
            correlation_id="corr-1",
        )
    ]
    assert publisher.events[0].schema_version == "1.0"


def test_domain_error_does_not_publish_event() -> None:
    publisher = InMemoryEventPublisher()
    use_case = PerformCalculation(publisher, FixedClock(), FixedIdGenerator())

    with pytest.raises(DivisionByZeroError):
        use_case.execute(PerformCalculationCommand(Operation.DIV, Decimal("1"), Decimal("0")))
    assert publisher.events == []


def test_publish_failure_propagates_as_infrastructure_error() -> None:
    use_case = PerformCalculation(FailingPublisher(), FixedClock(), FixedIdGenerator())

    with pytest.raises(InfrastructureError):
        use_case.execute(PerformCalculationCommand(Operation.ADD, Decimal("1"), Decimal("1")))


# --- RecordCalculation / ListHistory ---------------------------------------------------


def _record(repo: InMemoryCalculationRepository, minute: int, calc_id: str) -> None:
    RecordCalculation(repo).execute(
        RecordCalculationCommand(
            calculation_id=UUID(calc_id),
            operation=Operation.ADD,
            operand_a=Decimal("1"),
            operand_b=Decimal("2"),
            result=Decimal("3"),
            occurred_at=datetime(2026, 1, 1, 10, tzinfo=UTC) + timedelta(minutes=minute),
        )
    )


def test_record_is_idempotent_and_history_is_newest_first() -> None:
    repo = InMemoryCalculationRepository()
    _record(repo, 0, "11111111-1111-1111-1111-111111111111")
    _record(repo, 60, "22222222-2222-2222-2222-222222222222")
    _record(repo, 0, "11111111-1111-1111-1111-111111111111")  # SQS redelivery

    page = ListHistory(repo).execute(ListHistoryQuery(limit=10))

    assert [str(c.id) for c in page.items] == [
        "22222222-2222-2222-2222-222222222222",
        "11111111-1111-1111-1111-111111111111",
    ]
    assert page.next_cursor is None


def test_in_memory_save_reports_whether_the_calculation_was_new() -> None:
    repo = InMemoryCalculationRepository()
    calculation = Calculation(
        id=UUID("11111111-1111-1111-1111-111111111111"),
        operation=Operation.ADD,
        operand_a=Decimal("1"),
        operand_b=Decimal("2"),
        result=Decimal("3"),
        occurred_at=datetime(2026, 1, 1, 10, tzinfo=UTC),
    )

    assert repo.save(calculation) is True
    assert repo.save(calculation) is False


def test_history_pagination() -> None:
    repo = InMemoryCalculationRepository()
    for minute in range(5):
        _record(repo, minute, f"00000000-0000-0000-0000-00000000000{minute}")
    use_case = ListHistory(repo)

    first = use_case.execute(ListHistoryQuery(limit=2))
    second = use_case.execute(ListHistoryQuery(limit=2, cursor=first.next_cursor))
    third = use_case.execute(ListHistoryQuery(limit=2, cursor=second.next_cursor))

    ids = [str(c.id)[-1] for page in (first, second, third) for c in page.items]
    assert ids == ["4", "3", "2", "1", "0"]
    assert third.next_cursor is None


def test_history_limit_validation_and_cap() -> None:
    repo = InMemoryCalculationRepository()
    for minute in range(3):
        _record(repo, minute, f"00000000-0000-0000-0000-00000000000{minute}")

    with pytest.raises(InvalidQueryError):
        ListHistory(repo).execute(ListHistoryQuery(limit=0))
    assert len(ListHistory(repo).execute(ListHistoryQuery(limit=10_000)).items) == 3
    with pytest.raises(InvalidQueryError):
        ListHistory(repo).execute(ListHistoryQuery(cursor="not-a-number"))


def test_authentication_error_is_a_never_notified_input_error() -> None:
    assert issubclass(AuthenticationError, InvalidInputError)
    assert AuthenticationError.code == "UNAUTHORIZED"

from calculator_core.application.ports.inbound import RecordCalculationCommand
from calculator_core.application.ports.outbound import CalculationRepository
from calculator_core.domain.calculation import Calculation


class RecordCalculation:
    def __init__(self, repository: CalculationRepository) -> None:
        self.repository = repository

    def execute(self, command: RecordCalculationCommand) -> bool:
        """Store the calculation. Returns False if it had already been recorded."""
        return self.repository.save(
            Calculation(
                id=command.calculation_id,
                operation=command.operation,
                operand_a=command.operand_a,
                operand_b=command.operand_b,
                result=command.result,
                occurred_at=command.occurred_at,
                correlation_id=command.correlation_id,
            )
        )

from calculator_core.application.errors import InvalidQueryError
from calculator_core.application.ports.inbound import ListHistoryQuery
from calculator_core.application.ports.outbound import CalculationRepository, HistoryPage

MAX_PAGE_SIZE = 100


class ListHistory:
    def __init__(self, repository: CalculationRepository) -> None:
        self.repository = repository

    def execute(self, query: ListHistoryQuery) -> HistoryPage:
        if query.limit < 1:
            raise InvalidQueryError("limit must be greater than 0.")
        limit = min(query.limit, MAX_PAGE_SIZE)
        return self.repository.list_recent(limit=limit, cursor=query.cursor)

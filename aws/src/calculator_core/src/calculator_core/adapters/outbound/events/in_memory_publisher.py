from calculator_core.domain.events import DomainEvent


class InMemoryEventPublisher:
    """For local development and tests: keeps the events in a list."""

    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    def publish(self, event: DomainEvent) -> None:
        self.events.append(event)

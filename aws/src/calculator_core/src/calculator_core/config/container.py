"""Composition root: the ONLY place that decides which concrete adapter is used.

It only assembles objects from `Settings`; it holds no business or HTTP logic.
Everything is built lazily (`cached_property`), so each Lambda only creates what it uses.
"""

from functools import cache, cached_property

from calculator_core.adapters.inbound.api_gateway import (
    ApiGatewayConfig,
    CalculationApiAdapter,
    HistoryApiAdapter,
)
from calculator_core.adapters.inbound.sqs import (
    CorrelationIdSetter,
    HistoryWriterSqsAdapter,
)
from calculator_core.adapters.outbound.events.eventbridge_publisher import EventBridgePublisher
from calculator_core.adapters.outbound.events.in_memory_publisher import InMemoryEventPublisher
from calculator_core.adapters.outbound.notifications.cloud_notifiers import (
    EventBridgeErrorNotifier,
    SnsErrorNotifier,
)
from calculator_core.adapters.outbound.notifications.logging_error_notifier import (
    LoggingErrorNotifier,
)
from calculator_core.adapters.outbound.persistence.dynamodb_repository import (
    DynamoDbCalculationRepository,
)
from calculator_core.adapters.outbound.persistence.in_memory_repository import (
    InMemoryCalculationRepository,
)
from calculator_core.adapters.outbound.system.system import SystemClock, UuidGenerator
from calculator_core.application.ports.outbound import (
    CalculationRepository,
    Clock,
    ErrorNotifier,
    EventPublisher,
    IdGenerator,
)
from calculator_core.application.use_cases.list_history import ListHistory
from calculator_core.application.use_cases.perform_calculation import PerformCalculation
from calculator_core.application.use_cases.record_calculation import RecordCalculation
from calculator_core.config.settings import BACKEND_NAME, LOCAL_ENVIRONMENT, Settings
from calculator_core.domain.errors import CalculatorError
from calculator_core.domain.operation import Operation


class ConfigurationError(CalculatorError):
    """Missing or unsupported environment variable. Fails at cold start."""

    code = "CONFIGURATION_ERROR"


class Container:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    # --- Inbound adapters (what the handlers use) ---------------------------------------

    def calculation_api(self, operation: Operation) -> CalculationApiAdapter:
        use_case = PerformCalculation(self.event_publisher, self.clock, self.id_generator)
        return CalculationApiAdapter(operation, use_case, self.api_config)

    def history_api(self) -> HistoryApiAdapter:
        return HistoryApiAdapter(ListHistory(self.repository), self.api_config)

    def history_writer(
        self, set_correlation_id: CorrelationIdSetter | None = None
    ) -> HistoryWriterSqsAdapter:
        return HistoryWriterSqsAdapter(RecordCalculation(self.repository), set_correlation_id)

    # --- Outbound adapters (selected by configuration) -----------------------------------

    @cached_property
    def api_config(self) -> ApiGatewayConfig:
        return ApiGatewayConfig(
            notifier=self.error_notifier,
            service_name=self.settings.service_name,
            environment=self.settings.environment,
            backend_name=BACKEND_NAME,
            cors_allow_origin=self.settings.cors_allow_origin,
            cognito_app_client_id=self._app_client_id(),
        )

    @cached_property
    def event_publisher(self) -> EventPublisher:
        match self.settings.event_publisher:
            case "eventbridge":
                return EventBridgePublisher(
                    self._require("EVENT_BUS_NAME", self.settings.event_bus_name)
                )
            case "in_memory":
                self._require_local("EVENT_PUBLISHER", "in_memory")
                return InMemoryEventPublisher()
        raise ConfigurationError(f"Unsupported EVENT_PUBLISHER: {self.settings.event_publisher!r}")

    @cached_property
    def error_notifier(self) -> ErrorNotifier:
        match self.settings.error_notifier:
            case "eventbridge":
                return EventBridgeErrorNotifier(
                    self._require("EVENT_BUS_NAME", self.settings.event_bus_name)
                )
            case "sns":
                return SnsErrorNotifier(
                    self._require("ERROR_TOPIC_ARN", self.settings.error_topic_arn)
                )
            case "logging":
                self._require_local("ERROR_NOTIFIER", "logging")
                return LoggingErrorNotifier()
        raise ConfigurationError(f"Unsupported ERROR_NOTIFIER: {self.settings.error_notifier!r}")

    @cached_property
    def repository(self) -> CalculationRepository:
        match self.settings.repository_backend:
            case "dynamodb":
                return DynamoDbCalculationRepository(
                    self._require("HISTORY_TABLE_NAME", self.settings.history_table_name)
                )
            case "in_memory":
                self._require_local("REPOSITORY_BACKEND", "in_memory")
                return InMemoryCalculationRepository()
        raise ConfigurationError(
            f"Unsupported REPOSITORY_BACKEND: {self.settings.repository_backend!r}"
        )

    @cached_property
    def clock(self) -> Clock:
        return SystemClock()

    @cached_property
    def id_generator(self) -> IdGenerator:
        return UuidGenerator()

    # --- Helpers -------------------------------------------------------------------------

    def _app_client_id(self) -> str:
        if self.settings.environment == LOCAL_ENVIRONMENT:
            return self.settings.cognito_app_client_id
        return self._require("COGNITO_APP_CLIENT_ID", self.settings.cognito_app_client_id)

    @staticmethod
    def _require(name: str, value: str) -> str:
        if not value:
            raise ConfigurationError(f"Environment variable {name} is required.")
        return value

    def _require_local(self, name: str, value: str) -> None:
        """Local adapters lose data or alerts: outside `local` they are a misconfiguration
        (typically a missing variable falling back to its default), so fail at cold start.
        """
        if self.settings.environment != LOCAL_ENVIRONMENT:
            raise ConfigurationError(
                f"{name}={value} is only allowed when ENVIRONMENT={LOCAL_ENVIRONMENT!r} "
                f"(current: {self.settings.environment!r})."
            )


@cache
def get_container() -> Container:
    """Container of the Lambda instance. Created once per cold start."""
    return Container(Settings.from_env())

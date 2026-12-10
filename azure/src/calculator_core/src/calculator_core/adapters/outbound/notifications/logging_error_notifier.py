import logging

from calculator_core.application.ports.outbound import InternalErrorReport

logger = logging.getLogger(__name__)


class LoggingErrorNotifier:
    """For local development and tests: only writes the report to the log."""

    def __init__(self) -> None:
        self.reports: list[InternalErrorReport] = []

    def notify(self, error: InternalErrorReport) -> None:
        self.reports.append(error)
        logger.error(
            "Internal error in %s (%s): %s: %s. Correlation ID: %s",
            error.service,
            error.environment,
            error.error_type,
            error.error_message,
            error.correlation_id,
        )

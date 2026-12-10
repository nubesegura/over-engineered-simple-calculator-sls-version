"""Lambda history-writer: consumes the history-queue SQS queue.

Microservice entrypoint. No business logic: it sets up observability and delegates to
the SQS adapter, which runs the RecordCalculation use case per message and returns
`batchItemFailures` (requires ReportBatchItemFailures on the event source).
To debug locally, see calculator_core/tests/entrypoints/test_service_handlers.py.
"""

from typing import Any

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.utilities.typing import LambdaContext

from calculator_core.config.container import get_container
from calculator_core.config.observability import configure_library_logging

logger = Logger()
tracer = Tracer()
configure_library_logging(logger)

# Built once per cold start; the DynamoDB client is reused on warm starts. Each message's
# correlation id (set by the calc-* Lambda from the API request id) goes into the logs.
writer = get_container().history_writer(set_correlation_id=logger.set_correlation_id)


@logger.inject_lambda_context
@tracer.capture_lambda_handler
def handler(event: dict[str, Any], context: LambdaContext) -> dict[str, Any]:
    return writer.handle(event)

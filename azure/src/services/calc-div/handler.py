"""Lambda calc-div: POST /api/sls/v1/div.

Microservice entrypoint. No business logic: it sets up observability and delegates to
the API Gateway adapter, which invokes the PerformCalculation use case.
Division by zero is a domain error: it answers 400 and is not notified.
To debug locally, see calculator_core/tests/entrypoints/test_service_handlers.py.
"""

from typing import Any

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.logging import correlation_paths
from aws_lambda_powertools.utilities.typing import LambdaContext

from calculator_core.config.container import get_container
from calculator_core.config.observability import configure_library_logging
from calculator_core.domain.operation import Operation

logger = Logger()
tracer = Tracer()
configure_library_logging(logger)

# Built once per cold start and reused by the following (warm) invocations.
api = get_container().calculation_api(Operation.DIV)


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_REST)
@tracer.capture_lambda_handler
def handler(event: dict[str, Any], context: LambdaContext) -> dict[str, Any]:
    return api.handle(event)

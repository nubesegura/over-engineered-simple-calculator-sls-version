"""Lambda history-reader: GET /api/sls/v1/history?limit=<n>&cursor=<opaque>.

Microservice entrypoint. No business logic: it sets up observability and delegates to
the API Gateway adapter, which invokes the ListHistory use case.
To debug locally, see calculator_core/tests/entrypoints/test_service_handlers.py.
"""

from typing import Any

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.logging import correlation_paths
from aws_lambda_powertools.utilities.typing import LambdaContext

from calculator_core.config.container import get_container
from calculator_core.config.observability import configure_library_logging

logger = Logger()
tracer = Tracer()
configure_library_logging(logger)

# Built once per cold start and reused by the following (warm) invocations.
api = get_container().history_api()


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_REST)
@tracer.capture_lambda_handler
def handler(event: dict[str, Any], context: LambdaContext) -> dict[str, Any]:
    return api.handle(event)

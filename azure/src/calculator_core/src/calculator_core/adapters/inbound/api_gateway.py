"""Inbound adapters for API Gateway (REST, AWS_PROXY integration).

Their responsibilities, and only these:
1. Extract and validate the shape of the request.
2. Convert it into the use case command/query.
3. Invoke the use case.
4. Translate the result or the error into an HTTP response.

Before any use case runs, they check the claims that the API Gateway Cognito authorizer
leaves in the request context (`token_use` and `aud`).

They don't know the route (`/api/sls/v1/add`): the operation is injected by the entrypoint.
"""

import base64
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from calculator_core.adapters.serialization import decimal_to_str, truncate_for_log
from calculator_core.application.errors import InvalidQueryError
from calculator_core.application.ports.inbound import ListHistoryQuery, PerformCalculationCommand
from calculator_core.application.ports.outbound import ErrorNotifier, InternalErrorReport
from calculator_core.application.use_cases.list_history import ListHistory
from calculator_core.application.use_cases.perform_calculation import PerformCalculation
from calculator_core.domain.calculation import Calculation
from calculator_core.domain.errors import (
    AuthenticationError,
    InvalidInputError,
    InvalidOperandError,
)
from calculator_core.domain.operation import Operation

logger = logging.getLogger(__name__)

JsonDict = dict[str, Any]

LOCAL_ENVIRONMENT = "local"
REQUIRED_TOKEN_USE = "id"  # noqa: S105 - a Cognito claim value, not a password


class RequestValidationError(InvalidInputError):
    """The request does not have the expected shape (invalid JSON, missing fields)."""

    code = "VALIDATION_ERROR"


@dataclass(frozen=True)
class ApiGatewayConfig:
    notifier: ErrorNotifier
    service_name: str
    environment: str
    backend_name: str
    cors_allow_origin: str = "*"
    cognito_app_client_id: str = ""


class ApiGatewayAdapter(ABC):
    """Shared template: correlation id, CORS and mapping of errors to HTTP."""

    def __init__(self, config: ApiGatewayConfig) -> None:
        self._config = config

    def handle(self, event: Mapping[str, Any]) -> JsonDict:
        request_id = _request_id(event)
        body, query = _received_fields(event)
        logger.info(
            "Request received: method=%s path=%s request_id=%s body=%r query=%r",
            event.get("httpMethod"),
            event.get("path"),
            request_id,
            body,
            query,
        )
        try:
            self._authenticate(event)
            return self._response(200, self._process(event, request_id))
        except AuthenticationError as error:
            logger.info("Request unauthorized: %s", error.code)
            return self._error(401, error.code, str(error), request_id)
        except InvalidInputError as error:
            # Expected error: 400 and no notification.
            logger.warning(
                "Request rejected: code=%s reason=%s received_body=%r received_query=%r",
                error.code,
                error,
                body,
                query,
            )
            return self._error(400, error.code, str(error), request_id)
        except Exception as error:
            # Unexpected or infrastructure error: generic 500 + notification.
            logger.exception("Internal error while processing request")
            self._config.notifier.notify(
                InternalErrorReport(
                    service=self._config.service_name,
                    environment=self._config.environment,
                    error_type=type(error).__name__,
                    error_message=str(error),
                    correlation_id=request_id,
                )
            )
            return self._error(500, "INTERNAL_ERROR", "An internal error occurred.", request_id)

    def _authenticate(self, event: Mapping[str, Any]) -> None:
        """Require an ID token issued for the configured app client.

        Locally, with no authorizer claims at all, the check is skipped so runs and tests
        need no token. Claims that are present are always checked.
        """
        claims = _authorizer_claims(event)
        if not claims and self._config.environment == LOCAL_ENVIRONMENT:
            return
        expected_audience = self._config.cognito_app_client_id
        if (
            claims.get("token_use") != REQUIRED_TOKEN_USE
            or not expected_audience
            or claims.get("aud") != expected_audience
        ):
            raise AuthenticationError("Unauthorized.")

    @abstractmethod
    def _process(self, event: Mapping[str, Any], request_id: str | None) -> JsonDict:
        """Translate the event, invoke the use case and return the success body."""

    def _error(self, status: int, code: str, message: str, request_id: str | None) -> JsonDict:
        return self._response(
            status, {"error": {"code": code, "message": message, "request_id": request_id}}
        )

    def _response(self, status: int, body: JsonDict) -> JsonDict:
        serialized = json.dumps(body)
        logger.info("Response sent: status=%s body=%s", status, serialized)
        return {
            "statusCode": status,
            "headers": {
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": self._config.cors_allow_origin,
            },
            "body": serialized,
        }


class CalculationApiAdapter(ApiGatewayAdapter):
    """POST /{op} with body `{"a": <number>, "b": <number>}`."""

    def __init__(
        self, operation: Operation, use_case: PerformCalculation, config: ApiGatewayConfig
    ) -> None:
        super().__init__(config)
        self._operation = operation
        self._use_case = use_case

    def _process(self, event: Mapping[str, Any], request_id: str | None) -> JsonDict:
        body = _json_body(event)
        calculation = self._use_case.execute(
            PerformCalculationCommand(
                operation=self._operation,
                operand_a=_operand(body, "a"),
                operand_b=_operand(body, "b"),
                correlation_id=request_id,
            )
        )
        return {**_calculation_to_json(calculation), "backend": self._config.backend_name}


class HistoryApiAdapter(ApiGatewayAdapter):
    """GET /history?limit=<n>&cursor=<opaque>."""

    def __init__(self, use_case: ListHistory, config: ApiGatewayConfig) -> None:
        super().__init__(config)
        self._use_case = use_case

    def _process(self, event: Mapping[str, Any], request_id: str | None) -> JsonDict:
        params = event.get("queryStringParameters") or {}
        page = self._use_case.execute(
            ListHistoryQuery(limit=_limit(params.get("limit")), cursor=params.get("cursor"))
        )
        return {
            "items": [
                {**_calculation_to_json(item), "occurred_at": item.occurred_at.isoformat()}
                for item in page.items
            ],
            "next_cursor": page.next_cursor,
        }


# --- Translation helpers ---------------------------------------------------------------


def _request_id(event: Mapping[str, Any]) -> str | None:
    context = event.get("requestContext")
    request_id = context.get("requestId") if isinstance(context, Mapping) else None
    return str(request_id) if request_id else None


def _received_fields(event: Mapping[str, Any]) -> tuple[str | None, Any]:
    """Body and query of the request: the only parts of the event that are ever logged
    (never the headers or the authorizer claims).
    """
    raw = event.get("body")
    body: str | None = None
    if isinstance(raw, str):
        body = raw
        if event.get("isBase64Encoded"):
            try:
                body = base64.b64decode(raw).decode("utf-8", errors="replace")
            except ValueError:
                body = raw
        body = truncate_for_log(body)
    return body, event.get("queryStringParameters")


def _authorizer_claims(event: Mapping[str, Any]) -> Mapping[str, Any]:
    context = event.get("requestContext")
    authorizer = context.get("authorizer") if isinstance(context, Mapping) else None
    claims = authorizer.get("claims") if isinstance(authorizer, Mapping) else None
    return claims if isinstance(claims, Mapping) else {}


def _json_body(event: Mapping[str, Any]) -> Mapping[str, Any]:
    raw = event.get("body")
    if not raw:
        raise RequestValidationError("Request body is required.")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        # parse_float=Decimal keeps 0.1 from reaching the domain as 0.1000000000000000055...
        body = json.loads(raw, parse_float=Decimal)
    except (ValueError, UnicodeDecodeError) as error:
        raise RequestValidationError("Request body must be valid JSON.") from error
    if not isinstance(body, dict):
        raise RequestValidationError("Request body must be a JSON object.")
    return body


def _operand(body: Mapping[str, Any], name: str) -> Decimal:
    if name not in body:
        raise RequestValidationError(f"Field '{name}' is required.")
    raw = body[name]
    # bool is a subclass of int in Python: true/false are not valid operands.
    if isinstance(raw, bool) or not isinstance(raw, int | float | str | Decimal):
        raise InvalidOperandError(f"Field '{name}' must be a number.")
    try:
        return Decimal(str(raw).strip())
    except InvalidOperation as error:
        raise InvalidOperandError(f"Field '{name}' must be a number.") from error


def _limit(raw: str | None) -> int:
    if raw is None:
        return ListHistoryQuery.limit
    try:
        return int(raw)
    except ValueError as error:
        raise InvalidQueryError("limit must be an integer.") from error


def _calculation_to_json(calculation: Calculation) -> JsonDict:
    return {
        "calculation_id": str(calculation.id),
        "operation": calculation.operation.value,
        "a": decimal_to_str(calculation.operand_a),
        "b": decimal_to_str(calculation.operand_b),
        "result": decimal_to_str(calculation.result),
    }

import base64
import json
import logging
from typing import Any

import pytest

from calculator_core.adapters.inbound.api_gateway import (
    ApiGatewayConfig,
    CalculationApiAdapter,
    HistoryApiAdapter,
)
from calculator_core.adapters.outbound.events.in_memory_publisher import InMemoryEventPublisher
from calculator_core.adapters.outbound.notifications.logging_error_notifier import (
    LoggingErrorNotifier,
)
from calculator_core.adapters.outbound.persistence.in_memory_repository import (
    InMemoryCalculationRepository,
)
from calculator_core.application.use_cases.list_history import ListHistory
from calculator_core.application.use_cases.perform_calculation import PerformCalculation
from calculator_core.domain.operation import Operation
from tests.fakes import (
    FIXED_ID,
    TEST_APP_CLIENT_ID,
    FailingPublisher,
    FixedClock,
    FixedIdGenerator,
    api_event,
    valid_claims,
)


@pytest.fixture
def notifier() -> LoggingErrorNotifier:
    return LoggingErrorNotifier()


@pytest.fixture
def config(notifier: LoggingErrorNotifier) -> ApiGatewayConfig:
    return ApiGatewayConfig(
        notifier=notifier,
        service_name="calc-test",
        environment="test",
        backend_name="sls",
        cors_allow_origin="https://front.example",
        cognito_app_client_id=TEST_APP_CLIENT_ID,
    )


def _calc_adapter(
    config: ApiGatewayConfig, operation: Operation = Operation.ADD, publisher: Any = None
) -> CalculationApiAdapter:
    use_case = PerformCalculation(
        publisher or InMemoryEventPublisher(), FixedClock(), FixedIdGenerator()
    )
    return CalculationApiAdapter(operation, use_case, config)


def _body(response: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(response["body"])
    return body


def test_successful_calculation_response(config: ApiGatewayConfig) -> None:
    response = _calc_adapter(config).handle(api_event('{"a": 5, "b": "10"}'))

    assert response["statusCode"] == 200
    assert response["headers"]["Access-Control-Allow-Origin"] == "https://front.example"
    assert _body(response) == {
        "calculation_id": str(FIXED_ID),
        "operation": "add",
        "a": "5",
        "b": "10",
        "result": "15",
        "backend": "sls",
    }


@pytest.mark.parametrize(
    ("operation", "expected"),
    [(Operation.ADD, "7"), (Operation.SUB, "3"), (Operation.MUL, "10"), (Operation.DIV, "2.5")],
)
def test_every_operation_reports_the_backend(
    config: ApiGatewayConfig, operation: Operation, expected: str
) -> None:
    body = _body(_calc_adapter(config, operation).handle(api_event('{"a": 5, "b": 2}')))

    assert body["backend"] == "sls"
    assert body["result"] == expected


def test_decimals_are_exact_and_in_fixed_notation(config: ApiGatewayConfig) -> None:
    add = _calc_adapter(config).handle(api_event('{"a": 0.1, "b": 0.2}'))
    div = _calc_adapter(config, Operation.DIV).handle(api_event('{"a": 10, "b": 0.5}'))

    assert _body(add)["result"] == "0.3"
    assert _body(div)["result"] == "20"  # and not "2E+1"


def test_base64_body_is_supported(config: ApiGatewayConfig) -> None:
    raw = base64.b64encode(b'{"a": 2, "b": 3}').decode()
    response = _calc_adapter(config, Operation.MUL).handle(api_event(raw, isBase64Encoded=True))
    assert _body(response)["result"] == "6"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (None, "VALIDATION_ERROR"),
        ("not json", "VALIDATION_ERROR"),
        ("[1, 2]", "VALIDATION_ERROR"),
        ('{"a": 1}', "VALIDATION_ERROR"),
        ('{"a": "abc", "b": 1}', "INVALID_OPERAND"),
        ('{"a": true, "b": 1}', "INVALID_OPERAND"),
        ('{"a": null, "b": 1}', "INVALID_OPERAND"),
        ('{"a": NaN, "b": 1}', "INVALID_OPERAND"),
        ('{"a": 1e20, "b": 1}', "INVALID_OPERAND"),
        # Tiny body, huge fixed-notation output: rejected before computing anything.
        ('{"a": 1e-5000000, "b": 0}', "INVALID_OPERAND"),
        ('{"a": 1.0000000000000000, "b": 1}', "INVALID_OPERAND"),
    ],
)
def test_bad_requests_return_400_without_notification(
    config: ApiGatewayConfig, notifier: LoggingErrorNotifier, body: str | None, code: str
) -> None:
    response = _calc_adapter(config).handle(api_event(body))

    assert response["statusCode"] == 400
    assert _body(response)["error"]["code"] == code
    assert _body(response)["error"]["request_id"] == "api-request-id"
    assert notifier.reports == []


def test_division_by_zero_returns_400_without_notification(
    config: ApiGatewayConfig, notifier: LoggingErrorNotifier
) -> None:
    response = _calc_adapter(config, Operation.DIV).handle(api_event('{"a": 1, "b": 0}'))

    assert response["statusCode"] == 400
    assert _body(response)["error"]["code"] == "DIVISION_BY_ZERO"
    assert notifier.reports == []


def test_infrastructure_error_returns_generic_500_and_notifies(
    config: ApiGatewayConfig, notifier: LoggingErrorNotifier
) -> None:
    adapter = _calc_adapter(config, publisher=FailingPublisher())
    response = adapter.handle(api_event('{"a": 1, "b": 2}'))

    assert response["statusCode"] == 500
    assert _body(response)["error"] == {
        "code": "INTERNAL_ERROR",
        "message": "An internal error occurred.",  # No internal details
        "request_id": "api-request-id",
    }
    [report] = notifier.reports
    assert report.service == "calc-test"
    assert report.error_type == "InfrastructureError"
    assert report.correlation_id == "api-request-id"


# --- Authentication --------------------------------------------------------------------


def _event_with_claims(claims: Any) -> dict[str, Any]:
    context: dict[str, Any] = {"requestId": "api-request-id"}
    if claims is not None:
        context["authorizer"] = {"claims": claims}
    return api_event('{"a": 1, "b": 2}', requestContext=context)


@pytest.mark.parametrize(
    "claims",
    [
        None,
        {},
        {"sub": "user-1"},
        valid_claims(aud="another-client"),
        valid_claims(token_use="access"),
        {"token_use": "id", "sub": "user-1"},
        {"aud": TEST_APP_CLIENT_ID},
        "not-a-mapping",
    ],
)
def test_invalid_claims_return_401_without_notification(
    config: ApiGatewayConfig, notifier: LoggingErrorNotifier, claims: Any
) -> None:
    publisher = InMemoryEventPublisher()
    response = _calc_adapter(config, publisher=publisher).handle(_event_with_claims(claims))

    assert response["statusCode"] == 401
    assert response["headers"]["Access-Control-Allow-Origin"] == "https://front.example"
    assert _body(response)["error"] == {
        "code": "UNAUTHORIZED",
        "message": "Unauthorized.",
        "request_id": "api-request-id",
    }
    assert notifier.reports == []
    assert publisher.events == []


@pytest.mark.parametrize(
    "request_context",
    ["not-a-mapping", {"requestId": "api-request-id", "authorizer": "not-a-mapping"}],
)
def test_a_malformed_request_context_is_a_401_not_a_500(
    config: ApiGatewayConfig, notifier: LoggingErrorNotifier, request_context: Any
) -> None:
    response = _calc_adapter(config).handle(
        api_event('{"a": 1, "b": 2}', requestContext=request_context)
    )

    assert response["statusCode"] == 401
    assert _body(response)["error"]["code"] == "UNAUTHORIZED"
    assert notifier.reports == []


def test_history_rejects_wrong_audience_before_the_use_case(config: ApiGatewayConfig) -> None:
    history = HistoryApiAdapter(ListHistory(InMemoryCalculationRepository()), config)
    event = api_event(
        requestContext={
            "requestId": "api-request-id",
            "authorizer": {"claims": valid_claims(aud="another-client")},
        }
    )

    assert history.handle(event)["statusCode"] == 401


def test_missing_configured_client_id_rejects_every_request(
    notifier: LoggingErrorNotifier,
) -> None:
    config = ApiGatewayConfig(
        notifier=notifier, service_name="calc-test", environment="test", backend_name="sls"
    )

    response = _calc_adapter(config).handle(api_event('{"a": 1, "b": 2}'))

    assert response["statusCode"] == 401


def test_local_mode_without_claims_skips_the_check(notifier: LoggingErrorNotifier) -> None:
    config = ApiGatewayConfig(
        notifier=notifier, service_name="calc-test", environment="local", backend_name="sls"
    )
    event = api_event('{"a": 1, "b": 2}', requestContext={"requestId": "api-request-id"})

    assert _calc_adapter(config).handle(event)["statusCode"] == 200


def test_local_mode_still_checks_claims_that_are_present(notifier: LoggingErrorNotifier) -> None:
    config = ApiGatewayConfig(
        notifier=notifier,
        service_name="calc-test",
        environment="local",
        backend_name="sls",
        cognito_app_client_id=TEST_APP_CLIENT_ID,
    )
    event = _event_with_claims(valid_claims(aud="another-client"))

    assert _calc_adapter(config).handle(event)["statusCode"] == 401


# --- History ---------------------------------------------------------------------------


def test_history_endpoint_lists_and_paginates(config: ApiGatewayConfig) -> None:
    repo = InMemoryCalculationRepository()
    calc = _calc_adapter(config)
    calc._use_case = PerformCalculation(_RepoPublisher(repo), FixedClock(), _SequentialIds())
    for n in range(3):
        calc.handle(api_event(json.dumps({"a": n, "b": 1})))
    history = HistoryApiAdapter(ListHistory(repo), config)

    first = _body(history.handle(api_event(queryStringParameters={"limit": "2"})))
    second = _body(
        history.handle(
            api_event(queryStringParameters={"limit": "2", "cursor": first["next_cursor"]})
        )
    )

    assert len(first["items"]) == 2
    # `backend` is only part of the calculation response, never of the history items.
    assert set(first["items"][0]) == {
        "calculation_id",
        "operation",
        "a",
        "b",
        "result",
        "occurred_at",
    }
    assert len(second["items"]) == 1
    assert second["next_cursor"] is None


@pytest.mark.parametrize("params", [{"limit": "abc"}, {"limit": "0"}, {"cursor": "garbage"}])
def test_history_invalid_query_returns_400(
    config: ApiGatewayConfig, params: dict[str, str]
) -> None:
    history = HistoryApiAdapter(ListHistory(InMemoryCalculationRepository()), config)
    response = history.handle(api_event(queryStringParameters=params))

    assert response["statusCode"] == 400
    assert _body(response)["error"]["code"] == "INVALID_QUERY"


class _RepoPublisher:
    """Simulates the asynchronous flow (EventBridge -> SQS -> writer) synchronously."""

    def __init__(self, repo: InMemoryCalculationRepository) -> None:
        self._repo = repo

    def publish(self, event: Any) -> None:
        from calculator_core.domain.calculation import Calculation

        self._repo.save(
            Calculation(
                id=event.calculation_id,
                operation=Operation(event.operation),
                operand_a=event.operand_a,
                operand_b=event.operand_b,
                result=event.result,
                occurred_at=event.occurred_at,
            )
        )


class _SequentialIds:
    def __init__(self) -> None:
        self._n = 0

    def new_id(self) -> Any:
        from uuid import UUID

        self._n += 1
        return UUID(int=self._n)


# --- Logs ------------------------------------------------------------------------------

SECRET_TOKEN = "eyJ-secret-token-value"  # noqa: S105 - a fake value to prove it is never logged


@pytest.fixture
def logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG, logger="calculator_core")
    return caplog


def _messages(logs: pytest.LogCaptureFixture, level: int | None = None) -> list[str]:
    return [r.getMessage() for r in logs.records if level is None or r.levelno == level]


def _secret_event(body: str | None = '{"a": 1, "b": 2}') -> dict[str, Any]:
    return api_event(
        body,
        httpMethod="POST",
        path="/api/sls/v1/add",
        headers={"Authorization": f"Bearer {SECRET_TOKEN}"},
        requestContext={
            "requestId": "api-request-id",
            "authorizer": {"claims": valid_claims(email="person@example.com")},
        },
    )


def test_request_and_response_are_logged(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    response = _calc_adapter(config).handle(_secret_event())

    assert _messages(logs, logging.INFO) == [
        "Request received: method=POST path=/api/sls/v1/add request_id=api-request-id "
        'body=\'{"a": 1, "b": 2}\' query=None',
        f"Response sent: status=200 body={response['body']}",
    ]


def test_history_request_logs_the_query(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    history = HistoryApiAdapter(ListHistory(InMemoryCalculationRepository()), config)

    history.handle(
        api_event(
            httpMethod="GET", path="/api/sls/v1/history", queryStringParameters={"limit": "2"}
        )
    )

    assert _messages(logs)[0] == (
        "Request received: method=GET path=/api/sls/v1/history request_id=api-request-id "
        "body=None query={'limit': '2'}"
    )


def test_base64_body_is_logged_decoded_and_long_bodies_are_truncated(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    raw = base64.b64encode(b'{"a": 2, "b": 3}').decode()
    _calc_adapter(config).handle(api_event(raw, isBase64Encoded=True))
    _calc_adapter(config).handle(api_event('{"a": "' + "9" * 5000 + '", "b": 1}'))

    received = [m for m in _messages(logs) if m.startswith("Request received")]
    assert 'body=\'{"a": 2, "b": 3}\'' in received[0]
    assert received[1].endswith("...(truncated)' query=None")
    assert len(received[1]) < 2200


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (None, "Request body is required."),
        ("not json", "Request body must be valid JSON."),
        ('{"a": 1}', "Field 'b' is required."),
        ('{"a": "abc", "b": 1}', "Field 'a' must be a number."),
    ],
)
def test_validation_failures_log_a_warning_with_reason_and_received_fields(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture, body: str | None, reason: str
) -> None:
    response = _calc_adapter(config).handle(api_event(body))

    [warning] = _messages(logs, logging.WARNING)
    assert f"reason={reason}" in warning
    assert f"received_body={body!r}" in warning
    assert response["statusCode"] == 400
    assert f"Response sent: status=400 body={response['body']}" in _messages(logs)


def test_invalid_base64_body_is_logged_as_received(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    response = _calc_adapter(config).handle(api_event("abc", isBase64Encoded=True))

    assert "body='abc'" in _messages(logs)[0]
    assert response["statusCode"] in (400, 500)


def test_control_characters_in_the_body_cannot_fake_log_lines(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    _calc_adapter(config).handle(api_event('{"a": 1,\nResponse sent: status=200}'))

    assert all("\n" not in message for message in _messages(logs))


def test_division_by_zero_and_bad_query_log_warnings(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    _calc_adapter(config, Operation.DIV).handle(api_event('{"a": 1, "b": 0}'))
    HistoryApiAdapter(ListHistory(InMemoryCalculationRepository()), config).handle(
        api_event(queryStringParameters={"limit": "abc"})
    )

    warnings = _messages(logs, logging.WARNING)
    assert warnings[0].startswith("Request rejected: code=DIVISION_BY_ZERO reason=")
    assert warnings[1].startswith("Request rejected: code=INVALID_QUERY reason=")
    assert "received_query={'limit': 'abc'}" in warnings[1]


def test_unexpected_errors_log_an_error_with_the_stack_trace(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    response = _calc_adapter(config, publisher=FailingPublisher()).handle(_secret_event())

    [record] = [
        r
        for r in logs.records
        if r.levelno == logging.ERROR and r.name.endswith("inbound.api_gateway")
    ]
    assert record.getMessage() == "Internal error while processing request"
    assert record.exc_info is not None
    assert "EventBridge is down" in logs.text
    assert "Traceback" not in response["body"]


def test_headers_tokens_and_claims_are_never_logged(
    config: ApiGatewayConfig, logs: pytest.LogCaptureFixture
) -> None:
    _calc_adapter(config).handle(_secret_event())
    _calc_adapter(config, publisher=FailingPublisher()).handle(_secret_event())
    _calc_adapter(config).handle(_secret_event(body="not json"))
    unauthorized = _secret_event()
    unauthorized["requestContext"]["authorizer"]["claims"]["aud"] = "another-client"
    _calc_adapter(config).handle(unauthorized)

    for forbidden in (SECRET_TOKEN, "Authorization", "Bearer", "person@example.com", "user-1"):
        assert forbidden not in logs.text
        assert all(forbidden not in str(r.__dict__) for r in logs.records)
    assert "another-client" not in logs.text

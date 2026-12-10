"""Runs the real handler.py files of azure/src/services with in-memory adapters.

Besides testing the wiring, this is the recommended way to DEBUG a microservice:
put a breakpoint in the service's `handler` (or in the adapter / use case) and
run, for example:

    pytest tests/entrypoints -k calc_div

Without environment variables, the container uses EVENT_PUBLISHER=in_memory,
ERROR_NOTIFIER=logging y REPOSITORY_BACKEND=in_memory.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from calculator_core.adapters.outbound.events.in_memory_publisher import InMemoryEventPublisher
from calculator_core.config.container import ConfigurationError, get_container
from tests.fakes import TEST_APP_CLIENT_ID, FakeLambdaContext, api_event, valid_claims

SERVICES_DIR = Path(__file__).resolve().parents[3] / "services"


@pytest.fixture(autouse=True)
def local_environment(monkeypatch: pytest.MonkeyPatch) -> Any:
    for var in ("EVENT_PUBLISHER", "ERROR_NOTIFIER", "REPOSITORY_BACKEND", "ENVIRONMENT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("COGNITO_APP_CLIENT_ID", TEST_APP_CLIENT_ID)
    monkeypatch.setenv("POWERTOOLS_TRACE_DISABLED", "true")
    monkeypatch.setenv("POWERTOOLS_SERVICE_NAME", "test")
    get_container.cache_clear()
    yield
    get_container.cache_clear()


def load_handler(service: str) -> ModuleType:
    path = SERVICES_DIR / service / "handler.py"
    spec = importlib.util.spec_from_file_location(f"handler_{service.replace('-', '_')}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoke(service: str, event: dict[str, Any]) -> dict[str, Any]:
    response: dict[str, Any] = load_handler(service).handler(event, FakeLambdaContext())
    return response


@pytest.mark.parametrize(
    ("service", "expected"),
    [("calc-add", "8"), ("calc-sub", "4"), ("calc-mul", "12"), ("calc-div", "3")],
)
def test_calculation_services(service: str, expected: str) -> None:
    response = invoke(service, api_event('{"a": 6, "b": 2}'))

    assert response["statusCode"] == 200
    assert json.loads(response["body"])["result"] == expected
    publisher = get_container().event_publisher
    assert isinstance(publisher, InMemoryEventPublisher)
    assert len(publisher.events) == 1


API_SERVICES = ["calc-add", "calc-sub", "calc-mul", "calc-div", "history-reader"]


@pytest.mark.parametrize("service", API_SERVICES)
@pytest.mark.parametrize(
    "claims", [valid_claims(aud="another-client"), valid_claims(token_use="access")]
)
def test_api_services_reject_invalid_claims(service: str, claims: dict[str, str]) -> None:
    event = api_event(
        '{"a": 6, "b": 2}',
        requestContext={"requestId": "api-request-id", "authorizer": {"claims": claims}},
    )

    response = invoke(service, event)

    assert response["statusCode"] == 401
    assert json.loads(response["body"])["error"]["code"] == "UNAUTHORIZED"
    publisher = get_container().event_publisher
    assert isinstance(publisher, InMemoryEventPublisher)
    assert publisher.events == []


def test_local_mode_without_claims_needs_no_token() -> None:
    event = api_event('{"a": 6, "b": 2}', requestContext={"requestId": "api-request-id"})

    assert invoke("calc-add", event)["statusCode"] == 200


def test_deployed_api_service_without_app_client_id_fails_at_cold_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("EVENT_PUBLISHER", "eventbridge")
    monkeypatch.setenv("EVENT_BUS_NAME", "bus")
    monkeypatch.setenv("ERROR_NOTIFIER", "eventbridge")
    monkeypatch.delenv("COGNITO_APP_CLIENT_ID")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "x")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")

    with pytest.raises(ConfigurationError, match="COGNITO_APP_CLIENT_ID"):
        load_handler("calc-add")


def test_calc_div_by_zero() -> None:
    response = invoke("calc-div", api_event('{"a": 6, "b": 0}'))

    assert response["statusCode"] == 400
    assert json.loads(response["body"])["error"]["code"] == "DIVISION_BY_ZERO"


def test_history_writer_and_reader_share_the_repository() -> None:
    message = {
        "calculation_id": "00000000-0000-0000-0000-000000000001",
        "operation": "add",
        "operand_a": "1",
        "operand_b": "2",
        "result": "3",
        "occurred_at": "2026-01-01T12:00:00+00:00",
    }
    written = invoke(
        "history-writer",
        {"Records": [{"messageId": "m1", "body": json.dumps({"detail": message})}]},
    )
    listed = invoke("history-reader", api_event(queryStringParameters={"limit": "5"}))

    assert written == {"batchItemFailures": []}
    assert [item["result"] for item in json.loads(listed["body"])["items"]] == ["3"]

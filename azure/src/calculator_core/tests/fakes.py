"""Test doubles for the ports. They live in tests/, not in production code."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from calculator_core.application.errors import InfrastructureError
from calculator_core.domain.events import DomainEvent

FIXED_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
FIXED_ID = UUID("12345678-1234-5678-1234-567812345678")
TEST_APP_CLIENT_ID = "test-app-client-id"


class FixedClock:
    def __init__(self, now: datetime = FIXED_NOW) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class FixedIdGenerator:
    def __init__(self, value: UUID = FIXED_ID) -> None:
        self._value = value

    def new_id(self) -> UUID:
        return self._value


class FailingPublisher:
    def publish(self, event: DomainEvent) -> None:
        raise InfrastructureError("EventBridge is down")


class FakeLambdaContext:
    function_name = "oecalc-test-fn"
    function_version = "$LATEST"
    memory_limit_in_mb = 256
    invoked_function_arn = "arn:aws:lambda:us-east-1:111122223333:function:oecalc-test-fn"
    aws_request_id = "lambda-request-id"

    def get_remaining_time_in_millis(self) -> int:
        return 10_000


def valid_claims(**overrides: str) -> dict[str, str]:
    """Claims of an ID token issued for the test app client."""
    return {"token_use": "id", "aud": TEST_APP_CLIENT_ID, "sub": "user-1", **overrides}


def api_event(body: str | None = None, **overrides: Any) -> dict[str, Any]:
    """Minimal API Gateway REST (AWS_PROXY) event, authorized with valid claims."""
    event: dict[str, Any] = {
        "body": body,
        "isBase64Encoded": False,
        "queryStringParameters": None,
        "requestContext": {
            "requestId": "api-request-id",
            "authorizer": {"claims": valid_claims()},
        },
    }
    event.update(overrides)
    return event

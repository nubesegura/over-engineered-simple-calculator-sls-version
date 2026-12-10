"""AWS adapters against botocore Stubber: checks the exact request without touching AWS."""

import json
from decimal import Decimal

import boto3
import pytest
from botocore.stub import ANY, Stubber

from calculator_core.adapters.outbound.events.eventbridge_publisher import EventBridgePublisher
from calculator_core.adapters.outbound.notifications.cloud_notifiers import (
    EventBridgeErrorNotifier,
    SnsErrorNotifier,
)
from calculator_core.application.errors import InfrastructureError
from calculator_core.application.ports.outbound import InternalErrorReport
from calculator_core.domain.events import CalculationPerformed
from tests.fakes import FIXED_ID, FIXED_NOW

REGION = "us-east-1"
EVENT = CalculationPerformed(
    calculation_id=FIXED_ID,
    operation="div",
    operand_a=Decimal("10"),
    operand_b=Decimal("0.5"),
    result=Decimal("2E+1"),
    occurred_at=FIXED_NOW,
    correlation_id="corr-1",
)
REPORT = InternalErrorReport(
    service="calc-add",
    environment="dev",
    error_type="InfrastructureError",
    error_message="boom",
    correlation_id="req-1",
)


def _client(service: str) -> boto3.client:
    return boto3.client(
        service, region_name=REGION, aws_access_key_id="x", aws_secret_access_key="x"
    )


def test_eventbridge_publisher_sends_the_contract() -> None:
    client = _client("events")
    detail = {
        "schema_version": "1.0",
        "calculation_id": str(FIXED_ID),
        "operation": "div",
        "operand_a": "10",
        "operand_b": "0.5",
        "result": "20",
        "occurred_at": FIXED_NOW.isoformat(),
        "correlation_id": "corr-1",
    }
    with Stubber(client) as stub:
        stub.add_response(
            "put_events",
            {"FailedEntryCount": 0, "Entries": [{"EventId": "1"}]},
            {
                "Entries": [
                    {
                        "Source": "calculator.core",
                        "DetailType": "CalculationPerformed",
                        "Detail": json.dumps(detail),
                        "EventBusName": "bus",
                    }
                ]
            },
        )
        EventBridgePublisher("bus", client).publish(EVENT)
        stub.assert_no_pending_responses()


def test_eventbridge_publisher_raises_when_entry_is_rejected() -> None:
    client = _client("events")
    with Stubber(client) as stub:
        stub.add_response(
            "put_events",
            {"FailedEntryCount": 1, "Entries": [{"ErrorCode": "X", "ErrorMessage": "nope"}]},
        )
        with pytest.raises(InfrastructureError, match="rejected"):
            EventBridgePublisher("bus", client).publish(EVENT)


def test_eventbridge_publisher_wraps_client_errors() -> None:
    client = _client("events")
    with Stubber(client) as stub:
        stub.add_client_error("put_events", "AccessDeniedException")
        with pytest.raises(InfrastructureError):
            EventBridgePublisher("bus", client).publish(EVENT)


def test_eventbridge_error_notifier_matches_terraform_rule() -> None:
    client = _client("events")
    with Stubber(client) as stub:
        stub.add_response(
            "put_events",
            {"FailedEntryCount": 0, "Entries": [{"EventId": "1"}]},
            {
                "Entries": [
                    {
                        "Source": "calculator.errors",
                        "DetailType": "InternalErrorOccurred",
                        "Detail": ANY,
                        "EventBusName": "bus",
                    }
                ]
            },
        )
        EventBridgeErrorNotifier("bus", client).notify(REPORT)
        stub.assert_no_pending_responses()


def test_notifiers_never_raise(caplog: pytest.LogCaptureFixture) -> None:
    events, sns = _client("events"), _client("sns")
    with Stubber(events) as events_stub, Stubber(sns) as sns_stub:
        events_stub.add_client_error("put_events", "ThrottlingException")
        sns_stub.add_client_error("publish", "AuthorizationError")

        EventBridgeErrorNotifier("bus", events).notify(REPORT)
        SnsErrorNotifier("arn:aws:sns:us-east-1:111122223333:t", sns).notify(REPORT)

    assert caplog.text.count("ERROR_NOTIFIER_FAILED") == 2


def test_sns_notifier_message() -> None:
    client = _client("sns")
    with Stubber(client) as stub:
        stub.add_response(
            "publish",
            {"MessageId": "1"},
            {
                "TopicArn": "arn:aws:sns:us-east-1:111122223333:t",
                "Subject": "Internal error in calc-add [dev]",
                "Message": ANY,
            },
        )
        SnsErrorNotifier("arn:aws:sns:us-east-1:111122223333:t", client).notify(REPORT)
        stub.assert_no_pending_responses()

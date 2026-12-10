import json
import logging
from typing import Any

import boto3

from calculator_core.application.ports.outbound import InternalErrorReport

logger = logging.getLogger(__name__)

# Must match the event_pattern of the `internal-errors` rule (modules/messaging).
ERROR_EVENT_SOURCE = "calculator.errors"
ERROR_DETAIL_TYPE = "InternalErrorOccurred"

# Stable marker for a CloudWatch metric filter: detects when the notification itself
# fails (an ErrorNotifier must never break the flow, it only logs).
NOTIFIER_FAILURE_MARKER = "ERROR_NOTIFIER_FAILED"


class EventBridgeErrorNotifier:
    def __init__(self, bus_name: str, client: Any | None = None) -> None:
        self.bus_name = bus_name
        self.client = client or boto3.client("events")

    def notify(self, error: InternalErrorReport) -> None:
        try:
            response = self.client.put_events(
                Entries=[
                    {
                        "Source": ERROR_EVENT_SOURCE,
                        "DetailType": ERROR_DETAIL_TYPE,
                        "Detail": json.dumps(_to_detail(error)),
                        "EventBusName": self.bus_name,
                    }
                ]
            )
            if response.get("FailedEntryCount", 0) > 0:
                logger.error("%s: EventBridge rejected entry %s", NOTIFIER_FAILURE_MARKER, response)
        except Exception:
            logger.exception("%s: could not publish to EventBridge", NOTIFIER_FAILURE_MARKER)


class SnsErrorNotifier:
    def __init__(self, topic_arn: str, client: Any | None = None) -> None:
        self.topic_arn = topic_arn
        self.client = client or boto3.client("sns")

    def notify(self, error: InternalErrorReport) -> None:
        try:
            self.client.publish(
                TopicArn=self.topic_arn,
                # SNS limits the Subject to 100 characters.
                Subject=f"Internal error in {error.service} [{error.environment}]"[:100],
                Message=_to_text(error),
            )
        except Exception:
            logger.exception("%s: could not publish to SNS", NOTIFIER_FAILURE_MARKER)


def _to_detail(error: InternalErrorReport) -> dict[str, Any]:
    return {
        "service": error.service,
        "environment": error.environment,
        "error_type": error.error_type,
        "error_message": error.error_message,
        "correlation_id": error.correlation_id,
    }


def _to_text(error: InternalErrorReport) -> str:
    return (
        "INTERNAL ERROR REPORT\n"
        "---------------------\n"
        f"Service: {error.service}\n"
        f"Environment: {error.environment}\n"
        f"Correlation ID: {error.correlation_id}\n"
        f"Error type: {error.error_type}\n\n"
        f"Error message:\n{error.error_message}"
    )

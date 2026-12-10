import json
from dataclasses import fields
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from calculator_core.adapters.serialization import decimal_to_str
from calculator_core.application.errors import InfrastructureError
from calculator_core.domain.events import DomainEvent

# Must match the event_pattern of the EventBridge rules in Terraform.
EVENT_SOURCE = "calculator.core"


class EventBridgePublisher:
    def __init__(self, bus_name: str, client: Any | None = None) -> None:
        self.bus_name = bus_name
        self.client = client or boto3.client("events")

    def publish(self, event: DomainEvent) -> None:
        try:
            response = self.client.put_events(
                Entries=[
                    {
                        "Source": EVENT_SOURCE,
                        "DetailType": type(event).__name__,
                        "Detail": json.dumps(to_detail(event)),
                        "EventBusName": self.bus_name,
                    }
                ]
            )
        except (BotoCoreError, ClientError) as error:
            raise InfrastructureError("Failed to publish event to EventBridge", error) from error

        # put_events does NOT raise when an entry is rejected: it has to be checked.
        if response.get("FailedEntryCount", 0) > 0:
            entry = response["Entries"][0]
            raise InfrastructureError(
                f"EventBridge rejected event: {entry.get('ErrorCode')} {entry.get('ErrorMessage')}"
            )


def to_detail(event: DomainEvent) -> dict[str, Any]:
    """Convert the domain event into the JSON `detail` of the EventBridge contract."""
    return {field.name: _to_json_value(getattr(event, field.name)) for field in fields(event)}


def _to_json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return decimal_to_str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value

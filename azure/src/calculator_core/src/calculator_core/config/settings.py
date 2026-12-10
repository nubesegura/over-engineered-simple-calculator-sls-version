"""Configuration read from environment variables (set by Terraform on each Lambda).

The defaults run everything locally with in-memory adapters. Which variables are
required is validated in the container, only for the adapters the Lambda actually uses;
local adapters are rejected when ENVIRONMENT is not "local".
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass

LOCAL_ENVIRONMENT = "local"

# Which implementation answers. A constant of this repository, not an environment variable.
BACKEND_NAME = "sls"


@dataclass(frozen=True)
class Settings:
    service_name: str = "local"
    environment: str = LOCAL_ENVIRONMENT
    aws_region: str = "us-east-1"
    cors_allow_origin: str = "*"
    cognito_app_client_id: str = ""  # required by API-facing handlers outside local

    event_publisher: str = "in_memory"  # eventbridge | in_memory
    event_bus_name: str = ""

    error_notifier: str = "logging"  # eventbridge | sns | logging
    error_topic_arn: str = ""

    repository_backend: str = "in_memory"  # dynamodb | in_memory
    history_table_name: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        return cls(
            service_name=env.get("SERVICE_NAME", cls.service_name),
            environment=env.get("ENVIRONMENT", cls.environment),
            aws_region=env.get("AWS_REGION", cls.aws_region),
            cors_allow_origin=env.get("CORS_ALLOW_ORIGIN", cls.cors_allow_origin),
            cognito_app_client_id=env.get("COGNITO_APP_CLIENT_ID", cls.cognito_app_client_id),
            event_publisher=env.get("EVENT_PUBLISHER", cls.event_publisher),
            event_bus_name=env.get("EVENT_BUS_NAME", cls.event_bus_name),
            error_notifier=env.get("ERROR_NOTIFIER", cls.error_notifier),
            error_topic_arn=env.get("ERROR_TOPIC_ARN", cls.error_topic_arn),
            repository_backend=env.get("REPOSITORY_BACKEND", cls.repository_backend),
            history_table_name=env.get("HISTORY_TABLE_NAME", cls.history_table_name),
        )

import pytest

from calculator_core.adapters.outbound.events.eventbridge_publisher import EventBridgePublisher
from calculator_core.adapters.outbound.events.in_memory_publisher import InMemoryEventPublisher
from calculator_core.adapters.outbound.notifications.cloud_notifiers import SnsErrorNotifier
from calculator_core.adapters.outbound.notifications.logging_error_notifier import (
    LoggingErrorNotifier,
)
from calculator_core.adapters.outbound.persistence.dynamodb_repository import (
    DynamoDbCalculationRepository,
)
from calculator_core.adapters.outbound.persistence.in_memory_repository import (
    InMemoryCalculationRepository,
)
from calculator_core.config.container import ConfigurationError, Container
from calculator_core.config.settings import Settings

TERRAFORM_ENV = {
    # Same variables as environments/common/lambda-service*.hcl
    "ENVIRONMENT": "dev",
    "SERVICE_NAME": "history-writer",
    "EVENT_PUBLISHER": "eventbridge",
    "EVENT_BUS_NAME": "evb-useast2-oecalc-dev",
    "ERROR_NOTIFIER": "sns",
    "ERROR_TOPIC_ARN": "arn:aws:sns:us-east-2:111122223333:sns-useast2-oecalc-internal-errors-dev",
    "REPOSITORY_BACKEND": "dynamodb",
    "HISTORY_TABLE_NAME": "tb-useast2-oecalc-history-dev",
    "COGNITO_APP_CLIENT_ID": "test-app-client-id",
    "AWS_REGION": "us-east-2",
}


@pytest.fixture(autouse=True)
def fake_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "x")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")


def test_terraform_environment_selects_cloud_adapters() -> None:
    container = Container(Settings.from_env(TERRAFORM_ENV))

    assert isinstance(container.event_publisher, EventBridgePublisher)
    assert isinstance(container.error_notifier, SnsErrorNotifier)
    assert isinstance(container.repository, DynamoDbCalculationRepository)
    assert container.repository.table_name == TERRAFORM_ENV["HISTORY_TABLE_NAME"]


@pytest.mark.parametrize(
    ("overrides", "attribute"),
    [
        ({"EVENT_BUS_NAME": ""}, "event_publisher"),
        ({"EVENT_PUBLISHER": "kafka"}, "event_publisher"),
        ({"ERROR_TOPIC_ARN": ""}, "error_notifier"),
        ({"ERROR_NOTIFIER": "pager"}, "error_notifier"),
        ({"REPOSITORY_BACKEND": "mongo"}, "repository"),
        ({"HISTORY_TABLE_NAME": ""}, "repository"),
    ],
)
def test_misconfiguration_fails_fast(overrides: dict[str, str], attribute: str) -> None:
    container = Container(Settings.from_env({**TERRAFORM_ENV, **overrides}))
    with pytest.raises(ConfigurationError):
        getattr(container, attribute)


@pytest.mark.parametrize("attribute", ["event_publisher", "error_notifier", "repository"])
def test_local_adapters_outside_local_fail_fast(attribute: str) -> None:
    # A deployed Lambda missing e.g. ERROR_NOTIFIER must not silently fall back to logging.
    container = Container(Settings.from_env({"ENVIRONMENT": "prod"}))
    with pytest.raises(ConfigurationError, match="only allowed when ENVIRONMENT='local'"):
        getattr(container, attribute)


def test_local_adapters_are_allowed_locally() -> None:
    container = Container(Settings.from_env({}))

    assert isinstance(container.event_publisher, InMemoryEventPublisher)
    assert isinstance(container.error_notifier, LoggingErrorNotifier)
    assert isinstance(container.repository, InMemoryCalculationRepository)


def test_api_config_reads_the_app_client_id() -> None:
    container = Container(Settings.from_env(TERRAFORM_ENV))

    assert container.api_config.cognito_app_client_id == "test-app-client-id"


@pytest.mark.parametrize("value", [None, ""])
def test_api_config_requires_the_app_client_id_outside_local(value: str | None) -> None:
    env = {key: item for key, item in TERRAFORM_ENV.items() if key != "COGNITO_APP_CLIENT_ID"}
    if value is not None:
        env["COGNITO_APP_CLIENT_ID"] = value
    container = Container(Settings.from_env(env))

    with pytest.raises(ConfigurationError, match="COGNITO_APP_CLIENT_ID"):
        _ = container.api_config


def test_api_config_app_client_id_is_optional_locally() -> None:
    container = Container(Settings.from_env({}))

    assert container.api_config.cognito_app_client_id == ""


def test_history_writer_does_not_need_the_app_client_id() -> None:
    env = {key: item for key, item in TERRAFORM_ENV.items() if key != "COGNITO_APP_CLIENT_ID"}

    assert Container(Settings.from_env(env)).history_writer() is not None

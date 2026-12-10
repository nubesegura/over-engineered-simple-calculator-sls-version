from calculator_core.config.container import Container
from calculator_core.config.settings import BACKEND_NAME, Settings


def test_backend_name_is_a_lowercase_constant_of_the_repository() -> None:
    assert BACKEND_NAME == "sls"
    assert BACKEND_NAME.lower() == BACKEND_NAME


def test_container_gives_the_backend_name_to_the_api_adapters() -> None:
    assert Container(Settings()).api_config.backend_name == BACKEND_NAME

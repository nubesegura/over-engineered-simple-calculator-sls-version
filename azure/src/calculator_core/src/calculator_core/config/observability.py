import logging

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging.utils import copy_config_to_registered_loggers

LIBRARY_LOGGER = "calculator_core"


def configure_library_logging(logger: Logger) -> None:
    """Make the `calculator_core` logs (which use standard `logging` so they don't depend
    on Powertools) come out as JSON with the same format and correlation id as the handler.
    """
    logging.getLogger(LIBRARY_LOGGER)  # Registers the package root logger.
    copy_config_to_registered_loggers(source_logger=logger, include={LIBRARY_LOGGER})

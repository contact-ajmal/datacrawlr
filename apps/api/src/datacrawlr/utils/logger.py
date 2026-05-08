"""Structured logging with structlog.

Pretty console output in development; JSON in every other environment so
log aggregators (Loki, Datadog, CloudWatch) can parse fields directly.

Usage::

    from datacrawlr.utils.logger import get_logger

    log = get_logger(__name__)
    log.info("crawl_started", source="huggingface", connector_name="hf")

    # Bind context once and re-use:
    bound = log.bind(source="zenodo", dataset_id="zenodo:12345")
    bound.warning("rate_limited", retry_after=30)
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog
from structlog.types import Processor

from datacrawlr.settings import get_settings

_configured = False


def _configure() -> None:
    global _configured
    if _configured:
        return

    settings = get_settings()
    level = getattr(logging, settings.log_level)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
        force=True,
    )

    shared_processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if settings.is_development:
        renderer: Processor = structlog.dev.ConsoleRenderer(colors=sys.stdout.isatty())
    else:
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(name: str | None = None, **initial_context: Any) -> Any:
    """Return a structlog logger, optionally pre-bound with context.

    Common bound keys: ``source``, ``connector_name``, ``dataset_id``.

    The return type is ``Any`` because structlog's filtering wrapper class
    is dynamically generated and does not match ``BoundLogger`` statically.
    """
    _configure()
    logger = structlog.get_logger(name) if name else structlog.get_logger()
    if initial_context:
        logger = logger.bind(**initial_context)
    return logger

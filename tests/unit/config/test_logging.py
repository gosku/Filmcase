"""
Tests for the error log sink wiring in ``src.config.settings.LOGGING``.

These guard the routing that the Logging page's Errors tab depends on: errors
must reach ``logs/errors.jsonl`` as JSON lines carrying a traceback, without
polluting the info events file.
"""
from __future__ import annotations

import json
import logging
import sys
from typing import Any, cast

from django.conf import settings


def _logging() -> dict[str, Any]:
    # settings.LOGGING is typed as a bare object by django-stubs; the shape is
    # our own, so narrow it for indexing.
    return cast("dict[str, Any]", settings.LOGGING)


def _build_json_errors_formatter() -> logging.Formatter:
    """
    Instantiate the ``json_errors`` formatter exactly as ``dictConfig`` would,
    so the test exercises the configured processor chain without touching the
    process-wide logging configuration.
    """
    config = _logging()["formatters"]["json_errors"]
    factory = config["()"]
    formatter: logging.Formatter = factory(
        processor=config["processor"],
        foreign_pre_chain=config["foreign_pre_chain"],
    )
    return formatter


def _error_record() -> logging.LogRecord:
    try:
        raise ValueError("boom")
    except ValueError:
        return logging.LogRecord(
            name="src.domain.images.operations",
            level=logging.ERROR,
            pathname=__file__,
            lineno=10,
            msg="Unable to process the image",
            args=(),
            exc_info=sys.exc_info(),
        )


class TestJsonErrorsFormatter:
    def test_renders_a_stdlib_error_record_as_a_json_line_with_a_traceback(self) -> None:
        formatted = _build_json_errors_formatter().format(_error_record())

        data = json.loads(formatted)
        assert data["level"] == "error"
        assert data["logger"] == "src.domain.images.operations"
        assert data["event"] == "Unable to process the image"
        assert "timestamp" in data
        assert "Traceback (most recent call last)" in data["exception"]
        assert "ValueError: boom" in data["exception"]


class TestErrorSinkRouting:
    def test_errors_handler_writes_jsonl_at_error_level(self) -> None:
        handler = _logging()["handlers"]["errors_file"]
        assert handler["filename"].name == "errors.jsonl"
        assert handler["level"] == "ERROR"
        assert handler["formatter"] == "json_errors"

    def test_root_routes_errors_to_the_errors_file(self) -> None:
        root = _logging()["root"]
        assert "errors_file" in root["handlers"]
        # The root level stays at WARNING (the stdlib default) so app-wide
        # warnings are not suppressed; the errors_file handler is ERROR-level.
        assert root["level"] == "WARNING"
        assert _logging()["handlers"]["errors_file"]["level"] == "ERROR"

    def test_unhandled_request_errors_go_to_the_errors_file_not_the_events_file(self) -> None:
        request_logger = _logging()["loggers"]["django.request"]
        assert "errors_file" in request_logger["handlers"]
        assert "file" not in request_logger["handlers"]

    def test_events_file_stays_info_only(self) -> None:
        # Events keep their own file; the error routing must not touch it.
        assert _logging()["loggers"]["events"]["handlers"] == ["file", "console"]

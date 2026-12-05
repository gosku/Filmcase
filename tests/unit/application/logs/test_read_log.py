from unittest.mock import patch

from src.application.usecases.logs.read_error_log import read_error_log
from src.application.usecases.logs.read_event_log import read_event_log
from src.domain.logs.dataclasses import ErrorLogPage, EventLogPage

_EVENTS = "src.application.usecases.logs.read_event_log"
_ERRORS = "src.application.usecases.logs.read_error_log"


class TestReadEventLog:
    def test_reads_with_the_configured_page_size_and_returns_the_domain_page(self) -> None:
        page = EventLogPage(entries=(), cursor=42)
        with (
            patch(f"{_EVENTS}.settings_queries.get_logging_page_size", return_value=500) as size,
            patch(f"{_EVENTS}.domain_queries.read_events", return_value=page) as read,
        ):
            result = read_event_log()

        assert result is page
        size.assert_called_once_with()
        read.assert_called_once_with(limit=500, after_offset=None)

    def test_passes_the_after_offset_through(self) -> None:
        with (
            patch(f"{_EVENTS}.settings_queries.get_logging_page_size", return_value=120),
            patch(f"{_EVENTS}.domain_queries.read_events", return_value=EventLogPage((), 0)) as read,
        ):
            read_event_log(after_offset=99)

        read.assert_called_once_with(limit=120, after_offset=99)


class TestReadErrorLog:
    def test_reads_with_the_configured_page_size_and_returns_the_domain_page(self) -> None:
        page = ErrorLogPage(entries=(), cursor=7)
        with (
            patch(f"{_ERRORS}.settings_queries.get_logging_page_size", return_value=500) as size,
            patch(f"{_ERRORS}.domain_queries.read_errors", return_value=page) as read,
        ):
            result = read_error_log()

        assert result is page
        size.assert_called_once_with()
        read.assert_called_once_with(limit=500, after_offset=None)

    def test_passes_the_after_offset_through(self) -> None:
        with (
            patch(f"{_ERRORS}.settings_queries.get_logging_page_size", return_value=120),
            patch(f"{_ERRORS}.domain_queries.read_errors", return_value=ErrorLogPage((), 0)) as read,
        ):
            read_error_log(after_offset=99)

        read.assert_called_once_with(limit=120, after_offset=99)

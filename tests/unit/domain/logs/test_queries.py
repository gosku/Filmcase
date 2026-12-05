import datetime

from src.domain.logs import queries

_EVENT_LINE = (
    '{"event_type": "recipe.created", "recipe_id": 57, "recipe_name": "Kodak Portra 400", '
    '"event": "recipe.created", "level": "info", "timestamp": "2026-12-04T23:28:15.409594Z", '
    '"logger": "events"}'
)

_ERROR_LINE = (
    '{"event": "Unable to process the image", "level": "error", '
    '"logger": "src.domain.images.operations", "timestamp": "2026-12-04T23:30:00Z", '
    '"exception": "Traceback (most recent call last):\\n  File \\"ops.py\\", line 9\\n'
    'src.domain.recipes.parsing.InvalidFujifilmRecipeData: bad token"}'
)


class TestParseTimestamp:
    def test_parses_a_utc_z_suffix_into_an_aware_datetime(self) -> None:
        parsed = queries._parse_timestamp("2026-12-04T23:28:15.409594Z")

        assert parsed == datetime.datetime(2026, 12, 4, 23, 28, 15, 409594, tzinfo=datetime.timezone.utc)

    def test_attaches_utc_to_a_naive_timestamp(self) -> None:
        parsed = queries._parse_timestamp("2026-12-04T23:28:15")

        assert parsed is not None
        assert parsed.tzinfo is datetime.timezone.utc

    def test_returns_none_for_a_non_string(self) -> None:
        assert queries._parse_timestamp(None) is None

    def test_returns_none_for_unparseable_text(self) -> None:
        assert queries._parse_timestamp("not-a-timestamp") is None


class TestExceptionTypeFromTraceback:
    def test_takes_the_bare_class_name_from_a_dotted_final_line(self) -> None:
        traceback = "Traceback ...\nsrc.domain.recipes.parsing.InvalidFujifilmRecipeData: bad token"

        assert queries._exception_type_from_traceback(traceback) == "InvalidFujifilmRecipeData"

    def test_handles_a_final_line_without_a_message(self) -> None:
        assert queries._exception_type_from_traceback("Traceback ...\nValueError") == "ValueError"

    def test_is_empty_when_there_is_no_traceback(self) -> None:
        assert queries._exception_type_from_traceback("") == ""


class TestParseEventLine:
    def test_splits_the_payload_from_the_structural_keys(self) -> None:
        entry = queries._parse_event_line(_EVENT_LINE)

        assert entry is not None
        assert entry.event_type == "recipe.created"
        assert entry.level == "info"
        assert entry.timestamp.tzinfo is not None
        # The meta keys the logger stamps on every line are stripped.
        assert entry.data == {"recipe_id": 57, "recipe_name": "Kodak Portra 400"}

    def test_rejects_a_line_without_an_event_type(self) -> None:
        assert queries._parse_event_line('{"level": "info", "timestamp": "2026-12-04T23:28:15Z"}') is None

    def test_rejects_a_line_without_a_timestamp(self) -> None:
        assert queries._parse_event_line('{"event_type": "recipe.created"}') is None

    def test_rejects_malformed_json(self) -> None:
        assert queries._parse_event_line("{not json") is None

    def test_rejects_a_non_object_line(self) -> None:
        assert queries._parse_event_line("[1, 2, 3]") is None


class TestParseErrorLine:
    def test_extracts_the_message_logger_and_exception_type(self) -> None:
        entry = queries._parse_error_line(_ERROR_LINE)

        assert entry is not None
        assert entry.message == "Unable to process the image"
        assert entry.logger == "src.domain.images.operations"
        assert entry.exception_type == "InvalidFujifilmRecipeData"
        assert "Traceback (most recent call last)" in entry.traceback
        assert entry.level == "error"

    def test_keeps_an_error_logged_without_an_exception(self) -> None:
        entry = queries._parse_error_line(
            '{"event": "Something failed", "level": "error", "logger": "x", '
            '"timestamp": "2026-12-04T23:30:00Z"}'
        )

        assert entry is not None
        assert entry.message == "Something failed"
        assert entry.traceback == ""
        assert entry.exception_type == ""

    def test_rejects_a_line_without_a_timestamp(self) -> None:
        assert queries._parse_error_line('{"event": "boom", "level": "error"}') is None

    def test_rejects_malformed_json(self) -> None:
        assert queries._parse_error_line("nonsense") is None

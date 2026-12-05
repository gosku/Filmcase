"""
Filesystem-backed tests for the log-reading queries. They write JSONL files to a
temporary LOG_DIR and read them back, so they are integration tests by the
project's taxonomy even though no database is involved.
"""
from pathlib import Path

from django.test import override_settings

from src.domain.logs import queries


def _write(path: Path, *lines: str) -> int:
    """Write *lines* as a JSONL file and return its byte size."""
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path.stat().st_size


def _event(event_type: str, *, ts: str, **data: object) -> str:
    import json

    return json.dumps({"event_type": event_type, "event": event_type, "level": "info", "timestamp": ts, **data})


def _error(message: str, *, ts: str, exception: str = "") -> str:
    import json

    payload: dict[str, object] = {"event": message, "level": "error", "logger": "src.app", "timestamp": ts}
    if exception:
        payload["exception"] = exception
    return json.dumps(payload)


class TestReadEvents:
    def test_returns_entries_newest_first(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "events.jsonl",
            _event("recipe.created", ts="2026-12-04T10:00:00Z", recipe_id=1),
            _event("image.rating.set", ts="2026-12-04T10:05:00Z", image_id=2),
        )
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=500)

        assert [entry.event_type for entry in page.entries] == ["image.rating.set", "recipe.created"]

    def test_tails_only_the_most_recent_limit_entries(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "events.jsonl",
            *[_event("recipe.created", ts=f"2026-12-04T10:00:0{n}Z", recipe_id=n) for n in range(5)],
        )
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=2)

        assert [entry.data["recipe_id"] for entry in page.entries] == [4, 3]

    def test_missing_file_is_an_empty_page_with_a_zero_cursor(self, tmp_path: Path) -> None:
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=500)

        assert page.entries == ()
        assert page.cursor == 0

    def test_skips_malformed_lines(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "events.jsonl",
            _event("recipe.created", ts="2026-12-04T10:00:00Z", recipe_id=1),
            "{ this is not json",
            _event("recipe.removed", ts="2026-12-04T10:01:00Z", recipe_id=1),
        )
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=500)

        assert [entry.event_type for entry in page.entries] == ["recipe.removed", "recipe.created"]

    def test_cursor_is_the_end_of_file_offset(self, tmp_path: Path) -> None:
        size = _write(tmp_path / "events.jsonl", _event("recipe.created", ts="2026-12-04T10:00:00Z"))
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=500)

        assert page.cursor == size

    def test_after_offset_returns_only_the_appended_lines(self, tmp_path: Path) -> None:
        path = tmp_path / "events.jsonl"
        first_size = _write(path, _event("recipe.created", ts="2026-12-04T10:00:00Z", recipe_id=1))
        _write(
            path,
            _event("recipe.created", ts="2026-12-04T10:00:00Z", recipe_id=1),
            _event("image.rating.set", ts="2026-12-04T10:05:00Z", image_id=2),
        )
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=500, after_offset=first_size)

        assert [entry.event_type for entry in page.entries] == ["image.rating.set"]
        assert page.cursor == path.stat().st_size

    def test_after_offset_past_the_end_rereads_from_the_start(self, tmp_path: Path) -> None:
        # The file was truncated or rotated since the cursor was taken.
        path = tmp_path / "events.jsonl"
        _write(path, _event("recipe.created", ts="2026-12-04T10:00:00Z", recipe_id=1))
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_events(limit=500, after_offset=10_000)

        assert [entry.event_type for entry in page.entries] == ["recipe.created"]


class TestReadErrors:
    def test_returns_errors_newest_first_with_tracebacks(self, tmp_path: Path) -> None:
        _write(
            tmp_path / "errors.jsonl",
            _error("First", ts="2026-12-04T10:00:00Z", exception="Traceback ...\nValueError: a"),
            _error(
                "Second",
                ts="2026-12-04T10:05:00Z",
                exception="Traceback ...\nsrc.domain.recipes.parsing.InvalidFujifilmRecipeData: b",
            ),
        )
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_errors(limit=500)

        assert [entry.message for entry in page.entries] == ["Second", "First"]
        assert page.entries[0].exception_type == "InvalidFujifilmRecipeData"
        assert page.entries[1].exception_type == "ValueError"

    def test_after_offset_returns_only_appended_errors(self, tmp_path: Path) -> None:
        path = tmp_path / "errors.jsonl"
        first_size = _write(path, _error("First", ts="2026-12-04T10:00:00Z"))
        _write(
            path,
            _error("First", ts="2026-12-04T10:00:00Z"),
            _error("Second", ts="2026-12-04T10:05:00Z"),
        )
        with override_settings(LOG_DIR=tmp_path):
            page = queries.read_errors(limit=500, after_offset=first_size)

        assert [entry.message for entry in page.entries] == ["Second"]

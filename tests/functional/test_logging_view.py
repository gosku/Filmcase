import json
from pathlib import Path

PAGE_URL = "/settings/logging/"
EVENTS_STREAM_URL = "/settings/logging/events/stream/"
ERRORS_STREAM_URL = "/settings/logging/errors/stream/"


def _write(path: Path, *objects: dict) -> int:
    path.write_text("".join(json.dumps(obj) + "\n" for obj in objects), encoding="utf-8")
    return path.stat().st_size


def _event(event_type: str, ts: str, **data: object) -> dict:
    return {"event_type": event_type, "event": event_type, "level": "info", "timestamp": ts, **data}


def _error(message: str, ts: str, exception: str = "", logger: str = "src.app") -> dict:
    payload: dict = {"event": message, "level": "error", "logger": logger, "timestamp": ts}
    if exception:
        payload["exception"] = exception
    return payload


class TestLoggingPage:
    def test_get_renders_events_and_errors_from_the_files(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path
        _write(
            tmp_path / "events.jsonl",
            _event("recipe.created", "2026-12-04T10:00:00Z", recipe_id=57, recipe_name="Kodak Portra 400"),
        )
        _write(
            tmp_path / "errors.jsonl",
            _error(
                "Unable to process the image",
                "2026-12-04T10:01:00Z",
                exception="Traceback (most recent call last):\n  File x\nValueError: boom",
            ),
        )

        response = client.get(PAGE_URL)

        assert response.status_code == 200
        body = response.content.decode()
        # Event with its payload rendered as chips.
        assert "recipe.created" in body
        assert "Kodak Portra 400" in body
        # Error with its exception type and traceback.
        assert "ValueError" in body
        assert "Traceback (most recent call last)" in body
        # The Logging tab is highlighted in the settings sidebar.
        assert "settings-nav__item--active" in body
        assert ">Logging</a>" in body

    def test_event_type_filter_lists_each_type_once(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path
        _write(
            tmp_path / "events.jsonl",
            _event("recipe.created", "2026-12-04T10:00:00Z"),
            _event("image.rating.set", "2026-12-04T10:01:00Z"),
            _event("recipe.created", "2026-12-04T10:02:00Z"),
        )

        body = client.get(PAGE_URL).content.decode()

        assert '<option value="image.rating.set">' in body
        assert body.count('<option value="recipe.created">') == 1

    def test_missing_files_render_an_empty_page(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path

        response = client.get(PAGE_URL)

        assert response.status_code == 200

    def test_default_opens_the_events_tab(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path

        body = client.get(PAGE_URL).content.decode()

        assert 'data-panel="errors" hidden' in body
        assert 'data-panel="events" hidden' not in body

    def test_tab_query_opens_the_errors_tab(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path

        body = client.get(PAGE_URL + "?tab=errors").content.decode()

        assert 'data-panel="events" hidden' in body
        assert 'data-panel="errors" hidden' not in body


class TestEventStream:
    def test_returns_only_rows_after_the_cursor_and_advances_it(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path
        path = tmp_path / "events.jsonl"
        first_size = _write(path, _event("recipe.created", "2026-12-04T10:00:00Z", recipe_id=1))
        new_size = _write(
            path,
            _event("recipe.created", "2026-12-04T10:00:00Z", recipe_id=1),
            _event("image.rating.set", "2026-12-04T10:05:00Z", image_id=2),
        )

        body = client.get(EVENTS_STREAM_URL, {"after": first_size}).content.decode()

        assert "image.rating.set" in body
        assert "recipe.created" not in body
        # The poller's cursor is advanced out of band to the new end of file.
        assert 'id="events-cursor"' in body
        assert f'value="{new_size}"' in body


class TestErrorStream:
    def test_returns_only_cards_after_the_cursor(self, client, settings, tmp_path) -> None:
        settings.LOG_DIR = tmp_path
        path = tmp_path / "errors.jsonl"
        first_size = _write(path, _error("First", "2026-12-04T10:00:00Z"))
        _write(
            path,
            _error("First", "2026-12-04T10:00:00Z"),
            _error("Second", "2026-12-04T10:05:00Z", exception="Traceback ...\nKeyError: x"),
        )

        body = client.get(ERRORS_STREAM_URL, {"after": first_size}).content.decode()

        assert "Second" in body
        assert "First" not in body
        assert "KeyError" in body

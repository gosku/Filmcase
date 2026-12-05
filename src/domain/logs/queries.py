"""
Read access to the log files that back the Settings > Logging page.

The published events and the captured errors are each an append-only JSONL file
written by the handlers configured in ``settings.LOGGING``. These queries read a
bounded, most-recent window from a file and return typed entries, newest first,
alongside the end-of-file byte offset so a caller can poll for whatever has been
appended since.
"""
from __future__ import annotations

import datetime
import json
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from django.conf import settings as django_settings

from src.domain.logs.dataclasses import ErrorLogEntry, ErrorLogPage, EventLogEntry, EventLogPage

_T = TypeVar("_T")

# Keys the logger stamps on every line; everything else on an event line is the
# payload that identifies what happened.
_EVENT_META_KEYS = frozenset({"event", "event_type", "level", "timestamp", "logger"})


def read_events(*, limit: int, after_offset: int | None = None) -> EventLogPage:
    """
    Read up to *limit* of the most recent events, newest first.

    With *after_offset* given, read only the lines appended past that byte
    offset instead of the tail, for polling; the returned cursor is the file's
    new end-of-file offset either way.
    """
    entries, cursor = _read_entries(_events_path(), limit, after_offset, _parse_event_line)
    return EventLogPage(entries=tuple(entries), cursor=cursor)


def read_errors(*, limit: int, after_offset: int | None = None) -> ErrorLogPage:
    """
    Read up to *limit* of the most recent errors, newest first.

    *after_offset* behaves as it does for :func:`read_events`.
    """
    entries, cursor = _read_entries(_errors_path(), limit, after_offset, _parse_error_line)
    return ErrorLogPage(entries=tuple(entries), cursor=cursor)


def _events_path() -> Path:
    return Path(django_settings.LOG_DIR) / "events.jsonl"


def _errors_path() -> Path:
    return Path(django_settings.LOG_DIR) / "errors.jsonl"


def _read_entries(
    path: Path,
    limit: int,
    after_offset: int | None,
    parse: Callable[[str], _T | None],
) -> tuple[list[_T], int]:
    """
    Read raw lines from *path*, parse them with *parse*, and return the parsed
    entries newest first together with the file's end-of-file byte offset.

    An absent file is empty with a zero cursor. Lines *parse* rejects (malformed
    JSON, or not of the expected shape) are skipped rather than failing the read.
    """
    if not path.exists():
        return [], 0

    size = path.stat().st_size
    if after_offset is None:
        raw_lines = _tail_lines(path, limit)
    else:
        raw_lines = _lines_after(path, after_offset, size)
        if len(raw_lines) > limit:
            raw_lines = raw_lines[-limit:]

    entries = [entry for entry in (parse(raw) for raw in raw_lines) if entry is not None]
    entries.reverse()
    return entries, size


def _tail_lines(path: Path, limit: int) -> list[str]:
    """
    Return the last *limit* lines of *path* in file order, holding at most
    *limit* lines in memory.
    """
    with path.open(encoding="utf-8") as handle:
        return list(deque(handle, maxlen=max(limit, 0)))


def _lines_after(path: Path, after_offset: int, size: int) -> list[str]:
    """
    Return the lines appended past *after_offset*, in file order.

    If the file is now shorter than *after_offset* it has been truncated or
    rotated, so read it from the start instead.
    """
    start = after_offset if 0 <= after_offset <= size else 0
    with path.open("rb") as handle:
        handle.seek(start)
        chunk = handle.read()
    return chunk.decode("utf-8", errors="replace").splitlines()


def _parse_event_line(raw: str) -> EventLogEntry | None:
    payload = _load_object(raw)
    if payload is None:
        return None
    event_type = payload.get("event_type")
    timestamp = _parse_timestamp(payload.get("timestamp"))
    if not isinstance(event_type, str) or timestamp is None:
        return None
    data = {key: value for key, value in payload.items() if key not in _EVENT_META_KEYS}
    return EventLogEntry(
        timestamp=timestamp,
        level=str(payload.get("level", "")),
        event_type=event_type,
        data=data,
    )


def _parse_error_line(raw: str) -> ErrorLogEntry | None:
    payload = _load_object(raw)
    if payload is None:
        return None
    timestamp = _parse_timestamp(payload.get("timestamp"))
    if timestamp is None:
        return None
    traceback_text = str(payload.get("exception") or "")
    return ErrorLogEntry(
        timestamp=timestamp,
        level=str(payload.get("level", "error")),
        logger=str(payload.get("logger", "")),
        exception_type=_exception_type_from_traceback(traceback_text),
        message=str(payload.get("event", "")),
        traceback=traceback_text,
    )


def _load_object(raw: str) -> dict[str, object] | None:
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _parse_timestamp(value: object) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _exception_type_from_traceback(traceback_text: str) -> str:
    """
    Pull the bare exception class name from the final line of a Python
    traceback, e.g. ``src.domain.recipes.parsing.InvalidFujifilmRecipeData:
    ...`` becomes ``InvalidFujifilmRecipeData``. Empty when there is no
    traceback.
    """
    lines = [line for line in traceback_text.splitlines() if line.strip()]
    if not lines:
        return ""
    dotted_path = lines[-1].split(":", 1)[0].strip()
    return dotted_path.rsplit(".", 1)[-1]

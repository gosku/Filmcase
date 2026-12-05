from __future__ import annotations

import datetime
from collections.abc import Mapping

import attrs


@attrs.frozen
class EventLogEntry:
    """
    One published-event line read from the events log file.

    *data* holds the payload fields that are specific to the event, with the
    structural keys the logger adds to every line (``event``, ``event_type``,
    ``level``, ``timestamp``, ``logger``) removed, so it is exactly the
    key/value pairs that identify what happened.
    """

    timestamp: datetime.datetime
    level: str
    event_type: str
    data: Mapping[str, object]


@attrs.frozen
class ErrorLogEntry:
    """
    One error line read from the errors log file.

    *exception_type* is the bare class name taken from the final line of
    *traceback* (empty when the error was logged without an exception), and
    *message* is the static log message.
    """

    timestamp: datetime.datetime
    level: str
    logger: str
    exception_type: str
    message: str
    traceback: str


@attrs.frozen
class EventLogPage:
    """
    A window of event entries, newest first, plus the *cursor* byte offset at
    the end of the file the window was read from, so a later poll can ask only
    for lines appended after it.
    """

    entries: tuple[EventLogEntry, ...]
    cursor: int


@attrs.frozen
class ErrorLogPage:
    """
    A window of error entries, newest first, plus the end-of-file *cursor* byte
    offset, mirroring :class:`EventLogPage`.
    """

    entries: tuple[ErrorLogEntry, ...]
    cursor: int

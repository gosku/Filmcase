from src.domain.logs import queries as domain_queries
from src.domain.logs.dataclasses import EventLogPage
from src.domain.settings import queries as settings_queries


def read_event_log(*, after_offset: int | None = None) -> EventLogPage:
    """
    Read the most recent published events for the Logging page, newest first.

    The window size is the configurable ``LOGGING_PAGE_SIZE`` setting. Pass
    *after_offset* to read only what has been appended since that byte offset,
    for the page's live updates.
    """
    limit = settings_queries.get_logging_page_size()
    return domain_queries.read_events(limit=limit, after_offset=after_offset)

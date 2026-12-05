from src.domain.logs import queries as domain_queries
from src.domain.logs.dataclasses import ErrorLogPage
from src.domain.settings import queries as settings_queries


def read_error_log(*, after_offset: int | None = None) -> ErrorLogPage:
    """
    Read the most recent errors for the Logging page, newest first.

    The window size is the configurable ``LOGGING_PAGE_SIZE`` setting. Pass
    *after_offset* to read only what has been appended since that byte offset,
    for the page's live updates.
    """
    limit = settings_queries.get_logging_page_size()
    return domain_queries.read_errors(limit=limit, after_offset=after_offset)

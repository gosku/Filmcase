import attrs

from src.application.usecases.library import dataclasses as library_dataclasses
from src.data import models
from src.domain.library import queries as library_queries


@attrs.frozen
class LibraryFolderNotFound(Exception):
    """
    Raised when no library folder with the given id exists.
    """

    folder_id: int


def get_sync_status(*, folder_id: int) -> library_dataclasses.SyncRunData | None:
    """
    Return the latest sync run for a folder as display data, or None when the
    folder exists but has never been synced.

    :raises LibraryFolderNotFound: If no folder with *folder_id* exists, e.g. a
        removal run just finalised and deleted it while its row was still polling.
    """
    try:
        library_queries.get_library_folder(folder_id=folder_id)
    except library_queries.LibraryFolderNotFound:
        raise LibraryFolderNotFound(folder_id=folder_id)

    run = library_queries.get_latest_sync_run(folder_id=folder_id)
    if run is None:
        return None
    return _sync_run_data(run)


def _sync_run_data(run: models.SyncRun) -> library_dataclasses.SyncRunData:
    total = run.total
    is_removing = run.state == models.SyncRun.STATE_REMOVING
    # A removal counts its progress in images removed; every other phase counts
    # images that reached a terminal import outcome.
    handled = run.removed if is_removing else run.processed + run.skipped + run.errors
    percent = int(handled / total * 100) if total else 0
    return library_dataclasses.SyncRunData(
        folder_id=run.folder_id,
        total=total,
        processed=run.processed,
        skipped=run.skipped,
        errors=run.errors,
        handled=handled,
        percent=percent,
        removed=run.removed,
        missing_found=run.missing_found,
        uncovered_found=run.uncovered_found,
        is_active=run.state in models.SyncRun.ACTIVE_STATES,
        is_scanning=run.state == models.SyncRun.STATE_SCANNING,
        is_processing=run.state == models.SyncRun.STATE_PROCESSING,
        is_pruning=run.state == models.SyncRun.STATE_PRUNING,
        is_removing=is_removing,
        is_completed=run.state == models.SyncRun.STATE_COMPLETED,
        is_failed=run.state == models.SyncRun.STATE_FAILED,
        is_interrupted=run.state == models.SyncRun.STATE_INTERRUPTED,
        folder_is_missing=run.failure_reason == models.SyncRun.FAILED_FOLDER_MISSING,
        prune_skipped_by_guard=run.prune_skipped == models.SyncRun.SKIPPED_GUARD,
    )

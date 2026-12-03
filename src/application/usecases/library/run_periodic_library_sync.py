from src.application.usecases.library import sync_library as sync_library_uc
from src.data import models
from src.domain.library import events

# Reason recorded on the skipped event when no worker answers the ping.
_SKIP_REASON_WORKER_UNAVAILABLE = "worker_unavailable"


def run_periodic_library_sync() -> sync_library_uc.SyncLibraryResult | None:
    """
    Run the scheduled library sync fired by the Celery beat scheduler.

    Prunes the same way a manual sync does; the mass-removal guard still protects
    against an unmounted drive. The beat task runs on a worker, so a worker is
    normally reachable. If none is, the run is skipped and an event records it
    rather than letting the exception fail the Celery task.

    Returns the sync result, or ``None`` when the run was skipped.
    """
    try:
        result = sync_library_uc.sync_library(prune_mode=models.SyncRun.PRUNE_MODE_AUTO)
    except sync_library_uc.CeleryWorkerUnavailable:
        events.publish_event(
            event_type=events.LIBRARY_SYNC_PERIODIC_SKIPPED,
            reason=_SKIP_REASON_WORKER_UNAVAILABLE,
        )
        return None

    events.publish_event(
        event_type=events.LIBRARY_SYNC_PERIODIC_TRIGGERED,
        folders_scanned=result.folders_scanned,
    )
    return result

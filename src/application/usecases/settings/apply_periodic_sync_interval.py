from src.domain.library import scheduling


def apply_periodic_sync_interval(*, interval_minutes: int) -> None:
    """
    Update the beat schedule that drives the automatic library sync to run every
    *interval_minutes* (0 disables it).
    """
    scheduling.reconcile_periodic_sync_schedule(interval_minutes=interval_minutes)

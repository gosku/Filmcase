from src.application.usecases.settings import apply_periodic_sync_interval as apply_periodic_sync_interval_uc
from src.domain.settings import operations as domain_operations
from src.domain.settings.dataclasses import AppSettings


def update_app_settings(*, values: AppSettings) -> None:
    """
    Persist new values for every user-editable application setting.

    The library sync interval also drives the beat schedule, so the schedule is
    reconciled to match the saved value.
    """
    domain_operations.update_app_settings(values=values)
    apply_periodic_sync_interval_uc.apply_periodic_sync_interval(
        interval_minutes=values.library_sync_interval_minutes
    )

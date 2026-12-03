"""
Reconcile the Celery beat schedule that drives the automatic library sync.

A single ``PeriodicTask`` row owns the recurring sync. The interval the user
sets through Preferences is the source of truth; this module writes that value
into the beat schedule so the running beat process (full-stack / Docker only)
picks it up. The row is seeded by a data migration, so reconciling normally
updates it rather than creating it.
"""
from __future__ import annotations

from django.conf import settings

from django_celery_beat.models import IntervalSchedule, PeriodicTask

from src.domain.library import events

# The single schedule this module owns, and the Celery task it runs. These mirror
# the values seeded by the 0042 data migration and the task registered in
# src.interfaces.tasks.periodic_library_sync_task.
_SCHEDULE_NAME = "library-periodic-sync"
_TASK_NAME = "library.periodic_sync"

# Placeholder interval kept on the row only while the schedule is disabled and no
# interval has ever been set, since a PeriodicTask always needs a schedule.
_DISABLED_PLACEHOLDER_MINUTES = 60


def reconcile_periodic_sync_schedule(*, interval_minutes: int) -> None:
    """
    Point the library-sync ``PeriodicTask`` at an interval of *interval_minutes*.

    An interval of 0 (or less) disables the task, keeping the row so it can be
    re-enabled later. Any other value enables the task and sets its interval.
    Idempotent: repeated calls with the same value leave a single row unchanged.
    """
    enabled = interval_minutes > 0
    task = PeriodicTask.objects.filter(name=_SCHEDULE_NAME).first()

    if enabled:
        schedule = _interval_schedule(minutes=interval_minutes)
    elif task is not None and task.interval_id is not None:
        # Disabling: leave the stored interval untouched so re-enabling restores it.
        schedule = task.interval
    else:
        schedule = _interval_schedule(minutes=_DISABLED_PLACEHOLDER_MINUTES)

    # Pin the task to the queue the worker consumes. Beat dispatches by name and may
    # not have the task imported, so it cannot fall back to the queue declared on the
    # task; without this the message would land on the default queue nothing consumes.
    queue = settings.PROCESS_IMAGE_QUEUE

    if task is None:
        PeriodicTask.objects.create(
            name=_SCHEDULE_NAME,
            task=_TASK_NAME,
            interval=schedule,
            enabled=enabled,
            queue=queue,
        )
    else:
        task.task = _TASK_NAME
        task.interval = schedule
        task.enabled = enabled
        task.queue = queue
        task.save(update_fields=["task", "interval", "enabled", "queue"])

    events.publish_event(
        event_type=events.LIBRARY_SYNC_SCHEDULE_UPDATED,
        interval_minutes=interval_minutes,
        enabled=enabled,
    )


def _interval_schedule(*, minutes: int) -> IntervalSchedule:
    schedule, _ = IntervalSchedule.objects.get_or_create(
        every=minutes,
        period=IntervalSchedule.MINUTES,
    )
    return schedule

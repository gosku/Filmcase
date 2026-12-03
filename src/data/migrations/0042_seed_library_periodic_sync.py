from typing import Any

from django.conf import settings

from django.db import migrations

# These mirror constants defined elsewhere, repeated here because a migration must
# not import application code (which drifts from the frozen historical state).
#
# ``_PERIOD_MINUTES`` is ``django_celery_beat.models.IntervalSchedule.MINUTES``.
# ``_TASK_NAME`` is the registered name of the Celery task in
# ``src.interfaces.tasks.periodic_library_sync_task``.
# ``_SCHEDULE_NAME`` is the single PeriodicTask the library sync reconciler owns.
_PERIOD_MINUTES = "minutes"
_TASK_NAME = "library.periodic_sync"
_SCHEDULE_NAME = "library-periodic-sync"

# The 60-minute default matches settings.LIBRARY_SYNC_INTERVAL_MINUTES. The value is
# hardcoded rather than read from constance: a migration must be deterministic and
# the database-backed setting may not exist yet when it runs. Constance is the live
# source of truth afterwards, and saving Preferences reconciles the row.
_DEFAULT_INTERVAL_MINUTES = 60


def _seed_periodic_sync(apps: Any, schema_editor: Any) -> None:
    """
    Create the single interval-scheduled library sync task if it is absent.

    get_or_create keeps this idempotent, so a later migrate never overwrites an
    interval a user has edited through Preferences.
    """
    interval_schedule = apps.get_model("django_celery_beat", "IntervalSchedule")
    periodic_task = apps.get_model("django_celery_beat", "PeriodicTask")

    schedule, _ = interval_schedule.objects.get_or_create(
        every=_DEFAULT_INTERVAL_MINUTES,
        period=_PERIOD_MINUTES,
    )
    periodic_task.objects.get_or_create(
        name=_SCHEDULE_NAME,
        defaults={
            "task": _TASK_NAME,
            "interval": schedule,
            "enabled": True,
            # Pin the task to the image-processing queue the worker consumes. Beat
            # dispatches by name and may not have the task imported, so it cannot
            # fall back to the queue declared on the task; without this the message
            # would land on the default queue that nothing consumes.
            "queue": settings.PROCESS_IMAGE_QUEUE,
        },
    )


def _remove_periodic_sync(apps: Any, schema_editor: Any) -> None:
    periodic_task = apps.get_model("django_celery_beat", "PeriodicTask")
    periodic_task.objects.filter(name=_SCHEDULE_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("data", "0041_fujifilmexif_measured_wb_blue_and_more"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(_seed_periodic_sync, _remove_periodic_sync),
    ]

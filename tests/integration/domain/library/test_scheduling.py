import pytest

from django_celery_beat.models import PeriodicTask

from src.domain.library import scheduling
from src.services import events

_SCHEDULE_NAME = "library-periodic-sync"


def _task() -> PeriodicTask:
    return PeriodicTask.objects.get(name=_SCHEDULE_NAME)


@pytest.mark.django_db
class TestReconcilePeriodicSyncSchedule:
    def test_sets_the_interval_on_the_existing_row(self) -> None:
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=15)

        task = _task()
        assert task.enabled is True
        assert task.interval.every == 15
        assert task.task == "library.periodic_sync"
        assert task.queue == "process-image"

    def test_disables_the_task_when_interval_is_zero(self) -> None:
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=15)

        scheduling.reconcile_periodic_sync_schedule(interval_minutes=0)

        assert _task().enabled is False

    def test_keeps_the_stored_interval_while_disabled(self) -> None:
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=15)

        scheduling.reconcile_periodic_sync_schedule(interval_minutes=0)

        assert _task().interval.every == 15

    def test_re_enables_the_task_when_interval_rises_above_zero(self) -> None:
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=0)

        scheduling.reconcile_periodic_sync_schedule(interval_minutes=30)

        task = _task()
        assert task.enabled is True
        assert task.interval.every == 30

    def test_creates_the_row_when_absent(self) -> None:
        PeriodicTask.objects.filter(name=_SCHEDULE_NAME).delete()

        scheduling.reconcile_periodic_sync_schedule(interval_minutes=45)

        task = _task()
        assert task.enabled is True
        assert task.interval.every == 45

    def test_is_idempotent(self) -> None:
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=15)
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=15)

        assert PeriodicTask.objects.filter(name=_SCHEDULE_NAME).count() == 1
        assert _task().interval.every == 15

    def test_publishes_the_schedule_updated_event(self, captured_logs) -> None:
        scheduling.reconcile_periodic_sync_schedule(interval_minutes=15)

        matching = [
            e for e in captured_logs if e.get("event_type") == events.LIBRARY_SYNC_SCHEDULE_UPDATED
        ]
        assert len(matching) == 1
        assert matching[0]["interval_minutes"] == 15
        assert matching[0]["enabled"] is True

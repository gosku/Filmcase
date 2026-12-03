from unittest.mock import patch

from src.application.usecases.settings.apply_periodic_sync_interval import apply_periodic_sync_interval

MODULE = "src.application.usecases.settings.apply_periodic_sync_interval"


class TestApplyPeriodicSyncInterval:
    def test_reconciles_the_schedule_with_the_interval(self) -> None:
        with patch(f"{MODULE}.scheduling.reconcile_periodic_sync_schedule") as mock_reconcile:
            apply_periodic_sync_interval(interval_minutes=20)

        mock_reconcile.assert_called_once_with(interval_minutes=20)

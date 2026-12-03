from unittest.mock import MagicMock, patch

from src.application.usecases.library import sync_library as sync_library_uc
from src.application.usecases.library.run_periodic_library_sync import run_periodic_library_sync
from src.data import models
from src.domain.library import events

MODULE = "src.application.usecases.library.run_periodic_library_sync"


class TestRunPeriodicLibrarySync:
    def test_runs_a_library_sync_with_auto_prune(self) -> None:
        result = MagicMock(folders_scanned=3)
        with patch(f"{MODULE}.sync_library_uc.sync_library", return_value=result) as mock_sync:
            assert run_periodic_library_sync() is result

        mock_sync.assert_called_once_with(prune_mode=models.SyncRun.PRUNE_MODE_AUTO)

    def test_publishes_the_triggered_event(self, captured_logs) -> None:
        result = MagicMock(folders_scanned=3)
        with patch(f"{MODULE}.sync_library_uc.sync_library", return_value=result):
            run_periodic_library_sync()

        matching = [
            e for e in captured_logs if e.get("event_type") == events.LIBRARY_SYNC_PERIODIC_TRIGGERED
        ]
        assert len(matching) == 1
        assert matching[0]["folders_scanned"] == 3

    def test_skips_and_records_when_no_worker_is_available(self, captured_logs) -> None:
        with patch(
            f"{MODULE}.sync_library_uc.sync_library",
            side_effect=sync_library_uc.CeleryWorkerUnavailable(),
        ):
            assert run_periodic_library_sync() is None

        matching = [
            e for e in captured_logs if e.get("event_type") == events.LIBRARY_SYNC_PERIODIC_SKIPPED
        ]
        assert len(matching) == 1
        assert matching[0]["reason"] == "worker_unavailable"

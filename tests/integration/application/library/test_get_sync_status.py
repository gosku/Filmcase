import pytest

from src.application.usecases.library import get_sync_status
from src.data import models
from tests.factories import LibraryFolderFactory, SyncRunFactory

pytestmark = pytest.mark.django_db


class TestGetSyncStatus:
    def test_raises_when_the_folder_does_not_exist(self) -> None:
        with pytest.raises(get_sync_status.LibraryFolderNotFound):
            get_sync_status.get_sync_status(folder_id=99999)

    def test_returns_none_when_the_folder_has_never_been_synced(self) -> None:
        folder = LibraryFolderFactory()

        assert get_sync_status.get_sync_status(folder_id=folder.pk) is None

    def test_processing_handled_counts_processed_skipped_and_errors(self) -> None:
        folder = LibraryFolderFactory()
        run = SyncRunFactory(folder=folder, state=models.SyncRun.STATE_PROCESSING, total=10)
        run.processed = 2
        run.skipped = 3
        run.errors = 1
        run.save(update_fields=["processed", "skipped", "errors"])

        status = get_sync_status.get_sync_status(folder_id=folder.pk)

        assert status is not None
        assert status.handled == 6
        assert status.percent == 60
        assert status.is_processing is True

    def test_removing_handled_counts_removed_not_processed(self) -> None:
        folder = LibraryFolderFactory()
        run = SyncRunFactory(folder=folder, state=models.SyncRun.STATE_REMOVING, total=4)
        run.processed = 2
        run.removed = 1
        run.save(update_fields=["processed", "removed"])

        status = get_sync_status.get_sync_status(folder_id=folder.pk)

        assert status is not None
        assert status.handled == 1
        assert status.percent == 25
        assert status.is_removing is True

    def test_percent_is_zero_before_the_total_is_known(self) -> None:
        folder = LibraryFolderFactory()
        SyncRunFactory(folder=folder, state=models.SyncRun.STATE_REMOVING, total=None)

        status = get_sync_status.get_sync_status(folder_id=folder.pk)

        assert status is not None
        assert status.percent == 0

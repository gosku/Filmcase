import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from django.test import override_settings

from src.data import models
from src.interfaces.tasks import periodic_library_sync_task
from tests.factories import LibraryFolderFactory

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "images"
FUJIFILM_FIXTURE = FIXTURES_DIR / "XS107114.JPG"


@pytest.mark.django_db
class TestPeriodicLibrarySyncTask:
    @override_settings(USE_ASYNC_TASKS=False)
    def test_scans_registered_folders_and_imports_images(self, tmp_path):
        shutil.copy(FUJIFILM_FIXTURE, tmp_path / FUJIFILM_FIXTURE.name)
        LibraryFolderFactory(path=str(tmp_path))

        result = periodic_library_sync_task.apply().get()

        assert "scanned 1 folder(s)" in result
        assert models.Image.objects.filter(
            filepath=str(tmp_path / FUJIFILM_FIXTURE.name)
        ).exists()

    @override_settings(USE_ASYNC_TASKS=True)
    def test_skips_when_no_worker_is_reachable(self, tmp_path):
        LibraryFolderFactory(path=str(tmp_path))

        with patch(
            "src.application.usecases.library.sync_library.workertasks.is_celery_worker_available",
            return_value=False,
        ):
            result = periodic_library_sync_task.apply().get()

        assert "skipped" in result.lower()

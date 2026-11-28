import pytest

from src.application.usecases.library import get_folder_ignored_images
from src.data import models
from tests.factories import IgnoredImageFactory, LibraryFolderFactory

pytestmark = pytest.mark.django_db


class TestGetFolderIgnoredImages:
    def test_raises_when_the_folder_does_not_exist(self) -> None:
        with pytest.raises(get_folder_ignored_images.LibraryFolderNotFound):
            get_folder_ignored_images.get_folder_ignored_images(
                folder_id=99999, reason=None, page_number=1, page_size=10
            )

    def test_serialises_rows_with_label_and_filename(self) -> None:
        folder = LibraryFolderFactory()
        IgnoredImageFactory(
            folder=folder,
            filepath="/photos/a.jpg",
            reason=models.IgnoredImage.REASON_NO_FILM_SIMULATION,
        )

        result = get_folder_ignored_images.get_folder_ignored_images(
            folder_id=folder.pk, reason=None, page_number=1, page_size=10
        )

        assert result.folder.folder_id == folder.pk
        (row,) = result.page.items
        assert row.filename == "a.jpg"
        assert row.reason_label == "Not a Fujifilm photo"
        # A non-Fujifilm verdict will not change on an unchanged file.
        assert row.retry_is_a_no_op_until_the_file_changes is True

    def test_error_rows_are_worth_retrying(self) -> None:
        folder = LibraryFolderFactory()
        IgnoredImageFactory(folder=folder, reason=models.IgnoredImage.REASON_ERROR)

        result = get_folder_ignored_images.get_folder_ignored_images(
            folder_id=folder.pk, reason=None, page_number=1, page_size=10
        )

        (row,) = result.page.items
        assert row.retry_is_a_no_op_until_the_file_changes is False

    def test_paginates_and_reports_page_metadata(self) -> None:
        folder = LibraryFolderFactory()
        for _ in range(5):
            IgnoredImageFactory(folder=folder)

        first = get_folder_ignored_images.get_folder_ignored_images(
            folder_id=folder.pk, reason=None, page_number=1, page_size=2
        )

        assert len(first.page.items) == 2
        assert first.page.num_pages == 3
        assert first.page.has_other_pages is True
        assert first.page.has_next is True
        assert first.page.next_page_number == 2
        assert first.page.has_previous is False
        assert first.page.previous_page_number is None
        assert first.total == 5

    def test_reason_filter_limits_the_page_but_not_the_totals(self) -> None:
        folder = LibraryFolderFactory()
        IgnoredImageFactory(folder=folder, reason=models.IgnoredImage.REASON_ERROR)
        IgnoredImageFactory(
            folder=folder, reason=models.IgnoredImage.REASON_NO_FILM_SIMULATION
        )

        result = get_folder_ignored_images.get_folder_ignored_images(
            folder_id=folder.pk,
            reason=models.IgnoredImage.REASON_ERROR,
            page_number=1,
            page_size=10,
        )

        assert len(result.page.items) == 1
        assert result.active_reason == models.IgnoredImage.REASON_ERROR
        assert result.total == 2
        assert result.error_count == 1
        assert result.error_reason_code == models.IgnoredImage.REASON_ERROR
        active = [f for f in result.reason_filters if f.is_active]
        assert [f.code for f in active] == [models.IgnoredImage.REASON_ERROR]

import os
from collections.abc import Mapping

import attrs
from django.core import paginator as django_paginator

from src.application.usecases.library import dataclasses as library_dataclasses
from src.data import models
from src.domain.library import queries as library_queries


@attrs.frozen
class LibraryFolderNotFound(Exception):
    """
    Raised when no library folder with the given id exists.
    """

    folder_id: int


_IGNORED_REASON_LABELS = {
    models.IgnoredImage.REASON_NO_FILM_SIMULATION: "Not a Fujifilm photo",
    models.IgnoredImage.REASON_INVALID_RECIPE_DATA: "Recipe could not be read",
    models.IgnoredImage.REASON_ERROR: "Failed with an error",
    models.IgnoredImage.REASON_USER_REMOVED: "Removed from the gallery",
}
# An error is worth retrying by hand, and a user-removed file is un-ignored to
# let the next sync import it again. The other two are verdicts on the file's own
# contents, so an unchanged file gets the same verdict again.
_RETRY_CHANGES_SOMETHING = {
    models.IgnoredImage.REASON_ERROR,
    models.IgnoredImage.REASON_USER_REMOVED,
}


@attrs.frozen
class IgnoredImagesPage:
    items: tuple[library_dataclasses.IgnoredImageData, ...]
    number: int
    num_pages: int
    has_other_pages: bool
    has_previous: bool
    previous_page_number: int | None
    has_next: bool
    next_page_number: int | None


@attrs.frozen
class FolderIgnoredImages:
    folder: library_dataclasses.LibraryFolderData
    page: IgnoredImagesPage
    reason_filters: tuple[library_dataclasses.IgnoredReasonFilter, ...]
    active_reason: str | None
    total: int
    error_count: int
    error_reason_code: str


def get_folder_ignored_images(
    *,
    folder_id: int,
    reason: str | None,
    page_number: int | str,
    page_size: int,
) -> FolderIgnoredImages:
    """
    Return one page of the files a folder's syncs could not import, with the
    per-reason filter chips and the totals the ignored-files page shows.

    *reason* limits the page to one ignore reason; the filter chips and totals
    always describe the whole folder.

    :raises LibraryFolderNotFound: If no folder with *folder_id* exists.
    """
    try:
        folder = library_queries.get_library_folder(folder_id=folder_id)
    except library_queries.LibraryFolderNotFound:
        raise LibraryFolderNotFound(folder_id=folder_id)

    ignored = library_queries.get_ignored_images(folder_id=folder_id, reason=reason)
    counts = library_queries.count_ignored_images_by_reason(folder_id=folder_id)
    raw_page = django_paginator.Paginator(ignored, page_size).get_page(page_number)

    return FolderIgnoredImages(
        folder=_folder_data(folder),
        page=IgnoredImagesPage(
            items=tuple(_ignored_image_data(row) for row in raw_page.object_list),
            number=raw_page.number,
            num_pages=raw_page.paginator.num_pages,
            has_other_pages=raw_page.has_other_pages(),
            has_previous=raw_page.has_previous(),
            previous_page_number=raw_page.previous_page_number() if raw_page.has_previous() else None,
            has_next=raw_page.has_next(),
            next_page_number=raw_page.next_page_number() if raw_page.has_next() else None,
        ),
        reason_filters=_reason_filters(counts=counts, active=reason),
        active_reason=reason,
        total=sum(counts.values()),
        error_count=counts.get(models.IgnoredImage.REASON_ERROR, 0),
        error_reason_code=models.IgnoredImage.REASON_ERROR,
    )


def _folder_data(folder: models.LibraryFolder) -> library_dataclasses.LibraryFolderData:
    return library_dataclasses.LibraryFolderData(
        folder_id=folder.pk,
        path=folder.path,
        created_at=folder.created_at,
        last_processed_at=folder.last_processed_at,
        last_checked_at=folder.last_checked_at,
    )


def _ignored_image_data(ignored: models.IgnoredImage) -> library_dataclasses.IgnoredImageData:
    return library_dataclasses.IgnoredImageData(
        ignored_id=ignored.pk,
        filepath=ignored.filepath,
        filename=os.path.basename(ignored.filepath),
        reason_label=_IGNORED_REASON_LABELS.get(ignored.reason, ignored.reason),
        detail=ignored.detail,
        created_at=ignored.created_at,
        retry_is_a_no_op_until_the_file_changes=ignored.reason not in _RETRY_CHANGES_SOMETHING,
    )


def _reason_filters(
    *, counts: Mapping[str, int], active: str | None
) -> tuple[library_dataclasses.IgnoredReasonFilter, ...]:
    return tuple(
        library_dataclasses.IgnoredReasonFilter(
            code=code,
            label=label,
            count=counts.get(code, 0),
            is_active=active == code,
        )
        for code, label in _IGNORED_REASON_LABELS.items()
        if counts.get(code, 0)
    )

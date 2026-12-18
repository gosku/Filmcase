import structlog

logger = structlog.get_logger("events")


# Event type constants (reverse domain name notation). Defined here in the
# service layer so every other layer can import them from one place without the
# service layer depending on any of them.

# -- Service / tasks --------------------------------------------------------
TASK_ENQUEUED = "task.enqueued"
TASK_IMAGE_ENQUEUED = "task.image.enqueued"
TASK_IMAGE_STARTED = "task.image.started"
TASK_IMAGE_COMPLETED = "task.image.completed"

# -- Settings ---------------------------------------------------------------
APP_SETTINGS_UPDATED = "settings.app.updated"

# -- Recipes ----------------------------------------------------------------
RECIPE_CREATED = "recipe.created"
RECIPE_DEDUPLICATED = "recipe.deduplicated"
RECIPE_IMAGE_CREATED = "recipe.image.created"
RECIPE_IMAGE_UPDATED = "recipe.image.updated"
RECIPE_NAME_UPDATED = "recipe.name.updated"
RECIPE_COVER_IMAGE_SET = "recipe.cover.image.set"
RECIPE_SENSORS_SET = "recipe.sensors.set"
RECIPE_SOURCES_SET = "recipe.sources.set"
RECIPE_CARD_CREATED = "recipe.card.created"
RECIPE_CARD_REMOVED = "recipe.card.removed"
RECIPE_CARDS_ZIP_CREATED = "recipe.cards.zip.created"
RECIPE_REMOVED = "recipe.removed"
RECIPE_UPDATED = "recipe.updated"
RECIPE_ADDED_TO_VERSION_LINE = "recipe.version_line.added"
RECIPE_VERSION_LINE_UPDATED = "recipe.version_line.updated"
COLLECTION_CREATED = "recipe.collection.created"
COLLECTION_UPDATED = "recipe.collection.updated"
COLLECTION_DELETED = "recipe.collection.deleted"
RECIPE_IMPORT_QR_CARD_FAILED = "recipe.import.qr_card.failed"

# -- Images -----------------------------------------------------------------
IMAGE_RATING_SET = "image.rating.set"
IMAGE_RATING_FAILED = "image.rating.failed"
IMAGE_DEDUP_FILE_MISSING = "image.dedup.file.missing"
IMAGE_IMPORT_SKIPPED = "image.import.skipped"
IMAGE_FILE_RELOCATED = "image.file.relocated"
IMAGE_REMOVED = "image.removed"

# Values carried on the `reason` field of IMAGE_IMPORT_SKIPPED.
SKIP_REASON_NO_FILM_SIMULATION = "no_film_simulation"
SKIP_REASON_INVALID_RECIPE_DATA = "invalid_recipe_data"

# Values carried on the `reason` field of IMAGE_REMOVED. All mean the catalog
# entry was removed; none involves deleting the file from disk.
REMOVE_REASON_FILE_MISSING = "file_missing"
REMOVE_REASON_FOLDER_REMOVED = "folder_removed"
REMOVE_REASON_NO_LONGER_IN_LIBRARY = "no_longer_in_library"
REMOVE_REASON_USER_REMOVED = "user_removed"

# -- Camera (PTP/USB) -------------------------------------------------------
PTP_WRITE_FAILED = "camera.ptp_write.failed"
PTP_WRITE_SUCCEEDED = "camera.ptp_write.succeeded"
PTP_READ_FAILED = "camera.ptp_read.failed"
PTP_READ_RETRY = "camera.ptp_read.retry"
PTP_READ_SUCCEEDED = "camera.ptp_read.succeeded"
# Whole-backup transport (X-T2 and other pre-X-T3 bodies).
PTP_BACKUP_READ_SUCCEEDED = "camera.ptp_backup_read.succeeded"
PTP_BACKUP_READ_FAILED = "camera.ptp_backup_read.failed"
PTP_BACKUP_RESTORE_SUCCEEDED = "camera.ptp_backup_restore.succeeded"
PTP_BACKUP_RESTORE_FAILED = "camera.ptp_backup_restore.failed"

# -- Library ----------------------------------------------------------------
LIBRARY_FOLDER_ADDED = "library.folder.added"
LIBRARY_FOLDER_REMOVED = "library.folder.removed"
LIBRARY_FOLDER_PATH_UPDATED = "library.folder.path.updated"
LIBRARY_FOLDER_IMAGES_REMOVED = "library.folder.images.removed"
LIBRARY_FOLDER_REMOVAL_STARTED = "library.folder.removal.started"
LIBRARY_FOLDER_REMOVAL_COMPLETED = "library.folder.removal.completed"
LIBRARY_IMAGE_IGNORED = "library.image.ignored"
LIBRARY_IMAGE_IGNORE_REMOVED = "library.image.ignore.removed"
LIBRARY_IMAGE_IGNORES_CLEARED = "library.image.ignores.cleared"
LIBRARY_SYNC_SCHEDULE_UPDATED = "library.sync.schedule.updated"
LIBRARY_SYNC_PERIODIC_TRIGGERED = "library.sync.periodic.triggered"
LIBRARY_SYNC_PERIODIC_SKIPPED = "library.sync.periodic.skipped"
LIBRARY_SYNC_RUN_STARTED = "library.sync.run.started"
LIBRARY_SYNC_RUN_COMPLETED = "library.sync.run.completed"
LIBRARY_SYNC_RUN_FAILED = "library.sync.run.failed"
LIBRARY_SYNC_RUN_INTERRUPTED = "library.sync.run.interrupted"
LIBRARY_SYNC_PRUNE_STARTED = "library.sync.prune.started"
LIBRARY_SYNC_PRUNE_COMPLETED = "library.sync.prune.completed"
LIBRARY_SYNC_PRUNE_SKIPPED = "library.sync.prune.skipped"
LIBRARY_UNCOVERED_IMAGES_REMOVED = "library.images.uncovered.removed"
LIBRARY_UNCOVERED_IMAGES_SKIPPED = "library.images.uncovered.skipped"


def publish_event(*, event_type: str, **kwargs: object) -> None:
    """
    Publish a structured event as a JSON log line.

    *event_type* is one of the module-level constants above; **kwargs become
    structured fields on the log record.
    """
    logger.info(event_type, event_type=event_type, **kwargs)

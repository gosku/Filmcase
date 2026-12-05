import attrs
import pytest

from django_celery_beat.models import PeriodicTask

from src.application.usecases.settings.get_app_settings import get_app_settings
from src.application.usecases.settings.update_app_settings import update_app_settings
from src.domain.settings.dataclasses import AppSettings

SAMPLE = AppSettings(
    show_advanced_settings=True,
    camera_transport="browser",
    camera_verify_writes=True,
    camera_post_read_delay_s=0.11,
    camera_pre_write_delay_s=0.12,
    camera_post_write_delay_s=0.13,
    camera_post_cursor_delay_s=0.14,
    camera_inter_slot_delay_s=0.15,
    camera_max_retries=4,
    camera_retry_backoff_s=0.16,
    camera_usb_timeout_ms=2000,
    camera_restore_timeout_ms=15000,
    recipe_explorer_page_size=30,
    recipe_graph_min_similarity=0.55,
    recipe_card_aperture_scrim_top_opacity=25,
    recipe_card_aperture_scrim_bottom_opacity=65,
    recipe_similarity_identity_weight=0.8,
    recipe_similarity_extras_weight=0.2,
    gallery_page_size=36,
    image_max_rating=7,
    thumbnail_widths=(600, 1200),
    library_prune_guard_fraction=0.5,
    library_prune_guard_min_images=20,
    sync_image_batch_size=50,
    library_sync_interval_minutes=30,
    library_ignored_directory_prefixes=(".", "@"),
    logging_page_size=250,
)


@pytest.mark.django_db
class TestSettingsUseCases:
    def test_update_then_get_returns_the_saved_settings(self) -> None:
        update_app_settings(values=SAMPLE)

        assert get_app_settings() == SAMPLE

    def test_saving_reconciles_the_periodic_sync_schedule(self) -> None:
        update_app_settings(values=attrs.evolve(SAMPLE, library_sync_interval_minutes=25))

        task = PeriodicTask.objects.get(name="library-periodic-sync")
        assert task.enabled is True
        assert task.interval.every == 25

    def test_saving_zero_interval_disables_the_schedule(self) -> None:
        update_app_settings(values=attrs.evolve(SAMPLE, library_sync_interval_minutes=0))

        assert PeriodicTask.objects.get(name="library-periodic-sync").enabled is False

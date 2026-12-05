from unittest.mock import patch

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


class TestGetAppSettings:
    def test_returns_what_the_domain_query_returns(self) -> None:
        with patch(
            "src.application.usecases.settings.get_app_settings.domain_queries.get_app_settings",
            return_value=SAMPLE,
        ) as mock_query:
            result = get_app_settings()

        assert result is SAMPLE
        mock_query.assert_called_once_with()


class TestUpdateAppSettings:
    def test_delegates_to_the_domain_operation(self) -> None:
        with (
            patch(
                "src.application.usecases.settings.update_app_settings.domain_operations.update_app_settings",
            ) as mock_operation,
            patch(
                "src.application.usecases.settings.update_app_settings"
                ".apply_periodic_sync_interval_uc.apply_periodic_sync_interval",
            ),
        ):
            update_app_settings(values=SAMPLE)

        mock_operation.assert_called_once_with(values=SAMPLE)

    def test_reconciles_the_sync_schedule_with_the_saved_interval(self) -> None:
        with (
            patch(
                "src.application.usecases.settings.update_app_settings.domain_operations.update_app_settings",
            ),
            patch(
                "src.application.usecases.settings.update_app_settings"
                ".apply_periodic_sync_interval_uc.apply_periodic_sync_interval",
            ) as mock_apply,
        ):
            update_app_settings(values=SAMPLE)

        mock_apply.assert_called_once_with(interval_minutes=SAMPLE.library_sync_interval_minutes)

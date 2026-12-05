import pytest

from src.domain.settings import queries as settings_queries

URL = "/settings/preferences/"


def _valid_payload(**overrides: str) -> dict[str, str]:
    payload = {
        "camera_transport": "browser",
        "camera_verify_writes": "on",
        "camera_post_read_delay_s": "0.05",
        "camera_pre_write_delay_s": "0.05",
        "camera_post_write_delay_s": "0.05",
        "camera_post_cursor_delay_s": "0.05",
        "camera_inter_slot_delay_s": "0.05",
        "camera_max_retries": "3",
        "camera_retry_backoff_s": "0.15",
        "camera_usb_timeout_ms": "1500",
        "camera_restore_timeout_ms": "15000",
        "recipe_explorer_page_size": "24",
        "recipe_graph_min_similarity": "0.5",
        "recipe_card_aperture_scrim_top_opacity": "20",
        "recipe_card_aperture_scrim_bottom_opacity": "60",
        "recipe_similarity_identity_weight": "0.7",
        "recipe_similarity_extras_weight": "0.3",
        "gallery_page_size": "24",
        "image_max_rating": "5",
        "thumbnail_widths": "600,1200",
        "library_prune_guard_fraction": "1.0",
        "library_prune_guard_min_images": "9999999",
        "sync_image_batch_size": "100",
        "library_sync_interval_minutes": "60",
        "library_ignored_directory_prefixes": ".,@",
        "logging_page_size": "500",
    }
    payload.update(overrides)
    return payload


class TestPreferencesPage:
    def test_get_renders_the_page_grouped_by_app_section(self, client) -> None:
        response = client.get(URL)

        assert response.status_code == 200
        body = response.content.decode()
        for section in ("Camera", "Recipes", "Images", "Library", "Logging"):
            assert section in body
        # The Preferences tab is highlighted in the settings sidebar.
        assert "settings-nav__item--active" in body

    def test_get_shows_a_description_next_to_a_field(self, client) -> None:
        body = client.get(URL).content.decode()

        # The help text comes from CONSTANCE_CONFIG; the thumbnail warning is a
        # good marker that per-field descriptions render.
        assert "does not regenerate or clear" in body


@pytest.mark.django_db
class TestSavingPreferences:
    def test_post_persists_the_new_values(self, client) -> None:
        response = client.post(URL, data=_valid_payload(image_max_rating="3", gallery_page_size="48"))

        assert response.status_code == 200
        assert "Preferences saved." in response.content.decode()
        assert settings_queries.get_image_max_rating() == 3
        assert settings_queries.get_gallery_page_size() == 48

    def test_post_round_trips_thumbnail_widths(self, client) -> None:
        client.post(URL, data=_valid_payload(thumbnail_widths="600, 1200, 2400"))

        assert settings_queries.get_thumbnail_widths() == (600, 1200, 2400)

    def test_post_round_trips_ignored_directory_prefixes(self, client) -> None:
        client.post(URL, data=_valid_payload(library_ignored_directory_prefixes=". , @, #recycle"))

        assert settings_queries.get_library_ignored_directory_prefixes() == (".", "@", "#recycle")

    def test_invalid_value_is_rejected_and_not_saved(self, client) -> None:
        response = client.post(URL, data=_valid_payload(image_max_rating="0"))

        assert response.status_code == 200
        assert "Preferences saved." not in response.content.decode()
        # Unchanged from the default the test suite runs on.
        assert settings_queries.get_image_max_rating() == 5

    def test_invalid_thumbnail_widths_are_rejected(self, client) -> None:
        response = client.post(URL, data=_valid_payload(thumbnail_widths="abc"))

        assert response.status_code == 200
        assert "whole numbers" in response.content.decode()


class TestAdvancedSettingsVisibility:
    def test_get_offers_the_advanced_toggle(self, client) -> None:
        body = client.get(URL).content.decode()

        assert "Show advanced settings" in body
        assert 'name="show_advanced_settings"' in body

    def test_advanced_settings_are_hidden_by_default(self, client) -> None:
        body = client.get(URL).content.decode()

        # The form opts into hiding, and the advanced rows are tagged so the CSS
        # can hide them. An advanced setting (a camera delay) carries the tag.
        assert 'class="preferences-form is-hiding-advanced"' in body
        assert "field--advanced" in body

    @pytest.mark.django_db
    def test_enabling_the_toggle_persists_and_reveals_the_advanced_settings(self, client) -> None:
        response = client.post(URL, data=_valid_payload(show_advanced_settings="on"))

        assert response.status_code == 200
        assert settings_queries.get_show_advanced_settings() is True
        # With the flag on, the form no longer carries the hiding class (the
        # bare substring still appears in the CSS rule, so match the attribute).
        assert "preferences-form is-hiding-advanced" not in response.content.decode()

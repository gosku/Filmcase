import pytest

from src.domain.recipes.queries import locked_recipe_settings_form_defaults
from tests.factories import FujifilmRecipeFactory, ImageFactory

pytestmark = pytest.mark.django_db


class TestLockedRecipeSettingsFormDefaults:
    def test_returns_nothing_when_the_recipe_is_editable(self) -> None:
        recipe = FujifilmRecipeFactory()

        assert locked_recipe_settings_form_defaults(recipe=recipe) == {}

    def test_returns_the_stored_settings_when_the_recipe_is_locked(self) -> None:
        recipe = FujifilmRecipeFactory(film_simulation="Velvia", white_balance="Auto")
        ImageFactory(fujifilm_recipe=recipe)

        defaults = locked_recipe_settings_form_defaults(recipe=recipe)

        assert defaults["film_simulation"] == "Velvia"
        assert defaults["white_balance"] == "Auto"
        # A non-Kelvin white balance adds no temperature field.
        assert "kelvin_temperature" not in defaults

    def test_splits_a_kelvin_white_balance_into_mode_and_temperature(self) -> None:
        recipe = FujifilmRecipeFactory(white_balance="5000K")
        ImageFactory(fujifilm_recipe=recipe)

        defaults = locked_recipe_settings_form_defaults(recipe=recipe)

        assert defaults["white_balance"] == "Kelvin"
        assert defaults["kelvin_temperature"] == "5000"

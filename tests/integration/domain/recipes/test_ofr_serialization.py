from decimal import Decimal

import pytest

from src.data import models
from src.domain.recipes import ofr


def _create_recipe(**overrides: object) -> models.FujifilmRecipe:
    defaults: dict[str, object] = dict(
        film_simulation="Classic Chrome",
        dynamic_range="DR400",
        d_range_priority="Off",
        grain_roughness="Weak",
        grain_size="Small",
        color_chrome_effect="Weak",
        color_chrome_fx_blue="Off",
        white_balance="Daylight",
        white_balance_red=2,
        white_balance_blue=-5,
        highlight=Decimal("-1"),
        shadow=Decimal("0.5"),
        color=Decimal("2"),
        sharpness=Decimal("-2"),
        high_iso_nr=Decimal("-4"),
        clarity=Decimal("0"),
        monochromatic_color_warm_cool=None,
        monochromatic_color_magenta_green=None,
    )
    defaults.update(overrides)
    return models.FujifilmRecipe.objects.create(**defaults)


@pytest.mark.django_db
class TestRecipeToOfrDict:
    def test_serializes_a_colour_recipe_with_all_settings(self) -> None:
        recipe = _create_recipe()

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["v"] == 1
        assert document["film_simulation"] == "Classic Chrome"
        assert document["d_range_priority"] == "Off"
        assert document["dynamic_range"] == "DR400"
        assert document["grain_roughness"] == "Weak"
        assert document["grain_size"] == "Small"
        assert document["color_chrome_effect"] == "Weak"
        assert document["color_chrome_fx_blue"] == "Off"
        assert document["white_balance"] == "Daylight"
        assert document["white_balance_red"] == 2
        assert document["white_balance_blue"] == -5
        assert document["highlight"] == -1
        assert document["shadow"] == 0.5
        assert document["color"] == 2
        assert document["sharpness"] == -2
        assert document["high_iso_nr"] == -4
        assert document["clarity"] == 0

    def test_whole_step_is_int_and_half_step_is_float(self) -> None:
        recipe = _create_recipe(highlight=Decimal("2"), shadow=Decimal("1.5"))

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["highlight"] == 2
        assert isinstance(document["highlight"], int)
        assert document["shadow"] == 1.5
        assert isinstance(document["shadow"], float)

    def test_omits_dynamic_range_highlight_shadow_when_drp_active(self) -> None:
        recipe = _create_recipe(
            d_range_priority="Strong", dynamic_range="", highlight=None, shadow=None
        )

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["d_range_priority"] == "Strong"
        assert "dynamic_range" not in document
        assert "highlight" not in document
        assert "shadow" not in document

    def test_omits_grain_size_when_grain_is_off(self) -> None:
        recipe = _create_recipe(grain_roughness="Off", grain_size="Off")

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["grain_roughness"] == "Off"
        assert "grain_size" not in document

    def test_monochrome_omits_colour_fields_and_includes_mono_colours(self) -> None:
        recipe = _create_recipe(
            film_simulation="Acros STD",
            color=None,
            color_chrome_effect="Off",
            color_chrome_fx_blue="Off",
            monochromatic_color_warm_cool=Decimal("3"),
            monochromatic_color_magenta_green=Decimal("-2"),
        )

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert "color" not in document
        assert "color_chrome_effect" not in document
        assert "color_chrome_fx_blue" not in document
        assert document["monochromatic_color_warm_cool"] == 3
        assert document["monochromatic_color_magenta_green"] == -2

    def test_colour_recipe_omits_mono_colour_fields(self) -> None:
        recipe = _create_recipe()

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert "monochromatic_color_warm_cool" not in document
        assert "monochromatic_color_magenta_green" not in document

    def test_splits_kelvin_white_balance(self) -> None:
        recipe = _create_recipe(white_balance="6500K")

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["white_balance"] == "Kelvin"
        assert document["wb_kelvin"] == 6500

    def test_non_kelvin_white_balance_has_no_wb_kelvin(self) -> None:
        recipe = _create_recipe(white_balance="Shade")

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["white_balance"] == "Shade"
        assert "wb_kelvin" not in document

    def test_omits_clarity_when_null(self) -> None:
        recipe = _create_recipe(clarity=None)

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert "clarity" not in document

    def test_omits_name_sensors_and_sources_when_absent(self) -> None:
        recipe = _create_recipe(name="")

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert "name" not in document
        assert "sensors" not in document
        assert "sources" not in document

    def test_includes_name_sorted_sensors_and_ordered_sources(self) -> None:
        recipe = _create_recipe(name="Kodachrome 64")
        recipe.set_sensors(
            sensors=models.Sensor.objects.filter(name__in=["X-Trans V", "X-Trans IV"])
        )
        models.RecipeSource.new(
            recipe_id=recipe.pk, url="https://a.example/1", attribution="First"
        )
        models.RecipeSource.new(
            recipe_id=recipe.pk, url="https://b.example/2", attribution="Second"
        )

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        assert document["name"] == "Kodachrome 64"
        assert document["sensors"] == ["X-Trans IV", "X-Trans V"]
        assert document["sources"] == [
            {"url": "https://a.example/1", "attribution": "First"},
            {"url": "https://b.example/2", "attribution": "Second"},
        ]

    def test_hash_is_sha256_over_settings_only(self) -> None:
        recipe = _create_recipe(name="Kodachrome 64")

        document = ofr.recipe_to_ofr_dict(recipe=recipe)

        settings = {
            key: value
            for key, value in document.items()
            if key not in {"v", "hash", "name", "sensors", "sources"}
        }
        assert document["hash"] == ofr.compute_ofr_hash(ofr_settings=settings)

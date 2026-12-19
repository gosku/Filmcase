import json
from decimal import Decimal

import pytest

from src.data import models
from src.domain.recipes import ofr


def _create_recipe(**overrides: object) -> models.FujifilmRecipe:
    defaults: dict[str, object] = dict(
        film_simulation="Provia",
        dynamic_range="DR100",
        d_range_priority="Off",
        grain_roughness="Off",
        grain_size="Off",
        color_chrome_effect="Off",
        color_chrome_fx_blue="Off",
        white_balance="Auto",
        white_balance_red=0,
        white_balance_blue=0,
        highlight=Decimal("0"),
        shadow=Decimal("0"),
        color=Decimal("0"),
        sharpness=Decimal("0"),
        high_iso_nr=Decimal("0"),
        clarity=Decimal("0"),
    )
    defaults.update(overrides)
    return models.FujifilmRecipe.objects.create(**defaults)


@pytest.mark.django_db
class TestRecipesToOfrJson:
    def test_returns_json_array_in_selection_order(self) -> None:
        first = _create_recipe(film_simulation="Velvia", name="One")
        second = _create_recipe(film_simulation="Astia", name="Two")

        result = ofr.recipes_to_ofr_json(recipe_ids=[second.pk, first.pk])

        parsed = json.loads(result)
        assert [doc["name"] for doc in parsed] == ["Two", "One"]

    def test_each_element_matches_recipe_to_ofr_dict(self) -> None:
        recipe = _create_recipe(film_simulation="Eterna", name="Solo")

        parsed = json.loads(ofr.recipes_to_ofr_json(recipe_ids=[recipe.pk]))

        assert parsed == [ofr.recipe_to_ofr_dict(recipe=recipe)]

    def test_skips_ids_with_no_matching_recipe(self) -> None:
        recipe = _create_recipe(name="Kept")

        parsed = json.loads(
            ofr.recipes_to_ofr_json(recipe_ids=[recipe.pk, recipe.pk + 999])
        )

        assert len(parsed) == 1
        assert parsed[0]["name"] == "Kept"

    def test_empty_selection_returns_empty_array(self) -> None:
        assert json.loads(ofr.recipes_to_ofr_json(recipe_ids=[])) == []

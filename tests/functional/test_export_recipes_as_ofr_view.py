import json
from decimal import Decimal

import pytest
from bs4 import BeautifulSoup

from src.data import models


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
class TestRecipesExplorerExportOption:
    def test_export_option_is_present(self, client):
        response = client.get("/recipes/")
        soup = BeautifulSoup(response.content, "html.parser")
        assert soup.find("button", id="ms-export-ofr-btn") is not None


@pytest.mark.django_db
class TestExportRecipesAsOfrViewMethodGuard:
    def test_get_returns_405(self, client):
        assert client.get("/recipes/export-ofr/").status_code == 405


@pytest.mark.django_db
class TestExportRecipesAsOfrView:
    def test_returns_payload_for_selected_recipes(self, client):
        first = _create_recipe(film_simulation="Velvia", name="One")
        second = _create_recipe(film_simulation="Astia", name="Two")

        response = client.post(
            "/recipes/export-ofr/", {"recipe_ids": [second.pk, first.pk]}
        )

        assert response.status_code == 200
        soup = BeautifulSoup(response.content, "html.parser")
        payload = soup.find("pre", id="ofr-export-code")
        assert payload is not None
        parsed = json.loads(payload.text)
        # Selection order is preserved.
        assert [doc["name"] for doc in parsed] == ["Two", "One"]
        assert all(doc["v"] == 1 for doc in parsed)

    def test_shows_a_copy_button(self, client):
        recipe = _create_recipe(name="Solo")

        response = client.post("/recipes/export-ofr/", {"recipe_ids": [recipe.pk]})

        soup = BeautifulSoup(response.content, "html.parser")
        assert soup.find("button", id="ofr-copy-btn") is not None

    def test_non_integer_recipe_ids_returns_400(self, client):
        response = client.post("/recipes/export-ofr/", {"recipe_ids": ["abc"]})
        assert response.status_code == 400

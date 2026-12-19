import json
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

from src.data import models


def _entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "v": 1,
        "film_simulation": "Provia",
        "d_range_priority": "Off",
        "dynamic_range": "DR100",
        "grain_roughness": "Off",
        "color_chrome_effect": "Off",
        "color_chrome_fx_blue": "Off",
        "white_balance": "Auto",
        "white_balance_red": 0,
        "white_balance_blue": 0,
        "highlight": 0,
        "shadow": 0,
        "color": 0,
        "sharpness": 0,
        "high_iso_nr": 0,
        "clarity": 0,
    }
    entry.update(overrides)
    return entry


def _text(response) -> str:
    return " ".join(BeautifulSoup(response.content, "html.parser").get_text().split())


def _post(client, payload: str):
    return client.post("/recipes/import-ofr/", {"payload": payload})


@pytest.mark.django_db
class TestRecipesExplorerOfrImportOption:
    def test_ofr_import_option_is_present(self, client):
        response = client.get("/recipes/")
        soup = BeautifulSoup(response.content, "html.parser")
        assert soup.find("button", id="open-ofr-import-btn") is not None


@pytest.mark.django_db
class TestImportRecipesFromOfrViewMethodGuard:
    def test_get_returns_405(self, client):
        assert client.get("/recipes/import-ofr/").status_code == 405


@pytest.mark.django_db
class TestImportRecipesFromOfrViewSuccess:
    def test_creates_recipe_from_single_object(self, client):
        response = _post(client, json.dumps(_entry(film_simulation="Velvia")))

        assert response.status_code == 200
        assert models.FujifilmRecipe.objects.count() == 1
        assert "1 recipe imported" in _text(response)

    def test_creates_recipes_from_array(self, client):
        payload = json.dumps(
            [_entry(film_simulation="Velvia"), _entry(film_simulation="Astia")]
        )

        response = _post(client, payload)

        assert models.FujifilmRecipe.objects.count() == 2
        assert "2 recipes created" in _text(response)

    def test_reimport_reports_nothing_created(self, client):
        payload = json.dumps(_entry(film_simulation="Eterna"))
        _post(client, payload)

        response = _post(client, payload)

        assert "created," not in _text(response)
        assert "1 recipe imported" in _text(response)
        assert models.FujifilmRecipe.objects.count() == 1


@pytest.mark.django_db
class TestImportRecipesFromOfrViewFailure:
    def test_empty_payload_shows_error(self, client):
        response = _post(client, "   ")
        soup = BeautifulSoup(response.content, "html.parser")
        assert soup.find(class_="import-result--error") is not None

    def test_invalid_json_shows_error(self, client):
        response = _post(client, "{not json")
        soup = BeautifulSoup(response.content, "html.parser")
        assert soup.find(class_="import-result--error") is not None
        assert "valid OFR" in _text(response)

    def test_invalid_entry_is_listed_as_failed(self, client):
        broken = _entry(film_simulation="Astia", name="Broken")
        del broken["color"]
        payload = json.dumps([_entry(film_simulation="Velvia"), broken])

        response = _post(client, payload)

        assert models.FujifilmRecipe.objects.count() == 1
        assert "Broken" in _text(response)
        assert "could not be imported" in _text(response)

    def test_unexpected_exception_shows_error(self, client):
        with patch(
            "src.application.usecases.recipes.import_recipes_from_ofr.import_recipes_from_ofr",
            side_effect=RuntimeError("boom"),
        ):
            response = _post(client, json.dumps(_entry()))

        soup = BeautifulSoup(response.content, "html.parser")
        assert soup.find(class_="import-result--error") is not None
        assert "unexpected" in _text(response).lower()

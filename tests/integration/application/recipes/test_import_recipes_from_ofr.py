import json

import pytest

from src.application.usecases.recipes import import_recipes_from_ofr as uc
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


@pytest.mark.django_db
class TestImportRecipesFromOfr:
    def test_creates_a_recipe_per_entry(self) -> None:
        payload = json.dumps(
            [_entry(film_simulation="Velvia"), _entry(film_simulation="Astia")]
        )

        result = uc.import_recipes_from_ofr(payload=payload)

        assert len(result.created) == 2
        assert len(result.imported) == 2
        assert result.failed == ()
        assert models.FujifilmRecipe.objects.count() == 2

    def test_persists_name_sensors_and_sources(self) -> None:
        payload = json.dumps(
            _entry(
                film_simulation="Eterna",
                name="Kodachrome 64",
                sensors=["X-Trans IV"],
                sources=[{"url": "https://x.example", "attribution": "X Weekly"}],
            )
        )

        result = uc.import_recipes_from_ofr(payload=payload)

        recipe = result.created[0]
        assert recipe.name == "Kodachrome 64"
        assert [s.name for s in recipe.sensors.all()] == ["X-Trans IV"]
        assert [(s.url, s.attribution) for s in recipe.sources.all()] == [
            ("https://x.example", "X Weekly")
        ]

    def test_invalid_entry_fails_while_valid_entry_imports(self) -> None:
        # A colour simulation with no `color` value is a settings conflict that
        # survives normalization and is rejected by validation.
        broken = _entry(film_simulation="Astia", name="Broken")
        del broken["color"]
        payload = json.dumps([_entry(film_simulation="Velvia", name="Fine"), broken])

        result = uc.import_recipes_from_ofr(payload=payload)

        assert len(result.created) == 1
        assert result.failed == ("Broken",)
        assert models.FujifilmRecipe.objects.count() == 1

    def test_reimport_reports_unchanged(self) -> None:
        payload = json.dumps(_entry(film_simulation="Reala Ace", name="First"))
        uc.import_recipes_from_ofr(payload=payload)

        result = uc.import_recipes_from_ofr(payload=payload)

        assert result.created == ()
        assert result.updated == ()
        assert len(result.imported) == 1
        assert models.FujifilmRecipe.objects.count() == 1

    def test_reimport_backfills_a_missing_name(self) -> None:
        uc.import_recipes_from_ofr(payload=json.dumps(_entry(film_simulation="Provia")))

        result = uc.import_recipes_from_ofr(
            payload=json.dumps(_entry(film_simulation="Provia", name="Named Later"))
        )

        assert len(result.updated) == 1
        assert result.updated[0].name == "Named Later"
        assert models.FujifilmRecipe.objects.count() == 1

    def test_whole_payload_error_raises(self) -> None:
        with pytest.raises(uc.InvalidOFRPayloadError):
            uc.import_recipes_from_ofr(payload="{broken")

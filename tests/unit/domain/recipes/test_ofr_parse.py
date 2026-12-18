import json

import pytest

from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import ofr


def _color_entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "v": 1,
        "film_simulation": "Classic Chrome",
        "d_range_priority": "Off",
        "dynamic_range": "DR400",
        "grain_roughness": "Weak",
        "grain_size": "Small",
        "color_chrome_effect": "Weak",
        "color_chrome_fx_blue": "Off",
        "white_balance": "Daylight",
        "white_balance_red": 2,
        "white_balance_blue": -5,
        "highlight": -1,
        "shadow": 0.5,
        "color": 2,
        "sharpness": -2,
        "high_iso_nr": -4,
        "clarity": 0,
    }
    entry.update(overrides)
    return entry


class TestParseOfrPayload:
    def test_single_object_returns_one_entry(self) -> None:
        entries = ofr.parse_ofr_payload(payload=json.dumps(_color_entry()))

        assert len(entries) == 1
        assert entries[0]["film_simulation"] == "Classic Chrome"

    def test_array_returns_entries_in_order(self) -> None:
        payload = json.dumps(
            [_color_entry(name="One"), _color_entry(name="Two")]
        )

        entries = ofr.parse_ofr_payload(payload=payload)

        assert [e["name"] for e in entries] == ["One", "Two"]

    def test_invalid_json_raises(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.parse_ofr_payload(payload="{not json")

        assert exc.value.reason == ofr.REASON_INVALID_JSON

    def test_scalar_json_raises_not_object_or_array(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.parse_ofr_payload(payload="5")

        assert exc.value.reason == ofr.REASON_NOT_OBJECT_OR_ARRAY

    def test_non_object_entry_in_array_raises(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.parse_ofr_payload(payload=json.dumps([_color_entry(), 7]))

        assert exc.value.reason == ofr.REASON_ENTRY_NOT_OBJECT

    def test_missing_version_raises_unsupported_version(self) -> None:
        entry = _color_entry()
        del entry["v"]

        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.parse_ofr_payload(payload=json.dumps(entry))

        assert exc.value.reason == ofr.REASON_UNSUPPORTED_VERSION

    def test_unknown_version_raises(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.parse_ofr_payload(payload=json.dumps(_color_entry(v=2)))

        assert exc.value.reason == ofr.REASON_UNSUPPORTED_VERSION


class TestOfrEntryToRecipeData:
    def test_converts_a_full_colour_entry(self) -> None:
        data = ofr.ofr_entry_to_recipe_data(entry=_color_entry())

        assert data.film_simulation == "Classic Chrome"
        assert data.d_range_priority == "Off"
        assert data.dynamic_range == "DR400"
        assert data.grain_roughness == "Weak"
        assert data.grain_size == "Small"
        assert data.color_chrome_effect == "Weak"
        assert data.white_balance == "Daylight"
        assert data.white_balance_red == 2
        assert data.white_balance_blue == -5
        assert data.highlight == "-1"
        assert data.shadow == "0.5"
        assert data.color == "2"
        assert data.sharpness == "-2"
        assert data.high_iso_nr == "-4"
        assert data.clarity == "0"

    def test_joins_kelvin_white_balance(self) -> None:
        data = ofr.ofr_entry_to_recipe_data(
            entry=_color_entry(white_balance="Kelvin", wb_kelvin=6500)
        )

        assert data.white_balance == "6500K"

    def test_kelvin_without_wb_kelvin_raises(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.ofr_entry_to_recipe_data(entry=_color_entry(white_balance="Kelvin"))

        assert exc.value.reason == ofr.REASON_INVALID_FIELD

    def test_monochrome_entry_defaults_color_chrome_to_off(self) -> None:
        entry = _color_entry(film_simulation="Acros STD", color=None)
        for key in ("color", "color_chrome_effect", "color_chrome_fx_blue"):
            entry.pop(key, None)
        entry["monochromatic_color_warm_cool"] = 3

        data = ofr.ofr_entry_to_recipe_data(entry=entry)

        assert data.color_chrome_effect == "Off"
        assert data.color_chrome_fx_blue == "Off"
        assert data.color is None
        assert data.monochromatic_color_warm_cool == "3"

    def test_absent_optional_numbers_become_none(self) -> None:
        entry = _color_entry()
        for key in ("highlight", "shadow", "color"):
            entry.pop(key)

        data = ofr.ofr_entry_to_recipe_data(entry=entry)

        assert data.highlight is None
        assert data.shadow is None
        assert data.color is None

    def test_reads_sensors_and_sources(self) -> None:
        entry = _color_entry(
            sensors=["X-Trans IV"],
            sources=[{"url": "https://x.example", "attribution": "X"}],
        )

        data = ofr.ofr_entry_to_recipe_data(entry=entry)

        assert data.sensors == ("X-Trans IV",)
        assert data.sources == (
            recipe_dataclasses.RecipeSourceData(url="https://x.example", attribution="X"),
        )

    def test_unknown_sensor_raises_invalid_field(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.ofr_entry_to_recipe_data(entry=_color_entry(sensors=["Nope"]))

        assert exc.value.reason == ofr.REASON_INVALID_FIELD

    def test_malformed_source_raises_invalid_field(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.ofr_entry_to_recipe_data(entry=_color_entry(sources=["not-an-object"]))

        assert exc.value.reason == ofr.REASON_INVALID_FIELD

    def test_wrong_number_type_raises_invalid_field(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.ofr_entry_to_recipe_data(entry=_color_entry(sharpness="a lot"))

        assert exc.value.reason == ofr.REASON_INVALID_FIELD

    def test_too_long_name_raises_invalid_field(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.ofr_entry_to_recipe_data(entry=_color_entry(name="x" * 26))

        assert exc.value.reason == ofr.REASON_INVALID_FIELD

    def test_boolean_is_rejected_as_a_number(self) -> None:
        with pytest.raises(ofr.InvalidOFRPayloadError) as exc:
            ofr.ofr_entry_to_recipe_data(entry=_color_entry(white_balance_red=True))

        assert exc.value.reason == ofr.REASON_INVALID_FIELD

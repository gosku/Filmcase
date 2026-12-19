from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import Decimal

import attrs

from src.data import models
from src.domain.recipes import constants as recipe_constants
from src.domain.recipes import dataclasses as recipe_dataclasses

# OFR (Open Fuji Recipe) schema version this module reads and writes.
# See https://github.com/gosku/open-fuji-recipe. Bumped only on a breaking
# change; documents with any other value are rejected on import.
OFR_SCHEMA_VERSION = 1


def compute_ofr_hash(*, ofr_settings: Mapping[str, object]) -> str:
    """
    Return the OFR ``hash`` for a recipe's settings: the SHA-256 of the
    canonical settings payload, as a lowercase hex string.

    *ofr_settings* must contain the settings fields only, with every envelope
    field (``v``, ``hash``, ``name``, ``sensors``, ``sources``) already
    excluded, so the digest identifies the dial values alone and is stable
    across apps, names, sources and sensor annotations.

    Canonical form (per the OFR spec): keys sorted alphabetically, serialized
    to compact JSON with no whitespace, UTF-8 encoded, SHA-256 hashed.
    """
    canonical = json.dumps(ofr_settings, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _decimal_to_number(value: Decimal) -> int | float:
    """
    Render a stored DecimalField dial value as a JSON number.

    Whole steps become ints (``2``), half steps stay floats (``0.5``), so a
    value that happens to land on a whole number hashes the same whether it
    was stored as a half-step scale or not.
    """
    as_float = float(value)
    as_int = int(as_float)
    return as_int if as_float == as_int else as_float


def _split_white_balance(stored: str) -> tuple[str, int | None]:
    """
    Split Filmcase's white-balance string into an OFR ``(mode, kelvin)`` pair.

    Filmcase stores a Kelvin white balance as ``"6500K"``; OFR carries it as
    ``white_balance="Kelvin"`` plus ``wb_kelvin=6500``. Every other mode string
    already matches OFR's vocabulary and passes through with ``kelvin=None``.
    """
    if stored.endswith("K"):
        try:
            return "Kelvin", int(stored[:-1])
        except ValueError:
            pass
    return stored, None


def recipe_to_ofr_dict(*, recipe: models.FujifilmRecipe) -> dict[str, object]:
    """
    Serialize one recipe into an OFR v1 document (envelope + settings).

    Applies the OFR omission rules: ``dynamic_range``/``highlight``/``shadow``
    are dropped when D-Range Priority is active; ``grain_size`` when grain is
    Off; ``color``/``color_chrome_*`` for monochrome simulations; the
    monochromatic color fields for colour simulations; ``wb_kelvin`` unless the
    white balance is Kelvin. A null ``clarity`` (pre-X-Trans IV sensors) is
    omitted. ``name``, ``sensors`` and ``sources`` are included only when
    present. The ``hash`` is computed over the settings fields alone.

    Reads ``recipe.sensors`` and ``recipe.sources``; callers serializing many
    recipes should prefetch both to avoid a per-recipe query.
    """
    is_mono = recipe.film_simulation in recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS
    drp_active = recipe.d_range_priority != "Off"

    settings: dict[str, object] = {"film_simulation": recipe.film_simulation}
    settings["d_range_priority"] = recipe.d_range_priority
    if not drp_active and recipe.dynamic_range:
        settings["dynamic_range"] = recipe.dynamic_range

    settings["grain_roughness"] = recipe.grain_roughness
    if recipe.grain_roughness != "Off" and recipe.grain_size and recipe.grain_size != "Off":
        settings["grain_size"] = recipe.grain_size

    if not is_mono:
        settings["color_chrome_effect"] = recipe.color_chrome_effect
        settings["color_chrome_fx_blue"] = recipe.color_chrome_fx_blue

    wb_mode, wb_kelvin = _split_white_balance(recipe.white_balance)
    settings["white_balance"] = wb_mode
    if wb_kelvin is not None:
        settings["wb_kelvin"] = wb_kelvin
    settings["white_balance_red"] = recipe.white_balance_red
    settings["white_balance_blue"] = recipe.white_balance_blue

    if not drp_active:
        if recipe.highlight is not None:
            settings["highlight"] = _decimal_to_number(recipe.highlight)
        if recipe.shadow is not None:
            settings["shadow"] = _decimal_to_number(recipe.shadow)

    if not is_mono and recipe.color is not None:
        settings["color"] = _decimal_to_number(recipe.color)
    if recipe.sharpness is not None:
        settings["sharpness"] = _decimal_to_number(recipe.sharpness)
    if recipe.high_iso_nr is not None:
        settings["high_iso_nr"] = _decimal_to_number(recipe.high_iso_nr)
    if recipe.clarity is not None:
        settings["clarity"] = _decimal_to_number(recipe.clarity)

    if is_mono:
        if recipe.monochromatic_color_warm_cool is not None:
            settings["monochromatic_color_warm_cool"] = _decimal_to_number(
                recipe.monochromatic_color_warm_cool
            )
        if recipe.monochromatic_color_magenta_green is not None:
            settings["monochromatic_color_magenta_green"] = _decimal_to_number(
                recipe.monochromatic_color_magenta_green
            )

    document: dict[str, object] = {
        "v": OFR_SCHEMA_VERSION,
        "hash": compute_ofr_hash(ofr_settings=settings),
    }
    if recipe.name:
        document["name"] = recipe.name
    sensor_names = sorted(sensor.name for sensor in recipe.sensors.all())
    if sensor_names:
        document["sensors"] = sensor_names
    ordered_sources = sorted(recipe.sources.all(), key=lambda s: s.id)
    if ordered_sources:
        document["sources"] = [
            {"url": source.url, "attribution": source.attribution}
            for source in ordered_sources
        ]
    document.update(settings)
    return document


def recipes_to_ofr_json(*, recipe_ids: Sequence[int]) -> str:
    """
    Serialize the given recipes into a pretty-printed OFR JSON array string.

    Recipes are emitted in the order their ids are given, so the export mirrors
    the user's selection; ids with no matching recipe are skipped. Sensors and
    sources are prefetched so the whole batch costs a fixed number of queries
    regardless of how many recipes are selected.
    """
    recipes_by_id = {
        recipe.pk: recipe
        for recipe in models.FujifilmRecipe.objects.filter(
            pk__in=recipe_ids
        ).prefetch_related("sensors", "sources")
    }
    documents = [
        recipe_to_ofr_dict(recipe=recipes_by_id[recipe_id])
        for recipe_id in recipe_ids
        if recipe_id in recipes_by_id
    ]
    return json.dumps(documents, indent=2)


# Reasons carried by InvalidOFRPayloadError, stable enough to branch or log on.
REASON_INVALID_JSON = "invalid_json"
REASON_NOT_OBJECT_OR_ARRAY = "not_object_or_array"
REASON_ENTRY_NOT_OBJECT = "entry_not_object"
REASON_UNSUPPORTED_VERSION = "unsupported_version"
REASON_INVALID_FIELD = "invalid_field"


@attrs.frozen
class InvalidOFRPayloadError(Exception):
    """
    Raised when an OFR payload, or one entry in it, cannot be read.

    Whole-payload problems (``invalid_json``, ``not_object_or_array``,
    ``entry_not_object``, ``unsupported_version``) come from
    :func:`parse_ofr_payload`; a malformed single entry (``invalid_field``)
    comes from :func:`ofr_entry_to_recipe_data`.
    """

    reason: str


def parse_ofr_payload(*, payload: str) -> tuple[Mapping[str, object], ...]:
    """
    Parse an OFR payload string into its sequence of entry objects.

    Accepts either a single OFR document (a JSON object) or a JSON array of
    them, always returning a tuple of entry mappings. Validates only the
    structure shared by every entry: that the text is JSON, that each entry is
    an object, and that each entry's ``v`` is the supported schema version.
    Converting an entry to recipe data (and validating its settings) is left to
    :func:`ofr_entry_to_recipe_data`, so one bad entry can be reported without
    failing the rest.

    :raises InvalidOFRPayloadError: If the text is not JSON, is neither an
        object nor an array, contains a non-object entry, or contains an entry
        whose schema version is not supported.
    """
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        raise InvalidOFRPayloadError(reason=REASON_INVALID_JSON)

    if isinstance(parsed, dict):
        raw_entries: list[object] = [parsed]
    elif isinstance(parsed, list):
        raw_entries = parsed
    else:
        raise InvalidOFRPayloadError(reason=REASON_NOT_OBJECT_OR_ARRAY)

    entries: list[Mapping[str, object]] = []
    for entry in raw_entries:
        if not isinstance(entry, dict):
            raise InvalidOFRPayloadError(reason=REASON_ENTRY_NOT_OBJECT)
        if entry.get("v") != OFR_SCHEMA_VERSION:
            raise InvalidOFRPayloadError(reason=REASON_UNSUPPORTED_VERSION)
        entries.append(entry)
    return tuple(entries)


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)


def _coerce_wb_shift(value: object) -> int:
    # JSON booleans are ints in Python; reject them so True is not read as 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
    return value


def _number_to_setting_str(value: object) -> str | None:
    """
    Render an OFR JSON number as the signed-free string the recipe data holds.

    ``2`` → ``"2"``, ``0.5`` → ``"0.5"``. A whole-valued float collapses to an
    int form so it matches a value stored without a fractional part.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
    as_float = float(value)
    as_int = int(as_float)
    number: int | float = as_int if as_float == as_int else as_float
    return str(number)


def _parse_sensor_names(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
    names: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
        names.append(item)
    return tuple(names)


def _parse_sources(value: object) -> tuple[recipe_dataclasses.RecipeSourceData, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
    sources: list[recipe_dataclasses.RecipeSourceData] = []
    for item in value:
        if not isinstance(item, dict):
            raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
        url = item.get("url", "")
        attribution = item.get("attribution", "")
        if not isinstance(url, str) or not isinstance(attribution, str):
            raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
        sources.append(
            recipe_dataclasses.RecipeSourceData(url=url, attribution=attribution)
        )
    return tuple(sources)


def ofr_entry_to_recipe_data(
    *, entry: Mapping[str, object]
) -> recipe_dataclasses.FujifilmRecipeData:
    """
    Convert one OFR entry into a :class:`FujifilmRecipeData`.

    Joins ``white_balance="Kelvin"`` and ``wb_kelvin`` back into Filmcase's
    ``"6500K"`` form, turns OFR JSON numbers into the recipe data's string
    scale values, and reads ``sensors`` and ``sources``. For a monochrome
    simulation the color-chrome fields are supplied as ``"Off"`` when omitted
    (OFR drops them for monochrome, but the recipe data always carries them).

    This does not validate settings consistency: that happens downstream in
    ``get_or_create_recipe_from_data`` via ``validate_recipe_data``, so a
    settings-level problem surfaces as an ``InvalidFujifilmRecipeData`` there,
    not here.

    :raises InvalidOFRPayloadError: If a field has the wrong JSON type, a
        Kelvin white balance is missing ``wb_kelvin``, the name fails the
        25-ASCII-character rule, or a sensor name is not recognised.
    """
    film_simulation = str(entry.get("film_simulation", ""))
    is_mono = film_simulation in recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS
    color_chrome_default = "Off" if is_mono else ""

    white_balance = str(entry.get("white_balance", ""))
    if white_balance == "Kelvin":
        kelvin = entry.get("wb_kelvin")
        if isinstance(kelvin, bool) or not isinstance(kelvin, int):
            raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)
        white_balance = f"{kelvin}K"

    try:
        return recipe_dataclasses.FujifilmRecipeData(
            film_simulation=film_simulation,
            d_range_priority=str(entry.get("d_range_priority", "")),
            grain_roughness=str(entry.get("grain_roughness", "")),
            color_chrome_effect=str(entry.get("color_chrome_effect", color_chrome_default)),
            color_chrome_fx_blue=str(entry.get("color_chrome_fx_blue", color_chrome_default)),
            white_balance=white_balance,
            white_balance_red=_coerce_wb_shift(entry.get("white_balance_red", 0)),
            white_balance_blue=_coerce_wb_shift(entry.get("white_balance_blue", 0)),
            sharpness=_number_to_setting_str(entry.get("sharpness")) or "",
            high_iso_nr=_number_to_setting_str(entry.get("high_iso_nr")) or "",
            clarity=_number_to_setting_str(entry.get("clarity")),
            dynamic_range=_optional_str(entry.get("dynamic_range")),
            grain_size=_optional_str(entry.get("grain_size")),
            highlight=_number_to_setting_str(entry.get("highlight")),
            shadow=_number_to_setting_str(entry.get("shadow")),
            color=_number_to_setting_str(entry.get("color")),
            monochromatic_color_warm_cool=_number_to_setting_str(
                entry.get("monochromatic_color_warm_cool")
            ),
            monochromatic_color_magenta_green=_number_to_setting_str(
                entry.get("monochromatic_color_magenta_green")
            ),
            name=str(entry.get("name", "")),
            sensors=_parse_sensor_names(entry.get("sensors")),
            sources=_parse_sources(entry.get("sources")),
        )
    except ValueError:
        # FujifilmRecipeData's attrs validators reject a too-long/non-ASCII name
        # or an unknown sensor name; report it as a bad entry.
        raise InvalidOFRPayloadError(reason=REASON_INVALID_FIELD)

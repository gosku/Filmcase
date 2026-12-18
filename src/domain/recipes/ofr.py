from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import Decimal

from src.data import models
from src.domain.recipes import constants as recipe_constants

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

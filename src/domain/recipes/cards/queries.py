from __future__ import annotations

import json
from collections.abc import Sequence

import attrs
import piexif  # type: ignore[import-untyped]
import zxingcpp  # type: ignore[import-not-found]
from PIL import Image as PILImage

from src.data import models
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import constants as recipe_constants
from src.domain.recipes import normalization as recipe_normalization
from src.domain.recipes import queries as recipe_queries
from src.domain.recipes.cards import dataclasses as card_dataclasses


@attrs.frozen
class FieldLine:
    label: str
    value: str


_LONG_LABELS: dict[str, str] = {
    "sensors": "Sensors",
    "film_simulation": "Film Simulation",
    "dynamic_range": "Dynamic Range",
    "d_range_priority": "D-Range Priority",
    "grain_roughness": "Grain",
    "grain_size": "Grain Size",
    "color_chrome_effect": "Color Chrome",
    "color_chrome_fx_blue": "CC FX Blue",
    "white_balance": "White Balance",
    "white_balance_red": "WB Red",
    "white_balance_blue": "WB Blue",
    "highlight": "Highlight",
    "shadow": "Shadow",
    "color": "Color",
    "sharpness": "Sharpness",
    "high_iso_nr": "High ISO NR",
    "clarity": "Clarity",
    "monochromatic_color_warm_cool": "BW Warm/Cool",
    "monochromatic_color_magenta_green": "BW Mag/Green",
}

_SHORT_LABELS: dict[str, str] = {
    "sensors": "Sensors",
    "film_simulation": "Film Sim",
    "dynamic_range": "DR",
    "d_range_priority": "D-Range",
    "grain_roughness": "Grain",
    "grain_size": "Grain Size",
    "color_chrome_effect": "CC",
    "color_chrome_fx_blue": "CC Blue",
    "white_balance": "WB",
    "white_balance_red": "WB Red",
    "white_balance_blue": "WB Blue",
    "highlight": "HL",
    "shadow": "SH",
    "color": "Color",
    "sharpness": "Sharp",
    "high_iso_nr": "NR",
    "clarity": "Clarity",
    "monochromatic_color_warm_cool": "BW W/C",
    "monochromatic_color_magenta_green": "BW M/G",
}

# Fields that only apply to colour (non-monochromatic) film simulations.
_COLOR_ONLY_FIELDS: frozenset[str] = frozenset({
    "color",
})

# Fields that only apply to monochromatic film simulations.
_MONOCHROME_ONLY_FIELDS: frozenset[str] = frozenset({
    "monochromatic_color_warm_cool",
    "monochromatic_color_magenta_green",
})

# Fields where string value "Off" signals the paired field should be hidden.
_GRAIN_ROUGHNESS_FIELD = "grain_roughness"
_GRAIN_SIZE_FIELD = "grain_size"

# Ordered list of fields to include in card display and JSON payload.
# Order matches the recipe detail view.
_DISPLAY_FIELDS: tuple[str, ...] = (
    "film_simulation",
    "monochromatic_color_warm_cool",
    "monochromatic_color_magenta_green",
    "grain_roughness",
    "grain_size",
    "color_chrome_effect",
    "color_chrome_fx_blue",
    "white_balance",
    "white_balance_red",
    "white_balance_blue",
    "dynamic_range",
    "d_range_priority",
    "highlight",
    "shadow",
    "color",
    "sharpness",
    "high_iso_nr",
    "clarity",
)


def _get_raw_value(recipe: models.FujifilmRecipe, field: str) -> object:
    return getattr(recipe, field)


def _format_value(field: str, raw: object) -> str:
    if field in recipe_queries.DECIMAL_FIELDS:
        return recipe_queries.decimal_str(raw)
    return str(raw)


_DRP_CONTROLLED_FIELDS: frozenset[str] = frozenset({
    "dynamic_range",
    "highlight",
    "shadow",
})


def is_monochromatic(recipe: models.FujifilmRecipe) -> bool:
    """
    Return True when the recipe's film simulation is a black-and-white one.
    """
    return recipe.film_simulation in recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS


def get_sensor_names(recipe: models.FujifilmRecipe) -> tuple[str, ...]:
    """
    Return the recipe's sensor names, sorted, for display on a card.
    """
    return tuple(sorted(recipe.sensors.values_list("name", flat=True)))


def _is_applicable(recipe: models.FujifilmRecipe, field: str) -> bool:
    """
    Return False when a field is semantically inapplicable for this recipe.
    """
    drp_active = recipe.d_range_priority != "Off"
    if field in _COLOR_ONLY_FIELDS and is_monochromatic(recipe):
        return False
    if field in _MONOCHROME_ONLY_FIELDS and not is_monochromatic(recipe):
        return False
    if field == _GRAIN_SIZE_FIELD and recipe.grain_roughness == "Off":
        return False
    if field in _DRP_CONTROLLED_FIELDS and drp_active:
        return False
    return True


def get_recipe_as_json(*, recipe: models.FujifilmRecipe) -> str:
    """
    Return a minified JSON string encoding the recipe (used as QR payload).

    Uses short snake_case keys. Fields that are None and semantically inapplicable
    for the current film simulation are omitted. Values of 0 or other defaults are
    always included. Optional keys (``name``, ``sensors``) are included only when
    non-empty, so a recipe without a name or sensors produces a payload identical
    in shape to a v=1 payload before those keys existed -- save the bumped ``v``.

    ``description`` is intentionally excluded from the QR payload: it is private
    notes, not sharing-relevant settings, and keeps the QR small and reliable.
    """
    payload: dict[str, object] = {"v": _CURRENT_QR_SCHEMA_VERSION}
    if recipe.name:
        payload["name"] = recipe.name
    sensor_names = sorted(recipe.sensors.values_list("name", flat=True))
    if sensor_names:
        payload["sensors"] = sensor_names
    for field in _DISPLAY_FIELDS:
        if not _is_applicable(recipe, field):
            continue
        raw = _get_raw_value(recipe, field)
        if raw is None:
            continue
        if field in recipe_queries.DECIMAL_FIELDS:
            payload[field] = float(raw) if float(raw) != int(float(raw)) else int(float(raw))  # type: ignore[arg-type]
        else:
            payload[field] = raw
    return json.dumps(payload, separators=(",", ":"))


def get_recipe_field_lines(
    *,
    recipe: models.FujifilmRecipe,
    fields: Sequence[str],
    label_style: str = "long",
) -> tuple[FieldLine, ...]:
    """
    Return FieldLines for *fields*, in order, formatted per *label_style*.

    Skips fields that are semantically inapplicable to the recipe (same rules as
    get_recipe_as_json) or whose value is None. This is the shared building block
    for card designs that choose their own field subset and order; it does not
    prepend a Sensors line (designs that want sensors add them explicitly).
    """
    labels = _LONG_LABELS if label_style == "long" else _SHORT_LABELS
    lines: list[FieldLine] = []
    for field in fields:
        if not _is_applicable(recipe, field):
            continue
        raw = _get_raw_value(recipe, field)
        if raw is None:
            continue
        lines.append(FieldLine(label=labels[field], value=_format_value(field, raw)))
    return tuple(lines)


def get_recipe_cover_lines(
    *,
    recipe: models.FujifilmRecipe,
    label_style: str,
) -> tuple[FieldLine, ...]:
    """
    Return display lines for the recipe card formatted per *label_style*.

    *label_style* is ``"long"`` (full labels, e.g. "White Balance") or anything
    else for the short forms (e.g. "WB"). Inapplicable fields (same rules as
    get_recipe_as_json) and null values are omitted. When the recipe has attached
    sensors, a "Sensors" line is prepended to the body so card recipients can see
    compatibility at a glance before reading the settings.
    """
    labels = _LONG_LABELS if label_style == "long" else _SHORT_LABELS
    lines: list[FieldLine] = []
    sensor_names = sorted(recipe.sensors.values_list("name", flat=True))
    if sensor_names:
        lines.append(
            FieldLine(label=labels["sensors"], value=", ".join(sensor_names))
        )
    lines.extend(get_recipe_field_lines(recipe=recipe, fields=_DISPLAY_FIELDS, label_style=label_style))
    return tuple(lines)


@attrs.frozen
class QRCodeNotFoundError(Exception):
    """
    No decodable QR code was found in the image.
    """

    image_path: str = ""


@attrs.frozen
class InvalidQRRecipePayloadError(Exception):
    """
    QR decoded but the content is not a valid QRFujifilmRecipe payload.

    ``reason`` is one of:
      - ``"invalid_json"`` — decoded string is not valid JSON.
      - ``"unsupported_version"`` — ``v`` field is missing or not in the
        accepted set (currently {1, 2}).
      - ``"unknown_fields"`` — payload contains keys outside the known schema.
      - ``"type_mismatch"`` — a field's value has the wrong type, or a
        required field is missing.
      - ``"invalid_field_value"`` — a field's value has the right type but is
        not a legal value (an over-long or non-ASCII name, or an unknown
        sensor name).
    """

    image_path: str = ""
    reason: str = ""


# The version we emit when producing a new QR payload. v=2 added the optional
# ``sensors`` key; existing v=1 payloads continue to decode because they have
# the same shape minus that field.
_CURRENT_QR_SCHEMA_VERSION = 2

# All payload versions we accept on decode. New payloads must equal one of
# these; unknown versions are rejected with ``"unsupported_version"``.
_ACCEPTED_QR_SCHEMA_VERSIONS: frozenset[int] = frozenset({1, 2})

_QR_STR_FIELDS: frozenset[str] = frozenset({
    "film_simulation",
    "grain_roughness",
    "d_range_priority",
    "white_balance",
    "name",
    "dynamic_range",
    "grain_size",
    "color_chrome_effect",
    "color_chrome_fx_blue",
})
_QR_INT_FIELDS: frozenset[str] = frozenset({
    "white_balance_red",
    "white_balance_blue",
})
_QR_DECIMAL_FIELDS: frozenset[str] = frozenset({
    "highlight",
    "shadow",
    "color",
    "sharpness",
    "high_iso_nr",
    "clarity",
    "monochromatic_color_warm_cool",
    "monochromatic_color_magenta_green",
})
# Lists of strings. ``sensors`` is the only one today (introduced in v=2).
_QR_STR_LIST_FIELDS: frozenset[str] = frozenset({
    "sensors",
})
_QR_KNOWN_KEYS: frozenset[str] = (
    frozenset({"v"})
    | _QR_STR_FIELDS
    | _QR_INT_FIELDS
    | _QR_DECIMAL_FIELDS
    | _QR_STR_LIST_FIELDS
)


def _check_payload_types(payload: dict[str, object], *, image_path: str) -> None:
    """
    Raise InvalidQRRecipePayloadError if any present field has the wrong type.

    ``bool`` is explicitly rejected for int/decimal fields because Python treats
    ``bool`` as a subclass of ``int``, which would otherwise let ``true``/``false``
    slip through.
    """
    for key, value in payload.items():
        if key == "v":
            continue
        if key in _QR_STR_FIELDS and not isinstance(value, str):
            raise InvalidQRRecipePayloadError(image_path=image_path, reason="type_mismatch")
        if key in _QR_INT_FIELDS and (isinstance(value, bool) or not isinstance(value, int)):
            raise InvalidQRRecipePayloadError(image_path=image_path, reason="type_mismatch")
        if key in _QR_DECIMAL_FIELDS and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise InvalidQRRecipePayloadError(image_path=image_path, reason="type_mismatch")
        if key in _QR_STR_LIST_FIELDS and (
            not isinstance(value, list)
            or not all(isinstance(item, str) for item in value)
        ):
            raise InvalidQRRecipePayloadError(image_path=image_path, reason="type_mismatch")


# Prefix written by piexif before the payload when embedding recipe JSON.
_EXIF_ASCII_PREFIX = b"ASCII\x00\x00\x00"


def _decode_qr(*, image_path: str) -> str:
    try:
        with PILImage.open(image_path) as pil_img:
            results = zxingcpp.read_barcodes(pil_img)
    except OSError:
        return ""
    return results[0].text if results else ""


def _read_exif_recipe(*, image_path: str) -> str:
    """
    Read the recipe JSON embedded in the EXIF UserComment field, or return an empty string.
    """
    try:
        exif = piexif.load(image_path)
    except Exception:  # noqa: BLE001 — piexif raises bare Exception on malformed files
        return ""
    user_comment = exif.get("Exif", {}).get(piexif.ExifIFD.UserComment, b"")
    if not isinstance(user_comment, bytes) or not user_comment.startswith(_EXIF_ASCII_PREFIX):
        return ""
    return user_comment[len(_EXIF_ASCII_PREFIX):].decode("ascii", errors="replace")


def get_qr_recipe_from_image(*, image_path: str) -> card_dataclasses.QRFujifilmRecipe:
    """
    Decode the QR code embedded in a recipe-card image into a QRFujifilmRecipe.

    :raises QRCodeNotFoundError: If the file cannot be opened as an image or no
        QR code can be decoded from it.
    :raises InvalidQRRecipePayloadError: If the decoded content is not a valid
        QRFujifilmRecipe payload (bad JSON, unsupported schema version, unknown
        fields, or type mismatches).
    """
    data = _decode_qr(image_path=image_path)
    if not data:
        data = _read_exif_recipe(image_path=image_path)
    if not data:
        raise QRCodeNotFoundError(image_path=image_path)

    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        raise InvalidQRRecipePayloadError(image_path=image_path, reason="invalid_json")
    if not isinstance(payload, dict):
        raise InvalidQRRecipePayloadError(image_path=image_path, reason="invalid_json")

    version = payload.get("v")
    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version not in _ACCEPTED_QR_SCHEMA_VERSIONS
    ):
        raise InvalidQRRecipePayloadError(image_path=image_path, reason="unsupported_version")

    unknown = set(payload.keys()) - _QR_KNOWN_KEYS
    if unknown:
        raise InvalidQRRecipePayloadError(image_path=image_path, reason="unknown_fields")

    _check_payload_types(payload, image_path=image_path)

    try:
        return card_dataclasses.QRFujifilmRecipe(**payload)
    except TypeError:
        # A required field is missing, or attrs rejected a value. Either way
        # the payload does not match the schema.
        raise InvalidQRRecipePayloadError(image_path=image_path, reason="type_mismatch")


def _signed_decimal_or_none(value: int | float | None) -> str | None:
    return None if value is None else recipe_queries.decimal_str(value)


def get_recipe_data_from_qr_recipe(
    *, qr_recipe: card_dataclasses.QRFujifilmRecipe, image_path: str,
) -> recipe_dataclasses.FujifilmRecipeData:
    """
    Translate a decoded QRFujifilmRecipe into a FujifilmRecipeData.

    Inverts the formatting decisions made by get_recipe_as_json and fills in
    canonical defaults for fields that the QR payload omits:
      - Decimal fields go from int/float back to signed string ("+1", "-1.5", "0").
      - color_chrome_effect/fx_blue default to "Off" when absent.
      - sharpness/high_iso_nr default to "0" when absent.
      - clarity stays None when absent: it is not applicable on cameras without
        it (pre-X-Trans IV bodies such as the X-T2), where the exporter omits it.
      - highlight/shadow default to "0" when absent.
      - color defaults to "0" when absent; monochromatic_color_* stay None when
        absent, as they are not applicable on cameras without the toning grid.
      - dynamic_range defaults to "" when absent.

    Inapplicable fields are then set to None by normalize_recipe_data():
      - grain_size when grain_roughness is "Off".
      - dynamic_range/highlight/shadow when DRP is active.
      - color for mono sims; mono color fields for colour sims.

    :raises InvalidQRRecipePayloadError: If a field's value passes the payload
        type checks but is rejected by the FujifilmRecipeData validators (an
        over-long or non-ASCII name, or a sensor name this deployment does not
        know).
    """
    try:
        return recipe_normalization.normalize_recipe_data(
            recipe_dataclasses.FujifilmRecipeData(
                name=qr_recipe.name or "",
                film_simulation=qr_recipe.film_simulation,
                grain_roughness=qr_recipe.grain_roughness,
                d_range_priority=qr_recipe.d_range_priority,
                white_balance=qr_recipe.white_balance,
                white_balance_red=qr_recipe.white_balance_red,
                white_balance_blue=qr_recipe.white_balance_blue,
                color_chrome_effect=qr_recipe.color_chrome_effect or "Off",
                color_chrome_fx_blue=qr_recipe.color_chrome_fx_blue or "Off",
                sharpness=_signed_decimal_or_none(qr_recipe.sharpness) or "0",
                high_iso_nr=_signed_decimal_or_none(qr_recipe.high_iso_nr) or "0",
                clarity=_signed_decimal_or_none(qr_recipe.clarity),
                dynamic_range=qr_recipe.dynamic_range if qr_recipe.dynamic_range is not None else "",
                grain_size=qr_recipe.grain_size,
                highlight=_signed_decimal_or_none(qr_recipe.highlight) or "0",
                shadow=_signed_decimal_or_none(qr_recipe.shadow) or "0",
                color=_signed_decimal_or_none(qr_recipe.color) or "0",
                monochromatic_color_warm_cool=_signed_decimal_or_none(qr_recipe.monochromatic_color_warm_cool),
                monochromatic_color_magenta_green=_signed_decimal_or_none(qr_recipe.monochromatic_color_magenta_green),
                # v=1 payloads omit ``sensors``; the dataclass leaves it None there.
                # v=2 payloads may include it; either way we settle on an empty
                # tuple when absent so the FujifilmRecipeData validator is happy.
                sensors=qr_recipe.sensors if qr_recipe.sensors is not None else (),
            )
        )
    except ValueError:
        # The FujifilmRecipeData validators raise plain ValueErrors. Translating
        # them here keeps every bad-payload failure on the same exception, so a
        # single unimportable card is recorded as a failed file by the caller
        # instead of aborting the whole upload.
        raise InvalidQRRecipePayloadError(image_path=image_path, reason="invalid_field_value")

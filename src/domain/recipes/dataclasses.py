from __future__ import annotations

import enum

import attrs

from src.data import models
from src.data import sensors as sensors_module

RECIPE_NAME_MAX_LEN = 25


def _validate_name(instance: object, attribute: attrs.Attribute[str], value: str) -> None:
    if value and (len(value) > RECIPE_NAME_MAX_LEN or not value.isascii()):
        raise ValueError(
            f"Recipe name must be ≤{RECIPE_NAME_MAX_LEN} ASCII characters, got {value!r}"
        )


def _validate_sensors(
    instance: object,
    attribute: attrs.Attribute[tuple[str, ...]],
    value: tuple[str, ...],
) -> None:
    for name in value:
        if name not in sensors_module.SENSOR_NAMES:
            raise ValueError(
                f"Unknown sensor name {name!r}; expected one of {sensors_module.SENSOR_NAMES}"
            )


@attrs.frozen
class RecipeSourceData:
    """
    A published source a recipe came from: an OFR ``sources`` entry.

    Provenance metadata carried alongside the settings. ``attribution`` is the
    human-readable credit (e.g. "Fuji X Weekly"); either value may be empty.
    """

    url: str
    attribution: str = ""


@attrs.frozen
class FujifilmRecipeData:
    film_simulation: str
    d_range_priority: str
    grain_roughness: str
    color_chrome_effect: str
    color_chrome_fx_blue: str
    white_balance: str
    white_balance_red: int
    white_balance_blue: int
    sharpness: str
    high_iso_nr: str
    # None on pre-X-Trans IV sensors (e.g. X-T2), which have no Clarity setting.
    clarity: str | None
    dynamic_range: str | None = None
    grain_size: str | None = None
    highlight: str | None = None
    shadow: str | None = None
    color: str | None = None
    monochromatic_color_warm_cool: str | None = None
    monochromatic_color_magenta_green: str | None = None
    name: str = attrs.field(default="", validator=_validate_name)
    sensors: tuple[str, ...] = attrs.field(default=(), validator=_validate_sensors)
    description: str = ""
    sources: tuple[RecipeSourceData, ...] = ()


class RecipeImportOutcome(enum.Enum):
    """
    What an import did to the library for one incoming recipe.

    A recipe arriving from a shared card is matched against the existing
    library by its settings, so importing it does not necessarily create
    anything.
    """

    CREATED = "created"
    NAME_BACKFILLED = "name_backfilled"  # matched an existing recipe that had no name
    UNCHANGED = "unchanged"  # matched an existing recipe; nothing to add


@attrs.frozen
class UploadedFile:
    """
    Carries the raw bytes of an uploaded image together with its original filename.
    """

    name: str
    content: bytes


@attrs.frozen
class ImportRecipesResult:
    """
    The outcome of importing a batch of files, one entry per file.

    Importing a file does not necessarily add a recipe: the recipe it carries
    is matched against the library by its settings, and may already be there.
    So a successfully imported file lands in ``imported``, and additionally in
    ``created`` if it added a recipe to the library, or in ``updated`` if it
    completed a recipe that was already there by giving it a name.

    A file that matched an existing recipe and had nothing to add appears only
    in ``imported``. Two files carrying the same recipe both appear, so these
    are counts of files, not of distinct recipes.

    Only the QR-card import can tell these apart. The import that reads
    recipes out of image EXIF leaves ``created`` and ``updated`` empty.

    :param imported: recipes read successfully, one per file.
    :param failed: filenames that could not be read.
    :param created: recipes that were new to the library.
    :param updated: recipes that were already in the library and got named.
    """

    imported: tuple[models.FujifilmRecipe, ...]
    failed: tuple[str, ...]
    created: tuple[models.FujifilmRecipe, ...] = ()
    updated: tuple[models.FujifilmRecipe, ...] = ()

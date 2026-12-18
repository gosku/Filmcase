from collections.abc import Mapping

import attrs

from src.data import models
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import ofr
from src.domain.recipes import operations as recipe_operations
from src.domain.recipes import validation as recipe_validation


@attrs.frozen
class InvalidOFRPayloadError(Exception):
    """
    Raised when the pasted OFR payload cannot be read as a whole.

    Covers a payload that is not JSON, is neither an object nor an array, holds
    a non-object entry, or carries an unsupported schema version — the cases
    where there is nothing to import. A single malformed entry does not raise
    this; it is reported as a failed entry in the result instead.
    """

    reason: str


def _entry_label(entry: Mapping[str, object], index: int) -> str:
    """
    A human-readable label for an entry, for reporting a failure.

    Uses the entry's name when it has a usable one, else its 1-based position,
    so a user can tell which pasted recipe could not be imported.
    """
    name = entry.get("name")
    if isinstance(name, str) and name:
        return name
    return f"recipe #{index + 1}"


def import_recipes_from_ofr(*, payload: str) -> recipe_dataclasses.ImportRecipesResult:
    """
    Import every recipe in an OFR payload into the library.

    Parses the payload, then for each entry creates the recipe (or matches an
    existing one, backfilling its name when the entry names a recipe that had
    none). Entries whose field types are wrong or whose settings are invalid
    are recorded as failures while the remaining entries still import.

    The returned ``ImportRecipesResult`` reports every entry that read
    successfully in ``imported``, the subset new to the library in ``created``,
    the subset that named an existing unnamed recipe in ``updated``, and the
    labels of entries that could not be read in ``failed``.

    :raises InvalidOFRPayloadError: If the payload as a whole cannot be read.
    """
    try:
        entries = ofr.parse_ofr_payload(payload=payload)
    except ofr.InvalidOFRPayloadError as exc:
        raise InvalidOFRPayloadError(reason=exc.reason)

    imported: list[models.FujifilmRecipe] = []
    created: list[models.FujifilmRecipe] = []
    updated: list[models.FujifilmRecipe] = []
    failed: list[str] = []

    for index, entry in enumerate(entries):
        try:
            data = ofr.ofr_entry_to_recipe_data(entry=entry)
            recipe, outcome = recipe_operations.get_or_create_recipe_and_backfill_name(
                data=data
            )
        except (ofr.InvalidOFRPayloadError, recipe_validation.InvalidFujifilmRecipeData):
            failed.append(_entry_label(entry, index))
            continue

        imported.append(recipe)
        if outcome is recipe_dataclasses.RecipeImportOutcome.CREATED:
            created.append(recipe)
        elif outcome is recipe_dataclasses.RecipeImportOutcome.NAME_BACKFILLED:
            updated.append(recipe)

    return recipe_dataclasses.ImportRecipesResult(
        imported=tuple(imported),
        failed=tuple(failed),
        created=tuple(created),
        updated=tuple(updated),
    )

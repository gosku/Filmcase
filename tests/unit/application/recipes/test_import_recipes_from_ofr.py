from unittest import mock

import pytest

from src.application.usecases.recipes import import_recipes_from_ofr as uc
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import ofr
from src.domain.recipes.validation import InvalidFujifilmRecipeData

_PARSE = "src.application.usecases.recipes.import_recipes_from_ofr.ofr.parse_ofr_payload"
_CONVERT = "src.application.usecases.recipes.import_recipes_from_ofr.ofr.ofr_entry_to_recipe_data"
_CREATE = (
    "src.application.usecases.recipes.import_recipes_from_ofr"
    ".recipe_operations.get_or_create_recipe_and_backfill_name"
)

_OUTCOME = recipe_dataclasses.RecipeImportOutcome


class TestImportRecipesFromOfr:
    def test_translates_whole_payload_error(self) -> None:
        with mock.patch(
            _PARSE, side_effect=ofr.InvalidOFRPayloadError(reason=ofr.REASON_INVALID_JSON)
        ):
            with pytest.raises(uc.InvalidOFRPayloadError) as exc:
                uc.import_recipes_from_ofr(payload="nope")

        assert exc.value.reason == ofr.REASON_INVALID_JSON

    def test_buckets_outcomes_across_entries(self) -> None:
        entries = [{"name": "New"}, {"name": "Named"}, {"name": "Same"}]
        new_recipe, named_recipe, same_recipe = mock.Mock(), mock.Mock(), mock.Mock()

        with mock.patch(_PARSE, return_value=tuple(entries)):
            with mock.patch(_CONVERT, return_value=mock.Mock()):
                with mock.patch(
                    _CREATE,
                    side_effect=[
                        (new_recipe, _OUTCOME.CREATED),
                        (named_recipe, _OUTCOME.NAME_BACKFILLED),
                        (same_recipe, _OUTCOME.UNCHANGED),
                    ],
                ):
                    result = uc.import_recipes_from_ofr(payload="[...]")

        assert result.imported == (new_recipe, named_recipe, same_recipe)
        assert result.created == (new_recipe,)
        assert result.updated == (named_recipe,)
        assert result.failed == ()

    def test_records_a_conversion_failure_and_continues(self) -> None:
        entries = [{"name": "Good"}, {"name": "Bad"}]
        good_recipe = mock.Mock()

        with mock.patch(_PARSE, return_value=tuple(entries)):
            with mock.patch(
                _CONVERT,
                side_effect=[
                    mock.Mock(),
                    ofr.InvalidOFRPayloadError(reason=ofr.REASON_INVALID_FIELD),
                ],
            ):
                with mock.patch(_CREATE, return_value=(good_recipe, _OUTCOME.CREATED)):
                    result = uc.import_recipes_from_ofr(payload="[...]")

        assert result.imported == (good_recipe,)
        assert result.created == (good_recipe,)
        assert result.failed == ("Bad",)

    def test_records_a_validation_failure_and_continues(self) -> None:
        entries = [{"name": "Good"}, {"name": "Invalid"}]
        good_recipe = mock.Mock()

        with mock.patch(_PARSE, return_value=tuple(entries)):
            with mock.patch(_CONVERT, return_value=mock.Mock()):
                with mock.patch(
                    _CREATE,
                    side_effect=[
                        (good_recipe, _OUTCOME.CREATED),
                        InvalidFujifilmRecipeData("color", None),
                    ],
                ):
                    result = uc.import_recipes_from_ofr(payload="[...]")

        assert result.imported == (good_recipe,)
        assert result.failed == ("Invalid",)

    def test_unnamed_failed_entry_is_labelled_by_position(self) -> None:
        entries = [{"film_simulation": "Provia"}]

        with mock.patch(_PARSE, return_value=tuple(entries)):
            with mock.patch(
                _CONVERT,
                side_effect=ofr.InvalidOFRPayloadError(reason=ofr.REASON_INVALID_FIELD),
            ):
                result = uc.import_recipes_from_ofr(payload="[...]")

        assert result.failed == ("recipe #1",)

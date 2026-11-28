import pytest

from src.domain.recipes.queries import recipe_card_preview_is_renderable
from tests.factories import FujifilmRecipeFactory, ImageFactory

pytestmark = pytest.mark.django_db


class TestRecipeCardPreviewIsRenderable:
    def test_true_for_an_existing_recipe_without_an_image(self) -> None:
        recipe = FujifilmRecipeFactory()

        assert recipe_card_preview_is_renderable(recipe_id=recipe.pk, image_id=None) is True

    def test_true_when_both_recipe_and_image_exist(self) -> None:
        recipe = FujifilmRecipeFactory()
        image = ImageFactory(fujifilm_recipe=recipe)

        assert recipe_card_preview_is_renderable(recipe_id=recipe.pk, image_id=image.pk) is True

    def test_false_when_the_recipe_is_missing(self) -> None:
        assert recipe_card_preview_is_renderable(recipe_id=99999, image_id=None) is False

    def test_false_when_the_chosen_image_is_missing(self) -> None:
        recipe = FujifilmRecipeFactory()

        assert recipe_card_preview_is_renderable(recipe_id=recipe.pk, image_id=99999) is False

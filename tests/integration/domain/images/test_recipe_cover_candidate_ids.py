from datetime import datetime, timezone

import pytest

from src.domain.images.queries import get_recipe_cover_candidate_ids
from tests.factories import FujifilmRecipeFactory, ImageFactory

pytestmark = pytest.mark.django_db


def _dt(year: int) -> datetime:
    return datetime(year, 1, 1, tzinfo=timezone.utc)


class TestGetRecipeCoverCandidateIds:
    def test_orders_by_rating_then_recency(self) -> None:
        recipe = FujifilmRecipeFactory()
        low = ImageFactory(fujifilm_recipe=recipe, rating=1, taken_at=_dt(2026))
        high_old = ImageFactory(fujifilm_recipe=recipe, rating=5, taken_at=_dt(2020))
        high_new = ImageFactory(fujifilm_recipe=recipe, rating=5, taken_at=_dt(2026))

        ids = get_recipe_cover_candidate_ids(recipe_id=recipe.pk, limit=12)

        assert ids == [high_new.pk, high_old.pk, low.pk]

    def test_respects_the_limit(self) -> None:
        recipe = FujifilmRecipeFactory()
        ImageFactory.create_batch(5, fujifilm_recipe=recipe)

        ids = get_recipe_cover_candidate_ids(recipe_id=recipe.pk, limit=3)

        assert len(ids) == 3

    def test_only_returns_this_recipe_s_images(self) -> None:
        recipe = FujifilmRecipeFactory()
        other = FujifilmRecipeFactory()
        mine = ImageFactory(fujifilm_recipe=recipe)
        ImageFactory(fujifilm_recipe=other)

        ids = get_recipe_cover_candidate_ids(recipe_id=recipe.pk, limit=12)

        assert ids == [mine.pk]

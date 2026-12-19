import pytest

from src.data import models
from src.services import events
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes.operations import set_recipe_sources
from tests.factories import FujifilmRecipeFactory


def _source(url: str, attribution: str = "") -> recipe_dataclasses.RecipeSourceData:
    return recipe_dataclasses.RecipeSourceData(url=url, attribution=attribution)


@pytest.mark.django_db
class TestSetRecipeSources:
    def test_creates_source_rows_in_order(self) -> None:
        recipe = FujifilmRecipeFactory()

        set_recipe_sources(
            recipe=recipe,
            sources=[
                _source("https://a.example", "First"),
                _source("https://b.example", "Second"),
            ],
        )

        rows = list(recipe.sources.order_by("id"))
        assert [(r.url, r.attribution) for r in rows] == [
            ("https://a.example", "First"),
            ("https://b.example", "Second"),
        ]

    def test_replaces_existing_sources(self) -> None:
        recipe = FujifilmRecipeFactory()
        set_recipe_sources(recipe=recipe, sources=[_source("https://old.example")])

        set_recipe_sources(recipe=recipe, sources=[_source("https://new.example")])

        rows = list(recipe.sources.all())
        assert [r.url for r in rows] == ["https://new.example"]

    def test_empty_sequence_clears_sources(self) -> None:
        recipe = FujifilmRecipeFactory()
        set_recipe_sources(recipe=recipe, sources=[_source("https://a.example")])

        set_recipe_sources(recipe=recipe, sources=[])

        assert list(recipe.sources.all()) == []

    def test_does_not_affect_another_recipes_sources(self) -> None:
        keep = FujifilmRecipeFactory()
        other = FujifilmRecipeFactory()
        set_recipe_sources(recipe=keep, sources=[_source("https://keep.example")])

        set_recipe_sources(recipe=other, sources=[_source("https://other.example")])

        assert [r.url for r in keep.sources.all()] == ["https://keep.example"]


@pytest.mark.django_db
class TestSetRecipeSourcesEventPublishing:
    def test_publishes_recipe_sources_set_event(
        self, captured_logs: list[dict[str, object]]
    ) -> None:
        recipe = FujifilmRecipeFactory()

        set_recipe_sources(
            recipe=recipe,
            sources=[_source("https://a.example"), _source("https://b.example")],
        )

        sources_set = [
            e for e in captured_logs if e.get("event_type") == events.RECIPE_SOURCES_SET
        ]
        assert len(sources_set) == 1
        assert sources_set[0]["recipe_id"] == recipe.pk
        assert sources_set[0]["source_count"] == 2

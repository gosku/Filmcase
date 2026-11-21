import pytest

from src.domain.recipes.queries import build_comparison_panel
from tests.factories import FujifilmRecipeFactory, ImageFactory

pytestmark = pytest.mark.django_db


class TestBuildComparisonPanel:
    def test_returns_none_when_no_id_resolves(self) -> None:
        assert build_comparison_panel(path_ids=[99999]) is None

    def test_single_recipe_renders_the_reference_alone(self) -> None:
        recipe = FujifilmRecipeFactory(name="Portra", film_simulation="Provia")
        ImageFactory(fujifilm_recipe=recipe)

        panel = build_comparison_panel(path_ids=[recipe.pk])

        assert panel is not None
        assert panel.reference.id == recipe.pk
        assert panel.reference.label == "Portra"
        assert "1 image" in panel.reference.meta
        assert panel.compared is None
        assert panel.similarity is None
        assert panel.path_nodes == ()

    def test_two_recipes_compare_first_against_last(self) -> None:
        reference = FujifilmRecipeFactory(name="A")
        compared = FujifilmRecipeFactory(name="B")

        panel = build_comparison_panel(path_ids=[reference.pk, compared.pk])

        assert panel is not None
        assert panel.reference.id == reference.pk
        assert panel.compared is not None
        assert panel.compared.id == compared.pk
        assert panel.similarity is not None
        assert 0 <= panel.similarity.similarity_pct <= 100
        # The reference label carries no image-count meta in compare mode.
        assert panel.reference.meta == ""

    def test_single_hop_omits_the_path_breakdown(self) -> None:
        reference = FujifilmRecipeFactory(name="A")
        compared = FujifilmRecipeFactory(name="B")

        panel = build_comparison_panel(path_ids=[reference.pk, compared.pk])

        assert panel is not None
        # Only two nodes: the property list already shows the change.
        assert panel.path_nodes == ()

    def test_longer_path_keeps_the_breakdown(self) -> None:
        a = FujifilmRecipeFactory(name="A")
        b = FujifilmRecipeFactory(name="B")
        c = FujifilmRecipeFactory(name="C")

        panel = build_comparison_panel(path_ids=[a.pk, b.pk, c.pk])

        assert panel is not None
        assert [node.recipe_id for node in panel.path_nodes] == [a.pk, b.pk, c.pk]

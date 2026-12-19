import pytest

from src.application.usecases.recipes.build_graph import (
    RecipeNeighbourhoodResult,
    RecipeNetworkResult,
    build_recipe_neighbourhood,
    build_recipe_network,
)
from src.domain.recipes.filter_queries import SENSOR_NONE_VALUE
from src.domain.recipes.graph import RecipeTreeData
from src.domain.recipes.operations import set_recipe_sensors
from src.domain.recipes.queries import get_all_sensor_names
from src.domain.recipes.similarity import compute_similarity
from tests.factories import FujifilmRecipeFactory, ImageFactory


@pytest.mark.django_db
class TestBuildRecipeNetwork:
    def test_returns_frozen_result(self):
        FujifilmRecipeFactory(film_simulation="Provia")

        result = build_recipe_network(film_simulation="Provia")

        assert isinstance(result, RecipeNetworkResult)
        assert isinstance(result.graph_data, RecipeTreeData)

    def test_active_film_simulation_matches_argument(self):
        FujifilmRecipeFactory(film_simulation="Velvia")

        result = build_recipe_network(film_simulation="Velvia")

        assert result.active_film_simulation == "Velvia"

    def test_nodes_contain_only_recipes_for_given_film_sim(self):
        provia = FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Velvia")

        result = build_recipe_network(film_simulation="Provia")

        node_ids = {n.id for n in result.graph_data.nodes}
        assert provia.pk in node_ids
        assert len(node_ids) == 1

    def test_empty_graph_when_no_recipes_for_film_sim(self):
        FujifilmRecipeFactory(film_simulation="Velvia")

        result = build_recipe_network(film_simulation="Provia")

        assert result.graph_data.nodes == ()
        assert result.graph_data.edges == ()

    def test_film_simulations_includes_sims_with_multiple_recipes(self):
        FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Velvia", grain_roughness="Strong")

        result = build_recipe_network(film_simulation="Provia")

        assert "Provia" in result.film_simulations
        assert "Velvia" in result.film_simulations

    def test_film_simulations_excludes_sims_with_only_one_recipe(self):
        FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        FujifilmRecipeFactory(film_simulation="Velvia")

        result = build_recipe_network(film_simulation="Provia")

        assert "Velvia" not in result.film_simulations

    def test_film_simulations_is_sorted(self):
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Velvia", grain_roughness="Strong")
        FujifilmRecipeFactory(film_simulation="ACROS")
        FujifilmRecipeFactory(film_simulation="ACROS", grain_roughness="Strong")
        FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = build_recipe_network(film_simulation="Velvia")

        assert list(result.film_simulations) == sorted(result.film_simulations)

    def test_node_image_count_reflects_actual_images(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        ImageFactory.create_batch(4, fujifilm_recipe=recipe)

        result = build_recipe_network(film_simulation="Provia")

        node = next(n for n in result.graph_data.nodes if n.id == recipe.pk)
        assert node.image_count == 4

    def test_image_counts_from_other_film_sims_not_included(self):
        provia = FujifilmRecipeFactory(film_simulation="Provia")
        velvia = FujifilmRecipeFactory(film_simulation="Velvia")
        ImageFactory.create_batch(2, fujifilm_recipe=provia)
        ImageFactory.create_batch(10, fujifilm_recipe=velvia)

        result = build_recipe_network(film_simulation="Provia")

        node = next(n for n in result.graph_data.nodes if n.id == provia.pk)
        assert node.image_count == 2

    def test_named_only_drops_unnamed_recipes(self):
        named = FujifilmRecipeFactory(
            film_simulation="Provia", name="Named", grain_roughness="Off",
            white_balance_red=0, white_balance_blue=0,
        )
        unnamed = FujifilmRecipeFactory(
            film_simulation="Provia", name="", grain_roughness="Strong",
            white_balance_red=0, white_balance_blue=0,
        )

        result = build_recipe_network(film_simulation="Provia", named_only=True)

        node_ids = {n.id for n in result.graph_data.nodes}
        assert named.pk in node_ids
        assert unnamed.pk not in node_ids

    def test_named_only_is_off_by_default(self):
        FujifilmRecipeFactory(film_simulation="Provia", name="Named")
        unnamed = FujifilmRecipeFactory(film_simulation="Provia", name="", grain_roughness="Strong")

        result = build_recipe_network(film_simulation="Provia")

        assert unnamed.pk in {n.id for n in result.graph_data.nodes}
        assert result.named_only is False

    def test_named_only_keeps_the_root_even_when_unnamed(self):
        # The most-used recipe anchors the tree. Some film simulations have an
        # unnamed most-used recipe, and the graph must still have a root.
        unnamed_root = FujifilmRecipeFactory(film_simulation="Provia", name="")
        ImageFactory.create_batch(5, fujifilm_recipe=unnamed_root)
        FujifilmRecipeFactory(film_simulation="Provia", name="Named", grain_roughness="Strong")

        result = build_recipe_network(film_simulation="Provia", named_only=True)

        assert result.graph_data.root_id == unnamed_root.pk
        assert unnamed_root.pk in {n.id for n in result.graph_data.nodes}

    def test_recipes_by_similarity_orders_closest_first(self):
        # The root leads (most-used), then recipes by how close they are to it.
        # A less-used but more similar recipe outranks a busier, more distant one.
        root = FujifilmRecipeFactory(film_simulation="Provia", name="Root", highlight=0, white_balance_red=0)
        near = FujifilmRecipeFactory(film_simulation="Provia", name="Near", highlight=1, white_balance_red=0)
        far = FujifilmRecipeFactory(film_simulation="Provia", name="Far", highlight=4, white_balance_red=0)
        ImageFactory.create_batch(9, fujifilm_recipe=root)
        ImageFactory.create_batch(1, fujifilm_recipe=near)
        ImageFactory.create_batch(5, fujifilm_recipe=far)

        result = build_recipe_network(film_simulation="Provia")

        assert [row.id for row in result.recipes_by_similarity] == [root.pk, near.pk, far.pk]

    def test_recipes_by_similarity_breaks_ties_on_usage(self):
        # Equally similar recipes fall back to most-used first. The two non-root
        # recipes sit the same numeric distance either side of the root, so they
        # are equally similar to it but remain distinct rows.
        root = FujifilmRecipeFactory(film_simulation="Provia", name="Root", highlight=1, white_balance_red=0)
        busy = FujifilmRecipeFactory(film_simulation="Provia", name="Busy", highlight=3, white_balance_red=0)
        quiet = FujifilmRecipeFactory(film_simulation="Provia", name="Quiet", highlight=-1, white_balance_red=0)
        ImageFactory.create_batch(9, fujifilm_recipe=root)
        ImageFactory.create_batch(5, fujifilm_recipe=busy)
        ImageFactory.create_batch(2, fujifilm_recipe=quiet)

        result = build_recipe_network(film_simulation="Provia")

        assert [row.id for row in result.recipes_by_similarity] == [root.pk, busy.pk, quiet.pk]

    def test_recipes_by_similarity_breaks_ties_on_label(self):
        # Equally similar, equally used recipes all share a count of zero, so
        # without the label tie-break the sidebar order would wander between
        # requests. The two leaves sit the same distance either side of the root.
        FujifilmRecipeFactory(film_simulation="Provia", name="Root", highlight=1, white_balance_red=0)
        FujifilmRecipeFactory(film_simulation="Provia", name="Zulu", highlight=3, white_balance_red=0)
        FujifilmRecipeFactory(film_simulation="Provia", name="Alpha", highlight=-1, white_balance_red=0)

        result = build_recipe_network(film_simulation="Provia")

        assert [row.label for row in result.recipes_by_similarity] == ["Root", "Alpha", "Zulu"]

    def test_recipes_by_similarity_covers_every_node(self):
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = build_recipe_network(film_simulation="Provia")

        assert {row.id for row in result.recipes_by_similarity} == {n.id for n in result.graph_data.nodes}

    def test_recipes_by_similarity_is_empty_when_no_recipes(self):
        result = build_recipe_network(film_simulation="Provia")

        assert result.recipes_by_similarity == ()

    def test_edges_connect_recipes_within_film_sim(self):
        r1 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off", white_balance_red=0, white_balance_blue=0)
        r2 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong", white_balance_red=0, white_balance_blue=0)

        result = build_recipe_network(film_simulation="Provia")

        assert len(result.graph_data.edges) == 1
        edge = result.graph_data.edges[0]
        assert {edge.source, edge.target} == {r1.pk, r2.pk}

    def test_available_sensors_lists_only_sensors_in_use(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=recipe, sensor_names=("X-Trans IV",))

        result = build_recipe_network(film_simulation="Provia")

        assert result.available_sensors == get_all_sensor_names()
        assert "X-Trans IV" in result.available_sensors
        assert "X-Trans III" not in result.available_sensors

    def test_selected_sensors_echoes_the_argument(self):
        FujifilmRecipeFactory(film_simulation="Provia")

        result = build_recipe_network(
            film_simulation="Provia", sensor_values=["X-Trans IV"],
        )

        assert result.selected_sensors == ("X-Trans IV",)

    def test_has_sensorless_recipes_true_when_a_recipe_lacks_a_sensor(self):
        FujifilmRecipeFactory(film_simulation="Provia")

        result = build_recipe_network(film_simulation="Provia")

        assert result.has_sensorless_recipes is True

    def test_has_sensorless_recipes_false_when_every_recipe_has_a_sensor(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=recipe, sensor_names=("X-Trans IV",))

        result = build_recipe_network(film_simulation="Provia")

        assert result.has_sensorless_recipes is False

    def test_sensor_filter_centers_a_recipe_matching_the_selection(self):
        # The bug: with only X-Trans III selected, the busier X-Trans IV recipe
        # must not become the root; the X-Trans III recipe is centred instead.
        iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(5, fujifilm_recipe=iv)
        iii = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        result = build_recipe_network(
            film_simulation="Provia", sensor_values=["X-Trans III"],
        )

        assert result.graph_data.root_id == iii.pk

    def test_sensor_filter_lists_only_film_sims_present_in_the_selection(self):
        prov = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=prov, sensor_names=("X-Trans III",))
        velv = FujifilmRecipeFactory(film_simulation="Velvia")
        set_recipe_sensors(recipe=velv, sensor_names=("X-Trans IV",))

        result = build_recipe_network(
            film_simulation="Provia", sensor_values=["X-Trans III"],
        )

        assert "Provia" in result.film_simulations
        assert "Velvia" not in result.film_simulations

    def test_falls_back_to_first_film_sim_when_the_requested_one_is_filtered_out(self):
        prov = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=prov, sensor_names=("X-Trans IV",))
        acros = FujifilmRecipeFactory(film_simulation="Acros STD")
        set_recipe_sensors(recipe=acros, sensor_names=("X-Trans III",))

        # Provia has no X-Trans III recipe, so the graph falls back to Acros STD.
        result = build_recipe_network(
            film_simulation="Provia", sensor_values=["X-Trans III"],
        )

        assert result.active_film_simulation == "Acros STD"
        assert result.graph_data.root_id == acros.pk

    def test_empty_sensor_filter_includes_every_recipe(self):
        with_iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=with_iv, sensor_names=("X-Trans IV",))
        without = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = build_recipe_network(film_simulation="Provia")

        node_ids = {node.id for node in result.graph_data.nodes}
        assert node_ids == {with_iv.pk, without.pk}

    def test_sensor_filter_restricts_nodes_to_the_selected_sensor(self):
        # The default (most-used) recipe matches the filter, so it is the root.
        with_iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=with_iv, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(3, fujifilm_recipe=with_iv)
        with_iii = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        set_recipe_sensors(recipe=with_iii, sensor_names=("X-Trans III",))

        result = build_recipe_network(
            film_simulation="Provia", sensor_values=["X-Trans IV"],
        )

        node_ids = {node.id for node in result.graph_data.nodes}
        assert node_ids == {with_iv.pk}


def _recipe(film_simulation="Provia", **kwargs):
    """Create a recipe with sequence-driven fields pinned so hamming distances
    depend only on the fields under test."""
    defaults = {
        "film_simulation": film_simulation,
        "white_balance_red": 0,
        "white_balance_blue": 0,
    }
    defaults.update(kwargs)
    return FujifilmRecipeFactory(**defaults)


@pytest.mark.django_db
class TestBuildRecipeNeighbourhood:
    def test_returns_frozen_result(self):
        root = _recipe()

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert isinstance(result, RecipeNeighbourhoodResult)
        assert isinstance(result.graph_data, RecipeTreeData)

    def test_root_is_the_given_recipe(self):
        root = _recipe()

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert result.graph_data.root_id == root.pk

    def test_root_label_uses_recipe_name(self):
        root = _recipe()
        root.name = "My Provia"

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert result.root_label == "My Provia"

    def test_root_label_falls_back_to_id_prefix(self):
        root = _recipe()
        assert root.name == ""

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert result.root_label == f"#{root.pk}"

    def test_min_similarity_is_echoed_back(self):
        root = _recipe()

        result = build_recipe_neighbourhood(root=root, min_similarity=0.6)

        assert result.min_similarity == 0.6

    def test_nearby_recipe_is_included(self):
        root = _recipe(grain_roughness="Off")
        close = _recipe(grain_roughness="Strong")

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert close.pk in {n.id for n in result.graph_data.nodes}

    def test_recipe_below_the_similarity_floor_is_excluded(self):
        root = _recipe(film_simulation="Provia", color_chrome_effect="Off")
        near = _recipe(film_simulation="Provia", color_chrome_effect="Strong")  # extras only
        far = _recipe(film_simulation="Acros STD")  # colour to B&W: a large drop

        near_score = compute_similarity(a=root, b=near)
        far_score = compute_similarity(a=root, b=far)
        floor = (near_score + far_score) / 2

        result = build_recipe_neighbourhood(root=root, min_similarity=floor)

        node_ids = {n.id for n in result.graph_data.nodes}
        assert near.pk in node_ids
        assert far.pk not in node_ids

    def test_recipes_from_other_film_simulations_are_included(self):
        # Unlike the film-sim network, the neighbourhood spans film simulations.
        root = _recipe(film_simulation="Provia")
        other_sim = _recipe(film_simulation="Velvia")

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert other_sim.pk in {n.id for n in result.graph_data.nodes}

    def test_node_image_count_reflects_actual_images(self):
        root = _recipe()
        ImageFactory.create_batch(3, fujifilm_recipe=root)

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        node = next(n for n in result.graph_data.nodes if n.id == root.pk)
        assert node.image_count == 3

    def test_solo_root_produces_a_single_node_and_no_edges(self):
        root = _recipe()

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert len(result.graph_data.nodes) == 1
        assert result.graph_data.edges == ()

    def test_named_only_drops_unnamed_neighbours(self):
        root = _recipe(grain_roughness="Off")
        named = _recipe(grain_roughness="Strong")
        named.name = "Named neighbour"
        named.save()
        unnamed = _recipe(grain_size="Large")

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0, named_only=True)

        node_ids = {n.id for n in result.graph_data.nodes}
        assert named.pk in node_ids
        assert unnamed.pk not in node_ids

    def test_named_only_is_off_by_default(self):
        root = _recipe(grain_roughness="Off")
        unnamed = _recipe(grain_roughness="Strong")

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert unnamed.pk in {n.id for n in result.graph_data.nodes}
        assert result.named_only is False

    def test_named_only_keeps_an_unnamed_root(self):
        root = _recipe()
        assert root.name == ""

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0, named_only=True)

        assert result.graph_data.root_id == root.pk

    def test_nodes_carry_similarity_to_the_root(self):
        root = _recipe(color_chrome_effect="Off")
        other = _recipe(color_chrome_effect="Strong")

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        similarity = {n.id: n.similarity for n in result.graph_data.nodes}
        assert similarity[root.pk] == pytest.approx(1.0)
        assert similarity[other.pk] == pytest.approx(compute_similarity(a=root, b=other))

    def test_path_sums_match_distance_from_root(self):
        # The layout is Hamming: the edge distances along each node's path to the
        # root sum to the node's own distance from the root.
        root = _recipe(grain_roughness="Off", grain_size="Off", color_chrome_effect="Off")
        a = _recipe(grain_roughness="Strong", grain_size="Off", color_chrome_effect="Off")
        b = _recipe(grain_roughness="Strong", grain_size="Large", color_chrome_effect="Off")

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        parent_of = {e.target: e.source for e in result.graph_data.edges}
        distance_of = {e.target: e.distance for e in result.graph_data.edges}
        node_distance = {n.id: n.distance for n in result.graph_data.nodes}

        for recipe in [a, b]:
            pk = recipe.pk
            total = 0
            while pk in parent_of:
                total += distance_of[pk]
                pk = parent_of[pk]
            assert total == node_distance[recipe.pk]

    def test_available_sensors_lists_only_sensors_in_use(self):
        root = _recipe()
        set_recipe_sensors(recipe=root, sensor_names=("X-Trans IV",))

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert result.available_sensors == get_all_sensor_names()
        assert "X-Trans IV" in result.available_sensors
        assert "X-Trans III" not in result.available_sensors

    def test_selected_sensors_echoes_the_argument(self):
        root = _recipe()

        result = build_recipe_neighbourhood(
            root=root, min_similarity=0.0, sensor_values=["X-Trans IV"],
        )

        assert result.selected_sensors == ("X-Trans IV",)

    def test_has_sensorless_recipes_true_when_a_recipe_lacks_a_sensor(self):
        root = _recipe()  # no sensor assigned

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert result.has_sensorless_recipes is True

    def test_has_sensorless_recipes_false_when_every_recipe_has_a_sensor(self):
        root = _recipe()
        set_recipe_sensors(recipe=root, sensor_names=("X-Trans IV",))

        result = build_recipe_neighbourhood(root=root, min_similarity=0.0)

        assert result.has_sensorless_recipes is False

    def test_sensor_filter_restricts_neighbours_to_the_selected_sensor(self):
        root = _recipe()
        with_iv = _recipe(white_balance_red=1)
        set_recipe_sensors(recipe=with_iv, sensor_names=("X-Trans IV",))
        with_iii = _recipe(white_balance_red=2)
        set_recipe_sensors(recipe=with_iii, sensor_names=("X-Trans III",))

        result = build_recipe_neighbourhood(
            root=root, min_similarity=0.0, sensor_values=["X-Trans IV"],
        )

        node_ids = {node.id for node in result.graph_data.nodes}
        assert with_iv.pk in node_ids
        assert with_iii.pk not in node_ids

    def test_sensor_filter_keeps_the_root_even_when_it_lacks_the_sensor(self):
        root = _recipe()
        set_recipe_sensors(recipe=root, sensor_names=("X-Trans III",))

        result = build_recipe_neighbourhood(
            root=root, min_similarity=0.0, sensor_values=["X-Trans IV"],
        )

        assert result.graph_data.root_id == root.pk
        assert root.pk in {node.id for node in result.graph_data.nodes}

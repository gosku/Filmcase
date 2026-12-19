from collections.abc import Sequence

import attrs

from src.data import models
from src.domain.recipes import graph as recipe_graph
from src.domain.recipes import queries as recipe_queries
from src.domain.recipes import similarity as recipe_similarity
from src.domain.settings import queries as settings_queries


def _similarity_weights() -> tuple[float, float]:
    """Read the runtime identity/extras weights (ADR 019 A/B) as one pair."""
    return (
        settings_queries.get_recipe_similarity_identity_weight(),
        settings_queries.get_recipe_similarity_extras_weight(),
    )


@attrs.frozen
class RecipeNetworkResult:
    graph_data: recipe_graph.RecipeTreeData
    film_simulations: tuple[str, ...]
    active_film_simulation: str
    named_only: bool
    recipes_by_similarity: tuple[recipe_graph.RecipeTreeNode, ...]
    available_sensors: tuple[str, ...]
    selected_sensors: tuple[str, ...]
    has_sensorless_recipes: bool


@attrs.frozen
class RecipeNeighbourhoodResult:
    graph_data: recipe_graph.RecipeTreeData
    root_label: str
    min_similarity: float
    named_only: bool
    recipes_by_similarity: tuple[recipe_graph.RecipeTreeNode, ...]
    available_sensors: tuple[str, ...]
    selected_sensors: tuple[str, ...]
    has_sensorless_recipes: bool


def _by_similarity(
    nodes: tuple[recipe_graph.RecipeTreeNode, ...],
) -> tuple[recipe_graph.RecipeTreeNode, ...]:
    """
    Order graph nodes for the sidebar list: closest to the root first.

    Sorted by descending similarity to the root (the root itself is 1.0, so it
    leads the list). Ties fall back to most-used, then label, which keeps the
    order stable across requests when several recipes are equally similar.
    """
    return tuple(
        sorted(nodes, key=lambda node: (-node.similarity, -node.image_count, node.label))
    )


def build_recipe_network(
    *,
    film_simulation: str,
    named_only: bool = False,
    sensor_values: Sequence[str] = (),
) -> RecipeNetworkResult:
    """
    Build a spanning tree of recipes for a single film simulation.

    The tree is rooted at the most-used recipe for that film simulation (the one
    with the most images; ties broken by lowest pk). All recipes for the film
    simulation are included regardless of distance from root. The full list of
    distinct film simulations is returned alongside the graph so the caller can
    render a filter control.

    When *named_only* is set, unnamed recipes are dropped before the tree is
    built, so it stays a connected spanning tree over the recipes that remain.

    When *sensor_values* is non-empty, only recipes matching that sensor
    selection are included; the selector's film simulations and the centred
    (most-used) recipe are both restricted to that selection too, so the graph
    never centres on a recipe the filter hides. When the requested film
    simulation has no recipes under the filter, the first film simulation the
    filter still offers is used instead. The list of sensors in use is always
    returned as ``available_sensors`` so the caller can render the filter control.
    """
    available_sensors = recipe_queries.get_all_sensor_names()
    selected_sensors = tuple(sensor_values)
    has_sensorless_recipes = recipe_queries.sensorless_recipes_exist()
    film_simulations = tuple(
        recipe_queries.get_film_simulations_with_multiple_recipes(sensor_values=sensor_values)
    )
    # A sensor filter can hide the requested film simulation entirely; fall back
    # to the first one the filter still offers so the graph centres on a recipe
    # that actually matches the selection rather than rendering empty.
    active_film_simulation = film_simulation
    if film_simulations and active_film_simulation not in film_simulations:
        active_film_simulation = film_simulations[0]

    recipes = recipe_queries.get_recipes_by_film_simulation(
        film_simulation=active_film_simulation, sensor_values=sensor_values,
    )

    if not recipes:
        return RecipeNetworkResult(
            graph_data=recipe_graph.RecipeTreeData(root_id=None, nodes=(), edges=()),
            film_simulations=film_simulations,
            active_film_simulation=active_film_simulation,
            named_only=named_only,
            recipes_by_similarity=(),
            available_sensors=available_sensors,
            selected_sensors=selected_sensors,
            has_sensorless_recipes=has_sensorless_recipes,
        )

    image_counts = recipe_queries.get_image_counts_for_film_simulation(
        film_simulation=active_film_simulation
    )
    default_recipe = recipe_queries.get_default_recipe_for_film_simulation(
        film_simulation=active_film_simulation, sensor_values=sensor_values,
    )
    assert default_recipe is not None  # guaranteed: recipes is non-empty

    candidates = recipes
    if named_only:
        candidates = recipe_graph.named_recipes(root=default_recipe, all_recipes=recipes)

    identity_weight, extras_weight = _similarity_weights()
    graph_data = recipe_graph.build_recipe_tree(
        root=default_recipe,
        candidates=candidates,
        image_counts=image_counts,
        identity_weight=identity_weight,
        extras_weight=extras_weight,
    )
    return RecipeNetworkResult(
        graph_data=graph_data,
        film_simulations=film_simulations,
        active_film_simulation=active_film_simulation,
        named_only=named_only,
        recipes_by_similarity=_by_similarity(graph_data.nodes),
        available_sensors=available_sensors,
        selected_sensors=selected_sensors,
        has_sensorless_recipes=has_sensorless_recipes,
    )


def build_recipe_neighbourhood(
    *,
    root: models.FujifilmRecipe,
    min_similarity: float,
    named_only: bool = False,
    sensor_values: Sequence[str] = (),
) -> RecipeNeighbourhoodResult:
    """
    Build a spanning tree of the recipes most similar to *root*.

    Candidates are every recipe at least *min_similarity* similar to the root,
    across all film simulations. The same similarity tree used by
    `build_recipe_network` connects them, so a node's ring encodes how alike it
    is to the root on both graph pages.

    When *named_only* is set, unnamed recipes are dropped from the candidates.
    The root is always kept, named or not.

    When *sensor_values* is non-empty, candidates are restricted to recipes
    matching that sensor selection; the root is always kept regardless. The full
    list of sensors is returned as ``available_sensors`` for the filter control.
    """
    available_sensors = recipe_queries.get_all_sensor_names()
    selected_sensors = tuple(sensor_values)
    has_sensorless_recipes = recipe_queries.sensorless_recipes_exist()
    identity_weight, extras_weight = _similarity_weights()
    candidates = recipe_similarity.recipes_at_least_similar(
        reference=root,
        min_similarity=min_similarity,
        identity_weight=identity_weight,
        extras_weight=extras_weight,
        sensor_values=sensor_values,
    )
    if named_only:
        candidates = recipe_graph.named_recipes(root=root, all_recipes=candidates)

    # `recipes_at_least_similar` excludes the root, so add it back for the image
    # count (the root always appears in the tree).
    image_counts = recipe_queries.get_image_counts(
        recipe_pks=[root.pk, *(recipe.pk for recipe in candidates)],
    )
    graph_data = recipe_graph.build_recipe_tree(
        root=root,
        candidates=candidates,
        image_counts=image_counts,
        identity_weight=identity_weight,
        extras_weight=extras_weight,
    )
    return RecipeNeighbourhoodResult(
        graph_data=graph_data,
        root_label=root.name or f"#{root.pk}",
        min_similarity=min_similarity,
        named_only=named_only,
        recipes_by_similarity=_by_similarity(graph_data.nodes),
        available_sensors=available_sensors,
        selected_sensors=selected_sensors,
        has_sensorless_recipes=has_sensorless_recipes,
    )

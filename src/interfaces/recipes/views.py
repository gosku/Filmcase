import json
import re
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlencode
import attrs as _attrs
import structlog

from django import http
from django import shortcuts
from django import urls
from django.template import loader
from django.views import generic

from src.interfaces import forms as interface_forms
from src.application.usecases.recipes import build_graph as build_graph_uc
from src.application.usecases.recipes import get_move_preview_distribution as get_move_preview_distribution_uc
from src.application.usecases.recipes import get_recipe_distribution as get_recipe_distribution_uc
from src.application.usecases.recipes import move_recipe_to_version_line as move_recipe_to_version_line_uc
from src.application.usecases.recipes import create_recipe_card as create_recipe_card_uc
from src.application.usecases.recipes import create_recipe_cards_batch as create_recipe_cards_batch_uc
from src.application.usecases.recipes import create_recipe_manually as create_recipe_manually_uc
from src.application.usecases.recipes import create_recipe_version as create_recipe_version_uc
from src.application.usecases.recipes import import_recipes_from_ofr as import_ofr_uc
from src.application.usecases.recipes import import_recipes_from_uploaded_files as import_recipes_uc
from src.application.usecases.recipes import import_recipes_from_uploaded_qr_cards as import_qr_cards_uc
from src.application.usecases.recipes import preview_recipe_card as preview_recipe_card_uc
from src.application.usecases.recipes import remove_recipes as remove_recipes_uc
from src.application.usecases.recipes import update_recipe_manually as update_recipe_manually_uc
from src.data import models
from src.domain.recipes import filter_queries
from src.domain.images import queries as image_queries
from src.domain.recipes import constants as recipe_constants
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import graph as recipe_graph
from src.domain.recipes import ofr as recipe_ofr
from src.domain.recipes import operations as recipe_operations
from src.domain.recipes import queries as recipe_queries
from src.domain.settings import queries as settings_queries
from src.domain.recipes.cards.designs import aperture as aperture_design
from src.domain.recipes.cards.designs import base as card_designs
from src.domain.recipes.cards.designs import classic as classic_design
from src.domain.recipes.cards.designs import contact_sheet as contact_sheet_design


def _recipe_explorer_filters_from_request(request: http.HttpRequest) -> dict[str, list[str]]:
    filters = {
        field: request.GET.getlist(field)
        for field, _ in filter_queries.RECIPE_FILTER_FIELDS
        if request.GET.getlist(field)
    }
    sensor_values = request.GET.getlist("sensors")
    if sensor_values:
        filters["sensors"] = sensor_values
    return filters


class RecipesExplorer(generic.View):
    """
    Display the recipe explorer with filtering and search.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        active_filters = _recipe_explorer_filters_from_request(request)
        name_search = request.GET.get("name_search", "").strip()
        gallery = recipe_queries.get_recipe_gallery_data(
            active_filters=active_filters,
            name_search=name_search,
            page_number=request.GET.get("page", 1),
            page_size=settings_queries.get_recipe_explorer_page_size(),
        )
        ctx = {"page_obj": gallery.page_obj, "sidebar_options": gallery.sidebar_options, "name_search": name_search}
        if request.headers.get("HX-Request"):
            return shortcuts.render(request, "recipes/partials/htmx_filter_response.html", ctx)
        return shortcuts.render(request, "recipes/recipes_explorer.html", ctx)


class RecipesExplorerResults(generic.View):
    """
    Return a paginated page of recipes for infinite scroll.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        active_filters = _recipe_explorer_filters_from_request(request)
        name_search = request.GET.get("name_search", "").strip()
        gallery = recipe_queries.get_recipe_gallery_data(
            active_filters=active_filters,
            name_search=name_search,
            page_number=request.GET.get("page", 1),
            page_size=settings_queries.get_recipe_explorer_page_size(),
        )
        return shortcuts.render(request, "recipes/partials/htmx_scroll_response.html", {"page_obj": gallery.page_obj})


class RecipeDetail(generic.View):
    """
    Display the detail page for a single recipe.

    :raises Http404: if no recipe with the given ID exists.
    """

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        try:
            detail = recipe_queries.get_recipe_detail(recipe_id=recipe_id)
        except models.FujifilmRecipe.DoesNotExist:
            raise http.Http404
        ctx = {
            "recipe": detail.recipe,
            "is_monochromatic": detail.is_monochromatic,
            "settings_editable": detail.settings_editable,
            "collections": detail.collections,
            "related_recipes": detail.related_recipes,
        }
        if request.headers.get("HX-Request"):
            return shortcuts.render(request, "recipes/partials/recipe_detail.html", ctx)
        return shortcuts.render(request, "recipes/recipe_detail.html", ctx)


class RecipeDistribution(generic.View):
    """
    Return the usage distribution chart for a recipe across its version line.

    :raises Http404: if no recipe with the given ID exists.
    """

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        try:
            ctx = get_recipe_distribution_uc.get_recipe_distribution(
                recipe_id=recipe_id,
                duration=request.GET.get("scale"),
            )
        except get_recipe_distribution_uc.RecipeNotFoundError:
            raise http.Http404
        except (
            get_recipe_distribution_uc.InvalidDurationError,
            get_recipe_distribution_uc.RecipeNotInVersionLineError,
        ):
            return http.HttpResponseBadRequest()
        distribution_data = {
            "versions": [
                {
                    "recipe_id": v.recipe_id,
                    "label": v.label,
                    "color": v.color,
                    "is_current": v.is_current,
                    "image_count": v.image_count,
                }
                for v in ctx.versions
            ],
            "buckets": [
                {
                    "label": b.label,
                    "counts": {str(rid): count for rid, count in b.counts.items()},
                }
                for b in ctx.buckets
            ],
        }
        return shortcuts.render(request, "recipes/partials/recipe_distribution.html", {
            "ctx": ctx,
            "distribution_json": json.dumps(distribution_data),
        })


class MoveRecipeToVersionLine(generic.View):
    """
    Display and handle the form for moving a recipe to a different version line group.

    :raises Http404: if no recipe with the given ID exists.
    """

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(
            models.FujifilmRecipe, pk=kwargs["recipe_id"]
        )

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        return shortcuts.render(request, "recipes/partials/move_version_line_modal.html", {
            "recipe": recipe_queries.recipe_data_from_model(recipe=self.recipe),
        })

    def post(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        try:
            destination_group_id = int(request.POST["destination_group_id"])
            position_raw = request.POST.get("position")
            position = int(position_raw) if position_raw else None
        except (KeyError, ValueError):
            return http.HttpResponseBadRequest()

        try:
            move_recipe_to_version_line_uc.move_recipe_to_version_line(
                recipe_id=recipe_id,
                destination_group_id=destination_group_id,
                position=position,
            )
        except (
            move_recipe_to_version_line_uc.RecipeNotInVersionLineError,
            move_recipe_to_version_line_uc.VersionLineGroupNotFoundError,
            move_recipe_to_version_line_uc.CannotMoveToSameGroupError,
            move_recipe_to_version_line_uc.InvalidVersionLinePositionError,
        ):
            return http.HttpResponseBadRequest()

        response = http.HttpResponse()
        response["HX-Redirect"] = urls.reverse("recipe-detail", kwargs={"recipe_id": recipe_id})
        return response


class MoveRecipeToVersionLineSearch(generic.View):
    """
    Search for candidate version line groups to move a recipe into.
    """

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        name_search = request.GET.get("name_search", "")
        try:
            candidates = recipe_queries.search_recipes_for_version_line_move(
                source_recipe_id=recipe_id,
                name_search=name_search,
            )
        except recipe_queries.RecipeNotInVersionLineError:
            return http.HttpResponseBadRequest()
        return shortcuts.render(
            request,
            "recipes/partials/move_version_line_search_results.html",
            {"candidates": candidates, "recipe_id": recipe_id},
        )


class MoveRecipeToVersionLinePreview(generic.View):
    """
    Preview the distribution impact of moving a recipe to a different version line position.
    """

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        try:
            destination_group_id = int(request.GET["destination_group_id"])
        except (KeyError, ValueError):
            return http.HttpResponseBadRequest()

        position_raw = request.GET.get("position")
        position = int(position_raw) if position_raw else None

        try:
            ctx = get_move_preview_distribution_uc.get_move_preview_distribution(
                source_recipe_id=recipe_id,
                destination_group_id=destination_group_id,
                position=position,
                duration=request.GET.get("scale"),
            )
        except (
            get_move_preview_distribution_uc.VersionLineGroupNotFoundError,
            get_move_preview_distribution_uc.InvalidDurationError,
        ):
            return http.HttpResponseBadRequest()

        distribution_data = {
            "versions": [
                {
                    "recipe_id": v.recipe_id,
                    "label": v.label,
                    "color": v.color,
                    "is_current": v.is_current,
                    "image_count": v.image_count,
                }
                for v in ctx.versions
            ],
            "buckets": [
                {
                    "label": b.label,
                    "counts": {str(rid): count for rid, count in b.counts.items()},
                }
                for b in ctx.buckets
            ],
        }
        group_member_count = len(ctx.versions)
        resolved_position = position if position is not None else group_member_count
        return shortcuts.render(
            request,
            "recipes/partials/move_version_line_preview.html",
            {
                "ctx": ctx,
                "distribution_json": json.dumps(distribution_data),
                "destination_group_id": destination_group_id,
                "group_member_count": group_member_count,
                "position": resolved_position,
                "position_range": range(1, group_member_count + 1),
                "recipe_id": recipe_id,
            },
        )


_RECIPES_GRAPH_DEFAULT_FILM_SIM = "Provia"


def _cyto_elements(*, graph_data: recipe_graph.RecipeTreeData) -> list[dict[str, object]]:
    """
    Serialise a recipe tree into the element list Cytoscape.js expects.

    Shared by both graph views so the two pages always render the same node and
    edge attributes.
    """
    nodes: list[dict[str, object]] = [
        {
            "data": {
                "id": str(node.id),
                "label": node.label,
                "distance": node.distance,
                "similarity": node.similarity,
                "similarity_pct": round(node.similarity * 100),
                "closeness_label": node.closeness_label,
                "image_count": node.image_count,
                "is_root": node.id == graph_data.root_id,
                "is_named": node.is_named,
            }
        }
        for node in graph_data.nodes
    ]
    edges: list[dict[str, object]] = [
        {
            "data": {
                "source": str(edge.source),
                "target": str(edge.target),
                "distance": edge.distance,
                "distanceLabel": f"d={edge.distance}" if edge.distance > 1 else "",
                "is_exact": edge.is_exact,
            }
        }
        for edge in graph_data.edges
    ]
    return nodes + edges


@_attrs.frozen
class GraphRecipeRow:
    """
    One row of the graph sidebar's recipe list, ready to render.
    """

    id: int
    label: str
    is_reference: bool
    uses_display: str
    similarity_pct: int
    closeness_label: str

    @classmethod
    def from_nodes(
        cls,
        nodes: "tuple[recipe_graph.RecipeTreeNode, ...]",
        root_id: int | None,
    ) -> list["GraphRecipeRow"]:
        return [
            cls(
                id=node.id,
                label=node.label,
                is_reference=node.id == root_id,
                # django.contrib.humanize is not installed, so group here.
                uses_display=f"{node.image_count:,}",
                similarity_pct=round(node.similarity * 100),
                closeness_label=node.closeness_label,
            )
            for node in nodes
        ]


@_attrs.frozen
class GraphSensorOption:
    """
    One checkbox in the graph sidebar's sensor filter, ready to render.
    """

    value: str
    label: str
    checked: bool

    @classmethod
    def build(
        cls,
        *,
        available_sensors: tuple[str, ...],
        selected_sensors: tuple[str, ...],
        include_none: bool,
    ) -> list["GraphSensorOption"]:
        """
        Build one option per sensor plus, when relevant, the "not assigned"
        (sensorless) option, each pre-checked when it is in *selected_sensors*.

        *available_sensors* is the sensors in use (one checkbox each). Any sensor
        the current selection names but that is not in use is still rendered, so
        a pinned ``?sensors=`` value keeps showing as checked rather than
        silently vanishing.

        The "not assigned" option is offered only when *include_none* is set
        (some recipe has no sensor) or it is the current selection; otherwise it
        would be a filter that matches nothing, the way an unused sensor is left
        out of *available_sensors*.
        """
        selected = set(selected_sensors)
        names = sorted(
            set(available_sensors) | (selected - {filter_queries.SENSOR_NONE_VALUE})
        )
        options = [
            cls(value=name, label=name, checked=name in selected)
            for name in names
        ]
        if include_none or filter_queries.SENSOR_NONE_VALUE in selected:
            options.append(cls(
                value=filter_queries.SENSOR_NONE_VALUE,
                label=filter_queries.SENSOR_NONE_LABEL,
                checked=filter_queries.SENSOR_NONE_VALUE in selected,
            ))
        return options


def _render_graph_sidebar(
    *,
    request: http.HttpRequest,
    rows: list[GraphRecipeRow],
    named_only: bool,
    sensor_options: list[GraphSensorOption],
    comparing: bool = False,
) -> str:
    """
    Render the graph sidebar's legend, sensor filter and recipe list as HTML.
    """
    return loader.render_to_string(
        "recipes/includes/graph_sidebar_body.html",
        {
            "recipes_by_similarity": rows,
            "named_only": named_only,
            "sensor_options": sensor_options,
            "comparing": comparing,
        },
        request=request,
    )


def _named_only(request: http.HttpRequest) -> bool:
    """
    Read the graph's "named recipes only" switch from the query string.

    Absent means off, so the graph shows every recipe unless asked otherwise.
    """
    return request.GET.get("named") in {"1", "true", "on"}


def _sensors(request: http.HttpRequest) -> list[str]:
    """
    Read the graph's sensor filter from the query string (repeatable ``sensors``).

    An empty selection means no filtering, so the graph shows every recipe. The
    "none" sentinel (sensorless recipes) is passed through unchanged.
    """
    return request.GET.getlist("sensors")


def _min_similarity(request: http.HttpRequest) -> float:
    """
    Read the neighbourhood graph's similarity floor from the query string.

    The slider sends a whole percentage (0-100); absent or unparseable falls
    back to the configured default. The result is clamped to ``[0, 1]``.
    """
    raw = request.GET.get("min_similarity")
    if raw is None:
        return settings_queries.get_recipe_graph_min_similarity()
    try:
        percent = float(raw)
    except ValueError:
        return settings_queries.get_recipe_graph_min_similarity()
    return max(0.0, min(1.0, percent / 100.0))


class RecipesGraph(generic.View):
    """
    Display the network graph of all recipes for a given film simulation.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        film_simulation = request.GET.get("film_sim", _RECIPES_GRAPH_DEFAULT_FILM_SIM)
        result = build_graph_uc.build_recipe_network(
            film_simulation=film_simulation,
            named_only=_named_only(request),
            sensor_values=_sensors(request),
        )
        root_id = result.graph_data.root_id
        cyto_elements = _cyto_elements(graph_data=result.graph_data)

        # The sidebar and the panel are rendered from the same templates the
        # page uses, so the markup has one source whether it arrives on load or
        # after the film simulation or named filter changes.
        root_label = ""
        panel_html = ""
        if root_id is not None:
            panel = recipe_queries.build_comparison_panel(path_ids=[root_id])
            if panel is not None:
                root_label = panel.reference.label
                panel_html = _render_comparison_panel(request=request, panel=panel)
        sensor_options = GraphSensorOption.build(
            available_sensors=result.available_sensors,
            selected_sensors=result.selected_sensors,
            include_none=result.has_sensorless_recipes,
        )
        sidebar_html = _render_graph_sidebar(
            request=request,
            rows=GraphRecipeRow.from_nodes(result.recipes_by_similarity, root_id),
            named_only=result.named_only,
            sensor_options=sensor_options,
        )

        if request.headers.get("Accept") == "application/json":
            return http.JsonResponse({
                "elements": cyto_elements,
                "root_id": root_id,
                "root_label": root_label,
                # The sensor filter can change which film simulations the graph
                # offers and which one is active, so a partial reload refreshes
                # the selector too, not just the graph and sidebar.
                "film_simulations": list(result.film_simulations),
                "active_film_simulation": result.active_film_simulation,
                "sidebar_html": sidebar_html,
                "panel_html": panel_html,
            })
        return shortcuts.render(request, "recipes/recipes_graph.html", {
            "graph_elements_json": json.dumps(cyto_elements),
            "root_id": root_id,
            "film_simulations": result.film_simulations,
            "active_film_simulation": result.active_film_simulation,
            "root_label": root_label,
            "named_only": result.named_only,
            "sensor_options": sensor_options,
            "recipes_by_similarity": GraphRecipeRow.from_nodes(result.recipes_by_similarity, root_id),
            "comparing": False,
            "panel_html": panel_html,
        })


class RecipeGraph(generic.View):
    """
    Display the network graph centered on a specific recipe.

    :raises Http404: if no recipe with the given ID exists.
    """

    recipe: models.FujifilmRecipe

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        result = build_graph_uc.build_recipe_neighbourhood(
            root=self.recipe,
            min_similarity=_min_similarity(request),
            named_only=_named_only(request),
            sensor_values=_sensors(request),
        )
        cyto_elements = _cyto_elements(graph_data=result.graph_data)
        panel = recipe_queries.build_comparison_panel(path_ids=[self.recipe.pk])
        panel_html = _render_comparison_panel(request=request, panel=panel) if panel is not None else ""
        sensor_options = GraphSensorOption.build(
            available_sensors=result.available_sensors,
            selected_sensors=result.selected_sensors,
            include_none=result.has_sensorless_recipes,
        )
        sidebar_html = _render_graph_sidebar(
            request=request,
            rows=GraphRecipeRow.from_nodes(
                result.recipes_by_similarity, result.graph_data.root_id,
            ),
            named_only=result.named_only,
            sensor_options=sensor_options,
        )

        if request.headers.get("Accept") == "application/json":
            return http.JsonResponse({
                "root_id": result.graph_data.root_id,
                "root_label": result.root_label,
                "elements": cyto_elements,
                "sidebar_html": sidebar_html,
                "panel_html": panel_html,
            })
        return shortcuts.render(request, "recipes/recipe_graph.html", {
            "root_id": result.graph_data.root_id,
            "graph_elements_json": json.dumps(cyto_elements),
            "min_similarity_pct": round(result.min_similarity * 100),
            "root_label": result.root_label,
            "panel_html": panel_html,
            "recipe_name": result.root_label,
            "named_only": result.named_only,
            "sensor_options": sensor_options,
            "recipes_by_similarity": GraphRecipeRow.from_nodes(
                result.recipes_by_similarity, result.graph_data.root_id,
            ),
            "comparing": False,
        })


class RecipeImages(generic.View):
    """
    Return the list of images associated with a recipe.

    :raises Http404: if no recipe with the given ID exists.
    """

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        image_ids = image_queries.get_images_for_recipe(recipe_id=recipe_id)
        images = [
            {
                "id": image_id,
                "thumbnail_url": request.build_absolute_uri(
                    f"/images/file/{image_id}/?width=600"
                ),
            }
            for image_id in image_ids
        ]
        return http.JsonResponse({"images": images})


class RecipeCompareImage(generic.View):
    """
    Return image data for side-by-side recipe comparison.

    :raises Http404: if no recipe or image with the given IDs exists.
    """

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])

    def get(self, request: http.HttpRequest, recipe_id: int, image_id: int) -> http.HttpResponse:
        try:
            page = image_queries.get_recipe_image_page(recipe_id=recipe_id, image_id=image_id)
        except models.Image.DoesNotExist:
            raise http.Http404
        return http.JsonResponse({
            "id": page.image_id,
            "thumbnail_url": request.build_absolute_uri(f"/images/file/{image_id}/?width=600"),
            "full_url": request.build_absolute_uri(f"/images/file/{image_id}/"),
            "prev_id": page.prev_id,
            "next_id": page.next_id,
        })


class SetRecipeName(generic.View):
    """
    Set the display name of a recipe.

    :raises Http404: if no recipe with the given ID exists.
    """

    recipe: models.FujifilmRecipe

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])

    def post(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        name = request.POST.get("name", "").strip()
        try:
            recipe_operations.set_recipe_name(recipe=self.recipe, name=name)
        except recipe_operations.RecipeNameValidationError:
            return shortcuts.render(request, "recipes/_recipe_name_prompt.html", {
                "recipe": recipe_queries.recipe_data_from_model(recipe=self.recipe),
                "error": "Name must be 25 ASCII characters max.",
                "show_form": True,
                "submitted_name": name,
            })
        except Exception:
            structlog.get_logger().exception("Unexpected error in SetRecipeName.post")
            return shortcuts.render(request, "recipes/_recipe_name_prompt.html", {
                "recipe": recipe_queries.recipe_data_from_model(recipe=self.recipe),
                "error": "Something unexpected happened.",
                "show_form": True,
                "submitted_name": name,
            })
        return shortcuts.render(
            request,
            "recipes/_recipe_name_row.html",
            {"recipe": recipe_queries.recipe_data_from_model(recipe=self.recipe)},
        )


class SetRecipeCoverImage(generic.View):
    """
    Set the cover image for a recipe.

    :raises Http404: if the recipe or image does not exist, or the image is not associated with the recipe.
    """

    def post(self, request: http.HttpRequest, recipe_id: int, image_id: int) -> http.HttpResponse:
        try:
            recipe_operations.set_cover_image_for_recipe(recipe_id=recipe_id, image_id=image_id)
        except (
            recipe_operations.RecipeNotFoundError,
            recipe_operations.ImageNotFoundError,
            recipe_operations.ImageNotAssociatedToRecipeError,
        ):
            raise http.Http404
        return shortcuts.render(
            request,
            "images/_set_cover_image_btn.html",
            {"recipe_id": recipe_id, "image_id": image_id, "is_cover": True},
        )


class RemoveRecipes(generic.View):
    """
    Remove one or more recipes from the library.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        recipe_ids_raw = request.POST.getlist("recipe_ids")
        try:
            recipe_ids = [int(pk) for pk in recipe_ids_raw]
        except (ValueError, TypeError):
            return http.HttpResponseBadRequest("recipe_ids must be integers")
        remove_recipe_card_file = request.POST.get("remove_recipe_card_file") == "on"
        try:
            result = remove_recipes_uc.remove_recipes(
                recipe_ids=recipe_ids,
                remove_recipe_card_file=remove_recipe_card_file,
            )
        except Exception:
            structlog.get_logger().exception("Unexpected error in RemoveRecipes.post")
            return shortcuts.render(
                request,
                "recipes/partials/remove_recipes_result.html",
                {"error": "An unexpected error occurred. Please try again."},
            )
        return shortcuts.render(
            request,
            "recipes/partials/remove_recipes_result.html",
            {
                "removed_count": result.removed_count,
                "failures": result.failures,
                "all_succeeded": not result.failures,
            },
        )


_BATCH_ZIP_NAME_RE = re.compile(r"^recipe_cards_[0-9a-f]{8}\.zip$")
_BATCH_RESULT_TEMPLATE = "recipes/partials/create_recipe_cards_batch_result.html"


class CreateRecipeCardsBatch(generic.View):
    """
    Generate recipe cards for a batch of recipes.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        recipe_ids_raw = request.POST.getlist("recipe_ids")
        try:
            recipe_ids = [int(pk) for pk in recipe_ids_raw]
        except (ValueError, TypeError):
            return http.HttpResponseBadRequest("recipe_ids must be integers")
        try:
            result = create_recipe_cards_batch_uc.create_recipe_cards_batch(
                recipe_ids=recipe_ids,
            )
        except Exception:
            structlog.get_logger().exception(
                "Unexpected error in CreateRecipeCardsBatch.post"
            )
            return shortcuts.render(
                request,
                _BATCH_RESULT_TEMPLATE,
                {"error": "An unexpected error occurred. Please try again."},
            )
        zip_download_url = None
        if result.zip_path is not None:
            zip_download_url = urls.reverse(
                "recipes-card-zip-download", args=[result.zip_path.name]
            )
        return shortcuts.render(
            request,
            _BATCH_RESULT_TEMPLATE,
            {
                "created_count": result.created_count,
                "failures": result.failures,
                "all_succeeded": result.created_count > 0 and not result.failures,
                "zip_download_url": zip_download_url,
            },
        )


class RecipeCardZipDownload(generic.View):
    """
    Download a zip archive of generated recipe cards.

    :raises Http404: if the filename does not match the expected pattern or the file no longer exists.
    """

    def get(self, request: http.HttpRequest, filename: str) -> http.FileResponse:
        # The filename pattern is strict (no path separators) so it cannot be used
        # to escape the temp directory.
        if not _BATCH_ZIP_NAME_RE.fullmatch(filename):
            raise http.Http404
        zip_path = Path(tempfile.gettempdir()) / filename
        if not zip_path.is_file():
            raise http.Http404
        return http.FileResponse(
            zip_path.open("rb"),
            as_attachment=True,
            filename=filename,
            content_type="application/zip",
        )


class ExportRecipesAsOfr(generic.View):
    """
    Export the selected recipes as an Open Fuji Recipe (OFR) JSON payload.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        recipe_ids_raw = request.POST.getlist("recipe_ids")
        try:
            recipe_ids = [int(pk) for pk in recipe_ids_raw]
        except (ValueError, TypeError):
            return http.HttpResponseBadRequest("recipe_ids must be integers")
        ofr_json = recipe_ofr.recipes_to_ofr_json(recipe_ids=recipe_ids)
        return shortcuts.render(
            request,
            "recipes/partials/ofr_export_result.html",
            {"ofr_json": ofr_json, "recipe_count": len(recipe_ids)},
        )


class ImportRecipesFromUploadedFiles(generic.View):
    """
    Import recipes from uploaded image files.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        uploaded = request.FILES.getlist("images")
        if not uploaded:
            return shortcuts.render(
                request,
                "recipes/partials/_import_result.html",
                {"error": "No files were uploaded."},
            )

        files = [
            recipe_dataclasses.UploadedFile(name=f.name or "", content=f.read())
            for f in uploaded
        ]

        try:
            result = import_recipes_uc.import_recipes_from_uploaded_files(files=files)
        except Exception:
            structlog.get_logger().exception("Unexpected error in ImportRecipesFromUploadedFiles.post")
            return shortcuts.render(
                request,
                "recipes/partials/_import_result.html",
                {"error": "An unexpected error occurred. Please try again."},
            )

        return shortcuts.render(
            request,
            "recipes/partials/_import_result.html",
            {"imported": result.imported, "failed": result.failed},
        )


class ImportRecipesFromUploadedQrCards(generic.View):
    """
    Import recipes from uploaded QR card images.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        uploaded = request.FILES.getlist("images")
        if not uploaded:
            return shortcuts.render(
                request,
                "recipes/partials/_import_result.html",
                {"error": "No files were uploaded."},
            )

        files = [
            recipe_dataclasses.UploadedFile(name=f.name or "", content=f.read())
            for f in uploaded
        ]

        try:
            result = import_qr_cards_uc.import_recipes_from_uploaded_qr_cards(files=files)
        except Exception:
            structlog.get_logger().exception("Unexpected error in ImportRecipesFromUploadedQrCards.post")
            return shortcuts.render(
                request,
                "recipes/partials/_import_result.html",
                {"error": "An unexpected error occurred. Please try again."},
            )

        return shortcuts.render(
            request,
            "recipes/partials/_import_result.html",
            {
                "imported": result.imported,
                "failed": result.failed,
                "created_count": len(result.created),
                "updated_count": len(result.updated),
            },
        )


class ImportRecipesFromOfr(generic.View):
    """
    Import recipes from a pasted OFR (Open Fuji Recipe) JSON payload.
    """

    def post(self, request: http.HttpRequest) -> http.HttpResponse:
        payload = request.POST.get("payload", "")
        if not payload.strip():
            return shortcuts.render(
                request,
                "recipes/partials/_ofr_import_result.html",
                {"error": "Paste an OFR payload to import."},
            )

        try:
            result = import_ofr_uc.import_recipes_from_ofr(payload=payload)
        except import_ofr_uc.InvalidOFRPayloadError:
            return shortcuts.render(
                request,
                "recipes/partials/_ofr_import_result.html",
                {
                    "error": "That does not look like a valid OFR payload. "
                    "Paste a JSON object, or an array, of OFR recipes."
                },
            )
        except Exception:
            structlog.get_logger().exception("Unexpected error in ImportRecipesFromOfr.post")
            return shortcuts.render(
                request,
                "recipes/partials/_ofr_import_result.html",
                {"error": "An unexpected error occurred. Please try again."},
            )

        return shortcuts.render(
            request,
            "recipes/partials/_ofr_import_result.html",
            {
                "imported": result.imported,
                "failed": result.failed,
                "created_count": len(result.created),
                "updated_count": len(result.updated),
            },
        )


def _render_comparison_panel(
    *, request: http.HttpRequest, panel: recipe_queries.ComparisonPanelData,
) -> str:
    """Render the graph's right-hand panel value object as an HTML fragment."""
    return loader.render_to_string(
        "recipes/partials/graph_comparison_panel.html",
        {
            "reference": panel.reference,
            "compared": panel.compared,
            "properties": panel.properties,
            "similarity": panel.similarity,
            "path_nodes": panel.path_nodes,
        },
        request=request,
    )


class RecipeComparisonPanel(generic.View):
    """
    Render the graph comparison panel for a path through the recipe graph.

    *ids* is the ordered path from the reference recipe to the selected one. A
    single id renders the reference on its own.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        ids_param = request.GET.get("ids", "")
        try:
            path_ids = [int(x) for x in ids_param.split(",") if x.strip()]
        except ValueError:
            return http.HttpResponseBadRequest("ids must be comma-separated integers")
        if not path_ids:
            return http.HttpResponseBadRequest("ids parameter is required")

        panel = recipe_queries.build_comparison_panel(path_ids=path_ids)
        if panel is None:
            raise http.Http404("no recipes matched the given ids")
        return http.HttpResponse(_render_comparison_panel(request=request, panel=panel))


_CARD_DESIGN_NAMES: tuple[str, ...] = ("classic", "aperture", "contact_sheet")
_DEFAULT_CARD_DESIGN = "classic"


def _resolve_design(params: "http.QueryDict") -> card_designs.CardDesign:
    """
    Build the CardDesign selected in the modal from the request parameters.

    The ``design`` parameter chooses the design; the classic design also reads
    its label-style / background-effect / info-side options. Unknown designs
    fall back to the classic default.
    """
    design = params.get("design", _DEFAULT_CARD_DESIGN)
    if design == "aperture":
        return aperture_design.ApertureDesign()
    if design == "contact_sheet":
        return contact_sheet_design.ContactSheetDesign()
    return classic_design.ClassicDesign(
        label_style="long" if params.get("label_style", "long") == "long" else "short",
        background_effect="none" if params.get("bg_effect", "blur") == "sharp" else "blur",
        info_side="right" if params.get("info_side", "left") == "right" else "left",
    )


@_attrs.frozen
class _RecipeCardModalContext:
    pk: int
    display_name: str

    @classmethod
    def from_model(cls, recipe: models.FujifilmRecipe) -> "_RecipeCardModalContext":
        name = recipe.name or f"{recipe.film_simulation} #{recipe.pk}"
        return cls(pk=recipe.pk, display_name=name)


@_attrs.frozen
class _ImageThumbnailContext:
    pk: int


_RECIPE_CARD_MODAL_IMAGE_LIMIT = 12


@_attrs.frozen
class _RecipeCardResultContext:
    pk: int
    recipe_id: int

    @classmethod
    def from_model(cls, card: models.RecipeCard) -> "_RecipeCardResultContext":
        return cls(pk=card.pk, recipe_id=card.recipe_id)


class RecipeCardModal(generic.View):
    """
    Display the recipe card creation modal for a recipe.

    :raises Http404: if no recipe with the given ID exists.
    """

    recipe: models.FujifilmRecipe

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        image_ids = image_queries.get_recipe_cover_candidate_ids(
            recipe_id=self.recipe.pk, limit=_RECIPE_CARD_MODAL_IMAGE_LIMIT
        )
        return shortcuts.render(
            request,
            "recipes/partials/recipe_card_modal.html",
            {
                "recipe": _RecipeCardModalContext.from_model(self.recipe),
                "images": [_ImageThumbnailContext(pk=image_id) for image_id in image_ids],
            },
        )


_CARD_DESIGN_OPTION_TEMPLATES: dict[str, str] = {
    "classic": "recipes/partials/card_design_options/classic.html",
    "aperture": "recipes/partials/card_design_options/aperture.html",
    "contact_sheet": "recipes/partials/card_design_options/contact_sheet.html",
}


class RecipeCardDesignOptions(generic.View):
    """
    Render the option controls for one card design (the htmx tab content).

    Each design shows only its own options: the classic design offers label
    style, background effect, and info side; the photo-centric designs have no
    extra knobs and just describe themselves.
    """

    def get(self, request: http.HttpRequest) -> http.HttpResponse:
        design = request.GET.get("design", _DEFAULT_CARD_DESIGN)
        template = _CARD_DESIGN_OPTION_TEMPLATES.get(
            design, _CARD_DESIGN_OPTION_TEMPLATES[_DEFAULT_CARD_DESIGN]
        )
        return shortcuts.render(request, template, {})


class RecipeCardPreview(generic.View):
    """
    Return the preview <img> for the current options.

    The card is not composed here: the <img> points at RecipeCardPreviewFile,
    which renders it lazily when the browser loads it. This keeps the card
    composed once per change rather than twice (pane + file).
    """

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        image_id_raw = request.GET.get("image_id")
        image_id = int(image_id_raw) if image_id_raw else None
        # A friendly message for a bad recipe/image rather than a broken image;
        # the expensive render happens in the file view.
        if not recipe_queries.recipe_card_preview_is_renderable(recipe_id=recipe_id, image_id=image_id):
            return shortcuts.render(
                request,
                "recipes/partials/recipe_card_result.html",
                {"error": "Could not generate preview."},
            )
        return shortcuts.render(
            request,
            "recipes/partials/recipe_card_result.html",
            {
                "preview": True,
                "recipe_id": recipe_id,
                "image_id": image_id,
                "design": request.GET.get("design", _DEFAULT_CARD_DESIGN),
                "label_style": request.GET.get("label_style", "long"),
                "bg_effect": request.GET.get("bg_effect", "blur"),
                "info_side": request.GET.get("info_side", "left"),
                # Cache-buster so the browser always refetches the preview image
                # even when the option URL is unchanged (e.g. after an env tweak).
                "cache_bust": uuid.uuid4().hex,
            },
        )


class RecipeCardPreviewFile(generic.View):
    """
    Serve the raw preview image file for a recipe card.

    :raises Http404: if the preview image cannot be generated.
    """

    def get(self, request: http.HttpRequest, recipe_id: int) -> http.FileResponse:
        image_id_raw = request.GET.get("image_id")
        image_id = int(image_id_raw) if image_id_raw else None
        design = _resolve_design(request.GET)
        try:
            preview_path = preview_recipe_card_uc.preview_recipe_card(
                recipe_id=recipe_id,
                image_id=image_id,
                design=design,
            )
        except Exception:
            structlog.get_logger().exception("Unexpected error generating recipe card preview file")
            raise http.Http404
        response = http.FileResponse(preview_path.open("rb"), content_type="image/jpeg")
        # A live preview must never be cached: options and server-side settings
        # can change the image while the URL stays the same.
        response["Cache-Control"] = "no-store"
        return response


class CreateRecipeCard(generic.View):
    """
    Create and persist a recipe card for a recipe.

    :raises Http404: if no recipe with the given ID exists.
    """

    recipe: models.FujifilmRecipe

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(
            models.FujifilmRecipe, pk=kwargs["recipe_id"]
        )

    def post(self, request: http.HttpRequest, recipe_id: int) -> http.HttpResponse:
        image_id_raw = request.POST.get("image_id")
        image_id = int(image_id_raw) if image_id_raw else None
        design = _resolve_design(request.POST)
        try:
            card = create_recipe_card_uc.create_recipe_card(
                recipe_id=recipe_id,
                image_id=image_id,
                design=design,
            )
        except Exception:
            structlog.get_logger().exception("Unexpected error creating recipe card")
            return shortcuts.render(
                request,
                "recipes/partials/recipe_card_result.html",
                {"error": "Something unexpected happened."},
            )
        return shortcuts.render(
            request,
            "recipes/partials/recipe_card_result.html",
            {"card": _RecipeCardResultContext.from_model(card), "created": True},
        )


class RecipeCardFile(generic.View):
    """
    Serve the raw image file of a saved recipe card.

    :raises Http404: if no recipe card with the given ID exists.
    """

    card: models.RecipeCard

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.card = shortcuts.get_object_or_404(models.RecipeCard, pk=kwargs["card_id"])

    def get(self, request: http.HttpRequest, card_id: int) -> http.FileResponse:
        return http.FileResponse(Path(self.card.filepath).open("rb"), content_type="image/jpeg")


def _parse_white_balance_for_form(white_balance: str) -> tuple[str, int | None]:
    if white_balance.endswith("K"):
        try:
            return "Kelvin", int(white_balance[:-1])
        except ValueError:
            pass
    return white_balance, None


class EditRecipe(generic.FormView):  # type: ignore[type-arg]
    """
    Display and handle the form for editing a recipe's settings.

    :raises Http404: if no recipe with the given ID exists.
    """

    template_name = "recipes/edit_recipe.html"
    form_class = interface_forms.CreateRecipe
    recipe: models.FujifilmRecipe

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])

    def get_initial(self) -> dict[str, object]:
        r = self.recipe
        wb_value, kelvin = _parse_white_balance_for_form(r.white_balance)
        return {
            "name": r.name,
            "film_simulation": r.film_simulation,
            "dynamic_range": r.dynamic_range,
            "d_range_priority": r.d_range_priority,
            "grain_roughness": r.grain_roughness,
            "grain_size": r.grain_size,
            "color_chrome_effect": r.color_chrome_effect,
            "color_chrome_fx_blue": r.color_chrome_fx_blue,
            "white_balance": wb_value,
            "kelvin_temperature": kelvin,
            "white_balance_red": r.white_balance_red,
            "white_balance_blue": r.white_balance_blue,
            "highlight": r.highlight,
            "shadow": r.shadow,
            "color": r.color,
            "sharpness": r.sharpness,
            "high_iso_nr": r.high_iso_nr,
            "clarity": r.clarity,
            "monochromatic_color_warm_cool": r.monochromatic_color_warm_cool,
            "monochromatic_color_magenta_green": r.monochromatic_color_magenta_green,
            "sensors": r.sensors.values_list("name", flat=True).first() or "",
            "description": r.description,
        }

    def get_form_kwargs(self) -> dict[str, object]:
        kwargs = super().get_form_kwargs()
        # When the recipe's settings are locked (it has images), its disabled
        # inputs are not posted, so backfill the stored values to keep the
        # submission valid. The query returns nothing when the recipe is editable.
        if self.request.method == "POST":
            data = kwargs["data"].copy()
            for key, value in recipe_queries.locked_recipe_settings_form_defaults(recipe=self.recipe).items():
                if key not in data:
                    data[key] = value
            kwargs["data"] = data
        return kwargs

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        context: dict[str, object] = super().get_context_data(**kwargs)
        context["recipe"] = recipe_queries.recipe_data_from_model(recipe=self.recipe)
        context["is_settings_editable"] = recipe_queries.recipe_is_editable(recipe_id=self.recipe.pk)
        context["monochromatic_film_sims_json"] = json.dumps(
            sorted(recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS)
        )
        return context

    def form_valid(self, form: interface_forms.CreateRecipe) -> http.HttpResponse:
        cd = form.cleaned_data
        wb = cd["white_balance"]
        kelvin_temp = cd.get("kelvin_temperature")
        white_balance_str = f"{kelvin_temp}K" if wb == "Kelvin" else wb

        def _to_str(value: object) -> str | None:
            return None if value is None else str(value)

        recipe_data = recipe_dataclasses.FujifilmRecipeData(
            name=cd["name"],
            film_simulation=cd["film_simulation"],
            d_range_priority=cd["d_range_priority"],
            grain_roughness=cd["grain_roughness"],
            color_chrome_effect=cd["color_chrome_effect"],
            color_chrome_fx_blue=cd["color_chrome_fx_blue"],
            white_balance=white_balance_str,
            white_balance_red=cd["white_balance_red"],
            white_balance_blue=cd["white_balance_blue"],
            sharpness=str(cd["sharpness"]),
            high_iso_nr=str(cd["high_iso_nr"]),
            clarity=_to_str(cd.get("clarity")),
            dynamic_range=cd.get("dynamic_range"),
            grain_size=cd.get("grain_size"),
            highlight=_to_str(cd.get("highlight")),
            shadow=_to_str(cd.get("shadow")),
            color=_to_str(cd.get("color")),
            monochromatic_color_warm_cool=_to_str(cd.get("monochromatic_color_warm_cool")),
            monochromatic_color_magenta_green=_to_str(cd.get("monochromatic_color_magenta_green")),
            sensors=(cd["sensors"],) if cd.get("sensors") else (),
            description=cd.get("description") or "",
        )

        try:
            update_recipe_manually_uc.update_recipe_manually(recipe=self.recipe, data=recipe_data)
        except update_recipe_manually_uc.RecipeCannotBeEditedError:
            form.add_error(None, "This recipe's settings cannot be changed because it has associated images. You can still edit the name.")
            return self.form_invalid(form)
        except update_recipe_manually_uc.RecipeAlreadyExistsError:
            form.add_error(None, "A recipe with these settings already exists.")
            return self.form_invalid(form)
        except Exception:
            structlog.get_logger().exception("Unexpected error in EditRecipe.form_valid")
            form.add_error(None, "An unexpected error occurred editing the recipe.")
            return self.form_invalid(form)

        redirect_url = shortcuts.resolve_url("recipe-detail", recipe_id=self.recipe.pk)
        if self.recipe.name:
            redirect_url += "?" + urlencode({"name_search": self.recipe.name})
        return shortcuts.redirect(redirect_url)


class CreateRecipeVersion(generic.FormView):  # type: ignore[type-arg]
    """
    Display and handle the form for creating a new version of a recipe in its version line.

    :raises Http404: if no recipe with the given ID exists.
    """

    template_name = "recipes/create_recipe_version.html"
    form_class = interface_forms.CreateRecipe
    recipe: models.FujifilmRecipe
    source_member: models.RecipeGroupMember | None

    def setup(self, request: http.HttpRequest, *args: object, **kwargs: object) -> None:
        super().setup(request, *args, **kwargs)
        self.recipe = shortcuts.get_object_or_404(models.FujifilmRecipe, pk=kwargs["recipe_id"])
        self.source_member = models.RecipeGroupMember.objects.filter(
            recipe=self.recipe,
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
        ).first()

    def dispatch(self, request: http.HttpRequest, *args: object, **kwargs: object) -> http.HttpResponseBase:
        if self.source_member is None:
            return http.HttpResponseBadRequest()
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self) -> dict[str, object]:
        r = self.recipe
        wb_value, kelvin = _parse_white_balance_for_form(r.white_balance)
        return {
            "name": r.name,
            "film_simulation": r.film_simulation,
            "dynamic_range": r.dynamic_range,
            "d_range_priority": r.d_range_priority,
            "grain_roughness": r.grain_roughness,
            "grain_size": r.grain_size,
            "color_chrome_effect": r.color_chrome_effect,
            "color_chrome_fx_blue": r.color_chrome_fx_blue,
            "white_balance": wb_value,
            "kelvin_temperature": kelvin,
            "white_balance_red": r.white_balance_red,
            "white_balance_blue": r.white_balance_blue,
            "highlight": r.highlight,
            "shadow": r.shadow,
            "color": r.color,
            "sharpness": r.sharpness,
            "high_iso_nr": r.high_iso_nr,
            "clarity": r.clarity,
            "monochromatic_color_warm_cool": r.monochromatic_color_warm_cool,
            "monochromatic_color_magenta_green": r.monochromatic_color_magenta_green,
            "sensors": r.sensors.values_list("name", flat=True).first() or "",
            "description": r.description,
        }

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        context: dict[str, object] = super().get_context_data(**kwargs)
        context["monochromatic_film_sims_json"] = json.dumps(
            sorted(recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS)
        )
        return context

    def form_valid(self, form: interface_forms.CreateRecipe) -> http.HttpResponse:
        assert self.source_member is not None
        cd = form.cleaned_data
        wb = cd["white_balance"]
        kelvin_temp = cd.get("kelvin_temperature")
        white_balance_str = f"{kelvin_temp}K" if wb == "Kelvin" else wb

        def _to_str(value: object) -> str | None:
            return None if value is None else str(value)

        recipe_data = recipe_dataclasses.FujifilmRecipeData(
            name=cd["name"],
            film_simulation=cd["film_simulation"],
            d_range_priority=cd["d_range_priority"],
            grain_roughness=cd["grain_roughness"],
            color_chrome_effect=cd["color_chrome_effect"],
            color_chrome_fx_blue=cd["color_chrome_fx_blue"],
            white_balance=white_balance_str,
            white_balance_red=cd["white_balance_red"],
            white_balance_blue=cd["white_balance_blue"],
            sharpness=str(cd["sharpness"]),
            high_iso_nr=str(cd["high_iso_nr"]),
            clarity=_to_str(cd.get("clarity")),
            dynamic_range=cd.get("dynamic_range"),
            grain_size=cd.get("grain_size"),
            highlight=_to_str(cd.get("highlight")),
            shadow=_to_str(cd.get("shadow")),
            color=_to_str(cd.get("color")),
            monochromatic_color_warm_cool=_to_str(cd.get("monochromatic_color_warm_cool")),
            monochromatic_color_magenta_green=_to_str(cd.get("monochromatic_color_magenta_green")),
            sensors=(cd["sensors"],) if cd.get("sensors") else (),
            description=cd.get("description") or "",
        )

        try:
            new_recipe = create_recipe_version_uc.create_recipe_version(
                data=recipe_data,
                group_id=self.source_member.group.pk,
            )
        except create_recipe_version_uc.RecipeAlreadyExistsError as exc:
            existing_name = exc.name if exc.name else "(unnamed)"
            form.add_error(None, f'A recipe like this already exists with name "{existing_name}".')
            return self.form_invalid(form)
        except Exception:
            structlog.get_logger().exception("Unexpected error in CreateRecipeVersion.form_valid")
            form.add_error(None, "An unexpected error occurred creating the recipe.")
            return self.form_invalid(form)

        redirect_url = shortcuts.resolve_url("recipe-detail", recipe_id=new_recipe.pk)
        if new_recipe.name:
            redirect_url += "?" + urlencode({"name_search": new_recipe.name})
        return shortcuts.redirect(redirect_url)


class CreateRecipe(generic.FormView):  # type: ignore[type-arg]
    """
    Display and handle the form for creating a new recipe manually.
    """

    template_name = "recipes/create_recipe.html"
    form_class = interface_forms.CreateRecipe

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        context: dict[str, object] = super().get_context_data(**kwargs)
        context["monochromatic_film_sims_json"] = json.dumps(
            sorted(recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS)
        )
        return context

    def form_valid(self, form: interface_forms.CreateRecipe) -> http.HttpResponse:
        cd = form.cleaned_data
        wb = cd["white_balance"]
        kelvin_temp = cd.get("kelvin_temperature")
        white_balance_str = f"{kelvin_temp}K" if wb == "Kelvin" else wb

        def _to_str(value: object) -> str | None:
            return None if value is None else str(value)

        recipe_data = recipe_dataclasses.FujifilmRecipeData(
            name=cd["name"],
            film_simulation=cd["film_simulation"],
            d_range_priority=cd["d_range_priority"],
            grain_roughness=cd["grain_roughness"],
            color_chrome_effect=cd["color_chrome_effect"],
            color_chrome_fx_blue=cd["color_chrome_fx_blue"],
            white_balance=white_balance_str,
            white_balance_red=cd["white_balance_red"],
            white_balance_blue=cd["white_balance_blue"],
            sharpness=str(cd["sharpness"]),
            high_iso_nr=str(cd["high_iso_nr"]),
            clarity=_to_str(cd.get("clarity")),
            dynamic_range=cd.get("dynamic_range"),
            grain_size=cd.get("grain_size"),
            highlight=_to_str(cd.get("highlight")),
            shadow=_to_str(cd.get("shadow")),
            color=_to_str(cd.get("color")),
            monochromatic_color_warm_cool=_to_str(cd.get("monochromatic_color_warm_cool")),
            monochromatic_color_magenta_green=_to_str(cd.get("monochromatic_color_magenta_green")),
            sensors=(cd["sensors"],) if cd.get("sensors") else (),
            description=cd.get("description") or "",
        )

        try:
            recipe = create_recipe_manually_uc.create_recipe_manually(data=recipe_data)
        except create_recipe_manually_uc.RecipeAlreadyExistsError as exc:
            existing_name = exc.name if exc.name else "(unnamed)"
            form.add_error(None, f'A recipe like this already exists with name "{existing_name}".')
            return self.render_to_response(self.get_context_data(form=form))
        except Exception:
            structlog.get_logger().exception("Unexpected error in CreateRecipe.form_valid")
            form.add_error(None, "An unexpected error occurred creating the recipe.")
            return self.render_to_response(self.get_context_data(form=form))

        redirect_url = shortcuts.resolve_url("recipe-detail", recipe_id=recipe.pk)
        if recipe.name:
            redirect_url += "?" + urlencode({"name_search": recipe.name})
        return shortcuts.redirect(redirect_url)

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

import attrs
from django.core import paginator as django_paginator
from django.db import models as db_models
from django.db.models import Case, Count, IntegerField, Max, Min, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Lower, TruncMonth

from src.data import models
from src.domain.recipes import filter_queries
from src.domain.recipes import normalization as recipe_normalization
from src.domain.recipes import sensors as recipe_sensors
from src.domain.recipes import similarity as recipe_similarity
from src.domain.recipes.constants import FILM_SIM_LOGO, MONOCHROMATIC_FILM_SIMULATIONS
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.settings import queries as settings_queries


# Recipe fields available for comparison and graph computation.
RECIPE_FIELDS: tuple[str, ...] = (
    "film_simulation",
    "dynamic_range",
    "d_range_priority",
    "grain_roughness",
    "grain_size",
    "color_chrome_effect",
    "color_chrome_fx_blue",
    "white_balance",
    "white_balance_red",
    "white_balance_blue",
    "highlight",
    "shadow",
    "color",
    "sharpness",
    "high_iso_nr",
    "clarity",
    "monochromatic_color_warm_cool",
    "monochromatic_color_magenta_green",
)


DECIMAL_FIELDS: frozenset[str] = frozenset({
    "highlight",
    "shadow",
    "color",
    "sharpness",
    "high_iso_nr",
    "clarity",
    "monochromatic_color_warm_cool",
    "monochromatic_color_magenta_green",
})

_FIELD_LABELS: dict[str, str] = {
    "film_simulation": "Film Simulation",
    "dynamic_range": "Dynamic Range",
    "d_range_priority": "D-Range Priority",
    "grain_roughness": "Grain",
    "grain_size": "Grain Size",
    "color_chrome_effect": "Color Chrome",
    "color_chrome_fx_blue": "CC FX Blue",
    "white_balance": "White Balance",
    "white_balance_red": "WB Red",
    "white_balance_blue": "WB Blue",
    "highlight": "Highlight",
    "shadow": "Shadow",
    "color": "Color",
    "sharpness": "Sharpness",
    "high_iso_nr": "High ISO NR",
    "clarity": "Clarity",
    "monochromatic_color_warm_cool": "BW Warm/Cool",
    "monochromatic_color_magenta_green": "BW Mag/Green",
}


@attrs.frozen
class FieldValue:
    field: str
    value: str
    before: str | None = None  # set on diffs; None for root all-fields display


@attrs.frozen
class PathNodeDelta:
    recipe_id: int
    label: str
    changed_fields: tuple[FieldValue, ...]


@attrs.frozen
class PathDeltaResult:
    root_diffs: tuple[FieldValue, ...]
    path_nodes: tuple[PathNodeDelta, ...]
    missing_ids: tuple[int, ...]


def decimal_str(value: object) -> str:
    """
    Convert a non-null Decimal DB value to a signed string (e.g. Decimal('1.5') → '+1.5').
    """
    n = float(value)  # type: ignore[arg-type]
    v: int | float = int(n) if n == int(n) else n
    return f"+{v}" if v > 0 else str(v)


def _decimal_str_or_none(value: object) -> str | None:
    return None if value is None else decimal_str(value)


def recipe_from_db(*, recipe: models.FujifilmRecipe) -> recipe_dataclasses.FujifilmRecipeData:
    """
    Convert a FujifilmRecipe DB model instance to a FujifilmRecipeData domain object.
    """
    sensors: tuple[str, ...] = tuple(
        sorted(recipe.sensors.values_list("name", flat=True))
    )
    return recipe_normalization.normalize_recipe_data(
        recipe_dataclasses.FujifilmRecipeData(
            name=recipe.name,
            film_simulation=recipe.film_simulation,
            d_range_priority=recipe.d_range_priority,
            grain_roughness=recipe.grain_roughness,
            color_chrome_effect=recipe.color_chrome_effect,
            color_chrome_fx_blue=recipe.color_chrome_fx_blue,
            white_balance=recipe.white_balance,
            white_balance_red=recipe.white_balance_red,
            white_balance_blue=recipe.white_balance_blue,
            sharpness=_decimal_str_or_none(recipe.sharpness) or "0",
            high_iso_nr=_decimal_str_or_none(recipe.high_iso_nr) or "0",
            # Clarity is None on pre-X-Trans IV bodies. Preserve None (do not
            # coerce to "0") so it round-trips through edits and so dedup and
            # similarity treat a not-applicable clarity as distinct from 0.
            clarity=_decimal_str_or_none(recipe.clarity),
            dynamic_range=recipe.dynamic_range or None,
            grain_size=recipe.grain_size or None,
            highlight=_decimal_str_or_none(recipe.highlight),
            shadow=_decimal_str_or_none(recipe.shadow),
            color=_decimal_str_or_none(recipe.color),
            monochromatic_color_warm_cool=_decimal_str_or_none(recipe.monochromatic_color_warm_cool),
            monochromatic_color_magenta_green=_decimal_str_or_none(recipe.monochromatic_color_magenta_green),
            sensors=sensors,
            description=recipe.description,
        )
    )


def recipe_data_by_ids(
    *, recipe_ids: Sequence[int]
) -> dict[int, recipe_dataclasses.FujifilmRecipeData]:
    """
    Load several recipes as FujifilmRecipeData, keyed by id.

    For callers that have a set of recipe ids (e.g. a collection's members) and
    need the full recipe data for each, without an N+1 on the sensors M2M. Ids
    that match no recipe are absent from the result; order is the caller's to
    impose from ``recipe_ids``.
    """
    recipes = models.FujifilmRecipe.objects.filter(pk__in=recipe_ids).prefetch_related("sensors")
    return {recipe.pk: recipe_from_db(recipe=recipe) for recipe in recipes}


@attrs.frozen
class RecipeUsageStats:
    recipe_id: int
    photo_count: int
    first_used: datetime | None
    last_used: datetime | None


@attrs.frozen
class RecipeComparisonResult:
    recipes: tuple[models.FujifilmRecipe, ...]
    missing_ids: tuple[int, ...]
    stats_by_id: dict[int, RecipeUsageStats]
    # month_key (YYYY-MM) → {recipe_id: count}
    monthly_counts: dict[str, dict[int, int]]


def get_default_recipe_for_film_simulation(
    *, film_simulation: str, sensor_values: Sequence[str] = (),
) -> models.FujifilmRecipe | None:
    """
    Return the most-used recipe for the given film simulation.

    "Most-used" is defined as the recipe linked to the greatest number of images.
    Ties are broken by ascending pk (earliest created recipe wins).
    Returns None when no recipes match.

    When *sensor_values* is non-empty, the choice is restricted to recipes
    matching that sensor selection (via `filter_recipes_by_sensors`, honouring
    the "none" sentinel). This keeps the graph's centred recipe inside the
    sensor filter rather than falling back to a busier recipe the filter hides.
    """
    queryset = models.FujifilmRecipe.objects.filter(film_simulation=film_simulation)
    if sensor_values:
        # Match via a pk subquery rather than joining the sensors M2M directly,
        # so the image_count annotation is not multiplied by matched sensor rows.
        matching_pks = filter_queries.filter_recipes_by_sensors(
            models.FujifilmRecipe.objects.all(), sensor_values
        ).values("pk")
        queryset = queryset.filter(pk__in=matching_pks)
    return (
        queryset
        .annotate(image_count=Count("images"))
        .order_by("-image_count", "pk")
        .first()
    )


def get_recipes_by_film_simulation(
    *, film_simulation: str, sensor_values: Sequence[str] = (),
) -> list[models.FujifilmRecipe]:
    """
    Return all recipes whose film_simulation matches exactly.

    When *sensor_values* is non-empty, the result is further restricted to recipes
    matching that sensor selection (via `filter_recipes_by_sensors`, which honours
    the "none" sentinel for sensorless recipes); an empty selection keeps all.
    """
    queryset = models.FujifilmRecipe.objects.filter(film_simulation=film_simulation)
    if sensor_values:
        queryset = filter_queries.filter_recipes_by_sensors(queryset, sensor_values)
    return list(queryset)


def get_distinct_film_simulations() -> list[str]:
    """
    Return all distinct film_simulation values present in the recipe table, sorted.
    """
    return list(
        models.FujifilmRecipe.objects
        .values_list("film_simulation", flat=True)
        .distinct()
        .order_by("film_simulation")
    )


def get_all_sensor_names() -> tuple[str, ...]:
    """
    Return the names of sensors attached to at least one recipe, sorted.

    Used by the graph sidebar's sensor filter to render one checkbox per sensor
    in use, so the control never offers a seeded sensor that no recipe carries.
    """
    return tuple(
        models.Sensor.objects
        .filter(recipes__isnull=False)
        .distinct()
        .order_by("name")
        .values_list("name", flat=True)
    )


def sensorless_recipes_exist() -> bool:
    """
    Return whether any recipe has no sensor assigned.

    Drives whether the graph sidebar's sensor filter offers the "not assigned"
    option: with no sensorless recipe that option would match nothing, so it is
    left out, the same way the control only lists sensors that are in use.
    """
    return models.FujifilmRecipe.objects.filter(sensors__isnull=True).exists()


def get_film_simulations_with_multiple_recipes(
    *, sensor_values: Sequence[str] = (),
) -> list[str]:
    """
    Return the film simulations the network graph's selector should offer, sorted.

    Without a sensor selection this is every film simulation with more than one
    recipe: a single-recipe film simulation produces a trivial (single-node)
    graph and is left out.

    When *sensor_values* is non-empty the list is instead every film simulation
    present among the recipes matching that selection (via
    `filter_recipes_by_sensors`, honouring the "none" sentinel), so the selector
    offers exactly the film simulations the filter can show. A single matching
    recipe is kept here: under an explicit sensor filter the user has already
    narrowed the set, so even a one-node graph is worth offering.
    """
    if sensor_values:
        return list(
            filter_queries.filter_recipes_by_sensors(
                models.FujifilmRecipe.objects.all(), sensor_values
            )
            .values_list("film_simulation", flat=True)
            .distinct()
            .order_by("film_simulation")
        )
    return list(
        models.FujifilmRecipe.objects
        .values("film_simulation")
        .annotate(count=Count("pk"))
        .filter(count__gt=1)
        .order_by("film_simulation")
        .values_list("film_simulation", flat=True)
    )


def get_image_counts_for_film_simulation(*, film_simulation: str) -> dict[int, int]:
    """
    Return a mapping of recipe_id → image count for all recipes with the given film sim.
    """
    from django.db.models import Count
    return {
        row["fujifilm_recipe_id"]: row["count"]
        for row in (
            models.Image.objects
            .filter(fujifilm_recipe__film_simulation=film_simulation)
            .values("fujifilm_recipe_id")
            .annotate(count=Count("id"))
        )
    }


def get_image_counts(*, recipe_pks: list[int]) -> dict[int, int]:
    """
    Return a mapping of recipe_id → image count for the given recipe PKs.
    """
    return {
        row["fujifilm_recipe_id"]: row["count"]
        for row in (
            models.Image.objects
            .filter(fujifilm_recipe_id__in=recipe_pks)
            .values("fujifilm_recipe_id")
            .annotate(count=Count("id"))
        )
    }


def get_recipe_comparison(*, recipe_ids: list[int]) -> RecipeComparisonResult:
    """
    Fetch recipes, usage stats, and monthly breakdowns for the given IDs.

    Returns a structured result containing all data needed to render a comparison,
    so callers make a single query into the domain rather than issuing multiple
    separate ORM calls.
    """
    recipes_by_id = {
        r.id: r for r in models.FujifilmRecipe.objects.filter(id__in=recipe_ids)
    }
    missing = tuple(sorted(set(recipe_ids) - set(recipes_by_id)))
    ordered = tuple(recipes_by_id[i] for i in recipe_ids if i in recipes_by_id)

    raw_stats = (
        models.Image.objects
        .filter(fujifilm_recipe_id__in=recipe_ids, taken_at__isnull=False)
        .values("fujifilm_recipe_id")
        .annotate(
            first_used=Min("taken_at"),
            last_used=Max("taken_at"),
            photo_count=Count("id"),
        )
    )
    stats_by_id = {
        s["fujifilm_recipe_id"]: RecipeUsageStats(
            recipe_id=s["fujifilm_recipe_id"],
            photo_count=s["photo_count"],
            first_used=s["first_used"],
            last_used=s["last_used"],
        )
        for s in raw_stats
    }

    monthly_qs = (
        models.Image.objects
        .filter(fujifilm_recipe_id__in=recipe_ids, taken_at__isnull=False)
        .annotate(month=TruncMonth("taken_at"))
        .values("month", "fujifilm_recipe_id")
        .annotate(count=Count("id"))
        .order_by("month")
    )
    monthly_counts: dict[str, dict[int, int]] = {}
    for row in monthly_qs:
        key = row["month"].strftime("%Y-%m")
        monthly_counts.setdefault(key, {})[row["fujifilm_recipe_id"]] = row["count"]

    return RecipeComparisonResult(
        recipes=ordered,
        missing_ids=missing,
        stats_by_id=stats_by_id,
        monthly_counts=monthly_counts,
    )


# Shown where a recipe has no value for a field the other recipe does have.
EMPTY_VALUE = "—"  # em dash


def _field_display_value(field: str, raw: object) -> str | None:
    """
    Return a display-ready string for *field*'s value, or None to omit it.
    """
    if raw is None:
        return None
    if field in DECIMAL_FIELDS:
        return decimal_str(raw)
    return str(raw)


def _recipe_all_fields(recipe: models.FujifilmRecipe) -> tuple[FieldValue, ...]:
    result = []
    for field in RECIPE_FIELDS:
        value = _field_display_value(field, getattr(recipe, field))
        if value is not None:
            result.append(FieldValue(field=_FIELD_LABELS[field], value=value))
    # The sensor is not a RECIPE_FIELDS column; shown only when assigned.
    if recipe.sensor_signature:
        result.append(FieldValue(field=_SENSOR_ROW_LABEL, value=_sensor_display_value(recipe)))
    return tuple(result)


def _recipe_diff_fields(
    a: models.FujifilmRecipe,
    b: models.FujifilmRecipe,
) -> tuple[FieldValue, ...]:
    """
    Return FieldValues for fields where *a* and *b* differ, with before and after values.
    """
    result = []
    for field in RECIPE_FIELDS:
        if getattr(a, field) != getattr(b, field):
            after = _field_display_value(field, getattr(b, field))
            before = _field_display_value(field, getattr(a, field))
            result.append(FieldValue(
                field=_FIELD_LABELS[field],
                value=after if after is not None else EMPTY_VALUE,
                before=before if before is not None else EMPTY_VALUE,
            ))
    # The sensor drives graph distance (ADR 026), so a sensor-only hop is a real
    # edge; surface it here too rather than showing a hop with no listed change.
    if a.sensor_signature != b.sensor_signature:
        result.append(FieldValue(
            field=_SENSOR_ROW_LABEL,
            value=_sensor_display_value(b),
            before=_sensor_display_value(a),
        ))
    return tuple(result)


def get_recipe_all_fields(*, recipe: models.FujifilmRecipe) -> tuple[FieldValue, ...]:
    """
    Return all non-None RECIPE_FIELDS of *recipe* as display-ready FieldValue tuples.
    """
    return _recipe_all_fields(recipe)


# Recipe fields arranged into the categories the comparison panel renders.
# Every entry of RECIPE_FIELDS must appear exactly once; a test enforces it, so
# a newly added field cannot be silently dropped from the panel.
PROPERTY_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Basic", ("film_simulation",)),
    ("Dynamic Range", ("dynamic_range", "d_range_priority")),
    ("Grain", ("grain_roughness", "grain_size")),
    ("Color Chrome", ("color_chrome_effect", "color_chrome_fx_blue")),
    ("White Balance", ("white_balance", "white_balance_red", "white_balance_blue")),
    ("Tone & Color", ("highlight", "shadow", "color")),
    ("Detail", ("sharpness", "high_iso_nr", "clarity")),
    ("Monochrome", ("monochromatic_color_warm_cool", "monochromatic_color_magenta_green")),
)


@attrs.frozen
class PropertyRow:
    key: str  # the model field name, so callers can map an icon to it
    label: str
    reference_value: str
    # None when only one recipe is being shown and there is nothing to compare.
    compared_value: str | None
    changed: bool


@attrs.frozen
class PropertyGroup:
    label: str
    rows: tuple[PropertyRow, ...]

    @property
    def changed_count(self) -> int:
        return sum(1 for row in self.rows if row.changed)


@attrs.frozen
class RecipePropertyView:
    groups: tuple[PropertyGroup, ...]
    changed_count: int


# The sensor is shown as a row in this group. It is not a RECIPE_FIELDS entry
# (it is an M2M / denormalised signature, not a plain recipe column), so it is
# built on its own rather than through the field loop and never appears in
# PROPERTY_GROUPS.
_SENSOR_GROUP_LABEL = "Basic"
_SENSOR_ROW_KEY = "sensor"
_SENSOR_ROW_LABEL = "Sensor"


def _sensor_display_value(recipe: models.FujifilmRecipe) -> str:
    """Return *recipe*'s sensor name, or the "not assigned" label when it has none."""
    sensor = recipe.sensors.first()
    return sensor.name if sensor is not None else filter_queries.SENSOR_NONE_LABEL


def _sensor_row(
    *,
    reference: models.FujifilmRecipe,
    compared: models.FujifilmRecipe | None,
) -> PropertyRow | None:
    """
    Build the Sensor row, or None when no recipe involved has a sensor.

    The row is marked changed only when both recipes have an assigned sensor and
    the two differ, matching the similarity metric's penalty condition (ADR 026):
    an unassigned sensor is a wildcard, so it never reads as a difference even
    though both values are still displayed.
    """
    reference_assigned = bool(reference.sensor_signature)
    compared_assigned = compared is not None and bool(compared.sensor_signature)
    if not reference_assigned and not compared_assigned:
        return None
    changed = (
        compared is not None
        and reference_assigned
        and compared_assigned
        and reference.sensor_signature != compared.sensor_signature
    )
    return PropertyRow(
        key=_SENSOR_ROW_KEY,
        label=_SENSOR_ROW_LABEL,
        reference_value=_sensor_display_value(reference),
        compared_value=_sensor_display_value(compared) if compared is not None else None,
        changed=changed,
    )


def _build_property_view(
    *,
    reference: models.FujifilmRecipe,
    compared: models.FujifilmRecipe | None,
) -> RecipePropertyView:
    """
    Group *reference*'s fields, optionally paired with *compared*'s values.

    A field is omitted when neither recipe has a value for it, and a group with
    no remaining rows is dropped. That is what keeps the Monochrome group out of
    a colour recipe's panel without special-casing it.
    """
    groups: list[PropertyGroup] = []
    changed_count = 0

    for label, fields in PROPERTY_GROUPS:
        rows: list[PropertyRow] = []
        for field in fields:
            reference_value = _field_display_value(field, getattr(reference, field))
            compared_value = (
                _field_display_value(field, getattr(compared, field))
                if compared is not None
                else None
            )
            if reference_value is None and compared_value is None:
                continue

            changed = compared is not None and getattr(reference, field) != getattr(compared, field)
            if changed:
                changed_count += 1

            rows.append(PropertyRow(
                key=field,
                label=_FIELD_LABELS[field],
                reference_value=reference_value if reference_value is not None else EMPTY_VALUE,
                compared_value=(
                    (compared_value if compared_value is not None else EMPTY_VALUE)
                    if compared is not None
                    else None
                ),
                changed=changed,
            ))

        if label == _SENSOR_GROUP_LABEL:
            sensor_row = _sensor_row(reference=reference, compared=compared)
            if sensor_row is not None:
                rows.append(sensor_row)
                if sensor_row.changed:
                    changed_count += 1

        if rows:
            groups.append(PropertyGroup(label=label, rows=tuple(rows)))

    return RecipePropertyView(groups=tuple(groups), changed_count=changed_count)


def get_recipe_properties(*, recipe: models.FujifilmRecipe) -> RecipePropertyView:
    """
    Return *recipe*'s fields grouped into display categories, one value per row.

    Used when a reference recipe is being inspected on its own, so nothing is
    marked as changed and `compared_value` is None throughout.
    """
    return _build_property_view(reference=recipe, compared=None)


def get_recipe_property_comparison(
    *,
    reference: models.FujifilmRecipe,
    compared: models.FujifilmRecipe,
) -> RecipePropertyView:
    """
    Return every field of both recipes, grouped, with the pair of values and a
    changed flag on each row.

    Unlike `get_path_deltas`, which reports only what differs, this keeps the
    unchanged rows so the panel can show the full recipe and filter down to the
    changes on demand.
    """
    return _build_property_view(reference=reference, compared=compared)


def get_path_deltas(*, path_ids: list[int]) -> PathDeltaResult:
    """
    Compute per-node field deltas for an ordered path through the recipe graph.

    *path_ids* must be ordered root → clicked node. For each recipe:
    - The root (index 0) gets all its non-None field values.
    - Each subsequent node gets only the fields that changed vs the immediately preceding node.

    *root_diffs* contains every field where the root differs from the clicked (last) node,
    using the clicked node's values — a direct comparison independent of path length.
    """
    recipes_by_id = {
        r.pk: r for r in models.FujifilmRecipe.objects.filter(pk__in=path_ids)
    }
    missing = tuple(sorted(set(path_ids) - set(recipes_by_id)))
    ordered = [recipes_by_id[i] for i in path_ids if i in recipes_by_id]

    if not ordered:
        return PathDeltaResult(root_diffs=(), path_nodes=(), missing_ids=missing)

    path_nodes: list[PathNodeDelta] = []
    for i, recipe in enumerate(ordered):
        if i == 0:
            changed = _recipe_all_fields(recipe)
        else:
            changed = _recipe_diff_fields(ordered[i - 1], recipe)
        path_nodes.append(PathNodeDelta(
            recipe_id=recipe.pk,
            label=recipe.name or f"#{recipe.pk}",
            changed_fields=changed,
        ))

    root = ordered[0]
    clicked = ordered[-1]
    root_diffs = _recipe_diff_fields(root, clicked) if len(ordered) > 1 else ()

    return PathDeltaResult(
        root_diffs=root_diffs,
        path_nodes=tuple(path_nodes),
        missing_ids=missing,
    )


@attrs.frozen
class PanelRecipeData:
    """One recipe as the graph comparison panel shows it."""

    id: int
    label: str
    meta: str = ""


@attrs.frozen
class SimilarityHeadlineData:
    """The similarity headline above the comparison panel's field diff."""

    similarity_pct: int
    closeness_label: str
    identity_pct: int
    extras_pct: int


@attrs.frozen
class ComparisonPanelData:
    """
    The graph comparison panel in one of its two states: a reference recipe on
    its own, or a reference compared against a selected recipe.
    """

    reference: PanelRecipeData
    compared: PanelRecipeData | None
    properties: RecipePropertyView
    # Set only when a recipe is being compared.
    similarity: SimilarityHeadlineData | None
    path_nodes: tuple[PathNodeDelta, ...]


def build_comparison_panel(*, path_ids: Sequence[int]) -> ComparisonPanelData | None:
    """
    Build the graph comparison panel for an ordered path of recipe ids.

    *path_ids* runs reference -> selected recipe. One id (or a path resolving to
    a single recipe) renders the reference on its own; two or more compare the
    first against the last, with the similarity headline and, for a path longer
    than one hop, the per-node breakdown.

    Returns None when no id resolves to a recipe, so the caller can 404.
    """
    recipes_by_id = {
        r.pk: r for r in models.FujifilmRecipe.objects.filter(pk__in=path_ids)
    }
    ordered = [recipes_by_id[i] for i in path_ids if i in recipes_by_id]
    if not ordered:
        return None

    reference = ordered[0]
    compared = ordered[-1] if len(ordered) > 1 else None
    if compared is None:
        image_counts = get_image_counts(recipe_pks=[reference.pk])
        return ComparisonPanelData(
            reference=_panel_recipe(reference, image_count=image_counts.get(reference.pk, 0)),
            compared=None,
            properties=get_recipe_properties(recipe=reference),
            similarity=None,
            path_nodes=(),
        )

    path_nodes = get_path_deltas(path_ids=[r.pk for r in ordered]).path_nodes
    return ComparisonPanelData(
        reference=_panel_recipe(reference),
        compared=_panel_recipe(compared),
        properties=get_recipe_property_comparison(reference=reference, compared=compared),
        similarity=_similarity_headline(reference=reference, compared=compared),
        # A single hop needs no breakdown: the property list already shows every
        # change between the two recipes.
        path_nodes=path_nodes if len(path_nodes) > 2 else (),
    )


def _panel_recipe(recipe: models.FujifilmRecipe, *, image_count: int | None = None) -> PanelRecipeData:
    meta = ""
    if image_count is not None:
        plural = "" if image_count == 1 else "s"
        meta = f"{recipe.film_simulation} · {image_count:,} image{plural}"
    return PanelRecipeData(id=recipe.pk, label=recipe.name or f"#{recipe.pk}", meta=meta)


def _similarity_headline(
    *, reference: models.FujifilmRecipe, compared: models.FujifilmRecipe,
) -> SimilarityHeadlineData:
    breakdown = recipe_similarity.compute_similarity_breakdown(
        a=reference,
        b=compared,
        identity_weight=settings_queries.get_recipe_similarity_identity_weight(),
        extras_weight=settings_queries.get_recipe_similarity_extras_weight(),
    )
    return SimilarityHeadlineData(
        similarity_pct=round(breakdown.similarity * 100),
        closeness_label=recipe_similarity.closeness_label(breakdown.similarity),
        identity_pct=round(breakdown.identity_score * 100),
        extras_pct=round(breakdown.extras_score * 100),
    )


@attrs.frozen
class RecipeData:
    id: int
    name: str
    film_simulation: str
    dynamic_range: str
    d_range_priority: str
    grain_roughness: str
    grain_size: str
    color_chrome_effect: str
    color_chrome_fx_blue: str
    white_balance: str
    white_balance_red: int
    white_balance_blue: int
    image_count: int
    highlight: object = None                       # Decimal | None
    shadow: object = None                          # Decimal | None
    color: object = None                           # Decimal | None
    sharpness: object = None                       # Decimal | None
    high_iso_nr: object = None                     # Decimal | None
    clarity: object = None                         # Decimal | None
    monochromatic_color_warm_cool: object = None   # Decimal | None
    monochromatic_color_magenta_green: object = None  # Decimal | None
    cover_image_id: int | None = None              # most popular image for card background
    film_sim_logo_filename: str | None = None      # from FILM_SIM_LOGO mapping
    description: str = ""
    # Populated only by ``get_recipe_detail`` (one DB hit for the M2M plus a
    # pure lookup for bodies). Other producers default these to empty tuples
    # so list-view callers don't pay the extra query per recipe.
    sensors: tuple[str, ...] = ()
    bodies: tuple[str, ...] = ()


def _to_recipe_data(recipe: models.FujifilmRecipe) -> RecipeData:
    return RecipeData(
        id=recipe.pk,
        name=recipe.name,
        film_simulation=recipe.film_simulation,
        dynamic_range=recipe.dynamic_range,
        d_range_priority=recipe.d_range_priority,
        grain_roughness=recipe.grain_roughness,
        grain_size=recipe.grain_size,
        color_chrome_effect=recipe.color_chrome_effect,
        color_chrome_fx_blue=recipe.color_chrome_fx_blue,
        white_balance=recipe.white_balance,
        white_balance_red=recipe.white_balance_red,
        white_balance_blue=recipe.white_balance_blue,
        image_count=getattr(recipe, "image_count", 0),
        highlight=recipe.highlight,
        shadow=recipe.shadow,
        color=recipe.color,
        sharpness=recipe.sharpness,
        high_iso_nr=recipe.high_iso_nr,
        clarity=recipe.clarity,
        monochromatic_color_warm_cool=recipe.monochromatic_color_warm_cool,
        monochromatic_color_magenta_green=recipe.monochromatic_color_magenta_green,
        cover_image_id=recipe.cover_image_id or getattr(recipe, "fallback_cover_image_id", None),
        film_sim_logo_filename=FILM_SIM_LOGO.get(recipe.film_simulation),
        description=recipe.description,
    )


def recipe_data_from_model(*, recipe: models.FujifilmRecipe) -> RecipeData:
    """
    Serialise a recipe model into a ``RecipeData`` value object.

    For interface callers that need to hand a recipe to a template without
    leaking the ORM instance. This is a pure in-memory projection with no
    queries; ``image_count`` is read from an annotation when present and
    defaults to zero otherwise.
    """
    return _to_recipe_data(recipe)


def recipe_is_editable(*, recipe_id: int) -> bool:
    """
    Return True if the recipe has no associated Images.

    When True, all fields (including camera settings) can be modified.
    When False, only metadata fields (name, description) remain writable;
    settings fields are protected.
    """
    return not models.Image.objects.filter(fujifilm_recipe_id=recipe_id).exists()


def locked_recipe_settings_form_defaults(*, recipe: models.FujifilmRecipe) -> dict[str, str]:
    """
    Return the stored settings of a recipe whose settings are locked, keyed by
    edit-form field name, or an empty dict when the recipe is still editable.

    A recipe with associated images keeps only its name and description editable;
    its settings must not change. The edit form disables those inputs, so a POST
    omits them. These defaults are backfilled into such a POST so the submitted
    settings still match the stored recipe and form validation passes.
    """
    if recipe_is_editable(recipe_id=recipe.pk):
        return {}
    wb_value, kelvin = _parse_white_balance_for_form(white_balance=recipe.white_balance)
    defaults: dict[str, str] = {
        "film_simulation": recipe.film_simulation,
        "dynamic_range": recipe.dynamic_range or "",
        "d_range_priority": recipe.d_range_priority,
        "grain_roughness": recipe.grain_roughness,
        "grain_size": recipe.grain_size or "",
        "color_chrome_effect": recipe.color_chrome_effect,
        "color_chrome_fx_blue": recipe.color_chrome_fx_blue,
        "white_balance": wb_value,
        "white_balance_red": str(recipe.white_balance_red),
        "white_balance_blue": str(recipe.white_balance_blue),
        **({"highlight": str(recipe.highlight)} if recipe.highlight is not None else {}),
        **({"shadow": str(recipe.shadow)} if recipe.shadow is not None else {}),
        **({"color": str(recipe.color)} if recipe.color is not None else {}),
        **({"monochromatic_color_warm_cool": str(recipe.monochromatic_color_warm_cool)} if recipe.monochromatic_color_warm_cool is not None else {}),
        **({"monochromatic_color_magenta_green": str(recipe.monochromatic_color_magenta_green)} if recipe.monochromatic_color_magenta_green is not None else {}),
        "sharpness": str(recipe.sharpness) if recipe.sharpness is not None else "0",
        "high_iso_nr": str(recipe.high_iso_nr) if recipe.high_iso_nr is not None else "0",
        # Clarity is None on pre-X-Trans IV bodies. Omit it when None so the
        # backfilled POST leaves the (now optional) clarity field empty, which
        # cleans to None and keeps the locked recipe's value unchanged.
        **({"clarity": str(recipe.clarity)} if recipe.clarity is not None else {}),
    }
    if kelvin is not None:
        defaults["kelvin_temperature"] = str(kelvin)
    return defaults


def _parse_white_balance_for_form(white_balance: str) -> tuple[str, int | None]:
    """Split a stored white balance into the form's (mode, Kelvin) pair."""
    if white_balance.endswith("K"):
        try:
            return "Kelvin", int(white_balance[:-1])
        except ValueError:
            pass
    return white_balance, None


def recipe_card_preview_is_renderable(*, recipe_id: int, image_id: int | None) -> bool:
    """
    Return whether a recipe card preview can be generated: the recipe exists and,
    when a background image is chosen, that image exists too.

    A cheap existence check so the picker can show a friendly message rather than
    a broken image; the card itself is composed when the browser loads the file.
    """
    if not models.FujifilmRecipe.objects.filter(pk=recipe_id).exists():
        return False
    if image_id is not None and not models.Image.objects.filter(pk=image_id).exists():
        return False
    return True


def _version_line_recipe_ids(*, recipe_id: int) -> frozenset[int]:
    """
    Return the ids of every recipe sharing *recipe_id*'s version line, or an empty
    set when it belongs to no version line.
    """
    member = models.RecipeGroupMember.objects.filter(
        recipe_id=recipe_id,
        group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
    ).first()
    if member is None:
        return frozenset()
    return frozenset(
        models.RecipeGroupMember.objects
        .filter(group_id=member.group_id, group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE)
        .values_list("recipe_id", flat=True)
    )


_RELATED_MOSAIC_SIZE = 3


def _top_image_ids_by_recipe(*, recipe_ids: Sequence[int], per_recipe: int) -> dict[int, tuple[int, ...]]:
    """
    Map each recipe id to its best up-to-*per_recipe* image ids (rating desc, then
    most recent). Recipes with no images are simply absent from the result.
    """
    if not recipe_ids:
        return {}
    buckets: dict[int, list[int]] = defaultdict(list)
    rows = (
        models.Image.objects
        .filter(fujifilm_recipe_id__in=recipe_ids)
        .order_by("-rating", "-taken_at", "id")
        .values_list("fujifilm_recipe_id", "id")
    )
    for recipe_id, image_id in rows:
        bucket = buckets[recipe_id]
        if len(bucket) < per_recipe:
            bucket.append(image_id)
    return {recipe_id: tuple(ids) for recipe_id, ids in buckets.items()}


@attrs.frozen
class RelatedRecipeData:
    id: int
    name: str
    film_simulation: str
    film_sim_logo_filename: str | None
    cover_image_id: int | None
    # Up to _RELATED_MOSAIC_SIZE image ids for the card's photo mosaic, best first.
    image_ids: tuple[int, ...]
    similarity: float
    # Plain-language closeness word derived from ``similarity`` (e.g. "Very close").
    closeness_label: str


def get_related_named_recipes(*, recipe_id: int, limit: int = 4) -> tuple[RelatedRecipeData, ...]:
    """
    Return the *limit* named recipes most similar to *recipe_id*, most similar first.

    Excluded: unnamed recipes, the recipe itself, and any recipe in the same version
    line (those are already reachable through the version history and would only
    crowd out genuinely different neighbours). Every *other* version line is
    collapsed to its single most similar member, so the results span distinct
    recipes rather than several versions of one. Recipes in no version line each
    stand on their own. Similarity is the ADR 019 metric, computed in the database
    by :func:`src.domain.recipes.similarity.annotate_similarity`. Each result
    carries its cover image (the explicit cover if set, otherwise the highest-rated
    image).

    :raises models.FujifilmRecipe.DoesNotExist: If no recipe with *recipe_id* exists.
    """
    reference = models.FujifilmRecipe.objects.get(pk=recipe_id)
    version_line_recipe_ids = _version_line_recipe_ids(recipe_id=recipe_id)
    cover_subquery = (
        models.Image.objects.filter(fujifilm_recipe=OuterRef("pk"))
        .order_by("-rating", "-taken_at", "id")
        .values("id")[:1]
    )
    version_line_subquery = (
        models.RecipeGroupMember.objects
        .filter(recipe=OuterRef("pk"), group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE)
        .values("group_id")[:1]
    )
    candidates = (
        models.FujifilmRecipe.objects
        .exclude(pk=recipe_id)
        .exclude(name="")
        .exclude(pk__in=version_line_recipe_ids)
        .annotate(
            fallback_cover_image_id=Subquery(cover_subquery),
            version_line_group_id=Subquery(version_line_subquery),
        )
    )
    # Walk the ranked candidates and keep the most similar recipe per version
    # line (standalone recipes, with no line, are each kept), stopping at *limit*.
    ranked: list[models.FujifilmRecipe] = []
    seen_version_lines: set[int] = set()
    ordered = recipe_similarity.annotate_similarity(
        candidates,
        reference=reference,
        identity_weight=settings_queries.get_recipe_similarity_identity_weight(),
        extras_weight=settings_queries.get_recipe_similarity_extras_weight(),
    ).order_by("-similarity", "pk")
    for recipe in ordered.iterator():
        group_id = getattr(recipe, "version_line_group_id", None)
        if group_id is not None:
            if group_id in seen_version_lines:
                continue
            seen_version_lines.add(group_id)
        ranked.append(recipe)
        if len(ranked) >= limit:
            break

    images_by_recipe = _top_image_ids_by_recipe(
        recipe_ids=[recipe.pk for recipe in ranked],
        per_recipe=_RELATED_MOSAIC_SIZE,
    )

    results: list[RelatedRecipeData] = []
    for recipe in ranked:
        cover_image_id = recipe.cover_image_id or getattr(recipe, "fallback_cover_image_id", None)
        # The mosaic leads with the recipe's cover, then its other best shots.
        mosaic = images_by_recipe.get(recipe.pk, ())
        if cover_image_id is not None and cover_image_id not in mosaic:
            mosaic = (cover_image_id, *mosaic)
        similarity = float(getattr(recipe, "similarity"))
        results.append(RelatedRecipeData(
            id=recipe.pk,
            name=recipe.name,
            film_simulation=recipe.film_simulation,
            film_sim_logo_filename=FILM_SIM_LOGO.get(recipe.film_simulation),
            cover_image_id=cover_image_id,
            image_ids=mosaic[:_RELATED_MOSAIC_SIZE],
            similarity=similarity,
            closeness_label=recipe_similarity.closeness_label(similarity),
        ))
    return tuple(results)


@attrs.frozen
class RecipeDetailContext:
    recipe: RecipeData
    is_monochromatic: bool
    settings_editable: bool
    collections: tuple[CollectionSummaryData, ...]
    related_recipes: tuple[RelatedRecipeData, ...]


def get_recipe_detail(*, recipe_id: int) -> RecipeDetailContext:
    """
    Return the recipe with the given primary key as a RecipeDetailContext.

    The ``cover_image_id`` on the returned ``RecipeData`` is the recipe's explicit
    cover image if one has been set, otherwise the highest-rated image associated
    with the recipe (by rating desc, taken_at desc, id asc).

    :raises models.FujifilmRecipe.DoesNotExist: If no recipe with *recipe_id* exists.
    """
    cover_subquery = (
        models.Image.objects.filter(fujifilm_recipe=OuterRef("pk"))
        .order_by("-rating", "-taken_at", "id")
        .values("id")[:1]
    )
    recipe = (
        models.FujifilmRecipe.objects.annotate(
            image_count=Count("images"),
            fallback_cover_image_id=Subquery(cover_subquery),
        ).get(pk=recipe_id)
    )
    sensors = tuple(sorted(recipe.sensors.values_list("name", flat=True)))
    bodies = recipe_sensors.cameras_for_sensors(sensors)
    recipe_data = attrs.evolve(
        _to_recipe_data(recipe), sensors=sensors, bodies=bodies
    )
    return RecipeDetailContext(
        recipe=recipe_data,
        is_monochromatic=recipe_data.film_simulation in MONOCHROMATIC_FILM_SIMULATIONS,
        settings_editable=recipe_is_editable(recipe_id=recipe_id),
        collections=tuple(get_collections_for_recipe(recipe_id=recipe_id)),
        related_recipes=get_related_named_recipes(recipe_id=recipe_id, limit=4),
    )


def get_filtered_recipes(
    *,
    active_filters: Mapping[str, Sequence[str]],
    name_search: str = "",
) -> list[RecipeData]:
    """
    Return all recipes matching the given multi-valued field filters.

    *active_filters* maps recipe field names to lists of allowed values,
    e.g. ``{"film_simulation": ["Provia", "Classic Chrome"], "grain_roughness": ["Off"]}``.
    An empty list for a key is ignored (treated as no filter on that field).
    Pass an empty dict to return all recipes.

    *name_search* is an optional case-insensitive substring filter on the recipe name.

    Results are ordered by:
    1. Whether the recipe has a name — named recipes before unnamed.
    2. Image count descending (most-used recipes first).
    3. Primary key ascending as a stable tiebreaker.
    """
    qs = models.FujifilmRecipe.objects.annotate(
        image_count=Count("images"),
        has_name=Case(
            When(name="", then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        ),
    )
    for field, values in active_filters.items():
        if values:
            qs = qs.filter(**{f"{field}__in": values})
    if name_search:
        qs = qs.filter(Q(name__icontains=name_search))
    qs = qs.order_by("-has_name", "-image_count", "pk")
    return [_to_recipe_data(r) for r in qs]


def get_recipe_sidebar_filter_options(
    *,
    active_filters: Mapping[str, Sequence[str]],
    name_search: str = "",
) -> dict[str, dict[str, object]]:
    """
    Return faceted filter options for the recipe explorer sidebar.

    For each field in RECIPE_FILTER_FIELDS, counts the number of recipes matching
    that field value while applying all OTHER active filters (faceted search).
    Counts represent recipes, not images.

    *name_search* is applied to all facet counts so they reflect the current search.
    """
    sensor_selected: Sequence[str] = active_filters.get("sensors", [])
    sensor_base_qs = models.FujifilmRecipe.objects.all()
    if name_search:
        sensor_base_qs = sensor_base_qs.filter(Q(name__icontains=name_search))
    for other_field, values in active_filters.items():
        if other_field == "sensors" or not values:
            continue
        sensor_base_qs = sensor_base_qs.filter(**{f"{other_field}__in": values})

    sensor_counts: dict[str, int] = {
        row["sensors__name"]: row["count"]
        for row in (
            sensor_base_qs
            .filter(sensors__isnull=False)
            .values("sensors__name")
            .annotate(count=Count("pk", distinct=True))
        )
    }
    no_sensor_count = sensor_base_qs.filter(sensors__isnull=True).count()
    if no_sensor_count:
        sensor_counts[filter_queries.SENSOR_NONE_VALUE] = no_sensor_count

    all_sensor_values: set[str] = set(sensor_counts) | set(sensor_selected)
    sorted_sensor_values = sorted(
        all_sensor_values,
        key=lambda v: (0 if v in sensor_counts else 1, 1 if v == filter_queries.SENSOR_NONE_VALUE else 0, v),
    )
    _sensor_section: dict[str, object] = {
        "label": "Sensor",
        "options": [
            {
                "value": v,
                "label": filter_queries.SENSOR_NONE_LABEL if v == filter_queries.SENSOR_NONE_VALUE else v,
                "count": sensor_counts.get(v, 0),
                "available": v in sensor_counts,
                "selected": v in sensor_selected,
            }
            for v in sorted_sensor_values
        ],
        "selected": sensor_selected,
    }

    result: dict[str, dict[str, object]] = {}
    for field, label in filter_queries.RECIPE_FILTER_FIELDS:
        model_field = models.FujifilmRecipe._meta.get_field(field)
        is_numeric = isinstance(model_field, (db_models.IntegerField, db_models.DecimalField))

        base_qs = models.FujifilmRecipe.objects.all()
        if name_search:
            base_qs = base_qs.filter(Q(name__icontains=name_search))
        for other_field, values in active_filters.items():
            if other_field == field or not values:
                continue
            if other_field == "sensors":
                base_qs = filter_queries.filter_recipes_by_sensors(base_qs, values)
            else:
                base_qs = base_qs.filter(**{f"{other_field}__in": values})
        if is_numeric:
            base_qs = base_qs.exclude(**{f"{field}__isnull": True})
        else:
            base_qs = base_qs.exclude(**{field: ""})

        available_counts: dict[str, int] = {
            filter_queries.decimal_filter_str(row[field]): row["count"]
            for row in base_qs.values(field).annotate(count=Count("pk"))
        }
        selected_values = active_filters.get(field, [])
        all_values: set[str] = set(available_counts) | set(selected_values)

        if is_numeric:
            def _sort_key(v: str) -> tuple[int, float]:
                try:
                    return (0 if v in available_counts else 1, float(v))
                except (ValueError, TypeError):
                    return (0 if v in available_counts else 1, 0)
            sorted_values = sorted(all_values, key=_sort_key)
        else:
            sorted_values = sorted(
                all_values,
                key=lambda v: (0 if v in available_counts else 1, v),
            )

        result[field] = {
            "label": label,
            "options": [
                {
                    "value": v,
                    "count": available_counts.get(v, 0),
                    "available": v in available_counts,
                    "selected": v in selected_values,
                }
                for v in sorted_values
            ],
            "selected": selected_values,
        }
        if field == "film_simulation":
            result["sensors"] = _sensor_section

    return result


@attrs.frozen
class RecipeGalleryPage:
    items: tuple[RecipeData, ...]
    has_next: bool
    next_page_number: int | None  # None when has_next is False
    has_previous: bool
    number: int


@attrs.frozen
class RecipeGalleryData:
    page_obj: RecipeGalleryPage
    sidebar_options: dict[str, dict[str, object]]


def get_recipe_gallery_data(
    *,
    active_filters: Mapping[str, Sequence[str]],
    name_search: str = "",
    page_number: int | str,
    page_size: int,
) -> RecipeGalleryData:
    """
    Return all data needed to render the recipe explorer page.

    Filters recipes by *active_filters* (multi-valued field lookups), annotates
    each with its image count and the ID of its most popular image (for the card
    background), paginates, and returns domain value objects — no ORM models escape.

    *name_search* is an optional case-insensitive substring filter on the recipe name.

    Results are ordered by:
    1. Whether the recipe has a name — named recipes before unnamed.
    2. Image count descending (most-used recipes first).
    3. Primary key ascending as a stable tiebreaker.
    """
    cover_subquery = (
        models.Image.objects
        .filter(fujifilm_recipe=OuterRef("pk"))
        .order_by("-rating", "-taken_at", "id")
        .values("id")[:1]
    )
    qs = models.FujifilmRecipe.objects.annotate(
        image_count=Count("images"),
        has_name=Case(
            When(name="", then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        ),
        fallback_cover_image_id=Subquery(cover_subquery),
    )
    sensor_values = active_filters.get("sensors", [])
    for field, values in active_filters.items():
        if not values or field == "sensors":
            continue
        qs = qs.filter(**{f"{field}__in": values})
    if sensor_values:
        matching_pks = filter_queries.filter_recipes_by_sensors(
            models.FujifilmRecipe.objects.all(), sensor_values
        ).values("pk")
        qs = qs.filter(pk__in=matching_pks)
    if name_search:
        qs = qs.filter(Q(name__icontains=name_search))
    qs = qs.order_by("-has_name", "-image_count", "pk")

    raw_page = django_paginator.Paginator(qs, page_size).get_page(page_number)
    page = RecipeGalleryPage(
        items=tuple(_to_recipe_data(r) for r in raw_page.object_list),
        has_next=raw_page.has_next(),
        next_page_number=raw_page.next_page_number() if raw_page.has_next() else None,
        has_previous=raw_page.has_previous(),
        number=raw_page.number,
    )
    return RecipeGalleryData(
        page_obj=page,
        sidebar_options=get_recipe_sidebar_filter_options(active_filters=active_filters, name_search=name_search),
    )


@attrs.frozen
class RecipeNotInVersionLineError(Exception):
    recipe_id: int


@attrs.frozen
class VersionLineRecipe:
    recipe_id: int
    position: int
    label: str
    name: str
    is_current: bool


@attrs.frozen
class VersionLineResult:
    recipes: tuple[VersionLineRecipe, ...]


def get_recipes_in_version_line(*, recipe_id: int) -> VersionLineResult:
    """
    Return all recipes belonging to the same VERSION_LINE group as recipe_id.

    :raises RecipeNotInVersionLineError: If recipe_id has no VERSION_LINE group member.
    """
    try:
        member = models.RecipeGroupMember.objects.get(
            recipe_id=recipe_id,
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
        )
    except models.RecipeGroupMember.DoesNotExist:
        raise RecipeNotInVersionLineError(recipe_id=recipe_id)

    members = (
        models.RecipeGroupMember.objects
        .filter(group_id=member.group_id)
        .select_related("recipe")
        .order_by("position")
    )
    version_recipes: list[VersionLineRecipe] = []
    for m in members:
        assert m.position is not None, "VERSION_LINE members always have a position"
        version_recipes.append(VersionLineRecipe(
            recipe_id=m.recipe_id,
            position=m.position,
            label=f"v{m.position}",
            name=m.recipe.name,
            is_current=(m.recipe_id == recipe_id),
        ))
    recipes = tuple(version_recipes)
    return VersionLineResult(recipes=recipes)


_MOVE_SEARCH_LIMIT = 30


@attrs.frozen
class RecipeMoveCandidate:
    recipe_id: int
    name: str
    version_label: str
    group_id: int
    group_member_count: int


def search_recipes_for_version_line_move(
    *,
    source_recipe_id: int,
    name_search: str,
) -> tuple[RecipeMoveCandidate, ...]:
    """
    Return up to 30 recipes from other VERSION_LINE groups whose name contains name_search.

    Excludes all recipes in the same group as source_recipe_id.
    Returns an empty tuple when name_search is blank.

    :raises RecipeNotInVersionLineError: If source_recipe_id has no VERSION_LINE membership.
    """
    if not name_search.strip():
        return ()

    try:
        source_member = models.RecipeGroupMember.objects.get(
            recipe_id=source_recipe_id,
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
        )
    except models.RecipeGroupMember.DoesNotExist:
        raise RecipeNotInVersionLineError(recipe_id=source_recipe_id)

    source_group_id = source_member.group_id

    member_count_sq = (
        models.RecipeGroupMember.objects
        .filter(group_id=OuterRef("group_id"))
        .values("group_id")
        .annotate(cnt=Count("pk"))
        .values("cnt")
    )

    members = (
        models.RecipeGroupMember.objects
        .filter(
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
            recipe__name__icontains=name_search,
        )
        .exclude(group_id=source_group_id)
        .select_related("recipe")
        .annotate(group_member_count=Subquery(member_count_sq))
        .order_by("recipe__name")
    )[:_MOVE_SEARCH_LIMIT]

    return tuple(
        RecipeMoveCandidate(
            recipe_id=m.recipe_id,
            name=m.recipe.name,
            version_label=f"v{m.position}",
            group_id=m.group_id,
            group_member_count=m.group_member_count,
        )
        for m in members
    )


@attrs.frozen
class VersionLineGroupNotFoundError(Exception):
    group_id: int


def get_simulated_version_line_members(
    *,
    source_recipe_id: int,
    destination_group_id: int,
    position: int | None = None,
) -> VersionLineResult:
    """
    Return a VersionLineResult showing the destination group after the move (read-only).

    The source recipe is inserted at position (default: last) and marked is_current=True.
    All destination members retain is_current=False.

    :raises VersionLineGroupNotFoundError: If destination_group_id has no members.
    """
    first_member = (
        models.RecipeGroupMember.objects
        .filter(group_id=destination_group_id)
        .order_by("position")
        .first()
    )
    if first_member is None:
        raise VersionLineGroupNotFoundError(group_id=destination_group_id)

    destination_result = get_recipes_in_version_line(recipe_id=first_member.recipe_id)
    destination_count = len(destination_result.recipes)
    target_position = destination_count + 1 if position is None else position

    source_name: str = (
        models.FujifilmRecipe.objects
        .values_list("name", flat=True)
        .get(pk=source_recipe_id)
    )
    source_recipe = VersionLineRecipe(
        recipe_id=source_recipe_id,
        position=target_position,
        label=f"v{target_position}",
        name=source_name,
        is_current=True,
    )

    updated: list[VersionLineRecipe] = []
    for vr in destination_result.recipes:
        new_pos = vr.position + 1 if vr.position >= target_position else vr.position
        updated.append(attrs.evolve(vr, position=new_pos, label=f"v{new_pos}", is_current=False))
    updated.append(source_recipe)
    updated.sort(key=lambda r: r.position)

    return VersionLineResult(recipes=tuple(updated))


@attrs.frozen
class RecipeListPage:
    page_obj: object  # Django Page; object_list contains FujifilmRecipe instances


def get_recipe_list(
    *,
    filters: Mapping[str, object],
    page_number: int | str,
    page_size: int,
) -> RecipeListPage:
    """
    Return a paginated list of recipes matching the given field filters.

    *filters* is a mapping of ORM field lookup kwargs (equality by default),
    e.g. ``{"film_simulation": "Provia"}``.  Pass an empty dict to list all recipes.

    Results are ordered by:
    1. Whether the recipe has a name — named recipes before unnamed.
    2. Image count descending (most-used recipes first).
    3. Primary key ascending as a stable tiebreaker.
    """
    qs = (
        models.FujifilmRecipe.objects
        .filter(**filters)
        .annotate(
            image_count=Count("images"),
            has_name=Case(
                When(name="", then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ),
        )
        .order_by("-has_name", "-image_count", "pk")
    )
    page_obj = django_paginator.Paginator(qs, page_size).get_page(page_number)
    return RecipeListPage(page_obj=page_obj)


# ----------------------------------------------------------------------------
# Recipe collections
# ----------------------------------------------------------------------------

# Best-rated images shown in a collection card's mosaic before it falls back to
# the film-simulation logo legend.
_COLLECTION_MOSAIC_IMAGE_LIMIT = 4

# Cap on the recipe list offered in the collection editor's add panel.
_COLLECTION_EDITOR_SEARCH_LIMIT = 50


@attrs.frozen
class CollectionNotFound(Exception):
    collection_id: int


@attrs.frozen
class CollectionFilmSim:
    film_simulation: str
    logo_filename: str | None


@attrs.frozen
class CollectionSummaryData:
    id: int
    name: str
    recipe_count: int
    film_sims: tuple[CollectionFilmSim, ...]
    mosaic_image_ids: tuple[int, ...]


def get_collection_summaries(
    *,
    name_search: str = "",
    recipe_name_search: str = "",
    film_simulations: Sequence[str] = (),
) -> list[CollectionSummaryData]:
    """
    Return collection cards matching the given filters, ordered by name.

    A collection matches when its name contains *name_search*, it holds a recipe
    whose name contains *recipe_name_search*, and it holds a recipe of one of
    *film_simulations* — each filter is applied only when non-empty. Every card
    carries its recipe count, the distinct film simulations of its recipes (most
    frequent first, with logo filenames) for the legend, and up to four
    best-rated images across its recipes for the mosaic. A card with no images
    yet returns an empty ``mosaic_image_ids`` so the caller renders the
    logo-only fallback.
    """
    groups = models.RecipeGroup.objects.filter(
        group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION,
    )
    if name_search:
        groups = groups.filter(name__icontains=name_search)
    if recipe_name_search:
        groups = groups.filter(members__recipe__name__icontains=recipe_name_search)
    if film_simulations:
        groups = groups.filter(members__recipe__film_simulation__in=list(film_simulations))
    group_rows = list(groups.distinct().order_by(Lower("name"), "pk").values("pk", "name"))
    if not group_rows:
        return []

    group_ids = [row["pk"] for row in group_rows]
    name_by_id = {row["pk"]: row["name"] for row in group_rows}

    members = (
        models.RecipeGroupMember.objects
        .filter(group_id__in=group_ids, group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION)
        .select_related("recipe")
        .order_by("group_id", "position", "pk")
    )
    members_by_group: dict[int, list[models.RecipeGroupMember]] = {}
    for member in members:
        members_by_group.setdefault(member.group_id, []).append(member)

    top_image_by_recipe = _top_image_by_recipe(
        recipe_ids={member.recipe_id for member in members}
    )

    summaries: list[CollectionSummaryData] = []
    for group_id in group_ids:
        group_members = members_by_group.get(group_id, [])
        summaries.append(
            CollectionSummaryData(
                id=group_id,
                name=name_by_id[group_id],
                recipe_count=len(group_members),
                film_sims=_collection_film_sims(group_members),
                mosaic_image_ids=_collection_mosaic(group_members, top_image_by_recipe),
            )
        )
    return summaries


def get_collections_for_recipe(*, recipe_id: int) -> list[CollectionSummaryData]:
    """
    Return the collections that contain *recipe_id*, ordered by name.

    Each card carries the same data as ``get_collection_summaries`` — its recipe
    count, the distinct film simulations of its recipes (most frequent first,
    with logo filenames) for the legend, and up to four best-rated images across
    its recipes for the mosaic. A collection with no images yet returns an empty
    ``mosaic_image_ids`` so the caller renders the logo-only fallback. Returns an
    empty list when the recipe belongs to no collection.
    """
    group_rows = list(
        models.RecipeGroup.objects
        .filter(
            group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION,
            members__recipe_id=recipe_id,
        )
        .distinct()
        .order_by(Lower("name"), "pk")
        .values("pk", "name")
    )
    if not group_rows:
        return []

    group_ids = [row["pk"] for row in group_rows]
    name_by_id = {row["pk"]: row["name"] for row in group_rows}

    members = (
        models.RecipeGroupMember.objects
        .filter(group_id__in=group_ids, group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION)
        .select_related("recipe")
        .order_by("group_id", "position", "pk")
    )
    members_by_group: dict[int, list[models.RecipeGroupMember]] = {}
    for member in members:
        members_by_group.setdefault(member.group_id, []).append(member)

    top_image_by_recipe = _top_image_by_recipe(
        recipe_ids={member.recipe_id for member in members}
    )

    summaries: list[CollectionSummaryData] = []
    for group_id in group_ids:
        group_members = members_by_group.get(group_id, [])
        summaries.append(
            CollectionSummaryData(
                id=group_id,
                name=name_by_id[group_id],
                recipe_count=len(group_members),
                film_sims=_collection_film_sims(group_members),
                mosaic_image_ids=_collection_mosaic(group_members, top_image_by_recipe),
            )
        )
    return summaries


def _top_image_by_recipe(*, recipe_ids: set[int]) -> dict[int, tuple[int, float]]:
    """
    Map each recipe id to its best image as ``(image_id, rating)``.

    The best image is the highest-rated, breaking ties by most recent then id —
    the same ordering the explorer uses for card backgrounds. Recipes with no
    image are absent from the mapping.
    """
    if not recipe_ids:
        return {}
    top_id_sq = (
        models.Image.objects.filter(fujifilm_recipe=OuterRef("pk"))
        .order_by("-rating", "-taken_at", "id").values("id")[:1]
    )
    top_rating_sq = (
        models.Image.objects.filter(fujifilm_recipe=OuterRef("pk"))
        .order_by("-rating", "-taken_at", "id").values("rating")[:1]
    )
    result: dict[int, tuple[int, float]] = {}
    for row in (
        models.FujifilmRecipe.objects.filter(pk__in=recipe_ids)
        .annotate(top_image_id=Subquery(top_id_sq), top_rating=Subquery(top_rating_sq))
        .values("pk", "top_image_id", "top_rating")
    ):
        if row["top_image_id"] is not None:
            result[row["pk"]] = (row["top_image_id"], float(row["top_rating"] or 0))
    return result


def _collection_film_sims(
    members: Sequence[models.RecipeGroupMember],
) -> tuple[CollectionFilmSim, ...]:
    counts: dict[str, int] = {}
    for member in members:
        film_sim = member.recipe.film_simulation
        counts[film_sim] = counts.get(film_sim, 0) + 1
    return tuple(
        CollectionFilmSim(film_simulation=film_sim, logo_filename=FILM_SIM_LOGO.get(film_sim))
        for film_sim in sorted(counts, key=lambda fs: (-counts[fs], fs))
    )


def _collection_mosaic(
    members: Sequence[models.RecipeGroupMember],
    top_image_by_recipe: Mapping[int, tuple[int, float]],
) -> tuple[int, ...]:
    rated: list[tuple[int, float]] = [
        top_image_by_recipe[member.recipe_id]
        for member in members
        if member.recipe_id in top_image_by_recipe
    ]
    rated.sort(key=lambda pair: pair[1], reverse=True)
    mosaic: list[int] = []
    seen: set[int] = set()
    for image_id, _rating in rated:
        if image_id in seen:
            continue
        seen.add(image_id)
        mosaic.append(image_id)
        if len(mosaic) >= _COLLECTION_MOSAIC_IMAGE_LIMIT:
            break
    return tuple(mosaic)


@attrs.frozen
class CollectionFilmSimFacet:
    value: str
    count: int
    available: bool
    selected: bool


@attrs.frozen
class CollectionFilterOptions:
    film_simulations: tuple[CollectionFilmSimFacet, ...]


def get_collection_filter_options(
    *, selected_film_simulations: Sequence[str] = (),
) -> CollectionFilterOptions:
    """
    Return the film-simulation facet for the collections sidebar.

    Each option's count is the number of distinct collections holding at least
    one recipe of that film simulation. A currently selected value with no
    matches is kept in the list, marked unavailable, so it can be unticked.
    """
    counts = {
        row["recipe__film_simulation"]: row["count"]
        for row in (
            models.RecipeGroupMember.objects
            .filter(group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION)
            .values("recipe__film_simulation")
            .annotate(count=Count("group_id", distinct=True))
        )
    }
    selected = set(selected_film_simulations)
    values = sorted(set(counts) | selected, key=lambda v: (0 if v in counts else 1, v))
    return CollectionFilterOptions(
        film_simulations=tuple(
            CollectionFilmSimFacet(
                value=value,
                count=counts.get(value, 0),
                available=value in counts,
                selected=value in selected,
            )
            for value in values
        )
    )


@attrs.frozen
class CollectionMemberData:
    recipe_id: int
    name: str
    film_simulation: str
    film_sim_logo_filename: str | None
    image_count: int
    position: int


@attrs.frozen
class CollectionDetailData:
    id: int
    name: str
    members: tuple[CollectionMemberData, ...]


def get_collection_detail(*, collection_id: int) -> CollectionDetailData:
    """
    Return the collection with its recipes in stored order.

    :raises CollectionNotFound: If no collection with *collection_id* exists.
    """
    try:
        group = models.RecipeGroup.objects.get(
            pk=collection_id, group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION,
        )
    except models.RecipeGroup.DoesNotExist:
        raise CollectionNotFound(collection_id=collection_id)

    members = (
        models.RecipeGroupMember.objects
        .filter(group_id=group.pk)
        .select_related("recipe")
        .annotate(recipe_image_count=Count("recipe__images"))
        .order_by("position", "pk")
    )
    member_data = tuple(
        CollectionMemberData(
            recipe_id=member.recipe_id,
            name=member.recipe.name,
            film_simulation=member.recipe.film_simulation,
            film_sim_logo_filename=FILM_SIM_LOGO.get(member.recipe.film_simulation),
            image_count=member.recipe_image_count,
            position=member.position if member.position is not None else 0,
        )
        for member in members
    )
    return CollectionDetailData(id=group.pk, name=group.name, members=member_data)


@attrs.frozen
class SlotAssignment:
    """One recipe of a collection paired with the camera slot it will be written to."""

    slot_index: int  # 1-based custom slot number (e.g. 1 for C1)
    recipe_id: int


@attrs.frozen
class CollectionTransferPlan:
    """
    How a collection's ordered recipes map onto a camera's custom slots.

    The i-th recipe goes to slot i. When the collection has fewer recipes than
    the camera has slots, the trailing slots are left as they are
    (``untouched_slot_count``); when it has more, the surplus recipes are not
    written at all (``dropped_recipe_ids``).
    """

    assignments: tuple[SlotAssignment, ...]
    dropped_recipe_ids: tuple[int, ...]
    untouched_slot_count: int


def plan_collection_transfer(
    *, member_recipe_ids: Sequence[int], slot_count: int,
) -> CollectionTransferPlan:
    """
    Map a collection's recipes onto camera slots, in order.

    Args:
        member_recipe_ids: The collection's recipe ids in the order they should
                           be written, first recipe to slot 1.
        slot_count:        Number of custom slots the camera exposes. ``0`` for a
                           model with no custom slots (or an unrecognised one),
                           in which case nothing can be written.

    The rules the feature hinges on:
      - recipes == slots: every recipe is written, nothing left over;
      - recipes  < slots: the trailing ``untouched_slot_count`` slots are kept;
      - recipes  > slots: only the first ``slot_count`` recipes are written and
        the rest land in ``dropped_recipe_ids``.
    """
    written_count = min(len(member_recipe_ids), slot_count)
    assignments = tuple(
        SlotAssignment(slot_index=index, recipe_id=recipe_id)
        for index, recipe_id in enumerate(member_recipe_ids[:written_count], start=1)
    )
    return CollectionTransferPlan(
        assignments=assignments,
        dropped_recipe_ids=tuple(member_recipe_ids[written_count:]),
        untouched_slot_count=slot_count - written_count,
    )


@attrs.frozen
class RecipeOptionData:
    recipe_id: int
    name: str
    film_simulation: str
    film_sim_logo_filename: str | None
    image_count: int
    in_collection: bool


def get_recipes_for_collection_editor(
    *, name_search: str = "", in_collection_id: int | None = None,
) -> list[RecipeOptionData]:
    """
    Return recipes for the collection editor's add panel, most-used first.

    When *in_collection_id* is given, recipes already in that collection are
    flagged with ``in_collection=True`` so the panel can mark them as added.
    """
    in_collection_ids: set[int] = set()
    if in_collection_id is not None:
        in_collection_ids = set(
            models.RecipeGroupMember.objects
            .filter(
                group_id=in_collection_id,
                group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION,
            )
            .values_list("recipe_id", flat=True)
        )

    qs = models.FujifilmRecipe.objects.annotate(
        image_count=Count("images"),
        has_name=Case(
            When(name="", then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        ),
    )
    if name_search:
        qs = qs.filter(Q(name__icontains=name_search))
    qs = qs.order_by("-has_name", "-image_count", "pk")[:_COLLECTION_EDITOR_SEARCH_LIMIT]

    return [
        RecipeOptionData(
            recipe_id=recipe.pk,
            name=recipe.name,
            film_simulation=recipe.film_simulation,
            film_sim_logo_filename=FILM_SIM_LOGO.get(recipe.film_simulation),
            image_count=recipe.image_count,
            in_collection=recipe.pk in in_collection_ids,
        )
        for recipe in qs
    ]


def get_recipe_editor_options(*, recipe_ids: Sequence[int]) -> list[RecipeOptionData]:
    """
    Return option rows for exactly *recipe_ids*, in that order (``in_collection``
    always True). Unknown or repeated ids are skipped. Used to rebuild the
    ordered selection in the collection editor, e.g. after a form error.
    """
    by_id = {
        recipe.pk: recipe
        for recipe in (
            models.FujifilmRecipe.objects
            .filter(pk__in=list(recipe_ids))
            .annotate(image_count=Count("images"))
        )
    }
    ordered: list[RecipeOptionData] = []
    seen: set[int] = set()
    for recipe_id in recipe_ids:
        if recipe_id in seen or recipe_id not in by_id:
            continue
        seen.add(recipe_id)
        recipe = by_id[recipe_id]
        ordered.append(
            RecipeOptionData(
                recipe_id=recipe.pk,
                name=recipe.name,
                film_simulation=recipe.film_simulation,
                film_sim_logo_filename=FILM_SIM_LOGO.get(recipe.film_simulation),
                image_count=recipe.image_count,
                in_collection=True,
            )
        )
    return ordered

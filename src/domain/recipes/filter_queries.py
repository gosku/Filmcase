from collections.abc import Sequence

from django.db import models as db_models

from src.data import models

SENSOR_NONE_VALUE = "none"
SENSOR_NONE_LABEL = "Not assigned"


def decimal_filter_str(value: object) -> str:
    """Convert a DB Decimal value to a filter string, dropping redundant .0 suffixes."""
    try:
        n = float(value)  # type: ignore[arg-type]
        return str(int(n)) if n == int(n) else str(value)
    except (TypeError, ValueError):
        return str(value)


def filter_recipes_by_sensors(
    qs: db_models.QuerySet[models.FujifilmRecipe],
    sensor_values: Sequence[str],
) -> db_models.QuerySet[models.FujifilmRecipe]:
    named = [v for v in sensor_values if v != SENSOR_NONE_VALUE]
    include_none = SENSOR_NONE_VALUE in sensor_values
    if named and include_none:
        return qs.filter(
            db_models.Q(sensors__name__in=named) | db_models.Q(sensors__isnull=True)
        ).distinct()
    if named:
        return qs.filter(sensors__name__in=named).distinct()
    if include_none:
        return qs.filter(sensors__isnull=True)
    return qs


RECIPE_FILTER_FIELDS = [
    ("film_simulation", "Film Simulation"),
    ("dynamic_range", "Dynamic Range"),
    ("d_range_priority", "D-Range Priority"),
    ("grain_roughness", "Grain Roughness"),
    ("grain_size", "Grain Size"),
    ("color_chrome_effect", "Color Chrome Effect"),
    ("color_chrome_fx_blue", "Color Chrome FX Blue"),
    ("white_balance", "White Balance"),
    ("white_balance_red", "WB Red"),
    ("white_balance_blue", "WB Blue"),
    ("highlight", "Highlight"),
    ("shadow", "Shadow"),
    ("color", "Color"),
    ("sharpness", "Sharpness"),
    ("high_iso_nr", "High ISO NR"),
    ("clarity", "Clarity"),
]

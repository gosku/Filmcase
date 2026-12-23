from __future__ import annotations

import attrs
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F, aggregates
from django.utils import timezone
from src.data import models
from src.services import events
from collections.abc import Iterable, Sequence
from datetime import datetime

from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import normalization as recipe_normalization
from src.domain.recipes import queries as recipe_queries
from src.domain.recipes import sensors as recipe_sensors
from src.domain.recipes import validation as recipe_validation
from src.domain.recipes.cards import operations as card_operations
from src.domain.recipes.cards import queries as card_queries


def _parse_numeric(*, s: str | None) -> Decimal | None:
    """
    Convert a signed numeric string like '+4', '-1.5', '0' to Decimal, or None.

    Decimal is used (not float or int) so that half-step values like -1.5 and
    +0.5 are stored exactly in the DecimalField without rounding.
    """
    if s is None or s == "N/A":
        return None
    return Decimal(s)


def _settings_values_equal(field: str, a: object, b: object) -> bool:
    """
    Compare two FujifilmRecipeData field values for equality.

    Decimal fields may be formatted differently between sources ('+2' from
    recipe_from_db vs '2' from the form), so they are compared as Decimal
    values to avoid false positives in the settings-changing check.
    """
    if field in recipe_queries.DECIMAL_FIELDS:
        try:
            a_dec = Decimal(str(a)) if a is not None else None
            b_dec = Decimal(str(b)) if b is not None else None
            return a_dec == b_dec
        except Exception:  # noqa: BLE001 — fall back to direct comparison on unexpected values
            pass
    return a == b


@attrs.frozen
class VersionLineGroupNotFoundError(Exception):
    """
    Raised when no VERSION_LINE group with the given ID exists.
    """

    group_id: int


@attrs.frozen
class CannotMoveToSameGroupError(Exception):
    """
    Raised when the source and destination version line groups are the same.
    """

    group_id: int


@attrs.frozen
class InvalidVersionLinePositionError(Exception):
    """
    Raised when the requested position falls outside the valid range for the destination group.
    """

    position: int
    max_position: int


@transaction.atomic
def add_recipe_to_version_line(
    *,
    recipe: models.FujifilmRecipe,
    group_id: int | None,
) -> models.RecipeGroupMember:
    """
    Add a newly created recipe to a version line group.

    If *group_id* is None, creates a new VERSION_LINE group and adds the
    recipe as position=1. Otherwise appends the recipe to the given group at
    max(position)+1.

    :raises VersionLineGroupNotFoundError: If no VERSION_LINE group with
        *group_id* exists.
    """
    now = timezone.now()

    if group_id is None:
        group = models.RecipeGroup.new_version_line()
        member = models.RecipeGroupMember.new(
            group=group,
            recipe_id=recipe.pk,
            position=1,
            added_at=now,
        )
    else:
        try:
            group = models.RecipeGroup.objects.get(
                pk=group_id,
                group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
            )
        except models.RecipeGroup.DoesNotExist:
            raise VersionLineGroupNotFoundError(group_id=group_id)

        result = models.RecipeGroupMember.objects.filter(group=group).aggregate(
            max_position=aggregates.Max("position")
        )
        next_position = (result["max_position"] or 0) + 1
        member = models.RecipeGroupMember.new(
            group=group,
            recipe_id=recipe.pk,
            position=next_position,
            added_at=now,
        )

    events.publish_event(
        event_type=events.RECIPE_ADDED_TO_VERSION_LINE,
        recipe_id=recipe.pk,
        group_id=group.pk,
        position=member.position,
    )
    return member


@transaction.atomic
def move_recipe_to_version_line(
    *,
    recipe_id: int,
    destination_group_id: int,
    position: int | None = None,
) -> None:
    """
    Move a recipe from its current VERSION_LINE group to destination_group_id.

    Shifts source positions down after removal, inserts into the destination at
    *position* (default: last), and shifts destination positions up. Deletes
    the source group if it becomes empty.

    :raises RecipeNotInVersionLineError: If recipe_id has no VERSION_LINE membership.
    :raises VersionLineGroupNotFoundError: If destination_group_id doesn't exist.
    :raises CannotMoveToSameGroupError: If source and destination are the same group.
    :raises InvalidVersionLinePositionError: If position is out of valid range.
    """
    try:
        source_member = models.RecipeGroupMember.objects.get(
            recipe_id=recipe_id,
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
        )
    except models.RecipeGroupMember.DoesNotExist:
        raise recipe_queries.RecipeNotInVersionLineError(recipe_id=recipe_id)

    source_group_id = source_member.group_id
    source_position = source_member.position

    if source_group_id == destination_group_id:
        raise CannotMoveToSameGroupError(group_id=source_group_id)

    try:
        destination_group = models.RecipeGroup.objects.get(
            pk=destination_group_id,
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
        )
    except models.RecipeGroup.DoesNotExist:
        raise VersionLineGroupNotFoundError(group_id=destination_group_id)

    destination_count = models.RecipeGroupMember.objects.filter(
        group=destination_group
    ).count()

    target_position = destination_count + 1 if position is None else position
    if target_position < 1 or target_position > destination_count + 1:
        raise InvalidVersionLinePositionError(
            position=target_position,
            max_position=destination_count + 1,
        )

    now = timezone.now()

    # Make room in destination before touching the source member.
    # updated_at must be set explicitly because QuerySet.update() bypasses auto_now.
    models.RecipeGroupMember.objects.filter(
        group=destination_group,
        position__gte=target_position,
    ).update(position=F("position") + 1, updated_at=now)

    # Move the membership row in place — avoids a delete + create cycle.
    source_member.group = destination_group
    source_member.position = target_position
    source_member.save(update_fields=["group", "position"])

    # Compact source positions now that the member is gone from that group.
    models.RecipeGroupMember.objects.filter(
        group_id=source_group_id,
        position__gt=source_position,
    ).update(position=F("position") - 1, updated_at=now)

    if not models.RecipeGroupMember.objects.filter(group_id=source_group_id).exists():
        models.RecipeGroup.objects.filter(pk=source_group_id).delete()

    events.publish_event(
        event_type=events.RECIPE_VERSION_LINE_UPDATED,
        recipe_id=recipe_id,
        source_group_id=source_group_id,
        destination_group_id=destination_group_id,
        position=target_position,
    )


@transaction.atomic
def get_or_create_recipe_from_data(
    *,
    data: recipe_dataclasses.FujifilmRecipeData,
    group_id: int | None = None,
) -> tuple[models.FujifilmRecipe, bool]:
    """
    Create or retrieve a FujifilmRecipe for the given recipe data.

    Returns ``(recipe, created)``. Uniqueness is determined by the recipe
    settings and the sensor set (via ``sensor_signature``); ``data.name`` and
    ``data.description`` are applied via ``defaults`` on the create path and
    are never considered during lookup or written back on the get path.

    When *created* is True, attaches *data.sensors* (via ``set_recipe_sensors``)
    and *data.sources* (via ``set_recipe_sources``) to the new recipe and adds
    it to a version line via ``add_recipe_to_version_line``. Pass *group_id* to
    append the new recipe to an existing version line; omit it to start a new
    one. Sources, like name and description, are write-on-create only.

    This is the single seam for ``FujifilmRecipe.get_or_create`` — shared by
    every caller that has already produced a FujifilmRecipeData (from EXIF,
    from a QR card, or any future source).

    Callers importing a recipe shared from another library want a name that
    survives the get path: they use ``get_or_create_recipe_and_backfill_name``.
    """
    data = recipe_normalization.normalize_recipe_data(data)
    recipe_validation.validate_recipe_data(data)
    # Reject a multi-sensor set before any write, so the create path cannot
    # leave a half-built recipe behind (ADR 025).
    _ensure_at_most_one_sensor(data.sensors)
    signature = recipe_sensors.compute_sensor_signature(data.sensors)
    film_simulation = data.film_simulation
    dynamic_range = data.dynamic_range or ""
    d_range_priority = data.d_range_priority
    grain_roughness = data.grain_roughness
    grain_size = data.grain_size if data.grain_size is not None else "Off"
    color_chrome_effect = data.color_chrome_effect
    color_chrome_fx_blue = data.color_chrome_fx_blue
    white_balance = data.white_balance
    white_balance_red = data.white_balance_red
    white_balance_blue = data.white_balance_blue
    highlight = _parse_numeric(s=data.highlight)
    shadow = _parse_numeric(s=data.shadow)
    color = _parse_numeric(s=data.color)
    sharpness = _parse_numeric(s=data.sharpness)
    high_iso_nr = _parse_numeric(s=data.high_iso_nr)
    clarity = _parse_numeric(s=data.clarity)
    monochromatic_color_warm_cool = _parse_numeric(s=data.monochromatic_color_warm_cool)
    monochromatic_color_magenta_green = _parse_numeric(s=data.monochromatic_color_magenta_green)
    if signature:
        # If a recipe with the same settings exists but was created before sensor
        # tracking was introduced (sensor_signature=''), upgrade it in place rather
        # than creating a duplicate. Recipes with two distinct non-empty signatures
        # (e.g. 'x-trans iv' vs 'x-trans v') remain intentionally separate.
        try:
            recipe = models.FujifilmRecipe.objects.get(
                film_simulation=film_simulation,
                dynamic_range=dynamic_range,
                d_range_priority=d_range_priority,
                grain_roughness=grain_roughness,
                grain_size=grain_size,
                color_chrome_effect=color_chrome_effect,
                color_chrome_fx_blue=color_chrome_fx_blue,
                white_balance=white_balance,
                white_balance_red=white_balance_red,
                white_balance_blue=white_balance_blue,
                highlight=highlight,
                shadow=shadow,
                color=color,
                sharpness=sharpness,
                high_iso_nr=high_iso_nr,
                clarity=clarity,
                monochromatic_color_warm_cool=monochromatic_color_warm_cool,
                monochromatic_color_magenta_green=monochromatic_color_magenta_green,
                sensor_signature="",
            )
            set_recipe_sensors(recipe=recipe, sensor_names=data.sensors)
            events.publish_event(
                event_type=events.RECIPE_DEDUPLICATED,
                recipe_id=recipe.pk,
                film_simulation=recipe.film_simulation,
            )
            return recipe, False
        except models.FujifilmRecipe.DoesNotExist:
            pass
    recipe, created = models.FujifilmRecipe.get_or_create(
        film_simulation=film_simulation,
        dynamic_range=dynamic_range,
        d_range_priority=d_range_priority,
        grain_roughness=grain_roughness,
        grain_size=grain_size,
        color_chrome_effect=color_chrome_effect,
        color_chrome_fx_blue=color_chrome_fx_blue,
        white_balance=white_balance,
        white_balance_red=white_balance_red,
        white_balance_blue=white_balance_blue,
        highlight=highlight,
        shadow=shadow,
        color=color,
        sharpness=sharpness,
        high_iso_nr=high_iso_nr,
        clarity=clarity,
        monochromatic_color_warm_cool=monochromatic_color_warm_cool,
        monochromatic_color_magenta_green=monochromatic_color_magenta_green,
        sensor_signature=signature,
        name=data.name,
        description=data.description,
    )
    if created:
        if data.sensors:
            # The factory already wrote sensor_signature on create; this
            # attaches the M2M side via set_recipe_sensors, which also
            # re-writes the signature (idempotent: same value).
            set_recipe_sensors(recipe=recipe, sensor_names=data.sensors)
        if data.sources:
            # Sources are provenance, attached on create only: a recipe matched
            # on the get path keeps its own sources (like name/description).
            set_recipe_sources(recipe=recipe, sources=data.sources)
        add_recipe_to_version_line(recipe=recipe, group_id=group_id)
        events.publish_event(
            event_type=events.RECIPE_CREATED,
            recipe_id=recipe.pk,
            film_simulation=recipe.film_simulation,
        )
    else:
        events.publish_event(
            event_type=events.RECIPE_DEDUPLICATED,
            recipe_id=recipe.pk,
            film_simulation=recipe.film_simulation,
        )
    return recipe, created


def get_or_create_recipe_and_backfill_name(
    *,
    data: recipe_dataclasses.FujifilmRecipeData,
    group_id: int | None = None,
) -> tuple[models.FujifilmRecipe, recipe_dataclasses.RecipeImportOutcome]:
    """
    Get or create the recipe for *data*, naming it if it has no name.

    For recipes shared from another library, where the settings already match
    an existing recipe but the local copy may predate that recipe being named.

    Backfill only: an existing recipe is written to under exactly one
    condition, that its ``name`` is empty and *data* carries one. A name
    chosen locally is never overwritten, and ``description`` is never touched
    (a QR card does not carry one).

        local ""      + incoming "Kodachrome" -> "Kodachrome"  (backfilled)
        local "My CC" + incoming "Kodachrome" -> "My CC"       (kept)
        local "My CC" + incoming ""           -> "My CC"       (kept)

    Returns the recipe and what the import did to the library, so a caller
    importing a batch can report how many recipes it created versus updated.
    """
    recipe, created = get_or_create_recipe_from_data(data=data, group_id=group_id)
    if created:
        return recipe, recipe_dataclasses.RecipeImportOutcome.CREATED
    if data.name and not recipe.name:
        # No RecipeNameValidationError handling: the name is empty (excluded
        # by the guard) or it came through FujifilmRecipeData, whose validator
        # enforces the same rules set_recipe_name checks.
        set_recipe_name(recipe=recipe, name=data.name)
        return recipe, recipe_dataclasses.RecipeImportOutcome.NAME_BACKFILLED
    return recipe, recipe_dataclasses.RecipeImportOutcome.UNCHANGED


def get_or_create_recipe_from_qr_card_and_backfill_name(
    *, filepath: str,
) -> tuple[models.FujifilmRecipe, recipe_dataclasses.RecipeImportOutcome]:
    """
    Decode the QR on a recipe-card image and return the matching FujifilmRecipe.

    The card names the recipe it matches when that recipe has no name of its
    own — see ``get_or_create_recipe_and_backfill_name``, which also explains
    what the returned outcome means.

    :raises QRCodeNotFoundError: If no QR code can be decoded from *filepath*.
    :raises InvalidQRRecipePayloadError: If the decoded content is not a valid
        QRFujifilmRecipe payload.
    """
    qr_recipe = card_queries.get_qr_recipe_from_image(image_path=filepath)
    recipe_data = card_queries.get_recipe_data_from_qr_recipe(
        qr_recipe=qr_recipe, image_path=filepath,
    )
    return get_or_create_recipe_and_backfill_name(data=recipe_data)


@attrs.frozen
class RecipeNotFoundError(Exception):
    """
    Raised when no recipe with the given ID exists.
    """

    recipe_id: int


@attrs.frozen
class ImageNotFoundError(Exception):
    """
    Raised when no image with the given ID exists.
    """

    image_id: int


@attrs.frozen
class ImageNotAssociatedToRecipeError(Exception):
    """
    Raised when the image is not linked to the recipe.
    """

    recipe_id: int
    image_id: int


def set_cover_image_for_recipe(*, recipe_id: int, image_id: int) -> None:
    """
    Set the cover image of a recipe to the given image.

    Raises:
        RecipeNotFoundError: If no recipe with *recipe_id* exists.
        ImageNotFoundError: If no image with *image_id* exists.
        ImageNotAssociatedToRecipeError: If the image is not linked to the recipe.
    """
    try:
        recipe = models.FujifilmRecipe.objects.get(pk=recipe_id)
    except models.FujifilmRecipe.DoesNotExist:
        raise RecipeNotFoundError(recipe_id)

    try:
        image = models.Image.objects.get(pk=image_id)
    except models.Image.DoesNotExist:
        raise ImageNotFoundError(image_id)

    if image.fujifilm_recipe_id != recipe_id:
        raise ImageNotAssociatedToRecipeError(recipe_id=recipe_id, image_id=image_id)

    recipe.set_cover_image(image_id=image_id)
    events.publish_event(
        event_type=events.RECIPE_COVER_IMAGE_SET,
        recipe_id=recipe_id,
        image_id=image_id,
    )


@attrs.frozen
class RecipeNameValidationError(Exception):
    """
    Raised when a recipe name fails validation (too long or non-ASCII).
    """

    name: str


def set_recipe_name(*, recipe: models.FujifilmRecipe, name: str) -> None:
    """
    Set the name of *recipe* to *name* after validating it.

    Raises:
        RecipeNameValidationError: If the name is empty, longer than
            RECIPE_NAME_MAX_LEN, or contains non-ASCII characters.
    """
    if not name or len(name) > recipe_dataclasses.RECIPE_NAME_MAX_LEN or not name.isascii():
        raise RecipeNameValidationError(name)
    recipe.set_name(name=name)
    events.publish_event(
        event_type=events.RECIPE_NAME_UPDATED,
        name=name,
        recipe_id=recipe.pk,
    )


@attrs.frozen
class UnknownSensorError(Exception):
    """
    Raised when a sensor name doesn't match any seeded :class:`Sensor` row.
    """

    name: str


@attrs.frozen
class MultipleSensorsNotAllowedError(Exception):
    """
    Raised when more than one sensor is assigned to a recipe.

    A recipe carries at most one sensor (ADR 025): a look shared across sensors
    is several recipes, not one, because identical dials behave differently
    across sensor generations.
    """

    sensor_names: tuple[str, ...]


def _ensure_at_most_one_sensor(sensor_names: Iterable[str]) -> None:
    """
    Raise if *sensor_names* names more than one distinct sensor.

    A recipe carries at most one sensor (ADR 025). Repeats of one name collapse
    to that sensor and are allowed; two different names are not.

    :raises MultipleSensorsNotAllowedError: If more than one distinct sensor is
        named.
    """
    distinct = set(sensor_names)
    if len(distinct) > 1:
        raise MultipleSensorsNotAllowedError(sensor_names=tuple(sorted(distinct)))


def set_recipe_sensors(
    *, recipe: models.FujifilmRecipe, sensor_names: Iterable[str]
) -> None:
    """
    Replace *recipe*'s sensor set (zero or one sensor) and refresh its signature.

    Looks up each name in :class:`Sensor`, computes the canonical signature
    from the (deduplicated) set of resolved sensors, and writes both the M2M
    and the ``sensor_signature`` field through their single-purpose mutators.
    The two writes are wrapped in a single ``transaction.atomic`` block here
    in the operation so the recipe's UniqueConstraint never sees an
    intermediate state where the signature and the M2M disagree.

    :raises UnknownSensorError: If any name doesn't correspond to a seeded
        sensor row. The lookup runs before the mutation, so a validation
        failure never leaves the recipe partially mutated.
    :raises MultipleSensorsNotAllowedError: If more than one distinct sensor is
        given. A recipe carries at most one sensor (ADR 025); the check runs
        before the mutation, so it leaves the recipe unchanged.
    """
    sensor_names = tuple(sensor_names)
    sensor_queryset = models.Sensor.objects.filter(name__in=sensor_names)
    resolved_names = set(sensor_queryset.values_list("name", flat=True))
    for name in sensor_names:
        if name not in resolved_names:
            raise UnknownSensorError(name=name)
    _ensure_at_most_one_sensor(sensor_names)
    signature = recipe_sensors.compute_sensor_signature(sensor_names)
    with transaction.atomic(savepoint=False):
        recipe.set_sensor_signature(sensor_signature=signature)
        recipe.set_sensors(sensors=sensor_queryset)
    events.publish_event(
        event_type=events.RECIPE_SENSORS_SET,
        recipe_id=recipe.pk,
        sensor_signature=signature,
    )


def set_recipe_sources(
    *, recipe: models.FujifilmRecipe, sources: Sequence[recipe_dataclasses.RecipeSourceData]
) -> None:
    """
    Replace *recipe*'s published sources with *sources*, in the given order.

    Clears the existing :class:`RecipeSource` rows and recreates them in order,
    so their ascending ids reproduce the sequence on OFR export. The clear and
    the recreate run in one transaction so a reader never sees a recipe with
    half its sources.
    """
    with transaction.atomic(savepoint=False):
        recipe.clear_sources()
        for source in sources:
            models.RecipeSource.new(
                recipe_id=recipe.pk,
                url=source.url,
                attribution=source.attribution,
            )
    events.publish_event(
        event_type=events.RECIPE_SOURCES_SET,
        recipe_id=recipe.pk,
        source_count=len(sources),
    )


@attrs.frozen
class RecipeHasImagesError(Exception):
    """
    Raised when a recipe cannot be deleted because it still has associated Images.
    """

    recipe_id: int
    image_count: int
    name: str


@attrs.frozen
class RecipeCannotBeEditedError(Exception):
    """
    Raised when the settings fields of a recipe cannot be changed because it has associated Images.
    """

    recipe_id: int
    image_count: int
    name: str


@attrs.frozen
class RecipeSettingsConflictError(Exception):
    """
    Raised when updating a recipe would duplicate the settings of an existing recipe.
    """

    recipe_id: int


def update_recipe(*, recipe: models.FujifilmRecipe, data: recipe_dataclasses.FujifilmRecipeData) -> None:
    """
    Update an existing FujifilmRecipe from the given data.

    Normalises *data* before comparing. Identity-defining fields (camera
    settings) are only written when they differ from the current values and
    the recipe has no associated Images. Metadata fields (name, description,
    sensors) are always writable regardless of image association — a user can
    annotate a recipe with additional compatible sensors after it's been used
    to develop photos.

    Sensors still participate in the recipe's UniqueConstraint via
    ``sensor_signature``: changing them to a set that collides with another
    recipe's (settings + signature) tuple raises ``RecipeSettingsConflictError``
    via the integrity-error path below.

    Empty *data.name* / *data.description* are treated as "no change" — the
    recipe's existing values are preserved. Clearing those fields must use a
    dedicated path (not exposed here).

    :raises RecipeCannotBeEditedError: If camera-settings fields changed but
        the recipe has associated Images.
    :raises RecipeSettingsConflictError: If the new (settings, sensor) tuple
        would duplicate an existing recipe.
    """
    data = recipe_normalization.normalize_recipe_data(data)
    # A recipe carries at most one sensor (ADR 025). The edit path writes the
    # sensor set directly, so the check lives here too, before any write.
    _ensure_at_most_one_sensor(data.sensors)
    current_data = recipe_queries.recipe_from_db(recipe=recipe)

    settings_changing = any(
        not _settings_values_equal(field, getattr(data, field), getattr(current_data, field))
        for field in recipe_queries.RECIPE_FIELDS
    )
    sensors_changing = set(data.sensors) != set(current_data.sensors)

    new_name = data.name if data.name else recipe.name
    new_description = data.description if data.description else recipe.description

    if settings_changing:
        recipe_validation.validate_recipe_data(data)
        if not recipe_queries.recipe_is_editable(recipe_id=recipe.pk):
            image_count = models.Image.objects.filter(fujifilm_recipe_id=recipe.pk).count()
            raise RecipeCannotBeEditedError(
                recipe_id=recipe.pk,
                image_count=image_count,
                name=recipe.name,
            )

    # Writes that touch the unique-constrained columns (settings or
    # sensor_signature) are wrapped in a single atomic + IntegrityError
    # handler so a colliding sensor set or settings tuple surfaces as
    # RecipeSettingsConflictError rather than as a bare IntegrityError.
    if settings_changing or sensors_changing:
        signature = recipe_sensors.compute_sensor_signature(data.sensors)
        try:
            with transaction.atomic():
                if settings_changing:
                    recipe.update_settings(
                        film_simulation=data.film_simulation,
                        dynamic_range=data.dynamic_range or "",
                        d_range_priority=data.d_range_priority,
                        grain_roughness=data.grain_roughness,
                        grain_size=data.grain_size if data.grain_size is not None else "Off",
                        color_chrome_effect=data.color_chrome_effect,
                        color_chrome_fx_blue=data.color_chrome_fx_blue,
                        white_balance=data.white_balance,
                        white_balance_red=data.white_balance_red,
                        white_balance_blue=data.white_balance_blue,
                        highlight=_parse_numeric(s=data.highlight),
                        shadow=_parse_numeric(s=data.shadow),
                        color=_parse_numeric(s=data.color),
                        sharpness=_parse_numeric(s=data.sharpness),
                        high_iso_nr=_parse_numeric(s=data.high_iso_nr),
                        clarity=_parse_numeric(s=data.clarity),
                        monochromatic_color_warm_cool=_parse_numeric(s=data.monochromatic_color_warm_cool),
                        monochromatic_color_magenta_green=_parse_numeric(s=data.monochromatic_color_magenta_green),
                        sensor_signature=signature,
                        name=new_name,
                        description=new_description,
                    )
                elif sensors_changing:
                    # Sensors-only change: write the signature directly and
                    # let the metadata-only handlers below cover name and
                    # description.
                    recipe.set_sensor_signature(sensor_signature=signature)
                if sensors_changing:
                    recipe.set_sensors(
                        sensors=models.Sensor.objects.filter(name__in=data.sensors)
                    )
        except IntegrityError:
            raise RecipeSettingsConflictError(recipe_id=recipe.pk)

    if not settings_changing:
        # Metadata-only writes: name and/or description. update_settings
        # already wrote both above when settings changed, so we only handle
        # them here on the no-settings-change path.
        if new_name != recipe.name:
            recipe.set_name(name=new_name)
        if new_description != recipe.description:
            recipe.set_description(description=new_description)

    events.publish_event(
        event_type=events.RECIPE_UPDATED,
        recipe_id=recipe.pk,
        film_simulation=recipe.film_simulation,
    )


def remove_recipe(*, recipe_id: int, remove_recipe_card_file: bool) -> None:
    """
    Delete a FujifilmRecipe and all its associated RecipeCards.

    Removes each RecipeCard explicitly via remove_recipe_card before deleting
    the recipe, then publishes a recipe.removed event. If remove_recipe_card_file
    is True, the JPEG file for each card is also removed from the filesystem.

    :raises RecipeNotFoundError: If no recipe with *recipe_id* exists.
    :raises RecipeHasImagesError: If the recipe has one or more Images associated to it.
    """
    try:
        recipe = models.FujifilmRecipe.objects.get(pk=recipe_id)
    except models.FujifilmRecipe.DoesNotExist:
        raise RecipeNotFoundError(recipe_id=recipe_id)

    image_count = models.Image.objects.filter(fujifilm_recipe_id=recipe_id).count()
    if image_count > 0:
        raise RecipeHasImagesError(recipe_id=recipe_id, image_count=image_count, name=recipe.name)

    for card in models.RecipeCard.objects.filter(recipe_id=recipe_id):
        card_operations.remove_recipe_card(card_id=card.pk, remove_file=remove_recipe_card_file)

    recipe_name = recipe.name
    recipe.delete()

    events.publish_event(
        event_type=events.RECIPE_REMOVED,
        recipe_id=recipe_id,
        recipe_name=recipe_name,
    )


# ----------------------------------------------------------------------------
# Recipe collections
# ----------------------------------------------------------------------------


@attrs.frozen
class CollectionNameTaken(Exception):
    """
    Raised when a collection name collides (case-insensitively) with an existing one.
    """

    name: str


@attrs.frozen
class RecipeNotFound(Exception):
    """
    Raised when a recipe id supplied for a collection does not exist.
    """

    recipe_id: int


def _assert_recipes_exist(recipe_ids: Sequence[int]) -> None:
    existing = set(
        models.FujifilmRecipe.objects
        .filter(pk__in=list(recipe_ids))
        .values_list("pk", flat=True)
    )
    for recipe_id in recipe_ids:
        if recipe_id not in existing:
            raise RecipeNotFound(recipe_id=recipe_id)


def _create_collection_members(
    *, group: models.RecipeGroup, recipe_ids: Sequence[int], now: datetime,
) -> int:
    """
    Create ordered members for *recipe_ids*, skipping repeats. Returns the count.
    """
    seen: set[int] = set()
    position = 0
    for recipe_id in recipe_ids:
        if recipe_id in seen:
            continue
        seen.add(recipe_id)
        models.RecipeGroupMember.new(
            group=group,
            recipe_id=recipe_id,
            position=position,
            added_at=now,
        )
        position += 1
    return position


def create_collection(*, name: str, recipe_ids: Sequence[int]) -> models.RecipeGroup:
    """
    Create a collection named *name* holding *recipe_ids* in the given order.

    :raises RecipeNotFound: If any id in *recipe_ids* is not an existing recipe.
    :raises CollectionNameTaken: If a collection already uses *name*
        (case-insensitively).
    """
    _assert_recipes_exist(recipe_ids)
    now = timezone.now()
    try:
        with transaction.atomic():
            group = models.RecipeGroup.new_collection(name=name)
            recipe_count = _create_collection_members(
                group=group, recipe_ids=recipe_ids, now=now
            )
    except IntegrityError:
        raise CollectionNameTaken(name=name)

    events.publish_event(
        event_type=events.COLLECTION_CREATED,
        collection_id=group.pk,
        recipe_count=recipe_count,
    )
    return group


def update_collection(
    *, collection_id: int, name: str, recipe_ids: Sequence[int],
) -> models.RecipeGroup:
    """
    Rename the collection and replace its membership with *recipe_ids* in order.

    Members are reconciled by rewriting them: recipes no longer listed are
    dropped, new ones are added, and positions follow the given order.

    :raises CollectionNotFound: If no collection with *collection_id* exists.
    :raises RecipeNotFound: If any id in *recipe_ids* is not an existing recipe.
    :raises CollectionNameTaken: If another collection already uses *name*
        (case-insensitively).
    """
    try:
        group = models.RecipeGroup.objects.get(
            pk=collection_id, group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION,
        )
    except models.RecipeGroup.DoesNotExist:
        raise recipe_queries.CollectionNotFound(collection_id=collection_id)

    _assert_recipes_exist(recipe_ids)
    now = timezone.now()
    try:
        with transaction.atomic():
            group.set_name(name=name)
            group.members.all().delete()
            recipe_count = _create_collection_members(
                group=group, recipe_ids=recipe_ids, now=now
            )
    except IntegrityError:
        raise CollectionNameTaken(name=name)

    events.publish_event(
        event_type=events.COLLECTION_UPDATED,
        collection_id=group.pk,
        recipe_count=recipe_count,
    )
    return group


def delete_collection(*, collection_id: int) -> None:
    """
    Delete the collection with *collection_id*, cascading its membership rows.

    The recipes themselves and their images are never touched.

    :raises CollectionNotFound: If no collection with *collection_id* exists.
    """
    try:
        group = models.RecipeGroup.objects.get(
            pk=collection_id, group_type=models.RecipeGroup.GROUP_TYPE_COLLECTION,
        )
    except models.RecipeGroup.DoesNotExist:
        raise recipe_queries.CollectionNotFound(collection_id=collection_id)

    group.delete()
    events.publish_event(
        event_type=events.COLLECTION_DELETED,
        collection_id=collection_id,
    )

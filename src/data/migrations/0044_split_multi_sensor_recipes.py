# One-off split of recipes that carry more than one sensor (ADR 025).
#
# A recipe is deduplicated on its settings plus its sensor_signature, and an
# imported image always computes a single-sensor signature. So a recipe with a
# mixed signature ("x-trans iii,x-trans iv") is unreachable by import, which
# then keeps creating uni-sensor duplicates. This migration splits every such
# recipe into one recipe per sensor and routes each image to the recipe for its
# own camera's sensor.
#
# Self-contained by the house style for data migrations: models are reached
# through apps.get_model and the signature rule is inlined, so a replay
# reproduces the same result regardless of later code (see 0032). It is a no-op
# on a fresh database, which has nothing to split.
from collections.abc import Iterable, Sequence
from typing import Any

from django.db import migrations
from django.utils import timezone

from src.data.camera import constants as camera_constants

_SIGNATURE_SEPARATOR = ","
_VERSION_LINE_GROUP_TYPE = "VERSION_LINE"
# Images whose camera body is not in CAMERA_TO_SENSOR resolve to no sensor; they
# are routed to a sensorless recipe (signature "") rather than discarded.
_NO_SENSOR = ""

# The recipe fields that make up its settings identity: the UniqueConstraint
# without sensor_signature. A clone copies all of these and differs only in its
# signature and single attached sensor.
_IDENTITY_FIELDS = (
    "film_simulation", "dynamic_range", "d_range_priority",
    "grain_roughness", "grain_size", "color_chrome_effect",
    "color_chrome_fx_blue", "white_balance", "white_balance_red",
    "white_balance_blue", "highlight", "shadow", "color",
    "sharpness", "high_iso_nr", "clarity",
    "monochromatic_color_warm_cool", "monochromatic_color_magenta_green",
)


def _signature(sensor_names: Iterable[str]) -> str:
    # Mirrors src.domain.recipes.sensors.compute_sensor_signature, inlined so a
    # replay is stable even if that helper changes.
    return _SIGNATURE_SEPARATOR.join(sorted({name.lower() for name in sensor_names}))


def _get_or_create_clone(
    *, apps: Any, source: Any, sensor_names: Sequence[str]
) -> tuple[Any, bool]:
    # Return the uni-sensor recipe for *sensor_names* (zero or one name): the
    # existing one with these settings and signature if present (the
    # UniqueConstraint guarantees at most one), otherwise a new copy of *source*.
    FujifilmRecipe = apps.get_model("data", "FujifilmRecipe")
    Sensor = apps.get_model("data", "Sensor")
    signature = _signature(sensor_names)
    identity = {field: getattr(source, field) for field in _IDENTITY_FIELDS}
    existing = (
        FujifilmRecipe.objects
        .filter(sensor_signature=signature, **identity)
        .exclude(pk=source.pk)
        .order_by("pk")
        .first()
    )
    if existing is not None:
        return existing, False
    clone = FujifilmRecipe.objects.create(
        name=source.name,
        description=source.description,
        sensor_signature=signature,
        **identity,
    )
    if sensor_names:
        clone.sensors.set(Sensor.objects.filter(name__in=sensor_names))
    return clone, True


def _ensure_version_line(*, apps: Any, recipe: Any, added_at: Any) -> None:
    # Every recipe belongs to a version line (see 0029). Give *recipe* a solo
    # one if it has none. Idempotent.
    RecipeGroup = apps.get_model("data", "RecipeGroup")
    RecipeGroupMember = apps.get_model("data", "RecipeGroupMember")
    if recipe.group_memberships.filter(group_type=_VERSION_LINE_GROUP_TYPE).exists():
        return
    group = RecipeGroup.objects.create(group_type=_VERSION_LINE_GROUP_TYPE, name="")
    RecipeGroupMember.objects.create(
        group=group,
        recipe=recipe,
        group_type=_VERSION_LINE_GROUP_TYPE,
        position=1,
        added_at=added_at,
    )


def _move_memberships(*, source: Any, primary: Any) -> None:
    # Move *source*'s group memberships onto *primary*, respecting the
    # per-group and per-version-line uniqueness constraints. Anything left on
    # *source* cascades away when it is deleted.
    for membership in source.group_memberships.all():
        if primary.group_memberships.filter(group=membership.group).exists():
            continue
        is_version_line = membership.group_type == _VERSION_LINE_GROUP_TYPE
        primary_has_version_line = primary.group_memberships.filter(
            group_type=_VERSION_LINE_GROUP_TYPE
        ).exists()
        if is_version_line and primary_has_version_line:
            continue
        membership.recipe = primary
        membership.save(update_fields=["recipe"])


def _split_recipe(*, apps: Any, recipe: Any, now: Any) -> None:
    Image = apps.get_model("data", "Image")
    RecipeGroup = apps.get_model("data", "RecipeGroup")

    images = list(recipe.images.all())
    sensor_of_image = {
        image.pk: camera_constants.CAMERA_TO_SENSOR.get(image.camera_model, _NO_SENSOR)
        for image in images
    }
    attached = set(recipe.sensors.values_list("name", flat=True))
    present = {sensor for sensor in sensor_of_image.values() if sensor}
    has_sensorless_images = any(sensor == _NO_SENSOR for sensor in sensor_of_image.values())

    # One clone per target sensor: every attached sensor, plus any sensor the
    # images actually carry (so no image is stranded), plus a sensorless bucket
    # when an unknown camera leaves an image with no sensor.
    clones: dict[str, Any] = {}
    created_keys: set[str] = set()
    for key in sorted(attached | present):
        clone, created = _get_or_create_clone(apps=apps, source=recipe, sensor_names=[key])
        clones[key] = clone
        if created:
            created_keys.add(key)
    if has_sensorless_images:
        clone, created = _get_or_create_clone(apps=apps, source=recipe, sensor_names=[])
        clones[_NO_SENSOR] = clone
        if created:
            created_keys.add(_NO_SENSOR)

    if not clones:
        # A mixed signature with no resolvable sensors and no images: nothing to
        # split into, so leave the recipe untouched rather than orphan it.
        return

    # Route every image to the clone for its own sensor.
    images_per_clone: dict[int, list[int]] = {}
    for image in images:
        target = clones.get(sensor_of_image[image.pk]) or clones[_NO_SENSOR]
        images_per_clone.setdefault(target.pk, []).append(image.pk)
    for clone_pk, image_pks in images_per_clone.items():
        Image.objects.filter(pk__in=image_pks).update(fujifilm_recipe_id=clone_pk)

    # The primary clone received the most images (ties broken by sorted key for
    # determinism). It inherits the original's cover, provenance and memberships.
    primary_key = max(sorted(clones), key=lambda key: len(images_per_clone.get(clones[key].pk, [])))
    primary = clones[primary_key]

    # The original's cover image, if it moved to a freshly created clone that has
    # no cover yet, becomes that clone's cover.
    if recipe.cover_image_id is not None:
        cover_key = sensor_of_image.get(recipe.cover_image_id)
        if cover_key is not None:
            cover_clone = clones.get(cover_key) or clones.get(_NO_SENSOR)
            if cover_clone is not None and cover_clone.cover_image_id is None:
                cover_clone.cover_image_id = recipe.cover_image_id
                cover_clone.save(update_fields=["cover_image"])

    # Preserve provenance and group memberships on the primary before the
    # original is deleted (sources, cards and memberships all cascade on delete).
    recipe.sources.update(recipe=primary)
    recipe.cards.update(recipe=primary)
    _move_memberships(source=recipe, primary=primary)

    # Every freshly created clone must end up in a version line.
    for key in created_keys:
        clone = clones[key]
        earliest_image = clone.images.order_by("created_at", "pk").first()
        added_at = earliest_image.created_at if earliest_image is not None else now
        _ensure_version_line(apps=apps, recipe=clone, added_at=added_at)

    leftover_group_ids = list(recipe.group_memberships.values_list("group_id", flat=True))
    recipe.delete()
    # Drop version lines left empty by the deletion (collections are left alone).
    RecipeGroup.objects.filter(
        pk__in=leftover_group_ids,
        group_type=_VERSION_LINE_GROUP_TYPE,
        members__isnull=True,
    ).delete()


def split_multi_sensor_recipes(apps: Any, schema_editor: Any) -> None:
    FujifilmRecipe = apps.get_model("data", "FujifilmRecipe")
    now = timezone.now()
    multi_sensor = [
        recipe
        for recipe in FujifilmRecipe.objects.all()
        if _SIGNATURE_SEPARATOR in recipe.sensor_signature
    ]
    for recipe in multi_sensor:
        _split_recipe(apps=apps, recipe=recipe, now=now)


class Migration(migrations.Migration):

    dependencies = [
        ("data", "0043_recipesource"),
    ]

    operations = [
        # No reverse: the split merges and deletes rows, which cannot be undone
        # by re-running code. Restoring the prior state means restoring a backup.
        migrations.RunPython(split_multi_sensor_recipes, reverse_code=migrations.RunPython.noop),
    ]

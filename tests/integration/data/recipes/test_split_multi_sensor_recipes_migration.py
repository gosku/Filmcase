import importlib

import pytest
from django.apps import apps as django_apps

from src.data import models
from tests.factories import (
    FujifilmRecipeFactory,
    ImageFactory,
    RecipeGroupMemberFactory,
)

# The migration module name starts with a digit, so it is imported by string.
_migration = importlib.import_module(
    "src.data.migrations.0044_split_multi_sensor_recipes"
)


def _run_migration() -> None:
    _migration.split_multi_sensor_recipes(django_apps, None)


def _legacy_multi_sensor_recipe(
    *, sensor_names: list[str], name: str = "Classic Chrome", **settings: object
) -> models.FujifilmRecipe:
    # Build the legacy state the migration fixes: a recipe wired to several
    # sensors with a mixed signature, which the app can no longer produce.
    recipe = FujifilmRecipeFactory(film_simulation="Classic Chrome", name=name, **settings)
    recipe.sensors.set(models.Sensor.objects.filter(name__in=sensor_names))
    recipe.set_sensor_signature(
        sensor_signature=",".join(sorted(n.lower() for n in sensor_names))
    )
    return recipe


@pytest.mark.django_db
class TestSplitMultiSensorRecipes:
    def test_splits_a_multi_sensor_recipe_into_one_recipe_per_sensor(self):
        recipe = _legacy_multi_sensor_recipe(sensor_names=["X-Trans III", "X-Trans IV"])
        ImageFactory(fujifilm_recipe=recipe, camera_model="X-T2")   # X-Trans III
        ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")  # X-Trans IV

        _run_migration()

        assert not models.FujifilmRecipe.objects.filter(pk=recipe.pk).exists()
        signatures = set(
            models.FujifilmRecipe.objects
            .filter(name="Classic Chrome")
            .values_list("sensor_signature", flat=True)
        )
        assert signatures == {"x-trans iii", "x-trans iv"}

    def test_routes_each_image_to_the_recipe_for_its_camera_sensor(self):
        recipe = _legacy_multi_sensor_recipe(sensor_names=["X-Trans III", "X-Trans IV"])
        iii_image = ImageFactory(fujifilm_recipe=recipe, camera_model="X-T2")
        iv_image = ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")

        _run_migration()

        iii_image.refresh_from_db()
        iv_image.refresh_from_db()
        assert iii_image.fujifilm_recipe.sensor_signature == "x-trans iii"
        assert iv_image.fujifilm_recipe.sensor_signature == "x-trans iv"

    def test_creates_a_recipe_for_an_attached_sensor_with_no_images(self):
        # The recipe-276 case: both sensors attached, but every image is X-Trans IV.
        recipe = _legacy_multi_sensor_recipe(sensor_names=["X-Trans III", "X-Trans IV"])
        for _ in range(3):
            ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")

        _run_migration()

        iii = models.FujifilmRecipe.objects.get(
            name="Classic Chrome", sensor_signature="x-trans iii"
        )
        iv = models.FujifilmRecipe.objects.get(
            name="Classic Chrome", sensor_signature="x-trans iv"
        )
        assert iii.images.count() == 0
        assert iv.images.count() == 3

    def test_merges_images_into_an_existing_uni_sensor_recipe(self):
        existing = FujifilmRecipeFactory(
            film_simulation="Classic Chrome", name="Classic Chrome", white_balance_red=5
        )
        existing.sensors.set(models.Sensor.objects.filter(name="X-Trans IV"))
        existing.set_sensor_signature(sensor_signature="x-trans iv")
        # A multi-sensor recipe with identical settings to `existing`.
        recipe = _legacy_multi_sensor_recipe(
            sensor_names=["X-Trans III", "X-Trans IV"], white_balance_red=5
        )
        iv_image = ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")

        _run_migration()

        iv_image.refresh_from_db()
        assert iv_image.fujifilm_recipe_id == existing.pk
        assert models.FujifilmRecipe.objects.filter(
            name="Classic Chrome", sensor_signature="x-trans iv", white_balance_red=5
        ).count() == 1

    def test_routes_an_unknown_camera_image_to_a_sensorless_recipe(self):
        recipe = _legacy_multi_sensor_recipe(sensor_names=["X-Trans III", "X-Trans IV"])
        ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")
        unknown = ImageFactory(fujifilm_recipe=recipe, camera_model="No-Such-Camera")

        _run_migration()

        unknown.refresh_from_db()
        assert unknown.fujifilm_recipe.sensor_signature == ""
        assert unknown.fujifilm_recipe.sensors.count() == 0

    def test_leaves_a_single_sensor_recipe_untouched(self):
        recipe = FujifilmRecipeFactory(name="Astia")
        recipe.sensors.set(models.Sensor.objects.filter(name="X-Trans IV"))
        recipe.set_sensor_signature(sensor_signature="x-trans iv")
        image = ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")

        _run_migration()

        assert models.FujifilmRecipe.objects.filter(pk=recipe.pk).exists()
        image.refresh_from_db()
        assert image.fujifilm_recipe_id == recipe.pk

    def test_is_a_noop_when_no_recipe_has_multiple_sensors(self):
        recipe = FujifilmRecipeFactory(name="Provia")

        _run_migration()

        assert models.FujifilmRecipe.objects.filter(pk=recipe.pk).exists()

    def test_the_cover_image_follows_its_sensor_to_the_clone(self):
        recipe = _legacy_multi_sensor_recipe(sensor_names=["X-Trans III", "X-Trans IV"])
        cover = ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")  # X-Trans IV
        ImageFactory(fujifilm_recipe=recipe, camera_model="X-T2")           # X-Trans III
        recipe.cover_image = cover
        recipe.save(update_fields=["cover_image"])

        _run_migration()

        iv = models.FujifilmRecipe.objects.get(
            name="Classic Chrome", sensor_signature="x-trans iv"
        )
        assert iv.cover_image_id == cover.pk

    def test_every_resulting_recipe_belongs_to_a_version_line(self):
        recipe = _legacy_multi_sensor_recipe(sensor_names=["X-Trans III", "X-Trans IV"])
        RecipeGroupMemberFactory(recipe=recipe)
        ImageFactory(fujifilm_recipe=recipe, camera_model="X-T2")
        ImageFactory(fujifilm_recipe=recipe, camera_model="X-S10")

        _run_migration()

        clones = models.FujifilmRecipe.objects.filter(name="Classic Chrome")
        assert clones.count() == 2
        for clone in clones:
            version_lines = clone.group_memberships.filter(
                group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE
            )
            assert version_lines.count() == 1

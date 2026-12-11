import pytest

from src.data import models
from src.domain.recipes.filter_queries import SENSOR_NONE_VALUE
from src.domain.recipes.operations import set_recipe_sensors
from src.domain.recipes.queries import RecipeData, RecipeDetailContext, get_recipe_detail, get_recipe_gallery_data, get_recipe_sidebar_filter_options
from src.domain.recipes.constants import MONOCHROMATIC_FILM_SIMULATIONS
from tests.factories import (
    FujifilmRecipeFactory,
    ImageFactory,
    RecipeCollectionFactory,
    RecipeCollectionMemberFactory,
)


@pytest.mark.django_db
class TestGetRecipeDetail:
    def test_returns_recipe_detail_context(self):
        recipe = FujifilmRecipeFactory()

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert isinstance(result, RecipeDetailContext)

    def test_returns_recipe_data_for_existing_recipe(self):
        recipe = FujifilmRecipeFactory(name="Velvet Dream", film_simulation="Velvia")

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert isinstance(result.recipe, RecipeData)
        assert result.recipe.id == recipe.pk
        assert result.recipe.name == "Velvet Dream"
        assert result.recipe.film_simulation == "Velvia"

    def test_raises_does_not_exist_for_missing_recipe(self):
        with pytest.raises(models.FujifilmRecipe.DoesNotExist):
            get_recipe_detail(recipe_id=99999)

    def test_image_count_is_zero_when_no_images(self):
        recipe = FujifilmRecipeFactory()

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.image_count == 0

    def test_image_count_reflects_associated_images(self):
        recipe = FujifilmRecipeFactory()
        ImageFactory.create_batch(3, fujifilm_recipe=recipe)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.image_count == 3

    def test_image_count_excludes_images_from_other_recipes(self):
        recipe_a = FujifilmRecipeFactory()
        recipe_b = FujifilmRecipeFactory()
        ImageFactory(fujifilm_recipe=recipe_a)
        ImageFactory.create_batch(2, fujifilm_recipe=recipe_b)

        result = get_recipe_detail(recipe_id=recipe_a.pk)

        assert result.recipe.image_count == 1

    def test_cover_image_id_is_none_when_no_images(self):
        recipe = FujifilmRecipeFactory()

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.cover_image_id is None

    def test_cover_image_id_is_set_when_images_exist(self):
        recipe = FujifilmRecipeFactory()
        image = ImageFactory(fujifilm_recipe=recipe)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.cover_image_id == image.pk

    def test_cover_image_id_uses_explicit_cover_when_set(self):
        recipe = FujifilmRecipeFactory()
        cover = ImageFactory(fujifilm_recipe=recipe, rating=0)
        _popular = ImageFactory(fujifilm_recipe=recipe, rating=5)
        recipe.set_cover_image(image_id=cover.pk)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.cover_image_id == cover.pk

    def test_cover_image_id_falls_back_to_subquery_when_no_explicit_cover(self):
        recipe = FujifilmRecipeFactory()
        _low_rated = ImageFactory(fujifilm_recipe=recipe, rating=1)
        high_rated = ImageFactory(fujifilm_recipe=recipe, rating=5)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.cover_image_id == high_rated.pk

    def test_is_monochromatic_is_true_for_monochromatic_film_simulation(self):
        mono_sim = next(iter(MONOCHROMATIC_FILM_SIMULATIONS))
        recipe = FujifilmRecipeFactory(film_simulation=mono_sim)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.is_monochromatic is True

    def test_is_monochromatic_is_false_for_colour_film_simulation(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.is_monochromatic is False

    def test_all_recipe_settings_are_returned(self):
        recipe = FujifilmRecipeFactory(
            dynamic_range="DR200",
            grain_roughness="Strong",
            grain_size="Large",
            color_chrome_effect="Strong",
            white_balance="Daylight",
        )

        result = get_recipe_detail(recipe_id=recipe.pk)
        r = result.recipe

        assert r.dynamic_range == "DR200"
        assert r.grain_roughness == "Strong"
        assert r.grain_size == "Large"
        assert r.color_chrome_effect == "Strong"
        assert r.white_balance == "Daylight"

    def test_description_is_returned(self):
        recipe = FujifilmRecipeFactory(description="A warm, faded portrait look.")

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.description == "A warm, faded portrait look."

    def test_description_is_empty_string_when_blank(self):
        recipe = FujifilmRecipeFactory(description="")

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.description == ""

    def test_collections_is_empty_when_recipe_in_no_collection(self):
        recipe = FujifilmRecipeFactory()

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.collections == ()

    def test_collections_lists_collections_containing_the_recipe(self):
        recipe = FujifilmRecipeFactory()
        group = RecipeCollectionFactory(name="Autumn")
        RecipeCollectionMemberFactory(group=group, recipe=recipe)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert [c.name for c in result.collections] == ["Autumn"]
        assert result.collections[0].id == group.pk

    def test_settings_editable_true_when_recipe_has_no_images(self):
        recipe = FujifilmRecipeFactory()

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.settings_editable is True

    def test_settings_editable_false_when_recipe_has_images(self):
        recipe = FujifilmRecipeFactory()
        ImageFactory(fujifilm_recipe=recipe)

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.settings_editable is False


@pytest.mark.django_db
class TestGetRecipeDetailCameraSection:
    """``sensors`` and ``bodies`` populate the new Camera section."""

    def test_recipe_without_sensors_returns_empty_camera_tuples(self):
        recipe = FujifilmRecipeFactory()

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.sensors == ()
        assert result.recipe.bodies == ()

    def test_sensors_are_returned_sorted_alphabetically(self):
        recipe = FujifilmRecipeFactory()
        recipe.set_sensors(
            sensors=models.Sensor.objects.filter(
                name__in=["X-Trans V", "X-Trans IV", "GFX"]
            )
        )

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert result.recipe.sensors == ("GFX", "X-Trans IV", "X-Trans V")

    def test_bodies_are_derived_from_attached_sensors(self):
        recipe = FujifilmRecipeFactory()
        recipe.set_sensors(sensors=models.Sensor.objects.filter(name="X-Trans IV"))

        result = get_recipe_detail(recipe_id=recipe.pk)

        # Spot-check: at least one X-Trans IV body, no X-Trans V bodies.
        assert "X-T4" in result.recipe.bodies
        assert "X-T5" not in result.recipe.bodies

    def test_bodies_union_across_multiple_sensors(self):
        recipe = FujifilmRecipeFactory()
        recipe.set_sensors(
            sensors=models.Sensor.objects.filter(name__in=["X-Trans IV", "GFX"])
        )

        result = get_recipe_detail(recipe_id=recipe.pk)

        assert "X-T4" in result.recipe.bodies      # X-Trans IV body
        assert "GFX100S" in result.recipe.bodies   # GFX body


@pytest.mark.django_db
class TestGetRecipeGalleryDataCoverImage:
    def _get_cover_id(self, recipe):
        result = get_recipe_gallery_data(
            active_filters={},
            page_number=1,
            page_size=50,
        )
        return next(r.cover_image_id for r in result.page_obj.items if r.id == recipe.pk)

    def test_cover_image_id_is_none_when_no_images(self):
        recipe = FujifilmRecipeFactory()
        assert self._get_cover_id(recipe) is None

    def test_cover_image_id_falls_back_to_subquery_when_no_explicit_cover(self):
        recipe = FujifilmRecipeFactory()
        _low_rated = ImageFactory(fujifilm_recipe=recipe, rating=1)
        high_rated = ImageFactory(fujifilm_recipe=recipe, rating=5)

        assert self._get_cover_id(recipe) == high_rated.pk

    def test_cover_image_id_uses_explicit_cover_when_set(self):
        recipe = FujifilmRecipeFactory()
        cover = ImageFactory(fujifilm_recipe=recipe, rating=0)
        _popular = ImageFactory(fujifilm_recipe=recipe, rating=5)
        recipe.set_cover_image(image_id=cover.pk)

        assert self._get_cover_id(recipe) == cover.pk


@pytest.mark.django_db
class TestGetRecipeSidebarFilterOptionsSensors:
    def test_not_assigned_appears_for_sensorless_recipes(self):
        FujifilmRecipeFactory()

        result = get_recipe_sidebar_filter_options(active_filters={})

        sensor_values = {o["value"] for o in result["sensors"]["options"]}
        assert SENSOR_NONE_VALUE in sensor_values

    def test_named_sensor_count_matches_recipes_with_that_sensor(self):
        recipe_a = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_a, sensor_names=("X-Trans IV",))
        recipe_b = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_b, sensor_names=("X-Trans IV",))
        FujifilmRecipeFactory()  # no sensor

        result = get_recipe_sidebar_filter_options(active_filters={})

        sensor_opts = {o["value"]: o for o in result["sensors"]["options"]}
        assert sensor_opts["X-Trans IV"]["count"] == 2
        assert sensor_opts[SENSOR_NONE_VALUE]["count"] == 1

    def test_active_sensor_filter_narrows_other_field_counts(self):
        recipe_provia = FujifilmRecipeFactory(film_simulation="Provia")
        recipe_velvia = FujifilmRecipeFactory(film_simulation="Velvia")
        set_recipe_sensors(recipe=recipe_provia, sensor_names=("X-Trans IV",))

        result = get_recipe_sidebar_filter_options(active_filters={"sensors": ["X-Trans IV"]})

        film_available = {o["value"] for o in result["film_simulation"]["options"] if o["available"]}
        assert "Provia" in film_available
        assert "Velvia" not in film_available

    def test_not_assigned_sorted_last_among_available_sensor_options(self):
        recipe_a = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_a, sensor_names=("X-Trans IV",))
        FujifilmRecipeFactory()  # no sensor

        result = get_recipe_sidebar_filter_options(active_filters={})

        values = [o["value"] for o in result["sensors"]["options"] if o["available"]]
        assert values[-1] == SENSOR_NONE_VALUE


@pytest.mark.django_db
class TestGetRecipeGalleryDataSensorFilter:
    def test_sensor_filter_none_returns_only_sensorless_recipes(self):
        recipe_with_sensor = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_with_sensor, sensor_names=("X-Trans IV",))
        recipe_without = FujifilmRecipeFactory()

        result = get_recipe_gallery_data(
            active_filters={"sensors": [SENSOR_NONE_VALUE]},
            page_number=1,
            page_size=50,
        )

        returned_ids = {r.id for r in result.page_obj.items}
        assert recipe_without.pk in returned_ids
        assert recipe_with_sensor.pk not in returned_ids

    def test_sensor_filter_named_returns_only_matching_recipes(self):
        recipe_xt4 = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_xt4, sensor_names=("X-Trans IV",))
        recipe_gfx = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_gfx, sensor_names=("GFX",))
        recipe_none = FujifilmRecipeFactory()

        result = get_recipe_gallery_data(
            active_filters={"sensors": ["X-Trans IV"]},
            page_number=1,
            page_size=50,
        )

        returned_ids = {r.id for r in result.page_obj.items}
        assert recipe_xt4.pk in returned_ids
        assert recipe_gfx.pk not in returned_ids
        assert recipe_none.pk not in returned_ids

    def test_sensor_filter_combined_named_and_none(self):
        recipe_xt4 = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_xt4, sensor_names=("X-Trans IV",))
        recipe_gfx = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe_gfx, sensor_names=("GFX",))
        recipe_none = FujifilmRecipeFactory()

        result = get_recipe_gallery_data(
            active_filters={"sensors": ["X-Trans IV", SENSOR_NONE_VALUE]},
            page_number=1,
            page_size=50,
        )

        returned_ids = {r.id for r in result.page_obj.items}
        assert recipe_xt4.pk in returned_ids
        assert recipe_none.pk in returned_ids
        assert recipe_gfx.pk not in returned_ids

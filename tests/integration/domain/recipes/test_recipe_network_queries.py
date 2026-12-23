import pytest

from src.domain.recipes.filter_queries import SENSOR_NONE_VALUE
from src.domain.recipes.operations import set_recipe_sensors
from src.domain.recipes.queries import (
    get_all_sensor_names,
    get_default_recipe_for_film_simulation,
    get_distinct_film_simulations,
    get_film_simulations_with_multiple_recipes,
    get_image_counts_for_film_simulation,
    get_recipes_by_film_simulation,
    sensorless_recipes_exist,
)
from tests.factories import FujifilmRecipeFactory, ImageFactory


@pytest.mark.django_db
class TestGetDefaultRecipeForFilmSimulation:
    def test_returns_none_when_no_recipes_exist(self):
        result = get_default_recipe_for_film_simulation(film_simulation="Provia")
        assert result is None

    def test_returns_the_only_recipe_when_one_exists(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        result = get_default_recipe_for_film_simulation(film_simulation="Provia")
        assert result.pk == recipe.pk

    def test_returns_recipe_with_most_images(self):
        low = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        high = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        ImageFactory.create_batch(1, fujifilm_recipe=low)
        ImageFactory.create_batch(5, fujifilm_recipe=high)

        result = get_default_recipe_for_film_simulation(film_simulation="Provia")

        assert result.pk == high.pk

    def test_breaks_tie_by_lowest_pk(self):
        r1 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        r2 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        # Both have zero images — r1 has lower pk so should win
        assert r1.pk < r2.pk

        result = get_default_recipe_for_film_simulation(film_simulation="Provia")

        assert result.pk == r1.pk

    def test_ignores_recipes_from_other_film_sims(self):
        FujifilmRecipeFactory(film_simulation="Velvia")
        provia = FujifilmRecipeFactory(film_simulation="Provia")

        result = get_default_recipe_for_film_simulation(film_simulation="Provia")

        assert result.pk == provia.pk

    def test_empty_sensor_values_consider_recipes_of_every_sensor(self):
        iii = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))
        iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(5, fujifilm_recipe=iv)

        result = get_default_recipe_for_film_simulation(film_simulation="Provia")

        assert result.pk == iv.pk

    def test_sensor_values_pick_the_default_within_the_selection(self):
        # The bug this fixes: X-Trans IV is busier, but a filter on X-Trans III
        # must centre the X-Trans III recipe, not the hidden X-Trans IV one.
        iii = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))
        iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(5, fujifilm_recipe=iv)

        result = get_default_recipe_for_film_simulation(
            film_simulation="Provia", sensor_values=["X-Trans III"],
        )

        assert result.pk == iii.pk

    def test_reports_the_true_image_count_under_a_sensor_filter(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=recipe, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(3, fujifilm_recipe=recipe)

        result = get_default_recipe_for_film_simulation(
            film_simulation="Provia", sensor_values=["X-Trans III", "X-Trans IV"],
        )

        assert result.pk == recipe.pk
        assert result.image_count == 3

    def test_returns_none_when_no_recipe_matches_the_sensor(self):
        iv = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))

        result = get_default_recipe_for_film_simulation(
            film_simulation="Provia", sensor_values=["X-Trans III"],
        )

        assert result is None


@pytest.mark.django_db
class TestGetRecipesByFilmSimulation:
    def test_returns_recipes_matching_film_simulation(self):
        provia = FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Velvia")

        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert [r.pk for r in result] == [provia.pk]

    def test_returns_multiple_matching_recipes(self):
        p1 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        p2 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert {r.pk for r in result} == {p1.pk, p2.pk}

    def test_returns_empty_list_when_no_match(self):
        FujifilmRecipeFactory(film_simulation="Velvia")

        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert result == []

    def test_returns_empty_list_when_no_recipes_exist(self):
        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert result == []

    def test_does_not_return_recipes_with_different_film_simulation(self):
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Classic Chrome")

        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert result == []

    def test_returns_plain_list(self):
        FujifilmRecipeFactory(film_simulation="Provia")

        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert isinstance(result, list)

    def test_empty_sensor_values_keeps_recipes_of_every_sensor(self):
        with_iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=with_iv, sensor_names=("X-Trans IV",))
        without = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = get_recipes_by_film_simulation(film_simulation="Provia")

        assert {r.pk for r in result} == {with_iv.pk, without.pk}

    def test_sensor_values_restrict_to_the_selected_sensor(self):
        with_iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=with_iv, sensor_names=("X-Trans IV",))
        with_iii = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        set_recipe_sensors(recipe=with_iii, sensor_names=("X-Trans III",))

        result = get_recipes_by_film_simulation(
            film_simulation="Provia", sensor_values=["X-Trans IV"],
        )

        assert {r.pk for r in result} == {with_iv.pk}

    def test_none_sentinel_keeps_only_sensorless_recipes(self):
        with_iv = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        set_recipe_sensors(recipe=with_iv, sensor_names=("X-Trans IV",))
        without = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = get_recipes_by_film_simulation(
            film_simulation="Provia", sensor_values=[SENSOR_NONE_VALUE],
        )

        assert {r.pk for r in result} == {without.pk}


@pytest.mark.django_db
class TestGetDistinctFilmSimulations:
    def test_returns_all_distinct_values(self):
        FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = get_distinct_film_simulations()

        assert result == ["Provia", "Velvia"]

    def test_returns_empty_list_when_no_recipes_exist(self):
        result = get_distinct_film_simulations()

        assert result == []

    def test_result_is_sorted_alphabetically(self):
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="ACROS")
        FujifilmRecipeFactory(film_simulation="Provia")

        result = get_distinct_film_simulations()

        assert result == sorted(result)

    def test_returns_plain_list(self):
        FujifilmRecipeFactory(film_simulation="Provia")

        result = get_distinct_film_simulations()

        assert isinstance(result, list)


@pytest.mark.django_db
class TestGetFilmSimulationsWithMultipleRecipes:
    def test_excludes_film_simulations_with_only_one_recipe(self):
        FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Velvia", grain_roughness="Strong")

        result = get_film_simulations_with_multiple_recipes()

        assert result == ["Velvia"]

    def test_excludes_film_simulations_with_zero_recipes(self):
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Velvia", grain_roughness="Strong")

        result = get_film_simulations_with_multiple_recipes()

        assert "Provia" not in result

    def test_returns_empty_list_when_no_recipes_exist(self):
        result = get_film_simulations_with_multiple_recipes()

        assert result == []

    def test_result_is_sorted_alphabetically(self):
        FujifilmRecipeFactory(film_simulation="Velvia")
        FujifilmRecipeFactory(film_simulation="Velvia", grain_roughness="Strong")
        FujifilmRecipeFactory(film_simulation="ACROS")
        FujifilmRecipeFactory(film_simulation="ACROS", grain_roughness="Strong")

        result = get_film_simulations_with_multiple_recipes()

        assert result == sorted(result)

    def test_returns_plain_list(self):
        FujifilmRecipeFactory(film_simulation="Provia")
        FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")

        result = get_film_simulations_with_multiple_recipes()

        assert isinstance(result, list)

    def test_sensor_values_list_film_sims_present_in_the_selection(self):
        prov = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=prov, sensor_names=("X-Trans III",))
        velv = FujifilmRecipeFactory(film_simulation="Velvia")
        set_recipe_sensors(recipe=velv, sensor_names=("X-Trans IV",))

        result = get_film_simulations_with_multiple_recipes(sensor_values=["X-Trans III"])

        assert result == ["Provia"]

    def test_sensor_values_keep_a_film_sim_with_a_single_matching_recipe(self):
        # Under an explicit filter even a one-node graph is worth offering, so
        # the ">1 recipe" rule does not apply to the sensor-filtered list.
        prov = FujifilmRecipeFactory(film_simulation="Provia")
        set_recipe_sensors(recipe=prov, sensor_names=("X-Trans III",))

        result = get_film_simulations_with_multiple_recipes(sensor_values=["X-Trans III"])

        assert result == ["Provia"]

    def test_none_sentinel_lists_film_sims_of_sensorless_recipes(self):
        FujifilmRecipeFactory(film_simulation="Provia")  # no sensors
        velv = FujifilmRecipeFactory(film_simulation="Velvia")
        set_recipe_sensors(recipe=velv, sensor_names=("X-Trans IV",))

        result = get_film_simulations_with_multiple_recipes(sensor_values=[SENSOR_NONE_VALUE])

        assert result == ["Provia"]


@pytest.mark.django_db
class TestGetImageCountsForFilmSimulation:
    def test_returns_image_count_for_matching_recipe(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        ImageFactory.create_batch(3, fujifilm_recipe=recipe)

        result = get_image_counts_for_film_simulation(film_simulation="Provia")

        assert result[recipe.pk] == 3

    def test_excludes_images_belonging_to_different_film_sim(self):
        provia = FujifilmRecipeFactory(film_simulation="Provia")
        velvia = FujifilmRecipeFactory(film_simulation="Velvia")
        ImageFactory(fujifilm_recipe=provia)
        ImageFactory(fujifilm_recipe=velvia)

        result = get_image_counts_for_film_simulation(film_simulation="Provia")

        assert provia.pk in result
        assert velvia.pk not in result

    def test_returns_empty_dict_when_no_images(self):
        FujifilmRecipeFactory(film_simulation="Provia")

        result = get_image_counts_for_film_simulation(film_simulation="Provia")

        assert result == {}

    def test_returns_empty_dict_when_film_sim_has_no_recipes(self):
        result = get_image_counts_for_film_simulation(film_simulation="Provia")

        assert result == {}

    def test_counts_multiple_recipes_independently(self):
        r1 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Off")
        r2 = FujifilmRecipeFactory(film_simulation="Provia", grain_roughness="Strong")
        ImageFactory.create_batch(2, fujifilm_recipe=r1)
        ImageFactory.create_batch(5, fujifilm_recipe=r2)

        result = get_image_counts_for_film_simulation(film_simulation="Provia")

        assert result[r1.pk] == 2
        assert result[r2.pk] == 5

    def test_returns_plain_dict(self):
        recipe = FujifilmRecipeFactory(film_simulation="Provia")
        ImageFactory(fujifilm_recipe=recipe)

        result = get_image_counts_for_film_simulation(film_simulation="Provia")

        assert isinstance(result, dict)


@pytest.mark.django_db
class TestGetAllSensorNames:
    def test_returns_only_sensors_attached_to_a_recipe(self):
        recipe = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe, sensor_names=("X-Trans IV",))

        result = get_all_sensor_names()

        assert result == ("X-Trans IV",)

    def test_excludes_seeded_sensors_that_no_recipe_uses(self):
        recipe = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe, sensor_names=("X-Trans IV",))

        result = get_all_sensor_names()

        assert "X-Trans III" not in result

    def test_returns_empty_when_no_recipe_has_sensors(self):
        FujifilmRecipeFactory()

        result = get_all_sensor_names()

        assert result == ()

    def test_lists_each_in_use_sensor_once(self):
        r1 = FujifilmRecipeFactory(grain_roughness="Off")
        set_recipe_sensors(recipe=r1, sensor_names=("X-Trans IV",))
        r2 = FujifilmRecipeFactory(grain_roughness="Strong")
        set_recipe_sensors(recipe=r2, sensor_names=("X-Trans III",))
        r3 = FujifilmRecipeFactory(grain_roughness="Weak")
        set_recipe_sensors(recipe=r3, sensor_names=("X-Trans IV",))

        result = get_all_sensor_names()

        assert result == ("X-Trans III", "X-Trans IV")

    def test_returns_names_sorted(self):
        iv = FujifilmRecipeFactory(grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        iii = FujifilmRecipeFactory(grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        result = get_all_sensor_names()

        assert list(result) == sorted(result)

    def test_returns_a_tuple(self):
        result = get_all_sensor_names()

        assert isinstance(result, tuple)


@pytest.mark.django_db
class TestSensorlessRecipesExist:
    def test_true_when_a_recipe_has_no_sensor(self):
        FujifilmRecipeFactory()

        assert sensorless_recipes_exist() is True

    def test_false_when_every_recipe_has_a_sensor(self):
        recipe = FujifilmRecipeFactory()
        set_recipe_sensors(recipe=recipe, sensor_names=("X-Trans IV",))

        assert sensorless_recipes_exist() is False

    def test_false_when_no_recipes_exist(self):
        assert sensorless_recipes_exist() is False

    def test_true_when_only_some_recipes_lack_a_sensor(self):
        with_sensor = FujifilmRecipeFactory(grain_roughness="Off")
        set_recipe_sensors(recipe=with_sensor, sensor_names=("X-Trans IV",))
        FujifilmRecipeFactory(grain_roughness="Strong")

        assert sensorless_recipes_exist() is True

import pytest
from bs4 import BeautifulSoup

from src.data.models import Sensor
from src.domain.recipes.filter_queries import SENSOR_NONE_LABEL, SENSOR_NONE_VALUE
from src.domain.recipes.operations import set_recipe_sensors
from tests.factories import FujifilmRecipeFactory, ImageFactory

_DEFAULT_SIM = "Provia"


def _recipe(**kwargs):
    defaults = {
        "film_simulation": _DEFAULT_SIM,
        "white_balance_red": 0,
        "white_balance_blue": 0,
    }
    defaults.update(kwargs)
    return FujifilmRecipeFactory(**defaults)


def _soup(response):
    return BeautifulSoup(response.content, "html.parser")


def _sensor_checkbox_values(response):
    inputs = _soup(response).select(".graph-sensor-filter__input")
    return [el.get("value") for el in inputs]


def _checked_sensor_values(response):
    inputs = _soup(response).select(".graph-sensor-filter__input")
    return [el.get("value") for el in inputs if el.has_attr("checked")]


def _row_ids(response):
    rows = _soup(response).find_all(class_="graph-recipe-list__row")
    return {row.get("data-recipe-id") for row in rows}


@pytest.mark.django_db
class TestGraphSensorFilterControl:
    def test_network_sidebar_shows_a_checkbox_per_sensor_in_use(self, client):
        iv = _recipe(grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        iii = _recipe(grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        response = client.get("/recipes/graph/", {"film_sim": _DEFAULT_SIM})

        values = _sensor_checkbox_values(response)
        assert "X-Trans IV" in values
        assert "X-Trans III" in values

    def test_network_sidebar_omits_sensors_no_recipe_uses(self, client):
        iv = _recipe()
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))

        response = client.get("/recipes/graph/", {"film_sim": _DEFAULT_SIM})

        values = _sensor_checkbox_values(response)
        unused = Sensor.objects.exclude(name="X-Trans IV").first()
        assert unused is not None
        assert unused.name not in values

    def test_not_assigned_option_shows_when_a_recipe_has_no_sensor(self, client):
        _recipe()  # no sensor assigned

        response = client.get("/recipes/graph/", {"film_sim": _DEFAULT_SIM})

        soup = _soup(response)
        assert SENSOR_NONE_VALUE in _sensor_checkbox_values(response)
        assert SENSOR_NONE_LABEL in soup.get_text()

    def test_not_assigned_option_is_omitted_when_every_recipe_has_a_sensor(self, client):
        iv = _recipe(grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        iii = _recipe(grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        response = client.get("/recipes/graph/", {"film_sim": _DEFAULT_SIM})

        assert SENSOR_NONE_VALUE not in _sensor_checkbox_values(response)

    def test_not_assigned_option_shows_when_selected_even_without_sensorless_recipes(self, client):
        iv = _recipe()
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))

        response = client.get(
            "/recipes/graph/", {"film_sim": _DEFAULT_SIM, "sensors": SENSOR_NONE_VALUE},
        )

        assert _checked_sensor_values(response) == [SENSOR_NONE_VALUE]

    def test_selected_sensor_checkbox_is_checked(self, client):
        _recipe()

        response = client.get(
            "/recipes/graph/", {"film_sim": _DEFAULT_SIM, "sensors": "X-Trans IV"},
        )

        assert _checked_sensor_values(response) == ["X-Trans IV"]

    def test_no_selection_checks_nothing(self, client):
        _recipe()

        response = client.get("/recipes/graph/", {"film_sim": _DEFAULT_SIM})

        assert _checked_sensor_values(response) == []


@pytest.mark.django_db
class TestNetworkGraphSensorFiltering:
    def test_filters_rows_to_the_selected_sensor(self, client):
        # The X-Trans IV recipe has more images, so it is the root and is kept.
        iv = _recipe(grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(3, fujifilm_recipe=iv)
        iii = _recipe(grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        response = client.get(
            "/recipes/graph/", {"film_sim": _DEFAULT_SIM, "sensors": "X-Trans IV"},
        )

        assert _row_ids(response) == {str(iv.pk)}

    def test_no_filter_shows_every_recipe(self, client):
        iv = _recipe(grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        iii = _recipe(grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        response = client.get("/recipes/graph/", {"film_sim": _DEFAULT_SIM})

        assert _row_ids(response) == {str(iv.pk), str(iii.pk)}


@pytest.mark.django_db
class TestNetworkGraphFilmSimulationSelection:
    def test_sensor_filter_centers_a_recipe_matching_the_selection(self, client):
        # Bug: selecting only X-Trans III for Provia used to centre the busier
        # X-Trans IV recipe, which the filter excludes.
        iv = _recipe(grain_roughness="Off")
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        ImageFactory.create_batch(5, fujifilm_recipe=iv)
        iii = _recipe(grain_roughness="Strong")
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        response = client.get(
            "/recipes/graph/", {"film_sim": _DEFAULT_SIM, "sensors": "X-Trans III"},
        )

        assert response.context["root_id"] == iii.pk

    def test_sensor_filter_lists_only_film_sims_present_in_the_selection(self, client):
        prov = _recipe(film_simulation="Provia")
        set_recipe_sensors(recipe=prov, sensor_names=("X-Trans III",))
        velv = _recipe(film_simulation="Velvia")
        set_recipe_sensors(recipe=velv, sensor_names=("X-Trans IV",))

        response = client.get(
            "/recipes/graph/", {"film_sim": "Provia", "sensors": "X-Trans III"},
        )

        sims = list(response.context["film_simulations"])
        assert "Provia" in sims
        assert "Velvia" not in sims

    def test_json_reload_returns_the_filtered_film_sims(self, client):
        prov = _recipe(film_simulation="Provia")
        set_recipe_sensors(recipe=prov, sensor_names=("X-Trans III",))
        velv = _recipe(film_simulation="Velvia")
        set_recipe_sensors(recipe=velv, sensor_names=("X-Trans IV",))

        response = client.get(
            "/recipes/graph/",
            {"film_sim": "Provia", "sensors": "X-Trans III"},
            headers={"Accept": "application/json"},
        )

        data = response.json()
        assert data["film_simulations"] == ["Provia"]
        assert data["active_film_simulation"] == "Provia"


@pytest.mark.django_db
class TestNeighbourhoodGraphSensorFiltering:
    def test_filters_neighbours_to_the_selected_sensor(self, client):
        root = _recipe()
        set_recipe_sensors(recipe=root, sensor_names=("X-Trans IV",))
        iv = _recipe(white_balance_red=1)
        set_recipe_sensors(recipe=iv, sensor_names=("X-Trans IV",))
        iii = _recipe(white_balance_red=2)
        set_recipe_sensors(recipe=iii, sensor_names=("X-Trans III",))

        response = client.get(
            f"/recipes/graph/{root.pk}/", {"min_similarity": 0, "sensors": "X-Trans IV"},
        )

        ids = _row_ids(response)
        assert str(iv.pk) in ids
        assert str(iii.pk) not in ids

    def test_keeps_the_root_even_when_it_lacks_the_sensor(self, client):
        root = _recipe()
        set_recipe_sensors(recipe=root, sensor_names=("X-Trans III",))

        response = client.get(
            f"/recipes/graph/{root.pk}/", {"min_similarity": 0, "sensors": "X-Trans IV"},
        )

        assert str(root.pk) in _row_ids(response)

    def test_json_reload_returns_the_sensor_control(self, client):
        root = _recipe()

        response = client.get(
            f"/recipes/graph/{root.pk}/",
            {"min_similarity": 0, "sensors": "X-Trans IV"},
            headers={"Accept": "application/json"},
        )

        sidebar_html = response.json()["sidebar_html"]
        soup = BeautifulSoup(sidebar_html, "html.parser")
        checked = [
            el.get("value")
            for el in soup.select(".graph-sensor-filter__input")
            if el.has_attr("checked")
        ]
        assert checked == ["X-Trans IV"]

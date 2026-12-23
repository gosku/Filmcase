import pytest

from src.data import models
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.services import events
from src.domain.recipes.operations import (
    MultipleSensorsNotAllowedError,
    get_or_create_recipe_from_data,
)
from src.domain.recipes.validation import InvalidFujifilmRecipeData


def _make_data(**overrides: object) -> recipe_dataclasses.FujifilmRecipeData:
    base = dict(
        film_simulation="Provia",
        d_range_priority="Off",
        grain_roughness="Off",
        color_chrome_effect="Off",
        color_chrome_fx_blue="Off",
        white_balance="Auto",
        white_balance_red=0,
        white_balance_blue=0,
        sharpness="0",
        high_iso_nr="0",
        clarity="0",
        dynamic_range="DR100",
        highlight="0",
        shadow="0",
        color="0",
    )
    base.update(overrides)
    return recipe_dataclasses.FujifilmRecipeData(**base)  # type: ignore[arg-type]  # test helper merges typed defaults with arbitrary overrides via dict


@pytest.mark.django_db
class TestGetOrCreateRecipeFromData:
    def test_creates_recipe_and_returns_created_true(self) -> None:
        recipe, created = get_or_create_recipe_from_data(data=_make_data(name="First"))

        assert recipe.pk is not None
        assert created is True

    def test_returns_existing_recipe_and_created_false_on_second_call(self) -> None:
        first, _ = get_or_create_recipe_from_data(data=_make_data(name="First"))
        second, created = get_or_create_recipe_from_data(data=_make_data(name="First"))

        assert second.pk == first.pk
        assert created is False
        assert models.FujifilmRecipe.objects.count() == 1

    def test_publishes_created_event_on_first_call(self, captured_logs: list[dict[str, object]]) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data())

        created_events = [e for e in captured_logs if e.get("event_type") == events.RECIPE_CREATED]
        assert len(created_events) == 1
        assert created_events[0]["recipe_id"] == recipe.pk

    def test_publishes_deduplicated_event_on_subsequent_call(self, captured_logs: list[dict[str, object]]) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data())
        captured_logs.clear()
        get_or_create_recipe_from_data(data=_make_data())

        assert not [e for e in captured_logs if e.get("event_type") == events.RECIPE_CREATED]
        dedup_events = [e for e in captured_logs if e.get("event_type") == events.RECIPE_DEDUPLICATED]
        assert len(dedup_events) == 1
        assert dedup_events[0]["recipe_id"] == recipe.pk

    # ── Name is settings-lookup-only, never written back on get path ────────

    def test_same_settings_different_name_deduplicates_to_same_recipe(self) -> None:
        first, _ = get_or_create_recipe_from_data(data=_make_data(name="Alpha"))

        second, created = get_or_create_recipe_from_data(data=_make_data(name="Beta"))

        assert second.pk == first.pk
        assert created is False

    def test_name_from_first_create_is_preserved_on_get(self) -> None:
        get_or_create_recipe_from_data(data=_make_data(name="Original"))

        recipe, _ = get_or_create_recipe_from_data(data=_make_data(name="Ignored"))

        recipe.refresh_from_db()
        assert recipe.name == "Original"

    def test_different_settings_produce_separate_recipes(self) -> None:
        _, created_a = get_or_create_recipe_from_data(data=_make_data(white_balance_red=1))
        _, created_b = get_or_create_recipe_from_data(data=_make_data(white_balance_red=2))

        assert created_a is True
        assert created_b is True
        assert models.FujifilmRecipe.objects.count() == 2

    # ── Normalization ─────────────────────────────────────────────────────────

    def test_normalizes_inapplicable_mono_fields_for_colour_sim(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data(
            monochromatic_color_warm_cool="3",
            monochromatic_color_magenta_green="-2",
        ))
        assert recipe.monochromatic_color_warm_cool is None
        assert recipe.monochromatic_color_magenta_green is None

    def test_normalizes_drp_fields_when_d_range_priority_is_active(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data(
            d_range_priority="Auto",
            dynamic_range="DR100",
            highlight="0",
            shadow="0",
        ))
        assert recipe.highlight is None
        assert recipe.shadow is None
        assert recipe.dynamic_range == ""

    def test_deduplicates_unnormalised_data_against_existing_clean_recipe(self) -> None:
        first, _ = get_or_create_recipe_from_data(data=_make_data())
        second, created = get_or_create_recipe_from_data(data=_make_data(
            monochromatic_color_warm_cool="3",
            monochromatic_color_magenta_green="-2",
        ))
        assert second.pk == first.pk
        assert created is False

    def test_raises_invalid_recipe_data_before_touching_db(self) -> None:
        # Colour sim with no Color value — a cross-field inconsistency that
        # validation rejects, so no row is written.
        invalid_data = _make_data(color=None)
        with pytest.raises(InvalidFujifilmRecipeData) as exc_info:
            get_or_create_recipe_from_data(data=invalid_data)
        assert exc_info.value.field == "color"
        assert models.FujifilmRecipe.objects.count() == 0


@pytest.mark.django_db
class TestGetOrCreateRecipeFromDataVersionLine:

    def test_creates_version_line_membership_when_recipe_is_new(self) -> None:
        recipe, created = get_or_create_recipe_from_data(data=_make_data())

        assert created is True
        assert models.RecipeGroupMember.objects.filter(
            recipe=recipe,
            group_type=models.RecipeGroup.GROUP_TYPE_VERSION_LINE,
        ).count() == 1

    def test_new_recipe_is_at_position_1_in_its_own_group(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data())

        member = models.RecipeGroupMember.objects.get(recipe=recipe)
        assert member.position == 1

    def test_does_not_create_additional_membership_when_recipe_is_deduplicated(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data())
        get_or_create_recipe_from_data(data=_make_data())

        assert models.RecipeGroupMember.objects.filter(recipe=recipe).count() == 1

    def test_appends_to_existing_version_line_when_group_id_given(self) -> None:
        original, _ = get_or_create_recipe_from_data(data=_make_data(white_balance_red=1))
        original_member = models.RecipeGroupMember.objects.get(recipe=original)

        new_version, _ = get_or_create_recipe_from_data(
            data=_make_data(white_balance_red=2),
            group_id=original_member.group_id,
        )

        new_member = models.RecipeGroupMember.objects.get(recipe=new_version)
        assert new_member.group_id == original_member.group_id
        assert new_member.position == 2

    def test_does_not_raise_when_invalid_group_id_given_on_get_path(self) -> None:
        get_or_create_recipe_from_data(data=_make_data())

        recipe, created = get_or_create_recipe_from_data(data=_make_data(), group_id=99999)

        assert created is False


@pytest.mark.django_db
class TestGetOrCreateRecipeFromDataWithSensors:
    def test_attaches_the_sensor_to_a_new_recipe(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8001)
        )

        assert [s.name for s in recipe.sensors.all()] == ["X-Trans IV"]
        assert recipe.sensor_signature == "x-trans iv"

    def test_rejects_more_than_one_sensor_without_creating_a_recipe(self) -> None:
        with pytest.raises(MultipleSensorsNotAllowedError):
            get_or_create_recipe_from_data(
                data=_make_data(sensors=("X-Trans IV", "GFX"), white_balance_red=8099)
            )

        # The rejection happens before any write.
        assert not models.FujifilmRecipe.objects.filter(white_balance_red=8099).exists()

    def test_same_settings_different_sensors_yield_distinct_recipes(self) -> None:
        first, created_first = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8002)
        )
        second, created_second = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans V",), white_balance_red=8002)
        )

        assert created_first and created_second
        assert first.pk != second.pk

    def test_same_settings_same_sensor_dedup(self) -> None:
        first, _ = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8003)
        )
        second, created = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8003)
        )

        assert not created
        assert first.pk == second.pk
        # The M2M was attached only once -- one sensor, not two.
        assert first.sensors.count() == 1

    def test_empty_sensors_leaves_recipe_without_m2m_and_with_blank_signature(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(
            data=_make_data(white_balance_red=8004)
        )

        assert list(recipe.sensors.all()) == []
        assert recipe.sensor_signature == ""

    def test_finds_legacy_recipe_with_empty_signature_when_sensor_provided(self) -> None:
        legacy, _ = get_or_create_recipe_from_data(data=_make_data(white_balance_red=8010))
        legacy.set_sensor_signature(sensor_signature="")

        recipe, created = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8010)
        )

        assert created is False
        assert recipe.pk == legacy.pk
        recipe.refresh_from_db()
        assert recipe.sensor_signature == "x-trans iv"

    def test_legacy_recipe_gets_m2m_sensors_set(self) -> None:
        legacy, _ = get_or_create_recipe_from_data(data=_make_data(white_balance_red=8011))
        legacy.set_sensor_signature(sensor_signature="")

        recipe, _ = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8011)
        )

        assert recipe.sensors.filter(name="X-Trans IV").exists()

    def test_non_empty_to_non_empty_different_signatures_still_create_distinct_recipes(self) -> None:
        get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8012)
        )
        _, created = get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans V",), white_balance_red=8012)
        )

        assert created is True
        assert models.FujifilmRecipe.objects.filter(white_balance_red=8012).count() == 2

    def test_legacy_path_publishes_deduplicated_not_created_event(self, captured_logs: list[dict[str, object]]) -> None:
        legacy, _ = get_or_create_recipe_from_data(data=_make_data(white_balance_red=8013))
        legacy.set_sensor_signature(sensor_signature="")
        captured_logs.clear()

        get_or_create_recipe_from_data(
            data=_make_data(sensors=("X-Trans IV",), white_balance_red=8013)
        )

        assert not [e for e in captured_logs if e.get("event_type") == events.RECIPE_CREATED]
        assert [e for e in captured_logs if e.get("event_type") == events.RECIPE_DEDUPLICATED]


@pytest.mark.django_db
class TestGetOrCreateRecipeFromDataWithDescription:
    def test_description_written_on_create(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(
            data=_make_data(description="Recipe notes here.", white_balance_red=8005)
        )

        recipe.refresh_from_db()
        assert recipe.description == "Recipe notes here."

    def test_description_not_overwritten_on_dedup_path(self) -> None:
        original, _ = get_or_create_recipe_from_data(
            data=_make_data(description="Original notes", white_balance_red=8006)
        )
        same, created = get_or_create_recipe_from_data(
            data=_make_data(description="New notes", white_balance_red=8006)
        )

        assert not created and same.pk == original.pk
        original.refresh_from_db()
        assert original.description == "Original notes"

    def test_description_defaults_to_empty_string(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(
            data=_make_data(white_balance_red=8007)
        )

        recipe.refresh_from_db()
        assert recipe.description == ""


@pytest.mark.django_db
class TestGetOrCreateRecipeFromDataSources:
    def test_attaches_sources_on_create_in_order(self) -> None:
        data = _make_data(
            name="With sources",
            sources=(
                recipe_dataclasses.RecipeSourceData(url="https://a.example", attribution="A"),
                recipe_dataclasses.RecipeSourceData(url="https://b.example", attribution="B"),
            ),
        )

        recipe, created = get_or_create_recipe_from_data(data=data)

        assert created is True
        rows = list(recipe.sources.order_by("id"))
        assert [(r.url, r.attribution) for r in rows] == [
            ("https://a.example", "A"),
            ("https://b.example", "B"),
        ]

    def test_does_not_add_sources_when_recipe_already_exists(self) -> None:
        first, _ = get_or_create_recipe_from_data(
            data=_make_data(
                sources=(recipe_dataclasses.RecipeSourceData(url="https://first.example"),),
            )
        )

        same, created = get_or_create_recipe_from_data(
            data=_make_data(
                sources=(recipe_dataclasses.RecipeSourceData(url="https://second.example"),),
            )
        )

        assert created is False and same.pk == first.pk
        # The get path keeps the recipe's original sources, like name/description.
        assert [r.url for r in same.sources.all()] == ["https://first.example"]

    def test_no_sources_leaves_recipe_without_source_rows(self) -> None:
        recipe, _ = get_or_create_recipe_from_data(data=_make_data())

        assert list(recipe.sources.all()) == []

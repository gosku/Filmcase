from unittest import mock

import pytest

from src.application.usecases.camera import get_collection_push_feasibility as feasibility_uc
from src.application.usecases.camera import get_collection_push_plan
from src.domain.camera import queries as camera_queries
from src.domain.recipes import queries as recipe_queries


def _member(recipe_id: int, name: str = "", film_simulation: str = "Provia") -> recipe_queries.CollectionMemberData:
    return recipe_queries.CollectionMemberData(
        recipe_id=recipe_id,
        name=name,
        film_simulation=film_simulation,
        film_sim_logo_filename=None,
        image_count=0,
        position=0,
    )


def _slot(index: int, name: str = "") -> camera_queries.SlotState:
    return camera_queries.SlotState(index=index, name=name, film_sim_ptp=0)


def _feasibility(
    slots: list[camera_queries.SlotState],
    *,
    ok: bool = True,
    conflicts: tuple[str, ...] = (),
    dropped_fields: tuple[str, ...] = (),
    unrepresentable: tuple[feasibility_uc.UnrepresentableRecipe, ...] = (),
    single_operation: bool = False,
) -> feasibility_uc.CollectionPushFeasibility:
    return feasibility_uc.CollectionPushFeasibility(
        camera_model="X-S10",
        slots=slots,
        ok=ok,
        conflicts=conflicts,
        dropped_fields=dropped_fields,
        unrepresentable=unrepresentable,
        single_operation=single_operation,
    )


class TestCollectionPushContextBuild:
    def test_maps_recipes_onto_slots_in_order(self) -> None:
        collection = recipe_queries.CollectionDetailData(
            id=1, name="Faves", members=(_member(10, "A"), _member(11, "B")),
        )
        feasibility = _feasibility([_slot(1, "old1"), _slot(2, "old2")])

        ctx = get_collection_push_plan.CollectionPushContext.build(
            collection=collection, feasibility=feasibility
        )

        assert [a.label for a in ctx.assignments] == ["C1", "C2"]
        assert [a.recipe_id for a in ctx.assignments] == [10, 11]
        assert [a.replaces_name for a in ctx.assignments] == ["old1", "old2"]
        assert ctx.untouched == ()
        assert ctx.dropped == ()

    def test_drops_surplus_recipes_when_there_are_more_than_slots(self) -> None:
        collection = recipe_queries.CollectionDetailData(
            id=1, name="Faves", members=(_member(10), _member(11), _member(12, "C")),
        )
        feasibility = _feasibility([_slot(1), _slot(2)])

        ctx = get_collection_push_plan.CollectionPushContext.build(
            collection=collection, feasibility=feasibility
        )

        assert [a.recipe_id for a in ctx.assignments] == [10, 11]
        assert [d.recipe_id for d in ctx.dropped] == [12]
        assert ctx.dropped[0].recipe_name == "C"

    def test_keeps_trailing_slots_untouched_when_there_are_fewer_recipes(self) -> None:
        collection = recipe_queries.CollectionDetailData(
            id=1, name="Faves", members=(_member(10),),
        )
        feasibility = _feasibility([_slot(1), _slot(2, "keep me")])

        ctx = get_collection_push_plan.CollectionPushContext.build(
            collection=collection, feasibility=feasibility
        )

        assert [u.label for u in ctx.untouched] == ["C2"]
        assert ctx.untouched[0].name == "keep me"

    def test_passes_through_the_feasibility_verdict(self) -> None:
        collection = recipe_queries.CollectionDetailData(
            id=1, name="Faves", members=(_member(10, "A"),),
        )
        feasibility = _feasibility(
            [_slot(1)],
            ok=False,
            conflicts=("White balance clash",),
            dropped_fields=("Clarity",),
            single_operation=True,
            unrepresentable=(
                feasibility_uc.UnrepresentableRecipe(recipe_id=10, field="Film", value="Acros"),
            ),
        )

        ctx = get_collection_push_plan.CollectionPushContext.build(
            collection=collection, feasibility=feasibility
        )

        assert ctx.feasible is False
        assert ctx.conflicts == ("White balance clash",)
        assert ctx.dropped_fields == ("Clarity",)
        assert ctx.single_operation is True
        (unrep,) = ctx.unrepresentable
        assert (unrep.recipe_name, unrep.field, unrep.value) == ("A", "Film", "Acros")


class TestGetCollectionPushPlan:
    def test_translates_a_missing_collection(self) -> None:
        with mock.patch.object(
            get_collection_push_plan.recipe_queries,
            "get_collection_detail",
            side_effect=recipe_queries.CollectionNotFound(collection_id=5),
        ):
            with pytest.raises(get_collection_push_plan.CollectionNotFound):
                get_collection_push_plan.get_collection_push_plan(collection_id=5)

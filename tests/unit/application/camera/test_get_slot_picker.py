from unittest import mock

from src.application.usecases.camera import get_camera_slots as get_camera_slots_uc
from src.application.usecases.camera import get_slot_picker
from src.domain.camera import queries as camera_queries
from src.domain.camera import strategies


def _slot(index: int, name: str = "") -> camera_queries.SlotState:
    return camera_queries.SlotState(index=index, name=name, film_sim_ptp=0)


def _camera_slots(
    *,
    slots: list[camera_queries.SlotState],
    feasibility: list[strategies.SlotFeasibility],
    dropped_fields: tuple[str, ...] = (),
) -> get_camera_slots_uc.CameraSlots:
    return get_camera_slots_uc.CameraSlots(
        camera_model="X-S10",
        slots=slots,
        feasibility=feasibility,
        dropped_fields=dropped_fields,
    )


class TestGetSlotPicker:
    def test_without_feasibility_every_slot_is_pushable_and_no_conflict(self) -> None:
        camera_slots = _camera_slots(slots=[_slot(1), _slot(2)], feasibility=[])
        with mock.patch.object(
            get_slot_picker.get_camera_slots_uc, "get_camera_slots", return_value=camera_slots
        ):
            picker = get_slot_picker.get_slot_picker(recipe=mock.sentinel.recipe)

        assert [row.label for row in picker.slots] == ["C1", "C2"]
        assert all(row.feasible for row in picker.slots)
        assert picker.conflict_summary == ""
        assert picker.conflict_detail == ""

    def test_one_pushable_slot_summarises_which_one(self) -> None:
        camera_slots = _camera_slots(
            slots=[_slot(1), _slot(2)],
            feasibility=[
                strategies.SlotFeasibility(slot_index=1, feasible=False, reason="C1 is locked"),
                strategies.SlotFeasibility(slot_index=2, feasible=True, reason=""),
            ],
        )
        with mock.patch.object(
            get_slot_picker.get_camera_slots_uc, "get_camera_slots", return_value=camera_slots
        ):
            picker = get_slot_picker.get_slot_picker(recipe=mock.sentinel.recipe)

        assert picker.conflict_detail == "C1 is locked"
        assert picker.conflict_summary == "This recipe can only replace C2."

    def test_no_pushable_slot_says_so(self) -> None:
        camera_slots = _camera_slots(
            slots=[_slot(1), _slot(2)],
            feasibility=[
                strategies.SlotFeasibility(slot_index=1, feasible=False, reason="blocked"),
                strategies.SlotFeasibility(slot_index=2, feasible=False, reason="blocked"),
            ],
        )
        with mock.patch.object(
            get_slot_picker.get_camera_slots_uc, "get_camera_slots", return_value=camera_slots
        ):
            picker = get_slot_picker.get_slot_picker(recipe=mock.sentinel.recipe)

        assert picker.conflict_summary == "This recipe can't be pushed to any slot."

    def test_an_incompatible_recipe_with_no_reason_shows_no_note(self) -> None:
        # Every slot blocked but with an empty reason: the recipe itself cannot be
        # stored, so there is no per-slot conflict to explain.
        camera_slots = _camera_slots(
            slots=[_slot(1)],
            feasibility=[strategies.SlotFeasibility(slot_index=1, feasible=False, reason="")],
        )
        with mock.patch.object(
            get_slot_picker.get_camera_slots_uc, "get_camera_slots", return_value=camera_slots
        ):
            picker = get_slot_picker.get_slot_picker(recipe=mock.sentinel.recipe)

        assert picker.conflict_detail == ""
        assert picker.conflict_summary == ""

    def test_dropped_fields_pass_through(self) -> None:
        camera_slots = _camera_slots(
            slots=[_slot(1)], feasibility=[], dropped_fields=("Clarity",)
        )
        with mock.patch.object(
            get_slot_picker.get_camera_slots_uc, "get_camera_slots", return_value=camera_slots
        ):
            picker = get_slot_picker.get_slot_picker(recipe=mock.sentinel.recipe)

        assert picker.dropped_fields == ("Clarity",)

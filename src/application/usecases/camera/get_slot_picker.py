import attrs

from src.application.usecases.camera import get_camera_slots as get_camera_slots_uc
from src.data import models


@attrs.frozen
class SlotPickerRow:
    label: str          # "C1"
    name: str           # display name currently stored in the slot ("" if blank)
    film_sim: str       # the slot's current film simulation
    feasible: bool
    reason: str         # why the slot is blocked ("" when feasible)


@attrs.frozen
class SlotPicker:
    slots: tuple[SlotPickerRow, ...]
    dropped_fields: tuple[str, ...]
    conflict_summary: str
    conflict_detail: str


def get_slot_picker(*, recipe: models.FujifilmRecipe) -> SlotPicker:
    """
    Read the camera's slots for the single-recipe push picker, pairing each slot
    with whether *recipe* can be written to it and summarising any conflict.

    Every blocked slot carries the same reason, so the picker shows one conflict
    note: a short summary with the full reason behind a disclosure. The summary
    reads off which slots stay pushable; an incompatible recipe (no slot
    pushable, empty reason) shows no note at all.

    :raises CameraConnectionError: If the camera is unreachable or a read fails.
    :raises CameraWriteError: If the camera rejects a slot cursor write.
    """
    camera_slots = get_camera_slots_uc.get_camera_slots(recipe=recipe)
    feasibility_by_slot = {f.slot_index: f for f in camera_slots.feasibility}
    rows = tuple(
        SlotPickerRow(
            label=f"C{slot.index}",
            name=slot.name,
            film_sim=slot.film_sim_name,
            # Without a feasibility verdict (no target recipe) every slot is
            # pushable; with one, a backup-blob body may disable some.
            feasible=feasibility_by_slot[slot.index].feasible if slot.index in feasibility_by_slot else True,
            reason=feasibility_by_slot[slot.index].reason if slot.index in feasibility_by_slot else "",
        )
        for slot in camera_slots.slots
    )
    conflict_detail = next((row.reason for row in rows if not row.feasible and row.reason), "")
    conflict_summary = ""
    if conflict_detail:
        pushable = [row.label for row in rows if row.feasible]
        conflict_summary = (
            f"This recipe can only replace {pushable[0]}."
            if len(pushable) == 1
            else "This recipe can't be pushed to any slot."
        )
    return SlotPicker(
        slots=rows,
        dropped_fields=camera_slots.dropped_fields,
        conflict_summary=conflict_summary,
        conflict_detail=conflict_detail,
    )

import attrs

from src.application.usecases.camera import get_collection_push_feasibility as collection_feasibility_uc
from src.domain.recipes import queries as recipe_queries


@attrs.frozen
class CollectionNotFound(Exception):
    """
    Raised when no collection with the given id exists.
    """

    collection_id: int


@attrs.frozen
class CurrentSlotRow:
    """A camera slot as it is right now, for the modal's "before" column."""

    label: str      # "C1"
    name: str       # display name currently stored in the slot ("" if blank)
    film_sim: str   # current film simulation name ("" if unknown)


@attrs.frozen
class AssignmentRow:
    """A collection recipe paired with the slot it will be written to."""

    label: str            # target slot, e.g. "C1"
    recipe_id: int
    recipe_name: str
    film_sim: str         # the recipe's film simulation
    replaces_name: str    # name currently in that slot ("" if blank), for mobile


@attrs.frozen
class DroppedRow:
    """A recipe that will not be written because the camera has fewer slots."""

    recipe_id: int
    recipe_name: str
    film_sim: str


@attrs.frozen
class UnrepresentableRow:
    """A recipe the camera cannot store at all (e.g. a film sim the X-T2 lacks)."""

    recipe_name: str
    field: str
    value: str


@attrs.frozen
class CollectionPushContext:
    collection_id: int
    collection_name: str
    camera_name: str
    slot_count: int
    current_slots: tuple[CurrentSlotRow, ...]
    assignments: tuple[AssignmentRow, ...]
    untouched: tuple[CurrentSlotRow, ...]
    dropped: tuple[DroppedRow, ...]
    # Whether the push can proceed on this model, and why not when it cannot.
    feasible: bool
    conflicts: tuple[str, ...]
    dropped_fields: tuple[str, ...]
    unrepresentable: tuple[UnrepresentableRow, ...]
    # True when the whole collection is pushed in one server operation (X-T2),
    # rather than one recipe per slot.
    single_operation: bool

    @classmethod
    def build(
        cls,
        *,
        collection: recipe_queries.CollectionDetailData,
        feasibility: "collection_feasibility_uc.CollectionPushFeasibility",
    ) -> "CollectionPushContext":
        camera_name = feasibility.camera_model
        slots = feasibility.slots
        members_by_id = {member.recipe_id: member for member in collection.members}
        slots_by_index = {slot.index: slot for slot in slots}
        plan = recipe_queries.plan_collection_transfer(
            member_recipe_ids=[member.recipe_id for member in collection.members],
            slot_count=len(slots),
        )
        assignments = tuple(
            AssignmentRow(
                label=f"C{assignment.slot_index}",
                recipe_id=assignment.recipe_id,
                recipe_name=members_by_id[assignment.recipe_id].name,
                film_sim=members_by_id[assignment.recipe_id].film_simulation,
                replaces_name=slots_by_index[assignment.slot_index].name,
            )
            for assignment in plan.assignments
        )
        written = len(plan.assignments)
        untouched = tuple(
            CurrentSlotRow(label=f"C{slot.index}", name=slot.name, film_sim=slot.film_sim_name)
            for slot in slots[written:]
        )
        dropped = tuple(
            DroppedRow(
                recipe_id=recipe_id,
                recipe_name=members_by_id[recipe_id].name,
                film_sim=members_by_id[recipe_id].film_simulation,
            )
            for recipe_id in plan.dropped_recipe_ids
        )
        current_slots = tuple(
            CurrentSlotRow(label=f"C{slot.index}", name=slot.name, film_sim=slot.film_sim_name)
            for slot in slots
        )
        unrepresentable = tuple(
            UnrepresentableRow(
                recipe_name=members_by_id[item.recipe_id].name,
                field=item.field,
                value=item.value,
            )
            for item in feasibility.unrepresentable
        )
        return cls(
            collection_id=collection.id,
            collection_name=collection.name,
            camera_name=camera_name,
            slot_count=len(slots),
            current_slots=current_slots,
            assignments=assignments,
            untouched=untouched,
            dropped=dropped,
            feasible=feasibility.ok,
            conflicts=feasibility.conflicts,
            dropped_fields=feasibility.dropped_fields,
            unrepresentable=unrepresentable,
            single_operation=feasibility.single_operation,
        )


def get_collection_push_plan(*, collection_id: int) -> CollectionPushContext:
    """
    Build the before/after plan for pushing a whole collection to the camera:
    the collection's recipes mapped onto the camera's slots in order, which slots
    stay untouched, which recipes are dropped or unrepresentable, and whether the
    push is feasible on this model.

    The recipes themselves are written by the caller (one per slot, or one server
    operation on a backup-blob model); this only plans and describes the push.

    :raises CollectionNotFound: If no collection with *collection_id* exists.
    :raises CameraConnectionError: If the camera is unreachable or a read fails.
    :raises CameraWriteError: If the camera rejects a slot cursor write.
    """
    try:
        collection = recipe_queries.get_collection_detail(collection_id=collection_id)
    except recipe_queries.CollectionNotFound:
        raise CollectionNotFound(collection_id=collection_id)
    feasibility = collection_feasibility_uc.get_collection_push_feasibility(
        collection_id=collection_id
    )
    return CollectionPushContext.build(collection=collection, feasibility=feasibility)

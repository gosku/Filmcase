"""
Read-only queries against a Fujifilm PTP/USB camera.

All functions accept a PTPDevice instance and return pure Python values —
no database access, no side effects.

The recipe_to_ptp_values() function converts an FujifilmRecipeData domain
object into a RecipePTPValues consumed by operations.push_recipe().
"""

from __future__ import annotations

import time
from collections.abc import Mapping

import attrs

from src.data.camera import constants
from src.data.camera import constants_xt2

from src.services import events
from src.domain.camera import profiles
from src.domain.camera import ptp_device
from src.domain.settings import queries as settings_queries
from src.domain.camera import validation
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import normalization as recipe_normalization

# ---------------------------------------------------------------------------
# Lookup tables for read (PTP int → domain value)
# ---------------------------------------------------------------------------

_PTP_TO_WB = {v: k for k, v in constants.WHITE_BALANCE_TO_PTP.items()}
_PTP_TO_DR = {v: k for k, v in constants.DRANGE_MODE_TO_PTP.items()}

# ---------------------------------------------------------------------------
# Lookup tables for write (domain value → PTP int)
# ---------------------------------------------------------------------------

_GRAIN_TO_PTP: dict[tuple[str, str], int] = {
    v: k for k, v in constants.CUSTOM_SLOT_GRAIN_PTP.items()
}
_CCE_TO_PTP: dict[str, int] = {v: k for k, v in constants.CUSTOM_SLOT_CCE_PTP.items()}
_CFX_TO_PTP: dict[str, int] = {v: k for k, v in constants.CUSTOM_SLOT_CFX_PTP.items()}
_NR_TO_PTP: dict[int, int] = {v: k for k, v in constants.CUSTOM_SLOT_NR_DECODE.items()}
_DR_PRIORITY_TO_PTP: dict[str, int] = {v: k for k, v in constants.CUSTOM_SLOT_DR_PRIORITY_DECODE.items()}

# What to write for GrainEffect when roughness is Off, whatever the size.  The
# camera normalises it to 6 (Off+Small) or 7 (Off+Large), retaining the size it
# last remembered (confirmed X-S10, 2026-03-26).  _GRAIN_TO_PTP does hold an
# ("Off", ...) entry, but that is the inverse of the read table and writing it
# would set a size the recipe never asked for.
GRAIN_OFF_SENTINEL = 1


# ---------------------------------------------------------------------------
# Event-publishing property-read helpers
# ---------------------------------------------------------------------------


def _get_int(device: ptp_device.PTPDevice, code: int) -> int:
    """
    Read a 32-bit int property, publishing a read event on success or failure.
    """
    try:
        value = device.get_property_int(code)
        events.publish_event(
            event_type=events.PTP_READ_SUCCEEDED,
            prop=f"0x{code:04X}",
            value=value,
        )
        return value
    except ptp_device.CameraConnectionError as exc:
        events.publish_event(
            event_type=events.PTP_READ_FAILED,
            prop=f"0x{code:04X}",
            error=str(exc),
        )
        raise


def _get_int16(device: ptp_device.PTPDevice, code: int) -> int:
    """
    Read an int16 property, publishing a read event on success or failure.
    """
    try:
        value = device.get_property_int16(code)
        events.publish_event(
            event_type=events.PTP_READ_SUCCEEDED,
            prop=f"0x{code:04X}",
            value=value,
        )
        return value
    except ptp_device.CameraConnectionError as exc:
        events.publish_event(
            event_type=events.PTP_READ_FAILED,
            prop=f"0x{code:04X}",
            error=str(exc),
        )
        raise


def _get_str(device: ptp_device.PTPDevice, code: int) -> str:
    """
    Read a string property, publishing a read event on success or failure.
    """
    try:
        value = device.get_property_string(code)
        events.publish_event(
            event_type=events.PTP_READ_SUCCEEDED,
            prop=f"0x{code:04X}",
            value=value,
        )
        return value
    except ptp_device.CameraConnectionError as exc:
        events.publish_event(
            event_type=events.PTP_READ_FAILED,
            prop=f"0x{code:04X}",
            error=str(exc),
        )
        raise


def _signed(v: int | float) -> str:
    """
    Format a signed number as a recipe string (e.g. 2 → '+2', -1.5 → '-1.5').

    Integer values are formatted without a decimal point; half-steps are preserved.
    """
    if v == int(v):
        v = int(v)
    return f"+{v}" if v > 0 else str(v)


# ---------------------------------------------------------------------------
# Read-only camera queries
# ---------------------------------------------------------------------------

@attrs.frozen
class CameraInfo:
    """
    Snapshot of camera identity and status, collected without modifying state.
    """
    camera_name: str
    battery_raw: int       # raw PTP value from PROP_BATTERY
    usb_mode: int          # raw PTP value from 0xD16E (USBMode)
    firmware_version: int  # raw PTP value from 0xD153 (FirmwareVersion)


def camera_info(device: ptp_device.PTPDevice) -> CameraInfo:
    """
    Read camera identity and status properties without modifying any state.

    This is safe to call at any time after connect().
    """
    battery_raw = _get_int(device, constants.PROP_BATTERY)
    usb_mode = _get_int(device, 0xD16E)         # PTP_DPC_FUJI_USBMode
    try:
        firmware_version = _get_int(device, 0xD153)  # PTP_DPC_FUJI_FirmwareVersion
    except ptp_device.CameraConnectionError:
        firmware_version = 0  # not supported on all models (e.g. X-S10)

    return CameraInfo(
        camera_name=device.camera_name,
        battery_raw=battery_raw,
        usb_mode=usb_mode,
        firmware_version=firmware_version,
    )


@attrs.frozen
class SlotState:
    """
    Current state of one custom C1–Cn slot as read from the camera.
    """
    index: int       # 1-based slot number
    name: str        # display name stored in the slot
    film_sim_ptp: int  # raw PTP FilmSimulation value (see constants.PTP_TO_FILM_SIMULATION)

    @property
    def film_sim_name(self) -> str:
        return constants.PTP_TO_FILM_SIMULATION.get(self.film_sim_ptp, f"Unknown({self.film_sim_ptp})")


def slot_states(device: ptp_device.PTPDevice, slot_count: int) -> list[SlotState]:
    """
    Read the current content (name + film sim) of each custom slot.

    This is a read-only scan — it positions the slot cursor to each slot
    in turn, then reads back the name and film sim value.  The cursor is
    left pointing at the last slot after the call.

    Args:
        device:     Connected PTP device.
        slot_count: Number of custom slots supported by this camera model.

    Returns:
        List of SlotState, one per slot, in slot order (index 1..slot_count).
    """
    states: list[SlotState] = []
    for idx in range(1, slot_count + 1):
        device.set_property_uint16(constants.PROP_SLOT_CURSOR, idx)
        time.sleep(settings_queries.get_camera_post_cursor_delay_s())  # 50 ms between slots

        try:
            name = _get_str(device, constants.PROP_SLOT_NAME)
        except ptp_device.CameraConnectionError:
            name = ""  # older models (e.g. X-T2) don't serve 0xD18D as a string
        try:
            film_sim_raw = _get_int(device, constants.CUSTOM_SLOT_CODES["FilmSimulation"])
        except ptp_device.CameraConnectionError:
            film_sim_raw = 0  # older models (e.g. X-T2) don't support custom-slot codes
        states.append(SlotState(index=idx, name=name, film_sim_ptp=film_sim_raw))

    return states


def slot_recipe(device: ptp_device.PTPDevice, slot_index: int) -> recipe_dataclasses.FujifilmRecipeData:
    """
    Read all recipe parameters stored in a single custom slot.

    Positions the slot cursor to *slot_index*, reads every property that has a
    known PTP code in CUSTOM_SLOT_CODES, and returns a FujifilmRecipeData.
    Fields with no PTP equivalent (grain_size, monochromatic
    tuning) are returned as empty strings.

    Args:
        device:     Connected PTP device.
        slot_index: 1-based slot number (e.g. 1 for C1).

    Returns:
        FujifilmRecipeData populated from the camera's current slot state.
    """
    device.set_property_uint16(constants.PROP_SLOT_CURSOR, slot_index)
    time.sleep(settings_queries.get_camera_post_cursor_delay_s())  # 50 ms settle

    codes = constants.CUSTOM_SLOT_CODES

    name         = _get_str(device, constants.PROP_SLOT_NAME)
    film_sim_raw = _get_int(device, codes["FilmSimulation"])
    wb_raw       = _get_int(device, codes["WhiteBalance"])
    wb_kelvin    = _get_int(device, codes["WhiteBalanceColorTemperature"])
    wb_red       = _get_int16(device, codes["WhiteBalanceRed"])
    wb_blue      = _get_int16(device, codes["WhiteBalanceBlue"])
    dr_raw       = _get_int(device, codes["DRangeMode"])
    grain_raw    = _get_int(device, codes["GrainEffect"])
    cce_raw      = _get_int(device, codes["ColorEffect"])
    cfx_raw      = _get_int(device, codes["ColorFx"])
    color_raw    = _get_int16(device, codes["ColorMode"])
    sharp_raw    = _get_int16(device, codes["Sharpness"])
    hi_raw       = _get_int16(device, codes["HighLightTone"])
    sh_raw       = _get_int16(device, codes["ShadowTone"])
    nr_raw       = _get_int(device, codes["HighIsoNoiseReduction"])
    clarity_raw  = _get_int16(device, codes["Definition"])
    mc_wc_raw    = _get_int16(device, codes["MonochromaticColorWarmCool"])
    mc_mg_raw    = _get_int16(device, codes["MonochromaticColorMagentaGreen"])
    dr_pri_raw   = _get_int(device, codes["DRangePriority"])

    # White balance: if the mode is Kelvin, express as "6500K" etc.
    wb_label = _PTP_TO_WB.get(wb_raw, "")
    wb_str = f"{wb_kelvin}K" if wb_label == "Kelvin" else wb_label

    # NR uses a non-linear lookup; unknown raw values become "".
    nr_domain = constants.CUSTOM_SLOT_NR_DECODE.get(nr_raw)
    nr_str = _signed(nr_domain) if nr_domain is not None else ""

    grain_roughness, grain_size = constants.CUSTOM_SLOT_GRAIN_PTP.get(grain_raw, ("", ""))

    return recipe_normalization.normalize_recipe_data(
        recipe_dataclasses.FujifilmRecipeData(
            name=name,
            film_simulation=constants.PTP_TO_FILM_SIMULATION.get(film_sim_raw, ""),
            white_balance=wb_str,
            white_balance_red=wb_red,
            white_balance_blue=wb_blue,
            dynamic_range=_PTP_TO_DR.get(dr_raw, ""),
            d_range_priority=constants.CUSTOM_SLOT_DR_PRIORITY_DECODE.get(dr_pri_raw, ""),
            grain_roughness=grain_roughness,
            grain_size=grain_size,
            color_chrome_effect=constants.CUSTOM_SLOT_CCE_PTP.get(cce_raw, ""),
            color_chrome_fx_blue=constants.CUSTOM_SLOT_CFX_PTP.get(cfx_raw, ""),
            color=_signed(color_raw / 10),
            sharpness=_signed(sharp_raw / 10),
            highlight=_signed(hi_raw / 10),
            shadow=_signed(sh_raw / 10),
            high_iso_nr=nr_str,
            clarity=_signed(clarity_raw / 10),
            monochromatic_color_warm_cool=_signed(mc_wc_raw / 10),
            monochromatic_color_magenta_green=_signed(mc_mg_raw / 10),
        )
    )


def custom_slot_count(camera_name: str) -> int:
    """
    Return the number of custom slots for the given camera model.

    Returns 0 for unknown models or cameras that do not support custom slots.
    """
    return constants.CAMERA_CUSTOM_SLOT_COUNTS.get(camera_name, 0)


# ---------------------------------------------------------------------------
# Client configuration
# ---------------------------------------------------------------------------

@attrs.frozen
class ClientCameraSettings:
    """
    The camera settings a client needs to drive the camera itself.

    Field names are the Django setting names verbatim, uppercase and all.  That
    is deliberate: the browser runs a port of the same push sequence, and a
    reader comparing the two should be able to grep either side for
    CAMERA_PRE_WRITE_DELAY_S and land on both halves of the timing contract.

    The set of fields is also the definition of what "shared with the client"
    means.  A test asserts it covers every CAMERA_* setting, so a new camera
    setting cannot be introduced without deciding whether the client needs it.
    """
    CAMERA_TRANSPORT: str
    CAMERA_VERIFY_WRITES: bool
    CAMERA_POST_READ_DELAY_S: float
    CAMERA_PRE_WRITE_DELAY_S: float
    CAMERA_POST_WRITE_DELAY_S: float
    CAMERA_POST_CURSOR_DELAY_S: float
    CAMERA_INTER_SLOT_DELAY_S: float
    CAMERA_MAX_RETRIES: int
    CAMERA_RETRY_BACKOFF_S: float
    CAMERA_USB_TIMEOUT_MS: int
    CAMERA_RESTORE_TIMEOUT_MS: int


def client_camera_settings() -> ClientCameraSettings:
    """
    Collect the camera settings that both transports have to agree on.

    Settings are read here rather than at import time, so a test that overrides
    one, or a restart with a different environment, takes effect.
    """
    return ClientCameraSettings(
        CAMERA_TRANSPORT=settings_queries.get_camera_transport(),
        CAMERA_VERIFY_WRITES=settings_queries.get_camera_verify_writes(),
        CAMERA_POST_READ_DELAY_S=settings_queries.get_camera_post_read_delay_s(),
        CAMERA_PRE_WRITE_DELAY_S=settings_queries.get_camera_pre_write_delay_s(),
        CAMERA_POST_WRITE_DELAY_S=settings_queries.get_camera_post_write_delay_s(),
        CAMERA_POST_CURSOR_DELAY_S=settings_queries.get_camera_post_cursor_delay_s(),
        CAMERA_INTER_SLOT_DELAY_S=settings_queries.get_camera_inter_slot_delay_s(),
        CAMERA_MAX_RETRIES=settings_queries.get_camera_max_retries(),
        CAMERA_RETRY_BACKOFF_S=settings_queries.get_camera_retry_backoff_s(),
        CAMERA_USB_TIMEOUT_MS=settings_queries.get_camera_usb_timeout_ms(),
        CAMERA_RESTORE_TIMEOUT_MS=settings_queries.get_camera_restore_timeout_ms(),
    )


@attrs.frozen
class ClientCameraEncodings:
    """
    The property codes and value tables needed to write a recipe to a slot.

    These describe the hardware rather than the installation: no deployment
    changes them, and they only move when someone reverse-engineers another
    camera body.  They are served to the client rather than duplicated there,
    so the browser holds no copy of its own and a table gained here reaches it
    on the next request.

    Only the write path is covered.  Read-side decode tables stay on the server,
    which is the only side that reads a slot back.
    """
    vendor_id: int
    prop_ping: int
    prop_slot_cursor: int
    prop_slot_name: int
    recipe_name_max_len: int
    custom_slot_codes: Mapping[str, int]
    write_order: tuple[str, ...]
    film_simulation_to_ptp: Mapping[str, int]
    white_balance_to_ptp: Mapping[str, int]
    drange_mode_to_ptp: Mapping[str, int]
    dr_priority_to_ptp: Mapping[str, int]
    # Nested rather than tuple-keyed: the Python table is keyed by
    # (roughness, size), which has no JSON equivalent, and nesting avoids
    # inventing a join-key convention the client would have to parse.
    #
    # Its "Off" entry is a read-side artefact and must not be used to write.
    # Use grain_off_sentinel for that; see its comment.
    grain_to_ptp: Mapping[str, Mapping[str, int]]
    # What to write for any Off roughness, regardless of size.  The camera
    # normalises it to 6 (Off+Small) or 7 (Off+Large), keeping whichever size it
    # last remembered, which is why the value written and the value read back
    # never match and why verification skips this property.
    grain_off_sentinel: int
    cce_to_ptp: Mapping[str, int]
    cfx_to_ptp: Mapping[str, int]
    # Keyed by the domain value (-4..+4), not by the PTP value.  JSON turns
    # those keys into strings, so a client inverting or indexing this table has
    # to convert them back before writing.
    nr_to_ptp: Mapping[int, int]
    camera_custom_slot_counts: Mapping[str, int]


def _nested_grain_table() -> dict[str, dict[str, int]]:
    nested: dict[str, dict[str, int]] = {}
    for (roughness, size), ptp_value in _GRAIN_TO_PTP.items():
        nested.setdefault(roughness, {})[size] = ptp_value
    return nested


def client_camera_encodings() -> ClientCameraEncodings:
    """
    Collect the PTP codes and value tables a client needs to write a recipe.
    """
    return ClientCameraEncodings(
        vendor_id=ptp_device.FUJIFILM_VENDOR_ID,
        prop_ping=constants.PROP_PING,
        prop_slot_cursor=constants.PROP_SLOT_CURSOR,
        prop_slot_name=constants.PROP_SLOT_NAME,
        recipe_name_max_len=recipe_dataclasses.RECIPE_NAME_MAX_LEN,
        custom_slot_codes=constants.CUSTOM_SLOT_CODES,
        write_order=WRITE_ORDER,
        film_simulation_to_ptp=constants.FILM_SIMULATION_TO_PTP,
        white_balance_to_ptp=constants.WHITE_BALANCE_TO_PTP,
        drange_mode_to_ptp=constants.DRANGE_MODE_TO_PTP,
        dr_priority_to_ptp=_DR_PRIORITY_TO_PTP,
        grain_to_ptp=_nested_grain_table(),
        grain_off_sentinel=GRAIN_OFF_SENTINEL,
        cce_to_ptp=_CCE_TO_PTP,
        cfx_to_ptp=_CFX_TO_PTP,
        nr_to_ptp=_NR_TO_PTP,
        camera_custom_slot_counts=constants.CAMERA_CUSTOM_SLOT_COUNTS,
    )


def _xt2_profile_payload() -> dict[str, object]:
    """
    Serialise the X-T2 backup-blob layout for the browser codec.

    JSON keys are strings, so the byte-keyed maps are re-keyed to the decimal
    string of the byte; the client parses them back. This is the client's copy
    of ``constants_xt2`` and must not drift from it (the JS codec is asserted
    against the same committed blob fixture as the Python one).
    """
    x = constants_xt2
    return {
        "magic": list(x.MAGIC),
        "blob_size": x.BLOB_SIZE,
        "header_size_offset": x.HEADER_SIZE_OFFSET,
        "header_size_value": x.HEADER_SIZE_VALUE,
        "body_size_offset": x.BODY_SIZE_OFFSET,
        "body_size_value": x.BODY_SIZE_VALUE,
        "marker_offset": x.MARKER_OFFSET,
        "marker_value": x.MARKER_VALUE,
        "slot0_offset": x.SLOT0_OFFSET,
        "slot_size": x.SLOT_SIZE,
        "slot_count": x.SLOT_COUNT,
        "name_offset": x.NAME_OFFSET,
        "name_field_len": x.NAME_FIELD_LEN,
        "off": {
            "wb_selector": x.OFF_WB_SELECTOR,
            "kelvin_index": x.OFF_KELVIN_INDEX,
            "noise_reduction": x.OFF_NOISE_REDUCTION,
            "film_simulation": x.OFF_FILM_SIMULATION,
            "dynamic_range": x.OFF_DYNAMIC_RANGE,
            "color": x.OFF_COLOR,
            "sharpness": x.OFF_SHARPNESS,
            "highlight": x.OFF_HIGHLIGHT,
            "shadow": x.OFF_SHADOW,
            "grain": x.OFF_GRAIN,
        },
        "slot_write_counter_offset": x.SLOT_WRITE_COUNTER_OFFSET,
        "drift_range": list(x.DRIFT_RANGE),
        "film_simulation_by_byte": {str(k): v for k, v in x.FILM_SIMULATION_BY_BYTE.items()},
        "bw_film_simulation_bytes": sorted(x.BW_FILM_SIMULATION_BYTES),
        "grain_roughness_by_byte": {str(k): v for k, v in x.GRAIN_ROUGHNESS_BY_BYTE.items()},
        "dynamic_range_by_byte": {str(k): v for k, v in x.DYNAMIC_RANGE_BY_BYTE.items()},
        "color_value_by_byte": {str(k): v for k, v in x.COLOR_VALUE_BY_BYTE.items()},
        "white_balance_by_selector": {str(k): v for k, v in x.WHITE_BALANCE_BY_SELECTOR.items()},
        "measured_custom_wb": sorted(x.MEASURED_CUSTOM_WB),
        "wb_shift_table_base": x.WB_SHIFT_TABLE_BASE,
        "wb_shift_entries": x.WB_SHIFT_ENTRIES,
        "wb_shift_table_index": dict(x.WB_SHIFT_TABLE_INDEX),
        "kelvin_steps": list(x.KELVIN_STEPS),
        "tone_byte_max": x.TONE_BYTE_MAX,
        "sharpness_byte_max": x.SHARPNESS_BYTE_MAX,
        "noise_reduction_byte_max": x.NOISE_REDUCTION_BYTE_MAX,
        "wb_shift_byte_max": x.WB_SHIFT_BYTE_MAX,
        "ascii_min": x.ASCII_MIN,
        "ascii_max": x.ASCII_MAX,
        "structural_anchors": {str(k): v for k, v in x.STRUCTURAL_ANCHORS.items()},
    }


def client_camera_profile() -> dict[str, object]:
    """
    The per-model interface map and X-T2 byte layout a browser needs to resolve
    and run the backup-blob strategy itself.

    The browser reads the camera model over WebUSB, looks it up in
    ``interface_by_model`` (falling back to ``default_interface``), and for a
    backup-blob body drives the push from ``xt2`` without the server.
    """
    return {
        "interface_by_model": profiles.interface_by_model(),
        "default_interface": profiles.DEFAULT_INTERFACE,
        "xt2": _xt2_profile_payload(),
    }


# ---------------------------------------------------------------------------
# Recipe → PTP value conversion
# ---------------------------------------------------------------------------

# The order recipe properties are written to a custom slot, by RecipePTPValues
# attribute name.
#
# This is not cosmetic.  WhiteBalanceColorTemperature must be written before
# WhiteBalanceRed and WhiteBalanceBlue, or the camera resets both shifts to 0
# when it applies the colour temperature (proven on hardware).
#
# Module level rather than inline in items() because the browser transport runs
# the same sequence and is served this list, so both sides order their writes
# from one definition.
WRITE_ORDER: tuple[str, ...] = (
    "FilmSimulation",
    "WhiteBalance",
    "WhiteBalanceColorTemperature",  # must precede Red/Blue
    "WhiteBalanceRed",
    "WhiteBalanceBlue",
    "DRangePriority",
    "DRangeMode",
    "GrainEffect",
    "ColorEffect",
    "ColorFx",
    "ColorMode",
    "Sharpness",
    "HighLightTone",
    "ShadowTone",
    "HighIsoNoiseReduction",
    "Definition",
    "MonochromaticColorWarmCool",
    "MonochromaticColorMagentaGreen",
)


@attrs.frozen
class RecipePTPValues:
    """
    PTP integer values to write for each custom-slot property.

    Attribute names mirror the keys of constants.CUSTOM_SLOT_CODES.

    Required fields are always written — they are guaranteed non-None after
    validate_recipe_for_camera().  Optional fields (int | None) are only
    written when not None; None means the property is not applicable for this
    recipe (e.g. DRangeMode when D-Range Priority is active).
    """
    # Always written — correspond to required (non-None) fields in FujifilmRecipeData
    FilmSimulation: int
    WhiteBalance: int
    WhiteBalanceRed: int
    WhiteBalanceBlue: int
    DRangePriority: int
    GrainEffect: int
    ColorEffect: int
    ColorFx: int
    Sharpness: int
    HighIsoNoiseReduction: int
    Definition: int
    # Conditionally written — correspond to str | None fields in FujifilmRecipeData
    WhiteBalanceColorTemperature: int | None = None
    DRangeMode: int | None = None
    ColorMode: int | None = None
    HighLightTone: int | None = None
    ShadowTone: int | None = None
    MonochromaticColorWarmCool: int | None = None
    MonochromaticColorMagentaGreen: int | None = None

    def items(self) -> list[tuple[int, int]]:
        """
        Return (ptp_code, value) pairs for all properties that are set.

        The order is WRITE_ORDER; see its comment for why it matters.
        """
        codes = constants.CUSTOM_SLOT_CODES
        return [
            (codes[name], getattr(self, name))
            for name in WRITE_ORDER
            if getattr(self, name) is not None
        ]


def recipe_to_ptp_values(recipe: recipe_dataclasses.FujifilmRecipeData) -> RecipePTPValues:
    """
    Convert a FujifilmRecipeData domain object into a RecipePTPValues using
    custom-slot property codes (0xD18C–0xD1A2).

    Properties that cannot be mapped (e.g. unsupported film simulations) are
    left as None and will not be written.
    """
    validation.validate_recipe_for_camera(recipe)

    # --- Film simulation (always set after validation) ---
    film_sim: int = constants.FILM_SIMULATION_TO_PTP[recipe.film_simulation]

    # --- White balance mode (always set after validation) ---
    # recipe.white_balance is either an enum label (e.g. "Auto") or "6500K".
    wb_label = recipe.white_balance
    if wb_label.endswith("K") and wb_label[:-1].isdigit():
        wb: int = constants.WHITE_BALANCE_TO_PTP["Kelvin"]
        wb_kelvin: int | None = int(wb_label[:-1])
    else:
        wb = constants.WHITE_BALANCE_TO_PTP[wb_label]
        wb_kelvin = None

    # --- D-Range Priority (always written; unset → Off) ---
    drp = recipe.d_range_priority
    dr_priority: int = _DR_PRIORITY_TO_PTP.get(drp, _DR_PRIORITY_TO_PTP["Off"])

    # --- D-Range mode ---
    # D-Range Priority takes precedence; skip DRangeMode when active.
    if drp and drp != "Off":
        dr_mode: int | None = None
    else:
        dr_mode = constants.DRANGE_MODE_TO_PTP.get(recipe.dynamic_range) if recipe.dynamic_range is not None and recipe.dynamic_range != "" else None

    # --- Grain effect (always written) ---
    if recipe.grain_roughness == "Off":
        grain: int = GRAIN_OFF_SENTINEL
    else:
        assert recipe.grain_size is not None  # guaranteed by validate_recipe_for_camera
        grain = _GRAIN_TO_PTP[(recipe.grain_roughness, recipe.grain_size)]

    # --- Color chrome effect / FX blue (always written; unset → Off) ---
    cce: int = _CCE_TO_PTP.get(recipe.color_chrome_effect, _CCE_TO_PTP["Off"])
    cfx: int = _CFX_TO_PTP.get(recipe.color_chrome_fx_blue, _CFX_TO_PTP["Off"])

    # --- Scaled int16 fields (value × 10) ---
    color = int(recipe.color) * 10 if recipe.color is not None and recipe.color != "" else None
    # Sharpness and clarity always written; unset → 0 (normal)
    sharpness: int = int(recipe.sharpness) * 10 if recipe.sharpness not in (None, "", "N/A") else 0
    # Half-step values possible (e.g. +1.5); round after ×10.
    highlight = round(float(recipe.highlight) * 10) if recipe.highlight is not None and recipe.highlight != "" else None
    shadow = round(float(recipe.shadow) * 10) if recipe.shadow is not None and recipe.shadow != "" else None
    clarity: int = int(recipe.clarity) * 10 if recipe.clarity is not None and recipe.clarity not in ("", "N/A") else 0

    # --- High ISO noise reduction (non-linear lookup; always written; unset → 0/normal) ---
    nr: int = _NR_TO_PTP[int(recipe.high_iso_nr)] if recipe.high_iso_nr not in (None, "", "N/A") else _NR_TO_PTP[0]

    # --- Monochromatic colour tuning (int16 ÷ 10; confirmed 2026-03-26 X-S10) ---
    # None when film sim is not monochromatic (field not applicable).
    mono_wc = round(float(recipe.monochromatic_color_warm_cool) * 10) if recipe.monochromatic_color_warm_cool is not None and recipe.monochromatic_color_warm_cool != "" else None
    mono_mg = round(float(recipe.monochromatic_color_magenta_green) * 10) if recipe.monochromatic_color_magenta_green is not None and recipe.monochromatic_color_magenta_green != "" else None

    return RecipePTPValues(
        FilmSimulation=film_sim,
        WhiteBalance=wb,
        WhiteBalanceColorTemperature=wb_kelvin,
        WhiteBalanceRed=recipe.white_balance_red,
        WhiteBalanceBlue=recipe.white_balance_blue,
        DRangeMode=dr_mode,
        DRangePriority=dr_priority,
        GrainEffect=grain,
        ColorEffect=cce,
        ColorFx=cfx,
        ColorMode=color,
        Sharpness=sharpness,
        HighLightTone=highlight,
        ShadowTone=shadow,
        HighIsoNoiseReduction=nr,
        Definition=clarity,
        MonochromaticColorWarmCool=mono_wc,
        MonochromaticColorMagentaGreen=mono_mg,
    )

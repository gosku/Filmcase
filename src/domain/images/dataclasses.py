from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import attrs

from src.data import sensors as sensors_module

RECIPE_NAME_MAX_LEN = 25


def _validate_name(instance: object, attribute: attrs.Attribute[str], value: str) -> None:
    if value and (len(value) > RECIPE_NAME_MAX_LEN or not value.isascii()):
        raise ValueError(
            f"Recipe name must be ≤{RECIPE_NAME_MAX_LEN} ASCII characters, got {value!r}"
        )


def _validate_sensors(
    instance: object,
    attribute: attrs.Attribute[tuple[str, ...]],
    value: tuple[str, ...],
) -> None:
    for name in value:
        if name not in sensors_module.SENSOR_NAMES:
            raise ValueError(
                f"Unknown sensor name {name!r}; expected one of {sensors_module.SENSOR_NAMES}"
            )


@attrs.frozen
class FujifilmRecipeData:
    film_simulation: str
    d_range_priority: str
    grain_roughness: str
    color_chrome_effect: str
    color_chrome_fx_blue: str
    white_balance: str
    white_balance_red: int
    white_balance_blue: int
    sharpness: str
    high_iso_nr: str
    # None on pre-X-Trans IV sensors (e.g. X-T2), which have no Clarity setting.
    clarity: str | None
    dynamic_range: str | None = None
    grain_size: str | None = None
    highlight: str | None = None
    shadow: str | None = None
    color: str | None = None
    monochromatic_color_warm_cool: str | None = None
    monochromatic_color_magenta_green: str | None = None
    name: str = attrs.field(default="", validator=_validate_name)
    sensors: tuple[str, ...] = attrs.field(default=(), validator=_validate_sensors)
    description: str = ""


@attrs.frozen
class ImageExifData:
    # Standard (non-FujiFilm group) fields
    camera_make: str = ""
    camera_model: str = ""
    iso: str = ""
    exposure_compensation: str = ""
    date_taken: str = ""
    aperture: str = ""
    shutter_speed: str = ""
    focal_length: str = ""

    # Shooting settings (FujiFilm group, stored on Image)
    quality: str = ""
    flash_mode: str = ""
    flash_exposure_comp: str = ""
    focus_mode: str = ""
    shutter_type: str = ""
    lens_modulation_optimizer: str = ""
    picture_mode: str = ""
    drive_mode: str = ""
    image_stabilization: str = ""

    # Creative / recipe settings (FujiFilm group, stored on FujifilmExif)
    film_simulation: str = ""
    dynamic_range: str = ""
    dynamic_range_setting: str = ""
    development_dynamic_range: str = ""
    white_balance: str = ""
    white_balance_fine_tune: str = ""
    color_temperature: str = ""
    # Measured Custom WB channel levels (raw WBRed / WBGreen / WBBlue tags).
    # Present on X-Processor 5 JPEGs; blank on older sensors (RAF-only there).
    measured_wb_red: str = ""
    measured_wb_green: str = ""
    measured_wb_blue: str = ""
    highlight_tone: str = ""
    shadow_tone: str = ""
    color: str = ""
    sharpness: str = ""
    noise_reduction: str = ""
    clarity: str = ""
    color_chrome_effect: str = ""
    color_chrome_fx_blue: str = ""
    grain_effect_roughness: str = ""
    grain_effect_size: str = ""
    bw_adjustment: str = ""
    bw_magenta_green: str = ""
    d_range_priority: str = ""
    d_range_priority_auto: str = ""
    auto_dynamic_range: str = ""

    # Autofocus settings (FujiFilm group, stored on FujifilmExif)
    af_mode: str = ""
    focus_pixel: str = ""
    af_s_priority: str = ""
    af_c_priority: str = ""
    focus_mode_2: str = ""
    pre_af: str = ""
    af_area_mode: str = ""
    af_area_point_size: str = ""
    af_area_zone_size: str = ""
    af_c_setting: str = ""
    af_c_tracking_sensitivity: str = ""
    af_c_speed_tracking_sensitivity: str = ""
    af_c_zone_area_switching: str = ""

    # Drive / flash / stabilization (FujiFilm group, stored on FujifilmExif)
    slow_sync: str = ""
    auto_bracketing: str = ""
    drive_speed: str = ""
    crop_mode: str = ""
    flicker_reduction: str = ""

    # Shot metadata (FujiFilm group, stored on FujifilmExif)
    sequence_number: str = ""
    exposure_count: str = ""
    image_generation: str = ""
    image_count: str = ""
    scene_recognition: str = ""

    # Warnings / status (FujiFilm group, stored on FujifilmExif)
    blur_warning: str = ""
    focus_warning: str = ""
    exposure_warning: str = ""

    # Lens info (FujiFilm group, stored on FujifilmExif)
    min_focal_length: str = ""
    max_focal_length: str = ""
    max_aperture_at_min_focal: str = ""
    max_aperture_at_max_focal: str = ""

    # Camera hardware info (FujiFilm group, stored on FujifilmExif)
    version: str = ""
    internal_serial_number: str = ""
    fuji_model: str = ""
    fuji_model_2: str = ""

    # Face detection (FujiFilm group, stored on FujifilmExif)
    faces_detected: str = ""
    num_face_elements: str = ""
    face_element_positions: str = ""
    face_element_selected: str = ""
    face_element_types: str = ""
    face_positions: str = ""


@attrs.frozen
class ImageRecipeData:
    """
    A photo's embedded camera recipe, serialised for the gallery and image
    detail templates.

    Mirrors the ``FujifilmRecipe`` model fields those templates read, so the
    view never hands the ORM instance to a template. Unlike
    ``FujifilmRecipeData`` (the decode target) it carries no validators and the
    graded fields keep the model's ``Decimal | None`` type for display.
    """

    name: str
    film_simulation: str
    dynamic_range: str
    d_range_priority: str
    grain_roughness: str
    grain_size: str
    color_chrome_effect: str
    color_chrome_fx_blue: str
    white_balance: str
    white_balance_red: int
    white_balance_blue: int
    highlight: Decimal | None
    shadow: Decimal | None
    color: Decimal | None
    sharpness: Decimal | None
    high_iso_nr: Decimal | None
    clarity: Decimal | None
    monochromatic_color_warm_cool: Decimal | None
    monochromatic_color_magenta_green: Decimal | None


@attrs.frozen
class ImageEmbeddedExifData:
    """
    The subset of a photo's stored EXIF the image detail panel displays.

    Mirrors the ``FujifilmExif`` model fields the detail template reads. A
    projection for display, separate from ``ImageExifData``, which is the
    exiftool-read object the recipe decode consumes.
    """

    af_area_mode: str
    af_mode: str
    blur_warning: str
    faces_detected: str
    flicker_reduction: str
    focus_warning: str
    fuji_model: str
    image_generation: str
    internal_serial_number: str
    max_focal_length: str
    min_focal_length: str
    scene_recognition: str


@attrs.frozen
class ImageData:
    """
    A gallery image serialised for templates, so no ORM instance reaches HTML.

    ``fujifilm_exif`` is populated only where the template needs it (the image
    detail panel); the gallery grid leaves it ``None`` so the page does not load
    EXIF it never renders.
    """

    id: int
    rating: int
    filename: str
    filepath: str
    taken_at: datetime | None
    camera_make: str
    camera_model: str
    iso: str
    aperture: str
    shutter_speed: str
    focal_length: str
    exposure_compensation: str
    quality: str
    flash_mode: str
    flash_exposure_comp: str
    focus_mode: str
    shutter_type: str
    lens_modulation_optimizer: str
    picture_mode: str
    drive_mode: str
    image_stabilization: str
    fujifilm_recipe_id: int | None
    fujifilm_recipe: ImageRecipeData | None
    fujifilm_exif: ImageEmbeddedExifData | None

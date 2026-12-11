import attrs
import enum
import hashlib
import mimetypes
import os
import re
from collections.abc import Mapping, Sequence
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

from django.core import exceptions as django_exceptions
from django.db.models import Count
from django.db.models.functions import TruncWeek, TruncMonth, TruncYear

from src.data import models
from src.data.camera import constants as camera_constants
from src.domain.images import custom_wb
from src.domain.images import dataclasses as image_dataclasses
from src.domain.recipes import dataclasses as recipe_dataclasses
from src.domain.recipes import filter_queries
from src.domain.images import recipe_values
from src.domain.recipes import constants as recipe_constants
from src.domain.recipes import normalization as recipe_normalization
from src.domain.settings import queries as settings_queries

class ImageNotFound(Exception):
    """
    Raised when no DB record matches the given image file.
    """


class AmbiguousImageMatch(Exception):
    """
    Raised when multiple DB records match the given image file.
    """


@attrs.frozen
class NoFilmSimulationError(Exception):
    """
    Raised when an image has no film simulation in its EXIF data.
    """

    image_path: str = ""


EXIFTOOL_FIELD_MAP = {
    # Standard fields (non-FujiFilm group)
    "Make": "camera_make",
    "Camera Model Name": "camera_model",
    "ISO": "iso",
    "Exposure Compensation": "exposure_compensation",
    "Date/Time Original": "date_taken",
    "F Number": "aperture",
    "Exposure Time": "shutter_speed",
    "Focal Length": "focal_length",

    # Shooting settings (FujiFilm group, stored on Image)
    "Quality": "quality",
    "Fuji Flash Mode": "flash_mode",
    "Flash Exposure Comp": "flash_exposure_comp",
    "Focus Mode": "focus_mode",
    "Shutter Type": "shutter_type",
    "Lens Modulation Optimizer": "lens_modulation_optimizer",
    "Picture Mode": "picture_mode",
    "Drive Mode": "drive_mode",
    "Image Stabilization": "image_stabilization",

    # Creative / recipe settings (FujiFilm group, stored on FujifilmExif)
    "Film Mode": "film_simulation",
    "Dynamic Range": "dynamic_range",
    "Dynamic Range Setting": "dynamic_range_setting",
    "Development Dynamic Range": "development_dynamic_range",
    "White Balance": "white_balance",
    "White Balance Fine Tune": "white_balance_fine_tune",
    "Color Temperature": "color_temperature",
    "WB Red": "measured_wb_red",
    "WB Green": "measured_wb_green",
    "WB Blue": "measured_wb_blue",
    "Highlight Tone": "highlight_tone",
    "Shadow Tone": "shadow_tone",
    "Saturation": "color",
    "Sharpness": "sharpness",
    "Noise Reduction": "noise_reduction",
    "Clarity": "clarity",
    "Color Chrome Effect": "color_chrome_effect",
    "Color Chrome FX Blue": "color_chrome_fx_blue",
    "Grain Effect Roughness": "grain_effect_roughness",
    "Grain Effect Size": "grain_effect_size",
    "BW Adjustment": "bw_adjustment",
    "BW Magenta Green": "bw_magenta_green",
    "D Range Priority": "d_range_priority",
    "D Range Priority Auto": "d_range_priority_auto",
    "Auto Dynamic Range": "auto_dynamic_range",

    # Autofocus settings (FujiFilm group, stored on FujifilmExif)
    "AF Mode": "af_mode",
    "Focus Pixel": "focus_pixel",
    "AF-S Priority": "af_s_priority",
    "AF-C Priority": "af_c_priority",
    "Focus Mode 2": "focus_mode_2",
    "Pre AF": "pre_af",
    "AF Area Mode": "af_area_mode",
    "AF Area Point Size": "af_area_point_size",
    "AF Area Zone Size": "af_area_zone_size",
    "AF-C Setting": "af_c_setting",
    "AF-C Tracking Sensitivity": "af_c_tracking_sensitivity",
    "AF-C Speed Tracking Sensitivity": "af_c_speed_tracking_sensitivity",
    "AF-C Zone Area Switching": "af_c_zone_area_switching",

    # Drive / flash / stabilization (FujiFilm group, stored on FujifilmExif)
    "Slow Sync": "slow_sync",
    "Auto Bracketing": "auto_bracketing",
    "Drive Speed": "drive_speed",
    "Crop Mode": "crop_mode",
    "Flicker Reduction": "flicker_reduction",

    # Shot metadata (FujiFilm group, stored on FujifilmExif)
    "Sequence Number": "sequence_number",
    "Exposure Count": "exposure_count",
    "Image Generation": "image_generation",
    "Image Count": "image_count",
    "Scene Recognition": "scene_recognition",

    # Warnings / status (FujiFilm group, stored on FujifilmExif)
    "Blur Warning": "blur_warning",
    "Focus Warning": "focus_warning",
    "Exposure Warning": "exposure_warning",

    # Lens info (FujiFilm group, stored on FujifilmExif)
    "Min Focal Length": "min_focal_length",
    "Max Focal Length": "max_focal_length",
    "Max Aperture At Min Focal": "max_aperture_at_min_focal",
    "Max Aperture At Max Focal": "max_aperture_at_max_focal",

    # Camera hardware info (FujiFilm group, stored on FujifilmExif)
    "Version": "version",
    "Internal Serial Number": "internal_serial_number",
    "Fuji Model": "fuji_model",
    "Fuji Model 2": "fuji_model_2",

    # Face detection (FujiFilm group, stored on FujifilmExif)
    "Faces Detected": "faces_detected",
    "Num Face Elements": "num_face_elements",
    "Face Element Positions": "face_element_positions",
    "Face Element Selected": "face_element_selected",
    "Face Element Types": "face_element_types",
    "Face Positions": "face_positions",
}

_EXIF_DATE_RE = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:([+-]\d{2}:\d{2}))?$"
)

_WB_FINE_TUNE_RE = re.compile(r"(Red|Blue)\s+([+-]?\d+)")

# Regex to strip the [Group] prefix added by exiftool -G1
# Group names can contain hyphens (e.g. XMP-crs), so use [^\]] instead of \w+.
_G1_PREFIX_RE = re.compile(r"^\[([^\]]+)\]\s+")

# When a field appears in multiple groups, use the value from this group.
# Default is FujiFilm; fields listed here override that default.
_DEFAULT_GROUP = "FujiFilm"
_GROUP_OVERRIDES = {
    "date_taken": "Composite",
    "aperture": "ExifIFD",
    "shutter_speed": "ExifIFD",
    "focal_length": "ExifIFD",
}


def parse_exif_date(*, value: str) -> datetime | None:
    """
    Parse an exiftool date string into a timezone-aware datetime.
    """
    m = _EXIF_DATE_RE.match(value.strip())
    if not m:
        return None
    year, month, day, hour, minute, second = (int(g) for g in m.groups()[:6])
    tz_str = m.group(7)
    if tz_str:
        sign = 1 if tz_str[0] == "+" else -1
        tz_h, tz_m = tz_str[1:].split(":")
        tz = timezone(timedelta(hours=sign * int(tz_h), minutes=sign * int(tz_m)))
    else:
        tz = timezone.utc
    return datetime(year, month, day, hour, minute, second, tzinfo=tz)


def _normalize_wb_fine_tune(*, raw: str) -> str:
    """
    Divide exiftool White Balance Fine Tune values by 20 to get camera values.
    """
    def _divide(m: re.Match[str]) -> str:
        return f"{m.group(1)} {int(m.group(2)) // 20:+d}"
    return _WB_FINE_TUNE_RE.sub(_divide, raw)


def read_image_exif(*, image_path: str) -> image_dataclasses.ImageExifData:
    """
    Run exiftool on the given image and return a dict of recipe-relevant fields.
    """
    result = subprocess.run(
        ["exiftool", "-a", "-G1", image_path],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"exiftool failed for {image_path}: {result.stderr}")

    # Collect all (group, value) occurrences per field
    all_values: dict[str, list[tuple[str, str]]] = {}
    for line in result.stdout.splitlines():
        m = _G1_PREFIX_RE.match(line)
        if not m:
            continue
        group = m.group(1)
        rest = line[m.end():]
        if ":" not in rest:
            continue
        key, _, val = rest.partition(":")
        key = key.strip()
        val = val.strip()
        if key in EXIFTOOL_FIELD_MAP:
            field = EXIFTOOL_FIELD_MAP[key]
            all_values.setdefault(field, []).append((group, val))

    metadata: dict[str, str] = {}
    for field, occurrences in all_values.items():
        preferred_group = _GROUP_OVERRIDES.get(field, _DEFAULT_GROUP)
        value = next((v for g, v in occurrences if g == preferred_group), occurrences[0][1])
        metadata[field] = value
    if "white_balance_fine_tune" in metadata:
        metadata["white_balance_fine_tune"] = _normalize_wb_fine_tune(
            raw=metadata["white_balance_fine_tune"]
        )
    if "shutter_speed" in metadata:
        metadata["shutter_speed"] = metadata["shutter_speed"] + "s"
    return image_dataclasses.ImageExifData(**metadata)


_MEASURED_CUSTOM_WHITE_BALANCES = frozenset({"Custom", "Custom2", "Custom3"})


def white_balance_values_from_exif(
    *, exif: image_dataclasses.ImageExifData, sensor: str
) -> tuple[str, int, int]:
    """
    Resolve the recipe's white balance and its red/blue shift from EXIF.

    Most modes pass through with the recorded fine-tune shift. A measured Custom
    mode has no portable value on its own: when the sensor has a conversion and
    the measured levels are present it becomes a Kelvin + shift recipe, and
    otherwise it raises so the import skips the image.

    :raises recipe_values.InvalidWhiteBalance: A measured Custom mode with no
        usable conversion, or a mode the decoder does not know.
    """
    red, blue = recipe_values.white_balance_fine_tune_from_exif(
        white_balance_fine_tune=exif.white_balance_fine_tune
    )
    if exif.white_balance in _MEASURED_CUSTOM_WHITE_BALANCES:
        recipe = _convert_measured_custom(exif=exif, sensor=sensor, fine_tune=(red, blue))
        return f"{recipe.kelvin}K", recipe.red_shift, recipe.blue_shift
    white_balance = recipe_values.white_balance_from_exif(
        white_balance=exif.white_balance, color_temperature=exif.color_temperature
    )
    return white_balance, red, blue


def _convert_measured_custom(
    *, exif: image_dataclasses.ImageExifData, sensor: str, fine_tune: tuple[int, int]
) -> custom_wb.CustomWbRecipe:
    # A Custom WB is convertible only when this sensor has a measured conversion
    # and the image carries the WB levels (older sensors keep them in the RAF, so
    # a JPEG has none); without both it stays unrepresentable and is skipped.
    conversion = custom_wb.get_custom_wb_conversion(sensor)
    measured = custom_wb.white_point_from_levels(
        red=exif.measured_wb_red, green=exif.measured_wb_green, blue=exif.measured_wb_blue
    )
    if conversion is None or measured is None:
        raise recipe_values.InvalidWhiteBalance(exif.white_balance)
    return conversion.convert(measured=measured, fine_tune=fine_tune)


def exif_to_recipe(*, exif: image_dataclasses.ImageExifData) -> recipe_dataclasses.FujifilmRecipeData:
    """
    Convert an ImageExifData instance to a FujifilmRecipeData.
    """
    film_simulation = recipe_values.film_simulation_from_exif(film_simulation=exif.film_simulation, color=exif.color).display_name
    is_mono = film_simulation in recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS
    d_range_priority = recipe_values.d_range_priority_from_exif(d_range_priority=exif.d_range_priority, d_range_priority_auto=exif.d_range_priority_auto)
    drp_active = d_range_priority.value != "Off"
    grain_roughness = exif.grain_effect_roughness
    # Resolve sensor from the EXIF "Camera Model Name" field. Unknown models
    # (third-party converters, very new releases, manually edited EXIF) leave
    # sensors empty rather than failing the import.
    sensor_name = camera_constants.CAMERA_TO_SENSOR.get(exif.camera_model, "")
    sensors: tuple[str, ...] = (sensor_name,) if sensor_name else ()
    white_balance, wb_red, wb_blue = white_balance_values_from_exif(exif=exif, sensor=sensor_name)
    return recipe_normalization.normalize_recipe_data(
        recipe_dataclasses.FujifilmRecipeData(
            film_simulation=film_simulation,
            d_range_priority=d_range_priority.value,
            grain_roughness=grain_roughness,
            color_chrome_effect=recipe_values.color_chrome_effect_from_exif(value=exif.color_chrome_effect).value,
            color_chrome_fx_blue=recipe_values.color_chrome_fx_blue_from_exif(value=exif.color_chrome_fx_blue).value,
            white_balance=white_balance,
            white_balance_red=wb_red,
            white_balance_blue=wb_blue,
            sharpness=recipe_values.sharpness_from_exif(sharpness=exif.sharpness),
            high_iso_nr=recipe_values.noise_reduction_from_exif(noise_reduction=exif.noise_reduction),
            clarity=recipe_values.clarity_from_exif(clarity=exif.clarity),
            dynamic_range=None if drp_active else recipe_values.dynamic_range_from_exif(dynamic_range_setting=exif.dynamic_range_setting, development_dynamic_range=exif.development_dynamic_range),
            grain_size=None if grain_roughness == "Off" else exif.grain_effect_size,
            highlight=None if drp_active else recipe_values.highlight_from_exif(highlight_tone=exif.highlight_tone),
            shadow=None if drp_active else recipe_values.shadow_from_exif(shadow_tone=exif.shadow_tone),
            color=None if is_mono else recipe_values.color_from_exif(color=exif.color),
            monochromatic_color_warm_cool=recipe_values.monochromatic_color_from_exif(value=exif.bw_adjustment) if is_mono else None,
            monochromatic_color_magenta_green=recipe_values.monochromatic_color_from_exif(value=exif.bw_magenta_green) if is_mono else None,
            sensors=sensors,
        )
    )


def compute_content_hash(*, image_path: str) -> str:
    """
    Return the SHA-256 hex digest of the file's bytes.
    """
    digest = hashlib.sha256()
    with open(image_path, "rb") as image_file:
        for chunk in iter(lambda: image_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _by_content_hash(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(content_hash=compute_content_hash(image_path=image_path))


def _by_filepath(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(filepath=image_path)


def _by_filename_and_date(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(filename=filename, taken_at=date_taken)


def _by_date_film_and_wb(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(
        taken_at=date_taken,
        fujifilm_exif__film_simulation=exif.film_simulation,
        fujifilm_exif__white_balance_fine_tune=exif.white_balance_fine_tune,
    )


def _by_date_and_image_count(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(taken_at=date_taken, fujifilm_exif__image_count=exif.image_count)


def _by_date_and_film_simulation(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(taken_at=date_taken, fujifilm_exif__film_simulation=exif.film_simulation)


def _by_date_only(*, exif: image_dataclasses.ImageExifData, filename: str, date_taken: datetime | None, image_path: str) -> models.Image:
    return models.Image.objects.get(taken_at=date_taken)


_LOOKUP_STRATEGIES = [
    _by_content_hash,
    _by_filepath,
    _by_filename_and_date,
    _by_date_and_image_count,
    _by_date_film_and_wb,
    # _by_date_and_film_simulation,
    # _by_date_only,
]


def find_image_for_path(*, image_path: str) -> models.Image:
    """
    Return the DB Image record that corresponds to the given image file.

    Strategies are tried in order; the first one that returns a unique match
    wins. To add a new strategy, append a function with the signature
    (exif, filename, date_taken, image_path) -> Image to _LOOKUP_STRATEGIES.

    Raises ImageNotFound if no strategy finds a match.
    Raises AmbiguousImageMatch if a strategy finds more than one match.
    """
    exif = read_image_exif(image_path=image_path)
    filename = Path(image_path).name
    date_taken = parse_exif_date(value=exif.date_taken) if exif.date_taken else None

    any_ambiguous = False
    for strategy in _LOOKUP_STRATEGIES:
        try:
            return strategy(exif=exif, filename=filename, date_taken=date_taken, image_path=image_path)
        except django_exceptions.ObjectDoesNotExist:
            continue
        except django_exceptions.MultipleObjectsReturned:
            any_ambiguous = True
            continue

    if any_ambiguous:
        raise AmbiguousImageMatch(image_path)
    raise ImageNotFound(image_path)


def find_existing_image_for_import(
    *,
    content_hash: str,
    filepath: str,
    exif: image_dataclasses.ImageExifData,
    taken_at: datetime | None,
    filename: str,
) -> models.Image | None:
    """
    Return the Image an import of *filepath* should resolve to, or None if new.

    Strategies are tried in order:
      1. content-hash match — the same file bytes are already stored;
      2. exact filepath match — a re-import, or a legacy row not yet hashed;
      3. EXIF bridge — an un-hashed legacy row whose file has moved, matched on
         (internal serial number, image count, taken_at, filename).

    The bridge only considers rows that have no content hash yet, so it stops
    matching once the catalog is fully hashed. ``filename`` is part of the
    bridge key so an original and its edited ``~N`` copy are never merged.
    """
    if content_hash:
        hashed_match = (
            models.Image.objects
            .filter(content_hash=content_hash)
            .order_by("id")
            .first()
        )
        if hashed_match is not None:
            return hashed_match

    try:
        return models.Image.objects.get(filepath=filepath)
    except models.Image.DoesNotExist:
        pass

    if exif.internal_serial_number and exif.image_count and taken_at is not None:
        return (
            models.Image.objects
            .filter(
                content_hash="",
                fujifilm_exif__internal_serial_number=exif.internal_serial_number,
                fujifilm_exif__image_count=exif.image_count,
                taken_at=taken_at,
                filename=filename,
            )
            .order_by("id")
            .first()
        )
    return None


def get_unhashed_image_ids() -> list[int]:
    """
    Return the ids of all images that have no content hash yet, oldest first.
    """
    return list(
        models.Image.objects
        .filter(content_hash="")
        .order_by("id")
        .values_list("id", flat=True)
    )


def find_image_by_content_hash(*, content_hash: str) -> models.Image | None:
    """
    Return the oldest image holding *content_hash*, or None if none does.
    """
    return (
        models.Image.objects
        .filter(content_hash=content_hash)
        .order_by("id")
        .first()
    )


def collect_image_paths(*, folder: str) -> list[str]:
    """
    Return absolute paths of all JPG files inside *folder* (recursively).

    Directories whose name matches a configured ignored prefix (see
    ``get_library_ignored_directory_prefixes``) are pruned from the walk
    wholesale: it never descends into them, so nothing inside is read, hashed,
    imported, or recorded as ignored. This keeps machine-generated junk such as
    Synology ``@eaDir`` thumbnail folders out of the scan entirely.

    The rest of the tree is walked every time. Directory mtimes are deliberately
    not used to skip anything: renaming a directory updates its parent's mtime
    and not its own, so a gated walk never revisits a renamed subtree, which
    would leave every image under it pointing at a path that no longer exists.
    The expensive part of an import (reading EXIF and hashing) is already avoided
    by diffing against the known catalog paths, so the walk costs little.

    :raises FileNotFoundError: If *folder* does not exist or is not a directory.
    """
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {folder}")

    prefixes = settings_queries.get_library_ignored_directory_prefixes()
    extensions = {".jpg", ".jpeg"}
    paths: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Mutate dirnames in place so os.walk skips the pruned subtrees. Rebinding
        # the name instead would be a silent no-op and descend into everything.
        dirnames[:] = [
            name
            for name in dirnames
            if not settings_queries.directory_name_is_ignored(name=name, prefixes=prefixes)
        ]
        for fname in filenames:
            if Path(fname).suffix.lower() in extensions:
                paths.append(os.path.join(dirpath, fname))

    paths.sort()
    return paths


def get_all_known_image_paths() -> frozenset[str]:
    """
    Return the filepath of every Image in the catalog as an immutable set.
    """
    return frozenset(models.Image.objects.values_list("filepath", flat=True))


def get_image_paths_under_folder(*, folder_path: str) -> frozenset[str]:
    """
    Return the filepath of every catalogued image stored under *folder_path*.

    Membership is decided by path prefix because Image has no foreign key to
    LibraryFolder. The separator is part of the prefix so that a folder named
    ``/Photos`` does not also claim ``/Photos-old``.

    Images imported from outside every registered library folder are never
    returned, which is what keeps them out of any prune.
    """
    prefix = folder_path.rstrip(os.sep) + os.sep
    return frozenset(
        models.Image.objects
        .filter(filepath__startswith=prefix)
        .values_list("filepath", flat=True)
    )


def _image_recipe_data(recipe: models.FujifilmRecipe) -> image_dataclasses.ImageRecipeData:
    return image_dataclasses.ImageRecipeData(
        name=recipe.name,
        film_simulation=recipe.film_simulation,
        dynamic_range=recipe.dynamic_range,
        d_range_priority=recipe.d_range_priority,
        grain_roughness=recipe.grain_roughness,
        grain_size=recipe.grain_size,
        color_chrome_effect=recipe.color_chrome_effect,
        color_chrome_fx_blue=recipe.color_chrome_fx_blue,
        white_balance=recipe.white_balance,
        white_balance_red=recipe.white_balance_red,
        white_balance_blue=recipe.white_balance_blue,
        highlight=recipe.highlight,
        shadow=recipe.shadow,
        color=recipe.color,
        sharpness=recipe.sharpness,
        high_iso_nr=recipe.high_iso_nr,
        clarity=recipe.clarity,
        monochromatic_color_warm_cool=recipe.monochromatic_color_warm_cool,
        monochromatic_color_magenta_green=recipe.monochromatic_color_magenta_green,
    )


def _image_embedded_exif_data(exif: models.FujifilmExif) -> image_dataclasses.ImageEmbeddedExifData:
    return image_dataclasses.ImageEmbeddedExifData(
        af_area_mode=exif.af_area_mode,
        af_mode=exif.af_mode,
        blur_warning=exif.blur_warning,
        faces_detected=exif.faces_detected,
        flicker_reduction=exif.flicker_reduction,
        focus_warning=exif.focus_warning,
        fuji_model=exif.fuji_model,
        image_generation=exif.image_generation,
        internal_serial_number=exif.internal_serial_number,
        max_focal_length=exif.max_focal_length,
        min_focal_length=exif.min_focal_length,
        scene_recognition=exif.scene_recognition,
    )


def image_data_from_model(image: models.Image, *, include_exif: bool) -> image_dataclasses.ImageData:
    """
    Serialise an Image into an ImageData value object for templates.

    The caller must have loaded ``fujifilm_recipe`` (and, when *include_exif* is
    true, ``fujifilm_exif``) with ``select_related`` so this does not run a
    query per image. *include_exif* is false for the gallery grid, which never
    renders EXIF, so that page does not join a table it does not use.
    """
    return image_dataclasses.ImageData(
        id=image.pk,
        rating=image.rating,
        filename=image.filename,
        filepath=image.filepath,
        taken_at=image.taken_at,
        camera_make=image.camera_make,
        camera_model=image.camera_model,
        iso=image.iso,
        aperture=image.aperture,
        shutter_speed=image.shutter_speed,
        focal_length=image.focal_length,
        exposure_compensation=image.exposure_compensation,
        quality=image.quality,
        flash_mode=image.flash_mode,
        flash_exposure_comp=image.flash_exposure_comp,
        focus_mode=image.focus_mode,
        shutter_type=image.shutter_type,
        lens_modulation_optimizer=image.lens_modulation_optimizer,
        picture_mode=image.picture_mode,
        drive_mode=image.drive_mode,
        image_stabilization=image.image_stabilization,
        fujifilm_recipe_id=image.fujifilm_recipe_id,
        fujifilm_recipe=(
            _image_recipe_data(image.fujifilm_recipe) if image.fujifilm_recipe is not None else None
        ),
        # ``include_exif`` is checked first so the gallery grid, which passes it
        # false, never touches the unselected ``fujifilm_exif`` relation.
        fujifilm_exif=(
            _image_embedded_exif_data(image.fujifilm_exif)
            if include_exif and image.fujifilm_exif is not None
            else None
        ),
    )


@attrs.frozen
class ImageDetailContext:
    image: image_dataclasses.ImageData
    prev_id: int | None
    next_id: int | None
    # The neighbours two steps away, used only to warm the cache so a quick run
    # of next/prev navigations stays ahead of the images it slides in.
    prev2_id: int | None
    next2_id: int | None
    is_monochromatic: bool


def get_image_detail(
    *,
    image_id: int,
    active_filters: Mapping[str, Sequence[str]],
    rating_first: bool,
) -> ImageDetailContext:
    """
    Fetch an image and its prev/next neighbours within the filtered image sequence.

    Raises:
        models.Image.DoesNotExist: If no image with *image_id* exists.
    """
    image = models.Image.objects.select_related("fujifilm_recipe", "fujifilm_exif").get(pk=image_id)

    qs = models.Image.objects.select_related("fujifilm_recipe")
    recipe_ids = active_filters.get("recipe_id", [])
    if recipe_ids:
        qs = qs.filter(fujifilm_recipe_id__in=recipe_ids)
    for field, _ in filter_queries.RECIPE_FILTER_FIELDS:
        values = active_filters.get(field, [])
        if values:
            qs = qs.filter(**{f"fujifilm_recipe__{field}__in": values})
    if rating_first:
        qs = qs.order_by("-rating", "-taken_at", "id")
    else:
        qs = qs.order_by("-taken_at", "id")

    ids = list(qs.values_list("id", flat=True))
    try:
        idx = ids.index(image_id)
    except ValueError:
        idx = -1

    recipe = image.fujifilm_recipe

    return ImageDetailContext(
        image=image_data_from_model(image, include_exif=True),
        prev_id=ids[idx - 1] if idx > 0 else None,
        next_id=ids[idx + 1] if idx < len(ids) - 1 else None,
        prev2_id=ids[idx - 2] if idx > 1 else None,
        next2_id=ids[idx + 2] if idx < len(ids) - 2 else None,
        is_monochromatic=(
            recipe is not None
            and recipe.film_simulation in recipe_constants.MONOCHROMATIC_FILM_SIMULATIONS
        ),
    )


@attrs.frozen
class RecipeImagePage:
    image_id: int
    prev_id: int | None
    next_id: int | None


def get_recipe_image_page(*, recipe_id: int, image_id: int) -> RecipeImagePage:
    """
    Return prev/next image IDs for *image_id* within a recipe's ordered sequence.

    Raises:
        models.Image.DoesNotExist: if *image_id* does not belong to *recipe_id*.
    """
    ids = get_images_for_recipe(recipe_id=recipe_id)
    if image_id not in ids:
        raise models.Image.DoesNotExist(f"Image {image_id} not in recipe {recipe_id}")
    idx = ids.index(image_id)
    return RecipeImagePage(
        image_id=image_id,
        prev_id=ids[idx - 1] if idx > 0 else None,
        next_id=ids[idx + 1] if idx < len(ids) - 1 else None,
    )


def get_images_for_recipe(*, recipe_id: int) -> list[int]:
    """
    Return image IDs belonging to a recipe, ordered by rating desc then taken_at desc.

    Images are ordered so the highest-rated, most-recent images appear first.
    A stable tiebreaker on ``id`` ensures consistent pagination across pages.
    """
    return list(
        models.Image.objects
        .filter(fujifilm_recipe_id=recipe_id)
        .order_by("-rating", "-taken_at", "id")
        .values_list("id", flat=True)
    )


def get_recipe_cover_candidate_ids(*, recipe_id: int, limit: int) -> list[int]:
    """
    Return up to *limit* image ids for a recipe's card-background picker, the
    highest-rated and most-recent first, with a stable tiebreak on id.
    """
    return list(
        models.Image.objects
        .filter(fujifilm_recipe_id=recipe_id)
        .order_by("-rating", "-taken_at", "id")
        .values_list("id", flat=True)[:limit]
    )


def get_images_by_ids(*, image_ids: Sequence[int]) -> list[models.Image]:
    """
    Return the Image rows for *image_ids* that exist, ordered by id.

    Ids with no matching row are simply absent from the result, so the caller
    can tell which were found by length or membership.
    """
    return list(models.Image.objects.filter(pk__in=image_ids).order_by("id"))


@attrs.frozen
class ImageFileNotFound(Exception):
    """Raised when an image's file is missing from disk."""

    image_id: int


@attrs.frozen
class ServableImageFile:
    path: Path
    content_type: str


def resolve_image_file(*, image: models.Image) -> ServableImageFile:
    """
    Return the on-disk path and content type for serving an image's file.

    :raises ImageFileNotFound: If the image's file is missing from disk.
    """
    path = Path(image.filepath)
    if not path.is_file():
        raise ImageFileNotFound(image_id=image.pk)
    content_type, _ = mimetypes.guess_type(image.filepath)
    return ServableImageFile(path=path, content_type=content_type or "image/jpeg")


class Duration(str, enum.Enum):
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


@attrs.frozen
class BucketCount:
    bucket: str
    bucket_dt: datetime
    count: int


@attrs.frozen
class RecipeImageDistribution:
    recipe_id: int
    buckets: tuple[BucketCount, ...]


_TRUNC_FN = {
    Duration.WEEK: TruncWeek,
    Duration.MONTH: TruncMonth,
    Duration.YEAR: TruncYear,
}


def _format_bucket_label(bucket: datetime, duration: Duration) -> str:
    if duration == Duration.WEEK:
        return bucket.strftime("W%V %b %y")
    if duration == Duration.YEAR:
        return bucket.strftime("%Y")
    return bucket.strftime("%b %y")


def get_number_images_aggregated_by(
    *,
    duration: Duration,
    recipe_ids: Sequence[int],
) -> tuple[RecipeImageDistribution, ...]:
    """
    Return per-recipe image counts bucketed by the given duration.
    """
    if not recipe_ids:
        return ()

    trunc_fn = _TRUNC_FN[duration]
    rows = (
        models.Image.objects
        .filter(fujifilm_recipe_id__in=recipe_ids, taken_at__isnull=False)
        .annotate(bucket=trunc_fn("taken_at"))
        .values("bucket", "fujifilm_recipe_id")
        .annotate(count=Count("id"))
        .order_by("bucket")
    )

    grouped: dict[int, list[BucketCount]] = {rid: [] for rid in recipe_ids}
    for row in rows:
        rid = row["fujifilm_recipe_id"]
        bucket_dt: datetime = row["bucket"]
        label = _format_bucket_label(bucket_dt, duration)
        grouped[rid].append(BucketCount(bucket=label, bucket_dt=bucket_dt, count=row["count"]))

    return tuple(
        RecipeImageDistribution(recipe_id=rid, buckets=tuple(grouped[rid]))
        for rid in recipe_ids
    )

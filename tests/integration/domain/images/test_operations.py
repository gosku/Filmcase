from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import attrs
import pytest

from src.data import models
from src.domain.images import events
from src.domain.images.dataclasses import ImageExifData
from src.domain.images.operations import NoFilmSimulationError, process_image
from src.domain.images.queries import read_image_exif
from src.domain.recipes.validation import InvalidFujifilmRecipeData

FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent.parent / "fixtures" / "images"
FIXTURE_IMAGE = str(FIXTURES_DIR / "XS107114.JPG")
XT5_CUSTOM_WB_IMAGE = str(FIXTURES_DIR / "xt5_custom2_wb.jpg")
RECIPE_FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent.parent / "fixtures" / "recipe"


@pytest.mark.django_db
class TestProcessImagePersistence:
    def test_creates_recipe_record(self, captured_logs):
        image = process_image(image_path=FIXTURE_IMAGE)
        assert isinstance(image, models.Image)
        assert image.pk is not None
        assert image.filename == "XS107114.JPG"
        assert image.filepath == FIXTURE_IMAGE

        # Standard image fields
        assert image.camera_make == "FUJIFILM"
        assert image.camera_model == "X-S10"
        assert image.quality == "FINE"
        assert image.flash_mode == "Not Attached"
        assert image.flash_exposure_comp == "0"
        assert image.focus_mode == "Auto"
        assert image.shutter_type == "Mechanical"
        assert image.lens_modulation_optimizer == "On"
        assert image.picture_mode == "Aperture-priority AE"
        assert image.drive_mode == "Single"
        assert image.iso == "640"
        assert image.exposure_compensation == "+0.33"
        assert image.taken_at == datetime(2025, 12, 31, 12, 23, 57, tzinfo=timezone(timedelta(hours=11)))

        assert image.fujifilm_exif is not None
        exif = image.fujifilm_exif

        # Creative / recipe fields
        assert exif.film_simulation == "Classic Negative"
        assert exif.dynamic_range == "Standard"
        assert exif.dynamic_range_setting == "Manual"
        assert exif.development_dynamic_range == "400"
        assert exif.white_balance == "Auto"
        assert exif.white_balance_fine_tune == "Red +3, Blue -5"
        assert exif.sharpness == "-1 (medium soft)"
        assert exif.noise_reduction == "-4 (weakest)"
        assert exif.clarity == "0"
        assert exif.color_chrome_effect == "Off"
        assert exif.color_chrome_fx_blue == "Strong"
        assert exif.grain_effect_roughness == "Off"
        assert exif.grain_effect_size == "Off"

        # Autofocus fields
        assert exif.af_mode == "Zone"
        assert exif.focus_pixel == "2249 1209"
        assert exif.af_s_priority == "Focus"
        assert exif.af_c_priority == "Release"
        assert exif.focus_mode_2 == "AF-S"
        assert exif.pre_af == "Off"
        assert exif.af_area_mode == "Zone"
        assert exif.af_area_point_size == "n/a"
        assert exif.af_area_zone_size == "3 x 3"
        assert exif.af_c_setting == "Set 1 (multi-purpose)"
        assert exif.af_c_tracking_sensitivity == "2"
        assert exif.af_c_speed_tracking_sensitivity == "0"
        assert exif.af_c_zone_area_switching == "Auto"

        # Drive / misc fields
        assert exif.slow_sync == "Off"
        assert exif.auto_bracketing == "Off"
        assert exif.drive_speed == "n/a"
        assert exif.crop_mode == "n/a"
        assert exif.flicker_reduction == "Off (0x0002)"

        # Shot metadata fields
        assert exif.sequence_number == "0"
        assert exif.exposure_count == "1"
        assert exif.image_generation == "Original Image"
        assert exif.image_count == "18069"

        # Warning fields
        assert exif.blur_warning == "None"
        assert exif.focus_warning == "Good"
        assert exif.exposure_warning == "Good"

        # Lens info fields
        assert exif.min_focal_length == "35"
        assert exif.max_focal_length == "35"
        assert exif.max_aperture_at_min_focal == "2"
        assert exif.max_aperture_at_max_focal == "2"

        # Camera hardware fields
        assert exif.version == "0130"
        assert exif.internal_serial_number == "FF02B6275695     Y56201 2020:12:02 C6B310316B40"
        assert exif.fuji_model == "X-S10_0100"
        assert exif.fuji_model_2 == "X-S10_0100"

        # Face detection fields
        assert exif.faces_detected == "0"
        assert exif.num_face_elements == "0"

        # FujifilmRecipe is created and linked
        assert image.fujifilm_recipe is not None
        recipe = image.fujifilm_recipe
        assert isinstance(recipe, models.FujifilmRecipe)
        assert recipe.film_simulation == "Classic Negative"
        assert recipe.grain_roughness == "Off"
        assert recipe.grain_size == "Off"
        assert recipe.color_chrome_effect == "Off"
        assert recipe.color_chrome_fx_blue == "Strong"
        assert recipe.white_balance == "Auto"
        assert recipe.white_balance_red == 3
        assert recipe.white_balance_blue == -5
        assert recipe.high_iso_nr == -4
        assert recipe.clarity == 0
        # Only one FujifilmRecipe record exists
        assert models.FujifilmRecipe.objects.count() == 1

        # Assert event was logged
        created_events = [e for e in captured_logs if e.get("event_type") == events.RECIPE_IMAGE_CREATED]
        assert len(created_events) == 1
        assert created_events[0]["filename"] == "XS107114.JPG"
        assert created_events[0]["film_simulation"] == "Classic Negative"
        assert created_events[0]["taken_at"] == "2025-12-31T12:23:57+11:00"
        assert created_events[0]["image_id"] == image.pk

    def test_persists_measured_custom_wb_levels(self):
        # No fixture JPEG carries the measured levels (older bodies keep them in
        # the RAF only), so the real EXIF is read and the levels are evolved onto
        # it. This checks the raw levels are stored on import, independent of the
        # Custom WB conversion, which only runs for Custom modes.
        metadata = attrs.evolve(
            read_image_exif(image_path=FIXTURE_IMAGE),
            measured_wb_red="556",
            measured_wb_green="302",
            measured_wb_blue="544",
        )

        with patch("src.domain.images.queries.read_image_exif", return_value=metadata):
            image = process_image(image_path=FIXTURE_IMAGE)

        exif = image.fujifilm_exif
        assert exif is not None
        assert exif.measured_wb_red == "556"
        assert exif.measured_wb_green == "302"
        assert exif.measured_wb_blue == "544"

    def test_updates_existing_record(self, captured_logs):
        image1 = process_image(image_path=FIXTURE_IMAGE)
        image2 = process_image(image_path=FIXTURE_IMAGE)

        assert image1.pk == image2.pk
        assert models.Image.objects.count() == 1

        # First call emits created, second call emits updated
        created_events = [e for e in captured_logs if e.get("event_type") == events.RECIPE_IMAGE_CREATED]
        assert len(created_events) == 1

        updated_events = [e for e in captured_logs if e.get("event_type") == events.RECIPE_IMAGE_UPDATED]
        assert len(updated_events) == 1
        assert updated_events[0]["image_id"] == image2.pk
        assert updated_events[0]["filename"] == "XS107114.JPG"
        assert updated_events[0]["film_simulation"] == "Classic Negative"
        assert updated_events[0]["taken_at"] == "2025-12-31T12:23:57+11:00"


@pytest.mark.django_db
class TestProcessImageMeasuredCustomWb:
    """A real X-Trans V Custom white balance recipifies end to end on import.

    An X-T5 Custom2 frame with measured levels 713/302/353 shot at Red +6,
    Blue -8. The X-Trans V conversion snaps the measured white point to 5000K on
    the sensor's locus and recovers the dialled shift, so the import produces a
    portable Kelvin recipe where older bodies would skip the image.
    """

    def test_converts_the_measurement_to_a_kelvin_recipe(self):
        image = process_image(image_path=XT5_CUSTOM_WB_IMAGE)

        assert image.camera_model == "X-T5"

        # The raw measurement is stored so the recipe can be re-derived later.
        exif = image.fujifilm_exif
        assert exif is not None
        assert exif.measured_wb_red == "713"
        assert exif.measured_wb_green == "302"
        assert exif.measured_wb_blue == "353"

        recipe = image.fujifilm_recipe
        assert recipe is not None
        assert recipe.film_simulation == "Classic Chrome"
        assert recipe.white_balance == "5000K"
        assert recipe.white_balance_red == 6
        assert recipe.white_balance_blue == -8


@pytest.mark.django_db
class TestHalfStepTonalValues:
    """
    Regression tests for half-step highlight/shadow values.

    The old _parse_numeric used round(float(s)) which rounded -1.5 → -2 and
    +0.5 → 0 when stored in the IntegerField.  After migrating to DecimalField
    and switching to Decimal(s), values must be preserved exactly.
    """

    def test_highlight_minus1_5_stored_without_rounding(self):
        image = process_image(image_path=str(RECIPE_FIXTURES_DIR / "highlight_minus1_5.jpg"))
        assert image.fujifilm_recipe.highlight == Decimal("-1.5")

    def test_shadow_minus0_5_stored_without_rounding(self):
        image = process_image(image_path=str(RECIPE_FIXTURES_DIR / "shadow_minus0_5.jpg"))
        assert image.fujifilm_recipe.shadow == Decimal("-0.5")

    def test_integer_highlight_still_works(self):
        image = process_image(image_path=str(RECIPE_FIXTURES_DIR / "highlight_plus2.jpg"))
        assert image.fujifilm_recipe.highlight == Decimal("2")


@pytest.mark.django_db
class TestProcessImageNoFilmSimulation:
    def test_raises_when_film_simulation_and_color_are_empty(self):
        """A Fujifilm image with no film simulation EXIF (e.g. a collage) must raise
        NoFilmSimulationError rather than an unhandled KeyError."""
        fujifilm_exif_without_film_sim = ImageExifData(camera_make="FUJIFILM", film_simulation="", color="")

        with patch("src.domain.images.queries.read_image_exif", return_value=fujifilm_exif_without_film_sim):
            with pytest.raises(NoFilmSimulationError):
                process_image(image_path="any/path.jpg")

        assert models.Image.objects.count() == 0


@pytest.mark.django_db
class TestProcessImageInvalidRecipeData:
    def test_raises_for_an_image_whose_color_the_camera_set(self):
        """The camera writes the sentinel 'Film Simulation' into Color when it, not
        the user, drives saturation. A colour simulation with no Color value cannot
        produce a valid recipe."""
        image_path = str(RECIPE_FIXTURES_DIR / "film_simulation_eterna.jpg")

        with pytest.raises(InvalidFujifilmRecipeData) as exc_info:
            process_image(image_path=image_path)

        assert exc_info.value.field == "color"
        assert exc_info.value.value is None

    def test_leaves_no_partial_rows_behind(self):
        """process_image is one transaction, so a rejected recipe must not leave the
        FujifilmExif row it creates before validation runs."""
        image_path = str(RECIPE_FIXTURES_DIR / "film_simulation_eterna.jpg")

        with pytest.raises(InvalidFujifilmRecipeData):
            process_image(image_path=image_path)

        assert models.Image.objects.count() == 0
        assert models.FujifilmExif.objects.count() == 0
        assert models.FujifilmRecipe.objects.count() == 0

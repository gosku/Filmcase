"""Unit tests for the measured Custom white-balance conversion.

CustomWbConversion.convert is pure (no DB, no files), so it is exercised here
directly against a small synthetic conversion rather than through the import
pipeline, which has no measured-Custom fixtures.
"""
from unittest.mock import patch

from src.domain.images import custom_wb


def _conversion(ratio_floor: float = 0.0) -> custom_wb.CustomWbConversion:
    # A toy sensor: three locus points (warmer light -> lower R/G, higher B/G)
    # and multiplicative shift tables where each step scales a ratio by 1.05.
    locus = (
        custom_wb.LocusPoint(kelvin=3000, white_point=custom_wb.WhitePoint(r_over_g=1.2, b_over_g=2.5)),
        custom_wb.LocusPoint(kelvin=5000, white_point=custom_wb.WhitePoint(r_over_g=1.8, b_over_g=1.6)),
        custom_wb.LocusPoint(kelvin=7000, white_point=custom_wb.WhitePoint(r_over_g=2.3, b_over_g=1.2)),
    )
    shift_table = {step: 1.05**step for step in range(-9, 10)}
    return custom_wb.CustomWbConversion(
        kelvin_locus=locus,
        red_shift_table=dict(shift_table),
        blue_shift_table=dict(shift_table),
        ratio_floor=ratio_floor,
    )


class TestCustomWbConversionConvert:
    def test_on_locus_measurement_recovers_the_recorded_shift(self) -> None:
        conversion = _conversion()
        anchor = conversion.kelvin_locus[1].white_point  # 5000K
        measured = custom_wb.WhitePoint(
            r_over_g=anchor.r_over_g * conversion.red_shift_table[2],
            b_over_g=anchor.b_over_g * conversion.blue_shift_table[-3],
        )

        result = conversion.convert(measured=measured, fine_tune=(2, -3))

        assert result == custom_wb.CustomWbRecipe(kelvin=5000, red_shift=2, blue_shift=-3)

    def test_zero_shift_on_locus_light_gives_no_shift(self) -> None:
        conversion = _conversion()
        anchor = conversion.kelvin_locus[2].white_point  # 7000K

        result = conversion.convert(measured=anchor, fine_tune=(0, 0))

        assert result == custom_wb.CustomWbRecipe(kelvin=7000, red_shift=0, blue_shift=0)

    def test_off_locus_light_folds_the_residual_into_the_shift(self) -> None:
        conversion = _conversion()
        anchor = conversion.kelvin_locus[1].white_point  # 5000K
        # A 0/0 Custom shot whose blue sits one grid step off the locus: a tint
        # the Kelvin curve cannot name, so it must come back as a blue shift.
        measured = custom_wb.WhitePoint(
            r_over_g=anchor.r_over_g,
            b_over_g=anchor.b_over_g * conversion.blue_shift_table[1],
        )

        result = conversion.convert(measured=measured, fine_tune=(0, 0))

        assert result == custom_wb.CustomWbRecipe(kelvin=5000, red_shift=0, blue_shift=1)

    def test_nearest_kelvin_picks_the_closest_locus_point(self) -> None:
        conversion = _conversion()
        measured = custom_wb.WhitePoint(r_over_g=1.25, b_over_g=2.45)  # near 3000K

        result = conversion.convert(measured=measured, fine_tune=(0, 0))

        assert result.kelvin == 3000

    def test_strong_negative_shift_clamps_to_the_ratio_floor(self) -> None:
        conversion = _conversion(ratio_floor=0.8)
        # blue_target would be 0.6/1.2 = 0.5, below the 0.8 floor, so it is
        # pinned to the floor (step -5) instead of the grid's -9 extreme.
        measured = custom_wb.WhitePoint(r_over_g=2.3, b_over_g=0.6)

        result = conversion.convert(measured=measured, fine_tune=(0, 0))

        assert result.kelvin == 7000
        assert result.red_shift == 0
        assert result.blue_shift == -5

    def test_shift_beyond_the_grid_clamps_to_the_extreme_step(self) -> None:
        conversion = _conversion()
        # red_target 5.0/2.3 exceeds the largest table multiplier, so it pins to
        # the grid's +9 step.
        measured = custom_wb.WhitePoint(r_over_g=5.0, b_over_g=1.2)

        result = conversion.convert(measured=measured, fine_tune=(0, 0))

        assert result.kelvin == 7000
        assert result.red_shift == 9
        assert result.blue_shift == 0


class TestGetCustomWbConversion:
    def test_unknown_sensor_has_no_conversion(self) -> None:
        assert custom_wb.get_custom_wb_conversion("X-Trans III") is None

    def test_returns_the_registered_conversion_for_a_sensor(self) -> None:
        conversion = _conversion()
        with patch.dict(custom_wb._CONVERSION_BY_SENSOR, {"X-Trans V": conversion}):
            assert custom_wb.get_custom_wb_conversion("X-Trans V") is conversion


class TestXTransVConversion:
    """The real X-Trans V conversion, checked against documented calibration frames."""

    def _convert(self, *, red: str, green: str, blue: str, fine_tune: tuple[int, int]) -> custom_wb.CustomWbRecipe:
        conversion = custom_wb.get_custom_wb_conversion("X-Trans V")
        assert conversion is not None
        measured = custom_wb.white_point_from_levels(red=red, green=green, blue=blue)
        assert measured is not None
        return conversion.convert(measured=measured, fine_tune=fine_tune)

    def test_custom2_frame_recovers_kelvin_and_recorded_shift(self) -> None:
        # Custom2 frame: levels 713/302/353 shot at Red +6, Blue -8.
        result = self._convert(red="713", green="302", blue="353", fine_tune=(6, -8))

        assert result == custom_wb.CustomWbRecipe(kelvin=5000, red_shift=6, blue_shift=-8)

    def test_custom3_zero_shift_frame_is_neutral(self) -> None:
        result = self._convert(red="555", green="302", blue="543", fine_tune=(0, 0))

        assert result == custom_wb.CustomWbRecipe(kelvin=5000, red_shift=0, blue_shift=0)

    def test_custom3_shifted_frame_keeps_the_same_base(self) -> None:
        # Same light as the 0/0 frame, dialled Red +4 Blue -5: same Kelvin, the
        # shift recovered.
        result = self._convert(red="628", green="302", blue="452", fine_tune=(4, -5))

        assert result == custom_wb.CustomWbRecipe(kelvin=5000, red_shift=4, blue_shift=-5)


class TestWhitePointFromLevels:
    def test_parses_levels_into_ratios(self) -> None:
        result = custom_wb.white_point_from_levels(red="713", green="302", blue="353")

        assert result == custom_wb.WhitePoint(r_over_g=713 / 302, b_over_g=353 / 302)

    def test_returns_none_when_a_level_is_blank(self) -> None:
        assert custom_wb.white_point_from_levels(red="", green="302", blue="353") is None

    def test_returns_none_when_green_is_zero(self) -> None:
        assert custom_wb.white_point_from_levels(red="713", green="0", blue="353") is None

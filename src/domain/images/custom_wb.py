"""
Convert a measured Custom white balance into a Kelvin + shift recipe.

A Fujifilm Custom white balance is a live measurement of the light, stored as
per-channel gains (the ``WBRed``/``WBGreen``/``WBBlue`` EXIF levels). It has no
portable recipe representation on its own, so on import such images are skipped.

This module converts that measurement into the portable form a recipe uses: a
Kelvin temperature plus a Red/Blue shift. The measurement is a brightness-
invariant 2D white point ``(R/G, B/G)``; Kelvin names a position along the
sensor's locus (a 1D curve through that plane) and the shift names the distance
off it. The numbers that describe a sensor's locus and how its shift grid scales
the ratios are per-sensor data, carried on a :class:`CustomWbConversion`; the
algorithm that uses them is the same for every sensor.

This is pure derivation: nothing here touches the database or publishes an event.
"""
from __future__ import annotations

from collections.abc import Mapping

import attrs


@attrs.frozen
class WhitePoint:
    """A brightness-invariant white point as the two channel ratios R/G and B/G."""

    r_over_g: float
    b_over_g: float


@attrs.frozen
class LocusPoint:
    """One Kelvin temperature and the white point the sensor records for it."""

    kelvin: int
    white_point: WhitePoint


@attrs.frozen
class CustomWbRecipe:
    """A measured Custom WB expressed as a Kelvin temperature and a Red/Blue shift."""

    kelvin: int
    red_shift: int
    blue_shift: int


@attrs.frozen
class CustomWbConversion:
    """
    The per-sensor data for converting a Custom WB, plus the conversion itself.

    ``kelvin_locus`` is the sensor's Kelvin curve: the white point it records at
    each temperature with no shift applied. ``red_shift_table`` and
    ``blue_shift_table`` map a shift step (-9..+9) to the multiplier it applies
    to that axis' ratio. ``ratio_floor`` is the lowest ratio multiplier the grid
    can reach (a strong negative shift clamps there), so a residual that would
    demand less is pinned to it.
    """

    kelvin_locus: tuple[LocusPoint, ...]
    red_shift_table: Mapping[int, float]
    blue_shift_table: Mapping[int, float]
    ratio_floor: float

    def convert(self, *, measured: WhitePoint, fine_tune: tuple[int, int]) -> CustomWbRecipe:
        """
        Convert a measured Custom white point into a Kelvin + shift recipe.

        The measurement already bakes in the shift the photographer dialled, so
        the recorded ``fine_tune`` is first divided back out to recover the
        light's own white point. The nearest Kelvin on the locus names that
        light; the shift is then whatever reproduces the original measurement
        from that Kelvin point, which for on-locus light is the recorded shift
        and for off-locus (greenish/magenta) light folds the leftover tint in.
        """
        base = self._base_white_point(measured=measured, fine_tune=fine_tune)
        anchor = self._nearest_locus_point(white_point=base)
        red_shift = self._nearest_step(
            table=self.red_shift_table,
            target=measured.r_over_g / anchor.white_point.r_over_g,
        )
        blue_shift = self._nearest_step(
            table=self.blue_shift_table,
            target=measured.b_over_g / anchor.white_point.b_over_g,
        )
        return CustomWbRecipe(kelvin=anchor.kelvin, red_shift=red_shift, blue_shift=blue_shift)

    def _base_white_point(self, *, measured: WhitePoint, fine_tune: tuple[int, int]) -> WhitePoint:
        # Dividing by the shift's multiplier removes the dialled shift, leaving
        # the light's own white point to pick the Kelvin from.
        red_step, blue_step = fine_tune
        return WhitePoint(
            r_over_g=measured.r_over_g / self.red_shift_table[red_step],
            b_over_g=measured.b_over_g / self.blue_shift_table[blue_step],
        )

    def _nearest_locus_point(self, *, white_point: WhitePoint) -> LocusPoint:
        # Squared Euclidean distance in the (R/G, B/G) plane; the square root is
        # unnecessary for a nearest-point comparison.
        def squared_distance(point: LocusPoint) -> float:
            d_red = point.white_point.r_over_g - white_point.r_over_g
            d_blue = point.white_point.b_over_g - white_point.b_over_g
            return d_red * d_red + d_blue * d_blue

        return min(self.kelvin_locus, key=squared_distance)

    def _nearest_step(self, *, table: Mapping[int, float], target: float) -> int:
        # The grid cannot push a ratio below its floor, so a smaller target is
        # pinned there before matching. The table's keys bound the result to the
        # +/-9 grid.
        clamped = max(target, self.ratio_floor)
        return min(table, key=lambda step: abs(table[step] - clamped))


def _locus_point(*, kelvin: int, red: int, green: int, blue: int) -> LocusPoint:
    """Build a locus point from a 0/0 calibration frame's channel levels."""
    return LocusPoint(kelvin=kelvin, white_point=WhitePoint(r_over_g=red / green, b_over_g=blue / green))


def _shift_table(*, reference_ratio: float, sweep: tuple[tuple[int, int, int], ...]) -> dict[int, float]:
    """
    Build a shift table (step -> ratio multiplier) from a single-axis sweep.

    Each sweep frame is (step, swept-channel level, green level); its multiplier
    is the frame's axis ratio over the 0/0 reference ratio. Step 0 is the
    reference frame itself, so it is seeded at 1.0.
    """
    table = {0: 1.0}
    for step, level, green in sweep:
        table[step] = (level / green) / reference_ratio
    return table


# --- X-Trans V -------------------------------------------------------------
#
# Measured from a 122-frame X-T5 lens-cap calibration series (issue #102): a
# Kelvin sweep at shift 0/0 for the locus, and Red and Blue shift sweeps at a
# fixed 5000K for the tables. The levels are the raw WBRed/WBGreen/WBBlue the
# JPEG carries, with the lowest channel pinned at 302.

# 0/0 frames: (kelvin, WBRed, WBGreen, WBBlue), ordered by temperature.
_X_TRANS_V_LOCUS_LEVELS: tuple[tuple[int, int, int, int], ...] = (
    (2500, 305, 302, 1016),
    (2510, 307, 302, 1010),
    (2600, 320, 302, 970),
    (2700, 334, 302, 926),
    (2840, 352, 302, 878),
    (3000, 374, 302, 823),
    (3100, 384, 302, 799),
    (3200, 395, 302, 776),
    (3340, 411, 302, 745),
    (3500, 424, 302, 721),
    (3730, 447, 302, 682),
    (4000, 470, 302, 648),
    (4240, 493, 302, 619),
    (4500, 519, 302, 586),
    (4740, 534, 302, 569),
    (5000, 556, 302, 544),
    (5010, 557, 302, 543),
    (5020, 557, 302, 542),
    (5050, 560, 302, 540),
    (5240, 572, 302, 526),
    (5500, 591, 302, 507),
    (5740, 609, 302, 489),
    (6000, 627, 302, 471),
    (6240, 641, 302, 457),
    (6500, 659, 302, 441),
    (6740, 674, 302, 427),
    (7000, 692, 302, 411),
    (7240, 706, 302, 399),
    (7500, 719, 302, 387),
    (7740, 730, 302, 377),
    (8000, 744, 302, 365),
    (8470, 766, 302, 347),
    (9000, 787, 302, 328),
    (9470, 806, 302, 312),
    (9990, 842, 308, 302),
    (10000, 842, 308, 302),
)

# 5000K, shift 0/0 reference frame: (WBRed, WBGreen, WBBlue).
_X_TRANS_V_REFERENCE: tuple[int, int, int] = (556, 302, 544)

# 5000K Red sweep, Blue held at 0: (step, WBRed, WBGreen).
_X_TRANS_V_RED_SWEEP: tuple[tuple[int, int, int], ...] = (
    (-9, 302, 303),
    (-8, 348, 302),
    (-7, 399, 302),
    (-6, 425, 302),
    (-5, 453, 302),
    (-4, 484, 302),
    (-3, 496, 302),
    (-2, 513, 302),
    (-1, 530, 302),
    (1, 570, 302),
    (2, 591, 302),
    (3, 610, 302),
    (4, 629, 302),
    (5, 674, 302),
    (6, 714, 302),
    (7, 769, 302),
    (8, 875, 302),
    (9, 1029, 302),
)

# 5000K Blue sweep, Red held at 0: (step, WBBlue, WBGreen).
_X_TRANS_V_BLUE_SWEEP: tuple[tuple[int, int, int], ...] = (
    (-9, 312, 302),
    (-8, 353, 302),
    (-7, 401, 302),
    (-6, 425, 302),
    (-5, 453, 302),
    (-4, 480, 302),
    (-3, 495, 302),
    (-2, 506, 302),
    (-1, 526, 302),
    (1, 553, 302),
    (2, 565, 302),
    (3, 582, 302),
    (4, 595, 302),
    (5, 621, 302),
    (6, 651, 302),
    (7, 679, 302),
    (8, 743, 302),
    (9, 815, 302),
)

_X_TRANS_V_RED_TABLE = _shift_table(
    reference_ratio=_X_TRANS_V_REFERENCE[0] / _X_TRANS_V_REFERENCE[1],
    sweep=_X_TRANS_V_RED_SWEEP,
)
_X_TRANS_V_BLUE_TABLE = _shift_table(
    reference_ratio=_X_TRANS_V_REFERENCE[2] / _X_TRANS_V_REFERENCE[1],
    sweep=_X_TRANS_V_BLUE_SWEEP,
)

_X_TRANS_V_CONVERSION = CustomWbConversion(
    kelvin_locus=tuple(
        _locus_point(kelvin=kelvin, red=red, green=green, blue=blue)
        for kelvin, red, green, blue in _X_TRANS_V_LOCUS_LEVELS
    ),
    red_shift_table=_X_TRANS_V_RED_TABLE,
    blue_shift_table=_X_TRANS_V_BLUE_TABLE,
    # The grid's lowest reachable multiplier (the strongest negative shift); a
    # residual demanding less than this is pinned here.
    ratio_floor=min(min(_X_TRANS_V_RED_TABLE.values()), min(_X_TRANS_V_BLUE_TABLE.values())),
)


# Per-sensor conversions, keyed on the CAMERA_TO_SENSOR label. A sensor absent
# here has no conversion, so its Custom WB images keep being skipped.
_CONVERSION_BY_SENSOR: Mapping[str, CustomWbConversion] = {
    "X-Trans V": _X_TRANS_V_CONVERSION,
}


def get_custom_wb_conversion(sensor: str) -> CustomWbConversion | None:
    """
    Return the Custom WB conversion for a sensor, or ``None`` if it has none.

    The import path resolves the sensor from the camera model and, when a
    conversion exists, converts a measured Custom WB rather than skipping it.
    """
    return _CONVERSION_BY_SENSOR.get(sensor)


def white_point_from_levels(*, red: str, green: str, blue: str) -> WhitePoint | None:
    """
    Parse the raw WBRed/WBGreen/WBBlue level strings into a white point.

    Returns ``None`` when a channel is absent or non-numeric (the normal case on
    sensors that keep the levels in the RAF only) or the green reference is zero,
    so the caller can fall back to skipping the image.
    """
    try:
        red_level = float(red)
        green_level = float(green)
        blue_level = float(blue)
    except ValueError:
        return None
    if green_level == 0.0:
        return None
    return WhitePoint(r_over_g=red_level / green_level, b_over_g=blue_level / green_level)

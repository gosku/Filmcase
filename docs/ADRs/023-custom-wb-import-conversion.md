# ADR 023: Custom white balance import conversion

**Status**: Accepted
**Date**: 2026-11-28

Relates to the camera strategy work in [ADR 021](021-camera-model-strategies.md)
and [ADR 022](022-xt2-backup-blob-strategy.md), and to the discussion on issue
#102. This records why a measured Custom white balance is converted to a recipe
on import by a per-sensor policy that is deliberately separate from the camera
push strategy, and why the first sensor implemented is X-Trans V.

---

## Context

A Fujifilm Custom white balance is a live measurement of the light, stored as
per-channel gains. The measurement surfaces in two forms: in the RAF as the
single `WB GRB Levels` composite (`G R B` order, a read-only FujiIFD tag), and
in X-Processor 5 (X-Trans V) JPEGs as the separate `WBRed`/`WBGreen`/`WBBlue`
MakerNote tags the camera writes natively. Earlier sensors (X-Trans IV and
older) keep the measurement in the RAF only. Unlike a preset or a Kelvin value a
Custom WB has no portable recipe representation, so on import these images
raised `InvalidWhiteBalance` and were skipped.

Issue #102 asked for these to be recipified. The measurement is a brightness-
invariant 2D white point `(R/G, B/G)`; Kelvin names a position along the
sensor's locus (a 1D curve through that plane) and a Red/Blue shift names the
distance off it. Mapping the one to the other needs per-sensor data: the
sensor's Kelvin locus and how its shift grid scales the ratios.

---

## Problem

Convert a measured Custom white balance into a Kelvin + shift recipe on import,
with the sensor-specific parts isolated from the common decode, and without
coupling an import concern to the camera push strategy.

---

## Decisions

### A per-sensor import policy, not a camera push strategy

The conversion lives in the images domain (`src/domain/images/custom_wb.py`),
resolved per sensor through the existing `CAMERA_TO_SENSOR` table that
`exif_to_recipe` already consults. It is not part of `CameraStrategy` /
`CameraProfile`.

The two are different axes. The push strategy writes *to* a camera and is keyed
per model (capabilities differ between bodies on one sensor). The Custom WB
conversion reads *from* an image and is keyed per sensor (the locus and shift
tables are a property of the sensor generation, not the body). Folding an import
concern into the push strategy would couple them on the wrong key and in the
wrong direction, so they stay apart.

### Common algorithm, per-sensor data

`CustomWbConversion` is a strategy object: it carries the per-sensor data (the
Kelvin locus and the Red/Blue shift tables) and a `convert` method shared by
every sensor. `convert` divides the recorded `WhiteBalanceFineTune` back out of
the measurement to recover the light's own white point, snaps that to the
nearest Kelvin on the locus, and expresses whatever reproduces the original
measurement as the Red/Blue shift.

### Off-locus light folds into the shift

For light that sits off the locus (a green or magenta tint Kelvin cannot name),
the leftover is folded into the Red/Blue shift, which spans the whole plane, so
the recipe reproduces the measured white point exactly. For on-locus light the
leftover is zero and the result is simply the nearest Kelvin plus the recorded
shift. A residual the grid cannot reach is clamped to its range and ratio floor.

### The levels are read from the JPEG MakerNote tags and persisted

Because the import pipeline is JPEG-only, the measurement is read from the
separate `WBRed`/`WBGreen`/`WBBlue` tags that X-Trans V writes into every JPEG,
not from the RAF-only `WB GRB Levels` composite. The three channel values are
stored on `FujifilmExif`, so a recipe can be re-derived from stored EXIF when a
sensor's tables improve, without re-reading the original files.

### X-Trans V is the first (and, for now, only) target

Trans V is the only sensor whose JPEGs carry the measurement, so it is the only
one where the conversion can run on a real import. Trans IV and older keep the
levels in the RAF only, so they stay out of scope until RAW import exists; and a
hypothetical newer Trans IV body that wrote the levels to JPEG would almost
certainly use the same MakerNote tags as Trans V, so no separate Trans IV
extraction is warranted. An earlier revision built the Trans IV composite path;
it was dropped because no JPEG carries that tag.

### No conversion means skip, unchanged

A sensor with no registered conversion, or an image with no measured levels,
still raises `InvalidWhiteBalance` and is skipped exactly as before. The
per-sensor registry starts empty; a sensor opts in only once its tables are
measured.

---

## Consequences

The conversion runs on real X-Trans V imports: a measured Custom white balance
is recipified instead of skipped.

The X-Trans V locus and shift tables were measured from a 122-frame X-T5
lens-cap calibration series contributed on #102 (a Kelvin sweep at shift 0/0 for
the locus, and Red and Blue shift sweeps at a fixed 5000K for the grid). The
maintainer's own body is an X-Trans IV (X-S10), which keeps the levels in the
RAF only and cannot produce Trans V data, so the tables came from an external
X-T5. On-locus light and ordinary shifts recover the dialled setting exactly;
only channel-saturated extremes (where a ratio hits the ~0.795 floor) land a
grid step or a locus point away. The shift tables appear shared across X-Trans
IV and V, so only the Kelvin locus is genuinely per-body.

Other sensors stay dormant until their own tables are measured. The camera push
strategies (ADR 021, ADR 022) are untouched.

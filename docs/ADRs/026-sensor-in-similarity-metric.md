# ADR 026 - Sensor in the recipe similarity metric

**Status**: Accepted
**Date**: 2026-12-24
**Partially supersedes**: [ADR 019](019-recipe-similarity-metric.md), whose "Excluded from the aesthetic distance" section kept `sensor_signature` / `sensors` out of the score, and [ADR 002](002-recipe-relationship-graph.md), whose graph Hamming distance did not count the sensor. This ADR brings the sensor into both the similarity score (one identity field) and the graph distance (one Hamming unit), and leaves the rest of ADR 019 and ADR 002 unchanged.

---

## Context

ADR 019 defines the similarity metric over a recipe's look fields and splits them into an identity round (the fields that set the ceiling) and an extras round. It deliberately excluded the sensor, with the note that it is "compatibility metadata, not a visual property. Best used as a filter, not a distance term."

That was the right call at the time: a recipe could carry several sensors, so its `sensor_signature` could be a mixed, comma-joined value like `x-trans iii,x-trans iv`. A distance over such a value is ambiguous, and the shared-sensor filter already let a viewer narrow the graph to one sensor.

[ADR 025](025-one-sensor-per-recipe.md) changed that: a recipe now carries at most one sensor, so `sensor_signature` is either a single canonical name (`x-trans v`) or empty. A single value is comparable by plain equality, with no join and no ambiguity.

## Problem

With the sensor excluded, two recipes that are identical in every look field but built for different sensors score a perfect `1.0`. They are indistinguishable to "most similar" ordering and to the graph neighbourhood, yet they are genuinely different recipes: ADR 025 settled that a look on two sensors is two recipes, because the white-balance and tone behaviour behind identical sliders is not the same across sensor generations (ADR 023).

Two consequences follow. The score should reflect that such a pair is very close but not the same, and the comparison breakdown should show the sensor, so that when the only difference between two recipes is the sensor the panel can still say what differs.

## Decisions

### Sensor is a binary field in the identity round

The sensor joins the identity round as one more field, weighted `SENSOR_WEIGHT`. Its distance is binary: `0.0` when the two signatures are equal, `1.0` when they are two distinct assigned signatures. The round combination is unchanged from ADR 019 (`final = identity * (A + B * extras)`); identity now simply has one more term.

The distance is binary rather than graded by generation. The requirement is only that an identical-look pair on different sensors not read as 100%. A generational ladder (adjacent X-Trans generations closer than distant or cross-family ones, across X-Trans I-V, GFX, Bayer and the rest) is more model than the need justifies and can be layered on later without changing this decision.

### An unassigned sensor is a wildcard, never a penalty

When either recipe has no sensor (an empty signature), the sensor field is dropped from both the numerator and the denominator of the identity round, exactly as ADR 019 section 4.6 drops a field with no value. It is not scored as a zero-distance match, which would dilute the other fields, nor as a difference.

An empty signature means "not stated", not "a specific other sensor". Penalising it would tank the score of every legacy or not-yet-assigned recipe against an assigned one. So an unassigned recipe can still reach `1.0` against an identical look, and only two recipes that each name a sensor, and name different ones, take the penalty.

### Weight stays a code constant

`SENSOR_WEIGHT` is a module constant (`1.0`), like the other per-field weights (`FILM_SIM_WEIGHT`, `IDENTITY_FIELD_WEIGHT`). Only the identity/extras round split (ADR 019's `A` / `B`) is runtime-tunable through django-constance. At `1.0` an otherwise-identical pair on different sensors scores about `0.88` for a colour recipe and `0.90` for a black-and-white one. Promoting the weight to a constance setting is a later option if runtime tuning is wanted.

### Show the sensor in the comparison breakdown

The graph comparison panel gains a Sensor row in its Basic group, built from each recipe's single sensor name (or "Not assigned"). It is flagged as a change only when both recipes have an assigned sensor and the two differ, the same condition that drives the penalty; both values are always shown. Without this row, a sensor-only difference would lower the score with nothing in the breakdown to explain it.

The sensor is not a recipe column, so it is injected separately rather than added to the field groups the panel builds from, and it carries its own sprite icon.

### Count the sensor in the graph distance too

The recipe graph (ADR 002) lays nodes out by Hamming distance: the number of fields that differ from the reference. The sensor was not among those fields, so two recipes identical in every setting but built for different sensors had distance `0` and rendered on top of each other, even though their closeness badge now reads below 100%.

`sensor_signature` is added to the Hamming field set, counting as one unit when it differs. Here it is compared as a plain value, **not** with the similarity metric's wildcard rule: an empty signature differs from an assigned one. Two reasons:

- The graph distance must stay a true metric. The spanning tree attaches each node to a parent on a shortest path using the triangle inequality, and the wildcard rule breaks it: an unassigned recipe would be zero distance from two recipes that are themselves one apart.
- The goal is that no two distinct recipes coincide. Distinct recipes always differ in a setting or in the signature (identical settings with the same signature cannot both exist, per ADR 025's unique constraint), so a plain comparison guarantees a non-zero distance between any two of them.

Because the sensor now contributes to distance, a hop that changes only the sensor is a real edge. The path-delta timeline (the hop-by-hop breakdown) surfaces the sensor change too, so such a hop is never drawn as an edge with nothing changed.

### One source of truth for both implementations

The pure-Python oracle and the database-side annotation both read `sensor_signature`, so they compute the same value; the cross-check tests enforce that parity. ADR 025's single-sensor rule is what makes equality on that one column correct.

---

## Consequences

1. **Identical-look, different-sensor pairs now score below `1.0`** (about `0.88` colour, `0.90` B&W at the default weight), so the graph and "most similar" ordering separate them instead of treating them as the same recipe.
2. **Unassigned recipes are unaffected.** The wildcard rule keeps their scores exactly as they were before this change, so no legacy data regresses.
3. **The near-match score is tunable only in code** for now, through `SENSOR_WEIGHT`. A runtime knob can be added later if needed.
4. **The rest of ADR 019 stands.** Only the exclusion of the sensor is reversed; the identity/extras structure, per-field distances and weights are unchanged, and the sensor is now part of the identity the panel's info popover describes.
5. **Same-look, different-sensor recipes no longer overlap in the graph.** They sit one ring apart instead of coinciding at distance `0`. One rare side effect: an identical look where one recipe has a sensor and the other has none is one Hamming unit apart yet scores 100% similar, because the score treats an unassigned sensor as a wildcard while the topology does not. The two numbers measure different things (edit distance versus aesthetic closeness).
6. **Visual sensor cues on recipe cards are out of scope.** Distinguishing recipes by sensor icon on cards and in the similar-recipes list is tracked as separate work.

---

## Diagrams

### Where the sensor enters the score

```mermaid
flowchart TD
    P["A recipe pair"] --> W{"Both recipes<br/>name a sensor?"}
    W -->|no, at least one empty| SKIP["Sensor dropped from the round<br/>(wildcard, no penalty)"]
    W -->|yes| E{"Same signature?"}
    E -->|yes| D0["distance 0.0"]
    E -->|no| D1["distance 1.0"]
    SKIP --> ID["Identity round<br/>(film sim, WB, tone, sensor...)"]
    D0 --> ID
    D1 --> ID
    ID --> F["final = identity * (A + B * extras)"]
```

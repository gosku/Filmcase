# ADR 025 - One sensor per recipe

**Status**: Accepted
**Date**: 2026-12-22
**Extends**: [ADR 007](007-normalize-recipe-data.md), whose normalisation and `sensor_signature` dedup this ADR narrows to a single sensor.

---

## Context

A recipe is deduplicated on its settings plus its `sensor_signature`: the lowercased,
sorted, comma-joined names of its attached sensors (ADR 007). The signature is part of the
recipe's `UniqueConstraint`, so two recipes with identical settings can only coexist when
their sensor sets differ.

Each imported image contributes exactly one sensor, resolved from its camera body through
`CAMERA_TO_SENSOR` (`src/domain/images/queries.py`). An image from an X-S10 resolves to
`X-Trans IV` and nothing else. The import path computes a single-sensor signature such as
`x-trans iv` and looks a recipe up by it.

Nothing in that path required a recipe to carry only one sensor. The recipe editor's
"Compatible Sensors" control is a multi-select, and earlier import behaviour could attach a
second sensor to an existing recipe. So a recipe could end up with a mixed signature like
`x-trans iii,x-trans iv`.

## Problem

A mixed signature is unreachable by import. An incoming image always carries one sensor, so
its signature is always a single name, which can never equal a comma-joined signature. When
a recipe's only match carries a mixed signature, the lookup misses it and the import creates
a brand new uni-sensor recipe for a look that already exists.

Reproduced against the live catalogue. Recipe 276 'Classic Chrome' carries the signature
`x-trans iii,x-trans iv` and holds 183 images, every one of them from an X-S10 (`X-Trans IV`):

```
recipe 276 'Classic Chrome'  sig='x-trans iii,x-trans iv'  images=183
  images by camera_model:  'X-S10' -> 'X-Trans IV'  n=183
```

The next X-Trans IV image with these exact settings computes signature `x-trans iv`, fails
to match recipe 276, and makes a second 'Classic Chrome'. The catalogue grows a duplicate on
every such import, and the two recipes split the sample images that belong together. The
`X-Trans III` half of recipe 276 is phantom: it is in the signature, but no image backs it.

The mixed signature is also a modelling error in its own right. A recipe is one camera
setting; "the same look on two sensors" is two recipes, because the white-balance and tone
behaviour behind identical sliders is not the same across sensor generations (ADR 023).
Carrying both under one row is what let the signature drift away from what the images say.

## Decisions

### One sensor per recipe

A recipe carries at most one sensor. `sensor_signature` is therefore either a single name or
empty (the no-sensor bucket kept for settings-only dedup, unchanged from ADR 007). This makes
every recipe reachable by import: the signature an image computes is exactly the signature of
the recipe it belongs to.

### Split existing data in a one-off migration

The fix for data already in every user's database ships as a data migration
(`0044_split_multi_sensor_recipes`), so it runs automatically under `manage.py migrate` when a
user runs `make update`. There is no manual step and no window in which the new code runs
against unsplit data.

The migration is self-contained: it reaches models through `apps.get_model` and inlines the
signature rule, the house style for data migrations (see ADR 007's `0032` seed), so a replay
reproduces the same result regardless of later code. It is a no-op on a fresh database,
because there is nothing to split.

For each recipe whose signature holds more than one sensor:

1. The target sensors are the attached sensors together with the sensors actually present
   among the recipe's images. No image is left without a home, and no attached sensor is
   silently dropped.
2. For each target sensor it gets-or-creates a recipe with the same settings and that single
   sensor's signature. When a uni-sensor recipe for that sensor already exists (the
   `UniqueConstraint` guarantees at most one), the images merge into it rather than colliding.
3. Each image moves to the recipe whose sensor matches the image's own camera. Images from an
   unknown camera, which resolve to no sensor, move to a no-sensor recipe rather than being
   discarded.
4. The cover image, version-line membership and provenance follow the images: the recipe that
   receives the original cover keeps it, the busiest clone inherits the original's version
   line while freshly created clones start their own, and a reused existing recipe keeps what
   it had.
5. The now-empty multi-sensor recipe is deleted.

### Create one recipe per attached sensor, even an empty one

A sensor attached with no backing images (the phantom `X-Trans III` on recipe 276) still
yields a recipe. The attachment is a deliberate statement that the look exists for that
sensor, and splitting it out keeps that statement rather than guessing it was a mistake. The
empty recipe simply has no sample images until one is imported, at which point import now
finds it instead of making yet another duplicate.

### Enforce at the application layer, not with a database constraint

Going forward, `set_recipe_sensors` rejects more than one sensor
(`MultipleSensorsNotAllowedError`), and the recipe editor offers a single choice instead of a
multi-select. No `CheckConstraint` is added. A constraint on a free-text signature column
would be awkward (it would have to forbid a comma), the single mutator is the only path that
writes the sensor set, and the import and dedup paths already pass a single sensor. The guard
at the mutator is the one barrier every writer goes through.

---

## Consequences

1. **Import stops producing duplicates.** Every recipe, including the once-phantom sensor
   halves, is now reachable by the single-sensor signature an image computes.
2. **The split is irreversible in practice.** The migration merges and deletes rows; a user
   who wants the old state restores a backup. `make update` should be run with a backup in
   hand, as any migration run is.
3. **A look shared across sensors is now several recipes.** This is the intended model, and it
   is what the recipe graph and the gallery's sensor filter (the shared-sensor-filter work)
   already assume, since both read one sensor per node.
4. **A split can create a recipe with no images.** It is hidden from the in-use sensor filter
   until an image lands on it, by the same "only sensors in use" rule that filter already
   applies, so it is not visible clutter.
5. **The multi-select editor becomes a single choice.** Existing single-sensor recipes are
   unaffected; a user can no longer mark one recipe as compatible with two sensors, and splits
   it into two recipes instead.

---

## Diagrams

### The bug: a mixed signature is unreachable, so import duplicates

```mermaid
flowchart TD
    R["Recipe 'Classic Chrome'<br/>signature 'x-trans iii,x-trans iv'<br/>183 images"]
    I["New image from X-S10<br/>(X-Trans IV), identical settings"]
    I --> S["Import computes<br/>signature 'x-trans iv'"]
    S --> Q{"A recipe with signature<br/>'x-trans iv' and these settings?"}
    R -.->|"mixed signature,<br/>never equals a single name"| Q
    Q -->|no match| N["Create a NEW uni-sensor recipe<br/>'Classic Chrome' (x-trans iv)"]
    N --> D["Duplicate: two recipes for<br/>one X-Trans IV look"]
```

### The fix: split by sensor, and future imports match

```mermaid
flowchart TD
    R["'Classic Chrome'<br/>signature 'x-trans iii,x-trans iv'<br/>183 images (all X-S10 / X-Trans IV)"]
    R -->|"split per sensor (migration 0044)"| A["'Classic Chrome' (x-trans iii)<br/>0 images"]
    R -->|"images routed by camera sensor"| B["'Classic Chrome' (x-trans iv)<br/>183 images + cover + version line"]
    R --> X["Original multi-sensor<br/>recipe deleted"]
    F["Future X-Trans IV import<br/>signature 'x-trans iv'"] -->|now matches| B
```

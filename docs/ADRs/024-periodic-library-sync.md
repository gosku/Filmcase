# ADR 024 — Periodic library sync

**Status**: Accepted
**Date**: 2026-12-03

---

## Context

ADR 010 added the Library and a **startup** sync; ADR 011 added a sync triggered when a folder
is added or its path changes, and a per-folder **Sync now**. All of these are one-shot: nothing
re-scans a registered folder once the app is running. A photo dropped into a watched folder, or
one deleted from it, stays invisible to the gallery until the next `make start`, folder re-save,
or manual sync.

ADR 011 explicitly left continuous detection out of scope. This ADR takes it up: how should the
catalog keep up with changes on disk on its own?

The app ships in two modes (ADR 003): **lite** (SQLite, no broker, work runs inline or in a
background thread) and **full / Docker** (PostgreSQL + Celery worker).

---

## Problem

Two questions:

1. **How are changes detected** — by watching the filesystem, or by re-scanning on a timer?
2. **If on a timer, what drives the clock**, and how is the interval made user-configurable like
   the rest of Preferences?

---

## Options considered

### Detection — filesystem watching vs scheduled re-scan

**Watching (rejected).** Native watch APIs (inotify / FSEvents / ReadDirectoryChangesW) differ
per OS, need a long-lived watcher process, and — decisively here — are unreliable on network
filesystems, which is the common deployment (photos on a NAS or a mounted share). A watcher would
still need a periodic scan as a fallback, so it is extra machinery on top of the thing that
actually has to exist.

**Scheduled re-scan (chosen).** Re-run the existing `sync_library` fan-out on an interval. It is
portable, reuses code that already handles per-folder runs, overlap (`SyncAlreadyInProgress`) and
pruning with the mass-removal guard, and behaves correctly on network filesystems. The feature is
then almost entirely a *trigger*.

### Scope — which install modes

The scheduler needs a long-lived process to be the clock. Full / Docker already run Celery, so a
Celery **beat** process fits. Lite has no broker or worker, and running a scheduler thread inside
the single web process is the anti-pattern beat exists to avoid (duplicate firing under multiple
workers, nothing running when the web process is down). So periodic sync is **full / Docker only**;
lite keeps **Sync now** and the `sync_library` command. The `django_celery_beat` app is installed
in both modes (its tables are inert when no beat runs).

### Scheduler mechanism — making the interval live-editable

The interval must be editable on Preferences and take effect without a restart, like every other
dynamic setting (constance, ADR-less convention: `CONSTANCE_DATABASE_CACHE_BACKEND = None` so each
process re-reads on use).

- **Static `CELERY_BEAT_SCHEDULE` (rejected).** Read once at beat startup; a Preferences change
  would do nothing until the beat process restarts. Inconsistent with every other setting.
- **In-task self-gating heartbeat (rejected).** A fixed fast beat tick plus a task that checks
  "has the interval elapsed?" avoids a dependency but needs its own last-run bookkeeping and makes
  the schedule implicit in task logic.
- **django-celery-beat `DatabaseScheduler` (chosen).** The schedule lives in the database as a
  single `PeriodicTask` + `IntervalSchedule`. Beat polls it, so editing the interval takes effect
  without a restart. A dependency and a few tables, in exchange for a schedule that is explicit,
  durable, and reconciled from the one source of truth.

---

## Decision

- **A single `PeriodicTask`** named `library-periodic-sync` runs the `library.periodic_sync`
  Celery task on an `IntervalSchedule`. Not one task per folder: the task fans out over all
  folders itself, exactly as `sync_library` already does.

- **Interval is a constance setting**, `LIBRARY_SYNC_INTERVAL_MINUTES`, on Preferences > Library,
  default **60**. **0 disables** the schedule (the row is kept but `enabled=False`, so re-enabling
  restores it). Saving Preferences reconciles the `PeriodicTask` to match, so the change is live.

- **Seeded by a data migration** (`0042`), so a normal `migrate` installs the schedule on every
  full, Docker and lite deployment with no startup seed step or race. The migration hardcodes the
  60-minute default (migrations must be deterministic and must not read constance); constance is
  the source of truth afterwards.

- **The task is pinned to the image-processing queue.** Beat dispatches by task name and may not
  have the task imported in its own process, so it cannot fall back to the queue declared on the
  task. The `PeriodicTask.queue` is set to `PROCESS_IMAGE_QUEUE` (in both the migration and the
  reconcile operation) so the message reaches a worker rather than the default queue nothing
  consumes.

- **Auto-prune.** The scheduled sync prunes like a manual one; the `LIBRARY_PRUNE_GUARD_*` guard
  still reports rather than applies a mass removal, so an unmounted drive does not empty the
  gallery unattended.

- **Beat runs as its own process**: a `celery_beat` compose service, a `beat` entrypoint case, and
  a `make beat` target for native dev. A single beat instance only, or the schedule fires twice.

---

## Consequences

- New dependency `django-celery-beat` (and its tables); `"django_celery_beat"` in `INSTALLED_APPS`.
- New `reconcile_periodic_sync_schedule` domain operation, `run_periodic_library_sync` and
  `apply_periodic_sync_interval` use cases, and a `library.periodic_sync` task. `update_app_settings`
  gains a schedule-reconcile step.
- New `celery_beat` service / `beat` entrypoint case / `make beat` target; `LIBRARY_SYNC_INTERVAL_MINUTES`
  in the compose env and `.env.example`.
- Lite installs are unchanged: no beat, no scheduled sync, manual paths intact.
- Deploying this needs the new `celery_beat` process started (and the worker restarted so it
  registers the new task) before scheduled syncs run.

---

## Interface layer

| Artifact | Location |
|---|---|
| Seed migration | `src/data/migrations/0042_seed_library_periodic_sync.py` |
| Schedule reconcile operation | `src/domain/library/scheduling.py` |
| Periodic sync use case | `src/application/usecases/library/run_periodic_library_sync.py` |
| Interval apply use case | `src/application/usecases/settings/apply_periodic_sync_interval.py` |
| Celery beat task | `periodic_library_sync_task` in `src/interfaces/tasks.py` |
| Setting | `LIBRARY_SYNC_INTERVAL_MINUTES` (constance, Preferences > Library) |
| Beat process | `celery_beat` compose service; `beat` entrypoint case; `make beat` |

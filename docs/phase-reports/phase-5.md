# Phase 5 Report — PDF viewer and annotation workspace

Date: 2026-11-29 · Branch: `feature/phase-5-workspace` (stacked on Phase 4) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 5. Decisions: [ADR 0005](../adr/0005-phase-5-workspace-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0006`) | `evaluation_sessions` (version, last batch id, last page, backend totals), `question_marks` (range, step, leaf-only, frozen after submit), append-only `question_mark_history`, `annotations` (client UUIDs, normalized JSON, soft delete, page bounds, frozen after submit). Forced RLS: teachers reach only sessions of their live assignments; admins read-only. `app.open_session()` is the only path that moves assignment, script and bundle to "in progress" |
| API | `POST /assignments/{id}/session` (open or resume: 5-minute signed URL, pages, structure, marks, annotations, read-only flag), `GET/PATCH /sessions/{id}` (resume page), `GET /sessions/{id}/annotations`, `PUT /sessions/{id}/annotations:batch`, `GET/PUT /sessions/{id}/marks`, `GET /sessions/{id}/history`. `If-Match` versioning, idempotent retries by `batch_id`, 409 `VERSION_CONFLICT` otherwise; strict annotation schema; backend-computed totals |
| Viewer | PDF.js (worker, loaded on demand). The original is downloaded once into memory and never written back. Pages are virtualized (only pages on or next to the screen render a canvas), page navigation (buttons, page box, PageUp/PageDown), zoom 50–300 % and fit width, `/Rotate` honoured, high-DPI rendering |
| Tools | Fabric.js layer per page: pen, pencil, highlighter (freehand brush), tick, cross, text comment, object eraser; colours; undo/redo (buttons, Ctrl+Z, Ctrl+Shift+Z/Ctrl+Y); single-key tool shortcuts. Fabric captures input only; the normalized model is the source of truth and every page is redrawn from it |
| Coordinates | All geometry is stored relative to the unrotated page in [0, 1]; sizes as fractions of page width. Conversions are pure functions (`geometry.ts`) |
| Autosave and offline | Batched sync (idle 2 s, at most 10 s), annotations then marks, each with `If-Match`; IndexedDB queue (memory fallback) survives reloads, crashes and lost connections; retries keep the same batch id with back-off; `online` triggers an immediate retry; flush on tab hide; leave warning while unsaved. Conflict banner offers discarding local changes and loading the latest |
| Resume | The session opens at the last viewed page; position saved (debounced) without changing the version |
| Marks panel | Question-wise entry (sub-questions, "not attempted", comment), live preview mirroring the backend engine (roll-up, best/first N, caps), per-mark validation (format, maximum, step), saved total from the server. Submission rules are Phase 6 |
| Teacher flow | Bundle page links each script to the workspace (Evaluate / Continue / View) |

## Test results (local, 2026-11-29)

```
Backend:    287 passed · ruff, ruff format, mypy --strict clean (embedded PostgreSQL 16)
Frontend:   133 passed · tsc -b, oxlint (deny warnings) clean · build OK · bundle secret scan clean
Playwright: 1 passed (Microsoft Edge, built app, API mocked at the network layer)
```

| Group | Covered |
|---|---|
| Geometry (unit) | round trip at zoom 0.5–3 and rotations 0/90/180/270; clamping; stroke thinning |
| Sync (unit) | batching, idempotent retry after a lost response, network retry with back-off, 409 stops syncing, validation error drops only the bad batch, edits during a flight wait for the next batch, IndexedDB restore after "tab closed" syncs once |
| Workspace (component) | marks preview and validation (invalid values never sent), add/undo/redo/erase synced by client id, text comment, restore from offline queue re-applies and re-sends, read-only session, conflict banner |
| Marks preview (unit) | sub-question roll-up, best-of-N, first-N, caps, unmarked leaves, step/maximum rules |
| Playwright drawing | real PDF.js + Fabric: pen stroke stored at the drawn normalized position, tick stamp, zoom to 150 % redraws at 1.5x, undo deletes on the server, reload restores |
| Backend | coordinate round trip, idempotent retry, conflicts, validation, cross-teacher isolation at API and RLS level, reassignment hides the old session, frozen sessions, database mark rules |

## Defects found and fixed in this phase

| ID | Defect | Fix |
|---|---|---|
| D-5-1 | IndexedDB queue test hung: fake timers also replaced `setImmediate`, which fake-indexeddb uses | fake only `setTimeout`/`clearTimeout`/`Date`; await flushes instead of timers |
| D-5-2 | Strokes landed ~100 px below the pen: the loading indicator above the pages disappeared after the PDF loaded and the pages moved under Fabric's cached offset | indicator is a non-reflowing overlay; Fabric's offset is refreshed on every pointer-down; covered by the Playwright test |

## Limitations

- Playwright runs locally against Edge; CI browser installation comes with the full suite
  (Phase 11), see ADR 0005 §8.
- Text comments are placed and deleted, not edited in place (delete and re-add).
- Pixel eraser remains V2 (docs/05).

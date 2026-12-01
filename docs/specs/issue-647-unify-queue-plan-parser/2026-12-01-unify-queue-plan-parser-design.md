# Design: Unify queue_io and plan_manager into one parser/writer

**Issue:** Hortora/soredium#647
**Branch:** issue-647-unify-queue-plan-parser
**Date:** 2026-12-01

## Problem

Three independent parsers exist for the same `.plan` file format:

| Module | Lines | Data model | Parse fidelity |
|--------|-------|-----------|----------------|
| `project/queue_io.py` | 517 | `Queue`/`QueueItem`/`QueueState` | Flat items only — drops epics, batches, tree structure |
| `work-slot/plan_manager.py` | 1984 | `PlanTree`/`QueueItem`/`IssueRef`/`LeafItem` | Full tree — epics, batches, tasks, sections |
| `project/plan_io.py` | 249 | `QueueItem`/`PlanState` | Minimal — `## State` fields + flat items |

Any read-through-queue_io → write-through-queue_io path silently drops
structure that plan_manager created. `write_queue()` always emits a fixed
flat format, losing batch headers, epic grouping, and section organisation.
#646 patched `close.py` to prefer plan_manager, but the structural problem
remains: other write callers (`scaffold.py`, `queue_home.py`,
`plan_manager.set-scale`) still use queue_io's lossy writer.

Three `QueueItem` classes with different fields make the codebase harder
to reason about and create a trap for any new code that picks the wrong one.

## Design

### Single parse pipeline

One parser (`plan_manager.parse_plan()`), one writer
(`plan_manager.rewrite_plan()` → `plan_io.write_plan()`), one flat view
(`plan_manager.flatten_leaves()`). No other code path reads or writes
`.plan` content.

### Module structure after

```
project/queue_path.py      — path resolution only (~80 lines)
project/queue_io.py        — facade + utilities (~200 lines)
project/plan_io.py         — atomic disk I/O (~180 lines)
work-slot/plan_manager.py  — THE parser + domain logic (~2000 lines)
```

### Import graph

```
              callers
             ↙      ↘
      queue_io    plan_manager
      (facade)    (parser+domain)
         ↓  ↘    ↗  ↓
   queue_path    plan_io
   (paths)       (disk I/O)
```

No circular imports. `queue_io → plan_manager` for parsing.
`plan_manager → queue_path` for path resolution.
`plan_manager → plan_io` for disk writes.

## Module changes

### project/queue_path.py (NEW)

Extracted from queue_io. Contains only path resolution:

- `queue_dir(workspace)` — resolves which directory holds the queue
- `area_root(path)` — finds the slot/clone directory containing path
- `root_queue_area(path)` — slot/clone whose root queue serves path
- `ROOT_QUEUE_MARKER` — constant `".plan-root"`

No domain logic, no parsing, no I/O beyond `Path.exists()` checks.

### project/queue_io.py (GUTTED → FACADE)

**Keeps:**
- `read_queue(workspace, exact=False)` — resolves path via `queue_path.queue_dir()`,
  calls `plan_manager.parse_plan()`, returns `PlanTree`
- `ensure_queue_file(workspace)` — file creation and `.queue` → `.plan` migration
- `validate_queue(workspace, queue, ...)` — health checks (adapted to work with PlanTree)
- `migrate_queue_to_plan(workspace)` — legacy migration
- Re-exports from `queue_path`: `queue_dir`, `area_root`, `root_queue_area`, `ROOT_QUEUE_MARKER`
- Re-exports from `plan_io`: `parse_covers`, `parse_covers_qualified`, `CoverRef`

**Removes:**
- The flat parser (regex matching, section walking, item construction)
- `write_queue()` — eliminated entirely, no lossy write path exists
- `Queue`, `QueueItem`, `QueueState` data classes
- `parse_covers()`, `parse_covers_qualified()`, `CoverRef` (moved to plan_io, re-exported)

### project/plan_io.py (TRIMMED)

**Keeps:**
- `write_plan(plan_path, content)` — atomic write with NotesStore awareness
- `write_fields(plan_path, updates)` — surgical field updates in `## State`
- `write_field(plan_path, field_name, value)` — single field update
- `_write_and_commit(path, content, what)` — NotesStore-aware atomic write
- `parse_covers(covers_str)` — covers string parsing (moved from queue_io)
- `parse_covers_qualified(covers_str)` — qualified covers parsing (moved from queue_io)
- `CoverRef` — qualified issue reference (moved from queue_io)
- `VALID_STATES` — allowed state values
- `update_lifecycle_fields(plan_path, state, ...)` — lifecycle state updates
- `copy_plan(src, dst)` — atomic copy
- `remove_plan(plan_path)` — deletion

**Removes:**
- `read_plan()` — duplicated by plan_manager.parse_plan()
- `QueueItem` — duplicated by plan_manager.QueueItem
- `PlanState` — duplicated by plan_manager.PlanTree
- `has_uncompleted_items()` — trivial filter on LeafItem list
- `read_field()` — callers use parse_plan() instead

**Note:** `parse_covers` and `CoverRef` already exist in both queue_io
and plan_io with identical implementations. After unification they live
in plan_io only; queue_io re-exports for backward compatibility.

### work-slot/plan_manager.py (ENHANCED)

**Keeps:** Everything — it is the authority.

**Gains:**
- `LeafItem` gains `scale: str` and `complexity: str` fields
- `flatten_leaves()` propagates scale/complexity from parent QueueItem to LeafItem
- `set-scale` CLI command uses own `parse_plan()`/`rewrite_plan()` instead of queue_io

**Removes:**
- Imports of `read_queue`, `write_queue` from queue_io
- Imports `queue_dir` from `queue_path` instead of `queue_io`

## Caller migration

### Write callers (4 files — the dangerous paths)

| Caller | Current write path | After |
|--------|-------------------|-------|
| `close.py` | Already uses plan_manager (patched in #646) | Remove residual `write_queue` import |
| `scaffold.py` | `queue_io.write_queue()` for initial `.plan` | `plan_manager.build_plan_content()` + `plan_io.write_plan()` |
| `queue_home.py` | `queue_io.write_queue()` for queue adoption | `plan_manager.rewrite_plan()` |
| `plan_manager.set-scale` | Internal `queue_io.read_queue()`/`write_queue()` | Own `parse_plan()`/`rewrite_plan()` |

### Read callers (14 files)

Most callers import `read_queue` from queue_io — that import stays valid
(facade). The type of `read_queue()`'s return value changes from `Queue`
to `PlanTree`. Callers that iterated `queue.items` now call
`flatten_leaves(tree)` to get `list[LeafItem]`.

| Impact level | Files | Change needed |
|-------------|-------|---------------|
| Signature only | ctx.py, work_state.py, work_health.py, work_progress.py, alignment.py, areas.py, branch_base.py, audit_work_end.py, wrap_orchestrator.py | `tree = read_queue(ws)` + `flatten_leaves(tree)` for items |
| Type imports | work_route.py | `Queue`/`QueueItem` → `PlanTree`/`LeafItem` from plan_manager |
| Import source | slot_lifecycle.py | `parse_covers_qualified` from plan_io instead of queue_io |
| No change | work.py, scope.py, migrate_to_notes.py | Only use path utilities (re-exported) |

### Queue method migration

`Queue` had domain methods. All have plan_manager equivalents:

| Queue method | Replacement |
|-------------|-------------|
| `active_item()` | `next((l for l in leaves if l.active), None)` |
| `complete_active()` | `plan_manager.mark_done(path, branch)` |
| `done_items()` | `[l for l in leaves if l.done_branch]` |
| `has_next()` | `any(not l.completed for l in leaves)` |
| `activate_next()` | `plan_manager.activate(path, ref)` |
| `set_status()` | `plan_io.write_field(path, 'status', value)` |

## Execution order

Each step is independently testable. Run the full test suite after each.

1. **Add scale/complexity to LeafItem** — extend `flatten_leaves()` to propagate them
2. **Fix plan_manager.set-scale** — use own parse/rewrite, remove queue_io dependency
3. **Extract queue_path.py** — move path utilities, update imports in queue_io and plan_manager
4. **Migrate scaffold.py** — use `build_plan_content()` + `plan_io.write_plan()`
5. **Migrate queue_home.py** — use `plan_manager.rewrite_plan()`
6. **Rewrite queue_io.read_queue()** — delegate to `parse_plan()`, return `PlanTree`
7. **Remove queue_io internals** — delete `Queue`, `QueueItem`, `QueueState`, `write_queue()`, flat parser
8. **Trim plan_io** — remove `read_plan()`, `QueueItem`, `PlanState`, `has_uncompleted_items()`
9. **Migrate caller imports** — update type imports across 14 read callers + ~25 test files
10. **Consolidate parse_covers** — keep in plan_io, re-export from queue_io

## Testing strategy

- **Roundtrip invariant:** every `.plan` fixture parses through the single
  pipeline and serialises back identically. Existing `test_queue_file_roundtrip.py`
  tests this; after unification the roundtrip is `parse_plan → rewrite_plan`
  with no second parser to diverge from.
- **Facade equivalence:** `read_queue()` returns the same data as
  `parse_plan()` for every test fixture — they are the same code path.
- **Write elimination:** no import of `write_queue` exists anywhere in the
  codebase after step 7. Enforced by grep in CI.
- **Path resolution unchanged:** `queue_dir()`, `area_root()`,
  `root_queue_area()` behaviour is identical before and after extraction.
  Existing `test_queue_home.py` and `test_queue_io.py` cover this.
- **LeafItem fields:** tests that check scale/complexity on old QueueItem
  verify via LeafItem after migration.

## Risks

- **Blast radius:** 18 production files + ~25 test files. Mitigated by
  the 10-step execution order — each step is independently testable.
- **Import weight:** plan_manager is 1984 lines with GitHub API calls.
  Read-only callers that imported lightweight queue_io now transitively
  pull in more. Mitigated: `read_queue()` stays in queue_io, plan_manager
  is imported lazily at call time, not at module load.
- **Re-export breakage:** callers importing `QueueItem` or `parse_covers`
  from queue_io must update imports. Mitigated: re-exports in queue_io
  for `queue_dir` and `parse_covers` provide backward compat; only
  `Queue`/`QueueItem`/`QueueState` require import changes.

## Protocols

- **a-read-never-writes:** queue_io.read_queue() remains read-only;
  it never migrates, converts, or rewrites files.
- **one-queue-per-area-never-synced:** queue_path.queue_dir() is the
  single authority for queue location. No change to this invariant.
- **externalised-scripts-require-tests:** queue_path.py ships with tests.
- **the-script-that-acts-records-it:** no new lifecycle actions; existing
  worktrace recording paths are unchanged.

## References

- Hortora/soredium#647 — this issue
- Hortora/soredium#646 — lossy round-trip truncation (predecessor)
- `project/queue_io.py` — the flat parser being gutted
- `work-slot/plan_manager.py` — the tree parser becoming authoritative
- `project/plan_io.py` — the atomic write layer being trimmed
- `docs/protocols/a-read-never-writes.md` — read path purity
- `docs/protocols/one-queue-per-area-never-synced.md` — queue location authority
- `docs/protocols/externalised-scripts-require-tests.md` — test requirement
- Commit a9882f4 — close.py patched to use plan_manager (#646 fix)
- Commit a3a813b — write_queue includes section headers (band-aid)

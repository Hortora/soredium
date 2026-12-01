# Decisions — #647 Unify queue_io and plan_manager

## D1: Facade approach

**Choice:** queue_io becomes a thin read-only facade over plan_manager
**Alternatives:**
- Delete queue_io entirely — clean break but 18 callers change imports, large blast radius
- New unified core module — most modular but most work, three modules become four
**Rationale:** queue_io is 80% path utilities + flat reads. Most callers just want `read_queue()` and `queue_dir()`. Keeping queue_io as a facade preserves imports for path utilities while routing all parsing through plan_manager.
**Trade-offs:** An extra indirection layer remains; callers could call plan_manager directly
**Sources:** project/queue_io.py, work-slot/plan_manager.py, Hortora/soredium#647
**Exploration:** quick
**Status:** captured

## D2: LeafItem as the flat read type

**Choice:** Callers that want flat items use `plan_manager.LeafItem` (with added scale/complexity fields)
**Alternatives:**
- Keep queue_io.QueueItem as facade type — no caller changes but maintains two types and adds a mapping layer
- Export plan_manager.QueueItem directly — full tree info available but callers must handle is_epic/children they don't need
**Rationale:** LeafItem already exists as the flattened view. It has parent_epic and batch for context. Adding scale/complexity makes it a superset of queue_io.QueueItem. One type for flat reads.
**Trade-offs:** Callers migrate from QueueItem to LeafItem (different field names for ref: str vs IssueRef)
**Sources:** plan_manager.LeafItem, queue_io.QueueItem (8 fields), plan_manager.QueueItem (12 fields)
**Exploration:** quick
**Status:** captured

## D3: Remove write_queue entirely

**Choice:** Delete `queue_io.write_queue()` — no lossy write path can exist
**Alternatives:**
- Error on call — RuntimeError('Use plan_manager') to catch missed callers, remove after tests pass
- Deprecation warning — warns then delegates, softer transition but keeps lossy path accessible
**Rationale:** Only 4 callers use write_queue: close.py (already patched), scaffold.py, queue_home.py, plan_manager.set-scale. All can migrate to plan_manager APIs. Removing eliminates the class of bug entirely.
**Trade-offs:** No gradual deprecation path — all write callers must migrate at once
**Sources:** Hortora/soredium#646 (the truncation bug), close.py patch at a9882f4
**Exploration:** quick
**Status:** captured

## D4: plan_io keeps low-level I/O, loses its parser

**Choice:** plan_io stays as the atomic write layer. Remove its QueueItem, PlanState, read_plan().
**Alternatives:**
- Absorb into plan_manager — one fewer module but plan_manager grows to ~2200 lines
- Leave unchanged — duplicate types remain unused but clutter
**Rationale:** Clean separation: plan_io = disk I/O (NotesStore-aware writes, field CRUD), plan_manager = domain logic. plan_io's read_plan/QueueItem/PlanState duplicate plan_manager's parser.
**Trade-offs:** plan_io's read_field() convenience is removed; callers use parse_plan() instead
**Depends on:** D1 (facade approach makes plan_manager the single parser)
**Sources:** project/plan_io.py (249 lines), plan_manager.rewrite_plan delegates to plan_io.write_plan
**Exploration:** quick
**Status:** captured

## D5: Extract queue_path.py to break circular import

**Choice:** Move queue_dir(), area_root(), root_queue_area(), ROOT_QUEUE_MARKER into new project/queue_path.py
**Alternatives:**
- Lazy import in queue_io — `from plan_manager import parse_plan` inside function body; hides dependency, IDE navigation worse
- Move path utils into plan_io — conceptual stretch, plan_io is about file I/O not path resolution
**Rationale:** Facade creates a cycle: queue_io → plan_manager → queue_io. Extracting path utilities (~80 lines) breaks it cleanly. Both modules import from queue_path; neither imports from each other.
**Trade-offs:** One new module; callers that import queue_dir from queue_io need re-export or import change
**Depends on:** D1 (facade creates the circular import that needs breaking)
**Sources:** queue_io.queue_dir (called by 10+ files), queue_io.area_root, queue_io.root_queue_area
**Exploration:** quick
**Status:** captured

# Reconciliation Audit — #686

Root-to-tip trace of `work.py main()` through every pre-pipeline gate,
classifying each decision point.

## Call path (in execution order)

```
main()
  1. fill_from_context(parse_args())     — resolve workspace/project/branch from ctx.py
  2. apply_clone_guard()                 — canonical repo of a clone family?
  3. sequence_branch_check()             — wrap/end: is the queue's branch checked out?
  4. apply_alignment()                   — project and workspace on the same branch?
  5. apply_move_on_gate()                — user responded to current_item_not_released
  6. apply_named_start_gate()            — user responded to another_item_active
  7. apply_branch_decision()             — user responded to branch_matches_no_open_item
  8. apply_route()                       — decide what pipeline to run
     ├─ level_before_queue_write()       — clone workspace catches up with canonical
     ├─ _named_start()                   — start issue_n=N queue manipulation
     └─ route()                          — work_route.route() pure routing
  9. sequence_preflight()                — wrap/end: scope, resume detection, blockers
 10. begin_run()                         — clear stale progress
 11. build_context()                     — construct WorkContext
 12. run_loop()                          — orchestrator engine: iterate steps
```

## Decision point inventory

### Gate 1: ctx.py resolution (`fill_from_context`)

| Point | Classification | Notes |
|-------|---------------|-------|
| `CURRENT_BRANCH` uses workspace branch, not project | **Wrong** | In a single-repo setup this is fine. In dual-repo, the workspace branch may be stale (the #684 workspace_stale pattern). ctx.py should report both; `work.py` already re-reads from both repos in alignment. Not a reconciliation target — ctx.py is read-only. |
| `BRANCH_MISMATCH` detection | **Informational** | Reported but not acted on by work.py — alignment.py does the real work. |

### Gate 2: `apply_clone_guard()` (work.py:162-212)

| Point | Classification | Notes |
|-------|---------------|-------|
| Work on canonical repo of clone-enabled family from base branch | **Genuine** | User must choose: open clone or stop. Correct — there is no single valid answer. |

### Gate 3: `sequence_branch_check()` (work.py:1518-1523)

| Point | Classification | Notes |
|-------|---------------|-------|
| wrap/end: queue's branch not checked out in either repo | **Genuine** | The user genuinely needs to fix this (checkout the branch or correct the queue). The ceremony can't proceed on the wrong branch. |

### Gate 4: `apply_alignment()` (work.py:215-283)

| Point | State | Classification | Notes |
|-------|-------|---------------|-------|
| `on_base` | — | n/a | No action needed. |
| `aligned` | — | n/a | No action needed. |
| `workspace_behind` | Repair | **Already mechanical** | #684. Workspace checks out project's branch. ✅ |
| `unrecorded_branch` | Repair | **Already mechanical** | Records the base. ✅ |
| `project_behind` (workspace on stale branch) | Repair | **Already mechanical** | #684. Workspace checks out base branch. ✅ |
| `project_behind` (workspace on queue's active branch) | Decision | **Genuine** | The queue says this branch is active. The user must decide. |
| `workspace_dirty` | Decision | **Genuine** | Real uncommitted changes block checkout. User must commit or stash. |
| `workspace_other` (workspace on a *different* feature branch) | Decision | **Partially mechanical** | #684 added `workspace_stale` handling in alignment.py for clean workspace on a non-queue branch. But the alignment module's current detection still returns `workspace_other` for the case where both repos are on different feature branches and the project is not on the base. See below. |
| `queue_mismatch` (repos aligned but queue names a different branch) | Decision | **Mechanical candidate** | When no active item exists: already returns `(args, [], False)` — routed past. When active item exists: decision. But if the checkout matches the active item's branch and the queue's `state.branch` field is simply stale (not updated after a transition), the fix is to update the field. |
| `detached` | Decision | **Genuine** | A rebase or bisect in progress. User must finish or abort it. |
| `unreadable` | Decision | **Genuine** | Repo path is wrong. |

### Gate 5-7: User response handlers

These are responses to prior decisions. Not reconciliation targets — they execute what the user chose.

### Gate 8: `apply_route()` → `work_route.route()` (work_route.py:76-192)

| Reason | Classification | Notes |
|--------|---------------|-------|
| `active_work` | n/a | Normal: continue the active item. |
| `active_item_not_started` | n/a | Normal: start the active item that has no branch yet. |
| `mark_done` (via `done` command) | n/a | Normal: mark item done. |
| `next_open_item` | n/a | Normal: start the next open item. |
| `paused_work` | n/a | Normal: resume paused branch. |
| `branch_item_activated` | n/a | Normal: activate and continue the branch's item. |
| `named_issue_already_started` | n/a | Re-routes to continue. |
| `stale_active_item` | Decision | **Mechanical** | Branch is stamped closed but item is still active. Only valid action: mark done and advance. The decision prompt says exactly this. |
| `item_never_started` | Decision | **Genuine** | User chose `done` on an item with no branch. Must start or defer. |
| `current_item_not_released` | Decision | **Genuine** (but dirty-check is **mechanical**) | When the project has uncommitted changes, it stops with "commit or stash" — that's correct. The 4-way decision (done/deferred/move_down/continue) for a clean active item is genuine. |
| `active_branch_not_checked_out` | Decision | **Mechanical candidate** | The active item has a branch, but neither repo is on it. For `continue`, the only sensible action is to check out that branch. For `start`/`next`, the user is asking to move on and shouldn't need to fix checkout first. |
| `on_completed_branch` | Decision | **Mechanical for `continue`** | #684 added auto-advance for `continue` on completed/finished branches. But `start`/`next` still get a decision. For `continue`, this is now handled. ✅ |
| `branch_matches_no_open_item` | Decision | **Genuine** | On a branch that doesn't match any open queue item. Ambiguous. |
| `branch_matches_several_items` | Decision | **Genuine** | Ambiguous — multiple items match. |
| `queue_empty` | Stop | n/a | Nothing to do. |
| `done_items_informational` | Stop | n/a | Only done items left. |
| `paused_items_all_closed` | Decision | **Mechanical** | All paused branches belong to closed items. Only valid action: clear the stack. |

### Gate 9: `sequence_preflight()` (work.py:1440-1515)

| Point | Classification | Notes |
|-------|---------------|-------|
| `active_branch_not_checked_out` (in wrap/end) | Decision | **Genuine** | Same as routing version but for ceremony — can't land the wrong branch. |
| `nothing_to_end` | Stop | n/a | No active/done items in the visible queue. |

### Gate 10: `begin_run()` (work.py:802-823)

| Point | Classification | Notes |
|-------|---------------|-------|
| Stale progress from previous run | **Already mechanical** | #685 fixed this. ✅ |

### Gate 11-12: `build_context()` / `run_loop()`

| Point | Classification | Notes |
|-------|---------------|-------|
| `.notes` on `notes` branch warning | **Wrong** | The `.notes` directory is a worktree on the orphan `notes` branch. This is correct state, not a warning. The issue mentions it but I found no warning in the current code — ctx.py's `notes_ok` check is clean. May have been fixed already or is a user-facing concern from topology.py output. |
| Lifecycle noise files (.work-progress, .wrap-log.jsonl) in dirty checks | **Already mechanical** | #684 excluded these from `_is_dirty()`. ✅ |

---

## Summary: reconcilable patterns

### Already fixed (by #684/#685)

1. ✅ `workspace_behind` — workspace checks out project's branch
2. ✅ `project_behind` (stale) — workspace returns to base
3. ✅ `workspace_stale` — workspace on old feature branch, project on queue's branch
4. ✅ Lifecycle noise exclusion from `_is_dirty()`
5. ✅ Auto-advance from completed/finished branches (continue only)
6. ✅ Stale progress surviving pipeline transitions

### New reconcilable patterns

| # | Pattern | Where | Current behavior | Reconciliation |
|---|---------|-------|-----------------|----------------|
| R1 | **stale_active_item** | `work_route.py:98-105` | Decision: "mark it done and advance" | Mechanical: mark done, advance. Only one valid answer. |
| R2 | **active_branch_not_checked_out** (continue) | `work_route.py:130-133` | Decision: "checkout active branch or start over" | Mechanical for `continue`: check out the branch. `start`/`next` still decide. |
| R3 | **paused_items_all_closed** | `work_route.py:171-175` | Decision: "clear the stack" | Mechanical: clear the stack, then re-route. |
| R4 | **queue_mismatch** (stale state.branch) | `alignment.py:92-94`, `work.py:250-259` | Decision when active item exists | Mechanical when checkout matches the active item's branch but state.branch is stale: update state.branch. |
| R5 | **workspace_other** (clean, project on queue's branch) | `alignment.py:111-112` | Decision: "project on X, workspace on Y" | Mechanical when workspace is clean and project is on the queue's active branch: check out project's branch in workspace. Already partially handled by #684's workspace_stale but only for `project_behind` — this handles the case where both are on different feature branches. |

### Genuine decisions (keep as-is)

| Pattern | Why genuine |
|---------|------------|
| `clone_guard` | Two valid actions |
| `workspace_dirty` | User has uncommitted changes |
| `current_item_not_released` | 4 valid choices |
| `item_never_started` | 2 valid choices |
| `branch_matches_no_open_item` | Ambiguous state |
| `branch_matches_several_items` | Ambiguous state |
| `detached` | User must finish in-progress operation |
| `project_behind` (queue's active branch) | Conflicts with active work |
| `active_branch_not_checked_out` (wrap/end) | Can't land wrong branch |

### Wrong / unnecessary

| Pattern | Why wrong | Action |
|---------|-----------|--------|
| `.notes` branch warning | `.notes` on orphan `notes` branch is correct state | Verify no false warning exists in current code; if found, remove |

## Reconciliation pass design

A new function `reconcile(args)` runs between `apply_alignment()` and
`apply_route()` in `main()`. It takes the args dict and returns
`(args, lines, stop)` — same signature as the other gates.

For each pattern:
1. Detect the condition
2. Fix it silently
3. Print one `RECONCILED=<pattern>` line (the LLM translates this to prose)
4. Return updated args

The pass is **idempotent**: running it twice changes nothing the second time.
It is **read-safe**: it only writes when the fix is unambiguous. Any ambiguity
falls through to the existing decision machinery.

### Implementation order

1. R1 (stale_active_item) — simplest; purely queue manipulation
2. R3 (paused_items_all_closed) — stack file manipulation
3. R4 (queue_mismatch) — state.branch update
4. R2 (active_branch_not_checked_out for continue) — git checkout
5. R5 (workspace_other with clean workspace) — git checkout

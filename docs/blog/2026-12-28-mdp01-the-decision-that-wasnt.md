---
layout: post
title: "The Decision That Wasn't"
date: 2026-12-28
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [work-lifecycle, alignment, routing, debugging]
---

# The Decision That Wasn't

The work pipeline has a habit of asking permission for things that have only one valid answer. A workspace repo left on a branch from three issues ago gets surfaced as a decision: "switch to the active branch, or start over from here?" The agent picks option 1, wastes forty tokens on the exchange, and moves on. Every time.

This session uncovered three instances of the same pattern and one genuinely different bug hiding behind the same symptom.

The first was in `alignment.py`. When the project repo is on the right branch and the workspace repo is on a stale feature branch, the detector returned `workspace_other` — a non-repairable state that triggers a decision prompt. But the fix is mechanical: check out the queue's branch. The workspace being stale is not ambiguous. We added `workspace_stale` as a repairable state and let the alignment repair handle it silently.

Except it didn't work. Slot 230 had `.work-progress` modified on disk — a file the pipeline itself creates — and `_is_dirty()` counted it as uncommitted work. The workspace looked dirty, so the detection fell through to `workspace_other` again. The fix was to exclude lifecycle noise (`.work-progress`, `.wrap-log.jsonl`) from the dirty check, same as `proj` and `wksp` symlinks are already excluded. Then stash the noise before switching branches, drop it after.

The second was in `work_route.py`. When you type `work continue` on a completed branch, the router stopped and asked "switch to the base branch?" — the only option in the list. One option is not a decision; it's a formality. We made `continue` on a completed branch auto-advance to the next open item without stopping.

The third was the one that matters most. In MVEL, the start pipeline ran for issue #730 — `resolve_issue`, `branch_name`, `brainstorm_offer` — and reported success. No branch was created. The pipeline completed having done nothing.

The root cause: `begin_run()` is supposed to clear progress when starting a new item. It lives at line 1714, after the routing loop at line 1702. But when routing returns a decision (like `on_completed_branch`), the function exits at line 1705 — before `begin_run` ever runs. All subsequent calls carry `step_done`, which triggered a bypass: `if args.get("step_done"): return False`. Progress from #619's start survived. The new start for #730 saw `create_branches=done` and skipped branch creation.

The fix was one line: remove the `step_done` bypass from `begin_run()`. The run key comparison already handles everything. Same incomplete run resumes. Different run clears. The bypass was premature optimisation that broke crash recovery's contract with pipeline transitions.

Four fixes, one principle: if there's only one valid answer, don't ask. File #686 captures the systemic version — a reconciliation pass that runs before routing and fixes every known misalignment pattern mechanically. The individual fixes work, but the class of problem will keep surfacing until the pipeline stops assuming clean state and starts ensuring it.

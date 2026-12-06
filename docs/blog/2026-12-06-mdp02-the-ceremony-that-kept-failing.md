---
layout: post
title: "The Ceremony That Kept Failing"
date: 2026-12-06
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [work-end, squash, pipeline, scaffold, queue]
---

# The Ceremony That Kept Failing

The worklog told the story: 28 failed ceremonies against 14 successful ones. Almost every `work end` stopped at `squash_review`, reported `ERROR=squash_review_needed`, and waited for a manual retry. The user ran `git-squash`, then re-ran `work end`. It stopped again — this time for `promotion_needed`. Another retry. Sometimes a third. Each retry cost a model turn, and before the `item_finished` guard was added, each one re-asked "is the item finished?" — which could mark another, unstarted item done.

The issue asked for `promote` as a new pipeline step. I looked at the code and the first thing I found was that promotion no longer exists. Artifacts go directly into `docs/` in the project repo now. The `promotion_needed` errors were from the old companion workspace model. So that half of the issue was already solved by an earlier design change — the worklog just hadn't caught up.

The real problem was squash review. `squash_review` was a mechanical step: it checked whether multi-commit branches had a squash review marker, and if not, it failed with an error code. The pipeline stopped. The LLM told the user, the user ran `git-squash`, the LLM re-ran `work end`, and the pipeline resumed from that step. Two model turns for one operation.

The fix splits the work into two steps. `auto_squash` runs first, mechanically. It classifies every branch's commit history: all `wip:` commits? One real commit plus noise (`chore:`, `style:`, `wip:`)? All `chore:`? Those are trivially squashable — `git reset --soft` to the base, recommit with the substantive message, record the review marker. Done silently, no LLM involvement.

What `auto_squash` can't handle — branches with mixed substantive commits, complex revert chains, things that need classification judgment — goes to `squash_review`, which is now a judgment step. The LLM reads the handler, invokes the `git-squash` skill on each branch, and reports back. The pipeline continues to `land` without a retry.

![work end pipeline before and after](images/work-end-squash-pipeline.svg)

While we were in the pipeline code, two other problems surfaced.

`scaffold.py` was silently destroying queues. When `work start #N` ran, scaffold created a fresh `.plan` for the new item, overwriting whatever was there — including done items waiting to land. A queue with three items appended by `plan_manager` would be replaced by a single-item plan, no warning. The fix is a guard: if a queue with items already exists, scaffold is skipped entirely. `work start` for the next item just updates the branch field.

The `work start #N` flow also needed rethinking. If #N was already in the queue but not at the top, it stayed where it was — the user typed `work start #42` and #42 was still fifth in line. Now it moves to the front of the open items, respecting done-item ordering. And when another item is active, the old options were `pause_current_then_start` or `continue_current`. The new gate offers three choices: start #N now and push the current item down, queue #N right after the current item so it's next, or ignore the start entirely.

Separately, I traced 13 `exit_1` events in the November worklog — `scope.py` crashing with an unhandled exception, producing exit code 1 with no `ERROR=` on stdout. The orchestrator recorded them as `exit_1` with no detail. A top-level `try/except` now catches these and prints `ERROR=scope_crash` with the exception type and message.

---
layout: post
title: "Stop Fixing Things Silently"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, state-management, assertions, reconciliation]
---

# Stop Fixing Things Silently

The lifecycle pipeline had four reconcilers that ran before every command. Each one detected a state inconsistency — a stamped branch with an active item, a stale queue field, a pause stack full of closed items — and silently fixed it. The fix was always correct. The problem was that it was invisible.

Here's how that played out in practice. Session A lands work, stamps a branch, but leaves the queue item marked active. Session A reports success. Session B starts, hits the inconsistency, reconciles it, and carries on. The user sees `RECONCILED=stale_active_item` in the transcript and has to work backward to figure out what went wrong. The session that caused the problem reported success. The session that found the problem fixed it without being asked.

I'd been living with this for weeks. The MVEL slot had a stale active item reconciled every session. The neocortex canonical was 49 commits ahead after a queue migration silently reconciled state that should never have been inconsistent in the first place. Soredium's own `_empty_branch_guard` was silently retried three times then skipped — it existed but didn't guard.

The pattern is a debugging trap: reconciliation hides problems in the session that caused them and surfaces them in the session that didn't.

## The Inversion

The fix is conceptually simple: stop fixing, start failing. The four reconciliation patterns become four assertions. Same detection logic — `reconcile.py` is unchanged, still pure functions that return what they found. But instead of `apply_reconciliation` executing side effects (marking items done, clearing stacks, updating state fields, checking out branches), `apply_state_assertions` stops the pipeline with `ASSERTION_FAILED=` and changes nothing.

![Before/after: reconciliation vs assertion](images/2026-12-31-reconcile-vs-assert.svg)

The four invariants:

- **active_item_not_stamped** — if an active item's branch is stamped closed, the session that stamped it failed to mark the item done
- **paused_branches_not_all_closed** — if every paused branch belongs to a closed item, the session that closed them should have cleared the stack
- **queue_branch_matches_checkout** — if the queue's branch field disagrees with the checkout, a transition updated one but not the other
- **active_branch_checked_out** — if `work continue` finds the checkout on the base branch but the queue says there's active work on a feature branch, something left the checkout behind

Each assertion error names what is inconsistent and what should have happened. The user can then fix it deliberately rather than having a machine silently paper over it.

## Where It Sits

The assertion gate runs fourth in `main()`, after alignment repair and before routing. Alignment repair stays — that's a different problem. Two repos disagreeing about which branch they're on is a mechanical misalignment that has exactly one correct resolution. State assertions are about the queue and its relationship to what's actually checked out. Those inconsistencies have history behind them, and the right fix depends on understanding that history.

![Gate position in work.py](images/2026-12-31-assertion-gate-position.svg)

We also added `work audit` — runs all four assertions and reports results without stopping. Informational only. If you want to check state without trying to work, `work audit` tells you what's wrong without attempting to fix it.

## The Review Catch

Claude caught something in the review: `run_audit` was computing `effective_branch = ""` when on main, while `apply_state_assertions` was passing the raw branch. The empty string caused `reconcile_active_not_checked_out` to bail out on its `if not branch` guard — meaning audit would report "passed" for a state that the actual pipeline would stop on. Same logic, different inputs, different answers. The kind of bug that only surfaces when you have two code paths doing the same thing with slightly different wiring.

The other fix was a duplicate `DETAIL=` key — per-assertion detail and the summary both used the same key name. Renamed the per-assertion lines to `ASSERTION_DETAIL=` so a consumer parsing the output can distinguish them.

## What This Changes

Reconciliation was comfortable. It made sessions feel smooth — state inconsistencies appeared and vanished between commands, never surfacing as problems. But that comfort came at the cost of visibility. Every silent fix was a session that reported success when it shouldn't have, and a future debugging session that had to untangle what actually happened.

Failing loudly in the right session is cheaper than debugging silently in the wrong one.

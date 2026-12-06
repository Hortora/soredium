---
layout: post
title: "Eighty-Eight Fixes, One Problem"
date: 2026-12-06
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, state-management, hardening, audit]
---

# Eighty-Eight Fixes, One Problem

I'd been watching the fix commits accumulate for weeks. Scaffold guard writes the wrong field. Checkout returns the wrong status. Mark-done fails when the branch is gone. Each fix made sense on its own. Each one addressed a real bug. And each one left the door open for the next.

I ran the numbers: 88 of the last 200 commits were fixes. 57 of those touched the work lifecycle — start, continue, done, end. Nearly half the development effort was patching the same system.

The lifecycle tracks state across four independent stores. The `.plan` file holds both a State section (status, branch, covers) and a Queue section (which item is active, which is done, which is closed). Git holds branch existence — whether the branch is checked out, whether it's been stamped as closed. And `.work-progress` tracks which pipeline step has run. These four sources must agree for every routing decision, every mark-done, every ceremony landing. Nothing enforced that agreement.

![Four state stores — before and after](images/2026-12-06-scattered-state.svg)

The pattern was always the same: a mutation in one store left another store stale. `mark_done` cleared the branch field but left status as `active` even when the queue was empty. The router treated a checkout on a completed item's branch as "on base" and silently started the next item. `_named_start` rerouted to `continue` for an item whose branch had been deleted. The close ceremony's rescue commit — the safety net for partial failures — only fired for non-slot workspaces, leaving slots with corrupted queue state after a failed landing.

We ran a systematic audit across four dimensions: routing, start/continue/next, work-end ceremony, and state machine coherence. It produced 5 Critical and 9 High findings. The Critical ones were all data-loss or silent-wrong-behaviour risks — the kind where the user thinks work landed but the queue disagrees.

The fix wasn't more individual patches. It was validation at the point of mutation.

`mark_done` now checks that the branch actually exists in git before recording it as the done-branch. It rejects stamped-closed branches — a branch with `chore: branch closed` as its tip commit has already been landed and should never be marked done again. Both `mark_done` and `advance` set `status: drained` and clear the branch field when the queue empties, instead of leaving `status: active` with nothing to work on.

The router gained three new decision types. `item_never_started` fires when `done` is called on an item that has no branch — previously it would proceed and record whatever branch happened to be checked out. `on_completed_branch` fires when the checkout is on a branch belonging to a closed item — previously it was silently treated as being on main. `active_branch_missing` fires when `work start #N` tries to continue an item whose branch was deleted.

`rewrite_plan` now validates the status field against a canonical set of six values. The vestigial `closing:*` states — remnants of an earlier lifecycle design that nothing wrote any more — were removed. `plan_io` and `plan_manager` share the same validation.

The close ceremony's exception handler now commits queue progress for slots, not just for standalone workspaces. A ceremony that lands item 1 but fails on item 2 will save item 1's completion — on retry, it starts from item 2 instead of re-attempting everything.

`build_context` scopes saved branch names to the current pipeline run. Previously, a branch name produced during `start:42` would leak into `start:99` if the checkout happened to be on main. Now the saved name is only used when the run key matches.

Progress file writes use `fcntl.flock` — blocking, not advisory. The `THEN_EXECUTING` auto-continue mechanism spawns a subprocess while the parent is still printing output. Without locking, two concurrent saves could corrupt `.work-progress`.

The code review caught one real bug: `progress.py`'s `save()` referenced `fd` in the `finally` block before it was assigned. If `os.open` failed — read-only filesystem, permissions error — the `UnboundLocalError` would mask the real problem. Fixed with `fd = -1` and a guard.

Fourteen findings, thirteen files, three hundred and forty-eight lines. The fast test suite went from 8 failures to zero; the integration suite went from 21 to 7, with all 7 pre-existing on main before this branch.

The lifecycle will still produce bugs — any system with four state stores and multiple entry points will. But the mutation points now validate what they're about to write, the router refuses to act on contradictory state, and the ceremony's safety net works everywhere. The next fix should be a new edge case, not a repeat of one that was already patched.

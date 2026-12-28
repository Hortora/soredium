---
layout: post
title: "Believe the Content, Not the Label"
date: 2026-12-28
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [close-ceremony, verification, stamps, landing]
---

# Believe the Content, Not the Label

Three bugs in the close ceremony, found and fixed in one session. All three shared a root cause: the ceremony trusted labels — commit subjects, branch checkout state, queue metadata — instead of verifying what actually happened.

The trigger was a real incident. In casehubio/quarkmind, eight branches were stamped "landed" on main. Their code was not on main. Research orders to the real game would have been silently dropped. Nobody noticed for six weeks. The stamp said "done"; the code said otherwise.

## The three trust failures

**Branch attribution by checkout state.** `discover_active_branches` in the close ceremony looked at what branch each slot repo was checked out on and attributed those branches to the active queue item. If the active item was never branched — `create_branches` failed, or the item was just activated — it inherited whatever branch was sitting there from a previous item. The ceremony then landed that branch under the wrong issue and closed the wrong GitHub issue.

The fix was surgical: the queue state's `branch` field is the single source of truth for the active item's branch. If it's empty, the item has no branch. The slot repo checkout discovery was removed entirely.

**Auto-advance stacking on stamped tips.** When `work end` lands a branch and auto-advances to the next queue item, `start_point` decides where the new branch starts. It checked `before.completed and not before.done_branch` to detect landed items — but `mark_completed` doesn't clear `done_branch`. A completed item with `done_branch` still set was treated as a stacking target. The new branch started from the closure-stamped tip instead of from main.

One-line fix: `before.completed` alone means the ceremony has already run. No stacking.

**Stamps believed without proof.** This was the quarkmind incident. `stamp()` created an empty commit with "chore: branch closed" and that was that. `_is_stamp_commit` checked the subject line. `_branch_landed` trusted it. A branch stamped by hand, or stamped by a ceremony that failed silently after the stamp, was believed forever. Work could vanish from main with no warning.

![Before and after: stamp verification flow](images/stamp-verification-before-after.svg)

The fix had three parts. `stamp()` now calls `content_on_base` before writing the stamp — if the branch's content is not on the base branch, it refuses. `reconcile_stamps` now verifies content, not just SHA reachability. And a new `audit_stamps.py` command checks every stamped branch in a repo. We ran it against quarkmind's 445 stamped branches: 422 passed, 23 were not landed, all eight branches from the incident were caught. Four minutes flat.

## The pattern

The unifying insight: every label in the lifecycle — a commit subject, a checkout state, a queue field — is a claim about what happened. Claims can be wrong. The commit subject says "landed as abc123 on main" but abc123 might not be on main. The checkout says "this repo is on branch-A" but branch-A might belong to a different item. The queue says "completed with done_branch" but the branch might be stamped closed.

The fix in every case was the same: replace "believe the label" with "verify the content." Check whether the bytes are actually where the label says they are. Check whether the branch actually belongs to the item the ceremony is about to close. Check whether the item's branch was actually landed before stacking on it.

`content_on_base` already existed and answered the right question — it compares every file, not just subjects or SHAs, and passes only on proof: ancestry, patch equivalence, path identity, content history, or squash equivalence. It was used by `archive-slot` and the verification library. Now it's used by `stamp()` and `reconcile_stamps` too.

The quarkmind incident was the catalyst, but the principle applies everywhere the lifecycle makes claims about state. A stamp is a claim. A checkout is a claim. A queue field is a claim. Verify them.

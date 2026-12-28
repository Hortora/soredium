---
layout: post
title: "Things With One Answer"
date: 2026-12-28
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [work-lifecycle, reconciliation, alignment, routing]
---

# Things With One Answer

The work pipeline has a habit of asking questions when it already knows the answer.

A branch gets stamped closed but the queue still lists it as active. The agent sees a decision prompt: "mark it done and advance the queue." There is nothing else to do. It marks it done. Tokens spent, context polluted, outcome identical to what a mechanical check would have produced in zero time.

This pattern repeated across five different states. The workspace is on a stale feature branch from two items ago — the only valid action is to check out the right one. The pause stack holds branches that all belong to closed items — clear it. The queue's `state.branch` field still names the old branch even though the checkout moved on — update the field. Each time, the routing layer presented a decision with one option, and the agent dutifully chose it.

## The audit

I traced `work.py main()` from entry through all twelve pre-pipeline gates, classifying every decision point. The classification is simple: **mechanical** (one valid answer), **genuine** (multiple valid answers, user must decide), or **wrong** (the check itself is incorrect).

Thirty-plus decision points. Ten genuine ones — dirty workspace with uncommitted changes, ambiguous branch matching, detached HEAD from an interrupted rebase. Those stay as decisions. Five mechanical ones that were burning tokens on every invocation. And the six patterns that [#684 and #685 already fixed](2026-12-26-mdp01-the-gap-between-done-and-closed.md) in the previous session.

![Before and after: reconciliation pass inserted between alignment and routing](images/2026-12-28-reconciliation-flow.svg)

## The reconciliation pass

The fix is a new `reconcile.py` module with pure detection functions — each takes a queue and returns either `None` (no action) or a dict describing what to reconcile. No side effects. The caller in `work.py` wires detection to execution: queue writes, stack clears, branch checkouts.

It runs after alignment but before routing in `main()`, using the same `(args, lines, stop)` signature as every other gate. It never stops — it fixes and passes through. Ambiguous states still fall through to the existing decision machinery.

The five patterns:

**R1 — stale active item.** The branch is stamped closed (`chore: branch closed`), the item is still active. Mark done, advance.

**R2 — active branch not checked out.** The user typed `work continue`, the checkout is on main, but the active item has a branch. For `continue`, the only answer is to check out that branch. For `start` or `next`, the existing gate is correct — the user is explicitly asking to move on.

**R3 — paused items all closed.** Every branch on the pause stack matches a completed queue item. Clear the stack.

**R4 — stale state.branch.** The checkout matches the active item by number, but the queue's `state.branch` field still names the previous item's branch. Update the field.

**R5 — workspace on a stale feature branch.** Both repos are on different feature branches. The workspace is clean, and a queue exists that doesn't name the workspace's branch as active. The workspace branch is from prior work — check out the project's branch. This one lives in `alignment_repair.py` rather than `reconcile.py` because it fires before the reconciliation pass runs. It's gated: without a queue, or when the queue names the workspace branch, it stays a genuine decision.

## The partial checkout catch

Claude caught something in review that I'd missed. The R2 checkout iterates over project and workspace, checking out the target branch in each. If the branch exists in one repo but not the other — an interrupted `create_branches`, say — only one repo gets checked out. The args update then tells downstream gates both repos are on the feature branch when only one actually is.

The fix: verify both repos are on the target after the checkout loop. If they aren't, skip the args update and let the existing decision machinery handle the partial state.

## What this changes

Five fewer decision prompts per session. Each one was a few hundred tokens of context consumed for zero information gain. Over a session that works through several queue items, that's a meaningful fraction of the context window spent on theatre.

The broader principle: a decision prompt exists to surface genuine ambiguity. When there's no ambiguity, the prompt is waste. The audit catalogues which is which, and the reconciliation pass handles the mechanical ones silently.

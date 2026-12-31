---
layout: post
title: "Two Silent Failures in the Work Lifecycle"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, bugs, ctx, resume, pipeline]
---

# Two Silent Failures in the Work Lifecycle

A lifecycle bug that crashes is easy to find. A lifecycle bug that reports success and does the wrong thing — that takes longer.

Two of these surfaced today, both in the same family: the pipeline reads from a source that was never written, gets an empty value, and silently falls back to something that happens to work in the common case but fails in the uncommon one. The common case masks the bug. The uncommon case is somebody else's repo.

## The repo name that was never read

`ctx.py` extracts the GitHub repo name from CLAUDE.md to pass downstream to the work pipeline. It looks for `GitHub repo:`. Thirty of the thirty-seven CLAUDE.md files in one project family use `Repository:` instead — a template divergence that nobody noticed because both are human-readable and both look right.

The result: `OWNER_REPO` comes back empty. Downstream, `_named_start` sees no repo name, decides there's "nothing to register against," and passes through without checking whether another item is already active. The active-item guard — the thing that prevents `work start #22` from silently displacing `#11` — never fires.

![ctx.py repo name resolution — before and after](images/2026-12-31-ctx-repo-fallback.svg)

The fix is a one-character-class change: `(?:GitHub repo|Repository):\s*(\S+)`. Both wordings resolve. The same pattern existed in `migrate_plan_repos.py` — fixed there too.

The harder question: what should `_named_start` do when the repo name is genuinely unresolvable? The old code returned silently. That's the wrong answer when a queue exists — a queue means there are items to protect. The new code stops with a structured error naming the missing field. No queue, no items to protect, pass through.

## The resume that went nowhere

`work resume` has a skip function for the `stack_pick` step. When there's only one paused branch, there's nothing to pick — skip the judgment step and go straight to popping and checking out.

The skip function read the stack depth from `ctx.progress`, the pipeline's in-flight progress dict. Nothing ever wrote `stack_depth` there. The value was always `"0"`. So `stack_pick` was always skipped — even with two paused branches on the stack.

Worse: when `stack_pick` was skipped, `selected_branch` was never set either. The pop and checkout steps fell back to `ctx.branch` — the branch currently checked out. After `work pause`, that's `main`. So `pop_stack` popped `main` from the stack (not found — no-op), `checkout_branches` checked out `main` (already there — no-op), `sync_queue_branch` wrote `main` as the queue's branch, and the pipeline reported "resume complete" with the queue now pointing at `main`.

Three bugs chained:

1. `_skip_single_stack` reads from a dict that was never populated
2. `selected_branch` falls back to the current branch instead of erroring
3. `pop_stack` modifies `.pause-stack` without committing, so even when resume by name reaches the checkout step, git refuses because the file differs between branches

![Resume pipeline — the three-bug chain](images/2026-12-31-resume-pipeline-fix.svg)

The fix reads the actual `.pause-stack` file instead of the progress dict. With one entry, it auto-selects the branch and slug into progress so downstream steps use them. `pop_stack` now commits `.pause-stack` on the base branch before attempting the checkout — the file change is settled before git needs to switch.

## The pattern

Both bugs follow the same shape: a function reads from the wrong source, gets a default value that happens to be valid, and continues on a path that looks correct but isn't. The common case — where the queue state happens to supply the repo name, or where nobody actually uses `work resume` — masks the failure. The uncommon case silently corrupts state.

The defence is the same in both: read the actual source of truth (the file on disk, the CLAUDE.md as written), not an intermediary that may or may not have been populated.

---
layout: post
title: "The Queue That Diverges"
date: 2026-12-30
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [queue, slug-directories, notes-store, architecture, closure-refs]
---

# The Queue That Diverges

A new MVEL slot, fresh start, and already the queue was out of sync. Three copies of `.plan` on three branches, each with different state. The session that found it reported six items as done but the queue showed everything unchecked. This has happened before — multiple times, across multiple repos.

The orphan `notes` branch was designed to fix this. Queue state lives on `notes`, code lives on `main` and feature branches, they never interact. The design was right. But the fix was incomplete: the `.plan` file still sat at `.notes/.plan` — a flat file at the worktree root. Nothing stopped old copies on code branches from being read instead, and nothing stopped the LLM from finding the stale file in the working directory and reading it directly.

## What was missing

The spec from November had the answer: `queue/<slug>/` directories under `.notes/`. Each work area gets its own directory. The `.plan` lives inside the slug directory, not at the flat root. An `.active-slug` pointer file names which directory is current. Switching queues is a pointer change.

The API was built in November — `ensure_queue_dir()`, `list_queue_dirs()`, `queue_dir_path()` — all sitting in `notes_store.py` with zero callers. The plumbing was there. Nobody connected it.

## Four commits to wire it up

`queue_dir()` now checks the `.active-slug` pointer before anything else. If a slug directory exists with a `.plan`, that's the answer. No fallback chain, no ambiguity. Without a pointer, it falls back to the flat layout — backward compatible, every existing repo works as before.

Scaffold creates the slug directory when starting new work. The branch name becomes the slug. The `.plan` goes straight into `queue/<branch>/.plan` from birth.

For existing repos, `migrate_flat_plan_to_slug()` reads the `branch:` field from the flat `.plan`, creates the slug directory, moves the file, and sets the pointer. `ctx.py` runs this automatically at session start. The soredium clone migrated cleanly on the first run — 36 items, 3KB, one operation.

## The closure ref that wouldn't stay fixed

While investigating the MVEL failure, another old wound reopened: a stamp SHA mismatch in casehub/engine. The closure ref for issue-1436 recorded a branch-side SHA instead of the main-side landing SHA. This was supposedly fixed on December 14 — a commit that switched `closure_refs.record()` from a blind `_rev_parse(workspace, base)` to the actual landed SHA from the ceremony.

The fix was incomplete. Five more stale closure refs in casehub/connectors, written December 23-24 — nine days after the fix. The fallback was still there: `branch_landed.get(branch) or _rev_parse(workspace, base)`. When a branch wasn't in the landed dict (already landed by a prior ceremony), the fallback fired. In a slot, the workspace can be on a feature branch, so `_rev_parse` returned the branch tip. Three branches sharing the same wrong SHA proved they all hit the same fallback.

The fix this time: remove the fallback entirely. If the ceremony didn't land the branch, it has no business writing a closure ref for it. The stamp commit always gets the correct SHA from `land_targets()` — it's the authoritative record.

## The command that wasn't there

The MVEL session also surfaced a gap in the pipeline: no way to skip or defer a branched issue. The LLM reached for `work done` — the only command it knew — when the issue should have been deferred. `work done` means "finished," not "skip." It marked the item done, left the checkout on a dead branch, and the pipeline couldn't route to the next item.

Three new commands: `work skip` (leave in position, move past), `work defer` (move to deferred section), `work defer --remove` (remove from queue, GitHub issue stays open). All three return to the base branch and advance.

The key insight: the LLM doesn't need to know these commands exist ahead of time. `work done` now refuses when no source code was committed on the branch and shows the three options right there. The LLM discovers them at the moment it needs them.

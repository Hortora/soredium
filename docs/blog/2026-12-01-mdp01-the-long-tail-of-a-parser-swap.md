---
layout: post
title: "The Long Tail of a Parser Swap"
date: 2026-12-01
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [testing, migration, plan-manager, queue-io]
---

# The Long Tail of a Parser Swap

Unifying the queue parser looked finished. `plan_manager.parse_plan()` was the single parse pipeline, `queue_io.read_queue()` was a thin facade, and production code ran through one path. The 630 fast tests all passed — on the tests that had already been migrated. The ones that hadn't were silently constructing the old `Queue` type and handing it to functions that now expected `PlanTree`. They passed locally because pytest ran them in isolation, but any path that touched `flatten_leaves()` or `queue.state.branch` would fail at runtime.

The surface area was wider than expected.

## Three categories of breakage

The failures fell into distinct patterns, each with a different fix.

**Type mismatch.** Tests built `Queue(items=[...], state=QueueState(branch="..."))` and passed them to `route()`, which now calls `flatten_leaves()` on what it expects to be a `PlanTree`. The fix: replace the test helpers with `PlanTree` constructors using `IssueRef` for refs. Straightforward, but every test file that called `route()` or the move-on gate needed its helpers rewritten.

**Attribute access on a dict.** `PlanTree.state` is a `dict[str, str]`, not a `QueueState` object. Production code in `work_health.py` still had `queue.state.branch` — three occurrences, each a live `AttributeError` waiting to happen. The fix is `queue.state.get("branch", "")`, but the real lesson is that a type change in a return value propagates to every consumer, and grep for `.state.` is not selective enough to catch only the broken ones.

**Renamed files, stale markers.** `write_queue()` was updated to write `.plan` files, but test fixtures still did `git add .queue` afterward — the file didn't exist. Deeper: the `ROOT_QUEUE_MARKER` changed from `.queue-root` to `.plan-root`, but clone test fixtures never created the marker at all. Without it, `queue_dir()` couldn't navigate from a workspace path to the clone root where the queue actually lived. The close ceremony would report "no targets found" because `read_queue()` returned `None`.

![Three failure categories and their fix patterns](images/2026-12-01-parser-swap-failures.svg)

## The ref format trap

The subtlest breakage was short refs. The old parser accepted `R#42` — a bare repo prefix with no `/`. The new `_ITEM_RE` regex requires `owner/repo#N` format. Test fixtures using `R#1` would parse silently: the regex skipped the line, the queue came back empty, and downstream code acted on an empty queue without error. No crash, just wrong behaviour. This is the kind of migration bug that passes every assertion while producing incorrect results — the test asserts on the ceremony's behaviour, not on whether the queue was read correctly.

## A real parser bug

One production fix surfaced during the migration. `parse_plan` only treated items before section headers as queue items when the filename was `.queue`. After migration, the same content in a `.plan` file had its pre-section items silently dropped. A three-line change — defaulting `pre_section = True` regardless of filename — but it would have caused data loss in any `.queue` file migrated to `.plan` without a `## Queue` header.

The migration is landed. A follow-up (#649) will remove the `Queue`/`QueueItem`/`QueueState` types from `queue_io` once the remaining 15 test files that use them through the `write_queue()` helper are converted to text fixtures.

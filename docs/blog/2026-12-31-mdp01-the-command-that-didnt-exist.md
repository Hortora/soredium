---
layout: post
title: "The Command That Didn't Exist"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, pipeline, queue, skip, defer]
---

# The Command That Didn't Exist

The failure report was clear enough: a session on the MVEL slot hit an issue marked "deferred until concrete use case." It needed to skip. The only command it knew was `work done`. So it used `work done` — semantically wrong, since nothing was done — then manually deferred, manually removed, and ended up stranded on a dead branch with no queue item matching it. Manual `git checkout main` to recover.

The root cause wasn't missing infrastructure. `plan_manager.py` already had `skip_active` and `defer_active` functions. `work.py` already had `SKIP_STEPS` and `DEFER_STEPS` pipeline definitions. The commands were in `VALID_COMMANDS`. The plumbing was there — but the LLM had no way to discover it at the moment it needed it.

## The Gate That Catches

The design insight from the issue: even if skip and defer exist as commands, an LLM won't remember them. The fix had to be mechanical. When `work done` is called on a branch with no source code commits, don't just refuse — present the alternatives right there.

![Empty branch guard flow](images/done-guard-flow.svg)

The old implementation tried to do this inside the pipeline as a `script_fn` that printed REFUSED lines to stdout and returned `["false"]`. The orchestrator ran `false`, got exit code 1, retried three times, then marked the step `skipped_error` and carried on. The guard was there but it didn't actually guard anything.

I pulled it out of the pipeline entirely and made it a pre-pipeline decision — `apply_empty_branch_guard` — that fires after routing resolves `done` but before any step runs. It returns `ACTION=decision` with `DECISION=no_code_changes` and three options. The LLM sees skip, defer, and defer --remove at exactly the moment it needs them.

## Three Flavours of Abandon

Each command answers a different question about what happens to the queue item:

![Queue effects of skip / defer / remove](images/skip-defer-queue-effects.svg)

**Skip** deactivates the item in place. It stays in its queue position — next time through, the session will encounter it again. For "not ready yet, but it will be."

**Defer** moves the item to the deferred section and activates the next one. For "not in this queue's scope right now."

**Defer --remove** drops the item from the queue entirely. The GitHub issue stays open. For "this doesn't belong here at all."

All three check out the base branch afterward and activate the next open item. The empty branch stays intact for cleanup.

## The Bug You'd Never Find by Reading

The existing `_remove_active_item` function called `plan_manager.remove`, which uses `remove_from_queue`. Line 1276 of `plan_manager.py`:

```python
if active and active.ref in to_remove:
    raise ValueError(
        f"Cannot remove active item {active.ref} — "
        f"advance or complete it first"
    )
```

It explicitly refuses to remove the active item. The `defer --remove` path would have failed on every call. The fix was a new `remove_active()` function that deactivates first, removes second, then activates the next item — a pattern `defer_active` already followed for the deferred section.

The `remove` flag had its own problem: `_select_skip_or_defer` read `ctx.progress.get("remove")`, but nothing ever wrote `remove` to progress. The flag arrived in `args` from the command line but never reached the step function. I added a `remove` field to `WorkContext` and populated it from args directly.

## What Surfaced During Review

Claude's review caught that the checkout script writes to a fixed `/tmp/work_checkout_base.py` path — two parallel skip/defer operations on the same machine could race. Filed as #715. It also spotted that `defer_active` and `remove_active` don't set `status: drained` when they empty the queue, unlike `mark_done` and `advance` which do. Filed as #716. Both are real but small.

The CLAUDE.md documentation was stale — still said "6 commands" when there are 11, and didn't mention skip or defer. The kind of drift that compounds: every session that read it would have no idea these commands existed.

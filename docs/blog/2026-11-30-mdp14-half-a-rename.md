---
layout: post
title: "Half a Rename Is Worse Than None"
date: 2026-11-30
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, migration, naming, failure-analysis]
---

# Half a Rename Is Worse Than None

The `.plan` file has been with the lifecycle since the beginning. It holds the issue queue, the state section, the deferred items — the entire picture of what's being worked on and what's waiting. At some point it was renamed to `.queue`. The rename was never finished.

What "never finished" looks like in practice: 107 files named `.queue` across slots, clones, and canonical repos. 26 files still named `.plan` alongside them. 54 `.plan.bak` files from the forward migration sitting in directories where nobody remembered they existed. Code that checked for `.queue` first and fell back to `.plan`. Code that checked for `.plan` first and fell back to `.queue`. Skills that documented `.queue` while the internal API — `plan_manager.py`, `PlanTree`, `parse_plan()` — still said "plan" everywhere.

Two failures surfaced this in the same week. In one, a session working on the agency repo ran the work lifecycle from a peer repo literally named `work`. The work skill said "run from the workspace directory" — an instruction referencing a layout that no longer exists. The session saw a directory called `work` and went there. The topology resolver works from `cwd`: it resolved to the wrong repo, found a queue there, and ran the entire ceremony — branch creation, diary entry, landing — against code it had no business touching. The actual code changes landed correctly via absolute paths, but the lifecycle state was corrupted.

In the other, slot-232 couldn't find its queue at all. `ctx.py` ran from the slot root, found no `.queue`, said `HAS_PLAN=no`, and the session spent twenty minutes trying to figure out which file mattered and where to run from. The `.plan` was in `wksp/`, the `.queue-root` marker was at the slot root, the `.slot` file said `active`, and nothing agreed with anything else.

![Before and after the .plan/.queue unification](images/2026-11-30-dual-name-confusion.svg)

Both failures have the same root cause: a system with two names for the same thing, partial migration state, and instructions referencing concepts that have been superseded. The topology resolver has no way to detect "you're in the wrong repo" — it trusts `cwd`. The queue code has no way to detect "you're reading the stale copy" — it trusts whatever file it finds first.

The fix was to pick one name and enforce it. Everything internal already says "plan" — the manager, the data structures, the parser, the path variables. The on-disk filename was the only thing that had been partially changed. We reverted it: `.queue` back to `.plan`, `.queue-root` back to `.plan-root`. Removed the fallback code that checked for both names. Updated every script, skill, and test that referenced `.queue`. Wrote a migration script that handled the three cases — rename where only `.queue` exists, archive where both exist, and `git mv` with commit for files tracked on orphan notes branches.

196 file operations across the workspace. The migration script needed two runs — the first crashed because `.notes/` worktrees track files on an orphan branch, and a plain filesystem rename leaves git seeing a deletion and an untracked file. The second run handled notes worktrees with `git mv` and committed the change on each orphan branch.

The stale "workspace directory" instruction in the work skill got the same treatment. Workspaces are `.notes/` worktrees on orphan branches now — there is no directory to cd into. The instruction now says what it means: stay where the session started, because the topology resolver works from `cwd` and has no way to detect a mistake.

An incomplete migration is worse than no migration. With no migration, everyone knows the name. With a complete migration, everyone knows the new name. With half a migration, nobody knows which name is current, the code handles both just well enough to mask the confusion, and the failures surface far from the cause. 

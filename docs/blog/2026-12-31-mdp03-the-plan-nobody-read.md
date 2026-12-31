---
layout: post
title: "The Plan Nobody Read"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [queue, lifecycle, single-source-of-truth, git-worktrees]
---

# The Plan Nobody Read

A session queues up a day of work. The next session starts, runs `work continue`, and is told `queue_empty`. The work is right there on disk, in a `.plan` file, with an item marked `← active`.

Both tools were telling the truth. There were two plans, and they were looking at different ones.

[Yesterday's entry](2026-12-30-mdp02-the-pointer-that-vanishes.md) was about saving a pointer correctly across pause and resume, so that the tools could keep finding the right plan. Today Claude and I deleted the pointer.

## Two files, one of them a decoy

Soredium keeps the work queue for a checkout in a file called `.plan`. A checkout here is an area of work: a slot with several repo clones in it, or one permanent clone. Over time that file had lived in several places: the repo root, a `.notes` worktree on an orphan branch, and most recently a folder per piece of work, `.notes/queue/<slug>/.plan`, with `.active-slug` naming the current one.

Each move had a good reason, but none of them closed the previous location. Three writers still used the flat file after the slug folders arrived, and one skill told the session to create a plan by hand.

So a session would look for the plan with `find`, pick the wrong one, and pass it to `plan_manager.py`, which edited it without complaint. Then `work continue` asked the resolver, which followed the pointer to the other file.

![A session writes to the flat plan while work continue reads the slug folder plan, and reports an empty queue](images/2026-12-31-two-plans-diverge.svg)

It had been fixed many times. The resolver and its facade took 26 commits in two months, and the lookup kept getting cleverer. A cleverer lookup is still a lookup, and anything that has to be looked up can be looked up differently by someone else.

## Fixed place, closed door

I wanted one way through the lifecycle, wherever you enter it. For the queue that comes down to two rules.

**One area, one plan, one fixed place.** With a notes store it is `.notes/.plan`. The folder per branch is gone, along with the pointer, the step that restored the pointer, and the migration that ran at session start and quietly moved the file on every read. What varies between pieces of work now lives on the queue item, not in the file's address.

**Every other plan file is refused.** This is the half that had been missing. A single source of truth is only a convention until something says no:

```
ERROR=wrong_plan
USE=<area>/.notes/.plan
```

The check sits in the function that writes the file, so a new script gets it whether or not its author has heard of the rule.

![Before, a pointer chose between plan folders and any path could be written; after, one fixed place, and writes elsewhere are refused](images/2026-12-31-fixed-plan-place.svg)

## Stop, don't tidy up

That leaves the areas which already have two plans. The tempting move is to pick the newer file and carry on. We went the other way: every `work` command now stops when a second plan has open items, names both files, and gives the command that repairs it.

Guessing is how we got here. File times say which plan was touched last, not which one is right. In one real slot the leftover listed five open items that the plan in use already recorded as done. Merging those silently in the wrong direction would have reopened finished work.

The stop also covers `work sync`, which runs the landing ceremony directly and walked straight past the first version of the check. A guard at the front door is no use if there is a side door.

## The repair tool needed the same discipline

`queue_home.py merge` brings the plans together. It shows a dry run first, and that dry run is what somebody approves.

The first version was wrong in a way I find instructive. Lines it could not parse were left out of the result, and the dry run never mentioned them. The originals were safe in a backup, but nobody goes looking in a backup for something they were never told about. A dry run that omits what it drops is asking for approval under false pretences.

Now everything is either carried over or listed. An unreadable line is kept under Deferred and reported. A child item goes back under its own epic. An item with a different state in each plan is printed with both states.

![Each part of a second plan is carried over, or named in the dry run before anything is written](images/2026-12-31-merge-carry-or-report.svg)

Claude had also built the resolver so that a slot without the `.plan-root` marker was handled by two slightly different rules, one for reading and one for the check. Run from inside one clone, the check called the slot's own queue "a plan no command reads", and its suggested repair would have moved the queue into that clone, out of sight of every other repo in the slot. The tool for removing the second answer had a second answer of its own.

Both paths now ask the same function, and merging in such a slot is refused until somebody has chosen its queue.

## What it opens up

With the plan in a fixed place, the next faults become easier to see, because they can no longer be blamed on the wrong file. `work done` can still close an issue whose branch never landed. A branch can still be stamped with a commit that is not on the published main.

They look like different bugs, but I suspect they are the same one again. In each case a label is trusted where the thing itself could be checked. The queue needed a door that closes; landing probably needs the same.

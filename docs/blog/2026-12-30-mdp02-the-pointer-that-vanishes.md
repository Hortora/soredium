---
layout: post
title: "The Pointer That Vanishes"
date: 2026-12-30
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [queue, pause-resume, slug-directories, lifecycle]
---

# The Pointer That Vanishes

The queue slug wiring landed earlier this week — `.active-slug` points to the right `queue/<slug>/` directory, `queue_dir()` reads the pointer, everything resolves. But pausing and resuming didn't know about it. Pause a branch, resume it, and the pointer is gone. The queue falls back to whichever slug directory happens to be found first on disk.

The fix sounds trivial: save the pointer on pause, restore it on resume. The interesting part is *when* you read it.

## Timing matters

`push_and_stack()` in `pause_exec.py` does several things in sequence: commit leftovers, back up branches to the canonical repo, check out the base branch, then push the entry onto the pause stack. The natural place to read `.notes/.active-slug` is right before writing the stack entry — alongside the branch name, issue number, and slot path that are already captured there.

That doesn't work. The checkout to main happens before the stack push. `.notes` is a worktree on the orphan `notes` branch — it persists across checkouts. But in a fresh test repo, `.notes` is just a directory on the feature branch. After `git checkout main`, it's gone. The slug file vanishes between the moment you need it and the moment you read it.

We moved the read to before `_commit_leftovers` — the first thing that runs, while the working tree is still on the feature branch. The slug value gets captured into a local variable and carried forward to the stack push, independent of what the filesystem looks like after checkout.

## The restore path

On resume, `stack.py pop` now outputs the slug from the entry it removes. A new `restore_slug` step in the resume pipeline catches it and writes `.notes/.active-slug` before the branch checkout happens. For multi-entry stacks (the user picks which branch to resume), the slug travels through the progress dict instead — set by the judgment step, read by the mechanical one. Both paths converge on the same `restore-slug` subcommand in `resume_exec.py`.

The pattern that keeps recurring in this lifecycle work: the right data exists, but it's read at the wrong point in the sequence. Getting the operations in the right order matters more than getting the logic right.

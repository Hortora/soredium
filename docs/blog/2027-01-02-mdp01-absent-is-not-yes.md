---
layout: post
title: "Absent Is Not Yes"
date: 2027-01-02
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, slots, git, guards]
---

# Absent Is Not Yes

`work done` refused to finish an item because there was no code on its branch. There was code on its branch. It had looked in the wrong repo.

That happens in a slot, where several related repos are checked out side by side and one piece of work may touch any of them. The command asked the repo the session was standing in, which wasn't the one being worked on.

The refusal matters, because `work done` also closes the GitHub issue. An issue closed with nothing written is hard to spot later. So there's a guard, and the guard was crying wolf.

It had already been patched on my machine, directly in the installed copy: look in every repo of the slot, and pass if any of them has code. The false alarm stopped. So did the real one.

## Four repos that had never heard of it

The check for each repo ended like this:

```python
result = subprocess.run(["git", "-C", repo, "diff", "--name-only", f"{base}...{branch}"], ...)
if result.returncode != 0:
    return True
```

If git fails, assume there is code and don't get in the way. With a single repo that's a fair default.

Ask five repos, though, and the failure stops being rare. A repo that doesn't have the branch makes git fail, and failing counts as yes. Any slot where the work touches only some of the repos has one like that, and one yes is enough.

Claude ran the patched check, read-only, against a real slot whose branch had no commits of its own. The repo with the branch said no. The four without it said yes.

![Asking every repo, four that lack the branch answer yes; asking only the repos that have it, the empty branch is refused](images/2027-01-02-absent-is-not-yes.svg)

The fix is to ask a different question first: which repos have this branch? Then look for code in those. If none of them has it, that's an error with the branch's name in it, where before the item could be closed as though it had landed.

## Whose commits are these?

Having code on the branch turned out not to be enough either. Branches here are often stacked, each item starting from the one before. Compared with `main`, a brand new branch already carries everything its parent wrote.

Each branch records the commit it was cut from, so we counted from there. Claude wrote that version, and it had a hole of its own.

Resume a paused branch and it gets rebased onto the newer `main`. The record doesn't move, and it doesn't look stale, because the old commit is still an ancestor. Everything `main` gained in the meantime now sits between the record and the tip. An empty branch looks busy with other people's work.

![After a rebase the recorded base is still an ancestor, so main's new commits look like the branch's own until main is excluded](images/2027-01-02-own-commits.svg)

So an item's own commits are the ones after its recorded base that aren't on `main` either. The old code got the rebase right and the stacking wrong. Our first attempt swapped one for the other.

## The third door

There are three ways to say an item is finished: `work done`, the end-of-session commands, and answering "it's done" when `work next` asks about the item you're leaving. Each one built its own call to the code that marks it.

We fixed two. The third still checked the wrong repo, never ran the guard, and from a checkout on `main` it recorded the work as done on `main`.

![Three commands that finish an item now go through one function that picks the branch and the repo](images/2027-01-02-three-doors.svg)

All three now go through one function. Had they done so from the start, this would have been one bug.

## Options that vanish

The other fix is smaller and has the same smell. Removing a note from the deferred list looked like this:

```
plan_manager.py defer title="..." remove=yes
```

It added the note. `defer` had no `remove` option, and the parser kept what it recognised and said nothing about the rest. One of my queues had the same line in it three times.

Now `remove=yes` removes, and an option `defer` doesn't know is an error. Even that took two goes: arguments without an `=` were being thrown away before the check could see them, so `--remove` still added.

One more in the same family. Starting an issue while another is active offers to queue it right after the current one, which is the option we recommend. If you'd skipped an earlier item, choosing it quietly made the skipped one active and forgot your branch. Queueing something for later shouldn't change what you're doing now, and it no longer does.

## The checkout is only a hint

All of these come from filling a gap with a guess: a failed command read as yes, a stale record read as current, an unknown option read as nothing. In each case the honest answer was "I can't tell", and the code had no way to say it.

One guess is left. In a clone with a single repo, `work done` believes whatever branch is checked out, even when the queue says the item lives on another. Stand on an old branch, finish today's item, and it's recorded against the wrong work. I don't want another check for that. Each item should own its branch, and the checkout should never get a vote.

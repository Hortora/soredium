---
layout: post
title: "The Push That Failed Politely"
date: 2027-01-01
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [landing, publishing, lifecycle, git-rebase]
---

# The Push That Failed Politely

Fifteen commits had been finished, landed and reported complete. None of them were on GitHub.

They were safe on the local `main`, so nothing was lost, but GitHub's `main` had gained 17 commits of its own and the two histories had split. Every `work end` since had tried to push, failed on a conflict, and finished by saying the work was done.

[Yesterday's entry](2026-12-31-mdp03-the-plan-nobody-read.md) ended on a suspicion that landing needed a door that closes. This was the door.

## A line in a report is not a stop

Soredium lands work in two moves. A branch first goes onto the canonical repo's `main`, on disk. A separate step then pushes that `main` to GitHub.

The push step did notice the failure. It printed this, and exited 0:

```
NOT_PUBLISHED=<repo> reason=rebase_conflict
```

The pipeline stops on a failed step, and by its exit code this step had succeeded. So on it went to the handoff, with the bad news folded into a summary. The comment in the source explained why: one repo with expired credentials shouldn't stop the handoff being written. Reasonable, until I asked Claude to go through the worklog. Since 20 November there had been 70 failed publishes followed within five minutes by "work end complete".

Now a failed publish stops the command, and running it again retries the push. Ending the session anyway is still possible with `work wrap`, which never claimed to publish anything.

## Rebase before, not after

Making the failure loud treats the symptom. The split itself came from the order of things.

Landing rebased a branch onto the local `main` and never looked at GitHub, by design, so that it would work offline. Only the push step fetched. Once the two had drifted, each new landing was stacked on the stale side and made the gap wider.

The issue proposed stopping whenever both sides had new commits. I wanted something more proactive than that. `work end` is supposed to bring the work up to date first and then land on top; the rebase exists to avoid divergence, not to tidy up after it.

![Before, landing ignored GitHub and the split was found at the push; after, canonical catches up first and the work lands on top](images/2027-01-01-catch-up-first.svg)

So the first thing that writes is now a catch-up. If the local `main` is only behind, it fast-forwards. If it holds unpublished commits, they go on top of GitHub's. A real conflict stops everything before a single branch has landed, and names the files. Offline still works: it lands, says it couldn't check, and then stops at the push.

## Who else is holding the old commits?

Rebasing unpublished commits gives them new SHAs, and that has a cost I hadn't thought through. A clone that had already followed the old `main` now holds commits that no longer exist upstream. To git that looks like divergence, and the next `work end` in that clone would refuse to start. Fixing one stuck repo would have produced others.

Comparing content to spot the copies is a guess, since a rebase can shift the lines around a change. We record it instead: before rewriting anything, canonical keeps its old tip under `refs/soredium/rewritten/`. A clone whose `main` is inside one of those refs is behind, not diverged, and can simply move. One with a commit of its own on top still has something to land, and only that commit gets replayed. The old commits stay reachable too.

![A clone holding only commits that canonical recorded as rewritten is behind and moves; one with its own commit on top lands just that commit](images/2027-01-01-rewritten-commits.svg)

## Quiet failures come in groups

Two more turned up on the way, both the same shape.

When the workspace is a separate repo from the project, git refuses to create a ref to a commit the workspace doesn't have. The code ignored that refusal, so the record of where a branch landed was half written and never updated afterwards.

Blog entries had their own version. If the push to the site failed, the entry was already committed there, so the next run saw it as present and had nothing to do.

Claude added one of its own. Its first catch-up treated a repo with no canonical as an error, and a slot's local workspace is exactly that, so every `work end` in a slot would have been refused. A guard that's too eager is at least a loud failure.

The quiet one was worse. An older rule says that when a branch's queue file conflicts during a rebase, take the version already on `main`, because the branch's copy is noise. Run the same rebase on `main` itself and the noise is the real queue. Catching up would have replaced this machine's list of work with GitHub's copy, and the next run would have found nothing to land and called that success. Now a queue changed on both sides is a conflict, and somebody has to look.

## Still open

A stamp on a closed branch names the commit it landed as, and that stamp is still written before the push. Catching up first makes it right nearly every time. If GitHub moves in the moment between landing and pushing, the stamp will name a commit that never gets there. Push, confirm, then stamp: that's the order it should have, and it's next on this path.

---
layout: post
title: "Nothing to Review"
date: 2027-01-02
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, git, squash, guards]
---

# Nothing to Review

Of the last 60 commits on soredium's `main`, 38 start with `wip`.

That shouldn't be possible. Commit early and often is the rule on a working branch, so branches are full of "wip: tests" and "wip: more". The other half of the rule is that somebody reviews the branch before it lands and squashes it into commits worth keeping. Landing is meant to refuse a branch nobody has reviewed.

Early this morning it took seven commits from me, six of them `wip`, and pushed them to GitHub. Every step reported that it had completed.

## A check that moved out of the way

Until 24 November the refusal lived in the landing code itself. Then it was moved into a step of its own, one that runs just before landing and hands the branch over for review. That's a nicer experience: you're asked to do something, where before you got an error. The old check looked redundant, so it went.

The new step leaves out workspaces. A workspace is a companion repo that holds the queue and session notes, and nobody needs to curate the history of a notes file. So how does it know which repo is the workspace?

```python
is_ws = (repo.resolve() == workspace.resolve())
```

If the repo is where the workspace is, it's the workspace. With two repos that's true. But I've been folding the notes into the project's own repo, on a separate branch, and there the workspace path and the project path are the same directory. The project was the workspace. The step left out the only repo there was, found nothing left to review, and said so.

![With two repos the notes repo is skipped and the code is reviewed; with one repo the path comparison skips the code itself](images/2027-01-02-nothing-to-review-layouts.svg)

"Nothing needs review" and "I didn't look" came out as the same message. The [last entry](2027-01-02-mdp01-absent-is-not-yes.md) was about a check with that same flaw, and it was this bug that published its fix unsquashed.

The refusal is back in the code that lands. The step before it still asks first, because being asked is better than being refused, but it's a convenience now and nothing depends on it. A repo counts as a workspace when it holds the notes of a project kept somewhere else, whatever its path.

## The squash that took too much

Some branches don't need a person. One real commit and three `wip` ones can be folded together mechanically, and there's code for that. It had been skipped along with everything else, so fixing the first bug was about to switch it on for every branch here.

It would have gone badly. Branches are often stacked: item two starts from item one's branch before item one has landed. The mechanical squash measured everything from `main`, so squashing item two swallowed item one, and labelled the result with item one's message.

We made it start from the commit the branch was cut from, which is recorded when the branch is made. A separate Claude then went looking for ways to break that, and found one we'd just introduced. Rebase the branch onto a newer `main` and the recorded commit is still back there in its history. Everything between the two now looks like the branch's own work, including commits other people have landed. The squash folded those in too.

![After a rebase the recorded start is behind other people's landed commits; the start has to move up to where the branch leaves main](images/2027-01-02-nothing-to-review-rebase.svg)

If someone had later deleted one of those files on `main`, landing the branch would have quietly brought it back.

So the start of a branch is the recorded commit, moved up past anything already on `main`. When that still leaves doubt, because the record no longer fits or another branch ends part-way along, the squash leaves it for a person.

## Where a rule lives

The November change was reasonable. What it did was turn a rule into a step, and a step only protects you if everything goes through it and it looks at everything. The landing code is the one place every branch has to pass.

Two gaps are still open. Commits made straight onto a clone's own `main` get carried along with no review at all, and some of those are deliberate, so refusing them outright would be wrong. I want to settle what "deliberate" means there before writing any code.

The 38 commits stay. They're published, and rewriting them would cost more than they do.

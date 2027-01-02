---
layout: post
title: "An Exit Code Is Not a Copy"
date: 2027-01-02
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, git, backup, testing]
---

# An Exit Code Is Not a Copy

My session notes have never been backed up. Not once, since the day I moved them onto their own git branch.

I work in lots of clones at the same time, and until a branch lands it exists in exactly one place. So every clone had a post-commit hook that pushed the new commit to a backup ref in the main checkout, named after the folder it came from. Notes live in a folder called `.notes`. Git doesn't allow any part of a ref name to start with a dot, so every one of those pushes was refused. The hook did say so, in the middle of the output of a commit that had worked.

Claude then compared what the backups held with what they should have held. In the clones I had open, 41 of 126 repos had no hook at all, and 304 of 591 branches had no current copy.

## Ask one place, not a hundred

The obvious fix is to escape the dot. That mends the notes and leaves the other 41 repos exactly as they were. The hook design needs every clone to take part, and a clone that doesn't take part has no way of telling you.

So we turned it round. One bare repo, outside all the working folders, fetches every branch of every clone on a timer. The clones don't know it exists. There's nothing to install in them and nothing to forget.

![Before, each clone had to push its own commits and some never did; now one store fetches from all of them](images/2027-01-02-exit-code-push-pull.svg)

It only ever gains. Fetches don't prune, and garbage collection is told never to drop anything, so a branch I delete or rewrite keeps its old commits there.

The surprise was shallow clones. Fetch from one into an ordinary repo and git exits 0, having copied nothing:

```python
shallow = (source.repo / ".git" / "shallow").exists()
return [Problem(source.name, name,
                "it is a shallow clone, and git copies nothing from one" if shallow
                else details[name] or "git reported success but copied nothing")
```

That last message is there because the exit code never decides anything. After each fetch the store compares the tip it holds with the tip in the clone. If they differ there is no backup, whatever git said.

It's still one disk. Code branches can also be copied to a fork on GitHub, but only to an account I've named, and nothing goes until I name one. Notes never leave the machine.

## The red tests were telling the truth

The test suite had been failing on `main` for so long that I'd stopped reading it. Claude went through 42 failures one at a time, asking of each whether the test or the code was wrong. Most of the tests were simply out of date. About a third weren't.

The one that bothered me is called `test_keeps_target_without_a_pom`. Archiving a clone clears out build output first, to save space, and it did that by name: `target`, `build`, `dist`, `out`. If you had a folder called `build` with your own uncommitted files in it, they went too. Somebody had thought of that and written a test for it. The test failed, correctly, among dozens of others.

Now a name isn't enough. A folder like that goes only if git ignores it or there's a build file beside it, and never if it holds tracked files.

![Archiving used to delete by folder name; now it needs evidence that the folder is build output](images/2027-01-02-exit-code-delete-evidence.svg)

## Twenty, until we checked

The last piece has the same shape. When a branch lands I record the commit it landed as. If another session then rebases `main`, that commit gets a new ID and my record points at nothing.

Across this machine 26 records had gone stale that way, and for 20 of them there was exactly one commit on `main` with the same author date, title and change. It looked like 20 easy repairs. But a matching last commit says nothing about the commits before it. Once we also required everything up to that point to be on `main`, 8 were left. We looked at the ones that dropped out and their missing commits had all landed in a reworked form, so nothing was lost. The code can't know that, so it repairs the 8 and keeps warning about the rest.

Git said the fetch worked. The suite was red as usual. The last commit matched. Each of those is a stand-in for the thing I wanted to know, and each time the real question cost one more comparison. I suspect there are more of these, and the place to look is anywhere a script reports success without reading back what it did.

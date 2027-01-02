---
name: work
description: >
  Use when the user says "work", "work done", "work end", "work pause",
  "work resume", "work start", "work continue", "work next", "work sync",
  "work skip", "work defer", "work audit",
  or "work find" — detects current
  branch state and routes to the correct work lifecycle skill automatically.
  "work" or "work continue" carries on with the current item. "work start"
  or "work next" moves on to the next item (gates on active work).
  "work done" marks the current item done without starting the next.
  "work skip" leaves the item in position and moves to the next.
  "work defer" moves the item to deferred or removes it from queue.
  "work end" closes the branch. "work pause" saves state. "work resume"
  restores a paused branch from the stack. "work sync" lands completed
  work without closing the branch. "work find" discovers and populates the
  queue with new work. "work audit" checks state assertions without stopping.
---

# work

Unified entry point for the work lifecycle. Routes to Python-driven
pipelines for mechanical operations. The LLM handles judgment steps;
`project/work.py` handles routing and mechanical execution.

---

## Never switch branches yourself

Never create, check out or switch a branch with git. The pipeline manages
branches in every repo — project, workspace and slot clones — atomically.
If the repos look out of step, run `work.py continue` and relay what it
says. It detects the alignment state and either repairs it or returns a
decision for you to present.

---

## Command table

| Invocation | Run |
|------------|-----|
| `work` | `python3 ~/.claude/skills/project/work.py continue` |
| `work continue` | `python3 ~/.claude/skills/project/work.py continue` |
| `work start` (no issue) | `python3 ~/.claude/skills/project/work.py start` |
| `work next` | `python3 ~/.claude/skills/project/work.py next` |
| `work done` | `python3 ~/.claude/skills/project/work.py done` |
| `work skip` | `python3 ~/.claude/skills/project/work.py skip` |
| `work defer` | `python3 ~/.claude/skills/project/work.py defer` |
| `work defer --remove` | `python3 ~/.claude/skills/project/work.py defer remove=yes` |
| `work start #N` | `python3 ~/.claude/skills/project/work.py start issue_n=N` |
| `work pause` | `python3 ~/.claude/skills/project/work.py pause` |
| `work resume` | `python3 ~/.claude/skills/project/work.py resume` |
| `work find` | `python3 ~/.claude/skills/project/work.py find` |
| `work wrap` | `python3 ~/.claude/skills/project/work.py wrap` |
| `work end` | `python3 ~/.claude/skills/project/work.py end` |
| `work audit` | `python3 ~/.claude/skills/project/work.py audit` |
| `work sync` | → **work-end** (close.py) |

Stay where the session started. The script resolves context from cwd
via topology — if you cd to a different repo it resolves to that repo
instead, with no way to detect the mistake. In a slot, stay at the
slot root. Otherwise stay in the project directory. Do not run
`ctx.py` first.

**Two intents.** `work` and `work continue` mean "carry on" — keep
working on the current item. `work start` (no issue) and `work next`
mean "move on" — begin the next item. When an item is active, "move on"
gates: the user must release it first (done, deferred, move down, or
cancel).

**Multiple issue scheduling.** When the user provides multiple issue
numbers (`work start #42 #43 #44`): run `plan_manager.py append` to add
them all to the queue. If there is no active work, run `work.py start`
— it picks up the first open item. If work is already in progress, the
new issues are queued after the current work; continue as normal and
they will be reached in order via `work next` after each item is released.

**Before a named start.** `work start #N` on a working branch whose
active queue item is not #N returns `DECISION=another_item_active` with
three options. Present them and wait for the user's choice, then call
back with `step_done=named_start_gate choice=<option>`:

1. `start_now_push_active_down` — deactivate the current item, push it
   one position down, move #N to the top, and start it
2. `queue_after_active` (Recommended) — add #N right after the current
   active item so it's next, keep working on the current item
3. `continue_current` — ignore the start request entirely

If #N is already the active item, `work.py` routes to `continue`
instead.

---

## Reading the output

The script prints KEY=VALUE lines. **Never echo these to the user.**
Translate every KEY=VALUE into plain English. "NEXT_ITEM=org/repo#42"
becomes "next up is #42." "DONE_WAITING=2" becomes "2 items waiting to
land." "PUSHED=4" becomes "4 commits pushed." If you catch yourself
writing a KEY= name in user-facing text, stop and rephrase.

The tables below are a decode reference for you, not output format.

### Alignment output

Printed first, and only when the project and workspace disagree
about which branch is checked out:

| Line | Meaning |
|------|---------|
| `ALIGNMENT_REPAIRED=<state>` | The repos were out of step and have been brought together. Tell the user in one line, with `ALIGNMENT_ACTIONS=`, then carry on |
| `ALIGNMENT_ACTIONS=<what was done>` | Each change made, separated by `; ` |
| `ALIGNMENT=<state>` | The repos are out of step and no repair is safe. An `ACTION=decision` follows with `DECISION=alignment_<reason>` |

### Route output

Printed before the pipeline runs:

| Line | Meaning |
|------|---------|
| `ROUTE_REASON=<reason>` | Why this route was chosen (always present) |
| `ISSUE=<ref>` | The issue the route concerns |
| `ACTIVATED=<ref>` | An open item was activated in the queue |
| `COMMAND=<pipeline>` | The pipeline that will run (`start`, `continue`, `done`, `resume`) |
| `OFFER=wrap_or_continue` | Finished items are waiting — present the wrap-vs-continue decision below, with a recommendation, before doing anything else. Do not skip it and do not offer work-end per issue |
| `DONE_ITEMS=<ref@branch,...>` | Items finished on their branch, awaiting the close ceremony |

### Pipeline output

After routing, the pipeline runs and prints one of these terminal lines:

**`ACTION=<judgment step>`** with `HANDLER=<path>` — Read the handler
file and do what it says, then resume the pipeline:

```
python3 ~/.claude/skills/project/work.py <COMMAND> step_done=<step> outcome=completed
```

Use the `COMMAND=` value printed in the route output, not the word the
user typed. To skip: `outcome=skipped`. If blocked:
`outcome=blocked block_reason="..."`.

**`ACTION=complete`** — The pipeline finished. Report the `SUMMARY=` line.

**`ACTION=stop`** with `NEXT=` — Nothing to run. Tell the user what
`NEXT=` says and run nothing else.

**`STOP_REASON=competing_plans`** — This area has two plan files with
open items, so no command can tell which queue is real. Name both files
to the user, run the merge from `NEXT=` as a dry run, and show what it
would add, every item whose state differs, and every tracked file it
would remove. Apply it only once they
agree. Never edit, move or delete either file yourself.

**`ACTION=decision`** with `DECISION=`, `DETAIL=`, `OPTIONS=` — Present
the options with a recommendation and wait. Never run git to resolve
it yourself.

**`DECISION=current_item_not_released`** — The user typed `start` or
`next` while an item is active. Read `handlers/move-on-gate.md` for the
four options (done, deferred, move_down, continue_current). After the
user chooses, call back with:

```
python3 ~/.claude/skills/project/work.py <COMMAND> step_done=move_on_gate outcome=completed choice=<option>
```

If the working tree has uncommitted changes, the pipeline returns
`ACTION=stop` instead — the user must commit or stash first.

**`DECISION=no_code_changes`** — `work done` was called on a branch
with no source code commits (only lifecycle files like `.plan`). The
work is not done. Present the three options from `OPTIONS=` and
recommend the one that fits the situation. After the user chooses,
run `work skip`, `work defer`, or `work defer remove=yes`.

**`ACTION=error`** — Report `ERROR=` and `DETAIL=`. If `RETRY=` is
present, re-run the same command.

**`UNPUBLISHED=<repo> commits=N`** — on a command's first call: landed work
that GitHub does not have. Tell the user in one sentence which repo and how
many commits. `behind=M` means GitHub also has commits that repo lacks; the
next `work end` brings the two together before it lands anything. `work end`
publishes its own repos; otherwise never publish without the user saying so.

**`BACKUP_MISSING=<area> branch=<name> reason=<why>`** — on a command's first
call: a branch with no current copy in the area store. Tell the user in one
sentence which branch and why. It does not stop the command.
**`BACKUP_NOT_RUNNING=<detail>`** — the backup timer has stopped or was never
installed, so new work in other slots and clones is not being copied. Say so and
offer `python3 ~/.claude/skills/project/area_backup.py timer install`.

**`ACTION=user_input`** — A judgment step failed repeatedly. Report
`STEP=`, `REASON=` and `ATTEMPTS=` to the user and ask what to do.

### ACTION → handler table

| ACTION | Handler |
|--------|---------|
| `resolve_issue` | Read `handlers/resolve-issue.md` |
| `branch_name` | Read `handlers/branch-name.md` |
| `platform_coherence` | Read `handlers/platform-coherence.md` |
| `check_protocols` | Read `handlers/check-protocols.md` |
| `brainstorm_offer` | Read `handlers/brainstorm-offer.md` |
| `load_context` | Read `handlers/load-context.md` |
| `stack_pick` | Read `handlers/stack-pick.md` |
| `present_candidates` | Read `handlers/present-candidates.md` |
| `deferred_check` | Read `handlers/deferred-check.md` |
| `resolve_conflict` | Read `handlers/resolve-conflict.md` |
| `recover_plan_offer` | Read `handlers/recover-plan-offer.md` |
| `clone_guard` | Read `handlers/clone-guard.md` |
| `squash_review` | Read `handlers/squash-review.md` |

The output includes `HANDLER=<path>` when a handler file exists. Read
from `HANDLER=` first; fall back to this table for steps without one.

**Cross-repo re-invocation:** When a handler produces `SWITCH_REPO=<name>`,
the active project has changed. Make the follow-up call from that
project's directory, with no context arguments: the script resolves
the new project context itself. Do not carry paths over from the
earlier call.

---

## Wrap and end

`work wrap` and `work end` are the end-of-session sequence. Run the command
and do each step it hands you, in the order it hands them; never run the steps
from memory or out of order.

| | `work wrap` | `work end` |
|---|---|---|
| Review, diary entry, loose ends filed and queued | yes | yes |
| Is the active item finished? Mark it done if so | yes | yes |
| Land what is marked done; publish | no | yes |
| Handoff | yes | yes |

- **`work wrap`** changes nothing outside the working branches: nothing is
  landed or published. Use it at the end of any session.
- **`work end`** also lands every item marked done and publishes.
  Typing it is the user's go-ahead to publish exactly what the ceremony
  covered: its own project (or the repos of its slot or clone)
  and their landed blog entries. Never publish or post anything the
  sequence did not, and never look for other repos that are ahead.
- It can be run part-way through the queue. An unfinished active item is never
  landed; it stays active on its branch.

The `item_finished` step needs an answer, not just completion:

```
python3 ~/.claude/skills/project/work.py <wrap|end> step_done=item_finished outcome=completed finished=yes
python3 ~/.claude/skills/project/work.py <wrap|end> step_done=item_finished outcome=completed finished=no
```

If a mechanical step fails the sequence stops with `ACTION=error` and `STEP=`.
Fix what it names, then run the same command again: it resumes at that step.
Do not carry on by hand. Three of these stops are about GitHub:

- `STEP=land` saying a repo could not be brought up to date because of
  uncommitted changes: somebody is working in that canonical checkout. Ask the
  user; never commit, stash or discard it for them.
- `STEP=land` naming a conflict with the remote: GitHub and the canonical repo
  both changed the same files. Nothing was landed. Show the user the files and
  agree the resolution; never rebase, reset or check out in a canonical repo.
- `STEP=publish` or `STEP=publish_blog`: the work is landed on disk but is not
  on GitHub. Say so first and plainly. Do not write the handoff as if the work
  were finished. If it cannot be fixed now, `work wrap` writes the handoff, and
  every later `work` command repeats that the work is unpublished.

The `squash_review` step is a judgment step — it
presents branches needing review via `ACTION=squash_review` with `BRANCHES=`.
Read the handler and invoke `git-squash` on each branch, then report
`step_done=squash_review`. Trivial branches (one substantive commit plus WIP,
or all-chore) are handled mechanically by `auto_squash` before `squash_review`
runs. A branch of only WIP commits comes to you: it needs a real message.
Landing refuses an unreviewed branch in every layout (`squash_review_needed`).

When it completes it prints one `STEP_<NAME>=` line per step. Summarise these
as readable prose for the user — what landed, what published, what was skipped
and why. Never echo raw `STEP_X=` lines or KEY=VALUE output. If there is an
`ATTENTION=` line, tell the user what could not be done and why.

The `THEN=` continue pipeline is auto-executed by `work.py` — do not run it,
do not mention it to the user, and do not reference it in any form (not as
"THEN=", "the THEN pipeline", "auto-advanced", or any paraphrase). It is
invisible plumbing. If it activates the next item, say what the next item
is — not how it got there. Handle any judgment steps from the continue
pipeline's output as usual, then stop without beginning the work.

---

## Finishing an item

When the active issue's work is complete, run:

```bash
python3 ~/.claude/skills/project/work.py done
```

It marks the item done on its branch and offers wrap-vs-continue.

**Done closes the GitHub issue.** `done` on a feature branch marks the
active item *done on its branch*, closes the GitHub issue immediately,
and activates the next one. Nothing is landed — `work end` lands and
stamps every done item in queue order. Never tick a checkbox or run
work-end just to move to the next issue.

**After done, "Continue" means** `work.py continue` on the next item.
Where its branch starts is decided by the queue, not by you:
`create-branches` stacks it on the branch just finished, in every repo,
unless the item is marked `(from main)`. Tell the user whether the new
branch was stacked on the previous one or cut from main, and what
issue it's for — never pick a start point or run `git checkout -b`
yourself.

---

## Fallback: merge conflict in .plan

If routing returns unexpected results (wrong issue, missing items), check
whether the `.plan` file contains merge conflict markers (`<<<<<<`). If
it does, stop and show the user both sides of the conflict. The queue is
the only record of what is finished and what is waiting: never delete or
hand-edit it. Once the user has said which side is right, restore that
version with git and re-run the pipeline.

---

## Wrap-vs-continue decision

The pipeline output includes the next item's title, scale, complexity,
and how many done items are waiting. Use these to make the recommendation
— do not search for or request the data separately.

Present four things, then recommend:

1. **Context usage** — approximate percentage of the context window used.
   Do NOT trust `<total_tokens>` — compression resets it, so it always
   reads ~15M. Instead estimate from session work: each issue/task
   consumes roughly 10-20% of the window. A session that has completed
   3+ issues is likely past 50%. If you can't recall specifics from
   early in the session without re-reading, compression has happened.
2. **Next task** — the issue number, title, scale and complexity from the
   pipeline output. If scale is "unknown", estimate from the title.
3. **Relevance to current context** — does the next task build on what
   this session worked on, or is it a topic change?
4. **Recommendation with reasoning** — one of:

| Situation | Recommend |
|-----------|-----------|
| Enough room | **Continue** |
| Not enough room | **Wrap and stop** |

Done items piling up is normal and cheap — `work done` is one line,
done items sit safely until the user asks for `work end`. Never recommend
"end then continue": the ceremony is expensive (review, diary, issues,
squash, land, publish, blog, handoff) and wastes the context the
session has already built. Run `work end` once, when stopping.

**Never tell the user to run `work end` next session.** A fresh session
lacks the context the current session built — it gets confused trying to
close work it didn't do. If work end is needed, do it in this session.
If there isn't room, wrap and let done items pile up. The user will
run work end when they're ready.

Examples:
- "Continue — context is ~30% used, next task is S/Low and builds
  directly on the work we just did"
- "Wrap — context is ~60% used, next task is a topic change, fresh
  session will reason better"
- "Wrap — context is ~70% used, 2 done items waiting; they'll land
  when you run work end"

Compressed context is not always bad — when the session moved in one
direction, compressed understanding is still better than a cold start
that has to re-read everything. Wrap when the next task is a topic
change where compressed context adds noise, not signal.

After the user decides, record the recommendation and choice:

```bash
python3 project/worktrace.py record context-budget repo=$WORKSPACE branch=$BRANCH \
    recommendation=continue next_issue=$NEXT_ITEM next_scale=$NEXT_SCALE chosen=continue
```

**Keeping scale/complexity in sync.** When you change a scale or
complexity label on a GitHub issue, also update the queue item:

```bash
python3 work-slot/plan_manager.py set-scale <queue_path> ref=<ref> scale=<S> complexity=<Med>
```

---

## Mid-task context monitoring

While working on an item, watch for signs that the context is running
long relative to what remains on the task. If the item has consumed a
large share of the context window and there is still substantial work
ahead, suggest `work wrap` before context is exhausted — not after.

Signals: you can no longer recall details from the start of the session
without re-reading; the task is growing beyond its original scale
estimate; you are on your third or fourth sub-problem within the same
item.

This is a judgment call, not a hard threshold. A short item that is
almost done should finish. A large item with hours of work ahead should
wrap early enough for the handoff to capture context while it is fresh.

---

## Issue listing format

When presenting the queue, listing issues, or showing upcoming work,
always use this table format:

| Column | Always show |
|--------|------------|
| `#` | Issue number |
| Title | Issue title |
| Scale | XS / S / M / L / XL |
| Complexity | Low / Med / High |
| Blocked by | Issues or cross-repo deps that gate this |
| Blocks | Issues waiting on this one |
| Notes | Status, branch, key context |

Infer Scale, Complexity, Blocked by, and Blocks from issue labels,
body, and cross-references. If not determinable, show `—`. Never
omit columns to save space.

This applies to: load-context queue display, wrap-vs-continue next
item, present-candidates, and any ad-hoc issue listing the user
requests.

---

## Close / Sync

`work end` runs `project/work.py end` (see Wrap and end above); the atomic
ceremony in `work-end/close.py` is one of its steps. `work sync` still
invokes the `work-end` skill directly.

---

## Skill Chaining

**Routes to:**
- `work-start` — for `start` and initial `work` commands
- `work-pause` — for `pause` command
- `work-resume` — for `resume` command
- `work-end` (close.py) — for `end` and `sync` commands
- `handover` — when user picks "wrap" from contextual options

**Complements:** `quick-fix` — lands small changes on the base branch without a feature branch

**Uses:**
- `project/work.py` — Python-driven pipeline for start/continue/done/pause/resume/find
- `project/work_route.py` — decides from the queue what `continue` runs
- `project/alignment.py`, `project/alignment_repair.py` — check, and where safe repair, that project and workspace are on the same branch

**This skill routes and dispatches.** Mechanical execution lives in
`work.py`. Judgment step details live in `handlers/*.md`. Close ceremony
lives in `close.py`.

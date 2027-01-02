# Work Lifecycle: Maintainer Guide

**Update this file in the same change that makes any part of it untrue, and add what you learn** (a new rule, a failure and its lesson, an area to watch). You are expected to edit it; a lifecycle change without the matching update here is not finished.

For a session that has to maintain or improve soredium's work lifecycle (start, wrap, end, landing, publishing, queues, slots, clones, the worklog) and was not there when it was built.

Written 2026-11-20 against `main` at `14aa10d`; revised after an independent review the same day. Step lists, decision names and file roles were printed from the code, not recalled. Where something is believed but was not checked, it says so. `CLAUDE.md` states the conventions; this guide adds how they work and why. Where the two overlap, `CLAUDE.md` is the reference and this file points to it.

Read sections 1 to 4 before changing anything. Use the rest as reference.

---

## 1. Ten rules that are not negotiable

Each of these exists because breaking it lost or nearly lost real work.

1. **Canonical repos are the sync point and are never edited by hand.** The repos directly under `~/claude/<family>/` are canonical. Never stash, reset, check out, or abort a rebase or merge in one. Another session may be mid-operation there.
2. **Only canonical publishes.** A slot or clone has one remote, `local`, pointing at its canonical repo. Nothing pushes from a slot, a clone or a working branch. Publishing is `project/canonical_sync.py publish <repo>`.
3. **Linear history.** No merge commits on a base branch. Landing is rebase then fast-forward.
4. **No squashing outside the `git-squash` skill.** The ceremony lands a multi-commit branch only when `refs/squash-reviewed/<branch>` equals the branch tip. `close.py` checks this itself, in every layout (#735).
5. **A read never writes.** Reading the queue, detecting state and resolving context change no file. See `docs/protocols/a-read-never-writes.md`.
6. **One plan per area of work, at one fixed place, never synced.** `queue_path.queue_dir()` is the only place that decides where it is. Commands take the slot or clone directory, never a file found on disk; writes to any other plan are refused, and every command stops when a second plan has open items. See section 5.
7. **Nothing is deleted.** Not anything in the area store (6.7). Not branches (ask the user, always), not attic slots, not `refs/rescue/*`, not files a clone inherited. Tools keep backups under dated names.
8. **A failed step stops; it is never skipped.** A failed commit, land or publish is reported as a failure. Never report success because the next step happened to run.
9. **Issue references are `owner/repo#N` everywhere**, including commit messages written by hand.
10. **Claims are observed, not assumed.** Run it, read the output, then say it. If a claim is about git behaviour, reproduce it in a scratch repo first.

If a change you are about to make conflicts with one of these, stop and ask the user. Do not reason your way around it.

---

## 2. Vocabulary

| Term | Meaning |
|---|---|
| Family | A directory of related repos: `~/claude/hortora/`, `~/claude/casehub/` |
| Canonical repo | `~/claude/<family>/<repo>`. The one copy that talks to GitHub |
| Project repo | The code repo (for example `soredium`) |
| Workspace | A directory holding methodology artifacts: handoff, pipeline state, plans. For canonical repos it is a companion git repo at a configurable location (e.g. `~/claude/public/soredium`). For slots and clones it is a plain `wksp/` directory inside each project clone — git-inited locally, no remotes, no connection to canonical. Workspace state never flows back to canonical |
| Base branch | `main` (occasionally `master`) |
| Slot | `~/claude/<family>/slots/<N>/`: clones of several project repos cut for one piece of work, with a `.slot` file at the root. Each project clone has a local `wksp/` directory. Archived to `slots/attic/<N>/` when done |
| Permanent clone | `~/claude/<family>/clone/<repo>/`: one project clone with a local `wksp/` directory, plus `.slot` and `.permanent`. Never archived. Legacy clones may still have sibling workspace git clones; the close ceremony skips them |
| Area of work | One slot, one clone, or one canonical workspace. The unit that owns a queue |
| Queue | The list of issues for an area and its state (`.plan`; it was called `.queue` for a while in late 2026) |
| Landing | Getting a branch's commits onto canonical's base branch, on disk. `work end` brings canonical up to date with GitHub first |
| Catching up | Putting canonical's base branch on top of GitHub's before anything lands on it (`canonical_sync.catch_up`) |
| Publishing | Pushing canonical's base branch to GitHub |
| Promotion | Writing artifacts (blog entries, specs, ADRs) directly into the project repo's `docs/` |
| Stamp | An empty commit on a closed branch: `chore: branch closed — landed as <SHA> on <base>` |
| Ceremony | `work-end/close.py`: the code that lands, stamps and advances the queue |

A family opts in to permanent clones with the marker `~/claude/<family>/.clone-enabled`. Today only `hortora` has it, and only `soredium` has a clone. In casehub people still work in canonical repos and numbered slots.

---

## 3. How to work on this codebase

### 3.1 Where

Work on soredium happens in the permanent clone, not in canonical:

```
~/claude/hortora/clone/soredium/
    .slot  .permanent
    wksp/              local workspace (git-inited, no remotes)
    soredium/          project clone   (remote: local)
        .notes/        worktree on the orphan `notes` branch; the plan is .notes/.plan
```

Open the session in the project clone (`soredium/`). Running `work` in canonical soredium presents a `DECISION=clone_guard` decision: open the existing clone (or create one if it doesn't exist yet) and tells you where to go.

### 3.2 The loop for one item

```
cd ~/claude/hortora/clone/soredium/soredium
python3 ~/.claude/skills/project/work.py start issue_n=<N> "issue_title=<title>"
python3 ~/.claude/skills/project/work.py start step_done=<step> outcome=completed|skipped [key=value]
# ... edit in ../soredium, test, commit there ...
python3 ~/.claude/skills/project/work.py end          # or: wrap
```

Each call prints `ACTION=<step>`. A judgment step names a handler file under `work/handlers/`; read it, do what it says, then report with `step_done=<step> outcome=completed|skipped`. Mechanical steps run by themselves.

- **Start the item before editing.** Edits made first land on the clone's `main` and get carried as strays.
- **Never start work on an issue the queue shows as closed.** `start` answers `DECISION=named_issue_already_closed`. File a follow-up issue and start that.
- **Commit after every change that passes its tests.** Commit messages need an issue reference: `Refs Hortora/soredium#N`.
- **Check the result of a test run before committing.** A pipe to `tail` hides the exit status; read the summary line.

### 3.3 After landing

```
cd ~/claude/hortora/soredium
python3 scripts/claude-skill sync-local --all -y          # install into ~/.claude/skills
python3 project/canonical_sync.py publish <repo>          # only with the user's go-ahead
```

`work end` publishes the repos in its `SCOPE=` line; typing it is the go-ahead for exactly those. Anything else needs the user to say so each time.

Sessions that loaded a skill before an install keep the old text until they reload it. The Python scripts they call are the new ones immediately.

### 3.4 Running tests

- `python3 -m pytest tests/<file> -q -n 8` . Use `-n 8` (pytest-xdist) always; suites build real git repos.
- In a **canonical** repo add `-p no:cacheprovider` so the run leaves no files behind.
- The full suite is about 5,200 tests and takes about 40 minutes. Run it in the background and wait for the notification. Do not poll.
- Fast, high-value subsets:
  - queues: `tests/test_one_plan_per_area.py tests/test_queue_io.py tests/test_queue_home.py tests/test_notes_store.py tests/test_queue_notes_integration.py tests/test_ctx_reads_only.py`
  - wrap and end: `tests/test_work_wrap_end.py tests/test_wrap_scope.py` (several minutes)
  - ceremony: `tests/test_close.py tests/test_close_batch.py tests/test_close_integration.py tests/test_clone_work_end.py` (10 minutes or more)
  - landing and publishing: `tests/test_canonical_sync.py tests/test_landed_check.py`
  - worklog: `tests/test_worktrace.py tests/test_worklog.py`
- CI has no `~/.claude`, no editor and no terminal, and its filesystem is case-sensitive. A test that passes only here usually leans on an installed copy. To check, run it with `HOME` set to an empty directory, `TERM=dumb` and `EDITOR` unset.
- `tests/conftest.py` also puts a `gh` that always fails first on `PATH`: the ceremony tests used to call the real one, `gh issue close` included. A test that needs an answer from GitHub supplies its own `gh`.
- `work wrap` and `work end` start a follow-up command whose output comes after their own. A test helper splits the two at `THEN_EXECUTING=`; read together, the follow-up's `ACTION=` replaces the one under test.
- `tests/conftest.py` sets a generated `GIT_CONFIG_GLOBAL` and a session-wide temporary `HORTORA_WORKLOG_DB` at import. Tests must never reach `~/.gitconfig` hooks or `~/.hortora/worklog.db`. If you add another machine-wide resource, isolate it the same way: at conftest import, not only in a per-test fixture.

### 3.5 This machine's command restrictions

Hooks block some shell forms. When a command is refused, change its form; do not retry it.

- Use `git -C <path> ...`, never `cd <path> && git ...`.
- Do not use `grep` or `cp` on the command line in project directories (a hook blocks them). Read files with the Read tool, or write a small Python script to the scratchpad and run it.
- No shell loops, no `find -exec`, no backslash line continuations, no multi-line `python3 -c "..."`. Put anything longer in a script file.
- zsh does not split a variable into words: `$CMD arg` runs one program named by the whole string. Use a wrapper script.
- A commit to `HANDOFF.md` is blocked until `handover/wrap_orchestrator.py` has completed. That is deliberate.
- `.plan`, `.meta`, `.slot` are written only through `plan_manager.py`, `plan_io` and `slot_io`. Never edit them directly.
- Never use or suggest `--no-verify`.

---

## 4. The lifecycle

### 4.1 Commands

All go through `project/work.py <command>`. Routing decisions come from `project/work_route.py:route()`, never from the model.

Steps as defined in `PIPELINES` (`*` marks a judgment step with a handler):

| Command | Steps |
|---|---|
| `start` | process_archive_requests, sync_main, resolve_issue*, stacked_pr_detect, branch_name*, flyway_scan, create_branches, recover_plan, recover_plan_offer*, design_routing, scaffold, commit_scaffold, platform_coherence*, check_protocols*, garden_search, load_specs, check_intellij, brainstorm_offer* |
| `continue` | auto_resolve_transient, lifecycle_continue*, sync_queue_branch, health_check, load_specs, load_context* |
| `done` / `next` | lifecycle_next*, advance_issue, tick_github, context_refresh, deferred_check* |
| `skip` | abandon_item, return_to_base |
| `defer` | abandon_item, return_to_base |
| `pause` | wip_commit_project, wip_commit_workspace, push_and_stack (nothing is pushed, despite the name) |
| `resume` | stack_pick*, pop_stack, checkout_branches, rebase, reset_wip, sync_queue_branch, context_resume* |
| `find` | refresh_cache, query_recommendations, present_candidates*, populate_queue |
| `wrap` | review*, diary*, file_issues*, item_finished*, mark_done, commit_queue, handoff* |
| `end` | review*, diary*, file_issues*, item_finished*, mark_done, commit_queue, auto_squash, squash_review*, land, publish, publish_blog, handoff* |

`work` and `work continue` are "carry on": `work.py continue`, which resumes the active item. `work start` (no issue) and `work next` are "move on": `work.py start` / `work.py next`, which gate on active work — the user must release the current item (done, deferred, or move down) before the next one starts. `work done` marks the active item done without starting anything. `work skip` and `work defer` abandon the active item without marking it done: `skip` deactivates the item in place (it stays in the queue for next time); `defer` moves the item to the deferred section; `defer remove=yes` removes the item from the queue entirely (GitHub issue stays open). All three check out the base branch and activate the next open item. The `done` command's empty-branch guard (`apply_empty_branch_guard`) presents skip/defer/remove as options when no source code was committed.

### 4.2 Gates that run before a pipeline

In `work.py main()`, in this order. Each can stop the command and print why.

1. `apply_clone_guard`: presents `DECISION=clone_guard` when work is attempted in a canonical repo of a clone-enabled family. Options: open the existing clone or create one (if none exists), or stop.
2. `sequence_branch_check` (wrap, end): the branch the queue names must be checked out somewhere here. Checked **before** any repair.
3. `apply_alignment`: project and workspace must agree on a branch. Two states are repaired automatically; anything else is `ACTION=decision` with `OPTIONS=`.
4. `apply_state_assertions` (#717): hard-stop on state inconsistency. Checks four invariants (active item not stamped, paused branches not all closed, queue branch matches checkout, active branch checked out). Replaces the old `apply_reconciliation` which silently fixed these — now they stop with `ASSERTION_FAILED=` and `ACTION=error`. Detection reuses `project/reconcile.py`; the assertion layer is `project/state_assertions.py`. Changes nothing on failure.
5. `apply_move_on_gate`: handles `step_done=move_on_gate` from a prior `current_item_not_released` decision. Executes the user's choice (mark-done, defer-active, move-down) and re-routes as `continue`.
6. `apply_route`: for the routed commands; `_named_start` registers a named issue in the queue. For `start`/`next` with an active item, checks for dirty tree then returns `DECISION=current_item_not_released`.
7. `apply_empty_branch_guard` (done): refuses `work done` when the item's branch has no source code commits of its own in any repo of the area that has it (`_repos_with_branch`, #734); presents `DECISION=no_code_changes` with skip/defer/remove options. Defense against marking work done when nothing was done.
8. `sequence_preflight` (wrap, end): prints `SCOPE=`, `RESUMING=`, `PREFLIGHT_WARN=` (end only: scans for unpromoted artifacts and unreviewed squashes), or stops with `nothing_to_end`.
9. `begin_run`: step progress in `.work-progress` belongs to one run. For `wrap` and `end` the run key is the command alone, so a retry resumes whatever the queue now says.

**Audit command.** `work audit` runs all state assertions and reports results without stopping. Returns 0 regardless — informational only. Use it to inspect state without trying to work.

Stops and decisions you will see: `clone_guard`, `nothing_to_end`, `active_branch_not_checked_out`, `current_item_not_released`, `done_items_informational`, `workspace_not_level`, `alignment_*`, `state_inconsistency` (#717: one or more state assertions failed — `ASSERTION_FAILED=` lines name each), `named_issue_already_closed`, `named_issue_done_awaiting_close`, `another_item_active`, `item_never_started` (#668: `done` on an item with no branch), `on_completed_branch` (#668: checkout on a branch whose item is closed), `active_branch_missing` (#668: `start #N` for an item whose branch was deleted), `paused_items_all_closed` (#668: all paused branches belong to closed items), `no_code_changes` (#711: `done` on a branch with no source code commits — offers skip/defer/remove).

### 4.3 An item's states in the queue

```
- [ ] owner/repo#N — title                      unchecked
- [ ] owner/repo#N — title        ← active      being worked on
- [ ] owner/repo#N — title ← done on <branch>   finished, not yet landed
- [x] owner/repo#N — title                      closed by the ceremony
```

`mark_done` writes "done on branch" and makes the next item active. That changes `covers` in the queue state to the next item (this caused two bugs; see section 9). When no next item exists, `mark_done` and `advance` set `status: drained` and clear the branch field (#668). `mark_done` also validates the branch exists in git and rejects stamped-closed branches when `repo_path` is given.

Valid status values: `idle`, `scaffolded`, `active`, `transitioning`, `paused`, `drained`. Both `plan_manager.rewrite_plan` and `plan_io.write_field` validate against this set. The vestigial `closing:*` states were removed in #668.

Items stack by default: a new branch is cut from the previous item's branch while that item is unlanded. `refs/soredium/base/<branch>` and `refs/soredium/parent/<branch>` record what each branch was cut from (`project/branch_base.py`). An item marked `(from main)` starts from the base branch.

### 4.4 wrap versus end

- **wrap**: review, diary, loose ends filed and queued, "is the item finished?", mark done if so, handoff. It never lands, publishes, closes or stamps.
- **end**: the same, plus verify squash review, land everything marked done, publish the covered repos and their landed blog entries.
- `item_finished` is never skippable by the LLM but has a `skip_fn` that reuses the saved answer on retry (prints `ITEM_FINISHED_REUSED=<answer>`), preventing the bug where re-answering marks a second item done.
- `end` can be run part-way through a queue, any number of times.
- On a mechanical failure the sequence prints `ACTION=error STEP=<name> ERROR=<code>` and stops. Fix the cause and run the same command again; it resumes at that step.
- Before the first step, `sequence_preflight` prints `PREFLIGHT_WARN=` with all blockers (unreviewed squashes) so the session sees everything upfront.

Errors from pre-land steps and `land`:

| STEP | ERROR | Do |
|---|---|---|
| `auto_squash` | (never fails) | Mechanically squashes trivial branches: one substantive commit plus WIP, chore or style ones (its whole message is kept), or only chore or style ones. Only the branch's own commits are touched, never those of the branch it is stacked on. When which commits are its own is in doubt (the base record is stale, or another branch ends inside it) or something is staged, it leaves the branch for review. A branch of only WIP commits goes to `squash_review`, because no subject says what changed. Every branch is named with what was decided: squashed, skipped, or not needed |
| `squash_review` | (judgment step) | The LLM invokes `git-squash` on each branch that `auto_squash` could not handle. Skipped when `auto_squash` handled everything |
| `land` | `squash_review_needed` | The branches in `DETAIL` have commits nobody reviewed. Run `git-squash` on each, then run the command again. Nothing was landed |
| `land` | `land_failed` | Read `DETAIL`. Usually uncommitted changes or a rebase conflict. Nothing was landed |

---

## 5. Queues

### 5.1 The rule

An area of work has **one plan, at one fixed place**. `project/queue_path.py:queue_dir(workspace)` returns the directory that holds it:

1. a slot or clone with `.slot` **and** the marker `.plan-root`: `.notes/` at the area root when there is a notes store with a plan, else the area root, whichever directory inside it you asked from
2. a workspace whose `.notes` worktree (branch `notes`) already holds the plan: `.notes`
3. a workspace with its own `.plan`: the workspace
4. a slot or clone without the marker whose plan is not where you asked from: its root, or the only clone that has one
5. a workspace with a `.notes` worktree and no plan yet: `.notes`
6. otherwise the workspace

An area not converted since #707 still has its plan in `.notes/queue/<slug>/` with a pointer in `.notes/.active-slug`. It is read there until it is merged (5.3). Nothing creates that layout any more.

Three things hold the rule, so that no caller has to remember it:

- **Writers refuse any other file.** `plan_io._write_and_commit` calls `check_plan_path`, which raises `WrongPlanError` naming the plan in use. `plan_manager.py` takes the slot, clone or workspace directory; given another plan file it prints `ERROR=wrong_plan` and `USE=`.
- **Every command stops on a second plan.** `work.py:one_plan_problem` finds it. `apply_one_plan_gate` runs before any pipeline and returns `ACTION=stop`, `STOP_REASON=competing_plans` with both files, and `close.py` makes the same check itself because `work sync` runs it directly. A plan under `design/`, or in a `.notes` folder that is not a notes store, counts as well: no command reads it.
- **Nothing else creates, moves or deletes one.** `scaffold.py` keeps a plan that exists, `recover_plan.py carry-forward` refuses, and `clone_manager` copies the backlog a new clone inherited into its notes store once, at creation. No skill or handler tells a session to write one.

### 5.2 Why

`git clone` used to copy a workspace repo's whole tracked backlog into every workspace clone, so a slot of several repos had several differing queues, and which one a tool used depended on the current directory (casehub slot 196 had five). Later the slug folders (#707) made the place depend on the checked-out work, while three writers still used the flat one. In #721 a session found the leftover with `find`, `plan_manager.py` accepted edits to it, and `work continue` reported an empty queue.

### 5.3 Inspecting, switching and merging

```
python3 ~/.claude/skills/project/queue_home.py show  <dir>
python3 ~/.claude/skills/project/queue_home.py merge <dir> [drop=<ref,ref>] [--apply]
python3 ~/.claude/skills/project/queue_home.py adopt <slot-dir> from=<dir> [--apply]
```

`merge` leaves the area with one plan at the fixed place. The plan in use wins on order and state; items and deferred entries only another plan has are added; placeholder titles and missing scales are filled in. Read `STATE_DIFFERS` lines before applying: one plan says done and the other open. `drop=` leaves out items the user says are obsolete. Queue lines the parser cannot read are kept under Deferred (`UNREADABLE_KEPT_AS_DEFERRED`). Every original is kept as `.plan.before-merge-<date>`. `TRACKED_FILE_REMOVED` names a plan that git tracked: commit its removal on the base branch (`scripts/untrack_plan.py`), or the next checkout brings it back and work stops again.

A slot without the marker is refused (`adopt_first`): merging from inside one clone would take the queue away from the rest of the slot.

`adopt` gives an unmarked slot its root queue (#577). Both are dry runs without `--apply`, and both belong to the owner of the area: ask before running them anywhere but your own.

### 5.4 Things that must stay true

- In a marked area, the `.plan` inside a clone is inherited backlog, not this area's work. Never read it as a fallback, commit it, call it stale or delete it.
- No script builds a plan path by hand. Ask `queue_dir`, `plan_in_use`, or `slot_plans` for every plan that may hold a slot's work.
- A plan is never a stale marker. Re-entering a slot used to delete `.plan` from its clones, also when that was the live queue.
- `read_queue` changes no file. An old `.queue` is understood where it lies; only `ensure_queue_file`, on a write path, converts it, and the original stays as `.queue.bak`.
- `queue/<branch>/` in a notes store holds work notes only, never a plan.
- Whatever makes another item active must also clear `branch` and set `covers`. `mark_done`, the skip, defer, remove and move-down commands and `reorder_queue` do. Two paths still do not: `advance` leaves the old `covers`, and `deactivate` followed by `activate` leaves the old `branch`. `reorder_queue` did not either, so "start now, push the active item down" left the new item on the old item's branch, and `start` called it already started (#733). Hortora/soredium#724 removes the shared field. `reorder_queue` makes the first open item active unless it is called with `keep_active=True`, which "queue it after the active item" needs: an item skipped earlier sits before the active one and used to take over.
- `plan_manager.py defer title=<text>` adds to the Deferred section and `defer title=<text> remove=yes` takes it out (only the item for those repos when `repos=` is given). Neither touches the queue: `work defer` and `work defer remove=yes` act on the active item (`defer-active`, `remove-active`).
- Import `queue_path` before `worklog` in a script. Copies of `worklog` installed before #721 put the installed `project/` first on the path, and repo code then ran against installed modules.

### 5.5 Other state files

| File | Where | Notes |
|---|---|---|
| `.work-progress` | workspace | Step progress for the current pipeline run (`project/progress.py`). Tracked in git and modified by the pipeline. `close.py:commit_pipeline_files` commits it before rebase; still tracked until the second half of Hortora/soredium#587 untracks it |
| `.pause-stack` | workspace `main` | Paused branches (`project/stack.py`). Entries still store bare issue numbers |
| `.close-state` | workspace | Written while the ceremony lands. A stale one is ignored |
| `.landed` | slot root | Slot is ready for archive. Never written for a permanent clone |
| `.wrap-log.jsonl`, `.land-ledger.jsonl` | workspace | Logs written by the orchestrators. Same lifecycle as `.work-progress`: committed by `commit_pipeline_files` before rebase |

---

## 6. Architecture

### 6.1 Files that matter

| File | Size | Role |
|---|---|---|
| `project/work.py` | large | Pipelines, gates, routing glue. The entry point for every command |
| `project/orchestrator_engine.py` | medium | `run_loop`: runs mechanical steps, yields judgment steps |
| `project/work_route.py` | small | `route()`: what `continue` should do |
| `project/queue_io.py` | medium | Queue parse and write, reading an old `.queue` |
| `project/queue_path.py` | medium | `queue_dir`, the refusal of any other plan, finding second plans |
| `project/queue_home.py` | medium | `show`, `adopt`, `merge`, `mark` |
| `project/notes_store.py` | small | `.notes` worktree store; no remotes |
| `work-slot/plan_manager.py` | large | Queue edits by path: append, activate, mark-done, advance, detect. Older code; writes whatever path it is given |
| `project/canonical_sync.py` | large | `locate`, `land`, `land_all`, `publish_base`, `follow`, `checked_out`. The only code that moves base branches |
| `work-end/close.py` | large | The ceremony |
| `work-end/scope.py` | medium | What one `work end` may touch: `covered`, `land`, `publish`, `publish_blog`, `commit_queue` |
| `work-end/resolve_artifact_dir.py` | small | Resolves `docs/<type>/` paths in the project repo for artifact writes |
| `publish-blog/blog_routing.py`, `blog_publish.py` | medium | Which site an entry goes to; copying and committing |
| `project/branch_base.py`, `squash_marker.py` | small | The refs that record branch origin and squash review |
| `project/topology.py`, `ctx.py`, `work_state.py` | medium | Where am I: layout, context, state. Read-only |
| `project/alignment.py` | small | Project and workspace branch agreement |
| `project/reconcile.py` | small | Detection functions for state inconsistencies (pure detection, no side effects) |
| `project/state_assertions.py` | small | Pre-command state assertions (#717): wraps `reconcile.py` detection as hard-stop failures |
| `project/clone_manager.py` | small | Permanent clones |
| `work-slot/slot_lifecycle.py` | large | Slot create, archive, restore |
| `project/area_backup.py` | medium | The area store: collects every branch, reports what has no copy |
| `project/worktrace.py` | small | The one worklog recorder |
| `scripts/worklog.py` | medium | The SQLite worklog (`~/.hortora/worklog.db`) |
| `hooks/push-guard.py` | small | Blocks `git push` from a slot or working branch |

Size: large is over 1,000 lines, medium 300 to 1,000, small under 300. Small files are the focused deciders; start there.

Retired (#592): `project/lifecycle.py` and `project/work_chain.py` were deleted. Live symbols relocated: `done_fields` → `ctx.py`, `VALID_STATES` → `plan_io.py`, `is_closed`/`ClosureState` → `work_health.py`.

### 6.2 How a landing works

`canonical_sync.land_all(work)`:

1. `locate(repo)` finds the canonical repo behind a clone (its `local` remote), the base branch and the publishing remote.
2. Takes a landing lock per canonical repo.
3. Rebases every branch first, because rebase is the only step that can conflict. Nothing has moved yet.
4. For each branch: `hold` (canonical fetches the branch from the clone into a landing ref), `advance` (canonical's base ref moves by fast-forward), release, then the clone follows.
5. Returns the new base SHA and how many commits canonical now has that the remote lacks.

`land_all` itself uses no network. The ceremony calls `catch_up` before it (see 6.3), so the two never drift apart. `quick_fix.py` and `work pause` also land but do not catch up: their commits are settled by the next publish.

Canonical being ahead of its remote is normal: landed work waiting to be published. Every `work` command names it on its first call (`UNPUBLISHED=<repo> commits=N`, with `behind=M` when GitHub has commits canonical lacks). That is read from git each time; there is no marker file to go stale.

`catch_up(repos)` (`settle_base`, run before landing as well as when publishing, #730): fast-forwards canonical when it has nothing of its own, otherwise rebases its unpublished commits onto GitHub's. A conflict is an error and nothing in that repo changes. A `.plan` changed on both sides is a conflict too: it is that area's own queue, so neither copy is chosen (the automatic rule from #676 applies only to a branch being landed). A repo that cannot be moved for another reason, such as uncommitted changes in its checkout, stops the ceremony only when something is being landed in it; otherwise it is a warning and publishing stops on it. An unreachable remote is a warning, so landing works offline.

**Rewritten commits.** A catch-up gives canonical's unpublished commits new SHAs. The old ones stay under `refs/soredium/rewritten/<old tip>`. A clone whose base branch holds only those old commits is behind, not diverged, and `follow` moves it. One with its own commits on top is ahead, and landing replays only its own (`_superseded_base`). Closure refs are remapped by the caller. Stamps are not: that is Hortora/soredium#723 and #728.

**Resolving a conflict that stopped `work end`.** Show the user the files and agree how to resolve them. Do the rebase and the tests in a throwaway clone, never in canonical's checkout. Keep canonical's old base under `refs/backup/`, then, with the user's go-ahead, move it to the result and run `work end` again.

`follow(repo)` reports how a clone's base branch relates to canonical: `current`, `fast-forward`, `diverged`, `blocked`. A **diverged** clone base (commits on both sides) is never replayed onto canonical; the ceremony reports it under `not_landed`.

### 6.3 What the ceremony does

`close.py:_close(workspace, land_active)`:

1. Refuses if a repo is mid-rebase or mid-merge, or branches are misaligned.
2. Reads the queue, builds one entry per done item plus the active one, resolves each to targets (repo, branch).
3. Orders entries by what each branch was cut from; queue order only breaks ties.
4. Preflight. Refuses the whole batch if any project branch needs a squash review. Then `catch_up` for every repo it will land in, the workspace, and any repo of the slot that already holds unpublished commits. An error stops here with nothing landed and nothing stamped. Then writes `.close-state`.
5. Lands each entry, stamps each branch, clears the base and review refs, marks the item complete. A stamp is written only when the branch's content is on **canonical's** base branch; the clone's own `main` can be behind or ahead and proves nothing. An active item left out of the ceremony keeps its branch checked out (#737). A done item whose branch is in no project repo, and never was (`_had_branch`), only coordinated others: it completes, with a warning. A branch in the slot root is no evidence, because every item gets one: a project branch that was renamed or deleted stops the ceremony. Checks that run after the landing only warn when they fail; an exception there would report landed work as not landed.

6. Advances the queue. In a slot, carries stray commits (work on a clone's own base branch, excluding workspace clones) unless that base had diverged. Marks a drained numbered slot `.landed`. A permanent clone is settled and never archived.
7. Reports `LANDED_*`, `CLOSED_ITEM=`, `CARRIED=`, `NOT_LANDED=`, `UNPUBLISHED=`, `STAMP_REPAIRED=`.

It never squashes, never pushes, never archives.

Rebasing canonical changes the commits other areas' closure records name. The area whose command did the rebase updates its own records (`closure_refs.remap`); every other area repairs its own in its next ceremony (`close.py:repair_stamps`, #738). A record is repaired only when exactly one commit on the base branch is the same commit rebased **and** `landed_check.content_on_base` proves the landing. Otherwise `reconcile_stamps` keeps warning: a record pointed at any other reachable commit would only look right. The repair does not touch the stamp message on the branch (#728).

The `squash_review` pipeline step asks the same question earlier, so the session can act on it. It does not replace the check in `_close`: between #599 and #735 the step was the only check, and it skipped every repo that was its own workspace.

A repo is a **companion workspace** (`is_workspace`, no squash review, not reported as landed) only when it holds the queue of a project kept elsewhere. A repo that is its own workspace is the project. `_is_companion_workspace` decides; do not compare paths to find out. The `.workspace` marker alone is not enough: a marked repo whose `proj` link names itself is a project.

Landing strips pipeline files from a branch and rebases it. When the ceremony fails after that, `_keep_reviews` moves each review to the new tip, so a retry does not ask for it again. It does so only when everything new on the branch is a reviewed commit replayed or touches pipeline files alone. A branch whose tip moved between the check and its turn to land stops the ceremony.

A branch's own commits start at `branch_base.base_of(repo, branch, base_branch)`. Always pass the base branch: after a rebase the recorded commit is still an ancestor, and without it other people's landed commits count as the branch's own, get squashed into it, and are replayed over newer work. It steps only over commits that have landed: canonical's base branch and the remote it is published to. A clone's own base branch or a fork's can hold commits that never landed, and stepping over one drops it from the landing while everything reports success.

### 6.4 Refs and markers

| Ref or file | Written by | Meaning |
|---|---|---|
| `refs/soredium/base/<branch>` | `branch_base.record` | Commit the branch was cut from |
| `refs/soredium/parent/<branch>` | `branch_base` | Branch it was stacked on |
| `refs/squash-reviewed/<branch>` | `squash_marker.mark` (via `git-squash`) | Tip that was reviewed |
| `refs/areas/<repo path>/<branch>/tip` | `area_backup`, in the area store only | Copy of a branch; see 6.7 |
| `refs/offsite/...` | `area_backup`, in the area store only | Tip last accepted by the fork |
| `refs/backup/<clone>/<branch>` | the post-commit hook, until #729 | Old copies held in canonical repos. Nothing writes them now. Never delete. On a fork they are still written, by `area_backup` |
| `refs/soredium/rewritten/<sha>` | `canonical_sync.settle_base` | Canonical's base branch before its unpublished commits were rebased. Never delete |
| `refs/rescue/*` | by hand, before history rewrites | Never delete |
| `.slot`, `.permanent`, `.plan-root`, `.landed`, `.clone-enabled`, `.workspace` | various | Area markers; see sections 2 and 5 |

### 6.5 Publishing

- `canonical_sync.publish_base(repo)`: fetch, settle canonical's base onto the remote if it moved, push (never forced), mirror. Refuses a repo whose pre-push hook is the retired one and names `scripts/install_linear_pre_push.py`.
- **A publish that fails stops `work end`** (`scope.py publish` exits 1, `ERROR=not_published`), after trying every covered repo. Running `work end` again retries from there. `publish_blog` does the same when entries were committed to a site but not pushed; the rerun finds them by the trailer of the commit, because by then they are no longer "missing" at the site. To end a session before the cause is fixed, use `work wrap`.
- `scope.covered(workspace)` is the list of canonical repos one `work end` may publish. "Publish all" means that list and nothing else.
- Blog routing: `~/.claude/blog-routing.yaml`, plus a workspace override (`soredium/blog-routing.yaml`). One resolution detail is not what a reader would assume and was the fix for a real mis-publish: a fallback rule applies only when no project rule matched at all, never in addition to one. An untyped entry is a note. Nothing reaches an organisation's site without a rule naming its project. Run the plan and read the destinations before publishing anything by hand.
- The `publish_blog` step also refreshes already-published entries whose source changed. On 2026-11-20 that was 21 entries with repaired frontmatter.

### 6.6 The worklog

`project/worktrace.py record(action, /, repo=, branch=, **details)` writes one row to `events`. The script that performs an action calls it. Which script records which action is listed in `CLAUDE.md` under Key Skills, `worktrace.py`.

Read it with `python3 ~/.claude/skills/project/worktrace.py show limit=40 [action=<name>]`.

Rules: recording never fails the action (one `WARN=worklog_not_recorded` line on stderr); the fixed parameters are positional-only so a detail called `action` or `repo` cannot collide; only functions present in every installed `worklog.py` are called, because an older copy at `~/.claude/lib/worklog.py` may be the one imported.

### 6.7 The area store (backups)

`~/.hortora/area-backup.git` is one bare repo holding a copy of every branch of every area. `project/area_backup.py run` fills it, started every 10 minutes by a launchd timer (`area_backup.py timer install`; log in `~/.hortora/logs/area-backup.log`). It pulls: an area needs no hook, remote or marker, and nothing is written into one.

| Area | Collected |
|---|---|
| Slots, permanent clones | Every branch of every repo directly inside, and of the area's own repo, which holds the notes store |
| Canonical repos, single repos | `notes`, and branches with a base record (those `work start` cut there). Not the rest: one old branch of `casehub/neocortex` is 7 GB |
| The attic | Not collected. A slot is collected when it is archived, and its refs stay |

- **The ref is the repo's path and the branch**, each escaped by `encode`, so two stores can never share one.
- **The store only gains.** No prune, no reflog expiry, no object pruning; `core.logAllRefUpdates=always`, because git keeps no reflog for refs outside `refs/heads` by default. The settings are applied before the store appears under its name.
- **Tips decide, not exit codes.** `collect` compares after fetching. A damaged ref, which git leaves out of its listing, is reported as a branch without a copy, and a repo that does not answer is reported without stopping the others.
- **An area is known by its `.slot` file or by its place** (`slots/`, `worktrees/`, `clone/` in a family): one that lost the file is still collected.
- **Old hooks** are removed (`slot_backup_setup.py hooks --apply`) only while the timer is loaded, and only from repos the store holds.
- **Every `work` command** collects its own area first and names what is still missing (`BACKUP_MISSING=`), adds failures of other areas from the last run, and says when the timer has not finished for 30 minutes (`BACKUP_NOT_RUNNING=`). `canonical_sync.py status` names areas whose notes have no current copy.
- **Removing a repo from a slot** collects it first and refuses if that fails. Archiving collects first and warns.
- **Code goes to the forks** it went to before, as `refs/backup/<area>/<branch>`, when it has not landed, and only to forks of the one owner named with `area_backup.py send-to <owner>`. The owner's rule (2027-01-02): backup copies go to `mdproctor` only, never `casehubio`. Publishing finished work is separate (6.5) and still goes where it always did. The URL is checked, not the remote's name, and with no owner set nothing is sent. Never notes, never a workspace, never a repo without a fork.

To recover a branch, or an older tip of it:

```
git -C ~/.hortora/area-backup.git for-each-ref refs/areas/<family>/slots/<N>
git -C ~/.hortora/area-backup.git log -g --oneline refs/areas/<path>/<branch>/tip
git -C <repo> fetch ~/.hortora/area-backup.git <ref or sha>:refs/heads/<new name>
```

**What it protects against:** deleted slots, lost or rewritten branches, sessions that go wrong. **What it does not:** losing the disk. The store is on the same computer, and for notes and for repos without a fork there is no other copy. The owner accepted that on 2027-01-02. It is a plain bare repo, so a second copy is one fetch away: `git fetch <store> '+refs/*:refs/*'`.

**Also not covered:** uncommitted and untracked files, stashes, commits on no branch, and shallow clones, which are reported.

`~/.hortora/slot-backup.git` is the copy made by hand on 2027-01-01, attic included. Keep it.

---

## 7. How to change things safely

A procedure that works for a model without the full history in its head.

1. **Find the single place.** Most behaviours have one deciding function: `queue_dir`, `route`, `locate`, `follow`, `covered`, `review_status`. Change that, not its callers.
2. **Write the failing test first, on real repos in `tmp_path`.** No mocks for git. Copy a fixture from the nearest existing test file.
3. **Make the harness supply what a real caller supplies.** For "must not be led to X", hand the code X and assert X's bytes and `git status` are unchanged afterwards.
4. **Break the rule on purpose and watch the test fail.** Commit your work first, replace the deciding function's body with the old behaviour, run the tests, confirm they fail, then `git checkout -- <file>`. A test that passes with the rule removed proves nothing.
5. **For anything that reads:** enforce rule 5 with a before and after snapshot test (`tests/test_ctx_reads_only.py` is the pattern).
6. **Run the suites for every file you touched**, then the full suite in the background before landing.
7. **Check the real machine, read-only.** List files, read them, use plain `git -C ... status/log/rev-parse`. Use `queue_home.py show` for queues.
8. **Land and install, then use it for real once** and read the worklog trace. Tests did not find the two defects the first live `work end` found.
9. **Update the docs in the same change**: `CLAUDE.md` (Key Skills, Developer Workflow), `README.md` Repository Structure for a new script, `docs/protocols/` for a new standing rule.

When to stop and ask the user instead of deciding:

- anything that publishes outside a `work end` scope
- anything that rewrites history, deletes a branch or removes a file you did not create
- switching a slot's queue (`adopt --apply`) or converting a workspace layout
- two readings of the user's intent that would lead to different files being changed
- a state the tools call a `decision`: present the `OPTIONS=` with a recommendation

Reviewing someone else's branch (another session's work): read the diff and run its tests yourself. Do not accept a report. Look specifically for removed assertions, ignored return codes, `rmtree`, `reset --hard`, `push`, commits without a pathspec, and bare issue numbers. Take the commit onto your own branch with `git fetch local <branch>` and `git cherry-pick`; never touch or delete the original branch.

---

## 8. Areas to watch

Ordered by how much damage a mistake does.

1. **Anything that writes to a canonical repo.** `advance`, `checked_out`, `catch_up`, `settle_base`, `publish_base`. A bug here affects every session on the machine.
2. **Old slots.** `casehub/slots/207` holds a clone whose `main` has diverged from canonical by more than a thousand commits each way. The ceremony refuses to carry a diverged base, but any new "carry" or "catch up" logic must repeat that check.
3. **Marked areas reaching inherited files.** A reviewer found four such paths after the first implementation (health checks, `plan_manager.detect`, state detection fallback, scaffold with `force=yes`). Three are fixed. Assume more exist in code that was not read: `plan_manager.py` CLI commands, handler markdown that tells a session which path to pass, `work_route.py`, `alignment_repair.py` (Hortora/soredium#584).
4. **Shared root queue with no lock.** Two sessions in one switched slot do read-modify-write on the same file; the last writer wins (Hortora/soredium#579).
5. **`covers` after `mark_done`.** It names the next item. The `squash_review` pipeline step uses `done_items()` / `batch_entries()` to find the done item's refs and branches instead of `queue.state.covers` (#599).
6. **Run keys and progress.** `.work-progress` decides what is skipped. A wrong key either restarts a sequence or treats old steps as done. If a command behaves as if it "already did that", print `.work-progress`.
7. **Blog routing.** One wrong rule publishes to an organisation's public site. Removing published entries meant rewriting that site's history. Always run the plan first.
8. **Module shadowing.** In a subprocess the installed copy of a shared module (`~/.claude/lib`, `~/.claude/skills/project`) can be imported instead of the sibling file. New code must not assume a just-added function exists in an imported shared module. `tests/conftest.py` pins the repo's copies for in-process tests only.
9. **Tests that touch real resources.** An environment dict built at module import bypasses per-test isolation. 797 test rows had reached the real worklog before this was found.
10. **Silent `except Exception: pass`.** `work-start/scaffold.py` still swallows worklog errors this way. Prefer one warning line.
11. **Message matching on git output.** Git has several wordings for the same condition. Ask git a question (`status --porcelain -- <file>`) instead of matching text.
12. **Hook-driven side effects.** A global hook dispatcher chains to each repo's `.git/hooks`; soredium installs no post-commit hook since #729. Commits made by tools (queue, stamp, notes) pass through commit-msg hooks and need an issue reference or a `no-issue:` line.

---

## 9. What went wrong before, and the lesson

Read this as a list of mistakes not to repeat.

| What happened | Lesson |
|---|---|
| A context resolver, run only to inspect a slot, renamed its `.plan` and wrote a `.queue`. Two more writes hid in other read paths | Reads never write. Prove it with a byte-for-byte snapshot test |
| The fix for that retired `.plan` on every queue write and deleted a tracked file in the next ceremony | Run the real ceremony once before installing. Install order matters |
| 120 blog entries were published on an approval for "18"; 87 went to the wrong organisation's site | Never approve or act on a count you did not produce yourself. Run the plan and read destinations |
| A change removed a clean-status assertion and hid a bug that moved a branch | A removed or weakened assertion is the first thing to look for in review |
| A promotion script reported success when its commit had failed | Check every return code. "Nothing to commit" is the only benign failure, and test for it by asking git, not by matching text |
| Tests for the root-queue rule passed with the rule deleted | Break the rule on purpose before trusting a test |
| A recorder that "never raises" crashed a command: a detail named `action` collided with its parameter | Binding errors happen before the function body. Use positional-only parameters |
| A retried `work end` restarted from the review after the queue advanced | State that identifies "this run" must not depend on things the run itself changes |
| Commits were made three times with a failing test because the status was hidden by a pipe | Read the summary line. Do not chain the commit to the test with `;` |
| Edits were made before starting an item and sat on the clone's `main` | Start the item first |
| A session took "publish all" to mean every repo on the machine | Scope is enforced in code (`scope.covered`), not left to interpretation |
| A notes store was built to push and pull queues, with a hard reset on conflict | If data has one owner, do not build sync for it |
| Workspace clones in slots pushed queue state into canonical workspaces for 7 days. `carry_strays` treated workspace-clone main as a stray and landed it; `updateInstead` on canonical allowed direct pushes. 33 canonical workspaces contaminated, 585 backup refs, 53 stale state files | Workspaces are local working state, never synced. Slots get a git-inited `wksp/` dir with no remotes. `carry_strays` skips `.workspace`-marked repos. `updateInstead` removed from all canonical workspaces. Migration: `scripts/migrate_workspace_isolation.py` |
| 88 of 200 recent commits were fixes, 57 lifecycle-specific. Patches fixed individual state disagreements but state was scattered across four stores (`.plan` State, `.plan` Queue, git branch state, `.work-progress`) with no cross-validation — each fix exposed a new gap | Validate at the point of mutation, not at the point of reading. `mark_done` now validates branch exists in git and rejects stamped branches. `advance`/`mark_done` set `status: drained` when the queue empties. Status values are validated on every `rewrite_plan`. `done` command refuses items that were never started (no branch). `build_context` scopes saved branch names to the current run key. Close ceremony rescue commit now fires for slots too (#668) |
| A slot had two plans. The slug folder plan came from creation, the second from a skill step telling the session to write one, and a session queued work in the leftover, which no command read (#721) | Find who creates the second copy, and make writers refuse it. The resolver and its facade had 26 commits in two months without either |
| 61 tests failed on `main` and each of the last 200 CI runs was red (measured 2026-12-31), so a real regression looked like the usual noise | Compare a run against `main` before calling a failure old. A red suite hides the next bug: about a third of those failures were real faults in the code (#725) |
| 70 failed publishes were followed by "work end complete" between 2026-11-20 and 2026-12-31, and 15 landed commits could not reach GitHub (#730). The publish step named the failure and exited 0; landing never looked at GitHub, so each one widened the gap | A step that could not do its job exits non-zero: a line in a report is not a stop. Bring the base up to date before adding to it, not after |
| The squash check was moved out of `close.py` into a pipeline step (#599), which skipped "the workspace". In a permanent clone, and in a slot when the session stood in the repo being landed, that was the project: 13 `wip:` commits were published on 2026-12-31 and 6 more on 2027-01-02, and every step said completed (#735) | A rule belongs in the code that acts, with the step before it as a convenience. A step that skips something says what it skipped. Read the last work notes before `work end`: the second time, they already carried the warning |
| `work done` read the branch, looked for code and checked the branch in the one repo the session stood in (#734). A patch to the installed copy looked in every repo, but a repo without the branch counted as having code, so the guard let empty branches through | Ask which repos have the branch, then ask those. Three commands finish an item (`done`, `wrap`/`end`, and "done" at the move-on gate): all build the call in `_mark_done_command`, so a rule added there holds for each. A failed git command had been read as "yes". Fix the repo, not the installed copy: the next sync overwrites it |
| `plan_manager.py defer remove=yes` ignored the option it did not know and added the item again, three times (#733) | A command that is given an option it does not know must stop. Only `defer` does so today; the other commands still ignore one silently |
| Notes were never backed up. The hook built a ref from the folder name, git refuses a ref part that starts with a dot, and the message went past in commit output (#729). On 2027-01-02, 41 of 126 repos in live slots had no hook at all, and 304 of 591 branches had no current copy | A backup that every repo must take part in fails one repo at a time. Pull from one place, and compare what is there with what should be. An exit code is not a comparison: fetching from a shallow clone exits 0 and copies nothing |
| With a damaged git directory, `git -C <clone>` answered for the slot's own repo around it, so the clone's branches looked like the slot's | Name the git directory outright when the answer must be about one repo |
| Archiving deleted every directory called `target`, `build`, `dist` or `out`, including ones holding the user's own untracked files. The test that said so had been red among 60 others (#725) | Delete by evidence, not by name: `_purge_build_outputs` removes such a directory only when git ignores it or a build file sits beside it, and never one with tracked files or a git repo in it |
| The first write moves a root `.plan` into the notes store, and the same command then read the old path and stopped with "no plan" (#725) | Whoever holds a plan path across a write goes through `queue_path.follow_moved_plan`, to read or to write back what it read. Replacing a whole plan through an old path is refused |
| A module set `PYTHONUNBUFFERED` when it was imported, which changed the whole test run's environment and hid that `work wrap` printed its report after the follow-up's (#723) | No side effects at import. Flush before starting a process that shares the output |
| The guard against archiving a slot with work in progress looked only in its clones, after plans had moved to the root and `.notes` | When a file moves, search for every check that looked at its old place: a guard that finds nothing says "safe" |

---

## 10. Areas to improve

The backlog is not kept here. It is the epic Hortora/soredium#595 and the queue (`queue_home.py show` on the clone).

What a session needs to know because it changes how things behave today:

- **`.work-progress` and `.wrap-log.jsonl` are tracked and modified by the pipeline.** `close.py:commit_pipeline_files` now commits them before rebase, so the ceremony no longer leaves workspace clones on closed branches (Hortora/soredium#587 first half). They are still tracked; untracking is the second half. A ceremony with anything in `not_landed` stops before publish (`scope.py land()` exits 1).
- **`queue.state.covers` names the next item once an item is marked done.** The promote command the ceremony prints carries it; correct the `covers=` value by hand.
- **Old layouts exist on this machine** (found 2026-11-19): eight workspaces and one slot use only `.plan`; five workspaces keep lifecycle files under `design/`. They are read in place and reported as `LEGACY_LAYOUT=`. Conversion is `python3 work-slot/plan_migrate.py to-root <workspace>`, one at a time, with the owner's agreement.
- **`casehub-ops` has a plain `.notes` directory** holding `NOTES.md`. The notes store refuses it; nothing may replace it.
- **The handover skill names `garden_feedback_table.py`, which is not installed.** Skip that step with a reason when no garden entries were retrieved.
- **Context budget.** A session watches its remaining context: it suggests `work wrap` when a task runs long, and after each finished item recommends continue, `work end` then continue, or stop. Until Hortora/soredium#586 lands this is done by judgement.

---

## 11. Where to read next

| For | Read |
|---|---|
| The landing design and stage order | Hortora/soredium#515 |
| The queue design, the review of the first store, the slot findings | Comments on Hortora/soredium#567 dated 2026-11-19 |
| Standing rules | `docs/protocols/INDEX.md` |
| Git behaviours the design relies on, pinned by tests | `tests/test_git_landing_behaviour.py` |
| What the tools did, in order | `python3 ~/.claude/skills/project/worktrace.py show limit=60` |
| The narrative of how this was found | `docs/blog/2026-11-19-mdp01-five-queues-in-one-slot.md`, `docs/blog/2026-11-05-mdp01-the-file-that-should-never-be-deleted.md` |
| Current operational state | `HANDOFF.md` in the workspace |
| Project conventions | `CLAUDE.md` (Landing Rules, Key Skills, Developer Workflow) |

Keep this file current. When a section stops being true, fix it in the same change that made it untrue.

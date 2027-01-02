---
name: work-slot
description: >
  Use when creating parallel clone-based slots for multi-repo family work —
  user says "create a slot", "spin up a slot for issue #N", "parallel
  work on engine and iot", or invokes /work-slot. Also use "work-slot next"
  to advance, "work-slot list" to see status, "work-slot remove" to archive,
  "work-slot add-repo" to add a repo, and "work-slot remove-repo" to drop one.
  NOT for single-repo worktree isolation (use using-git-worktrees for that).
slash-command: true
---

# work-slot

Create and manage numbered clone-based slots for parallel development
across a multi-repo family. Each slot contains standalone `git clone
--shared` repos (not git worktrees), isolated `.m2`, re-pointed symlinks,
and a `.plan` file for the issue queue.

> **Legacy:** existing slots under `worktrees/` continue to work. New slots are created under `slots/`.

## Slot Lifecycle

| State | Marker | Meaning |
|-------|--------|---------|
| `active` | slot dir exists, no markers | Work in progress |
| `archived` | in `slots/attic/<N>/` | Clones moved to attic, metadata kept |

---

## `work-slot` (create)

Accepts 1..n issue numbers OR free text — same input modes as `work-start`.
Epics are auto-detected from GitHub (recursive, unlimited nesting). A `.plan`
file is always created, even for single issues.

### Step 1 — Gather input

Ask the user for:
- **Issues or description:** issue numbers (e.g., `#42 #50`) or free text
  (e.g., "improve the scoring engine")
- **Repos:** which repos in the family to **write to** (e.g., "engine", "engine and iot").
  Only clone repos that will receive commits. Repos needed for reading
  (checking an API, referencing code) are already available at their
  canonical local path — don't clone them into the slot.
- **`--isx`:** create with ISX container isolation. If specified, run
  `isx templates list`, present available templates for selection.
  Optional instance name override (defaults to branch name, truncated
  to 63 chars).
- **Context:** what needs doing and any background

The user may provide all of this in one sentence or you may need to ask.

### Step 2 — Find family root

Walk up from CWD looking for a directory that is not itself a git repo
and contains child directories that are git repos. Or accept an
explicit path from the user.

If the family root cannot be determined, ask:
> "Which directory is the family root? (e.g., ~/claude/casehub)"

### Step 3 — Build queue and derive branch name

**Issue mode:** For each issue number, call `plan_manager.detect_epic()`
to check if it's an epic (has `## Scope` with `- [ ] #N` entries).
Epics are recursively expanded. Build the queue tree via
`plan_manager.build_queue()`.

If any epic has 5+ children → batch planning (LLM-driven grouping:
domain affinity, shared API surface, scale fit, dependency ordering).
User approves or adjusts the batch plan.

**Free text mode:** Empty queue. Issues created during brainstorming
are added to `.plan` as created.

Branch name: `issue-<N>-<slug>` from the primary issue (or text slug).
Show to user, allow override.

### Step 4 — Create the slot

```bash
python3 ~/.claude/skills/work-slot/slot_manager.py create-slot <family-root> \
  repos=<csv> branch=<branch-name> issue=<N> issue-repo=<owner/repo> \
  covers=<csv> title=<primary issue title> context=<text>
```

If `--isx` was specified, pass `isx=yes template=<name>` to `create-slot`.
The script handles pre-flight (`isx` on PATH), instance creation
(`isx branch`), remote wiring (`isx://` per repo), and `.slot`
isolation metadata.

Read output: `SLOT_NUMBER`, `SLOT_DIR`, `BRANCH`. If `ERROR=`, report
and stop.

### Step 5 — Check the queue

Creating the slot also created its one queue, from `covers=`. **Never write a
`.plan` yourself:** a second plan in a slot stops every `work` command
(Hortora/soredium#721). Show the queue, then change it only through the tool,
naming the slot directory rather than a file:

```bash
python3 ~/.claude/skills/work-slot/plan_manager.py detect <slot-dir>
python3 ~/.claude/skills/work-slot/plan_manager.py append <slot-dir> issues=<owner/repo#N:title,...>
python3 ~/.claude/skills/work-slot/plan_manager.py reorder <slot-dir> order=<owner/repo#N,...>
```

### Step 6 — Activate issues on project board

If the project has `GitHub project:` configured in CLAUDE.md (read via
ctx.py `GITHUB_PROJECT`), activate issues on the project board:

```bash
python3 ~/.claude/skills/issue-workflow/issue_setup.py activate-issues \
  <issue-repo> issues=<covers> project=<github-project-number>
```

Non-fatal — warn and continue on failure.

### Step 7 — Write batch plan to GitHub epic (if applicable)

If batch planning ran in Step 3, update the epic's `## Scope` section
on GitHub with the batch-grouped checklist.

**Safeguards:**
- Show a diff preview before writing. User confirms explicitly.
- Preserve all content outside the Scope section.

### Step 8 — Offer shell access

For non-ISX slots:

> "Open an iTerm2 tab in the slot? (y/n)"

If yes, open iTerm2 tab with `cd <slot-dir>`.

For ISX slots (`.slot` has `type: isx`), offer both:

> "Open iTerm tab for host ops? (y/n)"
> "Open ISX shell for container work? (y/n)"

Host tab: `cd <slot-dir>` (for sync, work-end).
Container shell: `isx shell <instance>` (for implementation, testing).

Warn and continue if iTerm2 is unavailable.

### Step 9 — Report

```
Slot <N> created: <branch-name>
  Repos: engine, iot
  Queue: <issue-count> issues (<batch-count> batches)
  Workspace: work (shared) / work-iot (external)
  .m2: slots/<N>/.m2
  Queue file: the path `detect` printed
  .slot: slots/<N>/.slot
  iTerm2: tab opened / skipped

Open a CLI in <slot-dir> and run `work`.
work-start will detect the existing scaffold and run the resume path.
```

---

## `work-slot list`

```bash
python3 ~/.claude/skills/work-slot/slot_manager.py list-slots <family-root>
```

Format output as a table:

| Slot | Branch | Repos | State | Isolation |
|------|--------|-------|-------|-----------|
| 1 | issue-42-spi | engine | active | none |
| 2 | issue-55-ledger | engine, iot | active | isx |

---

## `work-slot next`

Delegates to the unified `work next` command (see work/SKILL.md Step 5).
The `.plan` file is the single source of truth — same behaviour in branch
and slot mode.

**Precondition:** the slot has a queue (`plan_manager.py detect <slot-dir>`).

---

## `work-slot status`

Show queue progress for the current or specified slot.

### Usage

`work-slot status` (from inside a slot) or
`work-slot status <family-root> slot=<N>` (from main repo).

### Step 1 — Get status

```bash
python3 ~/.claude/skills/work-slot/plan_manager.py detect <slot-dir>
```

### Step 2 — Format output

```
Queue — issue-50-weighted-profiles (Slot 38)

  Batch 1 — Vocabulary and docs (S+S+S+S) ✅
    #108 ✓  #109 ✓  #110 ✓  #114 ✓

  Batch 2 — Weighted profiles API (M+M) ← current
    #111 — Add weight parameter ← active
    #112 — Dominant-auxiliary scoring

  Batch 3 — Signal store extension (S)
    #115 — Qualifier SPI widening

  Progress: 4/10 issues (40%), 1/5 batches complete
  Safe exit: yes (Batch 1 complete)
```

### Step 3 — Divergence detection (optional)

Cross-check `.plan` against the GitHub epic body. Report if:
- Issues added to the epic on GitHub after batching
- Issues closed on GitHub but not checked in `.plan`

```
⚠️ Divergence detected:
  - #118 added to epic on GitHub — not in batch plan
  Action: `plan_manager.py append <slot-dir> issues=...`
```

---

## `work-slot sync`

Fetch committed work from an ISX container into local slot clones.

### Usage

`work-slot sync <N>` (by slot number) or
`work-slot sync` (from inside an ISX slot clone, auto-detected).

```bash
python3 ~/.claude/skills/work-slot/slot_manager.py sync-isx <slot-dir>
```

### What it does

For each project repo in the slot:
1. `git fetch isx <branch>` — fetch from ISX container
2. `git merge --ff-only isx/<branch>` — fast-forward local clone

### Error handling

- Non-ISX slot → error: "This slot has no ISX isolation."
- Diverged histories → stops, reports which repo diverged
- No `isx` remote on a repo → skips with warning

### When to run

After finishing work inside the ISX container (`isx shell`), before
running `work end` on the host. `work end` includes a staleness
pre-flight that warns if you forget.

---

## `work-slot add-repo <repo-name>`

Add a repository to an existing slot. Run from inside a slot.

```bash
python3 ~/.claude/skills/work-slot/slot_manager.py add-repo <slot-dir> repo=<repo-name>
```

Read output: `CLONED=yes`, `REPO_PATH=<path>`. If `ERROR=`, report and stop.

The script clones the repo into the slot, sets up the isolated `.m2`,
creates the feature branch, and updates `.slot` to include the new repo.

---

## `work-slot remove-repo <repo-name>`

Remove a repository from an existing slot. Run from inside a slot.
Cannot remove the primary repo.

```bash
python3 ~/.claude/skills/work-slot/slot_manager.py remove-repo <slot-dir> repo=<repo-name>
```

Read output: `REMOVED=yes`. If `ERROR=`, report and stop.

---

## `work-slot remove <N>`

> "Archive slot <N>? Slot clones will be moved to
> `slots/attic/<N>/` with .slot and markers preserved. (y/n)"

Wait for confirmation. Then:

```bash
python3 ~/.claude/skills/work-slot/slot_manager.py remove-slot <family-root> slot=<N>
```

**Default behaviour is archive to attic, not delete.** The slot directory
moves to `slots/attic/<N>/` preserving .slot, `.plan`, and any other
metadata for auditing and branch hygiene.

For ISX slots, `isx destroy <instance>` runs before archiving to
clean up the container. Warns and continues if destroy fails
(instance may already be gone).

**`--force` skips the .landed check** but still archives to attic. There is
no permanent deletion flag — slots are always preserved. Archived slots cost
nothing and enable branch hygiene scans, blog recovery, and stamp verification.

---

## How slots work

- **Self-contained.** Everything under `slots/<N>/` — repo clones,
  one shared workspace, isolated `.m2`, `.slot` context file,
  and one plan.
- **One workspace per slot.** The slot root is the coordination repo. The
  queue is in its notes store (`.notes/.plan`), or at the root in older slots.
  Give tools the slot directory; they find it. Permanent clones keep theirs
  in the notes store (`.notes/`) of the project clone. Workspace
  state never flows back to canonical.
- **Isolated .m2.** Every slot gets its own Maven local repo via
  `.mvn/maven.config`. No cross-contamination with the canonical repos.
- **Path resolution.** `ctx.py` and `topology.py` discover the workspace
  via `.notes/` worktree, slot root markers, or `proj/` symlinks.
- **Scaffold pre-created.** The plan and `JOURNAL.md` exist in the slot.
  work-start detects state 2 (scaffold exists) and runs the resume path.

### Slot Scope

A session in a slot owns ALL repos in that slot. The session can and
should write to any cloned repo — that is the point of slots.

- **Issue routing:** `.plan` entries are tagged with their target repo
  (e.g., `[pages]`). Work goes in the tagged repo, regardless of which
  repo the session was started in.
- **Artifact routing:** Artifacts (blog entries, specs, ADRs) are written
  directly to the project repo's `docs/<type>/` directory.
- **CWD is not scope:** Starting in `slots/138/connectors/` does not
  limit the session to connectors. It means connectors is the shell's
  working directory — nothing more.

### What happens in the slot

1. Human opens a CLI session in `slots/<N>/` (the slot root)
2. Runs work-start — detects existing scaffold, runs resume path,
   surfaces all repos and workspace paths from `.slot`
3. Does the work (implementation, tests, etc.) across any repo in the slot
4. Runs work-end — detects slot mode, runs the full close sequence
   (review, promote, squash, push, merge to canonical, stamp, archive)

### Known limitations

**IntelliJ rename blocked by symlinks.** `ide_refactor_rename` on types
referenced in markdown files (specs, plans, blog posts) accessible via
symlinks fails with "read-only files or unresolved conflicts".
**Workaround:** remove the symlink before the rename, ensure Maven is
linked (`ide_open_project` with `autoLink: true`), perform the rename,
then restore the symlink. In the notes store model (`.notes/` worktree),
this issue does not arise — `.notes/` is excluded from git tracking and
IntelliJ indexing.

### What it doesn't do

- Does not run work-start — the human runs `work` in the new session (scaffold.py writes `state: scaffolded`, auto-resolved on first `work` invocation)
- Does not coordinate between slots — the human sequences merges
- **Does not delete slots** — all cleanup paths archive to
  `slots/attic/<N>/`. There is no permanent deletion path.
  An archived slot costs nothing; a deleted slot loses branch hygiene
  data, blog entries, and audit trail permanently.

---

## Skill Chaining

**Invoked by:** Human directly (`/work-slot`, "create a slot for...",
"spin up a slot", "parallel work on...")

**Invokes:** Nothing — creates the environment; the human starts work.

**Complements:**
- `work-start` — runs inside the slot after creation (resume path).
  For slots with a `.plan`, work-start displays queue context on resume.
  On resume for ISX slots, offers `isx shell` for container access
  (same offering as creation Step 8).
- `work-end` — runs the full close sequence inside the slot (review,
  promote, squash, push, merge to canonical, stamp, archive). One command,
  no separate merge step.
- `handover` — HANDOFF.md for session handoffs. For slots with a `.plan`,
  handover auto-includes a Queue Progress section.
- `using-git-worktrees` — different git primitive (`git worktree add`
  vs `git clone --shared`), different use case (single-repo ephemeral
  isolation for subagent dispatch)
- `issue-workflow` — activate-issues called during slot creation
- `plan_manager.py` — queue parsing, issue advancement, and progress
  queries for `.plan` files

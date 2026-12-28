---
name: executing-plans
description: Use when a written implementation plan needs to be executed inline in the current session with review checkpoints
---

# Executing Plans

Load plan, review critically, execute all tasks with TDD and
verification, report when complete.

**Announce at start:** "I'm using the executing-plans skill to implement
this plan."

This is the direct-execution path — you implement the tasks yourself in
this session as the implementer. Use when the plan is sequential and
the overhead of subagent dispatch and inter-task review isn't justified.
For plans with 3+ independent tasks or when review between tasks adds
value, use subagent-driven-development instead.

**Rulings, not stalls.** A running plan does not wait on a human.
Conflicts, ambiguities, plan defects, a cap you would have asked to
exceed — decide with the spec as binding authority, record `Ruling:
<what you decided and why; cost if wrong>` in the ledger, and continue.
Every ruling is a decision on your human partner's behalf: the ledger
is how they learn what you decided, and rework whatever you got wrong.

**Four things stop you:**
1. The next action is irreversible or destructive
2. The task requires credentials, secrets, or security-sensitive access
3. The action has side effects outside the working tree
4. The plan is too broken to interpret — every path forward is a guess

Everything else gets a ruling and execution continues.

### Execution Ledger

When implementation discovers a plan deviation (type doesn't match,
dependency missing), make a **ruling** — apply the local workaround and
immediately file a GitHub issue for the proper fix.

Record each ruling in `$WORKSPACE/specs/<branch>/execution-rulings.md`:

```markdown
## <task title> — ruling

**Deviation:** <what didn't match>
**Ruling:** <the workaround applied>
**Rationale:** <why the workaround, not stopping>
**Issue:** <repo>#<number> — <issue title>
```

The execution ledger is a historical record. It is NOT scanned by the
session-end guard (entries are already-resolved) and NOT scanned by
work-resume. It is used in code-review and branch-audit to understand
why implementation diverged from the plan.

### Knowledge Retention

When implementation discovers a plan deviation or upstream gap — file a
GitHub issue capturing the deviation and the proper fix. The ruling
captures the workaround; the issue captures the proper fix.

"Mentioned in conversation" is not an acceptable disposition.

**Continuous execution.** Do not pause to check in with your human partner
between tasks. Execute all tasks from the plan without stopping. "Should I
continue?" prompts waste their time — they asked you to execute the plan.

## The Process

### Step 0 — Pre-conditions

**Branch guard:** Verify you are NOT on main before proceeding:
```bash
[ "$(git -C "$PROJECT" branch --show-current)" = "main" ] && echo '⚠️ Cannot execute on main. Create a feature branch first.' && exit 1
```

**IntelliJ gate:** Verify IntelliJ MCP is available via `ide_index_status`.
If unavailable, **stop**. Plans specify IntelliJ operations for code changes —
executing them with bash bypasses reference updates. If IntelliJ becomes
unavailable mid-execution, stop and inform the user.

**.queue guard:** Verify a `.queue` exists for the current branch:
```bash
python3 ~/.claude/skills/project/ctx.py
```
Read `HAS_PLAN`, `META_STATE`, and `BRANCH_MISMATCH` from output.

- If `HAS_PLAN=no` → **stop**: "No .queue exists. Run `work start` to
  create one before executing."
- If `BRANCH_MISMATCH=yes` → **stop**: "The .queue belongs to branch
  '{X}' but you're on '{Y}'. Run `work start` to create a .queue for
  this branch."
- If `META_STATE` starts with `closing` → **stop**: "The .queue is in
  closing state. Run `work start` to begin new work."

**Why this gate exists:** The Build flow (`brainstorming → writing-plans
→ executing-plans`) can be entered without going through `work-start`.
Without a `.queue`, task tracking (`inject-tasks`, `check-task`,
`advance`) silently fails, and the next session cannot resume — the
lifecycle sees no active work. This gate ensures `.queue` exists before
any code is written.

### Step 1: Load and Review Plan

1. Read the plan file (default: `docs/plans/YYYY-MM-DD-*.md` — writing-plans
   prints the path when it saves; if not in context, check `docs/plans/` for
   the most recent file)
2. Review critically — identify any questions or concerns about the plan
3. If concerns: Raise them with your human partner before starting
4. If no concerns: Create todos for all plan items and proceed

### Step 2: Execute Tasks

Plans are organized into **batches** (`## Batch N:` sections). Each batch
contains 1-3 tasks and ends at a safe wrap point.

**For each task within a batch:**
1. Start the task — run `bash scripts/task-start PLAN_FILE TASK_NUMBER`
   (by absolute path, from the working tree). Read `brief:` and `base:`
   from output. The brief file is your specification; BASE marks the
   commit range for review.
2. Follow TDD: write failing test, verify it fails, write minimal code
   to pass, verify all green. See test-driven-development for the full
   red-green-refactor cycle.
3. Use ide-tooling for code operations: structural editing
   (`ide_insert_member`, `ide_replace_member`) for class members,
   semantic refactoring (`ide_refactor_rename`, `ide_move_file`) for
   cross-cutting changes, text edits (Edit tool) for non-structural
   files.
4. Complete the task — run `bash scripts/task-done PLAN_FILE TASK_NUMBER BASE -- TEST_COMMAND [ARGS]`
   where BASE is from step 1 and TEST_COMMAND runs the covering tests.
   The script records `Task N: complete` in the ledger only if tests pass.
5. Mark as completed in the queue

**After completing each task**, check it off in the unified `.queue`.
Use the `QUEUE_PATH` from the `detect` output at the start of this skill:

```bash
python3 ~/.claude/skills/work-slot/plan_manager.py check-task <QUEUE_PATH> task="<task name>"
```

Read the output — it reports `BATCH_DONE`, `ALL_DONE`, and
`REMAINING_BATCHES`. Use these to drive wrap points.

**At the end of each batch** (`BATCH_DONE=True`):
- Commit all batch work if not already committed
- Report: "Batch complete ({batch name}). {REMAINING_BATCHES} batches remaining."
- If more batches remain, **recommend** one of continue or wrap with
  reasoning (never present bare options). Consider: session length, whether
  the next batch is related to what was just completed, batch scale, and
  whether enough context remains for productive work.
  ```
  Batch complete. [Recommendation + reasoning]. Options:
    1. Continue — proceed to next batch
    2. Wrap — commit, write handover, end session (safe to resume later)
  ```
- If `ALL_DONE=True`, proceed to Step 3

**Legacy plans without batch headings:** if the plan uses flat `### Task N`
sections with no `## Batch` grouping, treat the entire plan as a single
batch — execute all tasks, then proceed to Step 3.

**Deferring a task:** When a task is blocked, not feasible in the current
context, or explicitly deferred by the user, record it mechanically:

```bash
python3 ~/.claude/skills/work-slot/plan_manager.py defer <QUEUE_PATH> \
  title="<task title>" scale=<XS|S|M|L|XL> complexity=<Low|Med|High> \
  repos=<comma-sep-repos> reason="<why deferred>"
```

The reason is critical — it tells the user (and future sessions) whether
this item is feasible later or permanently blocked. Good reasons:
"blocked by #55", "needs upstream API v2", "requires schema migration
first", "out of scope for this branch". Bad reasons: "skipped" (says
nothing), "TODO" (no information).

### Step 3: Completeness Audit

**Before claiming done, audit for gaps.** This is not optional — run
every check, present the results, and let the user decide.

**1. Scan for leftover work:**
- **Spec vs. plan:** Re-read the spec. Is every requirement covered by a
  completed task? List any spec sections with no matching task.
- **Deferred items:** Read `.queue` deferred section. List any items that
  were deferred during execution.
- **Skipped steps:** Scan the plan doc for unchecked `- [ ]` steps.
  List any that were skipped without being deferred.
- **TODOs in code:** `grep -rn "TODO\|FIXME\|HACK\|XXX" <changed files>`
  — list any added this session.
- **Uncommitted work:** `git status` in both project and workspace.
  List anything staged or modified.
- **Failed pushes:** Any garden pushes, workspace pushes, or artifact
  promotions that failed silently during the session.

**2. Present the audit:**

```
## Completeness Audit

Gaps found: {N}

1. [spec gap] Section "Error Handling" — no task implemented this
2. [deferred] Domain attributes for CaseLedgerEntry — blocked by JAR inspection
3. [uncommitted] 3 files modified in workspace, not committed
4. [todo] src/mapper.py:42 — TODO: add domain-specific fields

No gaps found.  ← (if clean)
```

If no gaps: proceed to step 4.

**3. If gaps exist, offer resolution:**

```python
AskUserQuestion(questions=[{
    "question": "Completeness audit found {N} gap(s). How to proceed?",
    "header": "Gaps",
    "options": [
        {"label": "Add to plan", "description": "Create tasks for the gaps, continue working"},
        {"label": "Defer all", "description": "Record as deferred, proceed to close"},
        {"label": "Triage each", "description": "Decide per gap: add task, defer, or dismiss"},
    ],
    "multiSelect": false,
}])
```

- **Add to plan:** inject new tasks into `.queue` via `inject-tasks`,
  continue execution (loop back to Step 2)
- **Defer all:** record each gap via `plan_manager.py defer`, proceed
- **Triage each:** walk through gaps one at a time via `AskUserQuestion`
  (add/defer/dismiss per gap)

**4. Route to next step:**

```bash
python3 ~/.claude/skills/project/ctx.py
```

Read `HAS_PLAN` and `PLAN_POSITION` from the output.

**4a. Advance queue (unconditional, mechanical):**

If `HAS_PLAN=yes` and the queue has remaining issues:

1. Run `work next` immediately — this advances the queue, closes the
   GitHub issue, and sets the next issue as active.
2. Report: "Advanced to #<next>. Issue #<completed> closed."

This is not a user choice. Queue advancement is a mechanical consequence
of task completion.

**4b. Offer session choice:**

After advancing (or if no advance was needed):

- If queue has remaining issues (just advanced):
  - **Continue** → proceed to next issue's plan
  - **Wrap** → invoke handover (queue already advanced, next session
    starts clean at the new active issue)

- If queue is complete, or no plan exists:
  - Invoke work-end for final review, squash, push, and branch closure.

## When to Stop and Ask for Help

**STOP executing immediately when:**
- Hit a blocker (missing dependency, test fails, instruction unclear)
- Plan has critical gaps preventing progress
- You don't understand an instruction
- Verification fails repeatedly

**When encountering unexpected failures or bugs during execution,** invoke
`systematic-debugging` to root-cause them before attempting fixes.

**Ask for clarification rather than guessing.**

## When to Revisit Earlier Steps

**Return to Review (Step 1) when:**
- Partner updates the plan based on your feedback
- Fundamental approach needs rethinking

**Don't force through blockers** — stop and ask.

## Model Selection

EP executes inline — no subagent dispatch, so model selection is simpler
than SDD. If the session model is Opus, use it throughout. If the user
switches mid-task, respect the switch. The only recommendation: suggest
Opus at session start if the plan has complex tasks (same guidance as
the design-implementation norms).

## Common Rationalizations

| Excuse | Why it's wrong |
|--------|---------|
| "Should I continue?" | They asked you to execute the plan. Execute it. |
| "Let me check in after this task" | The only check-ins are the four stops. Everything else continues. |
| "I'll ask about this ambiguity" | Rule on it, ledger it, continue. The ruling is how they learn. |
| "This seems wrong but the plan says..." | The spec is binding authority, not the plan. Rule on it. |
| "I'll skip the test for this trivial change" | TDD is not optional. Write the failing test. |
| "I'll clean up the tests later" | Tests ship with the implementation. There is no later. |
| "Let me refactor while I'm here" | Only refactor what the current task touches. Stay in scope. |
| "I need to understand the whole codebase" | Understand what the task touches. The brief scopes your work. |
| "I'll commit everything at the end" | Commit after each task. The ledger records commit ranges per task. |
| "This finding is minor, I'll fix it quickly" | Minor findings go to the ledger for final review. Don't extend the loop. |

## Success Criteria

Plan execution is complete when:

- ✅ All plan tasks implemented and verified
- ✅ TDD followed for each task (test first, then implementation)
- ✅ Code review passed
- ✅ work-end invoked to close the branch

**Not complete until** work-end has run and the branch is closed.

## Skill Chaining

**Invoked by:**
- `writing-plans` — execution handoff (for simple sequential plans or
  when subagent overhead isn't justified)

**Invokes:**
- `evidence-before-claims` — after each task, verify before
  marking done
- `verification-before-completion` — after each task completes, before moving to the next
- `work-end` — after all tasks complete (handles code-review, squash, push)
- `code-review` — via `work-end` Step 3c, mandatory review before merge

**Complements:**
- `test-driven-development` — every task follows TDD during execution.
- `ide-tooling` — all code operations use the editing preference
  hierarchy (structural → semantic → text).
- `subagent-driven-development` — alternative execution mode with
  per-task subagent dispatch and review gates.
- `writing-plans` — creates the plan this skill executes.

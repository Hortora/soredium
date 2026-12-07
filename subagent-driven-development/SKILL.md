---
name: subagent-driven-development
description: Use when executing implementation plans with independent tasks in the current session
---

# Subagent-Driven Development

Execute a plan by dispatching a fresh implementer subagent per task, a
task review (spec compliance + code quality) after each, verification
before marking done, and a broad whole-branch review at the end.

**Why subagents:** You delegate tasks to specialized agents with isolated
context. By precisely crafting their instructions and context, you ensure
they stay focused and succeed at their task. They should never inherit
your session's context or history — you construct exactly what they need.
This also preserves your own context for coordination work.

**Core principle:** Fresh subagent per task + task review (spec + quality)
+ verification + broad final review = high quality, fast iteration

**Narration:** between tool calls, narrate at most one short line — the
ledger and the tool results carry the record.

**Continuous execution:** Do not pause to check in with your human partner
between tasks. Execute all tasks from the plan without stopping. "Should I
continue?" prompts and progress summaries waste their time — they asked you
to execute the plan, so execute it.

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

## When to Use

**EP (executing-plans) is the default.** Inline execution keeps skills,
IntelliJ MCP, CLAUDE.md, and project context available throughout — no
template maintenance, no tool inheritance issues, no dispatch overhead.

SDD is the exception — use it only when **genuine parallelism** justifies
the cost of losing the parent session's context:

```mermaid
flowchart TD
    Q1{"Have implementation plan?"}
    Q2{"Tasks genuinely parallelisable?\n(no shared state, no ordering dependency,\ndifferent files/modules)"}
    Q3{"Parallel execution worth the overhead?\n(3+ tasks, each 30+ min,\nIntelliJ MCP confirmed working)"}
    SDD["subagent-driven-development"]
    EP["executing-plans (default)"]
    NOPLAN["Brainstorm first"]

    Q1 -->|"yes"| Q2
    Q1 -->|"no"| NOPLAN
    Q2 -->|"no"| EP
    Q2 -->|"yes"| Q3
    Q3 -->|"yes — parallel saves wall-clock time"| SDD
    Q3 -->|"no — sequential is fine"| EP
```

**The cost of SDD:** Subagents cannot invoke skills, read CLAUDE.md, or
reliably access IntelliJ MCP. Every capability the parent session has
must be manually replicated in dispatch prompts. This is fragile — a
missing instruction means the subagent falls back to bash, skips TDD,
or writes happy-path-only tests.

**When SDD is worth it:** Multiple genuinely independent tasks across
different modules/packages where parallel execution saves significant
wall-clock time. Example: 5 independent API endpoints in different
packages, each taking 30+ minutes — sequential is 2.5 hours, parallel
is ~40 minutes.

## The Process

```mermaid
flowchart TD
    PLAN["Read plan, note context and global constraints, create todos"]
    BRIEF["Run task-brief, dispatch implementer subagent"]
    QUESTIONS{"Implementer asks questions?"}
    ANSWER["Answer questions, provide context"]
    IMPLEMENT["Implementer implements, tests, commits, self-reviews"]
    REVIEW["Run review-package, dispatch task reviewer"]
    APPROVED{"Reviewer: spec ✅ and quality approved?"}
    FIX["Dispatch fix subagent for Critical/Important findings"]
    VBC["Run evidence-before-claims"]
    DONE["Mark task complete in ledger and todo list"]
    MORE{"More tasks remain?"}
    QUEUE{"Queue has\nmore issues?"}
    WORKNEXT["Invoke work next\n(advance to next issue)"]
    WORKEND["Invoke work-end\n(includes final review at Step 3c)"]

    PLAN --> BRIEF
    BRIEF --> QUESTIONS
    QUESTIONS -->|"yes"| ANSWER
    ANSWER --> BRIEF
    QUESTIONS -->|"no"| IMPLEMENT
    IMPLEMENT --> REVIEW
    REVIEW --> APPROVED
    APPROVED -->|"no"| FIX
    FIX -->|"re-review"| REVIEW
    APPROVED -->|"yes"| VBC
    VBC --> DONE
    DONE --> MORE
    MORE -->|"yes"| BRIEF
    MORE -->|"no"| QUEUE
    QUEUE -->|"yes"| WORKNEXT
    QUEUE -->|"no"| WORKEND
```

## Step 0 — Pre-conditions

**Branch guard:** Verify you are NOT on main before proceeding:

```bash
[ "$(git -C "$PROJECT" branch --show-current)" = "main" ] && echo '⚠️ Cannot execute on main. Create a feature branch first.' && exit 1
```

**IntelliJ gate:** Verify IntelliJ MCP is available via `ide_index_status`.
If unavailable, **do not dispatch subagents** — switch to `executing-plans`
(inline execution) instead. Subagents without IntelliJ fall back to bash
for code operations, bypassing reference updates and breaking imports.
Inline execution keeps IntelliJ tools in the parent session where they work.

If IntelliJ becomes unavailable mid-execution, stop the current task and
inform the user. Do not continue with bash fallback.

## Pre-Flight Plan Review

See [references/preflight.md](references/preflight.md) for the full scan
procedure. Before dispatching Task 1, scan the plan once for conflicts
and write the scan table to the ledger. Rule on everything you find
before execution begins — the spec is the binding authority — and record
each ruling. If the scan is clean, proceed without comment.

## Model Selection (Subagent Dispatch)

Use the least powerful model that can handle each role to conserve cost
and increase speed. This section governs subagent dispatch only —
session-level model guidance is in `design-implementation.md`.

**Mechanical implementation tasks** (isolated functions, clear specs,
1-2 files): use a fast, cheap model. Most implementation tasks are
mechanical when the plan is well-specified.

**Integration and judgment tasks** (multi-file coordination, pattern
matching, debugging): use a standard model.

**Architecture and design tasks**: use the most capable available model.

**Review tasks**: choose the model with the same judgment, scaled to the
diff's size, complexity, and risk. A small mechanical diff does not need
the most capable model; a subtle concurrency change does.

**Always specify the model explicitly when dispatching a subagent.** An
omitted model inherits your session's model — often the most capable and
most expensive — which silently defeats this section.

**Turn count beats token price.** Wall-clock and context cost scale with
how many turns a subagent takes, and the cheapest models routinely take
2-3x the turns on multi-step work — costing more overall. Use a mid-tier
model as the floor for reviewers and for implementers working from prose
descriptions. When the task's plan text contains the complete code to
write, the implementation is transcription plus testing: use the cheapest
tier for that implementer. Single-file mechanical fixes also take the
cheapest tier.

**Fix-loop escalation:** rounds 4-5 of the fix loop dispatch a fresh
implementer one tier above the stuck implementer (see
[references/fix-loop.md](references/fix-loop.md)). Scoped re-reviews
of small fix diffs take a cheap-to-mid tier.

**Batching:** see [references/batching.md](references/batching.md) —
batch small same-shape edits into one dispatch instead of one per task.

**Task complexity signals (implementation tasks):**
- Touches 1-2 files with a complete spec → cheap model
- Touches multiple files with integration concerns → standard model
- Requires design judgment or broad codebase understanding → most
  capable model

## Handling Implementer Status

Implementer subagents report one of four statuses:

**DONE:** Generate the review package (`scripts/review-package BASE HEAD`,
from this skill's directory — it prints the unique file path it wrote;
BASE is the commit you recorded before dispatching the implementer —
never `HEAD~1`, which silently drops all but the last commit of a
multi-commit task), then dispatch the task reviewer with the printed path.

**DONE_WITH_CONCERNS:** The implementer completed the work but flagged
doubts. Read the concerns before proceeding. If the concerns are about
correctness or scope, address them before review. If they're observations
(e.g., "this file is getting large"), note them and proceed to review.

**NEEDS_CONTEXT:** The implementer needs information that wasn't provided.
Provide the missing context and re-dispatch.

**BLOCKED:** See [references/handling-reports.md](references/handling-reports.md).
Assess the blocker:
1. If it's a context problem, provide more context and re-dispatch
2. If the task requires more reasoning, re-dispatch with a more capable
   model
3. If the task is too large, break it into smaller pieces
4. If the plan itself is wrong, rule on the correction, ledger it, and
   re-dispatch with the ruling carried in the dispatch

**Never** ignore an escalation or force the same model to retry without
changes. If the implementer said it's stuck, something needs to change.

## Handling Reviewer Items

See [references/cannot-verify.md](references/cannot-verify.md). The task
reviewer may report "Cannot verify from diff" items — requirements that
live in unchanged code or span tasks. Resolve each one yourself before
marking the task complete. If you confirm a real gap, it enters the fix
loop.

## Verification Gate

After the task reviewer approves both spec compliance and code quality,
run evidence-before-claims before marking the task done:

1. Run the verification command (test suite, build, diagnostics)
2. Read the full output
3. Confirm it supports the claim that the task is complete

This is the third stage of the per-task gate: spec compliance → code
quality → evidence-based verification. All three must pass before the
task is marked complete and the focal issue's progress is updated.

## Failure Recovery

If multiple tasks fail during execution with independent root causes,
use dispatching-parallel-agents to investigate concurrently rather than
fixing sequentially. Each agent gets one failure domain with focused
context.

## Constructing Dispatch Prompts — Mandatory Sections

**Subagents cannot invoke skills or read CLAUDE.md.** Everything they
need must be in the prompt or accessible via the Read tool. Two sections
in the templates have `[PLACEHOLDER]` blocks you MUST fill:

**1. Language Rules** (`[LANGUAGE_FILES]` in implementer-prompt.md):
Read `PROJECT_TYPE` from ctx.py. Fill in the file paths:

| PROJECT_TYPE contains | Implementer reads | Reviewer reads |
|---|---|---|
| `java` | `~/.claude/skills/java-dev/SKILL.md` | `~/.claude/skills/code-review/java.md` |
| `ts` | `~/.claude/skills/ts-dev/SKILL.md` | `~/.claude/skills/code-review/typescript.md` |
| `python` | `~/.claude/skills/python-dev/SKILL.md` | `~/.claude/skills/code-review/python.md` |

For mixed-type projects, include ALL applicable rows.

**2. Tooling** (already inlined in the template — do not remove or
paraphrase). The Tooling section and TDD section MUST appear in every
implementer dispatch — no exceptions. Do not skip them for tasks that
"only create new files." Include both. Let the subagent decide what
applies.

## Constructing Reviewer Prompts

Per-task reviews are task-scoped gates. The broad review happens once,
at the final whole-branch review. When you fill a reviewer template:

- Do not add open-ended directives like "check all uses" or "run race
  tests if useful" without a concrete, task-specific reason
- Do not ask a reviewer to re-run tests the implementer already ran on
  the same code — the implementer's report carries the test evidence
- Do not pre-judge findings for the reviewer — never instruct a reviewer
  to ignore or not flag a specific issue. If you believe a finding would
  be a false positive, let the reviewer raise it and adjudicate it in
  the review loop. If the prompt you are writing contains "do not flag,"
  "don't treat X as a defect," "at most Minor," or "the plan chose" —
  stop: you are pre-judging, usually to spare yourself a review loop.
- The global-constraints block you hand the reviewer is its attention
  lens. Copy the binding requirements verbatim from the plan's Global
  Constraints section or the spec: exact values, exact formats, and the
  stated relationships between components. The reviewer's template
  already carries the process rules — the constraints block is for what
  THIS project's spec demands.
- Hand the reviewer its diff as a file: run this skill's
  `scripts/review-package BASE HEAD` and pass the reviewer the file path
  it prints. The output never enters your own context, and the reviewer
  sees the commit list, stat summary, and full diff with context in one
  Read call. Use the BASE you recorded before dispatching the
  implementer — never `HEAD~1`, which silently truncates multi-commit
  tasks.
- A dispatch prompt describes one task, not the session's history. Do not
  paste accumulated prior-task summaries into later dispatches — a real
  session's dispatch hit 42k chars of which 99% was pasted history. A
  fresh subagent needs its task, the interfaces it touches, and the
  global constraints. Nothing else.
- Dispatch fix subagents for Critical and Important findings via the
  five-round fix loop — see [references/fix-loop.md](references/fix-loop.md).
  Record Minor findings in the progress ledger, and point the final
  whole-branch review at that list so it can triage which must be fixed
  before merge.
- A finding labeled plan-mandated — or any finding that conflicts with
  what the plan's text requires — is yours to rule on: weigh the finding
  against the plan text, decide with the spec as binding authority, and
  ledger the ruling before you act on it.
- Every fix dispatch carries the implementer contract: the fix subagent
  re-runs the tests covering its change and reports the results. Name
  the covering test files in the dispatch. Use
  [re-review-prompt.md](re-review-prompt.md) for scoped re-reviews.
- Final review: see [references/final-review.md](references/final-review.md).
  Dispatch ONE fix subagent with the complete findings list — not one
  fixer per finding.

## File Handoffs

Everything you paste into a dispatch prompt — and everything a subagent
prints back — stays resident in your context for the rest of the session
and is re-read on every later turn. Hand artifacts over as files:

- **Task brief:** before dispatching an implementer, run this skill's
  `scripts/task-brief PLAN_FILE N` — it extracts the task's full text
  to a uniquely named file and prints the path. Compose the dispatch so
  the brief stays the single source of requirements. Your dispatch
  should contain: (1) one line on where this task fits in the project;
  (2) the brief path, introduced as "read this first — it is your
  requirements, with the exact values to use verbatim"; (3) interfaces
  and decisions from earlier tasks that the brief cannot know; (4) your
  resolution of any ambiguity you noticed in the brief; (5) the
  report-file path and report contract. Exact values appear only in the
  brief.
- **Report file:** name the implementer's report file after the brief
  (brief `.../task-N-brief.md` → report `.../task-N-report.md`) and put
  it in the dispatch prompt. The implementer writes the full report
  there and returns only status, commits, a one-line test summary, and
  concerns.
- **Reviewer inputs:** the task reviewer gets three paths — the same
  brief file, the report file, and the review package — plus the global
  constraints that bind the task.
- Fix dispatches append their fix report (with test results) to the same
  report file and return a short summary; re-reviews read the updated
  file.

## Durable Progress

Conversation memory does not survive compaction. In real sessions,
controllers that lost their place have re-dispatched entire completed
task sequences — the single most expensive failure observed. Track
progress in a ledger file, not only in todos.

- At skill start, check for an existing ledger — see
  [references/resuming.md](references/resuming.md). Tasks listed as
  complete are DONE — do not re-dispatch them; resume at the first task
  not marked complete.
- When a task's review comes back clean and VBC passes, append one line
  to the ledger:
  `Task N: complete (commits <base7>..<head7>, review clean, VBC pass)`.
- The ledger is your recovery map: the commits it names exist in git
  even when your context no longer remembers creating them. After
  compaction, trust the ledger and `git log` over your own recollection.
- `git clean -fdx` will destroy the ledger (it's git-ignored scratch);
  if that happens, recover from `git log`.

## Prompt Templates

- [implementer-prompt.md](implementer-prompt.md) — dispatch implementer
  subagent
- [task-reviewer-prompt.md](task-reviewer-prompt.md) — dispatch task
  reviewer subagent (spec compliance + code quality)
**Final whole-branch review:** handled by `work-end` Step 3c — it decides whether to run
`code-review` (body-only diffs) or `design-review --mode final-review` (structural diffs).
Do NOT dispatch a separate final review before invoking work-end.

## Common Pitfalls

**Never:**
- Start implementation on main/master branch without explicit user
  consent
- Skip task review, or accept a report missing either verdict (spec
  compliance AND task quality are both required)
- Skip evidence-before-claims after review approval
- Proceed with unfixed issues
- Dispatch multiple implementation subagents in parallel (conflicts)
- Make a subagent read the whole plan file (hand it its task brief —
  `scripts/task-brief` — instead)
- Skip scene-setting context (subagent needs to understand where task
  fits)
- Ignore subagent questions (answer before letting them proceed)
- Accept "close enough" on spec compliance
- Skip review loops (reviewer found issues = implementer fixes =
  review again)
- Let implementer self-review replace actual review (both are needed)
- Tell a reviewer what not to flag, or pre-rate a finding's severity
  in the dispatch prompt
- Dispatch a task reviewer without a diff file — generate it first
  (`scripts/review-package BASE HEAD`)
- Move to next task while the review has open Critical/Important issues
- Re-dispatch a task the progress ledger already marks complete

**If subagent asks questions:**
- Answer clearly and completely
- Provide additional context if needed
- Don't rush them into implementation

**If reviewer finds issues:**
- Dispatch fix subagent with specific instructions
- Reviewer reviews again
- Repeat until approved
- Don't skip the re-review

**If subagent fails task:**
- Dispatch fix subagent with specific instructions
- Don't try to fix manually (context pollution)

## Skill Chaining

**Invoked by:**
- `writing-plans` — execution handoff (recommended for plans with 3+
  independent tasks or when review between tasks adds value)

**Invokes:**
- `work next` — after all plan tasks complete, if the `.plan` queue has
  remaining issues. Advances to the next issue — do NOT invoke work-end.
- `work-end` — after all plan tasks complete AND the queue is empty (or no
  queue). Handles final review, squash, push, and branch closure.
- `design-review` — via `work-end` Step 3c, for structural diffs requiring adversarial review
- `requesting-code-review` — deprecated; use `design-review` `--mode final-review` instead

**Invokes:**
- `verification-before-completion` — after each task's review passes, before marking done

**Complements:**
- `test-driven-development` — implementer subagents follow TDD for each
  task. The implementer prompt references TDD as the development
  discipline.
- `evidence-before-claims` — third stage of the per-task gate,
  after spec compliance and code quality review pass. Evidence-based
  verification before marking done.
- `ide-tooling` — implementer subagents use Navigate + Edit tools for
  code operations. Reviewer subagents use Navigate + Verify tools.
- `dispatching-parallel-agents` — failure recovery during execution.
  When multiple tasks fail with independent root causes, dispatch
  parallel agents to investigate.
- `executing-plans` — alternative execution mode for simple sequential
  plans where subagent overhead isn't justified.
- `writing-plans` — creates the plan this skill executes.
- `using-git-worktrees` — subagents may use worktrees for isolation
  independently; SDD does not set up or manage worktrees itself.

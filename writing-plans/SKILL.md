---
name: writing-plans
description: >
  Use when a spec or requirements exist for a multi-step task, before
  touching code. Writes a structured plan file with TDD steps
  and task decomposition. This is NOT the built-in EnterPlanMode — use this
  skill instead of plan mode for implementation planning.
---

# Writing Plans

## Overview

Write comprehensive implementation plans assuming the engineer has zero
context for the codebase and questionable taste. Document everything they
need: which files to touch for each task, code, testing, docs they might
need to check, how to test it. Give them the whole plan as bite-sized
tasks. DRY. YAGNI. TDD. Frequent commits.

Assume they are a skilled developer, but know almost nothing about the
toolset or problem domain. Assume they don't know good test design
very well.

**Announce at start:** "I'm using the writing-plans skill to create the
implementation plan."

**Save plans to:** `$WORKSPACE/plans/YYYY-MM-DD-<feature-name>.md`
(if no workspace, fall back to `docs/plans/` in the project)

**Resolving `$WORKSPACE`:** use `NOTES_PATH` from ctx.py when set
(`.notes/` worktree), fall back to `WORKSPACE` when empty.

**Loading test strategy:** After resolving `$WORKSPACE`, look for
`$WORKSPACE/specs/<branch>/test-strategy.md`. If found, load it as
a reference for test case enumeration — each task's test cases come
from the coverage matrix. If absent (bug-fix branches, legacy projects,
quick-fixes), enumerate test cases from the taxonomy in
`test-driven-development/writing-good-tests.md` directly.

**Loading codebase model:** After resolving `$WORKSPACE`, look for
`$WORKSPACE/specs/<branch>/codebase-model.md`. If found:
1. Check `Status: COMPLETE` — if BUILDING, prompt: "Codebase model
   incomplete — rebuild?"
2. Compare `Repo-SHAs` against current HEAD of each repo — if any
   differ, warn: "Codebase model may be stale. Rebuild?"
3. Check `Format-Version` — if unknown, prompt for rebuild
4. Load the model as context for self-review steps 7-9

If absent (bug-fix branches, legacy projects, quick-fixes), self-review
steps 7-8 use live IDE calls; step 9 uses CLAUDE.md directly.

## Scope Check

If the spec covers multiple independent subsystems, it should have been
broken into sub-project specs during brainstorming. If it wasn't, suggest
breaking this into separate plans — one per subsystem. Each plan should
produce working, testable software on its own.

## File Structure

Before defining tasks, map out which files will be created or modified
and what each one is responsible for. This is where decomposition
decisions get locked in.

**IntelliJ MCP is required for M+ plans.** Before writing the plan,
verify IntelliJ is available:
```bash
# Check via ide_index_status — if this fails, STOP for M+ plans
```
For M+ plans: if IntelliJ MCP is unavailable, **stop and tell the user**.
Do not write a plan that assumes bash for code operations — the plan's
implementer will use the tools the plan specifies, and bash file
operations bypass reference updates.

For XS/S plans: IntelliJ is preferred but not a hard gate. Self-review
steps 7-8 degrade with `[UNVERIFIED]` annotations when IDE is unavailable.
Warn upfront: "IDE unavailable — plan code blocks will not be verified
against the codebase. Plan accuracy is reduced."

If IntelliJ becomes unavailable mid-session (MCP connection drops), stop
plan execution immediately and inform the user. Do not fall back to bash.

When exploring the existing codebase to determine file paths and
understand current architecture, use ide-tooling for navigation
(`ide_find_class`, `ide_find_symbol`, `ide_find_references`,
`ide_type_hierarchy`) rather than bash grep/find. For refactoring
operations (rename, move), use `ide_refactor_rename` and `ide_move_file`.

- Design units with clear boundaries and well-defined interfaces. Each
  file should have one clear responsibility.
- Prefer smaller, focused files over large ones that do too much.
- Files that change together should live together. Split by
  responsibility, not by technical layer.
- In existing codebases, follow established patterns. If a file you're
  modifying has grown unwieldy, including a split in the plan is
  reasonable.

This structure informs the task decomposition. Each task should produce
self-contained changes that make sense independently.

**Test infrastructure:** Plan test files alongside production files.
Include in the file listing:
- Test file → module mapping (e.g., `test_queue.py` → `queue.py`)
- Shared fixtures and test data files
- Test utilities (builders, factories, custom assertions)
- Test data theme and rationale (see `writing-good-tests.md` §Tests
  as Documentation)

## Task Right-Sizing

A task is the smallest unit that carries its own test cycle and is worth
a fresh reviewer's gate. When drawing task boundaries: fold setup,
configuration, scaffolding, and documentation steps into the task whose
deliverable needs them; split only where a reviewer could meaningfully
reject one task while approving its neighbor. Each task ends with an
independently testable deliverable.

## Batch Grouping

Group related tasks into **batches** — each batch is a safe wrap point
where the session can end without leaving the codebase in a broken state.

```markdown
## Batch 1: [Name — what's working after this batch]

### Task 1: ...
### Task 2: ...

## Batch 2: [Name — what's added]

### Task 3: ...
### Task 4: ...
```

**Batch boundaries** are where:
- All tasks in the batch produce a coherent, testable increment
- Tests pass, code compiles, nothing is half-wired
- A handover makes sense (another session can pick up from here)

**Sizing:** aim for 1-3 tasks per batch. A single-task batch is fine if
the task is substantial. A batch with 5+ tasks probably needs splitting.

**Single-batch plans:** if the plan has 1-3 tasks total, use one batch.
The `## Batch 1:` heading is still required — executing-plans keys on it
for wrap-point detection.

## Bite-Sized Task Granularity

**Each step is one action (2-5 minutes):**
- "Write the failing test" — step
- "Run it to make sure it fails" — step
- "Implement the minimal code to make the test pass" — step
- "Run the tests and make sure they pass" — step
- "Commit" — step

**Too coarse** (split these):
- "Implement the service and write tests" — two steps collapsed
- "Set up the module with config, models, and tests" — three concerns
- "Refactor and verify" — refactor is one step, verify is another

**Too fine** (merge these):
- "Create the file" then "Add the import" then "Add the function
  signature" — one step: write the function
- "Run the test" then "Read the output" — one step: run and verify

## Plan Document Header

**Every plan MUST start with this header:**

```markdown
# [Feature Name] Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> subagent-driven-development (recommended) or executing-plans to
> implement this plan task-by-task. Each task follows TDD
> (test-driven-development) and uses ide-tooling for structural
> editing. Steps use checkbox (`- [ ]`) syntax for tracking.

**Spec:** [path/to/spec.md] (the design spec this plan implements)
**Focal issue:** #[N] — [title]
**Issue group:** #[N1], #[N2], ... (if branch covers multiple issues)

**Goal:** [One sentence describing what this builds]

**Architecture:** [2-3 sentences about approach]

**Tech Stack:** [Key technologies/libraries]

## Global Constraints

[The spec's project-wide requirements — version floors, dependency
limits, naming and copy rules, platform requirements — one line each,
with exact values copied verbatim from the spec. Every task's
requirements implicitly include this section.]

---
```

## Task Structure

Tasks live inside batch sections:

````markdown
## Batch 1: [Increment Name]

### Task 1: [Component Name]

**Files:**
- Create: `exact/path/to/file.py`
- Modify: `exact/path/to/existing.py:123-145`
- Move: `old/path.py` → `new/path.py` (use `ide_move_file`)
- Delete: `exact/path/to/old.py` (use `ide_refactor_safe_delete`)
- Rename: `OldName` → `NewName` (use `ide_refactor_rename`)
- Test: `tests/exact/path/to/test.py`

**Interfaces:**
- Consumes: [what this task uses from earlier tasks — exact signatures]
- Produces: [what later tasks rely on — exact function names, parameter
  and return types. A task's implementer sees only their own task; this
  block is how they learn the names and types neighboring tasks use.]
- Discovery: [how the produced component is made discoverable at runtime —
  CDI @ApplicationScoped, route registration, module export, DOM mount.
  "Not applicable" for pure utility types with no runtime discovery.]

**Test cases** (from test-strategy.md or taxonomy):
1. <test name as sentence> — <dimension(s)>
2. <test name as sentence> — <dimension(s)>
3. ...

- [ ] **Step 1: Write failing tests for cases 1-2**

```python
class TestSpecificComponent:
    def test_case_one_expected_behavior(self):
        result = function(input_a)
        assert result == expected_a

    def test_case_two_expected_behavior(self):
        result = function(input_b)
        assert result == expected_b
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/path/test.py::TestSpecificComponent -v`
Expected: 2 FAILED

- [ ] **Step 3: Write minimal implementation**

Use `ide_insert_member` for new methods, `ide_replace_member` for fixing
existing implementations. See ide-tooling for the full editing preference
hierarchy.

```python
def function(input):
    return expected
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/path/test.py::TestSpecificComponent -v`
Expected: 2 PASSED

- [ ] **Step 5: Write failing tests for remaining cases (edge/error)**

```python
    def test_case_three_edge_behavior(self):
        result = function(boundary_input)
        assert result == boundary_expected
```

- [ ] **Step 6: Implement edge/error handling, verify pass**

- [ ] **Step 7: Commit**

```bash
git add tests/path/test.py src/path/file.py
git commit -m "feat: add specific feature with comprehensive tests"
```
````

### Wiring Tasks

For every component that needs runtime discovery (DI bean, registered
service, exported module, DOM mount point, route registration), the plan
must include:
1. A step that makes the component discoverable
2. A test that verifies discovery works

The Interfaces block's Discovery field specifies the mechanism. A task
with a Produces entry but no Discovery entry in any task is a composition
defect caught by self-review step 10.

### System Verification Task

The final batch must include a system verification task. Type determined
by CLAUDE.md `**Type:**` field:

| Project type | Verification |
|-------------|-------------|
| Java/Quarkus | Boot application, verify new components assembled |
| TypeScript/React | Run in browser, navigate to feature, verify renders |
| Python CLI | Run command with real arguments, verify output |
| Library | Publish to local repo; consumer project imports and exercises API |
| Mixed (Java + TS) | Both backend boot AND browser verification |

For multi-repo plans, specify which branch of each repo to use at
verification time.

### Repo Responsibilities (Multi-Repo Plans)

Plans spanning multiple repos include:
1. `**Repos:** <list>` field in the plan header
2. A Repo Responsibilities section:

| Repo | What it owns in this plan | Why here, not elsewhere |
|------|--------------------------|------------------------|

The self-review checks: does each type live in the right repo per the
platform's tier model?

## No Placeholders

Every step must contain the actual content an engineer needs. These are
**plan failures** — never write them:
- "TBD", "TODO", "implement later", "fill in details"
- "Add appropriate error handling" / "add validation" / "handle edge cases"
- "Write tests for the above" (without actual test code)
- "Similar to Task N" (repeat the code — the engineer may be reading
  tasks out of order)
- Steps that describe what to do without showing how (code blocks
  required for code steps)
- References to types, functions, or methods not defined in any task
- **Bash cp/rm/mv for source files** — use `ide_move_file`, `ide_refactor_safe_delete`,
  `ide_refactor_rename` instead. Bash bypasses reference updates and breaks imports.
  Only use bash for non-code files (config, docs, scripts).

## Remember
- Exact file paths always
- Complete code in every step — if a step changes code, show the code
- Exact commands with expected output
- DRY, YAGNI, TDD, frequent commits

## Self-Review

After writing the complete plan, look at the spec with fresh eyes and
check the plan against it. This is a checklist you run yourself — not
a subagent dispatch.

**Review focus:** The spec is the authority. Check the plan against the
spec, not against the plan's own internal aesthetics. A beautifully
structured plan that misses a spec requirement is a failure. A rough
plan that covers every requirement is a success.

**1. Proportion check:** Compare the plan's weight to the issue's scale.
An XS issue with 10 tasks across 4 batches is over-engineered. An L
issue with 2 tasks is under-specified. If disproportionate, re-read the
spec — either the scale estimate was wrong (update it) or the plan has
scope creep (trim it).

**2. Spec coverage:** Skim each section/requirement in the spec. Can
you point to a task that implements it? List any gaps.

**3. Placeholder scan:** Search your plan for red flags — any of the
patterns from the "No Placeholders" section above. Fix them.

**4. Type consistency:** Do the types, method signatures, and property
names you used in later tasks match what you defined in earlier tasks?
A function called `clearLayers()` in Task 3 but `clearFullLayers()` in
Task 7 is a bug.

**5. Tooling safety scan:** Search every task for bash file operations on
source files. Any `cp`, `rm`, `mv`, `mkdir` targeting `.java`, `.ts`,
`.tsx`, `.py`, `.kt` files is a plan failure. Replace with:
- File moves → `ide_move_file`
- File deletes → `ide_refactor_safe_delete`
- Renames → `ide_refactor_rename`
- New members → `ide_insert_member`
- Body rewrites → `ide_replace_member`

Bash is only acceptable for non-code files (config, docs, scripts, test
fixtures) and for git/build commands.

**6. Test level coverage:** If a test strategy exists, verify coverage
**per test level** — not just aggregate. If the test strategy defines
integration tests, the plan must have at least one task implementing
integration-level tests. If it defines E2E tests, there must be E2E
tasks. "All coverage is unit tests" is a plan defect when the strategy
calls for more. For each level with zero tasks, flag a gap:

> Test coverage gap: test strategy defines integration tests but no
> plan task implements integration-level tests.

**7. Code block verification:** For every code block referencing an
external type (not defined within the plan):
- Extract the FQN from import statements before calling `ide_find_class`
  (avoid simple-name collisions)
- Verify constructor/method signatures via `ide_file_structure`
- For enums: verify constant names exist
- For interfaces: verify exactly one abstract method before treating as
  functional interface (default and static methods don't count)
- For generated types (JPA metamodel `*_`, Lombok `*Builder`, MapStruct
  `*Impl`, Panache active record methods, Querydsl `Q*`): annotate as
  `[GENERATED — verify at build time]` rather than `[TBD]`

**IDE unavailable (XS/S):** Annotate all external type references as
`[UNVERIFIED — no IDE]`. The plan proceeds with these visible.

**8. Dependency reachability:** For each task, verify every type in the
"Consumes" block is importable from the target module. Use the grounding
model's dependency graph (or live IDE if no model). If unreachable: fire
the disposition mechanism from
[friction-disposition-prompt.md](../brainstorming/friction-disposition-prompt.md).

**IDE unavailable (XS/S):** Skip entirely — no model and no IDE means
no reachability data.

**9. Architectural coherence:** Cross-check the Repo Responsibilities
table against the grounding model:
- Does each type live in the right repo per the tier model?
- Does any new type duplicate an existing SPI?
- Does any new cross-repo dependency create tension?

Without a grounding model: use CLAUDE.md directly for ownership and tiers;
fall back to live IDE SPI discovery for duplication; check only declared
coupling constraints for tension.

**10. Structural composition check:** Verify every task with an
`Interfaces.Produces` entry has a matching `Interfaces.Discovery` entry
somewhere in the plan (same task or later task). A Produces entry with no
matching Discovery entry is the composition defect. This check uses plan
data only — no model or IDE needed.

**11. Destructive composition check:** For any task that modifies a file
containing connection points (CDI annotations, route registrations, DOM
mount elements), the plan must include a verification step. Use targeted
IDE queries to detect connection points. For DOM elements without naming
conventions: degrade to manual prompt.

**12. Repo Responsibilities check (multi-repo only):** If `**Repos:**`
lists more than one repo, the Repo Responsibilities section must be
present. If absent, flag as a plan defect.

### Self-review execution order

Steps 6-12 execute in fixed order. Disposition ripple: if step 8 adds
new tasks, re-run steps 7-8 on the new content only, then re-run steps
9-12 on the full updated plan.

If you find issues, fix them inline. No need to re-review — just fix
and move on. If you find a spec requirement with no task, add the task.

Optionally, dispatch a plan reviewer subagent using the template at
[plan-document-reviewer-prompt.md](plan-document-reviewer-prompt.md)
for an independent review.

### Knowledge Retention

When the plan identifies out-of-scope work (E2E tests, upstream fixes,
missing SPIs):
- File GitHub issues, reference in the plan's References section
- If the work is a prerequisite, make the dependency explicit
- Record deferred items using the structured format (see brainstorming
  §Knowledge Retention)

## Review Depth Prompt (Plans)

After the plan is written and approved, assess whether it warrants review.
Plans are typically lighter than specs — default recommendation is
Coherence / Light or Skip.

1. Present full recommendation with reasoning as text.
2. Single `AskUserQuestion` with all options in ascending cost order.
   Mark recommendation with "(Recommended)" in its natural position.
   Never omit options:
   - Skip
   - Light (~2 min)
   - Standard (~5 min)
   - Adversarial (~12 min)

If a review surfaces issues, revise the plan before proceeding to execution.

## Execution Handoff

After saving the plan (and optional review), offer execution choice:

**"Plan complete and saved to `$WORKSPACE/plans/<filename>.md`."**

Every plan must end with a References section listing all sources consulted:
```markdown
## References

- [spec-name.md] — design spec this plan implements
- [source-file:line] — key code files examined
- [GE-ID] — garden entries consulted
- [protocol] — protocols that constrain the implementation
- [GitHub #N] — related issues
```

Commit the plan immediately after writing:
```bash
git -C "$WORKSPACE" add plans/
git -C "$WORKSPACE" commit -m "wip(plan): implementation plan for #<N> Refs #<N>"
```

**Inject task summary into `.queue`:** After writing the plan doc, write
a task summary into the unified `.queue` so the lifecycle queue shows both
issue order AND task progress. Resolve the queue path first:

```bash
# Get the queue path (self-resolves via queue_io.queue_dir)
python3 ~/.claude/skills/work-slot/plan_manager.py detect <workspace>
# Use the QUEUE_PATH from detect output
python3 ~/.claude/skills/work-slot/plan_manager.py inject-tasks <QUEUE_PATH> \
  tasks="<batch1>:<task1>,<batch1>:<task2>,<batch2>:<task3>"
```

Example: `tasks="Foundation:Create adapter,Foundation:Add validation,Wiring:Connect pipeline"`

This adds indented batch/task checkboxes under the active issue in `.queue`.
The detail plan doc (`plans/*.md`) remains the executor's reference; the
`.queue` summary provides the at-a-glance view.

**Default: invoke `executing-plans`** — inline execution with full access
to skills, IntelliJ MCP, and project context. Review the diff after each
task inline.

**Exception: invoke `subagent-driven-development`** only when tasks are
genuinely parallelisable (no shared state, different modules, each 30+
minutes) and parallel execution would save significant wall-clock time.
SDD subagents lose access to skills and IntelliJ — only use when the
parallelism justifies that cost.

Do not ask the user to choose. Use EP unless the plan clearly meets the
SDD criteria above.

## Success Criteria

Plan is complete when:

- ✅ Spec reviewed and understood (gaps identified and resolved)
- ✅ Tasks decomposed with clear acceptance criteria
- ✅ Dependencies between tasks identified
- ✅ Plan written to file, committed, and path communicated to execution skill
- ✅ User approved the plan

**Not complete until** the user confirms and an execution skill is invoked.

## Skill Chaining

**Invoked by:**
- `brainstorming` — primary upstream. Brainstorming produces the spec;
  this skill produces the plan.

**Invokes:**
- `design-review` — conditionally, when review depth prompt selects a review (not Skip)
- `subagent-driven-development` — premium execution mode (recommended
  for 3+ independent tasks)
- `executing-plans` — direct execution mode (sequential plans, low
  overhead)

**Complements:**
- `test-driven-development` — every implementation task in the plan
  follows TDD. The plan encodes this in its step structure (write
  failing test → verify fail → implement → verify pass).
- `ide-tooling` — plans note structural editing as the preferred code
  authoring approach. Implementers use Navigate tools for understanding
  code, Edit tools for writing it.
- `verification-before-completion` — after each task in the plan, verify
  before marking done.

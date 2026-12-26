# Test Strategy Pipeline Design

**Issue:** Hortora/soredium#682
**Date:** 2026-12-26
**Status:** Draft

## Problem

The brainstorming → writing-plans → TDD → code-review pipeline produces
thin test specs. Each stage passes the problem downstream:

- **Brainstorming** lists "testing" as one word in a bullet under
  "Presenting the Design." No test strategy section. The spec reviewer
  (`spec-document-reviewer-prompt.md`) has no Testing category.
- **Writing-plans** templates one test per task. The TDD cycle shows
  `write failing test → implement → pass` with a single test per step.
- **TDD** has strong red-green-refactor discipline and a post-hoc
  verification checklist, but the checklist is reviewed after
  implementation when it's too late to triple the test count. No
  coverage methodology, no combinatorial guidance.
- **Code-review** checks for missing tests per new branch but never
  assesses whether the suite is comprehensive or readable.

The result: every project requires manual pushing to get comprehensive
tests. E2E, combinatorial, and robustness coverage is consistently
underrepresented.

Additionally, tests are written as verification artifacts, not
documentation. Cryptic names, flat structure, synthetic data — a new
developer cannot learn the system by reading the tests.

## Design Principles

1. **Test strategy is a design decision.** Which dimensions apply, how
   thorough the coverage should be, what the e2e scenarios look like —
   these are design questions, not implementation afterthoughts.
2. **Separation of concerns.** The agent that designed the system should
   not design the tests. Same blind spots, same assumptions. A fresh
   agent reads the spec cold and asks "what could break?" The
   brainstorming agent dispatches the test-strategy subagent and commits
   the result, but the strategy itself is produced by a fresh agent with
   no access to the design conversation — the independence is in the
   analysis, not the commit.
3. **Tests are documentation.** Every test suite should be readable as a
   tutorial by someone learning the system. This is universal — not
   opt-in per project.
4. **Coverage is planned, not emergent.** The input dimensions and their
   cross-products are identified before the first test is written, not
   discovered during implementation.

## Test Dimensions Taxonomy

Every project selects from this taxonomy based on what the design reveals.
Not every dimension applies to every project.

| Dimension | What it proves | When it applies |
|-----------|---------------|-----------------|
| Unit | Individual component correctness | When component has observable behavior (not trivial forwarding, constants, or config) |
| Behavioral | Observable behavior matches spec | When component has observable behavior |
| Happy path | Core use cases work end-to-end | When component has observable behavior |
| Robustness | Graceful handling of bad input, failures, edge cases | When component accepts external input or interacts with fallible dependencies |
| Correctness | Algorithmic/logical soundness, boundary values | When logic is non-trivial |
| Thread safety | Concurrent access doesn't corrupt state | When shared mutable state exists |
| Macro / use-case | Larger user journeys through the system | When the system has multi-step workflows |
| API shape | Interface design works as intended, demonstrates contract | When the system exposes an API (public, internal, or CLI) |
| E2E | Full system integration, real dependencies | When the system has external dependencies or multi-component interaction |
| Property-based | Invariants hold across generated inputs | When input space is large or combinatorial |
| State transition | Valid state sequences, invalid transitions rejected | When the system has a state machine or lifecycle |
| Boundary / edge | Limits, empty, null, overflow, off-by-one | When inputs have defined ranges or special values |
| Error path | Specific failure modes produce correct errors | When failure modes are distinct and meaningful |
| Contract / interface | Component boundaries honor their contracts | When the system has internal module boundaries |
| Combinatorial | Cross-product of input dimensions | When multiple independent inputs interact |
| Idempotency | Repeated operations produce same result | When operations have side effects |

**Not a planning dimension:** Regression testing (capturing bugs as
failing tests) is a bug-fix protocol, not a coverage dimension. It
cannot appear in a pre-implementation coverage matrix because bugs
don't exist yet. TDD's existing bug-fix workflow handles this: "Write
a failing test that reproduces the bug."

## Tests as Documentation Principles

These apply universally to all projects.

### Naming

Test names are sentences a user can scan to understand the system:

```python
# Bad — cryptic, tells you nothing about behavior
def test_enqueue_3(): ...
def test_edge_case(): ...

# Good — the test name IS the specification
def test_enqueue_on_full_queue_blocks_until_space_available(): ...
def test_dequeue_from_empty_queue_returns_none_immediately(): ...
```

### Hierarchy

Describe/context blocks (or nested classes in Java, nested describes in
TS/JS) create a navigable table of contents:

```python
class TestQueue:
    """Queue operations — the core data structure."""

    class TestEnqueue:
        """Adding items to the queue."""
        def test_enqueue_single_item_increases_size_by_one(self): ...
        def test_enqueue_preserves_insertion_order(self): ...
        def test_enqueue_on_full_queue_blocks_until_space_available(self): ...

    class TestDequeue:
        """Removing items from the queue."""
        def test_dequeue_returns_oldest_item_first(self): ...
        def test_dequeue_from_empty_queue_returns_none_immediately(self): ...

    class TestConcurrency:
        """Thread safety under concurrent access."""
        def test_concurrent_enqueue_dequeue_preserves_all_items(self): ...
```

Reading the class and method names alone tells you what the queue does,
how it behaves, and what edge cases exist.

### Test Data

Use meaningful themes that make the domain concrete:

```python
# Bad — synthetic, tells you nothing
item_a, item_b, item_c = "foo", "bar", "baz"

# Good — themed, makes the domain tangible
book_1984 = Book("1984", author="George Orwell", year=1949)
book_dune = Book("Dune", author="Frank Herbert", year=1965)
book_neuromancer = Book("Neuromancer", author="William Gibson", year=1984)
```

The theme should be consistent within a test file and relate to the
domain being tested (a library system uses books, a messaging system
uses messages with realistic content).

### File Structure

Test files mirror the module structure:
- `test_queue.py` maps to `queue.py`
- Subdivide by capability when a module is large
- Happy path tests come first (the tutorial), edge cases follow (the
  reference)
- Each test file's top-level structure reads like a table of contents

### The Tutorial Test

For every major component, one test method should be readable as a
tutorial — it walks through the happy path with comments explaining
each step:

```python
def test_complete_order_lifecycle(self):
    # A customer places an order
    order = Order.create(customer=self.customer, items=[self.widget])

    # The warehouse confirms stock and ships
    order.confirm()
    order.ship(tracking="1Z999AA10123456784")

    # The customer receives and the order completes
    order.deliver()

    assert order.status == OrderStatus.DELIVERED
    assert order.tracking == "1Z999AA10123456784"
```

## Changes by Skill

### 1. `test-driven-development/writing-good-tests.md`

**Current content:** Two principles (Name the Break, Exercise the Real
Thing), mutation check, quick reference, warning signs.

**Add three sections after the existing content:**

1. **Test Dimensions Taxonomy** — the full table above, with guidance on
   identifying which dimensions apply from a spec
2. **Tests as Documentation** — the naming, hierarchy, test data, file
   structure, and tutorial test principles above
3. **Coverage Strategy** — methodology for designing a test suite:
   - Identify input dimensions from the spec
   - Enumerate boundary values per dimension
   - Consider the cross-product — which combinations matter?
   - Map state transitions — valid sequences and invalid ones
   - Identify e2e scenarios from user journeys
   - Property-based testing when the input space is large

### 2. `brainstorming/SKILL.md`

**New step: Test Strategy** — inserted between "Spec self-review"
(step 8) and "User reviews written spec" (step 9).

**Pipeline state:** Add `TEST_STRATEGY` state to the state machine.
Transition: `SPEC_SELF_REVIEW` → `TEST_STRATEGY` → (existing flow to
user review / `POST_SPEC_REVIEW`). Write to `pipeline.state` before
dispatching the agent. If the session crashes during agent execution,
resume picks up at `TEST_STRATEGY` and re-dispatches the agent.

After the spec is written, committed, and self-reviewed, brainstorming
dispatches a **fresh subagent** (not a fork) to produce the test strategy.

**Agent context (what it receives):**
- The spec document (read from disk — no brainstorming conversation)
- The decisions.md file (for trade-off awareness)
- The `writing-good-tests.md` reference (taxonomy + coverage strategy)
- The project type from CLAUDE.md (for language-specific conventions)
- The issue number (for commit references)

**Agent constraints:**
- No access to the brainstorming conversation or session context
- May read the codebase for existing test patterns and conventions
- Must not modify the spec or any non-test-strategy files
- Output must follow the schema below

**Agent dispatch:** Synchronous (brainstorming waits for completion).
If the agent fails or times out, brainstorming reports the failure and
continues to user review — the test strategy is valuable but not a gate
on the rest of the pipeline.

**Output schema** — the agent produces
`$WORKSPACE/specs/<branch>/test-strategy.md` with this structure:

```markdown
# Test Strategy

**Spec:** <spec filename>
**Date:** <ISO date>

## Applicable Dimensions

| Dimension | Applies | Rationale |
|-----------|---------|-----------|
| Unit | Yes/No | Why this dimension applies or doesn't |
| Behavioral | Yes/No | ... |
| ... | ... | ... |

## Coverage Matrix

### <Component/Module Name>

| Input Dimension | Boundary Values | Key Combinations |
|----------------|-----------------|------------------|
| <input 1> | <values> | <which cross-products matter> |
| <input 2> | <values> | ... |

**Test cases:**
1. <test name as sentence> — <which dimension(s) it covers>
2. ...

### <Next Component/Module>
...

## E2E / Macro Scenarios

### Scenario: <name>
**Journey:** <step-by-step user journey>
**Happy path assertion:** <what success looks like>
**Failure variants:**
- <failure 1> — <expected behavior>
- <failure 2> — <expected behavior>

## API Shape Tests

| Interface | Method/Endpoint | Contract to verify |
|-----------|----------------|-------------------|
| ... | ... | ... |

## Test Organization

**File structure:**
- <test file> → <maps to module> — <what it covers>
- ...

**Naming convention:** <convention for this project>
**Test data theme:** <theme and rationale>

## Risk-Weighted Priorities

| Area | Risk | Investment | Rationale |
|------|------|------------|-----------|
| <area> | High/Med/Low | Heavy/Standard/Light | Why |
```

The schema is enforced by structure, not parsing — downstream skills
read it as a reference document, not as machine-parseable input. The
headings are the contract.

**Agent prompt template** lives at
`brainstorming/test-strategy-agent-prompt.md` (same pattern as
`spec-document-reviewer-prompt.md`). The template includes:
- Role: "You are a test strategist reviewing a design spec..."
- Context injection slots: spec path, decisions path, writing-good-tests
  path, project type
- Output format: the schema above
- Constraint: "You did not design this system. Read the spec as an
  outsider and ask: what could break? what would a new developer need
  to understand? what are the input dimensions and their cross-products?"

**Spec reviewer update** — `spec-document-reviewer-prompt.md` gets a new
**Testing** review category. It checks whether the spec provides enough
information for the test strategy agent: testable requirements, clear
boundaries, identifiable input dimensions. It does NOT design the test
strategy — it checks the spec is testable.

**Path discovery** — the test-strategy.md path follows the existing
convention: `$WORKSPACE/specs/<branch>/test-strategy.md`. Downstream
skills (writing-plans, TDD, code-review) resolve `$WORKSPACE` via
ctx.py and discover the file by branch name. See §Path Discovery below.

### 3. `writing-plans/SKILL.md`

**Path discovery:** At plan creation time, resolve `$WORKSPACE` via
ctx.py and look for `$WORKSPACE/specs/<branch>/test-strategy.md`. If
found, load it as a reference for test case enumeration. If absent
(bug-fix branches, legacy projects, quick-fixes), the plan author
uses the taxonomy from `writing-good-tests.md` directly — reduced
quality but not blocked.

**Task template expansion** — from one test per task to N tests per task.
The plan must include actual test code in every step (the existing
"No Placeholders" rule). The test strategy provides the test case list;
the plan provides the code.

Current template:
```
Write failing test → verify fail → implement → verify pass → commit
```

New template (concrete example):
```markdown
### Task 2: Queue enqueue operations

**Test cases** (from test-strategy.md §Coverage Matrix — Queue):
1. enqueue single item increases size by one (Unit, Behavioral)
2. enqueue preserves insertion order (Behavioral)
3. enqueue on full queue blocks until space available (Robustness, Boundary)
4. enqueue null item raises ValueError (Error path)

**Step 2a** — Write failing tests for cases 1-2
\`\`\`python
class TestEnqueue:
    def test_enqueue_single_item_increases_size_by_one(self):
        queue = BoundedQueue(capacity=10)
        queue.enqueue(book_1984)
        assert queue.size() == 1

    def test_enqueue_preserves_insertion_order(self):
        queue = BoundedQueue(capacity=10)
        queue.enqueue(book_1984)
        queue.enqueue(book_dune)
        assert queue.peek() == book_1984
\`\`\`
Run: `pytest test_queue.py::TestEnqueue -v` → expect 2 FAILED

**Step 2b** — Implement enqueue, verify pass
...

**Step 2c** — Write failing tests for cases 3-4
...

**Step 2d** — Implement boundary/error handling, verify pass
...

Commit when all 4 cases pass.
```

Each task references the applicable test dimensions from the test
strategy document. When no test strategy exists, the plan author
enumerates cases using the taxonomy directly.

**Test Infrastructure** — added to the existing **File Structure**
section (not a separate section, to avoid collision). Under the
existing file listing, add:
- Shared test fixtures and helpers needed
- Test utilities (builders, factories, custom assertions)
- Test data theme and rationale

Test file organization (which files map to which modules, hierarchy
structure) stays in File Structure where it already belongs.

### 4. `test-driven-development/SKILL.md`

**Path discovery:** At implementation time, resolve `$WORKSPACE` via
ctx.py and look for `$WORKSPACE/specs/<branch>/test-strategy.md`. If
found, use it for enumeration. If absent, use the taxonomy from
`writing-good-tests.md` directly — the engineer identifies applicable
dimensions from the code they're about to write.

**Add pre-implementation enumeration** (new, alongside the existing
verification checklist — the existing checklist is NOT removed):

```
BEFORE writing the first test for a task:
  1. If test-strategy.md exists: read the coverage matrix for this
     task's component and extract the test case list
  2. If no test strategy: identify applicable dimensions from the
     taxonomy, enumerate cases manually
  3. Write the enumeration as a comment block at the top of the test
     file (or as TODO comments for each case) — this persists it
     across session crashes
  4. Order: happy path first, then edge cases, then failure modes
  5. Implement each case via red-green-refactor
```

**Granularity:** "Task" is the unit, not "component." The plan defines
tasks; each task has an enumerated test case list. A task may cover a
method, a class, or a feature — the plan decides the boundary. The
enumeration covers all test cases for that task's scope.

**Existing verification checklist stays.** It runs after implementation
as it does today ("Watched each test fail before implementing," "Each
test failed for expected reason"). The enumeration is a new pre-step;
the verification is the existing post-step. Both are needed — the
enumeration decides what to test, the verification confirms each test
was done correctly.

**Tests-as-documentation enforcement** — TDD references
`writing-good-tests.md` for naming, theming, and organization as tests
are written. Each test name must be a sentence describing the behavior.

**Suite review step** — after all tests for a task pass:
- Does the test file read like documentation?
- Can you understand the task's behavior by reading test names alone?
- Is the hierarchy navigable?
- Does the test data use meaningful themes?
- Are happy path tests first, edge cases after?

### 5. `code-review/*.md` (java.md, python.md, typescript.md)

**Path discovery:** At review time, resolve `$WORKSPACE` via ctx.py and
look for `$WORKSPACE/specs/<branch>/test-strategy.md`.

**Two new review items** in each language file's testing section:

**Test comprehensiveness:**
- **When test-strategy.md exists** (🔴 CRITICAL): Does the test suite
  cover the dimensions identified in the test strategy? Are there gaps
  in the coverage matrix?
- **When no test strategy exists** (🟡 WARNING): Are there obvious
  gaps — untested state transitions, missing boundary cases, no e2e
  coverage for a critical workflow? Use the taxonomy from
  `writing-good-tests.md` as the reference instead.
- In both cases: Are combinatorial interactions tested where multiple
  inputs interact?

**Language-specific comprehensiveness signals:**

| Language | Signal to check |
|----------|----------------|
| **Python** | Missing `@pytest.mark.parametrize` for multi-input cases; no `pytest-cov` or `--cov-report` in CI; property tests via `hypothesis` absent when input space is large |
| **Java** | Missing `@ParameterizedTest` or `@TestFactory` for data-driven cases; no JaCoCo report configured; missing `@Nested` classes for hierarchical organization |
| **TypeScript** | Missing `describe.each` / `it.each` for parameterized cases; no coverage via Istanbul/c8; missing property tests via `fast-check` when input space is large |

**Test readability** (🟡 WARNING):
- Are tests named as sentences describing behavior?
- Is the hierarchy navigable — can you understand the component from
  test names alone?
- Does test data use meaningful themes, not synthetic values?
- Do happy path tests come before edge cases?
- Is there at least one tutorial-style test for each major component?

## Path Discovery

All skills that consume test-strategy.md use the same resolution:

1. Resolve `$WORKSPACE` via ctx.py (`NOTES_PATH` when set, else
   `WORKSPACE`)
2. Resolve `<branch>` from the current git branch name
3. Look for `$WORKSPACE/specs/<branch>/test-strategy.md`
4. If not found, fall back gracefully:
   - **writing-plans**: enumerate test cases from the taxonomy directly
   - **TDD**: enumerate from taxonomy; reduced quality but not blocked
   - **code-review**: downgrade comprehensiveness check to 🟡 WARNING,
     use taxonomy as reference instead of test strategy

This matches the existing convention — brainstorming already writes
specs to `$WORKSPACE/specs/<branch>/` and downstream skills already
resolve `$WORKSPACE` via ctx.py.

## What This Does NOT Change

- **Individual test quality** — `writing-good-tests.md`'s existing
  principles (Name the Break, Exercise the Real Thing, Mutation Check)
  are untouched. They're correct and battle-tested.
- **Red-green-refactor discipline** — TDD's core process is unchanged.
  The expansion adds coverage breadth to the existing depth.
- **Design-review** — the spec review process is unchanged except for
  the new Testing category in the reviewer prompt.
- **Branch-audit** — already checks for "gaps in edge case coverage,
  untested scenarios" in the Conformance dimension. No change needed.

## Skill Chaining Impact

```
brainstorming
  └─ [NEW] test strategy agent → produces test-strategy.md
  └─ writing-plans (existing chain)
       └─ references test-strategy.md for task-level test cases
       └─ TDD (existing chain)
            └─ loads writing-good-tests.md (expanded)
            └─ pre-implementation enumeration from test strategy
       └─ code-review (existing chain)
            └─ checks test comprehensiveness against test strategy
            └─ checks test readability against documentation principles
```

## Files Changed

| File | Change |
|------|--------|
| `test-driven-development/writing-good-tests.md` | Add taxonomy, documentation principles, coverage strategy |
| `brainstorming/SKILL.md` | Add Test Strategy step after spec self-review |
| `brainstorming/test-strategy-agent-prompt.md` | New file — agent prompt template |
| `brainstorming/spec-document-reviewer-prompt.md` | Add Testing review category |
| `writing-plans/SKILL.md` | Expand task template, add Test Infrastructure and Test Organization sections |
| `test-driven-development/SKILL.md` | Verification → pre-implementation enumeration, suite review step |
| `code-review/java.md` | Add test comprehensiveness + test readability items |
| `code-review/python.md` | Add test comprehensiveness + test readability items |
| `code-review/typescript.md` | Add test comprehensiveness + test readability items |

## References

- `test-driven-development/writing-good-tests.md` — existing test quality principles
- `brainstorming/spec-document-reviewer-prompt.md` — existing spec reviewer pattern
- `branch-audit/SKILL.md:51` — existing "edge case coverage" check
- `design-review/review-tiers.md` — existing review depth framework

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
   agent reads the spec cold and asks "what could break?"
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
| Unit | Individual component correctness | Always |
| Behavioral | Observable behavior matches spec | Always |
| Happy path | Core use cases work end-to-end | Always |
| Robustness | Graceful handling of bad input, failures, edge cases | Always |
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
| Regression | Captured bugs stay fixed | Methodology — applied when bugs are found |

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

After the spec is written, committed, and self-reviewed, brainstorming
dispatches a **fresh subagent** (not a fork) to produce the test strategy.

The agent:
1. Reads the spec document cold — no access to brainstorming conversation
2. Loads `writing-good-tests.md` for the taxonomy and coverage strategy
3. Produces `$WORKSPACE/specs/<branch>/test-strategy.md` containing:
   - **Applicable dimensions** — which dimensions from the taxonomy
     apply, with rationale
   - **Coverage matrix** — input dimensions × expected behaviors, the
     cross-product that matters
   - **E2E / macro scenarios** — user journeys, happy path + failure
     variants
   - **API shape tests** — interface contracts that demonstrate the design
   - **Test organization** — file structure, naming conventions, theming
   - **Risk-weighted priorities** — which areas get the most test
     investment and why
4. The test strategy document is committed alongside the spec

**Agent prompt template** lives at
`brainstorming/test-strategy-agent-prompt.md` (same pattern as
`spec-document-reviewer-prompt.md`).

**Spec reviewer update** — `spec-document-reviewer-prompt.md` gets a new
**Testing** review category. It checks whether the spec provides enough
information for the test strategy agent: testable requirements, clear
boundaries, identifiable input dimensions. It does NOT design the test
strategy — it checks the spec is testable.

### 3. `writing-plans/SKILL.md`

**Task template expansion** — from one test per task to N tests per task.

Current template:
```
Write failing test → verify fail → implement → verify pass → commit
```

New template:
```
Enumerate test cases from test strategy for this task →
For each test case:
  Write failing test → verify fail → implement → verify pass →
Commit when all cases for this task pass
```

Each task references the applicable test dimensions from the test
strategy document.

**New plan section: Test Infrastructure** — planned up front, before
implementation tasks:
- Shared fixtures and helpers needed
- Test utilities (builders, factories, custom assertions)
- Test file organization (which files, what hierarchy)

**New plan section: Test Organization** — references the test strategy's
organization plan:
- File naming convention
- Module-to-test-file mapping
- Hierarchy structure (describe/context/nested classes)

### 4. `test-driven-development/SKILL.md`

**Verification checklist → pre-implementation enumeration.** Before
writing the first test for a component, enumerate all test cases it
needs across applicable dimensions. The enumeration is the gate — not
the post-hoc checklist.

```
BEFORE writing the first test for a component:
  1. Read the test strategy document for this component's dimensions
  2. List every test case across all applicable dimensions
  3. Order: happy path first, then edge cases, then failure modes
  4. This list IS the work — implement each case via red-green-refactor
```

**Tests-as-documentation enforcement** — TDD references
`writing-good-tests.md` for naming, theming, and organization as tests
are written. Each test name must be a sentence describing the behavior.

**Suite review step** — after all tests for a component pass:
- Does the test file read like documentation?
- Can you understand the component by reading test names alone?
- Is the hierarchy navigable?
- Does the test data use meaningful themes?

### 5. `code-review/*.md` (java.md, python.md, typescript.md)

**Two new review items** in each language file's testing section:

**Test comprehensiveness** (🔴 CRITICAL):
- Does the test suite cover the dimensions identified in the test
  strategy?
- Are there obvious gaps — untested state transitions, missing boundary
  cases, no e2e coverage for a critical workflow?
- Are combinatorial interactions tested where multiple inputs interact?

**Test readability** (🟡 WARNING):
- Are tests named as sentences describing behavior?
- Is the hierarchy navigable — can you understand the component from
  test names alone?
- Does test data use meaningful themes, not synthetic values?
- Do happy path tests come before edge cases?
- Is there at least one tutorial-style test for each major component?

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

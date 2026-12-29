---
name: test-driven-development
description: Use when implementing any feature or bugfix, before writing implementation code
---

# Test-Driven Development (TDD)

## Overview

Write the test first. Watch it fail. Write minimal code to pass.

**Core principle:** If you didn't watch the test fail, you don't know if it tests the right thing.

**Violating the letter of the rules is violating the spirit of the rules.**

## When to Use

**Always:**
- New features
- Bug fixes
- Refactoring
- Behavior changes

**Exceptions (ask your human partner):**
- Throwaway prototypes
- Generated code
- Configuration files

Thinking "skip TDD just this once"? Stop. That's rationalization.

## The Iron Law

```
NO PRODUCTION CODE WITHOUT A FAILING TEST FIRST
```

Write code before the test? Delete it. Start over.

**No exceptions:**
- Don't keep it as "reference"
- Don't "adapt" it while writing tests
- Don't look at it
- Delete means delete

Implement fresh from tests. Period.

## Red-Green-Refactor

```mermaid
flowchart TD
    RED["RED: Write failing test"] --> VERIFY_RED{"Verify fails correctly"}
    VERIFY_RED -->|"yes"| GREEN["GREEN: Minimal code to pass"]
    VERIFY_RED -->|"wrong failure"| RED
    GREEN --> VERIFY_GREEN{"Verify passes — all green"}
    VERIFY_GREEN -->|"yes"| REFACTOR["REFACTOR: Clean up"]
    VERIFY_GREEN -->|"no"| GREEN
    REFACTOR --> STILL_GREEN{"Still green?"}
    STILL_GREEN -->|"yes"| NEXT["Next behaviour"]
    STILL_GREEN -->|"no"| REFACTOR
    NEXT --> RED
```

### RED — Write Failing Test

Write one minimal test showing what should happen.

**Requirements:**
- One behaviour per test
- Clear name that describes the expected behaviour
- Real code, not mocks (mock only what is unavoidable: external I/O, network, slow services)
- Use `ide_insert_member` to add test methods structurally

**The test name IS the specification.** "rejects empty email" tells you
exactly what the code should do. "test1" tells you nothing.

### Verify RED — Watch It Fail

**MANDATORY. Never skip.**

Run the test. Confirm:
- Test fails (not errors — compilation errors mean the test is broken, not failing)
- Failure message matches what you expect
- Fails because the feature is missing, not because of typos or setup

**Test passes immediately?** You're testing existing behaviour. Fix the test.
**Test errors?** Fix the error, re-run until it fails correctly.

### GREEN — Minimal Code

Write the simplest code that makes the test pass.

- Use `ide_insert_member` for new methods, `ide_replace_member` to fix existing ones
- Don't add features beyond what the test requires
- Don't refactor yet
- Don't "improve" code that isn't being tested

**YAGNI:** If the test doesn't ask for it, don't build it.

### Verify GREEN — Watch It Pass

**MANDATORY.**

Run the test. Confirm:
- The new test passes
- All existing tests still pass
- Output is clean (no errors, no warnings)

**New test fails?** Fix the production code, not the test.
**Existing tests break?** Fix them now — don't defer.

**Run the project's full test suite**, not just the file you wrote.
Scope bounds the deliverable, not the verification — a change that
passes its own test but breaks another is not green.

### REFACTOR — Clean Up

After green only:
- Remove duplication
- Improve names
- Extract helpers

Keep tests green throughout. Don't add behaviour during refactor.

### Repeat

Next failing test for the next behaviour.

## Good Tests

| Quality | Good | Bad |
|---------|------|-----|
| **Minimal** | One behaviour. "and" in name? Split it. | "validates email and domain and whitespace" |
| **Clear** | Name describes expected behaviour | "test1", "it works" |
| **Shows intent** | Demonstrates desired API | Obscures what code should do |
| **Real** | Tests real implementation | Tests mock existence or mock behaviour |

## Writing Good Tests

Read [writing-good-tests.md](writing-good-tests.md) for the full
reference. The two governing principles:

- **Name the Break** — before writing the body, name the production
  change that should fail the test. Cannot name one? Redesign.
- **Exercise the Real Thing** — assert real behavior, not mock existence.
  Mock at the slow/external level, never the layer the test depends on.
- **Mutation Check** — mentally mutate production code; at least one test
  should fail for each realistic mutation.

## Common Rationalizations

| Excuse | Why it's wrong |
|--------|---------|
| "Too simple to test" | Simple code breaks. Test takes 30 seconds. The simplest functions accumulate the most callers. |
| "I'll test after" | You never saw the test fail. A test that passes immediately proves nothing — it might test the wrong thing, miss edge cases, or test implementation instead of behavior. |
| "Tests after achieve same goals" | Tests-after answer "what does this do?" Tests-first answer "what should this do?" Tests-after are biased by your implementation — you test what you built, not what's required. |
| "Already manually tested" | Manual testing is ad-hoc: no record, can't re-run, easy to forget cases under pressure. Automated tests are systematic and run the same way every time. |
| "Deleting X hours is wasteful" | Sunk cost fallacy. The time is already gone. Working code without real tests is technical debt that compounds. Delete and rewrite with TDD. |
| "Keep as reference, write tests first" | You'll adapt it. That's testing after with extra steps. Delete means delete. |
| "Need to explore first" | Fine. Throw away exploration completely, then start with TDD. Exploration that survives IS the implementation — untested. |
| "Test hard = design unclear" | Listen to the test. Hard to test = hard to use. The test is telling you the interface needs rethinking. |
| "TDD will slow me down" | TDD is faster than debugging. The time you "save" skipping tests you spend finding bugs later, with less context. |
| "Manual test faster" | Manual doesn't prove edge cases. You'll re-test every change manually, forever. Automated tests run the same way every time. |
| "Existing code has no tests" | You're improving it. Add tests for what you change. Leave what you don't touch alone. |

## Red Flags — STOP and Start Over

- Code before test
- Test after implementation
- Test passes immediately
- Can't explain why test failed
- Tests added "later"
- Rationalizing "just this once"
- "I already manually tested it"
- "Tests after achieve the same purpose"
- "It's about spirit not ritual"
- "Keep as reference" or "adapt existing code"
- "Already spent X hours, deleting is wasteful"
- "TDD is dogmatic, I'm being pragmatic"
- "This is different because..."

**All of these mean: Delete code. Start over with TDD.**

## Bug Fix Workflow

1. Write a failing test that reproduces the bug
2. Verify it fails for the right reason (the bug)
3. Fix the bug — minimal code
4. Verify the test passes
5. Verify all other tests still pass
6. The test is now a regression guard

Never fix bugs without a test.

## Pre-Implementation Enumeration

Before writing the first test for a task, enumerate all test cases
it needs. This is the work — the red-green-refactor cycle implements
each case.

```
BEFORE writing the first test:
  1. If test-strategy.md exists (resolve $WORKSPACE via ctx.py,
     look for specs/<branch>/test-strategy.md):
     Read the coverage matrix for this task's component and extract
     the test case list.
  2. If no test strategy:
     Identify applicable dimensions from the taxonomy in
     writing-good-tests.md. For this task's scope, list test cases
     across all applicable dimensions.
  3. Write the enumeration as a comment block at the top of the test
     file — this persists it across session crashes:

     # Test cases for <component>:
     # 1. <test name> — <dimension>  [ ]
     # 2. <test name> — <dimension>  [ ]
     # ...

  4. Order: happy path first, then edge cases, then failure modes.
  5. Implement each case via red-green-refactor. Check off each
     case in the comment as you complete it.
```

The enumeration is NOT a replacement for the Verification Checklist
below — the enumeration decides WHAT to test, the verification
confirms EACH test was done correctly. Both are needed.

## Verification Checklist

Before marking work complete:

- [ ] Every new function/method has a test
- [ ] Watched each test fail before implementing
- [ ] Each test failed for expected reason (feature missing, not typo)
- [ ] Wrote minimal code to pass each test
- [ ] All tests pass
- [ ] Output clean (no errors, warnings)
- [ ] Tests use real code (mocks only if unavoidable)
- [ ] Coverage is comprehensive, not just happy path:
  - Correctness (right output for valid input)
  - Boundary values (at threshold, one below, one above)
  - Edge cases (empty input, single element, zero-duration)
  - Error/failure paths (null returns, exceptions, invalid input)
  - Robustness (network failures, timeouts, malformed input)
  - Validation (reject invalid arguments)
  - Branch coverage (every new if/else and early return has a test)
  - Concurrency (if thread-safe by design, prove it)

Can't check all boxes? You skipped TDD. Start over.

## Suite Review

After all tests for a task pass and the Verification Checklist is
complete, review the test file as documentation:

- [ ] Can you understand the task's behavior by reading test names
      alone?
- [ ] Are test names sentences describing behavior, not method-name
      echoes?
- [ ] Is the hierarchy navigable (nested classes/describes group
      related tests)?
- [ ] Does test data use meaningful themes, not "foo"/"bar"/"test1"?
- [ ] Are happy path tests first, edge cases after?
- [ ] Is there a tutorial-style test that walks through the main
      use case with explanatory comments?

See `writing-good-tests.md` §Tests as Documentation for the full
principles.

## When Stuck

| Problem | Solution |
|---------|----------|
| Don't know how to test | Write wished-for API. Write assertion first. Ask your human partner. |
| Test too complicated | Design too complicated. Simplify interface. |
| Must mock everything | Code too coupled. Use dependency injection. |
| Test setup huge | Extract helpers. Still complex? Simplify design. |

## Final Rule

```
Production code → test exists and failed first
Otherwise → not TDD
```

No exceptions without your human partner's permission.

## Skill Chaining

**Process layer:** This skill defines HOW to work (test first, watch
fail, minimal code, refactor). Language-specific skills define WHAT
tools to use:
- `java-dev` — JUnit 5, AssertJ, @QuarkusTest, real CDI over Mockito
- `ts-dev` — Jest/Vitest, real implementations over MSW
- `python-dev` — pytest, fixtures, parametrize, real in-memory over mocks

**Foundational reading:** `~/.hortora/garden/approaches/testing.md` —
universal testing principles referenced by all three language skills.

**Pipeline integration:** During `subagent-driven-development` or
`executing-plans`, every implementation task follows TDD. The execution
skills reference TDD as methodology — they don't Skill-tool invoke it, but implementers follow its red-green-refactor cycle.

**IDE integration:** Use `ide-tooling` for structural editing during
the red-green-refactor cycle:
- `ide_insert_member` — add new test methods (RED phase)
- `ide_replace_member` — fix implementations (GREEN phase)
- `ide_file_structure` — find existing test methods to understand coverage

**Complements:**
- `verification-before-completion` — TDD verifies each unit.
  VBC verifies the whole before completion claims.
- `systematic-debugging` — bug found → write failing test (this skill's
  bug fix workflow) → then apply root-cause methodology.
- `dispatching-parallel-agents` — concurrent investigation uses TDD per agent
- `writing-plans` — plans reference TDD as the implementation methodology
- `brainstorming` — test-strategy.md produced during brainstorming
  feeds the pre-implementation enumeration
- `writing-skills` — skill testing follows the same red-green-refactor cycle

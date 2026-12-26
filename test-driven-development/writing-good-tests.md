# Writing Good Tests

**Load this reference when:** writing or changing tests, adding mocks, or
adding cleanup/helper methods for tests.

## Overview

A test exists to catch a specific break. Two principles govern everything
here:

```
1. Every test names the break it catches
2. Every test exercises the real thing
```

Strict TDD produces both naturally: a test written first and watched
failing against real code has already proven it can fail, and only earns
a mock when the real dependency proves slow or external.

**Type-safe first pass.** In typed languages, the compiler is your first
test. A failing type check IS a failing test — fix the types before
writing the runtime assertion. `ide_diagnostics` catches these before
you run anything.

## Principle 1: Name the Break

Before writing the test body, answer: **what production change should
make this test fail — and is that change a bug or a decision?** A test
earns its place by catching a wrong branch, missing side effect, wrong
argument, boundary case, or broken contract.

**Derive expectations independently.** Use literals and hand-checked
fixtures; table-driven tests with literal `want` values are the preferred
shape. An expectation computed by the code under test — or its helpers —
passes no matter what that code does:

```typescript
// ❌ Mirror assertion: the same builder computes both sides — always true
const expected = buildSearchQuery({ tag: 'urgent' });
expect(buildSearchQuery({ tag: 'urgent' })).toBe(expected);

// ✅ Hand-derived literal
expect(buildSearchQuery({ tag: 'urgent' })).toBe('tag:"urgent"');
```

**No change detectors.** If only intentional decisions can fail a test —
a constant's value, exact message wording, private structure — it fires
on redesign and sleeps through bugs. Test the behavior that depends on
the decision: not `expect(MAX_RETRIES).toBe(5)` but "a failing call is
retried 5 times and the 6th attempt never happens."

**Behavior, not text.** Asserting that a script, skill, or config
contains an exact line proves only that the source is the source. Run
scripts against controlled inputs and assert outputs, side effects, or
exit codes. Documents that instruct agents are tested by the consuming
agent's behavior (`writing-skills`); prose for humans earns no
test at all.

**Your code, not the framework.** Test the contract your code makes at
its boundaries — the route you register, the query you emit, the payload
you produce. Upstream mechanics are their maintainers' tests to write
(the classic: asserting your router invokes a registered handler — that
is the framework's test, not yours). When upstream behavior genuinely
surprised you, write one narrow characterization test naming the
assumption. The same boundary applies inside your code: constructors,
getters, constants, and trivial forwarding earn tests only when they
validate, normalize, default, derive, enforce, or cause side effects —
otherwise assert the first consumer-visible result that depends on them.

### Gate Function

```
BEFORE writing the test body:
  Name the production change that would make this test fail.

  Cannot name one            → redesign around an observable behavior
  "The source text changed"  → run the artifact and assert its effects
  Only intentional decisions → change detector; test the behavior
                               that depends on the decision

  Confirm the expected value is derived without the code under test.
  IF it reuses the code's logic or helpers:
    Replace it with a literal or hand-checked fixture
```

## Principle 2: Exercise the Real Thing

**The mock earns no assertions.** A mock assertion passes when the mock
is present and fails when it is absent — it says nothing about the
component. Assert the real component's behavior; if the mock is what you
are checking, unmock it or delete the assertion.

```typescript
// ✅ Real behavior
expect(screen.getByRole('navigation')).toBeInTheDocument();

// ❌ Mock existence
expect(screen.getByTestId('sidebar-mock')).toBeInTheDocument();
```

**Mock at the right level.** Learn every side effect of the real method
before replacing it; mock the slow or external operation and keep what
the test depends on real. When unsure, run the test against the real
implementation first and observe what actually needs to happen.

```typescript
// ❌ The mock swallows the config write that duplicate detection reads
vi.mock('ToolCatalog', () => ({
  discoverAndCacheTools: vi.fn().mockResolvedValue(undefined)
}));

// ✅ Mock only the slow server startup; the config write stays real
vi.mock('MCPServerManager');
```

**Make doubles specific.** When arguments, call counts, or ordering are
part of the contract, assert them — a fake that accepts anything verifies
nothing. Give each branch (success, error, malformed) its own fixture or
spy, so the wrong branch cannot satisfy the expectation.

**Mirror real data completely.** Mock the complete structure as it exists
in reality — all documented fields — not just the ones your test reads.
Partial mocks fail silently when downstream code reads an omitted field:
the test passes while integration breaks.

**Production classes carry production methods only.** Cleanup that only
tests need lives in test utilities, never as a `destroy()` on the
production class. Ask: is this method called only from tests? Does this
class own this resource's lifecycle? Wrong answers → test utility.

**Prefer real components over complex mocks.** When mock setup outgrows
the test logic, mocks miss methods the real components have, or tests
break when the mock changes, switch to an integration test with real
components.

### Gate Function

```
BEFORE adding a mock or test helper:
  List the real method's side effects; keep the ones the test
  depends on real — mock the slow/external level below them.

  Mock responses mirror the complete real structure.

  A method only tests call lives in test utilities, not production.

  About to assert on the mock itself?
    Unmock it or delete the assertion.
```

## Tests Ship With the Implementation

The TDD cycle — failing test, minimal implementation, refactor — is what
"complete" means. Ship the tests the behavior needs and only those:
trivial code and human prose earn none, and a test written to satisfy
process costs maintenance forever.

## The Mutation Check

Before finishing, mentally mutate the production code; at least one test
should fail for each realistic mutation:

- Wrong constant or argument
- Wrong branch handler
- Missing state change or side effect
- Empty or default return
- Missing validation for zero, empty, nil, unauthorized, or malformed input

A mutation nothing catches marks the behavior as unprotected — or the
test as tautological.

## Quick Reference

| When you... | Do |
|-------------|-----|
| Write any test | Name the break it catches — a bug, not a decision |
| Build an expected value | Derive it by hand; never with the code under test |
| Test a script or document | Run it / pressure-test its consumer; never grep its text |
| Reach for a dependency test | Test your boundary contract, not their documented mechanics |
| Want to assert on a mocked element | Test the real component, or unmock it |
| Are about to mock a method | Learn its side effects; mock the slow/external level |
| Build a mock response | Mirror the real structure completely |
| Need cleanup only tests use | Put it in test utilities |
| Watch mock setup balloon | Switch to an integration test with real components |
| Finish a test file | Run the mutation check |

## Warning Signs

- Setup and assertion share the same object, guaranteeing equality
- The test can fail only through a panic, crash, or missing selector
- The test fails on every intentional change, never on accidental breakage
- Expected values are hidden behind loops, builders, or helpers
- The test greps source text, or asserts a removed symbol stays removed
- The test would still matter if only the framework remained
- The test exists for coverage, checking no side effect or outcome
- An assertion checks a `*-mock` test ID, or fails if you remove the mock
- A method is called only from test files
- Mock setup is more than half the test, or you can't explain why the mock is needed
- Mocking "just to be safe"

## Test Dimensions Taxonomy

Every project selects from this taxonomy based on what the design
reveals. Not every dimension applies to every project — trivial code
and forwarding functions earn no tests (see §Tests Ship With the
Implementation).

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
failing tests) is a bug-fix protocol, not a coverage dimension. TDD's
existing bug-fix workflow handles this: "Write a failing test that
reproduces the bug."

## Tests as Documentation

Tests serve two audiences: the CI system (pass/fail) and the developer
reading them to understand the system. These principles serve the
second audience. They apply universally to all projects.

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
domain being tested.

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

## Coverage Strategy

Methodology for designing a test suite — applied during plan creation
(writing-plans) or at implementation time (TDD pre-implementation
enumeration).

### Identify Input Dimensions

From the spec or component interface, list every independent input:
parameters, configuration values, environment state, ordering of
operations. Each input is a dimension in the test space.

### Enumerate Boundary Values

For each dimension, identify the boundary values: minimum, maximum,
zero, empty, one, typical, and just-outside-valid. These are the first
test cases.

### Consider the Cross-Product

Not every combination matters. Focus on:
- **Interactions** — where the value of one input changes the behavior
  of another
- **Failure combinations** — where two valid inputs together produce
  invalid state
- **State-dependent behavior** — where the same input behaves
  differently depending on system state

Use `@pytest.mark.parametrize` (Python), `@ParameterizedTest` (Java),
or `describe.each` (TypeScript) for systematic coverage.

### Map State Transitions

If the component has a lifecycle or state machine:
1. List all valid states
2. List all valid transitions
3. Test each valid transition
4. Test each invalid transition (from each state, attempt each
   disallowed transition)
5. Test the happy-path sequence end-to-end

### Identify E2E Scenarios

From user journeys in the spec:
1. List the happy path (the tutorial test)
2. List failure variants (what happens when step N fails?)
3. List concurrent scenarios (two users, interleaved operations)

### Property-Based Testing

When the input space is large or combinatorial, use property-based
testing instead of exhaustive enumeration:
- Define the invariant (what must always be true)
- Define the input generator (what inputs to try)
- Let the framework find counterexamples

Use `hypothesis` (Python), `jqwik` (Java), or `fast-check`
(TypeScript).

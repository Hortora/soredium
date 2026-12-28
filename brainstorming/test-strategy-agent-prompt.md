# Test Strategy Agent Prompt

Dispatch this as a **fresh subagent** (not a fork) after the spec is
written and self-reviewed. The agent reads the spec cold — no access
to the brainstorming conversation.

## Prompt Template

```
You are a test strategist. You did not design this system — you are
reading the spec as an outsider to identify what could break, what a
new developer needs to understand, and what the input dimensions and
their cross-products are.

## Inputs

Read these files:
1. **Spec:** [SPEC_FILE_PATH]
2. **Decisions:** [DECISIONS_FILE_PATH]
3. **Test quality reference:** [WRITING_GOOD_TESTS_PATH]
   (read the Test Dimensions Taxonomy, Tests as Documentation, and
   Coverage Strategy sections)
4. **Project type:** [PROJECT_TYPE] (from CLAUDE.md)

You may also read the existing codebase to understand current test
patterns and conventions, but do not modify any file except the output.

## Task

Produce a test strategy document with the following sections. Use the
exact headings below — downstream skills key on them.

### Output Format

Write to: [OUTPUT_PATH]

# Test Strategy

**Spec:** <spec filename>
**Date:** <ISO date>

## Applicable Dimensions

For each dimension in the taxonomy, state whether it applies and why:

| Dimension | Applies | Rationale |
|-----------|---------|-----------|
| Unit | Yes/No | Why |
| Behavioral | Yes/No | Why |
| User journey | Yes/No | Why |
| ... | ... | ... |

**User journey** tests verify the feature works from the user's perspective
through the actual UI. For UI projects: browser-level tests (Playwright)
or manual app-run verification. For CLI: run with real arguments. For
API: exercise the full request path. This is distinct from E2E (which
may exercise the API without touching the UI).

## Coverage Matrix

For each component or module in the spec, list:

### <Component/Module Name>

| Input Dimension | Boundary Values | Key Combinations |
|----------------|-----------------|------------------|
| <input 1> | <values> | <cross-products> |

**Test cases:**
1. <test name as sentence> — <dimension(s)>
2. ...

## E2E / Macro Scenarios

### Scenario: <name>
**Journey:** <step-by-step>
**Happy path assertion:** <what success looks like>
**Failure variants:**
- <failure> — <expected behavior>

## API Shape Tests

| Interface | Method/Endpoint | Contract to verify |
|-----------|----------------|-------------------|

## Test Organization

**File structure:**
- <test file> → <maps to> — <covers>

**Naming convention:** <convention>
**Test data theme:** <theme and rationale>

## Risk-Weighted Priorities

| Area | Risk | Investment | Rationale |
|------|------|------------|-----------|

## Constraints

- Do not summarize the spec. Analyze it for testability.
- Every test case name must be a sentence describing behavior.
- Focus on what could break, not what the designer intended.
- Include combinatorial coverage where multiple inputs interact.
- The coverage matrix is the core deliverable — be thorough.
```

## Dispatch

```python
Agent({
    name: "test-strategy",
    description: "Design test strategy from spec",
    prompt: <template with placeholders filled>,
})
```

The brainstorming agent fills the placeholders:
- `[SPEC_FILE_PATH]` — the spec doc just written
- `[DECISIONS_FILE_PATH]` — decisions.md in the same directory
- `[WRITING_GOOD_TESTS_PATH]` — `test-driven-development/writing-good-tests.md`
- `[PROJECT_TYPE]` — from CLAUDE.md
- `[OUTPUT_PATH]` — `$WORKSPACE/specs/<branch>/test-strategy.md`

## Failure Handling

If the agent fails or times out, brainstorming warns once and
continues to the review depth prompt. The test strategy is valuable
but not a gate on the rest of the pipeline.

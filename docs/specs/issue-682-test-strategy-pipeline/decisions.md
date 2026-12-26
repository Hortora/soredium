# Decisions — Test Strategy Pipeline (#682)

## D1: Scope

**Choice:** Universal — tests-as-documentation applies to ALL projects
**Alternatives:**
- Opt-in per project — projects declare `tests-as-docs: true` in CLAUDE.md. Would reduce noise for quick scripts but fragments the experience.
**Rationale:** Future-you is also an end user of test suites. Every project benefits from readable, well-organized tests.
**Trade-offs:** Some very small projects may get more test infrastructure than they need. YAGNI can override in specific cases.
**Sources:** User feedback on test quality across casehub, hortora, mvel
**Exploration:** quick
**Status:** captured

## D2: Test strategy producer

**Choice:** Separate agent from spec author
**Alternatives:**
- Same agent designs spec and tests — simpler pipeline, one fewer agent. Would test what it built rather than what could break.
- Fold into design-review — adversarial reviewer also produces test strategy. Conflates two concerns requiring different thinking modes.
**Rationale:** The agent that designed the system will unconsciously test what it built rather than what could break. Separation keeps the test strategy adversarial.
**Trade-offs:** Additional agent invocation per brainstorming session. Cost is small relative to the quality improvement.
**Sources:** User observation: "this needs to be produced separate from the main agent doing the spec"
**Exploration:** quick
**Status:** captured

## D3: Pipeline position

**Choice:** After spec, within brainstorming phase (between self-review and user review)
**Alternatives:**
- Fold into design-review — adversarial reviewer reads spec, could also produce test strategy. Conflates design quality and test design concerns.
- First step of writing-plans — keeps brainstorming cleaner. But test strategy might reveal design gaps too late to loop back.
**Rationale:** Test strategy is a design artifact that feeds writing-plans. If it surfaces design gaps, the loop-back to brainstorming is natural. Same pattern as design-review (separate agent reading the spec).
**Trade-offs:** Slightly longer brainstorming phase. Worth it — catching design gaps before planning is cheaper than during implementation.
**Sources:** Existing pattern: `spec-document-reviewer-prompt.md` (fresh agent reads spec)
**Exploration:** quick
**Status:** captured

## D4: Reference material location

**Choice:** Expand `writing-good-tests.md` + hooks in other skills
**Alternatives:**
- New `test-design` skill — dedicated skill invoked by brainstorming and writing-plans. Reference material without a workflow feels wrong as a skill.
- Inline expansion in each skill — full testing context in every SKILL.md. Duplication across 4 skills, guaranteed drift.
**Rationale:** One source of truth, no new skill, no duplication. `writing-good-tests.md` already exists as a TDD supporting file. The taxonomy and documentation principles are natural extensions.
**Trade-offs:** Brainstorming and writing-plans reference a file owned by TDD. Acceptable — it's a reference doc, not a process.
**Sources:** `test-driven-development/writing-good-tests.md` (existing pattern)
**Exploration:** quick
**Status:** captured

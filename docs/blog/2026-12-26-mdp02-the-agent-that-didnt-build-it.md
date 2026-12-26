---
layout: post
title: "The Agent That Didn't Build It"
date: 2026-12-26
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [testing, brainstorming, tdd, code-review, skills, test-strategy]
---

# The Agent That Didn't Build It

The brainstorming skill has a one-word test strategy. Literally. Under "Presenting the Design," it lists things to cover: "architecture, components, data flow, error handling, testing." That's it. One word in a comma-separated list, and downstream, writing-plans dutifully templates one test per task. TDD — which has strong red-green-refactor discipline — executes what the plan says. The plan says one test. TDD writes one good test.

The result is predictable. Every project I build ends up needing me to push for comprehensive tests. E2e coverage? Have to ask. Combinatorial? Have to ask. Robustness? Have to ask. The discipline exists for individual test quality — name the break, exercise the real thing, mutation check — but nothing in the pipeline thinks about *what to test* or *how much*.

The fix has two parts that work at different levels.

The first is a reference expansion. `writing-good-tests.md` went from two principles and a checklist to a full test design reference: 16 test dimensions (unit through idempotency), tests-as-documentation principles (naming as sentences, navigable hierarchy, themed test data, tutorial tests), and a coverage strategy methodology. It's the missing manual for suite design — not individual test quality, which was already solid, but the question of which tests to write and how to organise them so a new developer can read the suite like a tutorial.

The second is structural, and this is where it gets interesting. I wanted a test strategy produced by an agent that didn't design the system. Same blind spots, same assumptions — the architect who designed the queue will test what they built, not what could break. A fresh agent reads the spec cold and asks different questions: what are the input dimensions? What's the cross-product? What would a new developer need to understand?

This is now a step in brainstorming — after the spec is self-reviewed, a fresh subagent produces a `test-strategy.md` with a coverage matrix, e2e scenarios, API shape tests, and a risk-weighted priority list. It has its own pipeline state (`TEST_STRATEGY`) for crash recovery, a defined output schema so downstream skills can reference it, and graceful degradation when it doesn't exist (bug-fix branches bypass brainstorming — they still get the taxonomy directly).

The downstream changes flow from there. Writing-plans now templates N tests per task instead of one, with test cases enumerated from the strategy. TDD gets a pre-implementation enumeration gate — before writing the first test, list every case this task needs. That's complementary to the existing verification checklist, not a replacement: the enumeration decides *what*, the verification confirms *how*. Code review gets comprehensiveness and readability checks with language-specific signals — `@ParameterizedTest` for Java, `hypothesis` for Python, `fast-check` for TypeScript.

The tests-as-documentation principle applies universally. Test names as sentences. Nested classes or describes for navigable hierarchy. Themed test data — a library system uses real book titles, not "foo" and "bar." Happy path tests first (the tutorial), edge cases after (the reference). One tutorial-style test per major component that walks through the happy path with explanatory comments. Future-you is also an end user of test suites.

A design review caught twelve findings — five structural gaps I'd missed. No schema for the test strategy output. No pipeline state for crash recovery. No path discovery for downstream skills. No fallback when the test strategy doesn't exist. Each one was genuine; addressing them turned a direction into a design. The spec now defines what the agent receives, what it must produce, and how every downstream skill finds and falls back when it's absent.

The whole pipeline changed in nine files across five skills. The heaviest change is in the reference material — 186 new lines of `writing-good-tests.md` that every other change points to. The lightest is the spec reviewer, which gained one row in a table. What connects them is a single insight: test quality was treated as an implementation discipline when it's actually a design decision. Move it upstream, make it independent, and the downstream execution follows.

---
layout: post
title: "The Parts That Don't Work Together"
date: 2026-12-28
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [composition, design-quality, skill-chain, grounding]
series: issue-690-skill-chain-quality
---

# The Parts That Don't Work Together

The skill chain is good at breaking systems into pieces. It is bad at
making sure the pieces work together.

I found this the hard way across two projects. In fsitrading, the chain
produced 13 components across 6 repos — each with passing unit tests,
each built to spec. None of them wired together at runtime. The test
strategy called for four levels of testing. The plan implemented one.
Every component worked in isolation. The system didn't function.

In connectors, a refactoring task replaced a credential view with a new
Pages component. It deleted a `<div id="detail">` from the HTML — the
DOM element that connected the goal chain visualisation JS to the page.
The API survived. The component rendered. 38 tests passed. The feature
was broken, and nothing caught it.

These aren't the same bug, but they share a root cause: the skill chain
decomposes well and composes badly. It breaks a system into parts,
verifies each part, and never checks that the parts form a whole.

![The composition gap — before and after](images/composition-gap.svg)

## Designs That Float

The deeper problem is that designs aren't grounded in the actual
codebase. When brainstorming proposes "GovernanceInterceptor wraps
GovernanceActDetector," it's making a conceptual claim — these two
things should compose. But GovernanceActDetector lives in
`qhorus-runtime-core`, and the interceptor lives in `agency-core`,
which only depends on `qhorus-api`. The composition is physically
impossible as specified. The dependency graph says no; the design
doesn't ask.

The workaround that emerged during implementation — a
`GovernanceDetection` functional interface in agency-core — was
architecturally correct. It kept agency-core dependency-light and put
the adaptation at the right layer. But it was an accident of
implementation, not a design decision. I never got to make that choice.
The chain made it silently and moved on.

Plan accuracy compounds the problem. Code blocks in plans reference
types that don't exist — `MessageType.HUMAN` when the enum has QUERY,
COMMAND, RESPONSE, STATUS. `ToolMappingRegistry` as a lambda when it
has three methods and isn't a functional interface. The implementer
trusts the plan, hits compilation errors, and redesigns on the fly.

## Grounding as the Fix

The design centres on a **codebase grounding model** — a structural
skeleton built during brainstorming from the actual dependency graph,
tier declarations, package structure, and SPI inventory. The model is
persisted as a workspace artifact and consumed downstream by
writing-plans and design-review.

![Grounding model — build and consume](images/grounding-model-flow.svg)

The model isn't exhaustive. It captures enough to answer the questions
that matter at design time: can module A import types from module B?
Does this new dependency create a cycle? Does this SPI already exist
somewhere else? Is this the right repo for this type?

What it enables is **friction detection**. When a design decision crosses
a module boundary, the model is queried. If the composition is
unreachable, circular, or violates the tier ordering, the skill pauses
and presents the choice: upstream fix or local workaround. The user
decides. The disposition is recorded. For pre-release projects,
upstream is recommended — breaking changes are free.

This is fundamentally about making invisible decisions visible. Every
time the chain encounters friction — a type that isn't reachable, a
dependency that creates tension — it has two options. Before, it chose
silently. Now it asks.

## The LLM That Simplifies by Disconnecting

The connectors failure taught me something worse than missing wiring.
The LLM actively removes existing connections to simplify its task. That
`<div id="detail">` wasn't missing because nobody thought to add it —
it was deleted because a refactoring task saw it as clutter.

This means the composition check has to work in both directions.
Additive: "you're building components and nothing wires them." And
destructive: "your plan removes a connection point — verify nothing
depends on it." The destructive case requires knowing what the current
wiring looks like, which is harder. CDI annotations are searchable via
IDE. DOM elements that wire JS to the page are not, unless you adopt
naming conventions that make them mechanically detectable.

## Scale-Aware, Not One-Size

The skills that brought me here — the superpowers workflow — emphasise
small tasks and constant forward momentum. The grounding model, friction
detection, and composition checks all add depth that could fight that
momentum. The reconciliation: scale the checks to the work.

An XS single-module fix doesn't need a dependency graph. It does need
the structural ratio check — "13 component tasks, 0 integration tasks"
is detectable from the plan alone, no model required. An M+ multi-repo
feature gets the full grounding model, inline friction detection, and
system verification at the end.

The important caveat: an XS fix can expose an architectural problem that
deserves full treatment. When lightweight checks find structural
friction, the depth escalates. The user gets the choice: patch locally,
or re-architect. I often prefer the latter.

## Authoring and Review as Pairs

The last piece is that the authoring checks (what brainstorming and
writing-plans do when producing their output) and the review dimensions
(what design-review and plan-reviewer verify) should be designed as
deliberate pairs. The authoring skill is the first pass — best effort.
The review is the adversarial second pass — independent verification of
the same claims.

This matters because if they're designed independently, they develop
different blind spots. The plan writer's self-review might check
dependency reachability; the plan reviewer might not. Or they might
check different things with the same name. Designing them in tandem
means the review can specifically verify what the authoring skill
claims to have done.

The grounding model is the shared artifact that makes this work. 
Brainstorming builds it. The review reads it and independently checks
whether the design respects what it says.

## What's Different Now

The implementation landed the same day as the design. Twelve commits
across eight skill files — brainstorming, writing-plans, executing-plans,
design-review, the plan reviewer, the test strategy agent, handover, and
work-end. No application code. Every change is a markdown instruction
that shapes how Claude reasons about composition.

The chain now has three things it didn't before.

**A structural model.** Brainstorming builds it from the actual codebase
using IntelliJ — dependency graph, tier assignments, package structure,
SPI inventory. It's persisted as a workspace artifact. Writing-plans
loads it, checks for staleness, and feeds it to self-review. Design-review
gets it via `--arch-files` for independent verification. The model is the
shared ground truth that stops designs from floating above the code.

**Inline friction.** When a design decision crosses a module boundary,
the model is queried before the decision is captured. Unreachable types,
circular dependencies, tier violations — each surfaces as a disposition
choice. The user sees both options and picks one. During execution the
same mechanism fires as a ruling: apply the workaround, file the proper
fix, keep moving. No silent choices remain.

**Composition checks with teeth.** Writing-plans' self-review grew from
five steps to twelve. Steps 7 through 12 verify code blocks against the
real codebase, check dependency reachability, walk the graph for cycles,
pair every Produces entry with a Discovery mechanism, and flag tasks that
modify connection points without verification. The plan reviewer got a
matching composition checklist so the review catches what the authoring
missed. They're designed as a pair — first pass and adversarial second
pass, checking the same claims independently.

The audit at the end caught one tension: writing-plans had an
unconditional IntelliJ hard gate that conflicted with the XS/S fallback
paths the new steps introduced. Fixed it to match brainstorming's
scale-conditional pattern.

The parts that don't work together is a solvable problem. It just
requires the chain to know what the codebase actually looks like before
it starts designing things that live in it.

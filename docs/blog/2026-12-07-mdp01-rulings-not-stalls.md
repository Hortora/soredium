---
layout: post
title: "Rulings, Not Stalls"
date: 2026-12-07
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [skills, upstream-sync, execution, tdd]
---

# Rulings, Not Stalls

We forked obra/superpowers at v6.1.1 back in July. Five months and 59 upstream commits later, the fork had drifted far enough that stale `superpowers:` prefixed references were scattered across active skills, and seven releases of genuine improvements were sitting unincorporated.

The cleanup was straightforward — rename `superpowers:brainstorming` to `brainstorming` everywhere it appeared, strip `docs/superpowers/` paths, remove the step that offered to install superpowers as a third-party plugin (it's first-party now). A sweep turned up four additional references the issue hadn't catalogued, including a whole naming category in the validation script that still recognised `superpowers:` as a valid namespace.

The upstream changes were more interesting. The biggest philosophical shift is what I'm calling the "Rulings, not stalls" protocol, which both execution skills — SDD and EP — now carry. The old model stopped execution at every ambiguity and asked the human. The new model says: decide with the spec as binding authority, record `Ruling: <what you decided and why; cost if wrong>` in the ledger, and continue. Only four things actually stop execution — irreversible actions, security-sensitive access, side effects outside the working tree, and plans too broken to interpret. Everything else gets a ruling.

The ledger is the accountability mechanism. Every ruling lands there, and the final message collects them all under "Rulings I made" with what it costs if wrong. The human reads that list and reworks whatever the agent got wrong. It's a better model than constant interruption because it preserves execution momentum while still surfacing every judgment call. The alternative — stopping eight times during a ten-task plan — fragments the agent's context and wastes the human's attention on decisions that usually have an obvious answer.

TDD got a rewrite I particularly like. The old `testing-anti-patterns.md` was a catalogue of six anti-patterns with gate functions — useful but diffuse. Upstream replaced it with `writing-good-tests.md` built around two principles: "Name the Break" and "Exercise the Real Thing." Before writing a test body, name the production change that should make it fail. If you can't name one, the test is testing the wrong thing. If only intentional decisions can fail it — a constant's value, exact message wording — it's a change detector that fires on redesign and sleeps through bugs. The second principle is simpler: assert real behaviour, not mock existence. A mock assertion passes when the mock is present and fails when absent — it says nothing about the component.

We adapted all of it rather than copying verbatim. The `superpowers:` prefixes became bare names. `finishing-a-development-branch` references became `work-end`. The TDD guide got a type-safe-first-pass note — in typed languages, the compiler is the first test, and `ide_diagnostics` catches type errors before you run anything. SDD's seven new reference files (fix-loop, final-review, resuming, preflight, batching, handling-reports, cannot-verify) extract heavy protocol content that was bloating the main SKILL.md. EP got `task-start` and `task-done` scripts that share SDD's workspace and ledger infrastructure, so both execution paths track progress the same way.

The fix-loop breaker deserves a mention. Five rounds max per task. Rounds 1–3 resume the original implementer; rounds 4–5 escalate to a fresh implementer on a more capable model. A loop that survives three resumes usually means the implementer can't see its own problem — fresh eyes and a capability bump in one move. After round 5, the controller adjudicates: park with a ruling, or rule on load-bearing findings. No silent discards.

The brainstorming selective merge turned out differently than expected. Upstream rebuilt theirs from scratch at 160 lines; ours had grown to 591 with garden integration, decision capture, pipeline state, and review gates. The natural assumption was that upstream's cleaner structure would teach us something about organisation. It didn't. What it taught us was about *gating*.

Upstream v7.0.0 introduced three patterns we were missing: a "What Do You Actually Know?" triage that lets trivial tasks exit immediately, a "Look Before You Ask" principle that prevents asking questions the codebase already answers, and a "Size the Work" categorisation that scales the process — a quick task gets the request itself as its design artifact, a small change gets a few sentences in chat, and only a full project triggers the spec document and planning pipeline. These gates sit at the top of the skill, before any of our heavyweight machinery engages. A config tweak no longer runs through ten checklist steps, pipeline state tracking, and decision review gates.

Writing-plans got a proportion check in the self-review: compare the plan's weight to the issue's scale estimate. An XS issue with ten tasks across four batches is over-engineered; an L issue with two tasks is under-specified. It catches scope creep and scale miscalibration before the plan reaches an executor. The spec field in the plan header links back to the design spec, so the executor can trace decisions to their source without searching.

![Upstream sync: what was adopted vs preserved](images/2026-12-07-upstream-sync-adoption.svg)

The pattern across the whole sync is consistent: upstream optimises for breadth — their skills work across any project type, any editor, any workflow. We optimise for depth — typed languages, IntelliJ-first editing, garden integration, structured lifecycle. The sync adopted upstream's process gates and execution protocols while preserving our integrations. Nothing was copied verbatim; everything was adapted.

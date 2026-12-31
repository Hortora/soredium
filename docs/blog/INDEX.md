# Blog Index

| File | Date | Title |
|------|------|-------|
| [2026-11-27-mdp01-workspace-leaves-the-branch.md](2026-11-27-mdp01-workspace-leaves-the-branch.md) | 2026-11-27 | Workspace state decoupled from code branching via orphan notes branch — first migration on permanent clones |
| [2026-11-30-mdp14-half-a-rename.md](2026-11-30-mdp14-half-a-rename.md) | 2026-11-30 | Reverting the incomplete .plan → .queue rename after two failures exposed the dual-name confusion |
| [2026-12-01-mdp01-the-long-tail-of-a-parser-swap.md](2026-12-01-mdp01-the-long-tail-of-a-parser-swap.md) | 2026-12-01 | Three categories of breakage surfaced when migrating tests from the old Queue types to PlanTree after the parser unification |
| [2026-12-05-mdp01-then-mechanical.md](2026-12-05-mdp01-then-mechanical.md) | 2026-12-05 | Making THEN= auto-execute mechanically instead of relying on LLM compliance |
| [2026-12-05-mdp02-one-step-three-responsibilities.md](2026-12-05-mdp02-one-step-three-responsibilities.md) | 2026-12-05 | Extracting duplicate check from scaffold step to fix entangled failure modes |
| [2026-12-06-mdp01-the-repo-that-stayed-behind.md](2026-12-06-mdp01-the-repo-that-stayed-behind.md) | 2026-12-06 | checkout_all only moved repos with commits — workspace on the branch with zero ahead was silently skipped |
| [2026-12-06-mdp02-the-ceremony-that-kept-failing.md](2026-12-06-mdp02-the-ceremony-that-kept-failing.md) | 2026-12-06 | auto_squash handles trivial branches mechanically; squash_review becomes a judgment step; scaffold guard prevents queue data loss |
| [2026-12-06-mdp03-eighty-eight-fixes-one-problem.md](2026-12-06-mdp03-eighty-eight-fixes-one-problem.md) | 2026-12-06 | Root-to-tip audit of the work lifecycle found 14 findings across the scattered-state problem; fixed with mutation validation, routing guards, and ceremony transaction fixes |
| [2026-12-07-mdp01-rulings-not-stalls.md](2026-12-07-mdp01-rulings-not-stalls.md) | 2026-12-07 | Incorporating upstream superpowers v6.2.0-v7.0.2: the rulings-not-stalls execution protocol, TDD rewrite around two principles, fix-loop breaker, and selective adaptation |
| [2026-12-25-mp01-plan-is-not-code.md](2026-12-25-mp01-plan-is-not-code.md) | 2026-12-25 | Root cause and three-layer fix for .plan rebase conflicts during landing |
| [2026-12-26-mdp01-the-gap-between-done-and-closed.md](2026-12-26-mdp01-the-gap-between-done-and-closed.md) | 2026-12-26 | GitHub issues stayed open after mark-done; fixed by closing at done-time, not only at work end |
| [2026-12-26-mdp02-the-agent-that-didnt-build-it.md](2026-12-26-mdp02-the-agent-that-didnt-build-it.md) | 2026-12-26 | Test strategy as a design decision — fresh agent, full taxonomy, documentation-quality tests across the pipeline |
| [2026-12-28-mdp01-the-decision-that-wasnt.md](2026-12-28-mdp01-the-decision-that-wasnt.md) | 2026-12-28 | Four fixes for the pipeline asking permission for things with only one valid answer — workspace alignment, routing, and stale progress |
| [2026-12-28-mp01-things-with-one-answer.md](2026-12-28-mp01-things-with-one-answer.md) | 2026-12-28 | Reconciliation pass: five decision prompts with one valid answer replaced by mechanical fixes |
| [2026-12-28-mdp02-believe-the-content-not-the-label.md](2026-12-28-mdp02-believe-the-content-not-the-label.md) | 2026-12-28 | Three close ceremony bugs shared one root cause: trusting labels instead of verifying content |
| [2026-12-28-mdp04-the-parts-that-dont-work-together.md](2026-12-28-mdp04-the-parts-that-dont-work-together.md) | 2026-12-28 | Design session: closing the decomposition-composition gap in the skill chain with codebase grounding, friction detection, and structural composition checks |
| [2026-12-29-mdp01-the-number-that-wins.md](2026-12-29-mdp01-the-number-that-wins.md) | 2026-12-29 | Concrete numbers beat abstract principles — adds depth assessment to diary form to calibrate entry length and diagram count to session richness |
| [2026-12-29-mdp02-the-plan-that-shouldnt-be-there.md](2026-12-29-mdp02-the-plan-that-shouldnt-be-there.md) | 2026-12-29 | Defense-in-depth fix for .plan files being committed to project repos — three layers, adversarial verification, circuit breaker for done item accumulation |
| [2026-12-30-mdp02-the-pointer-that-vanishes.md](2026-12-30-mdp02-the-pointer-that-vanishes.md) | 2026-12-30 | Pause/resume loses the active queue slug pointer — timing of the read matters more than the logic |
| [2026-12-31-co02-testing-the-queue-slug-invariant.md](2026-12-31-co02-testing-the-queue-slug-invariant.md) | 2026-12-31 | Integration tests for queue slug resolution — why the branch-switching invariant needs real git repos |
| [2026-12-31-mdp01-the-command-that-didnt-exist.md](2026-12-31-mdp01-the-command-that-didnt-exist.md) | 2026-12-31 | Implementing work skip/defer/defer --remove: the guard that surfaces alternatives when work done is called on an empty branch |
| [2026-12-31-MP01-stop-fixing-things-silently.md](2026-12-31-MP01-stop-fixing-things-silently.md) | 2026-12-31 | Replacing silent reconciliation with hard-stop assertions — fail loudly in the right session |
| [2026-12-31-mdp02-the-stamp-the-llm-cant-forge.md](2026-12-31-mdp02-the-stamp-the-llm-cant-forge.md) | 2026-12-31 | PreToolUse hook blocks manual stamp commits — enforcement moved from instructions to code |
| [2026-12-31-MP02-two-silent-failures.md](2026-12-31-MP02-two-silent-failures.md) | 2026-12-31 | Two lifecycle bugs that reported success while doing the wrong thing — ctx.py repo name resolution and work resume pipeline |

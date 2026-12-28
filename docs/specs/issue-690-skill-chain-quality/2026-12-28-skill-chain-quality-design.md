# Skill Chain Quality — Closing the Decomposition-Composition Gap

**Epic:** Hortora/soredium#690
**Child issues:** #689, #691, #692, #693, #694, #695, #696, #697, #698, #699

## Problem

The brainstorming -> writing-plans -> executing-plans skill chain is strong
at decomposition but systematically blind to composition. It breaks systems
into well-tested parts that don't work together.

Two concrete failure patterns:

**Additive gap (fsitrading #82):** 13 components built across 6 repos, all
unit-tested, none wired together at runtime. The plan passed self-review
with unit tests for every component but zero integration or E2E tasks. The
test strategy called for 4 levels; the plan implemented 1.

**Destructive gap (connectors #467):** A refactoring task replaced a
credential view component and deleted the `<div id="detail">` DOM element
that connected the goal chain visualisation JS to the page. 38 tests passed.
The feature was broken. The LLM actively removed the connection point to
"simplify" the task.

Root causes:
1. Designs float above the codebase — decisions compose types that can't
   see each other at compile time
2. Plans contain fabricated type signatures — code blocks reference types,
   constructors, and enum constants that don't exist
3. The skill chain makes invisible design choices — upstream-vs-local
   decisions happen silently, without user awareness
4. Reviews don't ask composition-specific questions — a plan that "looks
   complete" passes review even with zero integration tasks
5. Discovered work vanishes — findings mentioned in conversation are lost
   when the session ends
6. The skills themselves have internal tensions — forward-momentum
   philosophy conflicts with verification depth

## Design Overview

A **codebase grounding model** built during brainstorming becomes the shared
foundation for the entire skill chain. The model captures the structural
skeleton of the codebase: dependency graph, tier/layer assignments, package
structure, and existing SPI inventory. Downstream skills (writing-plans,
design-review, plan-reviewer) consume this model rather than each building
their own picture.

**Friction detection** fires inline during brainstorming whenever a design
decision crosses module or repo boundaries. The user sees both the upstream
fix and the local workaround, with a stage-aware recommendation. No
invisible design choices.

**Composition awareness** is structural — the plan writer's self-review
detects "N component tasks, 0 integration tasks" as a plan defect. Every
plan includes wiring tasks, level-aware test coverage, and a system
verification task appropriate to the project type.

**Accuracy verification** grounds every code block against the real
codebase via IDE. Types, constructors, enum constants, and functional
interface assumptions are verified before the plan is committed.

**Knowledge retention** ensures every finding exits the session as a tracked
item — GitHub issues for work, garden entries for knowledge. "Mentioned in
conversation" is not an acceptable disposition.

## Decisions

13 decisions captured in `specs/issue-690-skill-chain-quality/decisions.md`.
Key choices:

| # | Decision | Choice |
|---|----------|--------|
| D1 | Scope | Full set — all 9 issues as one coherent body |
| D2 | Grounding requirement | Always required — IntelliJ is a hard gate |
| D3 | Architecture | Shared grounding phase — model feeds downstream |
| D4 | Friction UX | Inline interrupts — friction surfaces as found |
| D5 | Knowledge tracking | Issue-first — GitHub issues by default |
| D6 | Overall approach | Grounding-centric redesign |
| D7 | Model scope | Structural skeleton |
| D8 | Model breadth | Active repos + immediate neighbours |
| D9 | Verification type | Project-type driven |
| D10 | Composition awareness | Structural detection during planning |
| D11 | Destructive composition | Detect removed wiring via targeted queries |
| D12 | Scale-aware gating | Scale to work size, with escalation |
| D13 | Authoring-review pairing | Deliberate complementary pairs |

## 1. Codebase Grounding Model

### When it runs

New phase in brainstorming, between context-gathering and clarifying
questions. Gate: IntelliJ MCP must be available. If unavailable,
brainstorming stops — the model is not optional.

### What it captures

The model is a **structural skeleton** — enough to validate designs but
not so exhaustive it takes 30 minutes to build. Contents:

**Module/repo dependency graph.** Directed edges between modules within
repos and between repos. Source: `pom.xml` `<dependency>` sections,
`package.json` dependencies, `go.mod` requires. For multi-build-system
projects (Java + TypeScript in one repo), both graphs are captured and
presented separately.

**Tier/layer assignments.** If the project or platform declares
architectural tiers (e.g., Foundation -> Orchestration -> Integration ->
Application), the model records each repo/module's tier. Source: CLAUDE.md
declarations, SOURCES.md references, or explicit user input during
brainstorming. If no tier structure exists, this section is empty — the
model still provides dependency and reachability data.

**Top-level package structure.** For each module in scope, the top-level
packages and their apparent responsibility. Source: `ide_file_structure` on
the module root. This is a quick scan, not an exhaustive type inventory.

**Existing SPIs and interfaces.** Architectural connection points — the
interfaces and abstract types that define module boundaries. Identified by
package convention (`*.spi.*`, `*.api.*`, `*.contract.*`) or naming
convention (`*SPI`, `*Service`, `*Provider`, `*Registry`), NOT by LLM
judgment about what "looks like" an SPI. If a project uses explicit SPI
markers (e.g., `@SPI` annotation), those take precedence.

### Scope

The model covers:
- Repos the design directly touches (from the issue/spec scope)
- Their direct dependencies (one hop out)
- Their direct dependents (one hop out)

For a 3-repo feature in a large platform, this typically covers 8-10 repos.
Enough for reachability and circularity checks. Transitive cycles through
distant repos (A->B->C->D->A where B and C aren't direct neighbours) are
not caught — this is an acknowledged limitation.

### Format

Markdown document: `$WORKSPACE/specs/<branch>/codebase-model.md`.
Human-readable sections with structured content:

```markdown
# Codebase Model — <branch>

Built: <ISO-8601>
Scope: <list of repos/modules>

## Dependency Graph

| From | To | Scope | Source |
|------|----|-------|--------|
| agency-core | qhorus-api | compile | pom.xml |
| agency-core | qhorus | test | pom.xml |

## Tier Assignments

| Repo/Module | Tier | Source |
|-------------|------|--------|
| qhorus-api | Foundation | CLAUDE.md |
| agency-core | Integration | CLAUDE.md |

## Package Structure

### agency-core
- io.casehub.agency.interceptor — Interceptor chain SPI
- io.casehub.agency.intent — Intent resolution

### qhorus-api
- io.casehub.qhorus.api — Public API types
- io.casehub.qhorus.spi — Extension points

## SPI Inventory

| SPI | Module | Package | Discovery |
|-----|--------|---------|-----------|
| GovernanceDetection | qhorus-api | io.casehub.qhorus.spi | @SPI annotation |
| InterceptorChain | agency-core | io.casehub.agency.interceptor.spi | *.spi.* package |
```

The model is consumed by downstream skills as context (loaded into the
LLM's prompt). There is no structured query layer — "queries against the
model" means the LLM reads the model and reasons about it. The structured
format (tables, consistent sections) makes this reasoning reliable.

### Invalidation

The model is built during brainstorming and consumed during writing-plans
and reviews. If writing-plans runs in a different session:
- Check the model's `Built:` timestamp against the most recent commit in
  the repos it covers
- If commits have been made since the model was built, warn: "Codebase
  model may be stale — built on <date>, <N> commits since then. Rebuild?"
- Rebuilding is a targeted update, not a full rebuild — only the changed
  repos are re-scanned

### Scale-aware gating

| Work scope | Grounding model |
|-----------|----------------|
| XS/S, single module | Skip model building. Structural ratio check (D10) still runs. |
| M, multi-module | Build for target modules + neighbours |
| L/XL, multi-repo | Build for active repos + neighbours |

If lightweight checks on an XS/S task surface structural problems, the
skill escalates — builds the model retroactively AND re-evaluates prior
decisions against it. The escalation triggers a full grounding pass, not
just forward-looking checks.

## 2. Friction Detection and Disposition

### Triggering

Every time a design decision composes types across module or repo
boundaries, the grounding model is queried. Four checks:

**Reachability.** Can the consuming module import the consumed type? Walk
the dependency graph. If the type's module is not a compile-scope
dependency (direct or transitive) of the consuming module, that's friction.

**Circularity.** Does this new dependency edge create a cycle? Walk the
graph including both existing and proposed edges. Check at both module
level (within a repo) and repo level (across repos). A cycle at either
level is friction.

**Tier violation.** Does this dependency violate the tier ordering? A
module at tier N depending on a module at tier N+1 or higher is a
violation. Only applies when tiers are declared.

**Duplication.** Does a similar SPI or capability already exist elsewhere?
Search the model's SPI inventory for interfaces with similar names or
responsibilities. If a match is found, the user must acknowledge: reuse,
extend, or intentionally replace.

### Presentation

When friction is found, brainstorming pauses inline and presents the
disposition:

```
Design friction: `GovernanceActDetector` (qhorus-runtime-core) is not
reachable from agency-core (only qhorus-api is a dependency).

- (Recommended) Upstream fix: Add a GovernanceDetection SPI to qhorus-api.
  Additive, non-breaking. Cost: 1 file in qhorus.
- Local workaround: Create GovernanceDetection interface in agency-core.
  Creates a parallel abstraction that qhorus doesn't know about.

Stage: pre-release — upstream fix recommended.
```

### Stage-aware recommendations

| Stage | Default recommendation |
|-------|----------------------|
| pre-release | Upstream fix. Breaking changes are free. |
| released, additive change | Upstream fix. Non-breaking, low risk. |
| released, breaking change | Present trade-offs. Never silently choose local. |

The stage reads from CLAUDE.md's `**Stage:**` field. The user always sees
both options regardless of stage — stage affects the recommendation, not
the visibility.

### Recording

Each disposition is captured in `decisions.md` as a design decision with
both options and rationale. If upstream is chosen, a GitHub issue is filed
on the target repo immediately (D5: issue-first tracking).

### Friction in writing-plans

When writing-plans discovers friction during self-review (a task's
"Consumes" references an unreachable type), the same disposition mechanism
fires. If upstream fix is chosen, a prerequisite task is added to the plan.
If local workaround is chosen, the task documents why.

### Friction in executing-plans

When implementation discovers a plan deviation (type doesn't match,
dependency missing), the skill pauses and surfaces the choice. If upstream
fix is chosen, the current task pauses, the upstream fix is implemented
(or filed as an issue), and the task resumes. If local workaround is
chosen, the deviation is captured as a ruling in the ledger AND filed as
an issue for the proper fix.

## 3. Composition-Aware Planning

### Wiring tasks

For every component that needs runtime discovery (DI bean, registered
service, exported module, DOM mount point, route registration, event
listener), the plan must include:
1. A step that makes the component discoverable
2. A test that verifies discovery works

The task's **Interfaces** block specifies the discovery mechanism:

```markdown
**Interfaces:**
- Consumes: GovernanceDetection (CDI @Inject, provided by qhorus-runtime)
- Produces: GovernanceInterceptor (CDI @ApplicationScoped,
  discovered via InterceptorChain SPI)
- Discovery: Registered automatically via @ApplicationScoped;
  verified by injecting InterceptorChain and asserting
  GovernanceInterceptor is present
```

### Level-aware test coverage

Self-review step 6 is enhanced to check coverage **per test level**:

If the test strategy defines levels (unit, integration, component, E2E),
the plan must have at least one task per level. "All coverage is unit
tests" is a plan defect when the strategy calls for more.

The check compares the test strategy's level definitions against the plan's
test cases. For each level with zero tasks, it flags a gap:

```
Test coverage gap: test strategy defines integration tests
(wiring verification, service discovery) but no plan task
implements integration-level tests.
```

### Structural composition check

New self-review check: count component-creation tasks vs.
wiring/integration tasks. The ratio indicates whether the plan addresses
composition:

| Pattern | Assessment |
|---------|-----------|
| 13 component tasks, 0 integration tasks | Plan defect — composition missing |
| 10 component tasks, 3 integration tasks | Acceptable — verify integration tasks cover the critical paths |
| 5 component tasks, 5 integration/wiring tasks | Well-balanced |

The LLM can detect this pattern mechanically. It should flag the defect
before the human runs the app.

### Destructive composition check

When a plan task modifies a file that contains connection points (CDI
producers, route registrations, service registrations, DOM mount elements),
the plan must include a step that verifies the connections are preserved.

Connection-point detection uses targeted IDE queries during plan writing:
- `@Produces`, `@ApplicationScoped`, `@Path`, `@Route` — searchable via IDE
- DOM elements: limited mechanical detection. For UI projects, recommend
  naming conventions (e.g., `data-connection="workflow-view"` attribute)
  to make connection points searchable.

The self-review checks: "does any task touch a file containing connection
points without a corresponding verification step?"

### System verification task

The final batch of every plan includes a system verification task. The
verification type is determined by project type (from CLAUDE.md):

| Project type | Verification |
|-------------|-------------|
| Java/Quarkus | Boot the application, verify new components are assembled |
| TypeScript/React | Run in browser, navigate to feature, verify renders and workflow completes |
| Python CLI | Run the command with real arguments, verify output |
| Library | Consuming test that imports and exercises the public API |
| Mixed (Java + TS) | Both backend boot AND browser verification |

Detection: use CLAUDE.md `**Type:**` field. For ambiguous cases (e.g.,
`type: java` that includes Qute templates), the spec or the user declares
the verification type. Do not rely on file-extension scanning.

### Repo Responsibilities (multi-repo plans)

Plans spanning multiple repos include a header section:

```markdown
## Repo Responsibilities

| Repo | What it owns in this plan | Why here, not elsewhere |
|------|--------------------------|------------------------|
| agency-core | Interceptor chain SPI | Framework-neutral, no CDI |
| qhorus-api | Governance detection SPI | Zero-dep foundation |
| fsitrading | Trading intents, risk interceptor | Domain-specific, app layer |
```

The self-review checks: does each type live in the right repo per the
platform's tier model? Does any new type duplicate an existing capability?

## 4. Plan Accuracy Verification

### Code block verification (self-review step 7)

For every code block in the plan that references an external type (not
defined within the plan itself):

1. `ide_find_class` — verify the type exists in the codebase
2. `ide_file_structure` — verify constructor/method signatures match what
   the code block assumes
3. For enums — verify constant names exist (e.g., `MessageType.HUMAN`)
4. For interfaces — verify method count before treating as functional
   interface (e.g., `ToolMappingRegistry` has 3 methods, not 1)

The check is scoped to boundary types — types imported from outside the
plan's own code. The plan's own types are consistent by construction.

### Dependency reachability verification (self-review step 8)

For each task, verify every type in the "Consumes" block is importable
from the target module:

1. `ide_find_class` to locate the type's source module
2. Query the grounding model's dependency graph (or live IDE if no model)
   to check whether that module is a compile-scope dependency of the
   task's target module
3. If unreachable: fire the disposition mechanism (D4) — present
   upstream-vs-local options with stage-aware recommendation

## 5. Architectural Coherence

### During brainstorming

After design decisions are captured, three checks powered by the grounding
model:

**Ownership check.** For each new type/SPI/component, identify which
repo should own it. Reference the tier model and repo responsibility
descriptions in CLAUDE.md. If ownership is ambiguous, capture it as a
design decision.

**Duplication scan.** For each new SPI or capability, search the model's
SPI inventory for existing equivalents. If found, the decision must
document: reuse, extend, or replace — with rationale. "Didn't know it
existed" is the gap this closes.

**Tension detection.** For each cross-repo dependency, check: does this
coupling violate the tier model? Does it force repo B to know about repo
A's internals? Two repos claiming ownership of the same concept is a
tension requiring resolution during design.

### During writing-plans

The plan header includes Repo Responsibilities (see section 3). The
self-review includes an architectural coherence check (step 9):

- Does each type live in the right repo per the tier model?
- Does any new type duplicate an existing capability in another repo?
- Does any new cross-repo dependency create tension with established
  layering?

## 6. Review Dimensions

### Design-review: Structure dimension additions

Add to the Structure dimension's reviewer prompt:

| Check | What the reviewer verifies |
|-------|---------------------------|
| Dependency reachability | Can the consuming module import the consumed type? |
| Circular dependencies | Do proposed compositions create cycles (module or repo level)? |
| Tier compliance | Do new dependencies respect the tier ordering? |
| Ownership coherence | Does each new type live in the right repo? |

### Plan-reviewer: Composition checklist (new)

Add a Composition section to `plan-document-reviewer-prompt.md`:

| Check | What to look for |
|-------|-----------------|
| Test level coverage | Every test level in the strategy has at least one plan task |
| System verification | Plan ends with a task that boots/assembles the real system |
| Code block accuracy | Types in code blocks exist with correct signatures |
| Dependency reachability | Each task's module can import its "Consumes" types |
| Circular builds | New dependencies don't create cycles in the build graph |
| Wiring completeness | Every component needing discovery has a wiring step |
| Connection preservation | No task removes a connection point without verification |

### Authoring-review pairing

Each authoring check has a corresponding review dimension:

| Authoring (first pass) | Review (second pass) |
|------------------------|---------------------|
| Grounding model built | Structure: verify graph is complete |
| Disposition recorded | Coherence: verify every friction has a disposition |
| Reachability verified | Structure: independently verify claims |
| Circularity checked | Structure: independently walk the graph |
| Composition ratio OK | Composition: verify ratio and wiring |
| Code blocks verified | Composition: independently verify types |
| Connections preserved | Robustness: verify no connections removed |
| Test level coverage | Composition: verify coverage per level |

The grounding model is passed to design-review via `--arch-files`. The
review reads the model and independently verifies the design against it.

## 7. Knowledge Retention

### Principle

Every time a skill discovers work that won't be done in the current
session, it must produce a tracked item. Work items (require action) go
to GitHub issues. Knowledge items (non-obvious technical insight) go to
the garden via forage CAPTURE. "Mentioned in conversation" is not an
acceptable disposition.

### Per-skill additions

**brainstorming:** When a decision notes a prerequisite, overlap, or
upstream change — file a GitHub issue on the target repo. Reference the
issue in the decision record.

**writing-plans:** When the plan identifies out-of-scope work (E2E tests,
upstream fixes, missing SPIs) — file issues, reference in the plan's
References section. Prerequisites are made explicit.

**executing-plans:** When implementation discovers a plan deviation —
file an issue capturing the deviation and the proper fix. The ruling
captures the workaround; the issue captures the proper fix.

**code-review / branch-audit:** When review discovers pre-existing issues
or improvements that won't be fixed in this branch — file issues.
Distinguish "fix now" from "tracked for later."

**work-end:** When pre-close checklist items are skipped — justify or
file an issue. No silent skips.

### Session-end guard

New check in handover and work-end: scan conversation for untracked
findings. Look for: "deferred", "out of scope", "should be addressed",
"later", "TODO mentioned but not filed." For each, ask: "This finding
was mentioned but not tracked — file or dismiss?"

## 8. Skill Audit

### Purpose

A dedicated audit pass across all skills in the chain, run after the
other changes land. Identifies where the existing skills contradict the
new composition-aware approach.

### Scope

**Tension mapping.** Where do two skills give contradictory guidance?
Known tensions:
- Decision timing: brainstorming captures decisions without verifying ->
  resolved by grounding model (decisions verified during capture)
- Plan authority vs TDD: plan code blocks treated as correct ->
  resolved by code block verification (#691)
- Quality gate timing: code-review fires after implementation ->
  partially resolved by disposition (#697)
- Forward-momentum vs verification depth -> resolved by scale-aware
  gating (D12)

**Superpowers reconciliation.** The forward-momentum philosophy (small
tasks, constant progress) coexists with composition depth through
scale-aware gating: XS/S tasks get lightweight checks, M+ tasks get full
grounding. The trigger is the number of modules/repos the work touches,
not the issue label. Escalation overrides the initial scale when
structural problems are found.

**Boundary overlaps.** Confirm clear ownership:
- Test strategy: brainstorming owns strategy, writing-plans consumes it
- Code review: code-review is per-commit checklist, branch-audit is
  holistic branch-level review
- Knowledge capture: forage is technical knowledge, protocol is project
  conventions

**Terminology alignment.** Consistent terms across all skills: wiring,
composition, integration, discovery, assembly, connection point, friction
point, disposition, grounding.

### Execution

The audit produces a findings list. Each finding becomes a GitHub issue.
Fixes are implemented as part of this epic, not deferred.

## 9. Changes by Skill

Summary of what changes in each skill:

### brainstorming/SKILL.md

- **IntelliJ hard gate** — stop if IntelliJ MCP unavailable
- **Codebase grounding phase** — new step between context-gathering and
  clarifying questions; builds and persists the codebase model
- **Friction detection** — inline disposition at every cross-boundary
  design decision; uses grounding model for reachability, circularity,
  tier violation, and duplication checks
- **Architectural coherence** — ownership, duplication, and tension checks
  after design decisions are captured
- **Knowledge retention** — file issues for prerequisites and upstream
  changes discovered during design

### writing-plans/SKILL.md

- **Grounding model consumption** — load the codebase model from workspace;
  warn if stale
- **Interfaces block enhancement** — discovery mechanism required, not just
  type signatures
- **Wiring task guidance** — explicit guidance on wiring steps for every
  component needing runtime discovery
- **Self-review step 6 enhancement** — level-aware test coverage check
- **Self-review step 7 (new)** — code block verification via IDE
- **Self-review step 8 (new)** — dependency reachability verification
- **Self-review step 9 (new)** — architectural coherence check
- **Structural composition check** — component-to-wiring ratio in
  self-review
- **Destructive composition check** — verify connection points preserved
- **System verification task** — mandatory in final batch, project-type
  driven
- **Repo Responsibilities section** — for multi-repo plans
- **Knowledge retention** — file issues for out-of-scope work

### executing-plans/SKILL.md

- **Friction handling** — pause and surface disposition for plan deviations
- **Knowledge retention** — file issues for deviations and upstream gaps

### design-review/SKILL.md

- **Structure dimension additions** — dependency reachability, circularity,
  tier compliance, ownership coherence
- **Grounding model as input** — codebase model passed via `--arch-files`

### design-review/plan-document-reviewer-prompt.md

- **Composition checklist (new)** — test level coverage, system
  verification, code block accuracy, dependency reachability, circular
  builds, wiring completeness, connection preservation

### brainstorming/test-strategy-agent-prompt.md

- **User journey level** — explicit test level for "verify the feature
  works from the user's perspective through the actual UI"

### Cross-cutting

- **Session-end guard** in handover and work-end — scan for untracked
  findings
- **Skill audit** — dedicated pass for internal tensions and terminology
  alignment

## Global Constraints

- IntelliJ MCP must be available for brainstorming and writing-plans
- SPI identification uses package/naming conventions, not LLM judgment
- The grounding model is markdown (human-readable), not structured data
  with a query layer
- DOM connection-point detection is advisory for UI projects; recommend
  naming conventions for mechanical detection
- Scale-aware gating: XS/S starts lightweight, escalates if friction found;
  M+ starts with full grounding
- Stage (`pre-release` / `released`) affects disposition recommendations
  but never hides options from the user
- Every discovered finding must exit as a tracked item (issue or garden
  entry)

## References

- Hortora/soredium#690 — epic
- Hortora/soredium#689 — test coverage check misses integration/E2E
- Hortora/soredium#691 — code blocks must be verified
- Hortora/soredium#692 — dependency reachability
- Hortora/soredium#693 — validate decisions against dependency graph
- Hortora/soredium#694 — review dimensions for composition and accuracy
- Hortora/soredium#695 — circular build dependencies
- Hortora/soredium#696 — multi-repo architectural coherence
- Hortora/soredium#697 — upstream-vs-local disposition
- Hortora/soredium#698 — skill audit for internal tensions
- Hortora/soredium#699 — discovered work must be tracked
- casehubio/fsitrading#82 — 13 components, none wired
- casehub-connectors #467 — deleted DOM connection point
- brainstorming/SKILL.md — current brainstorming skill
- writing-plans/SKILL.md — current writing-plans skill
- executing-plans/SKILL.md — current executing-plans skill
- design-review/SKILL.md — current design-review skill
- decisions.md — 13 design decisions

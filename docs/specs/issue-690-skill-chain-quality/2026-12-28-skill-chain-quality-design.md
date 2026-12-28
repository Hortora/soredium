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

13 decisions captured in `$WORKSPACE/specs/issue-690-skill-chain-quality/decisions.md`
(same `$WORKSPACE` convention as brainstorming artifacts — see §1).
Key choices:

| # | Decision | Choice |
|---|----------|--------|
| D1 | Scope | Full set — all 10 issues as one coherent body |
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
questions.

**Gate (scale-conditional):**
- **M+ work (multi-module or multi-repo):** IntelliJ MCP must be available.
  If unavailable, brainstorming stops — the grounding model is not optional
  at this scale.
- **XS/S work (model skipped per scale-aware gating below):** IntelliJ is
  preferred for code navigation but is not a hard gate. Brainstorming
  continues if unavailable, with IDE-dependent steps omitted. The structural
  composition check (D10) still runs — it is LLM-only and requires no IDE.

Note: code block verification (self-review step 7) and dependency
reachability verification (step 8) in writing-plans DO use the IDE and
still apply to XS/S work via writing-plans, not brainstorming.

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
interfaces and abstract types that define module boundaries. Discovery is
mechanical (package/naming conventions or explicit markers), not LLM
judgment about what "looks like" an SPI.

Per-language discovery conventions:

| Language | Discovery mechanism |
|----------|-------------------|
| Java/Kotlin | Packages `*.spi.*`, `*.api.*`, `*.contract.*`; names `*SPI`, `*Service`, `*Provider`, `*Registry`; `@SPI` annotation (takes precedence when present) |
| TypeScript | Exported interfaces from barrel files (`index.ts`); names `I*Service`, `*Provider`, `*Registry`; explicit `// @spi` JSDoc; `entry_points` in `package.json` |
| Python | `abc.ABC` subclasses; `Protocol` classes; `entry_points` in `pyproject.toml`; names `*Service`, `*Provider`, `*Registry` |
| Go | Interface types in `*.go` files in packages named `*iface`, `*contract`, `*port`; names `*Service`, `*Provider` |

For projects using none of these conventions, the SPI Inventory section
remains empty with a note: "No conventional SPI markers detected." An
empty inventory is not an error; it means discovery is LLM-only for this
project type, with the associated reliability caveat acknowledged.

The prohibition on LLM judgment applies to SPI inventory **construction**
only. When the model is consumed downstream (e.g., the §5 duplication
scan), LLM semantic reasoning is explicit and expected — the model must
faithfully record what convention-based discovery finds; downstream
consumers may reason about what that inventory means.

### Scope

The model covers:
- Repos the design directly touches (from the issue/spec scope)
- Their direct dependencies (one hop out)
- Their direct dependents (one hop out)

For a 3-repo feature in a large platform, this typically covers 8-10 repos.
Enough for reachability and circularity checks. Transitive cycles through
distant repos (A->B->C->D->A where B and C aren't direct neighbours) are
not caught — this is an acknowledged limitation.

### Schema (normative)

`$WORKSPACE` resolves as defined in brainstorming/SKILL.md §Artifact Directory: use
`NOTES_PATH` from ctx.py when set (`.notes/` worktree), fall back to `WORKSPACE`
when empty. This is the same resolution used by all brainstorming and writing-plans
artifacts — the codebase model lives alongside decisions.md and test-strategy.md.

Markdown document: `$WORKSPACE/specs/<branch>/codebase-model.md`.
Human-readable sections with structured content. The sections and table
headers below are **normative** — the schema is fixed so that consuming
skills can rely on stable structure rather than inferring it.

**Required sections** (must be present even if empty; consuming skills validate
before use):
- `## Dependency Graph` — table with columns: From, To, Scope, Source
- `## Tier Assignments` — table with columns: Repo/Module, Tier, Source
- `## Package Structure` — subsections per module with bullet-list packages
- `## SPI Inventory` — table with columns: SPI, Module, Package, Discovery

**Load-time validation:** When writing-plans loads the model, it verifies
all four sections are present with their expected headers. If validation
fails (missing section or column mismatch), writing-plans treats the model
as invalid, prompts: "Codebase model schema invalid — rebuild?", and waits
for the response before proceeding.

```markdown
# Codebase Model — <branch>

Built: <ISO-8601>
Format-Version: 1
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

**Consuming skill contract.** Consuming skills (writing-plans, design-review,
plan-reviewer) must treat missing sections as empty rather than erroring.
A model without a Tier Assignments section means no tier structure is
declared — not that the model is broken. The `Format-Version` field tracks
schema evolution: a consuming skill encountering an unknown format version
warns the user and rebuilds the model rather than reasoning over a stale
schema. The staleness check (commit-timestamp comparison) covers both data
drift and format drift — any spec change that alters the model format
should trigger a model rebuild as part of the spec change itself.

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
| XS/S, single module | Skip model building. Structural ratio check (D10) still runs — data source is the plan itself (see §3). |
| M, multi-module | Build for target modules + neighbours |
| L/XL, multi-repo | Build for active repos + neighbours |

If lightweight checks on an XS/S task surface structural problems, the
skill escalates — builds the model retroactively AND re-evaluates prior
decisions against it. The escalation triggers a full grounding pass, not
just forward-looking checks.

## 2. Friction Detection and Disposition

This section is the **canonical definition** of the disposition mechanism.
The per-skill sections in §2 (Friction in writing-plans, Friction in
executing-plans) and §9 reference this definition — they do not re-implement
it. Implementation uses a shared prompt section (e.g.,
`friction-disposition-prompt.md`) included verbatim by all three skills;
changes to the presentation update one file, not three.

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
- Accept as-is: This coupling is intentional and acknowledged. Captured in
  decisions.md as an accepted tradeoff with rationale.

Stage: pre-release — upstream fix recommended.
```

Three dispositions are always available. "Accept as-is" is not a silent bypass
— it still requires a decisions.md entry that documents the rationale. It covers
the case where neither option applies: the friction is a known, intentional
design choice (e.g., a deliberate circular dependency that is managed by a
separate abstraction layer, or a tier violation that the architecture has
explicitly carved out). Without this path, the disposition mechanism creates a
false binary that cannot represent valid intentional design.

### Stage-aware recommendations

| Stage | Default recommendation |
|-------|----------------------|
| pre-release | Upstream fix. Breaking changes are free. |
| released, additive change | Upstream fix. Non-breaking, low risk. |
| released, breaking change | Present trade-offs. Never silently choose local. |

The stage reads from CLAUDE.md's `**Stage:**` field. If the field is absent,
default to `pre-release` — most projects are under active development and the
upstream-fix recommendation is correct more often than not. The user can override
by declaring the stage. The user always sees all options regardless of stage
— stage affects the recommendation, not the visibility.

### Recording

Each disposition is captured in `decisions.md` using the existing D<N>
format, with a mandatory `**Type:** disposition` field to distinguish it
from design approach decisions:

```markdown
### D7 — GovernanceActDetector reachability

**Type:** disposition
**Choice:** Upstream fix — add GovernanceDetection SPI to qhorus-api
**Alternatives:** Local workaround in agency-core
**Rationale:** Pre-release; parallel abstraction has high drift cost
**Status:** OPEN → issue:qhorus-api#45 filed
```

Entries without an explicit `**Type:**` field are treated as design
approach decisions (equivalent to `**Type:** approach`). The authoring-review
coherence check ("verify every friction has a disposition") filters by
`**Type:** disposition` — no LLM interpretation of content required.

If upstream is chosen, a GitHub issue is filed on the target repo
immediately (D5: issue-first tracking) and referenced in the Status field.

### Friction in writing-plans

When writing-plans discovers friction during self-review (a task's
"Consumes" references an unreachable type), the same disposition mechanism
fires. If upstream fix is chosen, a prerequisite task is added to the plan.
If local workaround is chosen, the task documents why.

### Friction in executing-plans

When implementation discovers a plan deviation (type doesn't match,
dependency missing), executing-plans makes a **ruling** — it does not pause
for a human choice. The ruling is: apply local workaround and immediately
file an issue for the proper fix. This is consistent with executing-plans'
"rulings not stalls" philosophy: the disposition choice belongs to plan
review time, not execution time. By the time a plan task runs, the plan
has been reviewed and approved; a mid-execution pause to relitigate a
design decision breaks task flow. The workaround is captured in the
execution ledger; the proper fix is tracked as a GitHub issue.

The interactive disposition (presenting both options with stage-aware
recommendation) applies only to brainstorming and writing-plans, where the
plan is still being shaped and human choice has the highest leverage.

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

New self-review check: verify that every component-producing task has
a corresponding wiring/discovery step in the plan. The check is structural —
it uses the **Interfaces** block fields, not LLM classification of task titles.

**Rule:** Any task with an `Interfaces.Produces` entry must be paired with
a plan task (the same task or a later task) that has an
`Interfaces.Discovery` entry referencing that component. A `Produces` entry
with no matching `Discovery` entry anywhere in the plan is the composition defect.

The ratio pattern (component tasks vs. wiring tasks) is a useful
*description* of the defect, not the detection mechanism:

| Pattern | What it means |
|---------|--------------|
| 13 Produces entries, 0 Discovery entries | Plan defect — composition missing |
| 10 Produces entries, 3 Discovery entries | Acceptable — verify Discovery entries cover the critical paths |
| 5 Produces entries, 5 Discovery entries | Well-balanced |

No grounding model is required — the plan itself is the data source. For
M+ tasks the grounding model provides additional validation (confirming
wiring targets are reachable), but the ratio check is always plan-driven.
This mechanical field check catches the fsitrading#82 failure mode
regardless of how tasks are titled.

### Destructive composition check

When a plan task modifies a file that contains connection points (CDI
producers, route registrations, service registrations, DOM mount elements),
the plan must include a step that verifies the connections are preserved.

The self-review check is **mandatory**: "does any task touch a file containing
connection points without a corresponding verification step?" The check always
runs. What varies is how reliably connection points can be *detected*:

- **Java/CDI annotations** (`@Produces`, `@ApplicationScoped`, `@Path`, `@Route`):
  mechanical detection via IDE symbol search. Reliable.
- **DOM connection points** (HTML elements wiring JS to the page): IDE does not
  index HTML attributes. Detection is advisory — the check recommends naming
  conventions (e.g., `data-connection="workflow-view"`) to make future detection
  mechanical. If a UI project has not adopted naming conventions, the check
  degrades to a manual prompt: "Does any modified file contain DOM connection
  points? If so, add a verification step."

The check's mandatory status is unaffected by detection reliability. When
mechanical detection fails, the check surfaces a manual verification prompt
rather than silently passing.

### System verification task

The final batch of every plan includes a system verification task. The
verification type is determined by project type (from CLAUDE.md):

| Project type | Verification |
|-------------|-------------|
| Java/Quarkus | Boot the application, verify new components are assembled |
| TypeScript/React | Run in browser, navigate to feature, verify renders and workflow completes |
| Python CLI | Run the command with real arguments, verify output |
| Library | Publish to local Maven/npm repo; a minimal consumer project imports and exercises the new public API surface. This is the library equivalent of system assembly — it proves the artifact is importable and the API works as a consumer would call it, not just as the library's own tests call it. |
| Mixed (Java + TS) | Both backend boot AND browser verification |

Detection: use CLAUDE.md `**Type:**` field. For ambiguous cases (e.g.,
`type: java` that includes Qute templates), the spec or the user declares
the verification type. Do not rely on file-extension scanning.

### Repo Responsibilities (multi-repo plans)

Plans spanning multiple repos include two additions:
1. A `**Repos:** <list>` field in the plan header (alongside Title, Issue, Scale)
2. A Repo Responsibilities section

The plan-reviewer uses the `**Repos:**` field as the signal: if it lists more
than one repo, the Repo Responsibilities section is required. If the section
is absent but `**Repos:**` lists multiple repos, that is a plan defect —
the reviewer does not need to infer from task content. Single-repo plans
omit both.

Example plan header:

```markdown
# Plan: Governance Interceptor Chain

**Issue:** casehub-core#45
**Scale:** M
**Repos:** agency-core, qhorus-api, fsitrading
```

The Repo Responsibilities section:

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

Note: this self-review is the *declaration pass* — it verifies the assignments
the author wrote in the Repo Responsibilities table are internally consistent.
The *architectural coherence check* in §5 (writing-plans step 9) is the
*semantic verification pass* — it cross-checks those assignments against the
tier model and SPI inventory from the grounding model. They are distinct:
one validates the table's internal logic, the other validates its claims
against external reality.

## 4. Plan Accuracy Verification

### Complete post-change self-review checklist

The writing-plans self-review checklist has 12 steps after this spec lands.
Steps 1–5 are unchanged from the current skill. Steps 6–12 are new or enhanced:

| Step | Name | Status |
|------|------|--------|
| 1 | Proportion check | Unchanged |
| 2 | Spec coverage | Unchanged |
| 3 | Placeholder scan | Unchanged |
| 4 | Type consistency | Unchanged |
| 5 | Tooling safety scan | Unchanged |
| 6 | Test level coverage | Enhanced (level-aware) |
| 7 | Code block verification | New (§4 below) |
| 8 | Dependency reachability verification | New (§4 below) |
| 9 | Architectural coherence check | New (§5) |
| 10 | Structural composition check | New (§3) — Interfaces.Produces vs Discovery ratio |
| 11 | Destructive composition check | New (§3) — connection point preservation |
| 12 | Repo Responsibilities check | New (§3) — multi-repo only: **Repos:** field + section present |

This table is the normative step list. §9 "Changes by Skill" references this table;
the per-section descriptions below are the step specifications.

Steps 7–9 below are appended to the existing 6-step self-review checklist in
writing-plans/SKILL.md. Steps 10–12 (from §3) are appended after step 9. Steps 1–5
are unchanged — the new steps extend the checklist, they don't replace it.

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

### Self-review execution order and failure handling

Steps 6–9 execute in fixed order: **6 → 7 → 8 → 9**. This order is
intentional: structural gaps (step 6) are cheapest to fix before IDE calls
run (steps 7, 8), and coherence (step 9) must re-evaluate after dispositions
in step 8 may have changed the plan.

| Step | On failure | Plan can proceed? |
|------|-----------|------------------|
| 6 — test level coverage | Flags gap; must add tasks or record override with rationale | No, unless override recorded |
| 7 — code block verification | Rewrites code block with verified signature OR annotates as `[TBD — type not found]` | Yes, with TBD annotation visible |
| 8 — dependency reachability | Fires disposition (§2); disposition must be recorded | No, until disposition recorded |
| 9 — architectural coherence | Captures as design decision (see §5); never silently skips | Yes, once decision recorded |

**IDE call batching.** Steps 7 and 8 both call `ide_find_class`. Batch all
`ide_find_class` lookups for both steps before checking reachability — one
pass through all boundary types, then apply step 7 (signature check) and
step 8 (reachability check) per type. This avoids redundant round trips.

**Disposition ripple.** If step 8's disposition adds new types to the plan
(e.g., a new upstream SPI that the plan now declares as a dependency),
re-run step 9 against the updated plan. Step 9's coherence check is
invalidated by plan changes from step 8.

## 5. Architectural Coherence

### During brainstorming

After design decisions are captured, three checks powered by the grounding
model:

**Ownership check.** For each new type/SPI/component, identify which
repo should own it. Reference the tier model and repo responsibility
descriptions in CLAUDE.md. If ownership is ambiguous, capture it as a
design decision.

**Duplication scan.** For each new SPI or capability, search the model's
SPI inventory for existing equivalents — by name AND by responsibility.
"Similar responsibilities" requires LLM semantic reasoning; this is
intentional and applies to model consumption (not construction, which is
convention-only per §1). If a match is found, the decision must document:
reuse, extend, or replace — with rationale. "Didn't know it existed" is
the gap this closes.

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
| Connections preserved | Composition: verify no tasks remove connection points without verification |
| Test level coverage | Composition: verify coverage per level |

Connection preservation is a plan-document structural check — does any task
modify a file containing connection points without a verification step? This
is plan-level static analysis, not a runtime failure mode analysis. It belongs
in the Composition dimension (which already owns the composition checklist in
plan-reviewer, including the "Connection preservation" row). The Robustness
dimension continues to own runtime failure modes, error paths, and edge cases
— routing connection preservation there would conflate structural plan analysis
with runtime correctness concerns.

Review dimensions used above: Structure, Coherence, Composition (new, added
by §6), and Robustness are all existing dimensions in design-review/SKILL.md.
No new dimensions are introduced.

The grounding model is passed to design-review via `--arch-files`. The
review reads the model and independently verifies the design against it.

**Maintenance obligation.** This pairing table is maintained documentation,
not enforced structure — markdown skills have no enforcement mechanism
available. When adding or modifying authoring steps (§§1–5), update this
table and add a corresponding review dimension. A change to authoring
coverage that omits this update leaves a review gap that is explicit by
omission rather than invisible by convention.

## 7. Knowledge Retention

**Architectural note.** §7 is independent of the grounding model (§§1–6).
The session-end guard and per-skill tracking enhancements require no
codebase model, no IDE gate, and no friction detection infrastructure. Issue
#699 has no blocking dependency on issues #689–#697 and can land first.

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

### Deferred-items tracking

Each skill records deferred work explicitly at the point of deferral, not
reconstructed from conversation text at session end. When a skill notes
work that won't be done in the current session, it appends a structured
entry inline in the conversation:

```
**Deferred:** <description>
Type: issue | garden
Repo: <target repo>
Filed: no
```

When the item is subsequently filed (GitHub issue or garden entry), the
entry is updated: `Filed: yes | <issue-number or garden-ref>`.

### Session-end guard

New check in handover and work-end: scan for `Filed: no` deferred entries
in the current session. For each unresolved entry, prompt: "This was
deferred but not filed — file or dismiss?" A dismiss decision requires
explicit rationale recorded inline.

This replaces keyword scanning against free conversation text. The
advantages: (1) deferral is recorded at point of occurrence, with full
context, not reconstructed; (2) the structured format survives conversation
compression — an explicit `Filed: no` entry cannot be lost to summarisation
the way an offhand "we can skip that" can; (3) no false positives from
code comments or spec text that happen to contain the word "deferred."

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

**Executor:** A Claude session (the spec author) in plan-writer mode, with
full read access to all skill markdown files in soredium. The session
operates on the soredium repo and runs after issues #689–#697 land (tracked
as issue #698).

**Finding format.** Each finding is structured:

```
Finding: <short title>
Skill A: <skill name> §<section> — "<quoted claim>"
Skill B: <skill name> §<section> — "<conflicting claim or gap>"
Conflict scenario: <concrete situation where both apply and they contradict>
Proposed resolution: <which claim wins and why, or how both are reconciled>
```

**Output.** A findings list is produced at the end of the audit session.
Each finding maps to exactly one GitHub issue in soredium. Issue text is
the finding verbatim plus the proposed resolution as the issue body.

**Scope commitment.** Findings that require only targeted skill edits
(wording changes, missing steps, term alignment) are fixed within this
epic's implementation budget. Findings that require new skills, significant
restructuring, or cross-skill redesigns become child issues with their own
tracking — filed immediately, not guaranteed in-scope for this epic.

**No deferred findings.** Every finding is triaged in the same session:
either (a) filed as a GitHub issue, or (b) explicitly dismissed with
rationale recorded inline using the deferred-items format (§7). "Noted for
later" is not a valid disposition.

## 9. Changes by Skill

### Implementation phases

Changes have hard dependencies on each other. The required implementation order:

**Phase 1 — Foundation: Grounding model**
1. Finalize normative schema (§1 Schema) — section names and table headers
2. Implement model builder in brainstorming
3. Validate the schema with a sample run on a known repo

Nothing else can proceed until the schema is stable. Downstream skills
depend on predictable section headers for load-time validation.

**Phase 2 — Authoring: Consuming skills**
4. writing-plans: grounding model consumption + schema validation step
5. writing-plans: Interfaces Discovery field requirement
6. writing-plans: self-review steps 6–12 (§4 table)
7. writing-plans: **Repos:** header field + Repo Responsibilities section
8. brainstorming: friction detection, architectural coherence, deferred-items tracking
9. executing-plans: deferred-items tracking

Phase 2 must follow Phase 1 — writing-plans' validation step and step 8
(dependency reachability) depend on a stable schema to validate against.

**Phase 3 — Review: Dimension additions**
10. design-review/SKILL.md: Structure dimension additions
11. design-review/plan-document-reviewer-prompt.md: Composition checklist
12. Session-end guard in handover and work-end

Phase 3 must follow Phase 2 — the composition checklist checks for the
Interfaces Discovery field and **Repos:** header, which don't exist until
Phase 2 adds them to the plan format.

**Phase 4 — Audit**
13. Skill audit (§8) — runs after all other changes are live

Runs last because it looks for tensions in the updated skills; running it
before Phase 2–3 land means auditing the old, pre-change skills.

### Changes by skill (flat list)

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
- **Grounding model access** — load from `$WORKSPACE/specs/<branch>/codebase-model.md`
  if present. If executing-plans runs in a fresh session (after brainstorming was done
  in a prior session), check for the model file; use it if present, fall back to live
  IDE checks (direct `ide_find_class` / `ide_find_references` calls) if absent. Skipping
  reachability checks entirely is not an option.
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

- IntelliJ MCP is a hard gate for brainstorming (M+ scale) and for
  writing-plans steps 7–8 (all scales); XS/S brainstorming continues if
  IDE unavailable, with IDE-dependent steps omitted
- The disposition mechanism (§2) is implemented as a shared prompt section
  (`friction-disposition-prompt.md`) included by brainstorming and
  writing-plans; executing-plans makes rulings, not interactive pauses
- SPI inventory **construction** uses package/naming conventions, not LLM judgment; model **consumption** (duplication scan, coherence checks) may apply LLM semantic reasoning
- The grounding model is markdown (human-readable), not structured data
  with a query layer
- The destructive composition check is mandatory; DOM connection-point
  *detection* is advisory (degrades to manual prompt when naming conventions
  absent). See §3 for the distinction.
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
- `$WORKSPACE/specs/issue-690-skill-chain-quality/decisions.md` — 13 design decisions

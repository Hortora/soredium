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
| D2 | Grounding requirement | Required for M+ brainstorming and M+ writing-plans IDE steps; XS/S continues without IDE (steps 7–8 degrade to `[UNVERIFIED]`) |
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
reachability verification (step 8) in writing-plans use the IDE. For XS/S
work where brainstorming continued without IDE, steps 7–8 degrade
gracefully rather than hard-blocking (see §4 "IDE unavailability for XS/S").
When IDE is unavailable during XS/S brainstorming, warn upfront: "IDE
unavailable — plan code blocks will not be verified against the codebase.
Plan accuracy is reduced."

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

**Cross-language composition (acknowledged out of scope).** The grounding
model captures Java dependency graphs (via pom.xml) and TypeScript dependency
graphs (via package.json) separately. Cross-language structural coupling —
JS code depending on a DOM element ID in an HTML template, HTML templates
depending on TypeScript exports by convention, Python CLI scripts depending
on configuration file keys — is not captured in either graph.

This matters for connectors #467: the JS code accessed `div#detail` from the
HTML template. Neither graph had an edge representing this dependency. The
grounding model's reachability check cannot prevent this class of failure.

What the design *does* provide for this failure class: the §3 Destructive
composition check detects when a plan task modifies a file that contains
connection points. For DOM-to-JS coupling, detection degrades to advisory
(the check prompts manually when naming conventions are absent). The design
does not claim to model cross-language dependency graphs.

Projects with significant cross-language structural coupling should adopt
naming conventions that make connection points mechanically detectable (e.g.,
`data-connection="<component-name>"` for DOM mount points) — the destructive
composition check is then reliable for those surfaces.

### Schema (normative)

`$WORKSPACE` resolves as defined in brainstorming/SKILL.md §Artifact Directory: use
`NOTES_PATH` from ctx.py when set (`.notes/` worktree), fall back to `WORKSPACE`
when empty. This is the same resolution used by all brainstorming and writing-plans
artifacts — the codebase model lives alongside decisions.md and test-strategy.md.

Markdown document: `$WORKSPACE/specs/<branch>/codebase-model.md`.
Human-readable sections with structured content. The sections and table
headers below are **normative** — the schema is fixed so that consuming
skills can rely on stable structure rather than inferring it.

**Required sections** (the model builder must emit all four, even if empty):
- `## Dependency Graph` — table with columns: From, To, Scope, Source
- `## Tier Assignments` — table with columns: Repo/Module, Tier, Source
- `## Package Structure` — subsections per module with bullet-list packages
- `## SPI Inventory` — table with columns: SPI, Module, Package, Discovery

**Integrity marker.** The model builder writes `Status: BUILDING` as the
first write and flips it to `Status: COMPLETE` only after all repos in scope
are fully scanned. If IntelliJ becomes unavailable mid-build, the model
remains `Status: BUILDING`. A partial model and a complete model are textually
identical except for this field — the field is the only reliable discriminator.

**Load-time validation (consuming skills).** When writing-plans loads the
model, it checks `Status: COMPLETE`. If the status is absent or `BUILDING`,
the model is invalid — prompt: "Codebase model incomplete — rebuild?" and
wait for response before proceeding.

**Sections present but empty.** A section whose table has no data rows (e.g.,
a Tier Assignments table with headers but zero rows) means "not applicable for
this project" — not an error. The builder emits the section header and table
header even when there is no data. A model whose Tier Assignments table has no
rows means no tier structure is declared; consuming skills skip tier-dependent
checks rather than erroring.

**Sections structurally missing.** A `COMPLETE` model that is missing an entire
section (no `## Tier Assignments` heading at all) is a pre-format-version model
or a partial rebuild artifact. The consuming skill logs a warning ("Section
'Tier Assignments' missing — treating as empty") and continues with graceful
degradation. The `Format-Version` field handles schema evolution: an unknown
format version triggers a rebuild prompt rather than silent misinterpretation.

```markdown
# Codebase Model — <branch>

Built: <ISO-8601>
Format-Version: 1
Status: BUILDING | COMPLETE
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

**Consuming skill contract.** The load-time validation rules above define the
full contract. In summary: `Status: COMPLETE` is the hard gate; sections present
but containing no data rows are "not applicable" (normal); sections structurally
missing are logged and treated as empty (graceful degradation for pre-format-version
models); unknown `Format-Version` triggers rebuild. The staleness check
(SHA comparison) covers data drift; format drift is covered by `Format-Version` —
any spec change that alters the model format increments the version, and consumers
prompt for rebuild on encountering an unknown version.

### Invalidation

The model is built during brainstorming and consumed during writing-plans
and reviews. If writing-plans runs in a different session:

**Stale detection.** The model records the HEAD SHA of each in-scope repo at
build time alongside `Built:`. Staleness check compares stored SHAs against
current HEAD — not timestamps. A `git rebase --force-push` rewrites history
but changes the tip SHA even when author dates are reused; timestamp comparison
would miss this. If any repo's current HEAD differs from the recorded SHA, warn:
"Codebase model may be stale — <repo> has changed since model was built. Rebuild?"

Schema addition (append to model header):
```
Repo-SHAs:
  agency-core: abc1234
  qhorus-api: def5678
```

**Targeted rebuild.** Rebuilding is a targeted update — only repos whose HEAD
SHAs have changed are re-scanned. The other repos' sections are left intact.

**Targeted rebuild integrity marker.** The targeted rebuild sets `Status: BUILDING`
at the start of its re-scan pass — overwriting the existing `Status: COMPLETE` from
the prior build — and flips back to `Status: COMPLETE` only after all changed repos
have been fully re-scanned. This mirrors the initial build protocol. If IntelliJ
becomes unavailable mid-rebuild, the model remains `Status: BUILDING`, preventing
consumers from loading a partially-updated model that may have cross-repo edge
inconsistencies (dependency edges from the newly-scanned repos referencing types in
repos still indexed at the old SHA).

**Scope expansion during targeted rebuild.** If a re-scanned repo's pom.xml
now declares a dependency on a repo not currently in `Scope:`, the targeted
update must trigger a scope expansion: add the new repo to `Scope:`, scan it
fully, and add its dependency edges and package structure. A dangling edge
(A → X where X has no entry in the model) makes reachability checks for
types in X produce silent false negatives. The model is internally inconsistent
when the Dependency Graph references repos absent from the Scope list.
Scope expansion is not optional — it fires automatically when targeted rebuild
discovers a new out-of-scope dependency.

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

**Escalation with IDE unavailable.** The retroactive grounding build applies the M+
IDE gate: IntelliJ MCP must be available. If IDE is unavailable at the moment
escalation fires, escalation stops immediately with the error: "Structural problems
require full grounding (M+ gate) — IntelliJ MCP must be available. Enable IDE and
retry." The XS/S session cannot proceed as-is (structural problems were found) and
cannot escalate without IDE. No alternative degradation path exists for escalation;
the session pauses until IDE is available.

**Post-escalation writing-plans treatment.** After successful escalation, the work is
M-scale. Writing-plans steps 7–8 apply M-scale rules — the XS/S degradation path
("XS/S work where brainstorming continued without IDE") does not apply. Escalation
required IDE to complete the retroactive grounding build; the resulting model is valid
M-scale output and steps 7–8 do not degrade.

**Re-evaluation outcome.** Each prior decision is re-evaluated against the
newly built model. The outcome is one of two states, appended to the existing
decision entry (the original text is preserved — never overwritten):

- `Status: CONFIRMED` — decision survives re-evaluation unchanged.
- `Status: REVISED` — decision contradicts a constraint now visible in the
  model. A sub-block is appended:
  ```
  **Revision:** <what the model reveals>
  **Revised choice:** <new decision>
  **Requires user approval:** yes
  ```

After re-evaluation, the session pauses to present all REVISED decisions for
user approval before resuming. This is the one interrupt escalation permits:
it is not a plan-time disposition (§2) but a correction to decisions the user
already approved under incomplete information. If multiple REVISED decisions
interact (fixing D3 reveals D5 also fails), re-evaluation runs iteratively
until stable — but no more than three rounds before escalating to the user
with the unresolved set for explicit arbitration.

## 2. Friction Detection and Disposition

This section is the **canonical definition** of the disposition mechanism.
The per-skill sections in §2 (Friction in writing-plans, Friction in
executing-plans) and §9 reference this definition — they do not re-implement
it. Implementation uses a shared prompt section (e.g.,
`friction-disposition-prompt.md`) included verbatim by brainstorming and
writing-plans; executing-plans has its own ruling variant (see "Friction in
executing-plans" below). Changes to the interactive presentation update one
file, not two.

### Triggering

Every time a design decision composes types across module or repo
boundaries, the grounding model is queried. Four checks:

**Reachability.** Can the consuming module reach the consumed type? The check
distinguishes composition patterns — using the `Scope` column already captured in
the grounding model's Dependency Graph:

- **Direct import (compile-scope):** The type's module must be a compile-scope
  dependency (direct or transitive) of the consuming module. If not, that's friction.
- **CDI @Inject of interface:** The *interface* (SPI/API) type must be compile-scope
  reachable. The *implementation* need not be — CDI container discovery is runtime-scope
  by design. Friction fires only when the interface the consuming code types against is
  not compile-scope reachable. A runtime-scope edge between consumer and implementation
  is expected, not friction.
- **Service-loader (java.util.ServiceLoader):** Reachability passes when the service
  interface is compile-scope reachable; implementations are discovered via
  `META-INF/services` at runtime with no direct dependency required.

Friction fires when the **interface** the consumer codes against is unreachable
compile-scope. Implementations behind runtime-scope edges or container discovery
are valid reachability paths — the check does not flag them.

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

The stage reads from the **target repo's** CLAUDE.md `**Stage:**` field (the
repo where the upstream fix or new SPI would land). Three resolution rules:

1. **Missing field:** Default to `pre-release`. Most projects are under active
   development; upstream fix is correct more often than not. The user can
   correct by declaring the stage.

2. **Non-standard value:** Map to the two-value scale:
   - `alpha`, `beta`, `dev`, `internal` → treat as `pre-release`
   - `GA`, `stable`, `production`, `v1+` → treat as `released`
   - Unrecognised value: treat as `pre-release`, log: "Unrecognised stage
     value '<value>' in CLAUDE.md — defaulting to pre-release."

3. **Multi-repo design:** Look up stage per *target repo*, not per consuming
   repo. If the upstream fix lands in a `released` repo, the recommendation
   is conservative — even if the consuming repo is `pre-release`. When the
   recommendation tables above say "upstream fix recommended," that assessment
   uses the target repo's stage. Each friction point is assessed independently
   based on where the fix would live.

The user always sees all options regardless of stage — stage affects the
recommendation, not the visibility.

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

**Consolidation with §7 knowledge retention.** The §2 upstream-fix issue filing
satisfies the §7 knowledge retention obligation for disposition entries — a single
issue is filed, and the Status field reference is the §7 "reference in the decision
record." The §7 brainstorming rule ("when a decision notes a prerequisite, overlap,
or upstream change — file a GitHub issue") applies exclusively to non-disposition
discoveries: prerequisites or upstream dependencies identified outside the friction
detection path, which have no corresponding §2 disposition entry. An upstream-fix
disposition does not trigger a separate §7 issue filing; filing twice would create
duplicates on the target repo's issue tracker.

**Issue filing failure.** If `gh issue create` fails (network outage, rate
limit, auth expiry, repo not found), the decision entry records the failure
explicitly:

```markdown
**Status:** OPEN → ISSUE_PENDING — filing failed: <error message>
```

`writing-plans` checks for `ISSUE_PENDING` status when loading decisions.md.
On finding any, it prompts: "Disposition D<N> has an unfiled issue — retry
filing before consuming this decision?" and waits. The decision is not
consumed until the issue is filed or the user explicitly dismisses the
prerequisite (which requires a rationale recorded inline). A downstream plan
task referencing a phantom issue number is a worse outcome than a brief
pre-plan pause to retry filing.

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

**Execution ledger.** The execution ledger is a structured artifact at
`$WORKSPACE/specs/<branch>/execution-rulings.md`. It captures rulings
(applied workarounds) separately from deferred-items.md, which captures
unfiled work requiring follow-up action. This distinction is critical: a
ruling is resolved work (the workaround was applied and the task proceeded),
not pending action — mixing rulings with deferred items would cause the
session-end guard to prompt to "file" an already-executed ruling.

Each ruling is recorded as a structured entry:

```markdown
## <task title> — ruling

**Deviation:** <what didn't match the plan — type not found, dependency missing, etc.>
**Ruling:** <the local workaround applied>
**Rationale:** <why the workaround was applied rather than stopping>
**Issue:** <repo>#<number> — <issue title for the proper fix>
```

The execution ledger is not scanned by the session-end guard (entries are
already-executed rulings, not untracked work) and not scanned by work-resume
(rulings are immutable records — they do not require follow-up filing). It is
a historical record of plan deviations, used in code-review and branch-audit
to understand why the implementation diverged from the written plan.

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

**Multi-repo branch specification.** For plans spanning multiple repos, the
system verification task must specify which branch of each repo to use. The
system cannot boot with a mix of old and new code if the plan introduced types
in a dependency repo that aren't yet merged. The verification task includes:

```markdown
**Repos at verification time:**
- agency-core: feature/governance-interceptor (this plan's branch)
- qhorus-api: feature/governance-spi (prerequisite — must be merged or checked out locally)
- fsitrading: feature/governance-integration (this plan's branch)
```

If a dependency repo's new types won't be merged before system verification,
the task must specify a local checkout strategy (e.g., install to local Maven
repo). "Verify system boots" with a HEAD-of-main dependency repo that lacks
the required types is not a valid verification.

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

1. **Extract the FQN from the code block's import statements** before calling
   `ide_find_class`. If the code block imports `io.casehub.agent.MessageType`,
   call `ide_find_class("io.casehub.agent.MessageType")`, not
   `ide_find_class("MessageType")`. Simple-name lookups return multiple
   results when common names (`Builder`, `Registry`, `Context`) appear in
   multiple packages; picking the wrong result silently verifies the wrong
   type. If no import is present (same-package reference), construct the FQN
   from the containing module's package + simple name.
2. `ide_file_structure` — verify constructor/method signatures match what
   the code block assumes
3. For enums — verify constant names exist (e.g., `MessageType.HUMAN`)
4. For interfaces — verify **exactly one abstract method** (non-default,
   non-static) before treating as a functional interface. `ide_file_structure`
   returns all methods; default methods and static methods do not count toward
   the abstract method requirement. An interface with 1 abstract + 3 default
   methods is `@FunctionalInterface`-compatible; a check that counts 4 methods
   total and flags it as non-functional is wrong.

The check is scoped to boundary types — types imported from outside the
plan's own code. The plan's own types are consistent by construction.

**Generated types.** Java annotation processors generate types that are not
in the source tree at index time and will not be found by `ide_find_class`.
Before flagging a missing type as fabricated, check whether the name matches
a known annotation-processor output pattern:

| Pattern | Processor | Example |
|---------|-----------|---------|
| `<Entity>_` (trailing underscore) | JPA metamodel | `WorkItem_` |
| `<Type>Builder` (suffixed) | Lombok `@Builder` | `WorkItemBuilder` |
| `<Interface>Impl` (suffixed) | MapStruct, CDI proxies | `WorkItemMapperImpl` |
| Panache active record methods | Quarkus Panache | `WorkItem.listAll()` |
| `Q<Type>` (prefixed Q) | Querydsl | `QWorkItem` |

If the missing type matches a pattern and the codebase uses the corresponding
framework (verify via pom.xml dependency scan), annotate as `[GENERATED — verify
at build time]` rather than `[TBD — type not found]`. The annotation tells the
plan reader the type is expected from annotation processing, not fabricated.

### IDE unavailability for XS/S work

For XS/S work where brainstorming continued without IDE (per §1 scale-
conditional gate), steps 7–8 degrade gracefully rather than hard-blocking:

- **Step 7 (code block verification):** All external type references in code
  blocks are annotated as `[UNVERIFIED — no IDE]`. The plan proceeds with
  these annotations visible. The plan reader and implementer are on notice
  that type signatures have not been verified against the codebase.
- **Step 8 (dependency reachability):** Skipped entirely — no grounding model
  and no IDE means no reachability data. The structural composition check
  (step 10) still runs — it uses plan-internal data only.

For M+ work, IDE is a hard gate at brainstorming — the XS/S degradation
path is never reached. The degradation is XS/S-specific because the blast
radius of unverified types in a single-module plan is bounded: few types,
small plan, manual verification feasible during TDD implementation.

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

Steps 6–12 execute in fixed order: **6 → 7 → 8 → 9 → 10 → 11 → 12**.
This order is intentional: structural gaps (step 6) are cheapest to fix
before IDE calls run (steps 7, 8), coherence (step 9) must re-evaluate
after dispositions in step 8 may have changed the plan, and composition
checks (steps 10–12) run last because they depend on the final plan shape
after all disposition and coherence changes are settled.

| Step | On failure | Plan can proceed? |
|------|-----------|------------------|
| 6 — test level coverage | Flags gap; must add tasks or record override with rationale | No, unless override recorded |
| 7 — code block verification | Rewrites code block with verified signature OR annotates as `[TBD — type not found]` | Yes, with TBD annotation visible |
| 8 — dependency reachability | Fires disposition (§2); disposition must be recorded | No, until disposition recorded |
| 9 — architectural coherence | Captures as design decision (see §5); never silently skips | Yes, once decision recorded |
| 10 — structural composition | Flags Produces/Discovery mismatches; must add wiring tasks | No, until gaps filled |
| 11 — destructive composition | Flags connection-point tasks without verification steps | No, until verification added |
| 12 — Repo Responsibilities | Multi-repo only: flags missing **Repos:** field or section | No, until section added |

**IDE call batching.** Steps 7 and 8 both call `ide_find_class`. Batch all
`ide_find_class` lookups for both steps before checking reachability — one
pass through all boundary types, then apply step 7 (signature check) and
step 8 (reachability check) per type. This avoids redundant round trips.

**Disposition ripple.** If step 8's disposition adds new tasks or code blocks
to the plan (e.g., a new upstream SPI task, a prerequisite task with its own
Consumes/Produces entries), re-run verification on the new content:

1. **Steps 7–8 on disposition-introduced content only.** New code blocks get
   step 7 (code block verification): FQN extraction, signature check, generated-
   type matching. New Consumes entries get step 8 (reachability verification).
   This is incremental — already-verified types from the original plan are not
   re-checked. If this incremental pass triggers a further disposition (a new
   task's Consumes entry is also unreachable), that disposition is processed
   immediately: its new content goes through the same incremental 7–8 check.
   This is bounded in practice — each disposition typically adds 1–2 tasks,
   and cascading dispositions are rare.

2. **Steps 9–12 on the full updated plan.** After all disposition-introduced
   content has been verified (steps 7–8 converge), re-run steps 9–12 against
   the complete updated plan. The disposition can invalidate:
   - Step 9: new types change coherence (ownership, duplication, tier tension)
   - Step 10: new Produces entries change the Produces/Discovery pairing
   - Step 11: changed task targets may touch files with connection points
   - Step 12: new types may belong to a different repo, changing Repo Responsibilities

**Step 9 → step 8 backward ripple.** Step 9 (architectural coherence) during
the ripple may determine that a type should live in a different repo. This is
captured as a design decision per §5 — it does not silently move the type.
The plan retains the type where the disposition placed it; the decision records
the coherence concern. If the user acts on the decision and relocates the type,
that is a plan revision triggering a fresh self-review pass (steps 6–12 from
the top). Within a single ripple pass, step 9's decisions do not invalidate
step 8's reachability conclusions for the plan as currently written.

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

**Fallback when no grounding model exists.** When writing-plans runs without a
prior brainstorming session (legitimate — users can invoke writing-plans
directly), no grounding model exists in `$WORKSPACE/specs/<branch>/codebase-model.md`.
Each check degrades separately and explicitly:

- **Ownership check:** Use CLAUDE.md tier declarations and repo responsibility
  descriptions directly. No grounding model dependency — this check is unchanged.
- **Duplication scan:** Fall back to live IDE SPI discovery using the §1
  convention-based discovery rules (`ide_find_symbol` on SPI package patterns).
  Warn explicitly: "No codebase model — SPI duplication scan using live IDE
  (convention-based discovery only). Run brainstorming for a comprehensive scan."
  If IDE is also unavailable: "No codebase model and IDE unavailable — SPI
  duplication scan skipped. Run brainstorming with IDE before writing-plans for
  full composition safety." This path never passes silently.
- **Tension detection:** Use CLAUDE.md tier declarations directly. The grounding
  model's dependency edges are unavailable; only declared coupling constraints in
  CLAUDE.md can be checked, not runtime-discovered couplings.

The fallback emits explicit warnings so the plan reader knows which checks ran at
reduced fidelity. Step 8 (dependency reachability) has an independent fallback
("live IDE if no model") — step 9's fallback is distinct and covers the coherence
checks only.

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

**Backward-compatibility with pre-Phase-2 plans.** Plans produced before Phase 2
lands lack `Interfaces` blocks in task entries and the `**Repos:**` header field.
The composition checklist detects pre-Phase-2 plans by the absence of any
`Interfaces` blocks in plan tasks. When detected, the reviewer emits a single
warning — "Plan predates Phase 2 composition format — Interfaces-based checks
(wiring completeness, connection preservation, dependency reachability) skipped"
— and skips those checks. The `**Repos:**` field absence similarly triggers a
warning and skips the Repo Responsibilities check rather than a defect report.
Non-Interfaces checks (test level coverage, system verification, circular builds,
code block accuracy) run regardless of plan format version.

This prevents false defect reports on legacy plans during the transition period.
Plans produced after Phase 2 lands will have `Interfaces` blocks; absence of these
blocks is a reliable format-version signal without requiring an explicit
`Format-Version` field in plan files.

### Authoring-review pairing

Each authoring check has a corresponding review pass. The "Review" column
spans two distinct review tools — design-review (spec-level) and
plan-reviewer (plan-level). The tool is named explicitly in each row.

| Authoring (first pass) | Review (second pass) | Review tool |
|------------------------|---------------------|-------------|
| Grounding model built | Structure: verify graph is complete | design-review |
| Disposition recorded | Coherence: verify every friction has a disposition | design-review |
| Reachability verified | Structure: independently verify claims | design-review |
| Circularity checked | Structure: independently walk the graph | design-review |
| Composition ratio OK | Composition checklist: verify ratio and wiring | plan-reviewer |
| Code blocks verified | Composition checklist: independently verify types | plan-reviewer |
| Connections preserved | Composition checklist: verify no tasks remove connection points without verification | plan-reviewer |
| Test level coverage | Composition checklist: verify coverage per level | plan-reviewer |

**Dimension taxonomy.** Structure, Coherence, and Robustness are existing
dimensions in design-review/SKILL.md. The Composition checklist is new —
added by this spec to plan-document-reviewer-prompt.md (the plan-reviewer,
not design-review). It is not a design-review dimension; it is a
plan-reviewer section. The pairing table above reflects this: the first
four rows are design-review dimensions; the last four are plan-reviewer
composition checks.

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
work that won't be done in the current session, it does two things:

1. **Conversation-inline entry** — appends a structured block in the
   conversation for session-level visibility and the session-end guard:

   ```
   **Deferred:** <description>
   Type: issue | garden
   Repo: <target repo>
   Filed: no
   ```

2. **Workspace-file entry** — appends the same structured block to
   `$WORKSPACE/specs/<branch>/deferred-items.md`. This file is the
   persistent store that survives session crashes. If the file does not
   exist, the skill creates it with a `# Deferred Items` header.

Both writes happen at the same time, at the point of deferral. The
conversation-inline entry provides session-local visibility — the user
can see deferred items in context as they accumulate during the session.
The workspace-file entry is the authoritative record for both the
session-end guard (which scans workspace files, not conversation context)
and crash recovery (which scans workspace files in a fresh session).
Conversation context may be compressed mid-session; the workspace file
is never compressed.

When the item is subsequently filed (GitHub issue or garden entry), both
locations are updated: `Filed: yes | <issue-number or garden-ref>`.
The workspace-file entry is the durable record; the conversation-inline
entry is the session-local record.

### Session-end guard

New check in handover and work-end: scan `$WORKSPACE/specs/<branch>/deferred-items.md`
for `Filed: no` entries. The workspace file is the authoritative record — the guard
does not rely on conversation context, which may have been compressed mid-session and
no longer contains earlier structured entries as literal blocks. For each unresolved
entry, prompt: "This was deferred but not filed — file or dismiss?" A dismiss decision
requires explicit rationale recorded inline.

This replaces keyword scanning against free conversation text. The
advantages: (1) deferral is recorded at point of occurrence, with full
context, not reconstructed; (2) the workspace-file format survives conversation
compression — the workspace file is never compressed, so a `Filed: no` entry
in the workspace file cannot be lost the way an offhand "we can skip that"
can; (3) no false positives from code comments or spec text that happen to
contain the word "deferred."

**Session crash recovery.** The session-end guard fires in handover and
work-end. If the session crashes before either runs (network disconnect,
context limit hit without intentional wrap), neither guard fires. This is
the most common loss scenario for untracked findings.

Recovery path: `work-resume` scans the workspace artifacts
(`$WORKSPACE/specs/<branch>/`) for structured `Filed: no` entries whenever
a new session starts on the same branch. If any are found, it surfaces them
before resuming work: "Unfiled deferred items found from prior session — file
or dismiss?" This scan is cheap (grep over workspace markdown files) and
happens before any other work-resume step.

The guard running in a fresh session catches what a crashed session could not.
"Mentioned in conversation" items that weren't structured as `Filed: no` entries
remain unrecoverable after crash — this is the residual gap the per-skill
additions (§7) are designed to close by enforcing structured deferral at the
point of occurrence rather than relying on session-end reconstruction.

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

- **IntelliJ gate (scale-conditional)** — hard gate for M+ work; XS/S brainstorming continues without IDE, with IDE-dependent steps omitted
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

- **Friction handling** — make a ruling (apply local workaround), record the deviation in the execution ledger, file a GitHub issue for the proper fix. No interactive pause — consistent with "Rulings, not stalls" (§2).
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
  writing-plans steps 7–8 (M+ scale); XS/S brainstorming and writing-plans
  continue if IDE unavailable — brainstorming omits IDE-dependent steps,
  writing-plans steps 7–8 degrade to `[UNVERIFIED]` annotations (see §4)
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

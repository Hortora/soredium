# Friction Disposition Prompt

Shared prompt section for friction detection and disposition. Included
verbatim by brainstorming (inline during design decisions) and
writing-plans (self-review step 8). Executing-plans has its own ruling
variant — it does not use this prompt.

## Friction Checks

When a design decision composes types across module or repo boundaries,
query the codebase grounding model. Run all four checks:

### 1. Reachability

Can the consuming module reach the consumed type? Distinguish composition
patterns using the Dependency Graph's `Scope` column:

- **Direct import (compile-scope):** The type's module must be a
  compile-scope dependency (direct or transitive) of the consuming module.
  If not, that's friction.
- **CDI @Inject of interface:** The *interface* (SPI/API) type must be
  compile-scope reachable. The *implementation* need not be — CDI container
  discovery is runtime-scope by design. Friction fires only when the
  interface the consuming code types against is not compile-scope reachable.
- **Service-loader:** Reachability passes when the service interface is
  compile-scope reachable; implementations are discovered via
  `META-INF/services` at runtime with no direct dependency required.

Friction fires when the **interface** the consumer codes against is
unreachable at compile-scope.

### 2. Circularity

Does this new dependency edge create a cycle? Walk the graph including both
existing and proposed edges. Check at both module level (within a repo)
and repo level (across repos). A cycle at either level is friction.

### 3. Tier Violation

Does this dependency violate the tier ordering? A module at tier N depending
on a module at tier N+1 or higher is a violation. Only applies when tiers
are declared in the grounding model.

### 4. Duplication

Does a similar SPI or capability already exist elsewhere? Search the
model's SPI inventory for interfaces with similar names or responsibilities.
If a match is found, the user must acknowledge: reuse, extend, or
intentionally replace.

## Disposition Options

When friction is found, present three options inline:

```
Design friction: `<Type>` (<module>) is not reachable from <consumer>
(only <available-dep> is a dependency).

- (Recommended) Upstream fix: <what to add/change upstream>.
  <impact assessment>. Cost: <effort>.
- Local workaround: <what to do locally>.
  <consequence — drift, duplication, coupling>.
- Accept as-is: This coupling is intentional and acknowledged. Captured in
  decisions.md as an accepted tradeoff with rationale.
```

"Accept as-is" is not a silent bypass — it still requires a decisions.md
entry documenting the rationale. It covers intentional design choices
(e.g., a deliberate circular dependency managed by a separate abstraction,
or an explicitly carved-out tier violation).

## Stage-Aware Recommendations

| Stage | Default recommendation |
|-------|----------------------|
| pre-release | Upstream fix. Breaking changes are free. |
| released, additive change | Upstream fix. Non-breaking, low risk. |
| released, breaking change | Present trade-offs. Never silently choose local. |

The stage reads from the **target repo's** CLAUDE.md `**Stage:**` field (the
repo where the upstream fix or new SPI would land).

### Stage Resolution Rules

1. **Missing field:** Default to `pre-release`.
2. **Non-standard value:**
   - `alpha`, `beta`, `dev`, `internal` → `pre-release`
   - `GA`, `stable`, `production`, `v1+` → `released`
   - Unrecognised → `pre-release`, log warning.
3. **Multi-repo design:** Look up stage per *target repo*, not per consuming
   repo. Each friction point is assessed independently based on where the
   fix would live.

The user always sees all options regardless of stage — stage affects the
recommendation, not the visibility.

## Recording

Each disposition is captured in `decisions.md` using the existing D<N>
format, with a mandatory `**Type:** disposition` field:

```markdown
### D<N> — <Type> <friction kind>

**Type:** disposition
**Choice:** <selected option>
**Alternatives:** <other options>
**Rationale:** <why this choice>
**Status:** OPEN → issue:<repo>#<number> filed
```

If upstream is chosen, file a GitHub issue on the target repo immediately
and reference it in the Status field.

### Issue Filing Failure

If `gh issue create` fails, record explicitly:

```markdown
**Status:** OPEN → ISSUE_PENDING — filing failed: <error message>
```

`writing-plans` checks for `ISSUE_PENDING` status when loading
decisions.md. On finding any, it prompts to retry filing before consuming
the decision. The decision is not consumed until the issue is filed or the
user explicitly dismisses the prerequisite (with rationale recorded inline).

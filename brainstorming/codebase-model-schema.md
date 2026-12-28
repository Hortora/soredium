# Codebase Model Schema

Reference document for the codebase grounding model. The model is built
during brainstorming and consumed by writing-plans and design-review.

## Format

Markdown document at `$WORKSPACE/specs/<branch>/codebase-model.md`.

### Header Fields

| Field | Required | Values | Purpose |
|-------|----------|--------|---------|
| Built | Yes | ISO-8601 timestamp | When the model was built |
| Format-Version | Yes | Integer (current: 1) | Schema version for forward compat |
| Status | Yes | BUILDING, COMPLETE | Integrity marker |
| Scope | Yes | Comma-separated repo/module names | What the model covers |
| Repo-SHAs | Yes | YAML-style key:value per repo | Staleness detection |

### Required Sections

All four sections must be present, even if empty (headers + table headers, zero data rows).

#### Dependency Graph

| Column | Type | Description |
|--------|------|-------------|
| From | module/repo name | The depending module |
| To | module/repo name | The depended-on module |
| Scope | compile, test, provided, runtime | Dependency scope |
| Source | pom.xml, package.json, go.mod | Where the edge was discovered |

#### Tier Assignments

| Column | Type | Description |
|--------|------|-------------|
| Repo/Module | name | The module or repo |
| Tier | string | Architectural tier (e.g., Foundation, Integration) |
| Source | CLAUDE.md, SOURCES.md, user | Where the tier was declared |

Empty when no tier structure is declared. Not an error.

#### Package Structure

Subsection per module with bullet-list packages and their responsibilities.

#### SPI Inventory

| Column | Type | Description |
|--------|------|-------------|
| SPI | interface name | The SPI/interface type |
| Module | module name | Where it lives |
| Package | FQN | Full package path |
| Discovery | mechanism | How it was found (annotation, package convention, naming) |

### SPI Discovery Conventions

| Language | Mechanism |
|----------|-----------|
| Java/Kotlin | Packages `*.spi.*`, `*.api.*`, `*.contract.*`; names `*SPI`, `*Service`, `*Provider`, `*Registry`; `@SPI` annotation |
| TypeScript | Exported interfaces from barrel files; names `I*Service`, `*Provider`; `// @spi` JSDoc; `entry_points` in package.json |
| Python | `abc.ABC` subclasses; `Protocol` classes; `entry_points` in pyproject.toml; names `*Service`, `*Provider` |
| Go | Interface types in `*iface`, `*contract`, `*port` packages; names `*Service`, `*Provider` |

SPI identification uses conventions only, not LLM judgment.

### Consuming Skill Contract

- `Status: COMPLETE` is the hard gate
- Sections present but empty = "not applicable" (normal)
- Sections structurally missing = logged warning, treated as empty
- Unknown Format-Version = prompt for rebuild
- Stale detection = compare Repo-SHAs against current HEAD

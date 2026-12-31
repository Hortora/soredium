# Soredium Protocols

Standing rules and principles for the soredium skill collection and garden tooling.

## Validation

| File | Summary | Applies to |
|------|---------|------------|
| [validate-schema-vs-validate-pr.md](validate-schema-vs-validate-pr.md) | GE frontmatter validation belongs in validate_pr.py, not validate_schema.py | soredium scripts; validation issues and PRs |

## Taxonomy

| File | Summary | Applies to |
|------|---------|------------|
| [taxonomy-values-reflect-content-character.md](taxonomy-values-reflect-content-character.md) | Subtype values must match content character, not naming convention tidiness | Any taxonomy value additions or renames |
| [taxonomy-rename-idempotent-script.md](taxonomy-rename-idempotent-script.md) | Taxonomy renames require a permanent idempotent cleanup script in scripts/ | Any frontmatter taxonomy value changes across repos |

## write-content Skill

| File | Summary | Applies to |
|------|---------|------------|
| [write-content-three-layer-taxonomy.md](write-content-three-layer-taxonomy.md) | form files carry what/why only; mode files carry how; voice files carry register and anti-slop | write-content/forms/, modes/, voice/ |

## Verification

| File | Summary | Applies to |
|------|---------|------------|
| [evidence-before-claims.md](evidence-before-claims.md) | Run the command, read the output, THEN claim the result — at every completion boundary | Any completion claim: commits, PRs, task completion, agent delegation |

## Pipeline Infrastructure

| File | Summary | Applies to |
|------|---------|------------|
| [git-util-single-source.md](git-util-single-source.md) | Pipeline git operations must use project/git_util.py — no local helpers | Any Python file in work-end/, verification/, or project/ that runs git commands |

## Skill Architecture

| File | Summary | Applies to |
|------|---------|------------|
| [externalised-scripts-require-tests.md](externalised-scripts-require-tests.md) | Scripts and their pytest tests must be committed together — no script merges without tests | Any .py script added to a skill directory |
| [skill-md-minimal-orchestrator-loop.md](skill-md-minimal-orchestrator-loop.md) | SKILL.md for orchestrated skills: loop + dispatch table only, handlers in lazy-loaded files | work-end, handover, future orchestrated skills |

## Lifecycle, Queues and Records

| File | Summary | Applies to |
|------|---------|------------|
| [a-read-never-writes.md](a-read-never-writes.md) | Reading the queue, detecting state and resolving context change no file; migrations are explicit and say what they did | read_queue, work_state, ctx, any show/status/detect command |
| [one-queue-per-area-never-synced.md](one-queue-per-area-never-synced.md) | One plan per slot, clone or canonical workspace, at one fixed place, never synced; only queue_path.queue_dir decides where it is | Every script that reads, writes, commits or names a queue file |
| [the-script-that-acts-records-it.md](the-script-that-acts-records-it.md) | Lifecycle actions are recorded through worktrace by the script that performs them; recording never fails the action | Any script that lands, publishes, promotes, closes, pauses, resumes or archives |
| [issue-references-are-always-qualified.md](issue-references-are-always-qualified.md) | Issue references are owner/repo#N everywhere, never a bare number | Stored fields, markers, records, script arguments, commit trailers |

## Testing

| File | Summary | Applies to |
|------|---------|------------|
| [a-test-must-fail-with-the-rule-removed.md](a-test-must-fail-with-the-rule-removed.md) | Break the rule on purpose and see the test fail; hand the code what a real caller would | New tests for routing, location and guard rules |

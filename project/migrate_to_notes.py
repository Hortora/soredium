#!/usr/bin/env python3
"""Migrate a permanent clone or canonical repo to the notes store model.

Usage:
    python3 project/migrate_to_notes.py <project-path> [--dry-run]

Steps:
    1. Activate notes store (.notes/ worktree on orphan notes branch)
    2. Copy queue from current location into .notes/.queue
    3. Remove wksp symlink from project clone (topology falls to single-repo)
    4. Remove .queue-root from clone root (queue_io uses .notes/)

Non-destructive: the original queue file and workspace clone stay on disk.
"""

import sys
from pathlib import Path

_project_dir = Path(__file__).resolve().parent
if str(_project_dir) not in sys.path:
    sys.path.insert(0, str(_project_dir))


def _untrack_plan(project: Path, dry_run: bool) -> list[str]:
    """Untrack .plan from git and ensure .gitignore coverage."""
    import subprocess
    actions: list[str] = []
    needs_commit = False

    tracked = subprocess.run(
        ["git", "-C", str(project), "ls-files", ".plan"],
        capture_output=True, text=True,
    )
    is_tracked = tracked.returncode == 0 and tracked.stdout.strip()
    if is_tracked:
        if dry_run:
            actions.append("WOULD untrack .plan from git index (git rm --cached)")
        else:
            result = subprocess.run(
                ["git", "-C", str(project), "rm", "--cached", "-q", ".plan"],
                capture_output=True, text=True,
            )
            if result.returncode == 0:
                actions.append("untracked .plan from git index")
                needs_commit = True
            else:
                actions.append(f"WARNING: git rm --cached .plan failed: {result.stderr.strip()}")
    else:
        actions.append(".plan not tracked in git (already clean)")

    gitignore = project / ".gitignore"
    gitignore_has_plan = False
    if gitignore.exists():
        for line in gitignore.read_text().splitlines():
            if line.strip() == ".plan":
                gitignore_has_plan = True
                break
    if not gitignore_has_plan:
        if dry_run:
            actions.append("WOULD add .plan to .gitignore")
        else:
            existing = gitignore.read_text() if gitignore.exists() else ""
            with open(gitignore, "a") as f:
                if existing and not existing.endswith("\n"):
                    f.write("\n")
                f.write(".plan\n")
            subprocess.run(
                ["git", "-C", str(project), "add", ".gitignore"],
                capture_output=True, text=True,
            )
            actions.append("added .plan to .gitignore")
            needs_commit = True
    else:
        actions.append(".plan already in .gitignore")

    if needs_commit and not dry_run:
        subprocess.run(
            ["git", "-C", str(project), "commit", "-m",
             "chore: untrack .plan — queue lives on notes branch"],
            capture_output=True, text=True,
        )

    return actions


def migrate(project: Path, dry_run: bool = False) -> list[str]:
    """Migrate project to notes store model. Returns list of actions taken."""
    from notes_store import NotesStore
    from queue_io import queue_dir, ROOT_QUEUE_MARKER

    actions: list[str] = []
    project = project.resolve()

    if not (project / ".git").exists():
        return [f"ERROR: {project} is not a git repository"]

    store = NotesStore(project)

    # Step 1: activate notes store
    if store.available:
        actions.append(f"notes store already active at {store.path}")
    elif dry_run:
        actions.append(f"WOULD create notes store at {project / '.notes'}")
    else:
        store.ensure()
        actions.append(f"created notes store at {store.path}")

    # Step 2: find and copy queue
    clone_root = project.parent
    queue_sources = []
    if (clone_root / ROOT_QUEUE_MARKER).exists():
        for name in (".plan", ".queue"):
            if (clone_root / name).exists():
                queue_sources.append(clone_root / name)
                break
    wksp_sym = project / "wksp"
    if wksp_sym.is_symlink() and wksp_sym.exists():
        ws = wksp_sym.resolve()
        if (ws / ".plan").exists():
            queue_sources.append(ws / ".plan")
        elif (ws / ".queue").exists():
            queue_sources.append(ws / ".queue")
    if (project / ".plan").exists():
        queue_sources.append(project / ".plan")
    elif (project / ".queue").exists():
        queue_sources.append(project / ".queue")

    notes_plan = store.path / ".plan" if store.available else project / ".notes" / ".plan"
    if notes_plan.exists():
        actions.append(f"queue already in notes store at {notes_plan}")
    elif queue_sources:
        source = queue_sources[0]
        content = source.read_text()
        if dry_run:
            actions.append(f"WOULD copy queue from {source} to .notes/.plan ({len(content)} bytes)")
        else:
            store.write(".plan", content, "migrate queue to notes store")
            actions.append(f"copied queue from {source} to .notes/.plan")
    else:
        actions.append("no queue found to migrate")

    # Step 2b: untrack .plan from git index (prevents rebase conflicts on code branches)
    actions.extend(_untrack_plan(project, dry_run))

    # Step 3: remove wksp symlink
    wksp_sym = project / "wksp"
    if wksp_sym.is_symlink():
        target = wksp_sym.resolve()
        if dry_run:
            actions.append(f"WOULD remove wksp symlink ({wksp_sym} -> {target})")
        else:
            wksp_sym.unlink()
            actions.append(f"removed wksp symlink (was -> {target})")
    else:
        actions.append("no wksp symlink to remove")

    # Step 4: remove .queue-root from clone root
    queue_root_marker = clone_root / ROOT_QUEUE_MARKER
    if queue_root_marker.exists():
        if dry_run:
            actions.append(f"WOULD remove {queue_root_marker}")
        else:
            queue_root_marker.unlink()
            actions.append(f"removed {queue_root_marker}")
    else:
        actions.append("no .queue-root marker to remove")

    # Step 5: copy pause stack if present
    for source_dir in [clone_root, project]:
        pause_stack = source_dir / ".pause-stack"
        if pause_stack.exists():
            notes_pause = store.path / ".pause-stack" if store.available else project / ".notes" / ".pause-stack"
            if notes_pause.exists():
                actions.append(f"pause stack already in notes store")
                break
            content = pause_stack.read_text()
            if dry_run:
                actions.append(f"WOULD copy pause stack from {pause_stack} to .notes/.pause-stack")
            else:
                store.write(".pause-stack", content, "migrate pause stack to notes store")
                actions.append(f"copied pause stack from {pause_stack}")
            break

    # Step 6: update CLAUDE.md — remove wksp references, add .notes/ note
    claude_md = project / "CLAUDE.md"
    if claude_md.exists():
        actions.extend(_update_claude_md(claude_md, dry_run))

    return actions


def _update_claude_md(claude_md: Path, dry_run: bool) -> list[str]:
    """Remove wksp/ references from CLAUDE.md and add .notes/ workspace note."""
    import re
    actions = []
    content = claude_md.read_text()
    original = content

    # Replace wksp/ path references
    content = content.replace("`wksp/`", "`.notes/`")
    content = content.replace("wksp/", ".notes/")
    content = re.sub(
        r"\*\*Workspace:\*\*\s*`.notes/`",
        "**Workspace state:** `.notes/` (notes store)",
        content,
    )

    # Replace companion workspace instructions
    content = re.sub(
        r"Convention: `proj/` in workspace reaches the project repo; "
        r"`.notes/` in the project repo reaches the workspace\.",
        "Workspace state (queue, plans, work notes) lives in `.notes/` — "
        "a git worktree on an orphan `notes` branch, independent of code branches.",
        content,
    )

    # Replace two-repo git discipline
    content = re.sub(
        r"Two git repositories are active in every session:.*?"
        r"(?=\n##|\n---|\Z)",
        "Workspace state lives in `.notes/` (orphan `notes` branch). "
        "Code lives on `main` or feature branches. They never interact.\n",
        content,
        flags=re.DOTALL,
    )

    if content != original:
        if dry_run:
            actions.append("WOULD update CLAUDE.md (remove wksp refs, add .notes/ note)")
        else:
            claude_md.write_text(content)
            actions.append("updated CLAUDE.md (removed wksp refs, added .notes/ note)")
    else:
        actions.append("CLAUDE.md has no wksp references to update")

    return actions


def migrate_slot(slot_dir: Path, dry_run: bool = False) -> list[str]:
    """Migrate an existing slot to new format (coordination repo at root).

    Steps:
    1. git init at slot root (if not already)
    2. Write .gitignore for project clone dirs
    3. Remove wksp symlinks from project clones
    4. Remove wksp/ directory reference (leave on disk, gitignored)
    5. Commit .slot, .queue, .gitignore to coordination repo
    """
    import subprocess

    actions: list[str] = []
    slot_dir = slot_dir.resolve()

    if not (slot_dir / ".slot").exists():
        return [f"ERROR: {slot_dir} has no .slot file"]

    # Step 1: git init at slot root
    is_repo = (slot_dir / ".git").exists()
    if is_repo:
        actions.append("slot root already a git repo")
    elif dry_run:
        actions.append("WOULD git init at slot root")
    else:
        subprocess.run(["git", "init", "-q", str(slot_dir)],
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(slot_dir), "config", "user.email", "slot@soredium.local"],
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(slot_dir), "config", "user.name", "Slot"],
                       capture_output=True, text=True)
        actions.append("git init at slot root")

    # Step 2: .gitignore for project clone dirs and wksp
    repo_dirs = [d.name for d in sorted(slot_dir.iterdir())
                 if d.is_dir() and (d / ".git").exists() and d.name != ".git"]
    ignore_lines = [f"/{d}" for d in repo_dirs]
    if (slot_dir / "wksp").is_dir():
        ignore_lines.append("/wksp")
    ignore_lines += ["/.m2", "/mvn", "/mvnw", "/mvnw.cmd", ".DS_Store"]

    gitignore = slot_dir / ".gitignore"
    if gitignore.exists():
        actions.append(f".gitignore already exists")
    elif dry_run:
        actions.append(f"WOULD write .gitignore ({len(ignore_lines)} entries)")
    else:
        gitignore.write_text("\n".join(ignore_lines) + "\n")
        actions.append(f"wrote .gitignore ({len(ignore_lines)} entries)")

    # Step 3: remove wksp symlinks from project clones
    for d in sorted(slot_dir.iterdir()):
        if not d.is_dir() or not (d / ".git").exists():
            continue
        wksp_sym = d / "wksp"
        if wksp_sym.is_symlink():
            if dry_run:
                actions.append(f"WOULD remove {d.name}/wksp symlink")
            else:
                wksp_sym.unlink()
                actions.append(f"removed {d.name}/wksp symlink")

    # Step 4: disable old wksp/ so topology doesn't find it
    wksp_dir = slot_dir / "wksp"
    wksp_marker = wksp_dir / ".workspace"
    if wksp_marker.exists():
        if dry_run:
            actions.append(f"WOULD remove wksp/.workspace marker")
        else:
            wksp_marker.unlink()
            actions.append("removed wksp/.workspace marker")
    wksp_claude = wksp_dir / "CLAUDE.md"
    if wksp_claude.exists():
        if dry_run:
            actions.append(f"WOULD rename wksp/CLAUDE.md → .old")
        else:
            wksp_claude.rename(wksp_dir / "CLAUDE.md.old")
            actions.append("renamed wksp/CLAUDE.md → .old")

    # Step 5: commit coordination files
    if not dry_run and not is_repo:
        to_add = [f for f in [".slot", ".queue", ".queue-root", ".gitignore", ".pause-stack"]
                  if (slot_dir / f).exists()]
        if to_add:
            subprocess.run(["git", "-C", str(slot_dir), "add", "--"] + to_add,
                           capture_output=True, text=True)
            subprocess.run(["git", "-C", str(slot_dir), "commit", "-q",
                            "-m", "chore: initialize slot coordination repo"],
                           capture_output=True, text=True)
            actions.append(f"committed {', '.join(to_add)} to coordination repo")

    return actions


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: migrate_to_notes.py <path> [--dry-run] [--slot]", file=sys.stderr)
        return 1

    target = Path(sys.argv[1]).resolve()
    dry_run = "--dry-run" in sys.argv
    is_slot = "--slot" in sys.argv

    if dry_run:
        print("DRY RUN — no changes will be made\n")

    if is_slot:
        actions = migrate_slot(target, dry_run=dry_run)
    else:
        actions = migrate(target, dry_run=dry_run)

    for action in actions:
        print(f"  {action}")

    if any(a.startswith("ERROR") for a in actions):
        return 1

    if not dry_run:
        label = "slot" if is_slot else "project"
        print(f"\n{label.title()} migration complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

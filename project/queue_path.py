"""Path resolution for .plan files.

Single authority for where the queue lives. Every reader and writer
goes through queue_dir() — no script builds the path itself.

Extracted from queue_io.py to break a circular import between
queue_io (facade) and plan_manager (parser).
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Optional


ROOT_QUEUE_MARKER = ".plan-root"
ACTIVE_SLUG_FILE = ".active-slug"

_log = logging.getLogger(__name__)


def _has_notes_store(workspace: Path) -> bool:
    """True if workspace has a .notes/ worktree on the notes branch."""
    from notes_store import NotesStore
    return NotesStore(workspace).available


def _is_git_repo(path: Path) -> bool:
    """True if path is inside a git working tree."""
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def _ensure_notes_for_git_repo(workspace: Path) -> Optional[Path]:
    """Auto-provision a .notes worktree for a git repo.

    Returns .notes path or None on failure.  This is the primary defense
    against .plan being committed to project repos: the queue goes to an
    orphan branch that is never pushed.
    """
    if not _is_git_repo(workspace):
        return None
    from notes_store import NotesStore
    try:
        store = NotesStore(workspace)
        store.ensure()
        return store.path
    except Exception as exc:
        _log.warning("failed to provision notes store for %s: %s", workspace, exc)
        return None


def _migrate_plan_to_notes(workspace: Path) -> bool:
    """Move .plan from workspace root to .notes and commit it."""
    plan_at_root = workspace / ".plan"
    if not plan_at_root.is_file():
        return False
    content = plan_at_root.read_text()
    from notes_store import NotesStore
    store = NotesStore(workspace)
    if not store.available:
        return False
    store.write(".plan", content, "migrate .plan from project root")
    plan_at_root.unlink()
    return True


def area_root(path: Path) -> Optional[Path]:
    """The slot or clone directory `path` is, or sits directly inside."""
    path = Path(path).resolve()
    for candidate in (path, path.parent):
        if (candidate / ".slot").is_file():
            return candidate
    return None


def root_queue_area(path: Path) -> Optional[Path]:
    """The slot or clone whose root queue serves `path`; None when it has none.

    Only an area carrying the marker file uses its root queue (#577). Without
    the marker a slot behaves as it always has.
    """
    area = area_root(path)
    return area if area is not None and (area / ROOT_QUEUE_MARKER).is_file() else None


def _workspace_of(path: Path) -> Path:
    """Resolve the workspace that owns the queue for `path`.

    Three forms: `.notes` itself → its parent; a project with a `wksp`
    symlink → the workspace it points to; anything else → itself.
    """
    if path.name == ".notes":
        return path.parent
    wksp = path / "wksp"
    if wksp.is_symlink():
        return wksp.resolve()
    return path


def active_slug(workspace: Path) -> Optional[str]:
    """Read the active queue slug for a workspace. None when no slug is set."""
    notes = workspace / ".notes"
    pointer = notes / ACTIVE_SLUG_FILE
    if pointer.is_file():
        slug = pointer.read_text().strip()
        return slug if slug else None
    return None


def set_active_slug(workspace: Path, slug: str) -> None:
    """Write the active queue slug pointer."""
    notes = workspace / ".notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / ACTIVE_SLUG_FILE).write_text(slug + "\n")


def _resolve_slug_dir(notes: Path, workspace: Path) -> Optional[Path]:
    """If an active slug is set and its directory exists with a .plan, return it."""
    slug = active_slug(workspace)
    if slug is None:
        return None
    slug_dir = notes / "queue" / slug
    if slug_dir.is_dir() and (slug_dir / ".plan").is_file():
        return slug_dir
    return None


def _extract_branch_from_plan(content: str) -> Optional[str]:
    """Extract the branch: field from a .plan file's ## State section."""
    in_state = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped == "## State":
            in_state = True
            continue
        if in_state and stripped.startswith("## "):
            break
        if in_state and stripped.startswith("branch:"):
            val = stripped.split(":", 1)[1].strip()
            return val if val else None
    return None


def migrate_flat_plan_to_slug(workspace: Path) -> bool:
    """Move flat .notes/.plan into queue/<slug>/.plan and set the active slug.

    The slug is derived from the ``branch:`` field in ``.plan``'s ``## State``.
    Returns True when a migration happened.  Skipped when no flat plan exists
    or an active slug is already set.
    """
    notes = workspace / ".notes"
    flat_plan = notes / ".plan"
    if not flat_plan.is_file():
        return False
    if active_slug(workspace) is not None:
        return False
    content = flat_plan.read_text()
    slug = _extract_branch_from_plan(content)
    if not slug:
        return False
    slug_dir = notes / "queue" / slug
    slug_dir.mkdir(parents=True, exist_ok=True)
    (slug_dir / ".plan").write_text(content)
    set_active_slug(workspace, slug)
    flat_plan.unlink()
    return True


def _queue_fallback_dir(workspace: Path, qdir: Path) -> Path:
    """Where an older `.queue` is looked for as fallback: beside the plan, except
    that a workspace using `.notes` keeps any old `.queue` in the workspace itself."""
    return workspace if qdir.name == ".notes" else qdir


def queue_dir(workspace: Path) -> Path:
    """The one directory that holds the queue for work at `workspace`.

    Pure — never creates directories or branches.  Write paths should use
    queue_dir_ensure() which provisions .notes for git repos.

    Resolution order:
    0. active slug → ``.notes/queue/<slug>/`` when the slug dir has a ``.plan``.
    1. slot/clone with ``.plan-root`` marker → area root (or its ``.notes``).
       Also checks slug resolution within the area's ``.notes``.
    2. ``.notes`` worktree with an existing plan → ``.notes``.
    3. workspace with ``.plan`` or ``.queue`` on disk → workspace.
    4. ``.notes`` worktree with no plan → ``.notes``.
    5. fallback → workspace.
    """
    workspace = _workspace_of(Path(workspace))
    area = root_queue_area(workspace)
    if area is not None:
        area_notes = area / ".notes"
        if _has_notes_store(area):
            slug_dir = _resolve_slug_dir(area_notes, area)
            if slug_dir is not None:
                return slug_dir
            if (area_notes / ".plan").is_file():
                return area_notes
        return area
    notes = workspace / ".notes"
    if notes.is_dir() and _has_notes_store(workspace):
        slug_dir = _resolve_slug_dir(notes, workspace)
        if slug_dir is not None:
            return slug_dir
    # .queue checks are migration fallbacks — read_queue() cleans them up on contact
    if ((notes / ".plan").is_file() or (notes / ".queue").is_file()) and _has_notes_store(workspace):
        return notes
    if (workspace / ".plan").exists() or (workspace / ".queue").exists():
        return workspace
    if notes.is_dir() and _has_notes_store(workspace):
        return notes
    return workspace


def queue_dir_ensure(workspace: Path) -> Path:
    """Like queue_dir, but provisions .notes for git repos that have no queue yet.

    Use this on write paths (creating a new .plan) to prevent .plan from
    landing in a project root where it would be committed.  Read paths
    should use queue_dir() — which never mutates.

    When a root .plan exists alongside an available notes store, migrates
    it to .notes/.plan automatically — prevents cross-session conflicts
    where one session removes .plan from git and another keeps writing to it.
    """
    workspace = _workspace_of(Path(workspace))
    qdir = queue_dir(workspace)
    if qdir == workspace:
        if (workspace / ".plan").exists() and _has_notes_store(workspace):
            if _migrate_plan_to_notes(workspace):
                notes = workspace / ".notes"
                migrate_flat_plan_to_slug(workspace)
                return notes
        elif not (workspace / ".plan").exists():
            notes_path = _ensure_notes_for_git_repo(workspace)
            if notes_path is not None:
                return notes_path
    return qdir

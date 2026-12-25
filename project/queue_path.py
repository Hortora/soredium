"""Path resolution for .plan files.

Single authority for where the queue lives. Every reader and writer
goes through queue_dir() — no script builds the path itself.

Extracted from queue_io.py to break a circular import between
queue_io (facade) and plan_manager (parser).
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional


ROOT_QUEUE_MARKER = ".plan-root"


def _has_notes_store(workspace: Path) -> bool:
    """True if workspace has a .notes/ worktree on the notes branch."""
    from notes_store import NotesStore
    return NotesStore(workspace).available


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


def _queue_fallback_dir(workspace: Path, qdir: Path) -> Path:
    """Where an older `.queue` is looked for as fallback: beside the plan, except
    that a workspace using `.notes` keeps any old `.queue` in the workspace itself."""
    return workspace if qdir.name == ".notes" else qdir


def queue_dir(workspace: Path) -> Path:
    """The one directory that holds the queue for work at `workspace`.

    A queue is local to its area of work and is never synced between areas:

    1. a slot or clone marked as using its root queue: the area root, whichever
       of its directories the caller is in. The `.plan` its workspace clones
       inherited from their repos is not looked at there.
    2. a workspace whose `.notes` worktree already holds a plan: `.notes`.
    3. a workspace that still has its own `.plan` or `.queue`: the workspace.
       An existing plan is never left behind because a worktree appeared;
       it moves to `.notes` only when it is migrated on purpose.
    4. a workspace with a `.notes` worktree and no plan anywhere yet: `.notes`.
    5. otherwise the workspace.
    """
    workspace = _workspace_of(Path(workspace))
    area = root_queue_area(workspace)
    if area is not None:
        area_notes = area / ".notes"
        if (area_notes / ".plan").is_file() and _has_notes_store(area):
            return area_notes
        return area
    notes = workspace / ".notes"
    # .queue checks are migration fallbacks — read_queue() cleans them up on contact
    if ((notes / ".plan").is_file() or (notes / ".queue").is_file()) and _has_notes_store(workspace):
        return notes
    if (workspace / ".plan").exists() or (workspace / ".queue").exists():
        return workspace
    if notes.is_dir() and _has_notes_store(workspace):
        return notes
    return workspace

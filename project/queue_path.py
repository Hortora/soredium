"""Path resolution for .plan files.

Single authority for where the queue lives. Every reader and writer
goes through queue_dir() — no script builds the path itself, and
check_plan_path() refuses a write to any other plan file.

An area of work has one plan at one fixed place: ``.notes/.plan`` where there
is a notes store (#721). An area that still has its plan in the older
``.notes/queue/<slug>/`` keeps being read there until `queue_home.py merge`
moves it; nothing creates a slug folder plan any more.

Extracted from queue_io.py to break a circular import between
queue_io (facade) and plan_manager (parser).
"""
from __future__ import annotations

import logging
import re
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

    Four forms: `.notes` itself → its parent; a permanent clone's directory →
    the project clone inside it, which has the notes store; a project with a
    `wksp` symlink → the workspace it points to; anything else → itself.
    """
    if path.name == ".notes":
        return path.parent
    if (path / ".permanent").is_file() and not (path / ROOT_QUEUE_MARKER).is_file():
        project = path / path.name
        if (project / ".git").exists() and _has_notes_store(project):
            path = project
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


def _resolve_slug_dir(notes: Path, workspace: Path) -> Optional[Path]:
    """If an active slug is set and its directory exists with a .plan, return it."""
    slug = active_slug(workspace)
    if slug is None:
        return None
    slug_dir = notes / "queue" / slug
    if slug_dir.is_dir() and (slug_dir / ".plan").is_file():
        return slug_dir
    return None


def _queue_fallback_dir(workspace: Path, qdir: Path) -> Path:
    """Where an older `.queue` is looked for as fallback: beside the plan, except
    that a workspace using `.notes` keeps any old `.queue` in the workspace itself."""
    return workspace if qdir.name == ".notes" else qdir


def is_unmarked_slot(area: Optional[Path]) -> bool:
    """A numbered slot not yet switched to its root queue (`queue_home.py adopt`)."""
    return (area is not None and not (area / ROOT_QUEUE_MARKER).is_file()
            and not (area / ".permanent").is_file())


def _own_plans(directory: Path) -> list[Path]:
    """The plan files kept in one directory, in every place one has ever lived."""
    return [plan for plan in (directory / ".plan", directory / ".notes" / ".plan",
                              *sorted((directory / ".notes" / "queue").glob("*/.plan")),
                              directory / "design" / ".plan") if plan.is_file()]


def _unmarked_area_dir(workspace: Path) -> Optional[Path]:
    """Where an unmarked area keeps its plan when `workspace` has none itself:
    at the area's root or, asked from the root, in the only clone that has one."""
    area = area_root(workspace)
    if area is None:
        return None
    if (area / ".notes" / ".plan").is_file() and _has_notes_store(area):
        return area / ".notes"
    if (area / ".plan").is_file():
        return area
    if workspace.resolve() != area:
        return None
    homes = {queue_dir(sub).resolve(): queue_dir(sub) for sub in sorted(area.iterdir())
             if sub.is_dir() and not sub.name.startswith(".") and _own_plans(sub)}
    return next(iter(homes.values())) if len(homes) == 1 else None


def queue_dir(workspace: Path) -> Path:
    """The one directory that holds the queue for work at `workspace`.

    Pure — never creates directories or branches.  Write paths should use
    queue_dir_ensure() which provisions .notes for git repos.

    Resolution order:
    0. not converted yet (#721): the active slug's ``.notes/queue/<slug>/.plan``.
    1. slot/clone with ``.plan-root`` marker → area root (or its ``.notes``).
       Also checks slug resolution within the area's ``.notes``.
    2. ``.notes`` worktree with an existing plan → ``.notes``.
    3. workspace with ``.plan`` or ``.queue`` on disk → workspace.
    4. a slot or clone without the marker that has its plan elsewhere: its root,
       or the only clone that has one.
    5. ``.notes`` worktree with no plan → ``.notes``.
    6. fallback → workspace.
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
    # an area whose plan is still in an old .queue file is served from where it is
    if ((notes / ".plan").is_file() or (notes / ".queue").is_file()) and _has_notes_store(workspace):
        return notes
    if (workspace / ".plan").exists() or (workspace / ".queue").exists():
        return workspace
    elsewhere = _unmarked_area_dir(workspace)
    if elsewhere is not None:
        return elsewhere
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
                return workspace / ".notes"
        elif not (workspace / ".plan").exists():
            notes_path = _ensure_notes_for_git_repo(workspace)
            if notes_path is not None:
                return notes_path
    return qdir


class WrongPlanError(ValueError):
    """A write was aimed at a plan file that is not the one its area uses."""

    def __init__(self, given: Path, home: Path):
        super().__init__(f"{given} is not the plan this area uses; the plan in use is {home}")
        self.given, self.home = given, home


def plan_owner(path: Path) -> Path:
    """The workspace or area a plan path, or a directory, belongs to."""
    path = Path(path).absolute()
    if ".notes" in path.parts:
        return Path(*path.parts[:path.parts.index(".notes")])
    if path.name == ".plan" and not path.is_dir():
        path = path.parent
        if path.name == "design":
            path = path.parent
    return path


def check_plan_path(plan_path: Path) -> None:
    """Raise WrongPlanError unless `plan_path` is the plan its area uses.

    An area without a plan yet has nothing to disagree with. Tools used to
    accept any path, so a session that found a leftover file with `find` could
    queue work in it that no command would ever read (#721).
    """
    plan_path = Path(plan_path)
    if plan_path.name != ".plan":
        return
    home = plan_in_use(plan_owner(plan_path))
    if home.is_file() and home.resolve() != plan_path.resolve():
        raise WrongPlanError(plan_path, home)


def follow_moved_plan(plan_path: Path) -> Path:
    """Where the plan is now, when a write moved it from a workspace's root into its
    `.notes` store. A caller that was given the old path may still be using it.

    Only for reading a plan, and for writing back what was read. A caller that
    replaces a whole plan must name the plan in use, or it is refused.
    """
    plan_path = Path(plan_path)
    moved = plan_path.parent / ".notes" / ".plan"
    if plan_path.name == ".plan" and not plan_path.exists() and moved.is_file() \
            and moved.resolve() == plan_in_use(plan_owner(plan_path)).resolve():
        return moved
    return plan_path


def resolve_plan_arg(arg: Path) -> Path:
    """The plan meant by a command-line argument: a slot, clone or workspace
    directory, or the path of the plan itself. Any other plan file is refused."""
    arg = Path(arg)
    if arg.is_dir() or (arg.name == ".plan" and not arg.exists()):
        home = plan_in_use(plan_owner(arg))
        return home if arg.is_dir() or home.is_file() else arg
    check_plan_path(arg)
    return arg


_OPEN_ITEM_RE = re.compile(r"^- \[ \] ", re.M)


def has_open_items(plan: Path) -> bool:
    """Whether a plan file lists unfinished queue items. A file without a
    readable queue section is judged on all of its text."""
    text = plan.read_text(errors="replace")
    found = re.search(r"^## Queue\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return bool(_OPEN_ITEM_RE.search(found.group(1) if found else text))


def _area_plans(workspace: Path) -> list[Path]:
    """Every plan file that belongs to this area, wherever it was left.

    The `.plan` that a slot's clones inherited from their repos is not the
    area's own when the area is marked as using its root queue, and is left out.
    """
    marked = root_queue_area(workspace)
    owners = [marked] if marked else [workspace, area_root(workspace)]
    found: list[Path] = []
    for owner in owners:
        found += [plan for plan in (_own_plans(owner) if owner else []) if plan not in found]
    return found


def plan_in_use(workspace: Path) -> Path:
    """The plan file this area works from, whether or not it exists yet."""
    return queue_dir(_workspace_of(Path(workspace).absolute())) / ".plan"


def has_plan(workspace: Path) -> bool:
    """Whether the area has a queue, also one still in an old `.queue` file."""
    plan = plan_in_use(workspace)
    fallback = _queue_fallback_dir(_workspace_of(Path(workspace).absolute()), plan.parent)
    return plan.is_file() or (plan.parent / ".queue").is_file() or (fallback / ".queue").is_file()


def other_plans(workspace: Path) -> list[Path]:
    """Plan files of this area other than the one in use."""
    workspace = _workspace_of(Path(workspace).absolute())
    used = plan_in_use(workspace).resolve()
    return [plan for plan in _area_plans(workspace) if plan.resolve() != used]


def slot_plans(slot_dir: Path) -> list[Path]:
    """Every plan that may hold a slot's own work. Without the marker that
    includes its clones' plans, where such a slot can keep its queue."""
    slot_dir = Path(slot_dir).absolute()
    found = _area_plans(slot_dir)
    if root_queue_area(slot_dir) is None:
        for sub in sorted(slot_dir.iterdir()):
            if sub.is_dir() and not sub.name.startswith("."):
                found += _own_plans(sub)
    return found


def competing_plans(workspace: Path) -> list[Path]:
    """Other plan files of this area that still list open items (#721)."""
    return [plan for plan in other_plans(workspace) if has_open_items(plan)]

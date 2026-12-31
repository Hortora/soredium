"""Single source of truth for .plan file I/O.

Owns all CRUD operations for the issue queue (stored in ``.plan``). The plan
is never deleted during normal operation — only read and written.

When a workspace has a notes worktree (``.notes/`` on an orphan ``notes``
branch), the plan is read from and written to ``.notes/.plan`` instead of
``workspace/.plan``.  Each write through the notes store is one commit on
the ``notes`` branch.  When no notes worktree exists, behaviour is unchanged.

An old ``.queue`` file is read where it lies when there is no ``.plan``, and is
converted, or set aside as ``.queue.bak``, only by ensure_queue_file().
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class QueueItem:
    ref: str
    title: str
    completed: bool
    active: bool
    # Done but not closed: finished on this branch, close ceremony not yet run.
    done_branch: str = ""
    # Its branch starts from the base branch, not stacked on the item before it.
    from_main: bool = False
    scale: str = ""
    complexity: str = ""


@dataclass
class QueueState:
    branch: str = ""
    issue_repo: str = ""
    status: str = "idle"
    covers: str = ""
    extra_fields: dict[str, str] = field(default_factory=dict)


@dataclass
class Queue:
    items: list[QueueItem] = field(default_factory=list)
    state: QueueState = field(default_factory=QueueState)
    deferred_lines: list[str] = field(default_factory=list)
    sub_task_lines: dict[int, list[str]] = field(default_factory=dict)

    def active_item(self) -> Optional[QueueItem]:
        for item in self.items:
            if item.active:
                return item
        return None

    def complete_active(self) -> None:
        item = self.active_item()
        if item:
            item.completed = True
            item.active = False

    def done_items(self) -> list[QueueItem]:
        """Items finished on a branch and awaiting the close ceremony, in queue order."""
        return [i for i in self.items if i.done_branch and not i.completed]

    def complete(self, ref: str) -> bool:
        """Close one named item. Used once its landing and stamp have succeeded."""
        for item in self.items:
            if item.ref == ref and not item.completed:
                item.completed = True
                item.active = False
                item.done_branch = ""
                return True
        return False

    def _open(self, item: QueueItem) -> bool:
        return not item.completed and not item.active and not item.done_branch

    def has_next(self) -> bool:
        return any(self._open(item) for item in self.items)

    def activate_next(self) -> None:
        if self.active_item() is not None:
            return
        for item in self.items:
            if self._open(item):
                item.active = True
                return

    def set_status(self, status: str) -> None:
        if status not in ("active", "paused", "drained", "idle"):
            raise ValueError(f"invalid status: {status}")
        self.state.status = status


_ITEM_RE = re.compile(
    r"^- \[([ x])\] "
    r"(.+?)(?:\s+← active)?$"
)
_DONE_RE = re.compile(r"\s*(?:←|<-)\s*done on (\S+)")
_FROM_MAIN_RE = re.compile(r"\s*\(from main\)")
_SCALE_RE = re.compile(r"\s*\((XS|S|M|L|XL)/(Low|Med|High)\)")
_REF_TITLE_RE = re.compile(r"^(.+?) — (.+)$")
_SUB_TASK_RE = re.compile(r"^\s+- \[[ x]\] ")


def _parse_item(line: str) -> Optional[QueueItem]:
    m = _ITEM_RE.match(line.strip())
    if not m:
        return None
    completed = m.group(1) == "x"
    active = "← active" in line
    rest = m.group(2).strip()
    if "← active" in rest:
        rest = rest.replace("← active", "").strip()
    done_m = _DONE_RE.search(rest)
    done_branch = done_m.group(1) if done_m and not completed else ""
    rest = _DONE_RE.sub("", rest).strip()
    rest = re.sub(r"\s*\(epic\)\s*", "", rest).strip()
    from_main = bool(_FROM_MAIN_RE.search(rest))
    rest = _FROM_MAIN_RE.sub("", rest).strip()
    sc_m = _SCALE_RE.search(rest)
    scale = sc_m.group(1) if sc_m else ""
    complexity = sc_m.group(2) if sc_m else ""
    if sc_m:
        rest = rest[:sc_m.start()] + rest[sc_m.end():]
        rest = rest.strip()
    tm = _REF_TITLE_RE.match(rest)
    if tm:
        return QueueItem(ref=tm.group(1), title=tm.group(2),
                         completed=completed, active=active, done_branch=done_branch,
                         from_main=from_main, scale=scale, complexity=complexity)
    return QueueItem(ref=rest, title="", completed=completed, active=active,
                     done_branch=done_branch, from_main=from_main,
                     scale=scale, complexity=complexity)


_KNOWN_STATE_FIELDS = {"branch", "issue-repo", "status", "covers"}


from queue_path import (  # noqa: F401 — re-exported for backward compat
    ROOT_QUEUE_MARKER,
    ACTIVE_SLUG_FILE,
    area_root,
    root_queue_area,
    active_slug,
    WrongPlanError,
    check_plan_path,
    competing_plans,
    plan_in_use,
    has_plan,
    is_unmarked_slot,
    queue_dir,
    queue_dir_ensure,
    _queue_fallback_dir,
    _has_notes_store,
    _workspace_of,
)


def _old_queue_file(qdir: Path, workspace: Path) -> Optional[Path]:
    """A `.queue` file from before the plan was called `.plan`, when there is one."""
    for directory in dict.fromkeys([qdir, _queue_fallback_dir(workspace, qdir)]):
        if (directory / ".queue").exists():
            return directory / ".queue"
    return None


def read_queue(workspace: Path, exact: bool = False):
    """Read .plan file via plan_manager — the single parse pipeline.

    Returns a PlanTree (from plan_manager) or None if no plan exists.
    ``exact=True`` reads from that directory directly, bypassing queue_dir().
    Reading changes no file: an old ``.queue`` is understood where it lies.
    """
    import sys as _sys
    _slot_dir = str(Path(__file__).resolve().parent.parent / "work-slot")
    if _slot_dir not in _sys.path:
        _sys.path.insert(0, _slot_dir)
    from plan_manager import parse_plan, parse_plan_text

    workspace = Path(workspace) if exact else _workspace_of(Path(workspace))
    qdir = workspace if exact else queue_dir(workspace)

    plan_path = qdir / ".plan"
    if plan_path.exists():
        return parse_plan(plan_path)
    old = _old_queue_file(qdir, workspace)
    return parse_plan_text(_queue_as_plan(old.read_text())) if old else None


def ensure_queue_file(workspace: Path) -> bool:
    """Make sure `.plan` exists before a writer that needs its path.

    Uses queue_dir_ensure to auto-provision .notes for git repos,
    preventing .plan from landing in a project root.
    Returns True when an older `.queue`` was converted just now.
    """
    ws = _workspace_of(Path(workspace))
    qdir = queue_dir_ensure(ws)
    old = _old_queue_file(qdir, ws)
    if old is None:
        return False
    if (qdir / ".plan").exists():
        old.rename(old.with_name(".queue.bak"))
        return False
    migrate_queue_to_plan(old.parent)
    return True


def _migrate_lifecycle_state(state_val: str) -> str:
    if state_val.startswith("closing:"):
        return "active"
    mapping = {
        "active": "active",
        "scaffolded": "active",
        "transitioning": "active",
        "paused": "paused",
        "drained": "drained",
        "idle": "idle",
    }
    return mapping.get(state_val, "active")


def _queue_as_plan(content: str) -> str:
    """The text of an old `.queue` file as a plan: `state:` becomes `status:`."""
    lines = content.splitlines()
    out: list[str] = []
    in_state = False
    status_found = False

    for line in lines:
        stripped = line.strip()
        if stripped == "## State":
            in_state = True
            out.append(line)
            continue
        if in_state and stripped.startswith("## "):
            in_state = False
            out.append(line)
            continue

        if in_state:
            if stripped.startswith("state:"):
                val = stripped.split(":", 1)[1].strip()
                out.append(f"status: {_migrate_lifecycle_state(val)}")
                status_found = True
                continue
            if stripped.startswith("status:"):
                status_found = True
            if stripped == "evidence-era: true":
                continue
            out.append(line)
        else:
            out.append(line)

    if not status_found:
        state_idx = next(
            (i for i, l in enumerate(out) if l.strip() == "## State"), None
        )
        if state_idx is not None:
            out.insert(state_idx + 1, "status: active")

    return "\n".join(out) + "\n"


def migrate_queue_to_plan(workspace: Path) -> None:
    """Convert a `.queue` file to `.plan`, keeping the original as `.queue.bak`."""
    queue_path = workspace / ".queue"
    plan_path = workspace / ".plan"
    if not queue_path.exists() or plan_path.exists():
        return
    tmp = plan_path.with_suffix(".plan.tmp")
    tmp.write_text(_queue_as_plan(queue_path.read_text()))
    tmp.replace(plan_path)
    queue_path.rename(queue_path.parent / ".queue.bak")


def migrate_plan_to_queue(workspace: Path) -> None:
    """Legacy compat — redirects to migrate_queue_to_plan."""
    migrate_queue_to_plan(workspace)


# --- covers parsing (migrated from plan_io.py) ---

@dataclass(frozen=True)
class CoverRef:
    number: int
    repo: str = ""

    def __int__(self) -> int:
        return self.number

    def __str__(self) -> str:
        return f"{self.repo}#{self.number}" if self.repo else str(self.number)


def parse_covers(covers_str: str) -> list[int]:
    result = []
    for part in covers_str.split(","):
        part = part.strip()
        if part.isdigit():
            result.append(int(part))
    return result


@dataclass
class Finding:
    scenario: str
    severity: str
    detail: str
    actions: list[str] = field(default_factory=list)
    auto_recoverable: bool = False
    auto_action: str = ""


def validate_queue(workspace: Path, queue,
                   current_branch: str, base_branch: str) -> list[Finding]:
    findings: list[Finding] = []
    if isinstance(queue.state, dict):
        _status = queue.state.get("status", "")
        _branch = queue.state.get("branch", "")
    else:
        _status = queue.state.status
        _branch = queue.state.branch
    if not _status:
        findings.append(Finding("S1_MISSING_STATUS", "high",
                                "queue has no status",
                                actions=["accept_default"],
                                auto_recoverable=True,
                                auto_action="accept_default"))
    if _branch and current_branch != base_branch:
        if current_branch != _branch:
            findings.append(Finding("S5_BRANCH_MISMATCH", "high",
                                    f"branch mismatch: queue={_branch} actual={current_branch}",
                                    actions=["update_plan_branch", "switch_to_plan_branch", "ignore"],
                                    auto_recoverable=True,
                                    auto_action="update_plan_branch"))
    qdir = queue_dir(Path(workspace))
    plan_path = qdir / ".plan"
    if plan_path.exists():
        content = plan_path.read_text()
        if "<<<<<<" in content or "======" in content or ">>>>>>" in content:
            findings.append(Finding("S13_MERGE_CONFLICT", "critical",
                                    f"merge conflict markers in {plan_path.name}",
                                    actions=["remove_plan"],
                                    auto_recoverable=True,
                                    auto_action="remove_plan"))
    return findings


_COVER_QUALIFIED_RE = re.compile(
    r"^([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#(\d+)$"
)


def parse_covers_qualified(covers_str: str) -> list[CoverRef]:
    result: list[CoverRef] = []
    for part in covers_str.split(","):
        part = part.strip()
        if not part:
            continue
        m = _COVER_QUALIFIED_RE.match(part)
        if m:
            result.append(CoverRef(number=int(m.group(2)), repo=m.group(1)))
            continue
        if part.isdigit():
            result.append(CoverRef(number=int(part)))
    return result

"""Atomic disk I/O for .plan files.

Handles writes (NotesStore-aware), field-level CRUD, covers parsing,
and lifecycle state updates. All parsing goes through plan_manager.parse_plan().
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def parse_covers(covers_str: str) -> list[int]:
    result = []
    for part in covers_str.split(","):
        part = part.strip()
        if part.isdigit():
            result.append(int(part))
    return result


@dataclass(frozen=True)
class CoverRef:
    number: int
    repo: str = ""

    def __int__(self) -> int:
        return self.number

    def __str__(self) -> str:
        return f"{self.repo}#{self.number}" if self.repo else str(self.number)


_COVER_QUALIFIED_RE = re.compile(
    r'^([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#(\d+)$'
)


def parse_covers_qualified(covers_str: str) -> list[CoverRef]:
    """Parse covers supporting both bare numbers and owner/repo#N format."""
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


VALID_STATES = frozenset({
    'idle', 'scaffolded', 'active', 'transitioning', 'paused', 'drained',
})


def _validate_state_value(value: str) -> None:
    if value not in VALID_STATES:
        raise ValueError(
            f"Invalid state '{value}'. Valid states: {sorted(VALID_STATES)}"
        )


def write_field(plan_path: Path, field_name: str, value: str) -> None:
    if field_name == "state":
        _validate_state_value(value)
    write_fields(plan_path, {field_name: value})


def _write_and_commit(path: Path, content: str, what: str = "update queue") -> None:
    """Write content, committing through NotesStore when the path is inside .notes/.

    When the target is .plan at a git repo root (not inside .notes),
    auto-provisions .notes and redirects the write there.  This is the
    last-resort defense against .plan being committed to project repos.

    Raises WrongPlanError when the area uses a different plan file (#721).
    """
    from queue_path import check_plan_path, follow_moved_plan
    path = follow_moved_plan(path)
    check_plan_path(path)
    parts = path.resolve().parts
    if ".notes" in parts:
        idx = parts.index(".notes")
        workspace = Path("/").joinpath(*parts[:idx])
        filename = str(Path(*parts[idx + 1:]))
        from notes_store import NotesStore
        store = NotesStore(workspace)
        if store.available:
            store.write(filename, content, what)
            return
    if path.name == ".plan":
        import subprocess as _sp
        from queue_path import _is_git_repo, _ensure_notes_for_git_repo
        parent = path.parent.resolve()
        if _is_git_repo(parent):
            tracked = _sp.run(
                ["git", "-C", str(parent), "ls-files", ".plan"],
                capture_output=True, text=True,
            )
            already_tracked = tracked.returncode == 0 and tracked.stdout.strip()
            if not already_tracked:
                notes_path = _ensure_notes_for_git_repo(parent)
                if notes_path is not None:
                    from notes_store import NotesStore
                    store = NotesStore(parent)
                    if store.available:
                        store.write(".plan", content, what)
                        if path.exists():
                            path.unlink()
                        return
    tmp = path.parent / ".plan.tmp"
    tmp.write_text(content)
    tmp.replace(path)


def write_fields(plan_path: Path, updates: dict[str, str]) -> None:
    if not plan_path.exists():
        from queue_path import queue_dir
        qdir = queue_dir(plan_path.parent)
        alt = qdir / plan_path.name
        if alt.exists():
            plan_path = alt
    content = plan_path.read_text()
    lines = content.splitlines()

    in_state = False
    has_sections = False
    state_end = len(lines)
    updated: set[str] = set()

    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped == "## State":
            in_state = True
            has_sections = True
            continue
        if stripped.startswith("## ") and in_state:
            state_end = i
            in_state = False
            continue

        check = in_state if has_sections else (
            ":" in line and not line.startswith("#") and not line.startswith("-")
        )
        if check:
            k = line.split(":", 1)[0].strip()
            if k in updates:
                lines[i] = f"{k}: {updates[k]}"
                updated.add(k)

    for k, v in updates.items():
        if k not in updated:
            lines.insert(state_end, f"{k}: {v}")
            state_end += 1

    _write_and_commit(plan_path, "\n".join(lines) + "\n")


def copy_plan(src: Path, dst: Path) -> None:
    """Copy a .plan file from src to dst atomically."""
    content = src.read_text()
    _write_and_commit(dst, content, "copy plan")


def write_plan(plan_path: Path, content: str) -> None:
    """Write complete .plan content atomically. Validates ## State section exists.

    When the target path is inside a ``.notes/`` worktree, the write is
    committed on the ``notes`` branch through NotesStore.
    """
    if "## State" not in content:
        raise ValueError("Invalid .plan content: missing ## State section")
    _write_and_commit(plan_path, content)


def update_lifecycle_fields(plan_path: Path, state: str,
                            evidence_era: bool = False) -> None:
    """Update lifecycle state fields in .plan from authoritative source.

    Preserves queue sections, deferred items, and non-lifecycle fields."""
    updates: dict[str, str] = {"state": state}
    if evidence_era:
        updates["evidence-era"] = "true"
    write_fields(plan_path, updates)


def remove_plan(plan_path: Path) -> None:
    if plan_path.exists():
        plan_path.unlink()

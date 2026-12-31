"""Test helper: write .plan fixture files.

Production code no longer has write_queue — all writes go through
plan_manager.rewrite_plan → plan_io.write_plan. This module provides
the old write_queue for test fixture creation only.

Uses queue_dir() (pure, no side effects) for path resolution, then
writes directly to disk. Does NOT trigger auto-provisioning of .notes —
that only happens on production write paths via queue_dir_ensure().
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))

from queue_io import Queue, QueueItem, QueueState, queue_dir, _workspace_of  # noqa: E402


def write_queue(workspace: Path, queue: Queue) -> Path:
    """Write a Queue to .plan — test fixture creation only.

    Returns the path where .plan was written.
    Uses queue_dir for routing but writes directly (no notes store commit).
    """
    lines: list[str] = ["# Work Plan", "", "## Queue"]
    for i, item in enumerate(queue.items):
        check = "x" if item.completed else " "
        marker = "        ← active" if item.active else ""
        if item.done_branch and not item.active:
            marker = f" ← done on {item.done_branch}"
        scale_str = f" ({item.scale}/{item.complexity})" if item.scale else ""
        base = " (from main)" if item.from_main else ""
        if item.title:
            lines.append(f"- [{check}] {item.ref} — {item.title}{scale_str}{base}{marker}")
        else:
            lines.append(f"- [{check}] {item.ref}{scale_str}{base}{marker}")
        if i in queue.sub_task_lines:
            lines.extend(queue.sub_task_lines[i])
    lines.append("")
    lines.append("## State")
    if isinstance(queue.state, dict):
        for k, v in queue.state.items():
            if v:
                lines.append(f"{k}: {v}")
    else:
        lines.append(f"branch: {queue.state.branch}")
        lines.append(f"issue-repo: {queue.state.issue_repo}")
        lines.append(f"status: {queue.state.status}")
        if queue.state.covers:
            lines.append(f"covers: {queue.state.covers}")
        for k, v in queue.state.extra_fields.items():
            lines.append(f"{k}: {v}")
    if queue.deferred_lines:
        has_deferred_header = any(
            l.strip() == "## Deferred" for l in queue.deferred_lines
        )
        if not has_deferred_header:
            lines.append("")
            lines.append("## Deferred")
        lines.extend(queue.deferred_lines)
    lines.append("")
    content = "\n".join(lines)
    workspace = _workspace_of(Path(workspace))
    qdir = queue_dir(workspace)
    # A fixture for a clone of an unmarked slot belongs in that clone, also when
    # the slot root already has a plan and the resolver would name that one.
    own = _workspace_of(Path(workspace))
    if qdir.resolve() == own.resolve().parent and not (qdir / ".plan-root").is_file():
        qdir = own
    plan_path = qdir / ".plan"
    tmp = plan_path.with_suffix(".plan.tmp")
    tmp.write_text(content)
    tmp.replace(plan_path)
    return plan_path


def set_active_slug(workspace, slug: str) -> None:
    """Lay out an area as it was before #721: the pointer to a slug folder plan.
    Nothing creates this any more; areas not merged yet still have it."""
    notes = Path(workspace) / ".notes"
    (notes / "queue" / slug).parent.mkdir(parents=True, exist_ok=True)
    (notes / ".active-slug").write_text(slug + "\n")

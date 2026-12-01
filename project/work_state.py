"""
Work lifecycle state detection — replaces work/work_router.py.

Single detect() function that takes a Topology and returns a WorkState.
No path resolution — all paths come from the Topology object.
"""
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_project_dir = Path(__file__).parent
if str(_project_dir) not in sys.path:
    sys.path.insert(0, str(_project_dir))

_slot_dir = Path(__file__).parent.parent / "work-slot"
if str(_slot_dir) not in sys.path:
    sys.path.insert(0, str(_slot_dir))

from topology import Topology, find_design_file
from queue_io import read_queue


@dataclass
class WorkState:
    route: str
    on_main: bool
    in_slot: bool
    has_plan: bool
    plan_path: str
    active_issue: str
    plan_position: str
    plan_batch: str
    stack_depth: int
    has_handoff: bool
    handoff_path: str
    meta_state: str
    meta_is_transient: bool


def _run(*cmd: str, cwd: str | None = None) -> str:
    return subprocess.run(
        list(cmd), capture_output=True, text=True, cwd=cwd
    ).stdout.strip()


def detect(topo: Topology, base_branch: str = "main") -> WorkState:
    workspace = str(topo.workspace)
    project = str(topo.project)
    current_branch = _run("git", "-C", workspace, "branch", "--show-current")
    on_main = current_branch == base_branch
    in_slot = topo.layout == "slot"

    # Pause stack
    stack_path = find_design_file(".pause-stack", topo)
    stack_depth = 0
    if stack_path and stack_path.exists():
        stack_depth = sum(
            1 for line in stack_path.read_text().splitlines()
            if line.strip().startswith("- branch:")
        )

    # Detecting state is a read (Hortora/soredium#574): an old .meta is not merged
    # into .plan and deleted here any more. ctx reports it as LEGACY_LAYOUT and
    # `plan_migrate.py to-root <workspace>` converts it on request.

    # Queue/plan detection — read_queue is primary (handles .plan migration)
    # Search workspace, workspace_root, slot_dir (same as find_design_file)
    queue = None
    from queue_io import queue_dir as _queue_dir
    decided = _queue_dir(topo.workspace) if topo.workspace and topo.workspace.is_dir() else None
    decided_elsewhere = decided is not None and decided != topo.workspace
    if decided_elsewhere:
        # A slot or clone using its root queue, or a workspace using its notes
        # store (#577): that is the only queue; nothing else is searched.
        queue = read_queue(topo.workspace)
    for search_base in ([] if decided_elsewhere
                        else [topo.workspace, topo.workspace_root, topo.slot_dir]):
        if search_base and search_base.is_dir():
            queue = read_queue(search_base)
            if queue:
                break
    has_plan = False
    plan_path = ""
    active_issue = ""
    plan_position = ""
    plan_batch = ""

    if queue:
        has_plan = True
        for qb in ([decided] if decided_elsewhere
                   else [topo.workspace, topo.workspace_root, topo.slot_dir]):
            if qb and ((qb / ".plan").exists() or (qb / ".queue").exists() or decided_elsewhere):
                plan_path = str(qb / ".plan") if (qb / ".plan").exists() else str(qb / ".queue")
                break
        from plan_manager import flatten_leaves as _fl
        _leaves = _fl(queue)
        active = next((l for l in _leaves if l.active), None)
        active_issue = str(active.ref) if active else ""
        completed = sum(1 for l in _leaves if l.completed)
        total = len(_leaves)
        plan_position = f"{completed}/{total}" if total else ""
    else:
        plan_file = None if decided_elsewhere else find_design_file(".plan", topo)
        if plan_file:
            from plan_manager import detect as _plan_detect
            detect_base = plan_file.parent.parent if plan_file.parent.name == "design" else plan_file.parent
            plan_info = _plan_detect(detect_base)
            if plan_info:
                has_plan = True
                plan_path = plan_info["plan_path"]
                active_issue = str(plan_info["active_issue"] or "")
                completed = plan_info.get("completed_count", 0)
                total = plan_info.get("total_count", 0)
                plan_position = f"{completed}/{total}" if total else ""
                plan_batch = plan_info.get("current_batch") or ""

    # Handoff detection — branch-scoped, working tree only
    has_handoff = False
    handoff_path = ""
    project_name = topo.project.name
    handoff_file = None
    for name in [f"HANDOFF-{project_name}.md", "HANDOFF.md"]:
        for base in [topo.workspace, topo.workspace_root]:
            candidate = base / name
            if candidate.exists():
                handoff_file = candidate
                break
        if handoff_file:
            break

    if handoff_file:
        handoff_path = str(handoff_file)
        has_handoff = True

    # Lifecycle state — from queue status
    if queue:
        meta_state = queue.state.get("status", "")
    else:
        meta_state = ""
    meta_is_transient = False

    # Routing
    project_branch = _run("git", "-C", project, "branch", "--show-current") if project != workspace else current_branch
    has_any_state = queue is not None or find_design_file(".plan", topo) is not None or find_design_file(".meta", topo) is not None
    workspace_dirty = (
        not on_main
        and not has_any_state
        and project != workspace
        and project_branch == "main"
    )

    if on_main:
        if meta_state == "drained":
            route = "drained"
        elif stack_depth > 0:
            route = "resume_stack"
        else:
            route = "start"
    elif workspace_dirty:
        route = "workspace_dirty"
    else:
        route = "resume_branch"

    return WorkState(
        route=route,
        on_main=on_main,
        in_slot=in_slot,
        has_plan=has_plan,
        plan_path=plan_path,
        active_issue=active_issue,
        plan_position=plan_position,
        plan_batch=plan_batch,
        stack_depth=stack_depth,
        has_handoff=has_handoff,
        handoff_path=handoff_path,
        meta_state=meta_state,
        meta_is_transient=meta_is_transient,
    )

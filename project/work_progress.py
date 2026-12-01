#!/usr/bin/env python3
"""Progress tracking for work lifecycle commands.

Atomic write-then-rename. Reads .work-progress or .close-progress
(backward compat). Writes .work-progress only.
"""
import os
import subprocess
import sys
from pathlib import Path

_project_dir = Path(__file__).resolve().parent
if str(_project_dir) not in sys.path:
    sys.path.insert(0, str(_project_dir))
from queue_io import read_queue as _read_queue

PROGRESS_FILE = ".work-progress"
PROGRESS_TMP = ".work-progress.tmp"
LEGACY_FILE = ".close-progress"
LEGACY_TMP = ".close-progress.tmp"

LIFECYCLE_PHASE_ORDER = [
    "active",
    "closing:review",
    "closing:verified",
    "closing:promoted",
    "closing:pushed",
    "closing:merged",
    "closing:stamped",
    "idle",
    "drained",
]

STEP_TO_PHASE = {
    "report_init": "closing:review",
    "review": "closing:review",
    "code_review": "closing:review",
    "branch_audit_conformance": "closing:review",
    "branch_audit_coherence": "closing:review",
    "branch_audit_structure": "closing:review",
    "branch_audit_robustness": "closing:review",
    "loose_ends": "closing:review",
    "forcing_function": "closing:review",
    "sweep_config": "closing:review",
    "forage": "closing:review",
    "protocol": "closing:review",
    "update_claude_md": "closing:review",
    "impl_doc_sync": "closing:review",
    "doc_freshness_gate": "closing:review",
    "adr": "closing:review",
    "write_content": "closing:review",
    "promote": "closing:verified",
    "report_promote": "closing:verified",
    "trajectory": "closing:promoted",
    "rebase": "closing:promoted",
    "report_rebase": "closing:promoted",
    "squash": "closing:promoted",
    "report_squash": "closing:promoted",
    "write_marker": "closing:promoted",
    "land": "closing:promoted",
    "report_land": "closing:promoted",
    "review_pass": "closing:review",
    "queue_decision": "closing:verified",
    "promote_pass": "closing:verified",
    "push_pass": "closing:promoted",
    "merge_pass": "closing:promoted",
    "stamp_pass": "closing:merged",
    "sync_pass": "closing:stamped",
    "promote_plan_next": "closing:stamped",
    "close_issues": "closing:stamped",
    "report_close_issues": "closing:stamped",
    "verify": "closing:stamped",
    "report_verify": "closing:stamped",
    "archive_slot": "closing:stamped",
    "report_archive": "closing:stamped",
    "elevate_plan": "closing:stamped",
    "checkout_main": "closing:stamped",
    "cleanup_stack": "closing:stamped",
    "cleanup": "closing:stamped",
    "report_scaffold": "closing:stamped",
    "upstream_push": "closing:stamped",
    "arc42_scan": "closing:stamped",
    "session_rename": "closing:stamped",
    "garden_feedback": "closing:stamped",
    "notes": "closing:stamped",
    "delete_progress": "idle",
    "report_render": "idle",
}


def _read_plan_state(plan_path: Path) -> str:
    """Read the queue status from a .queue file (or .plan via migration)."""
    tree = _read_queue(plan_path.parent)
    if tree:
        return tree.state.get("status", "")
    return ""


def read_progress(workspace: Path) -> dict[str, str]:
    for name in (PROGRESS_FILE, LEGACY_FILE):
        path = workspace / name
        if path.exists():
            result: dict[str, str] = {}
            for line in path.read_text().splitlines():
                if "=" in line:
                    k, _, v = line.partition("=")
                    result[k.strip()] = v.strip()
            return result
    return {}


def write_progress(workspace: Path, entries: dict[str, str]) -> None:
    path = workspace / PROGRESS_FILE
    tmp = workspace / PROGRESS_TMP
    lines = [f"{k}={v}" for k, v in entries.items()]
    tmp.write_text("\n".join(lines) + "\n")
    os.replace(tmp, path)


def update_progress(workspace: Path, key: str, value: str) -> None:
    entries = read_progress(workspace)
    entries[key] = value
    write_progress(workspace, entries)


def delete_progress(workspace: Path) -> None:
    for name in (PROGRESS_FILE, PROGRESS_TMP, LEGACY_FILE, LEGACY_TMP):
        p = workspace / name
        if p.exists():
            p.unlink()


REVIEW_GATE_STEPS = frozenset({
    "code_review", "branch_audit_conformance", "branch_audit_coherence",
    "branch_audit_structure", "branch_audit_robustness",
})


def _review_gate_passed(progress: dict[str, str]) -> bool:
    """True if expensive review steps are complete — progress is from a real close."""
    done_values = ("done", "skipped", "skipped_error")
    return all(progress.get(s) in done_values for s in REVIEW_GATE_STEPS)


def _branch_landed_on_main(project: Path, branch: str) -> bool:
    """Check if branch content reached main (merge-base ancestry or tree match)."""
    if not project or not branch:
        return False
    try:
        ancestor = subprocess.run(
            ["git", "-C", str(project), "merge-base", "--is-ancestor",
             branch, "main"],
            capture_output=True, text=True, timeout=10,
        )
        if ancestor.returncode == 0:
            return True
        tree_result = subprocess.run(
            ["git", "-C", str(project), "rev-parse", f"{branch}~1^{{tree}}"],
            capture_output=True, text=True, timeout=10,
        )
        main_tree = subprocess.run(
            ["git", "-C", str(project), "rev-parse", "main^{tree}"],
            capture_output=True, text=True, timeout=10,
        )
        if (tree_result.returncode == 0 and main_tree.returncode == 0
                and tree_result.stdout.strip() == main_tree.stdout.strip()):
            return True
    except (subprocess.TimeoutExpired, OSError):
        pass
    return False


STALENESS_EXCLUDED_NAMES = frozenset({"last_yielded", "sweep_selected"})


def _is_staleness_excluded_by_name(step: str) -> bool:
    return (step.startswith("_") or step.startswith("report_")
            or step in STALENESS_EXCLUDED_NAMES)


def staleness_excluded_from_steps(step_defs: list) -> frozenset[str]:
    return frozenset(s.name for s in step_defs if not s.staleness_relevant)


def is_stale(progress: dict[str, str], meta_state: str,
             plan_path: Path | None = None,
             project: Path | None = None,
             branch: str = "",
             excluded_steps: frozenset[str] | None = None) -> bool:
    if not progress:
        return False
    if plan_path and plan_path.parent.is_dir():
        actual_state = _read_plan_state(plan_path)
        if actual_state and actual_state in LIFECYCLE_PHASE_ORDER:
            meta_state = actual_state
    if meta_state not in LIFECYCLE_PHASE_ORDER:
        return False
    meta_idx = LIFECYCLE_PHASE_ORDER.index(meta_state)
    max_progress_idx = 0
    for step in progress:
        base_step = step.split("_attempt")[0] if "_attempt" in step else step
        if ":" in base_step:
            base_step = base_step.split(":")[0]
        if excluded_steps and base_step in excluded_steps:
            continue
        if _is_staleness_excluded_by_name(base_step):
            continue
        phase = STEP_TO_PHASE.get(base_step, "closing:review")
        if phase in LIFECYCLE_PHASE_ORDER:
            idx = LIFECYCLE_PHASE_ORDER.index(phase)
            max_progress_idx = max(max_progress_idx, idx)
    if max_progress_idx <= meta_idx:
        return False
    if _review_gate_passed(progress):
        return False
    stamped_idx = LIFECYCLE_PHASE_ORDER.index("closing:stamped")
    if max_progress_idx >= stamped_idx and project and branch:
        if _branch_landed_on_main(project, branch):
            return False
    return True


# Backward compat aliases — work-end imports these names
read_close_progress = read_progress
write_close_progress = write_progress
update_close_progress = update_progress
delete_close_progress = delete_progress

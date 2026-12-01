#!/usr/bin/env python3
"""
wrap_orchestrator.py — Session wrap (handover) sequence orchestrator.

Uses the shared orchestrator engine from work-end/orchestrator_engine.py.
Only defines wrap-specific steps and context — no duplicated loop logic.

Usage:
    python3 handover/wrap_orchestrator.py \
        workspace=<path> project=<path> branch=<name> \
        [covers=<csv>] [issue_repo=<repo>] \
        [plan_path=<path>] [has_arc42=<yes|no>] [has_plan=<yes|no>] \
        [sweep_selected=<csv>] [dry_run=yes]
"""

import sys
from dataclasses import dataclass
from pathlib import Path

_work_end = Path(__file__).resolve().parent.parent / "work-end"
sys.path.insert(0, str(_work_end))

from close_progress import update_close_progress
from orchestrator_engine import run_loop, log_call, validate_skip, apply_step_done

_lib = Path.home() / ".claude" / "lib"
if _lib.exists():
    sys.path.insert(0, str(_lib))
_project_dir = str(Path(__file__).resolve().parent.parent / "project")
if _project_dir not in sys.path:
    sys.path.insert(0, _project_dir)
try:
    import worklog as _wl
except ImportError:
    _wl = None
from queue_io import parse_covers, read_queue
from shared_steps import (
    StepDef,
    OrchestratorContextBase,
    WRAP_SWEEP_STEPS,
    sweep_defaults,
    make_forage_step,
    make_protocol_step,
    make_update_claude_md_step,
    make_write_content_step,
    make_garden_feedback_step,
    make_notes_step,
)
from judgment import StepType
from progress import Progress


@dataclass
class WrapContext(OrchestratorContextBase):
    has_arc42: bool = False
    has_plan: bool = False


# --- Skip predicates (wrap-specific) ---

def _skip_no_arc42(ctx: WrapContext) -> bool:
    return not ctx.has_arc42


def _skip_no_plan(ctx: WrapContext) -> bool:
    return not ctx.has_plan


# --- Script builders (wrap-specific) ---

_work_pause = Path(__file__).resolve().parent.parent / "work-pause"


def _loose_ends_script(ctx):
    return None


def _wip_commit_script(ctx):
    return [sys.executable, str(_work_pause / "pause_exec.py"),
            "commit-wip", str(ctx.workspace),
            f"message=WIP: session wrap {ctx.branch}"]


def _wrap_sweep_defaults() -> str:
    return sweep_defaults(WRAP_SWEEP_STEPS)


# --- Step sequence ---

WRAP_PHASE = "wrapping"

WRAP_USER_INPUT_STEPS = {
    "arc42_scan_wrap", "garden_feedback", "notes",
    "handoff_write", "epic_hygiene", "journal_entry",
}

WRAP_STEPS: list[StepDef] = [
    StepDef("loose_ends", WRAP_PHASE, StepType.MECHANICAL,
            script_fn=_loose_ends_script),
    StepDef("epic_hygiene", WRAP_PHASE, StepType.JUDGMENT,
            action_context_fn=lambda ctx: {"CONTEXT": "epic_hygiene"}),
    StepDef("wrap_sweep_config", WRAP_PHASE, StepType.JUDGMENT,
            action_context_fn=lambda ctx: {"ITEMS": _wrap_sweep_defaults()}),
    make_forage_step(WRAP_PHASE, "wrap_sweep_selected"),
    make_protocol_step(WRAP_PHASE, "wrap_sweep_selected"),
    make_update_claude_md_step(WRAP_PHASE, "wrap_sweep_selected"),
    StepDef("journal_entry", WRAP_PHASE, StepType.JUDGMENT,
            skip_fn=_skip_no_plan,
            action_context_fn=lambda ctx: {"CONTEXT": "journal_entry"}),
    StepDef("arc42_scan_wrap", WRAP_PHASE, StepType.JUDGMENT,
            skip_fn=_skip_no_arc42,
            action_context_fn=lambda ctx: {"CONTEXT": "arc42_scan"}),
    make_write_content_step(WRAP_PHASE, "wrap_sweep_selected"),
    make_garden_feedback_step(WRAP_PHASE),
    make_notes_step(WRAP_PHASE),
    StepDef("handoff_write", WRAP_PHASE, StepType.JUDGMENT,
            action_context_fn=lambda ctx: {"CONTEXT": "handoff_write"}),
    StepDef("wip_commit", WRAP_PHASE, StepType.MECHANICAL,
            script_fn=_wip_commit_script),
]

WRAP_MECHANICAL_STEPS = {s.name for s in WRAP_STEPS if s.step_type == StepType.MECHANICAL}


def _record(event_type, branch, project, issue_repo, dry_run, **kwargs):
    if not _wl or dry_run:
        return
    try:
        conn = _wl.connect()
        _wl.record_close_event(
            conn, event_type, "wrap", branch,
            repo_path=str(project), issue_repo=issue_repo,
            **kwargs,
        )
        conn.close()
    except Exception:
        pass


# --- Orchestrator entry point ---

def parse_args(argv: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for arg in argv:
        if "=" in arg:
            k, _, v = arg.partition("=")
            result[k] = v
    return result


def _build_wrap_summary(workspace: Path, branch: str) -> str:
    """Build wrap summary including queue-next info."""
    parts = ["Wrap complete."]
    try:
        tree = read_queue(workspace)
        if tree is None:
            return parts[0]
        from plan_manager import flatten_leaves
        leaves = flatten_leaves(tree)
        active = next((l for l in leaves if l.active), None)
        remaining = [l for l in leaves if not l.completed and not l.active]
        done_pending = [l for l in leaves if l.done_branch]
        if active:
            parts.append(f"Active: {active.ref} — {active.title}")
        if done_pending:
            refs = ", ".join(str(i.ref) for i in done_pending)
            parts.append(f"Done (awaiting close): {refs}")
        if remaining:
            nxt = remaining[0]
            parts.append(f"Next in queue: {nxt.ref} — {nxt.title}")
            if len(remaining) > 1:
                parts.append(f"Queue depth: {len(remaining)} remaining")
        elif not active and not done_pending:
            parts.append("Queue: drained")
    except Exception:
        pass
    return " | ".join(parts)


def run_orchestrator(args: dict[str, str]) -> dict[str, str]:
    workspace = Path(args["workspace"])
    project = Path(args.get("project", ""))
    branch = args.get("branch", "")
    base_branch = args.get("base_branch", "main")
    covers = args.get("covers", "")
    issue_repo = args.get("issue_repo", "")
    dry_run = args.get("dry_run", "no") == "yes"
    plan_path = Path(args["plan_path"]) if args.get("plan_path") else None
    has_arc42 = args.get("has_arc42", "no") == "yes"
    has_plan = args.get("has_plan", "no") == "yes"

    rec = lambda evt, **kw: _record(evt, branch, project, issue_repo, dry_run, **kw)

    if args.get("step_done"):
        step_name = args["step_done"]
        if step_name == "wrap_sweep_config":
            return {
                "ACTION": "error",
                "ERROR": "invalid_step_done",
                "STEP": "wrap_sweep_config",
                "REASON": "Use sweep_selected= to complete wrap_sweep_config",
            }

        from judgment import parse_response, validate_response, Outcome, DEFAULT_JUDGMENT_SCHEMA
        try:
            response = parse_response(args)
        except ValueError as e:
            rec("invalid-outcome", step=step_name, reason=str(e))
            return {"ACTION": "error", "ERROR": "invalid_outcome",
                    "STEP": step_name, "DETAIL": str(e)}

        step_def = next((s for s in WRAP_STEPS if s.name == step_name), None)
        if step_def:
            schema = step_def.response_schema or DEFAULT_JUDGMENT_SCHEMA
            errors = validate_response(response, schema)
            if errors:
                rec("schema-violation", step=step_name, reason="; ".join(errors))
                return {"ACTION": "error", "ERROR": "schema_violation",
                        "STEP": step_name, "DETAIL": "; ".join(errors)}

        if response.outcome == Outcome.SKIPPED:
            err = validate_skip(workspace, step_name)
            if err:
                rec("invalid-skip", step=step_name, reason=err.get("REASON", ""))
                return err
        elif response.outcome == Outcome.BLOCKED:
            rec("step-blocked", step=step_name, reason=response.block_reason or "")
            return {"ACTION": "error", "ERROR": "step_blocked",
                    "STEP": step_name, "REASON": response.block_reason or "no reason"}
        else:
            err = apply_step_done(workspace, step_name, args.get("produced"),
                                  mechanical_steps=WRAP_MECHANICAL_STEPS)
            if err:
                rec("invalid-step-done", step=step_name, reason=err.get("REASON", ""))
                return err

    if args.get("sweep_selected") is not None:
        selected = args["sweep_selected"]
        update_close_progress(workspace, "wrap_sweep_config", "done")
        update_close_progress(workspace, "wrap_sweep_selected", selected)

    progress = Progress.load(workspace)

    ctx = WrapContext(
        workspace=workspace, project=project, branch=branch,
        base_branch=base_branch, on_main=False, in_slot=False,
        covers=covers, issue_repo=issue_repo,
        progress=progress, dry_run=dry_run, call_log=[],
        plan_path=plan_path,
        has_arc42=has_arc42, has_plan=has_plan,
    )

    summary = _build_wrap_summary(workspace, branch)

    result = run_loop(
        WRAP_STEPS, ctx,
        user_input_steps=WRAP_USER_INPUT_STEPS,
        complete_summary=summary,
    )
    log_call(workspace, "wrap", result, ctx.steps_executed, dry_run=dry_run)

    if result.get("ERROR") and not dry_run:
        rec("step-error", step=result.get("STEP", ""),
            error=result.get("ERROR", ""), retry=result.get("RETRY", ""))

    if result.get("CONTEXT") == "step_failed":
        rec("step-failed", step=result.get("STEP", ""),
            attempts=int(result.get("ATTEMPTS", "0")),
            reason=result.get("REASON", ""))

    if result.get("ACTION") == "complete" and _wl and not dry_run:
        try:
            conn = _wl.connect()
            steps_data = _build_step_outcomes(ctx.progress)
            _wl.record_session_boundary(
                conn, mode="wrap", branch=branch,
                issue_repo=issue_repo,
                issue_number=parse_covers(covers)[0] if covers else 0,
                steps=steps_data,
            )
            conn.close()
        except Exception:
            pass

    return result


def _build_step_outcomes(progress: dict[str, str]) -> dict:
    """Build step outcomes from progress for the session boundary event."""
    outcomes = {}
    for step_name in ["loose_ends", "forage", "protocol", "update_claude_md",
                      "write_content", "garden_feedback", "notes",
                      "epic_hygiene", "journal_entry", "arc42_scan_wrap",
                      "handoff_write", "wip_commit"]:
        status = progress.get(step_name)
        if status == "done":
            produced = int(progress.get(f"{step_name}_produced", "0"))
            outcomes[step_name] = {"ran": True, "produced": produced}
        elif status == "skipped":
            outcomes[step_name] = {"ran": False, "skipped": True}
    return outcomes


def main():
    args = parse_args(sys.argv[1:])
    required = ["workspace", "branch"]
    for key in required:
        if key not in args:
            print(f"ERROR=missing_arg ARG={key}")
            sys.exit(1)

    result = run_orchestrator(args)
    for k, v in result.items():
        print(f"{k}={v}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Unified work lifecycle pipeline.

Usage:
    python3 project/work.py <command> workspace=<path> project=<path> ...

Commands: start, continue, done, skip, defer, pause, resume, next, find, wrap, end

Each invocation runs mechanical steps up to the next judgment point,
then prints ACTION= and exits. The LLM calls this in a loop until
ACTION=complete.
"""
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

_project_dir = Path(__file__).resolve().parent
if str(_project_dir) not in sys.path:
    sys.path.insert(0, str(_project_dir))

from orchestrator_engine import run_loop, run_script
from shared_steps import StepDef, OrchestratorContextBase
from judgment import StepType
from work_progress import update_progress, delete_progress
import subprocess

import worktrace
from conflict_resolution import make_rebase_error_handler

VALID_COMMANDS = {"start", "continue", "pause", "resume", "next", "done", "find",
                  "wrap", "end", "skip", "defer", "audit"}

_WORK_END_DIR = _project_dir.parent / "work-end"
_WORK_START_DIR = _project_dir.parent / "work-start"
_WORK_PAUSE_DIR = _project_dir.parent / "work-pause"
_WORK_RESUME_DIR = _project_dir.parent / "work-resume"
_PLAN_MANAGER = _project_dir.parent / "work-slot" / "plan_manager.py"
_ENRICHMENT = _project_dir.parent / "scripts" / "enrichment.py"


@dataclass
class WorkContext(OrchestratorContextBase):
    command: str = ""
    issue_n: str = ""
    issue_title: str = ""
    owner_repo: str = ""
    meta_state: str = ""
    has_handoff: bool = False
    handoff_path: Path | None = None
    has_platform_doc: bool = False
    has_protocols_dir: bool = False
    flyway_next_v: str = "none"
    design_repo_key: str = ""
    remove: bool = False


def parse_args(argv: list[str]) -> dict[str, str]:
    if len(argv) < 2:
        return {"error": "missing_command"}
    command = argv[1]
    if command not in VALID_COMMANDS:
        return {"error": f"unknown_command:{command}"}
    result = {"command": command}
    for arg in argv[2:]:
        if "=" in arg:
            k, _, v = arg.partition("=")
            result[k] = v
    return result


# work.py argument -> the ctx.py key it is read from when the caller gives no
# workspace. One call is then enough: nothing is copied by hand between scripts.
CONTEXT_ARGS: dict[str, str] = {
    "workspace": "WORKSPACE",
    "project": "PROJECT",
    "branch": "CURRENT_BRANCH",
    "base_branch": "BASE_BRANCH",
    "on_main": "ON_MAIN",
    "in_slot": "IN_SLOT",
    "covers": "COVERS",
    "issue_repo": "ISSUE_REPO",
    "meta_state": "META_STATE",
    "owner_repo": "OWNER_REPO",
    "issue_n": "ISSUE_N",
    "has_handoff": "HAS_HANDOFF",
    "handoff_path": "HANDOFF_PATH",
    "has_platform_doc": "HAS_PLATFORM_DOC",
    "has_protocols_dir": "HAS_PROTOCOLS_DIR",
    "flyway_next_v": "FLYWAY_NEXT_V",
    "design_repo_key": "DESIGN_REPO_KEY",
    "plan_path": "PLAN_PATH",
    "slot_path": "SLOT_PATH",
    "family_root": "FAMILY_ROOT",
    "stack_depth": "STACK_DEPTH",
}


def args_from_context(context: dict[str, str]) -> dict[str, str]:
    """The work.py arguments a resolved context supplies. Empty values are left
    out so each argument keeps its own default."""
    return {arg: context[key] for arg, key in CONTEXT_ARGS.items() if context.get(key)}


def fill_from_context(args: dict[str, str], resolve=None) -> dict[str, str]:
    """Complete `args` from the resolved context when no workspace was given.

    Arguments the caller did give always win. With an explicit workspace the
    context is not resolved at all: the caller has stated where it is working.
    """
    if "error" in args or "workspace" in args:
        return args
    if resolve is None:
        import ctx as _ctx_module
        resolve = _ctx_module.resolve
    try:
        context = resolve()
    except RuntimeError as e:
        return {"error": f"context_unresolved:{e}"}
    return {**args_from_context(context), **args}


def _queue_dir(args: dict[str, str]) -> Path:
    """Where this work's queue is. A slot or clone using its root queue, or a
    workspace using its notes store, is decided by queue_io (#577); everything
    else is where the context found the queue, as before."""
    from queue_io import queue_dir
    workspace = Path(args.get("workspace", "."))
    decided = queue_dir(workspace)
    if decided != workspace:
        return decided
    if args.get("plan_path"):
        return Path(args["plan_path"]).parent
    return workspace


def _decided_queue_file(args: dict[str, str]):
    """The queue file every step of the pipeline writes to. Where queue_io
    decides the location (#577) that wins over whatever path was handed in,
    so no step can be led to a workspace clone's inherited file."""
    from queue_io import queue_dir
    workspace = Path(args.get("workspace", "."))
    decided = queue_dir(workspace)
    if decided != workspace:
        return decided / ".plan"
    return Path(args["plan_path"]) if args.get("plan_path") else None


# What the user can choose between when the two repos disagree and no repair
# is safe. Named so a session presents choices instead of reaching for git.
ALIGNMENT_OPTIONS: dict[str, str] = {
    "workspace_dirty": "commit_workspace_changes_then_retry,return_project_to_base_branch",
    "workspace_other": "checkout_project_branch_in_workspace,checkout_workspace_branch_in_project",
    "project_behind": "checkout_workspace_branch_in_project,return_workspace_to_base_branch",
    "queue_mismatch": "set_queue_branch_to_this_branch,checkout_queue_branch",
    "detached": "finish_or_abort_the_operation_in_progress_then_retry",
    "unreadable": "correct_the_repository_path_then_retry",
    "origin_unclear": "land_the_parent_branch_first,record_the_base_by_hand",
}


def one_plan_problem(workspace: Path) -> tuple[str, list[Path], str]:
    """(what is wrong, the other plans, the command that repairs it), or empty.
    Shared by the commands and the landing ceremony."""
    from queue_io import area_root, competing_plans, is_unmarked_slot, plan_in_use
    others = competing_plans(workspace)
    if not others:
        return "", [], ""
    home, found = plan_in_use(workspace), ", ".join(map(str, others))
    detail = (f"this area has more than one plan with open items: {home} is in use, also found {found}"
              if home.is_file() else f"this area has open items in a plan no command reads: {found}")
    script, area = Path(__file__).resolve().parent / "queue_home.py", area_root(workspace)
    repair = (f"python3 {script} adopt {area} from=<directory of the slot's own queue>"
              if is_unmarked_slot(area) else f"python3 {script} merge {workspace}")
    return detail, others, repair


def apply_one_plan_gate(args: dict[str, str]) -> tuple[list[str], bool]:
    """Stop every command while the area has a second plan with open items (#721).

    Work queued in the plan that is not read is invisible, and every command
    that carries on makes the two differ further. Nothing is chosen here:
    the stop names both files and the command that merges them.
    """
    from queue_io import plan_in_use
    workspace = Path(args.get("workspace", "."))
    detail, others, repair = one_plan_problem(workspace)
    if not detail:
        return [], False
    home = plan_in_use(workspace)
    return ["ACTION=stop", "STOP_REASON=competing_plans",
            f"PLAN_IN_USE={home if home.is_file() else 'none'}",
            *[f"OTHER_PLAN={plan}" for plan in others],
            f"DETAIL={detail}",
            f"NEXT=show the user {repair} (a dry run), then repeat it with --apply once they agree"], True


def unpublished_lines(args: dict[str, str]) -> list[str]:
    """Landed work GitHub does not have, for each canonical repo of this area.

    Read from git on a command's first call, never from a marker file, which
    could be missing or out of date (#730). Uses what was last fetched: no network.
    """
    if args.get("step_done") or not args.get("workspace"):
        return []
    for entry in (str(Path(__file__).resolve().parent), str(_WORK_END_DIR)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    import canonical_sync
    lines = []
    try:
        import scope
        for repo in scope.covered(Path(args["workspace"])):
            canon = canonical_sync.locate(repo)
            waiting = canonical_sync.unpublished(canon)
            if waiting:
                behind = canonical_sync.behind_remote(canon)
                lines.append(f"UNPUBLISHED={canon.repo} commits={waiting}"
                             + (f" behind={behind}" if behind else ""))
    except Exception as error:      # a notice must never stop the command it precedes
        lines.append(f"WARN=unpublished_work_not_checked detail={error}")
    return lines


def backup_lines(args: dict[str, str]) -> list[str]:
    """Work that has no current copy in the area store, and a timer that stopped (#729).

    On a command's first call. This area is collected first, so what is named
    here could not be copied; it is not merely newer than the last run.
    """
    if args.get("step_done") or not args.get("workspace"):
        return []
    try:
        import area_backup
        return area_backup.report(args["workspace"], args.get("project") or args["workspace"])
    except Exception as error:      # a notice must never stop the command it precedes
        return [f"WARN=backups_not_checked detail={error}"]


def apply_clone_guard(args: dict[str, str]) -> tuple[list[str], bool]:
    """Present a decision when work is attempted in a canonical repo of a clone family.

    In such a family the canonical repo is only the sync point (#553): work
    happens in <family>/clone/<repo>/. Work already on a branch in canonical
    is left to finish; only a start from the base branch triggers the decision.
    Inside a clone or a slot the parent directory holds a .slot file and this
    never fires.
    """
    from work_route import ROUTED
    if args.get("command", "") not in ROUTED or args.get("step_done"):
        return [], False
    if args.get("on_main") != "yes" or not args.get("project"):
        return [], False
    project = Path(args["project"]).resolve()
    family = project.parent
    if (family / ".slot").exists() or not (family / ".clone-enabled").exists():
        return [], False
    clone_dir = family / "clone" / project.name
    handler = str(Path(__file__).resolve().parent.parent / "work" / "handlers" / "clone-guard.md")
    if (clone_dir / ".slot").exists():
        project_clone = clone_dir / project.name
        workspaces = sorted(d for d in clone_dir.iterdir() if (d / ".workspace").exists())
        ws = workspaces[0] if workspaces else None
        lines = [
            "ACTION=decision",
            "DECISION=clone_guard",
            f"DETAIL=work on {project.name} happens in its clone, not in the canonical repo",
            "OPTIONS=open_clone,stop",
            f"HANDLER={handler}",
            f"CLONE={clone_dir}",
            f"PROJECT={project_clone}",
        ]
        if ws:
            lines.append(f"WORKSPACE={ws}")
            lines.append(f"NEXT=open the session in {ws} (workspace) and run work there")
        else:
            lines.append(f"NEXT=open the session in {project_clone} and run work there")
    else:
        script = Path(__file__).resolve().parent / "clone_manager.py"
        lines = [
            "ACTION=decision",
            "DECISION=clone_guard",
            f"DETAIL={family.name} uses clones and {project.name} has none yet",
            "OPTIONS=create_and_open,stop",
            f"HANDLER={handler}",
            f"FAMILY_ROOT={family}",
            f"REPO={project.name}",
            f"CREATE_CMD=python3 {script} create family_root={family} repo={project.name}",
        ]
    return lines, True


def apply_alignment(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """Check that project and workspace agree before anything is routed.

    Four states are repaired without asking (see alignment_repair). project_behind
    and workspace_other are gated: repaired only when the workspace branch is
    stale (not the queue's active branch), otherwise a decision. Any other
    disagreement stops with ACTION=decision. Skipped for mid-pipeline calls,
    named starts, single-repo setups, and slots.
    """
    from work_route import ROUTED
    command = args.get("command", "")
    # wrap and end mark, land and publish: they must not start from repos that
    # disagree about which branch the work is on.
    if command not in ROUTED + ("wrap", "end") or args.get("step_done"):
        return args, [], False
    if command == "start" and args.get("issue_n"):
        return args, [], False
    if not args.get("project") or not args.get("workspace"):
        return args, [], False
    project, workspace = Path(args["project"]), Path(args["workspace"])
    if project.resolve() == workspace.resolve():
        return args, [], False

    from alignment import detect
    from alignment_repair import REPAIRABLE, repair
    base = args.get("base_branch", "main")
    found = detect(project, workspace, base)
    if found.state in ("on_base", "aligned"):
        return args, [], False

    def decision(reason: str, detail: str) -> tuple[dict[str, str], list[str], bool]:
        return args, [f"ALIGNMENT={found.state}", "ACTION=decision",
                      f"DECISION=alignment_{reason}", f"DETAIL={detail}",
                      f"OPTIONS={ALIGNMENT_OPTIONS.get(reason, 'resolve_then_retry')}"], True

    if found.state == "queue_mismatch":
        from queue_io import read_queue
        tree = read_queue(_queue_dir(args))
        if tree is None:
            return args, [], False
        from plan_manager import flatten_leaves
        _active = next((l for l in flatten_leaves(tree) if l.active), None)
        if _active is None:
            return args, [], False  # a branch name left by finished work; routing decides
        return decision("queue_mismatch", found.detail)

    if found.state == "project_behind":
        from queue_io import read_queue
        tree = read_queue(_queue_dir(args))
        if tree and tree.state.get("branch", "") == found.workspace_branch:
            return decision("project_behind", found.detail)

    if found.state == "workspace_other":
        from queue_io import read_queue
        tree = read_queue(_queue_dir(args))
        if not tree:
            return decision("workspace_other", found.detail)
        if tree.state.get("branch", "") == found.workspace_branch:
            return decision("workspace_other", found.detail)

    if found.state not in REPAIRABLE:
        return decision(found.state, found.detail)

    result = repair(found, project, workspace, base)
    if not result.ok:
        return decision(result.reason, result.detail)
    aligned = dict(args)
    if found.state == "project_behind":
        aligned["branch"] = base
        aligned["on_main"] = "yes"
    else:
        aligned["branch"] = found.project_branch
        aligned["on_main"] = "no"
    lines = [f"ALIGNMENT_REPAIRED={found.state}"]
    if result.actions:
        lines.append("ALIGNMENT_ACTIONS=" + "; ".join(result.actions))
    return aligned, lines, False


def level_before_queue_write(args: dict[str, str]) -> tuple[list[str], bool]:
    """Bring a clone's workspace level with canonical before the queue is written (#567).

    A start writes the queue (item added, made active) and only then runs the
    pipeline's sync step. With the workspace clone behind canonical, that
    uncommitted write stopped the catch-up, the branch was cut from a stale
    base, and the queue collided at landing. So the catch-up comes first, on
    disk, no network; a clone that cannot be made level stops the start.
    """
    workspace = args.get("workspace", "")
    if not workspace or not (Path(workspace) / ".git").exists():
        return [], False
    import canonical_sync
    try:
        state = canonical_sync.follow(Path(workspace))
    except canonical_sync.SyncError as error:
        return ["ACTION=decision", "DECISION=workspace_not_level",
                f"DETAIL={error.detail}",
                "OPTIONS=fix_the_clone_then_retry"], True
    if state in ("diverged", "blocked"):
        why = ("holds commits canonical lacks and lacks commits canonical has"
               if state == "diverged" else
               "is behind canonical and has uncommitted changes in the way")
        return ["ACTION=decision", "DECISION=workspace_not_level",
                f"DETAIL={Path(workspace).name}: its base branch {why}",
                "OPTIONS=commit_or_land_the_workspace_changes_then_retry,"
                "start_anyway_from_the_stale_base"], True
    return ([f"WORKSPACE_FOLLOWED={state}"] if state == "fast-forward" else []), False


def _plan_manager():
    slot_dir = str(_PLAN_MANAGER.parent)
    if slot_dir not in sys.path:
        sys.path.insert(0, slot_dir)
    import plan_manager
    return plan_manager


def _move_to_top(pm, queue_path: Path, wanted, leaves) -> None:
    """Move an item to the front of the open items in the queue.

    Done-but-not-closed and completed items keep their position (they must
    land in order). The wanted item moves ahead of other open items.
    """
    done_or_closed = [l.ref for l in leaves if l.completed or l.done_branch]
    open_items = [l.ref for l in leaves if not l.completed and not l.done_branch]
    if wanted in open_items:
        open_items.remove(wanted)
        open_items.insert(0, wanted)
    pm.reorder_queue(queue_path, done_or_closed + open_items)


def _named_start(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """`start issue_n=N`: the user named the issue, so nothing is chosen here, but
    the queue must say what is being worked on before anything is branched (#561).

    The item is added when the queue lacks it, made active, and becomes what the
    work covers. Anything that would displace other work, or reopen finished
    work, stops with a decision and changes nothing.
    """
    from queue_io import read_queue
    queue_dir = _queue_dir(args)
    tree = read_queue(queue_dir)
    number = args["issue_n"].lstrip("#")
    repo = args.get("issue_repo") or (tree.state.get("issue-repo", "") if tree else "") \
        or args.get("owner_repo", "")
    if tree is None:
        return args, [], False  # no queue; the pipeline scaffolds it
    if not number.isdigit():
        return args, [], False
    if not repo:
        return args, ["ACTION=error", "ERROR=no_repo_name",
                       "DETAIL=queue exists but no repo name could be resolved from CLAUDE.md "
                       "(needs 'GitHub repo:' or 'Repository:' field)"], True
    pm = _plan_manager()
    from plan_manager import flatten_leaves
    leaves = flatten_leaves(tree)
    wanted = pm.IssueRef.parse(f"{repo}#{number}")
    def same(item):  # noqa: E731
        return item.ref == wanted
    item = next((i for i in leaves if same(i)), None)
    active = next((l for l in leaves if l.active), None)
    lines = ["ROUTE_REASON=named_start", f"ISSUE={wanted}"]

    def decision(reason: str, detail: str, options: str):
        return args, lines[1:] + ["ACTION=decision", f"DECISION={reason}",
                                  f"DETAIL={detail}", f"OPTIONS={options}"], True

    if item is not None and item.completed:
        return decision("named_issue_already_closed",
                        f"{wanted} is closed in the queue",
                        "add_it_again_as_new_work,pick_another_issue")
    if item is not None and item.done_branch:
        return decision("named_issue_done_awaiting_close",
                        f"{wanted} is finished on {item.done_branch} and waiting for work end",
                        "work_end,keep_working_on_its_branch")
    if active is not None and not same(active):
        return decision("another_item_active",
                        f"{active.ref} is active; starting {wanted} would displace it",
                        "start_now_push_active_down,queue_after_active,continue_current")

    routed = dict(args)
    if item is not None and item.active and tree.state.get("branch", ""):
        state_branch = tree.state["branch"]
        project = args.get("project", "")
        if project and Path(project).is_dir():
            if not _repos_with_branch(project, args.get("slot_path", ""), state_branch):
                return args, lines[1:] + [
                    "ACTION=decision", "DECISION=active_branch_missing",
                    f"DETAIL={wanted} is active on {state_branch} but that branch "
                    f"does not exist — start fresh or fix the branch",
                    "OPTIONS=start_fresh,fix_branch"], True
        routed["command"] = "continue"
        routed.pop("issue_n", None)
        return routed, ["ROUTE_REASON=named_issue_already_started", f"ISSUE={wanted}",
                        "COMMAND=continue"], False

    from queue_io import ensure_queue_file
    ensure_queue_file(queue_dir)
    queue_path = queue_dir / ".plan"
    try:
        if item is None:
            pm.append_to_queue(queue_path, [pm.QueueItem(
                ref=wanted, title=args.get("issue_title") or f"issue {number}")],
                skip_state_check=True)
            lines.append(f"QUEUED={wanted}")
        elif not item.active:
            _move_to_top(pm, queue_path, wanted, leaves)
            lines.append(f"MOVED_TO_TOP={wanted}")
        activated = pm.activate(queue_path, ref=str(wanted))
    except (pm.ActivateError, ValueError) as e:
        return args, lines + ["ACTION=error", "ERROR=named_start_failed", f"DETAIL={e}"], True
    # Moving an open item to the top already makes it the active one.
    if not activated["already"] or (item is not None and not item.active):
        lines.append(f"ACTIVATED={wanted}")
    routed["issue_n"] = number
    routed["issue_repo"] = repo
    routed["covers"] = str(wanted)
    if activated.get("title"):
        routed.setdefault("issue_title", activated["title"])
    lines.append("COMMAND=start")
    return routed, lines, False


def apply_move_on_gate(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """Handle the user's response to the current_item_not_released gate.

    When step_done=move_on_gate arrives, execute the chosen option (mark-done,
    defer-active, or move-down) and re-route as continue so the next item
    starts.  If the choice is continue_current, re-route as continue on the
    current item.  Any other step_done is left untouched.
    """
    if args.get("step_done") != "move_on_gate":
        return args, [], False
    choice = args.get("choice", "")
    if not choice:
        return args, ["ACTION=error", "ERROR=missing_choice",
                      "DETAIL=step_done=move_on_gate requires choice=done|deferred|move_down|continue_current"], True

    queue_file = _decided_queue_file(args)
    result = dict(args)
    lines: list[str] = []

    if choice == "continue_current":
        result["command"] = "continue"
        for key in ("step_done", "choice", "reason", "position"):
            result.pop(key, None)
        lines.append("GATE_CHOICE=continue_current")
        return result, lines, False

    if not queue_file:
        return args, ["ACTION=error", "ERROR=no_queue_file",
                      "DETAIL=cannot execute gate choice without a queue file"], True

    if choice == "done":
        refused, stop = _refuse_without_code(args)
        if stop:
            return args, refused, True
        done = run_script(
            _mark_done_command(queue_file, args)
            or ["python3", str(_PLAN_MANAGER), "mark-done", str(queue_file), "on-main=yes"],
            workspace=queue_file.parent)
        lines.append("GATE_CHOICE=done")
        if done.get("ERROR"):
            lines += ["ACTION=error", "ERROR=mark_done_failed",
                      f"DETAIL={done.get('ERROR')}"]
            return args, lines, True
    elif choice == "deferred":
        reason = args.get("reason", "deferred via move-on gate")
        done = run_script(["python3", str(_PLAN_MANAGER), "defer-active",
                           str(queue_file), f"reason={reason}"],
                          workspace=queue_file.parent)
        lines.append("GATE_CHOICE=deferred")
        if done.get("ERROR"):
            lines += ["ACTION=error", "ERROR=defer_failed",
                      f"DETAIL={done.get('ERROR')}"]
            return args, lines, True
    elif choice == "move_down":
        position = args.get("position", "end")
        done = run_script(["python3", str(_PLAN_MANAGER), "move-down",
                           str(queue_file), f"position={position}"],
                          workspace=queue_file.parent)
        lines.append("GATE_CHOICE=move_down")
        if done.get("ERROR"):
            lines += ["ACTION=error", "ERROR=move_down_failed",
                      f"DETAIL={done.get('ERROR')}"]
            return args, lines, True
    else:
        return args, ["ACTION=error", "ERROR=invalid_choice",
                      f"DETAIL=unknown choice '{choice}'; expected done|deferred|move_down|continue_current"], True

    result["command"] = "continue"
    for key in ("step_done", "choice", "reason", "position"):
        result.pop(key, None)
    return result, lines, False


def apply_named_start_gate(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """Handle the user's response to the another_item_active decision.

    Options:
    - start_now_push_active_down: deactivate the current active item, push it
      one position down (after the wanted item), move the wanted item to the
      top of open items, and activate it. Re-route as start.
    - queue_after_active: add the wanted item to the queue right after the
      current active item (or move it there if already in the queue). Keep
      working on the current item. Re-route as continue.
    - continue_current: ignore the start request, keep working.
    """
    if args.get("step_done") != "named_start_gate":
        return args, [], False
    choice = args.get("choice", "")
    if not choice:
        return args, ["ACTION=error", "ERROR=missing_choice",
                      "DETAIL=step_done=named_start_gate requires choice="
                      "start_now_push_active_down|queue_after_active|continue_current"], True

    result = dict(args)
    lines: list[str] = []

    if choice == "continue_current":
        result["command"] = "continue"
        for key in ("step_done", "choice", "issue_n"):
            result.pop(key, None)
        lines.append("GATE_CHOICE=continue_current")
        return result, lines, False

    queue_file = _decided_queue_file(args)
    if not queue_file:
        return args, ["ACTION=error", "ERROR=no_queue_file",
                      "DETAIL=cannot execute gate choice without a queue file"], True

    pm = _plan_manager()
    tree = pm.parse_plan(queue_file)
    leaves = pm.flatten_leaves(tree)
    number = args.get("issue_n", "").lstrip("#")
    repo = args.get("issue_repo", "")
    wanted = pm.IssueRef.parse(f"{repo}#{number}") if repo and number else None
    if not wanted:
        return args, ["ACTION=error", "ERROR=missing_issue",
                      "DETAIL=issue_n and issue_repo are required"], True

    item_in_queue = any(l.ref == wanted for l in leaves)

    if choice == "start_now_push_active_down":
        if not item_in_queue:
            pm.append_to_queue(queue_file, [pm.QueueItem(
                ref=wanted, title=args.get("issue_title") or f"issue {number}")],
                skip_state_check=True)
            lines.append(f"QUEUED={wanted}")
            tree = pm.parse_plan(queue_file)
            leaves = pm.flatten_leaves(tree)
        _move_to_top(pm, queue_file, wanted, leaves)
        lines.append(f"MOVED_TO_TOP={wanted}")
        try:
            activated = pm.activate(queue_file, ref=str(wanted))
        except pm.ActivateError:
            pass
        lines.append("GATE_CHOICE=start_now_push_active_down")
        result["command"] = "start"
        result["covers"] = str(wanted)
        for key in ("step_done", "choice"):
            result.pop(key, None)
        return result, lines, False

    if choice == "queue_after_active":
        active = next((l for l in leaves if l.active), None)
        if not item_in_queue:
            pm.append_to_queue(queue_file, [pm.QueueItem(
                ref=wanted, title=args.get("issue_title") or f"issue {number}")],
                skip_state_check=True)
            lines.append(f"QUEUED={wanted}")
        if active:
            done_or_closed = [l.ref for l in leaves if l.completed or l.done_branch]
            open_items = [l.ref for l in leaves if not l.completed and not l.done_branch]
            if wanted in open_items:
                open_items.remove(wanted)
            active_idx = next((i for i, r in enumerate(open_items) if r == active.ref), 0)
            open_items.insert(active_idx + 1, wanted)
            pm.reorder_queue(queue_file, done_or_closed + open_items, keep_active=True)
            lines.append(f"QUEUED_AFTER={active.ref}")
        lines.append("GATE_CHOICE=queue_after_active")
        result["command"] = "continue"
        for key in ("step_done", "choice", "issue_n"):
            result.pop(key, None)
        return result, lines, False

    return args, ["ACTION=error", "ERROR=invalid_choice",
                  f"DETAIL=unknown choice '{choice}'; expected "
                  "start_now_push_active_down|queue_after_active|continue_current"], True


def apply_branch_decision(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """Handle branch_matches_no_open_item decisions.

    When step_done=branch_decision arrives, execute the chosen option.
    switch_to_base_branch checks out the base branch in both project and
    workspace repos, then re-routes as continue.
    """
    if args.get("step_done") != "branch_decision":
        return args, [], False
    choice = args.get("choice", "")
    if not choice:
        return args, ["ACTION=error", "ERROR=missing_choice",
                      "DETAIL=step_done=branch_decision requires choice=switch_to_base_branch|add_item_for_this_branch"], True

    result = dict(args)
    lines: list[str] = []

    if choice == "switch_to_base_branch":
        base = args.get("base_branch", "main")
        from git_util import git
        for repo_key in ("project", "workspace"):
            repo_path = args.get(repo_key, "")
            if not repo_path or not Path(repo_path).is_dir():
                continue
            current = git(Path(repo_path), "branch", "--show-current")
            if current.stdout.strip() == base:
                continue
            checkout = git(Path(repo_path), "checkout", base)
            if checkout.returncode != 0:
                lines += ["ACTION=error", "ERROR=checkout_failed",
                           f"DETAIL=git checkout {base} failed in {repo_key}: {checkout.stderr.strip()}"]
                return args, lines, True
            lines.append(f"SWITCHED={repo_key}:{base}")
        result["command"] = "continue"
        result["branch"] = base
        result["on_main"] = "yes"
        for key in ("step_done", "choice"):
            result.pop(key, None)
        return result, lines, False

    return args, ["ACTION=error", "ERROR=invalid_choice",
                  f"DETAIL=unknown choice '{choice}'; expected switch_to_base_branch|add_item_for_this_branch"], True


def _read_paused_branches(args: dict[str, str]) -> list[str] | None:
    workspace = args.get("workspace", "")
    if not workspace:
        return None
    stack_file = Path(workspace) / ".pause-stack"
    if not stack_file.exists():
        return None
    branches = []
    for line in stack_file.read_text().splitlines():
        parts = line.strip().split("|")
        if parts:
            branches.append(parts[0].strip())
    return branches if branches else None


def _is_active_branch_stamped(queue, args: dict[str, str]) -> bool:
    """Check if the active item's branch has been stamped closed."""
    if queue is None:
        return False
    state_branch = queue.state.get("branch", "")
    if not state_branch:
        return False
    project = args.get("project", "")
    if not project or not Path(project).is_dir():
        return False
    from git_util import git
    result = git(Path(project), "log", "-1", "--format=%s", state_branch)
    if result.returncode != 0:
        return False
    return result.stdout.strip().startswith("chore: branch closed")


def apply_state_assertions(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """Hard-stop on state inconsistency instead of silent reconciliation (#717).

    Runs after alignment, before response handlers and routing. Replaces
    apply_reconciliation: detected inconsistencies now stop the pipeline
    with ASSERTION_FAILED= instead of being silently fixed.
    """
    from work_route import ROUTED
    command = args.get("command", "")
    if command not in ROUTED or args.get("step_done"):
        return args, [], False

    from queue_io import read_queue
    queue_dir = _queue_dir(args)
    queue = read_queue(queue_dir)
    if queue is None:
        return args, [], False

    branch = args.get("branch", "")
    base = args.get("base_branch", "main")
    stamped = _is_active_branch_stamped(queue, args)
    paused = _read_paused_branches(args)

    from state_assertions import run_all
    failures = run_all(
        queue, command=command, branch=branch,
        base_branch=base, stamped=stamped, paused_branches=paused)

    if not failures:
        return args, [], False

    lines = []
    for f in failures:
        lines.append(f"ASSERTION_FAILED={f['assertion']}")
        lines.append(f"ASSERTION_DETAIL={f['detail']}")
    lines.append("ACTION=error")
    lines.append("ERROR=state_inconsistency")
    lines.append(f"DETAIL={len(failures)} state assertion(s) failed — "
                 f"fix the inconsistency before continuing")
    return args, lines, True


def apply_route(args: dict[str, str]) -> tuple[dict[str, str], list[str], bool]:
    """Turn `continue`/`next` into the pipeline the queue calls for.

    Returns (args, lines to print, stop). On a first call only: a call that
    reports a finished step (`step_done=`) is already inside a pipeline and
    names it.
    """
    from work_route import ROUTED, route
    command = args.get("command", "")
    if command not in ROUTED or args.get("step_done"):
        return args, [], False
    # Before the queue is read or written: a clone's workspace catches up with
    # canonical. Only a start from the base branch is stopped by a clone that
    # cannot catch up; work already on a branch carries on.
    level_lines, level_stop = level_before_queue_write(args)
    if level_stop:
        if args.get("on_main") == "yes":
            return args, level_lines, True
        level_lines = []
    if command == "start" and args.get("issue_n"):
        named_args, named_lines, named_stop = _named_start(args)
        return named_args, level_lines + named_lines, named_stop
    from queue_io import read_queue
    queue_dir = _queue_dir(args)
    queue = read_queue(queue_dir)
    branch = args.get("branch", "")
    base = args.get("base_branch", "main")
    depth = args.get("stack_depth", "0")
    stamped = _is_active_branch_stamped(queue, args)
    paused = _read_paused_branches(args)
    r = route(command, queue, "" if args.get("on_main") == "yes" else branch, base,
              stack_depth=int(depth) if depth.isdigit() else 0,
              active_branch_stamped=stamped,
              paused_branches=paused)
    if r.reason == "no_queue":
        return args, [], False

    lines = level_lines + [f"ROUTE_REASON={r.reason}"]
    if r.issue:
        lines.append(f"ISSUE={r.issue}")
    if r.offer:
        lines.append("OFFER=wrap_or_continue")
        from plan_manager import flatten_leaves as _fl
        _done = [l for l in _fl(queue) if l.done_branch]
        lines.append("DONE_ITEMS=" + ",".join(
            f"{i.ref}@{i.done_branch}" for i in _done))
        if r.next_item:
            lines.append(f"NEXT_ITEM={r.next_item}")
            lines.append(f"NEXT_TITLE={r.next_title}")
            lines.append(f"NEXT_SCALE={r.next_scale}")
            lines.append(f"NEXT_COMPLEXITY={r.next_complexity}")
        lines.append(f"DONE_WAITING={r.done_waiting}")
    elif r.done_waiting:
        lines.append(f"DONE_WAITING={r.done_waiting}")

    if r.stop:
        if r.stop == "decision":
            if r.reason == "active_branch_not_checked_out":
                options = "checkout_active_branch,start_over_from_here"
            elif r.reason == "current_item_not_released":
                project_path = args.get("project", "")
                if project_path and Path(project_path).is_dir():
                    from git_util import git
                    status = git(Path(project_path), "status", "--porcelain")
                    if status.stdout.strip():
                        dirty_files = status.stdout.strip()
                        lines = [f"ROUTE_REASON={r.reason}", f"ISSUE={r.issue}",
                                 "ACTION=stop",
                                 f"DETAIL={r.issue} has uncommitted changes:\n{dirty_files}",
                                 "NEXT=commit or stash the changes, then try again"]
                        return args, lines, True
                options = "done,deferred,move_down,continue_current"
            elif r.reason == "on_completed_branch":
                options = "switch_to_base_branch"
            elif r.reason == "item_never_started":
                options = "start_it,defer_it"
            elif r.reason == "paused_items_all_closed":
                options = "clear_stack,switch_to_base_branch"
            else:
                options = "switch_to_base_branch,add_item_for_this_branch"
            lines += ["ACTION=decision", f"DECISION={r.reason}", f"DETAIL={r.detail}",
                      f"OPTIONS={options}"]
        else:
            lines += ["ACTION=stop", f"DETAIL={r.detail}",
                      "NEXT=work end" if r.stop == "end"
                      else "NEXT=work find, or work start #N"]
        return args, lines, True

    if r.activate:
        _slot_dir = str(_PLAN_MANAGER.parent)
        if _slot_dir not in sys.path:
            sys.path.insert(0, _slot_dir)
        import plan_manager
        from queue_io import ensure_queue_file
        ensure_queue_file(queue_dir)
        _qp = queue_dir / ".plan"
        try:
            plan_manager.activate(_qp, ref=r.activate)
        except (plan_manager.ActivateError, ValueError) as e:
            lines += ["ACTION=error", "ERROR=activate_failed", f"DETAIL={e}"]
            return args, lines, True
        lines.append(f"ACTIVATED={r.activate}")

    routed = dict(args)
    routed["command"] = r.run
    if r.run == "start":
        repo, _, number = r.issue.rpartition("#")
        routed.setdefault("issue_n", number)
        routed.setdefault("issue_title", r.title)
        routed.setdefault("issue_repo", repo)
    if r.activate:
        routed["covers"] = r.activate
    lines.append(f"COMMAND={r.run}")
    return routed, lines, False


RUN_KEY = "_run"
RUN_COMPLETE = "_run_complete"


def run_key(args: dict[str, str]) -> str:
    """What one run of a pipeline is about: the command and the issue or branch."""
    command = args.get("command", "")
    if command in ("wrap", "end"):
        # One wrap or end at a time per workspace, whatever it is about. Marking
        # the item done makes the next item the active one and landing moves the
        # checkout to the base branch: keyed on either, a retry after a failed
        # step looked like a new run and started again from the review.
        return command
    subject = args.get("issue_n") or args.get("covers") or args.get("branch", "")
    return f"{command}:{subject}"


def begin_run(args: dict[str, str]) -> bool:
    """Step progress belongs to one run of one pipeline for one issue (#562, #685).

    Clears progress when the run key changes (new issue or command). Resumes
    when the key matches an incomplete run. Previously a `step_done` arg
    bypassed this entirely, which meant stale progress from a completed run
    survived when routing transitioned from one item to another via decision
    responses — the new start saw create_branches=done from the old item
    and skipped branch creation.
    """
    if args.get("command", "") not in PIPELINES:
        return False
    from progress import Progress
    workspace = Path(args.get("workspace", "."))
    if not workspace.is_dir():
        return False
    progress = Progress.load(workspace)
    key = run_key(args)
    if progress.get(RUN_KEY) == key and progress.get(RUN_COMPLETE) != "yes":
        return False
    fresh = Progress()
    fresh.set(RUN_KEY, key)
    fresh.save(workspace)
    return True


def end_run(workspace: Path) -> None:
    """Record that the run finished, so the next first call starts clean."""
    from progress import Progress
    progress = Progress.load(workspace)
    progress.set(RUN_COMPLETE, "yes")
    progress.save(workspace)


def start_made_no_branch(args: dict[str, str]) -> str:
    """After `start` reports complete: "" when the project is on a working
    branch, otherwise why not. A start that leaves the project on its base
    branch did nothing, whatever its steps recorded."""
    project = args.get("project", "")
    if not project or not Path(project).is_dir():
        return ""
    from git_util import git
    head = git(Path(project), "symbolic-ref", "--short", "-q", "HEAD")
    branch = head.stdout.strip() if head.returncode == 0 else ""
    base = args.get("base_branch", "main")
    if branch == base:
        return f"{Path(project).name} is still on {base}: no working branch was created"
    return ""


def build_context(args: dict[str, str]) -> WorkContext:
    ws = Path(args.get("workspace", "."))
    proj = Path(args.get("project", "."))
    from progress import Progress
    progress = Progress.load(ws)
    branch = args.get("branch", "")
    base = args.get("base_branch", "main")
    current_run = run_key(args)
    saved = progress.get("branch_name_produced")
    saved_run = progress.get(RUN_KEY)
    if saved and saved_run == current_run:
        branch = saved
    elif branch == base or not branch:
        fallback = args.get("branch_name", "")
        if fallback:
            branch = fallback
    from repo_state import classify_repos as _classify_repos
    repos = _classify_repos(
        project=proj,
        workspace=ws,
        branch=branch,
        base_branch=base,
        slot_path=Path(args["slot_path"]) if args.get("slot_path") else None,
    )
    return WorkContext(
        workspace=ws,
        project=proj,
        branch=branch,
        base_branch=base,
        on_main=args.get("on_main", "no") == "yes",
        in_slot=args.get("in_slot", "no") == "yes",
        covers=args.get("covers", ""),
        issue_repo=args.get("issue_repo", ""),
        progress=progress,
        plan_path=_decided_queue_file(args),
        slot_path=Path(args["slot_path"]) if args.get("slot_path") else None,
        family_root=Path(args["family_root"]) if args.get("family_root") else None,
        command=args.get("command", ""),
        issue_n=args.get("issue_n", ""),
        issue_title=args.get("issue_title", ""),
        owner_repo=args.get("owner_repo", ""),
        meta_state=args.get("meta_state", ""),
        has_handoff=args.get("has_handoff", "no") == "yes",
        handoff_path=Path(args["handoff_path"]) if args.get("handoff_path") else None,
        has_platform_doc=args.get("has_platform_doc", "no") == "yes",
        has_protocols_dir=args.get("has_protocols_dir", "no") == "yes",
        flyway_next_v=args.get("flyway_next_v", "none"),
        design_repo_key=args.get("design_repo_key", ""),
        remove=args.get("remove", "") in ("yes", "true", "1"),
        repos=repos,
    )


# ---------------------------------------------------------------------------
# Pause pipeline — entirely mechanical
# ---------------------------------------------------------------------------

PAUSE_STEPS: list[StepDef] = [
    StepDef("wip_commit_project", "pause", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_PAUSE_DIR / "pause_exec.py"), "commit-wip",
                str(ctx.project), f"message=WIP: pause {ctx.branch}"]),
    StepDef("wip_commit_workspace", "pause", StepType.MECHANICAL,
            skip_fn=lambda ctx: ctx.workspace.resolve() == ctx.project.resolve(),
            script_fn=lambda ctx: [
                "python3", str(_WORK_PAUSE_DIR / "pause_exec.py"), "commit-wip",
                str(ctx.workspace), f"message=WIP: pause {ctx.branch}"]),
    StepDef("push_and_stack", "pause", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_PAUSE_DIR / "pause_exec.py"), "push-and-stack",
                str(ctx.workspace), str(ctx.project),
                f"branch={ctx.branch}", f"issue={ctx.issue_n}",
                f"base-branch={ctx.base_branch}"]),
]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _sync_queue_branch_script(ctx):
    if not ctx.branch:
        return None
    return ["python3", str(_PLAN_MANAGER),
            "set-state", _queue_file(ctx),
            f"key=branch", f"value={ctx.branch}"]


# ---------------------------------------------------------------------------
# Resume pipeline — stack pick (judgment) + mechanical restore
# ---------------------------------------------------------------------------

def _skip_single_stack(ctx) -> bool:
    """Skip stack_pick when there is 0 or 1 entry. With exactly 1, auto-select
    the branch so subsequent steps use it (#720)."""
    from stack import read_entries
    stack_path = ctx.workspace / ".pause-stack"
    entries = read_entries(stack_path)
    if len(entries) > 1:
        return False
    if len(entries) == 1:
        entry = entries[0]
        ctx.progress.set("selected_branch", entry.branch)
        update_progress(ctx.workspace, "selected_branch", entry.branch)
    return True


def _selected_branch(ctx) -> str:
    return ctx.progress.get("selected_branch") or ctx.branch


RESUME_STEPS: list[StepDef] = [
    StepDef("stack_pick", "resume", StepType.JUDGMENT,
            skip_fn=_skip_single_stack,
            action_context_fn=lambda ctx: {"CONTEXT": "stack_pick"},
            handler="handlers/stack-pick.md"),
    StepDef("pop_stack", "resume", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_RESUME_DIR / "resume_exec.py"),
                "pop-stack", str(ctx.workspace),
                f"branch={_selected_branch(ctx)}"]),
    StepDef("checkout_branches", "resume", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_RESUME_DIR / "resume_exec.py"),
                "checkout-branches",
                str(ctx.project), str(ctx.workspace),
                f"branch={_selected_branch(ctx)}"]),
    StepDef("rebase", "resume", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_RESUME_DIR / "resume_exec.py"), "rebase",
                str(ctx.project), str(ctx.workspace),
                f"base-branch={ctx.base_branch}"]),
    StepDef("reset_wip", "resume", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_RESUME_DIR / "resume_exec.py"), "reset-wip",
                str(ctx.project), str(ctx.workspace)]),
    StepDef("sync_queue_branch", "resume", StepType.MECHANICAL,
            script_fn=_sync_queue_branch_script),
    StepDef("context_resume", "resume", StepType.JUDGMENT,
            action_context_fn=lambda ctx: {"CONTEXT": "load_context"}),
]


# ---------------------------------------------------------------------------
# Start pipeline — branch creation + context setup
# ---------------------------------------------------------------------------

def _skip_issue_resolved(ctx) -> bool:
    return bool(ctx.issue_n)


def _skip_no_platform_doc(ctx) -> bool:
    return not ctx.has_platform_doc


def _recover_plan_context(ctx: WorkContext) -> dict[str, str]:
    marker = ctx.workspace / ".orphaned-plan"
    if not marker.exists():
        return {"CONTEXT": "recover_plan_offer"}
    try:
        data = json.loads(marker.read_text())
    except (json.JSONDecodeError, OSError):
        data = {}
    return {
        "CONTEXT": "recover_plan_offer",
        "ORPHANED_BRANCH": data.get("branch", ""),
        "ORPHANED_REMAINING": str(data.get("remaining", 0)),
        "ORPHANED_NEXT": data.get("next_title", ""),
    }


def _skip_no_protocols(ctx) -> bool:
    return not ctx.has_protocols_dir


def _skip_scaffold_queue_exists(ctx) -> bool:
    """Skip scaffold when a queue already exists with items (#666).

    Scaffold creates a fresh .plan — if one already exists with unchecked
    items, overwriting it silently destroys the queue. When a queue exists,
    work start just needs to update the branch field.

    When skipping, writes the branch field to the queue since scaffold
    would have done that (#664). Only writes when the branch is a real
    working branch, not empty or the base branch (#668).
    """
    from queue_io import queue_dir, read_queue
    tree = read_queue(ctx.workspace)
    if tree and tree.queue:
        qd = queue_dir(ctx.workspace)
        is_working_branch = (ctx.branch
                             and ctx.branch != ctx.base_branch)
        if is_working_branch and tree.state.get("branch", "") != ctx.branch:
            from plan_io import write_field
            write_field(qd / ".plan", "branch", ctx.branch)
        return True
    return False


def _skip_flyway_none(ctx) -> bool:
    return ctx.flyway_next_v == "none"


def _process_pending_archives_script(ctx):
    if not ctx.family_root:
        return None
    slot_cli = _project_dir.parent / "work-slot" / "slot_manager.py"
    return ["python3", str(slot_cli), "process-archive-requests", str(ctx.family_root)]


START_STEPS: list[StepDef] = [
    StepDef("process_archive_requests", "start", StepType.MECHANICAL,
            skip_fn=lambda ctx: not ctx.family_root,
            script_fn=_process_pending_archives_script),
    StepDef("sync_main", "start", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "branch_create.py"), "sync-main",
                str(ctx.project), str(ctx.workspace),
                f"base={ctx.base_branch}"]),
    StepDef("resolve_issue", "start", StepType.JUDGMENT,
            skip_fn=_skip_issue_resolved,
            action_context_fn=lambda ctx: {
                "CONTEXT": "resolve_issue",
                "OWNER_REPO": ctx.owner_repo},
            handler="handlers/resolve-issue.md"),
    StepDef("stacked_pr_detect", "start", StepType.MECHANICAL,
            skip_fn=lambda ctx: not ctx.issue_n),
    StepDef("branch_name", "start", StepType.JUDGMENT,
            action_context_fn=lambda ctx: {
                "CONTEXT": "branch_name",
                "ISSUE_N": ctx.issue_n,
                "ISSUE_TITLE": ctx.issue_title},
            handler="handlers/branch-name.md"),
    StepDef("flyway_scan", "start", StepType.MECHANICAL,
            skip_fn=_skip_flyway_none,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "flyway_scan.py"),
                str(ctx.project), ctx.base_branch]),
    StepDef("create_branches", "start", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "branch_create.py"),
                "create-branches",
                str(ctx.project), str(ctx.workspace),
                f"branch={ctx.branch}",
                f"base={ctx.base_branch}"]),
    StepDef("recover_plan", "start", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "recover_plan.py"),
                f"workspace={ctx.workspace}",
                f"project={ctx.project}",
                f"branch={ctx.branch}"]),
    StepDef("recover_plan_offer", "start", StepType.JUDGMENT,
            skip_fn=lambda ctx: not (ctx.workspace / ".orphaned-plan").exists(),
            action_context_fn=_recover_plan_context,
            handler="handlers/recover-plan-offer.md"),
    StepDef("design_routing", "start", StepType.MECHANICAL),
    StepDef("duplicate_check", "start", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "duplicate_check.py"),
                f"covers={ctx.covers}",
                f"issue-repo={ctx.issue_repo}"]),
    StepDef("scaffold", "start", StepType.MECHANICAL,
            skip_fn=_skip_scaffold_queue_exists,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "scaffold.py"),
                str(ctx.workspace),
                f"branch={ctx.branch}",
                f"project-sha={ctx.progress.get('project_sha', '')}",
                f"date={ctx.progress.get('date', '')}",
                f"issue={ctx.issue_n}",
                f"issue-repo={ctx.issue_repo}",
                f"covers={ctx.covers}",
                f"flyway-next-v={ctx.flyway_next_v}",
                f"design-repo={ctx.design_repo_key}"]),
    StepDef("commit_scaffold", "start", StepType.MECHANICAL,
            skip_fn=_skip_scaffold_queue_exists,
            script_fn=lambda ctx: [
                "python3", str(_WORK_START_DIR / "branch_create.py"),
                "commit-scaffold",
                str(ctx.workspace), f"branch={ctx.branch}"]),
    StepDef("platform_coherence", "start", StepType.JUDGMENT,
            skip_fn=_skip_no_platform_doc,
            action_context_fn=lambda ctx: {"CONTEXT": "platform_coherence"},
            handler="handlers/platform-coherence.md"),
    StepDef("check_protocols", "start", StepType.JUDGMENT,
            skip_fn=_skip_no_protocols,
            action_context_fn=lambda ctx: {"CONTEXT": "check_protocols"},
            handler="handlers/check-protocols.md"),
    StepDef("garden_search", "start", StepType.MECHANICAL),
    StepDef("load_specs", "start", StepType.MECHANICAL),
    StepDef("check_intellij", "start", StepType.MECHANICAL),
    StepDef("brainstorm_offer", "start", StepType.JUDGMENT,
            action_context_fn=lambda ctx: {"CONTEXT": "brainstorm_offer"},
            handler="handlers/brainstorm-offer.md"),
]


# ---------------------------------------------------------------------------
# Continue pipeline — resume existing branch
# ---------------------------------------------------------------------------

def _skip_state_already_active(ctx) -> bool:
    return ctx.meta_state == "active"


CONTINUE_STEPS: list[StepDef] = [
    StepDef("auto_resolve_transient", "continue", StepType.MECHANICAL,
            skip_fn=_skip_state_already_active),
    StepDef("lifecycle_continue", "continue", StepType.LIFECYCLE,
            from_state="active", to_state="active", event="work_continue"),
    StepDef("sync_queue_branch", "continue", StepType.MECHANICAL,
            script_fn=_sync_queue_branch_script),
    StepDef("health_check", "continue", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_project_dir / "work_health.py"),
                "--scope", "entry",
                "--project", str(ctx.project),
                "--workspace", str(ctx.workspace),
                "--owner-repo", ctx.owner_repo] if ctx.owner_repo else None),
    StepDef("load_specs", "continue", StepType.MECHANICAL),
    StepDef("load_context", "continue", StepType.JUDGMENT,
            action_context_fn=lambda ctx: {
                "CONTEXT": "load_context",
                "META_STATE": ctx.meta_state,
                "HAS_HANDOFF": "yes" if ctx.has_handoff else "no",
                "HANDOFF_PATH": str(ctx.handoff_path) if ctx.handoff_path else ""},
            handler="handlers/load-context.md"),
]


# ---------------------------------------------------------------------------
# Next pipeline — advance to next issue in queue
# ---------------------------------------------------------------------------

_LIFECYCLE_FILES = frozenset({
    ".plan", ".active-slug", "JOURNAL.md", ".work-progress",
    ".wrap-log.jsonl", ".land-ledger.jsonl", ".pause-stack",
})


def _has_code_changes(repo: str, branch: str, base_branch: str) -> bool:
    """True when ``branch`` has source code commits of its own beyond lifecycle files.

    Returns True on the base branch (no fork point to compare).
    Returns False when the repo lacks the branch, or the branch has zero commits
    or only lifecycle file changes. Commits of the branch it is stacked on, and
    commits of the base branch picked up by a rebase, are not its own.
    """
    from branch_base import branch_exists, own_range
    from git_util import git
    if branch == base_branch:
        return True
    if not branch_exists(repo, branch):
        return False
    if not branch_exists(repo, base_branch):
        base_branch = "master" if base_branch == "main" else "main"
    result = git(repo, "log", "--format=", "--name-only",
                 own_range(repo, branch, base_branch), f"^{base_branch}")
    if result.returncode != 0:
        return True
    changed = {Path(f).name for f in result.stdout.strip().splitlines() if f.strip()}
    return bool(changed - _LIFECYCLE_FILES)


def _repos_with_branch(project: str, slot_path: str, branch: str) -> list[str]:
    """The project repos of this area that have ``branch``, the session's own first.

    In a slot the item may belong to any repo, not to the one the session stands
    in (#734). Empty when no repo has the branch.
    """
    from branch_base import branch_exists
    found = [project] if project and project != slot_path else []
    if slot_path:
        from slot_io import parse_slot
        info = parse_slot(Path(slot_path))
        found += [str(Path(slot_path) / name) for name in (info.repos if info else [])]
    seen: set[Path] = set()
    repos = []
    for repo in found:
        real = Path(repo).resolve()
        if real not in seen and real.is_dir() and branch_exists(repo, branch):
            repos.append(repo)
        seen.add(real)
    return repos


def _active_item_branch(workspace: str, checkout: str, base_branch: str) -> str:
    """The branch the active item is on: the one checked out, else the queue's.

    The checkout that was read is one repo's. When that repo is on its base
    branch the item's branch may still exist, here or in another repo.
    Returns "" when the work was done on the base branch itself. A branch no repo
    has is returned all the same: mark-done reports it missing, where "" would
    close the item as landed.
    """
    if checkout and checkout != base_branch:
        return checkout
    if not workspace:
        return ""
    from queue_io import read_queue
    queue = read_queue(Path(workspace))
    branch = queue.state.get("branch", "") if queue else ""
    return "" if branch == base_branch else branch


def _mark_done_command(queue_file: Path | str, args: dict[str, str]) -> list[str] | None:
    """The command that marks the active item done on its branch, or None when the
    work was done on the base branch and there is no branch to record.

    Every way of finishing an item builds its command here: `done`, `wrap`/`end`
    and the move-on gate. mark-done checks the branch in one repo, so it is given
    one where the branch is still open, with code on it if there is one.
    """
    from git_util import git
    base = args.get("base_branch") or "main"
    project = args.get("project", "")
    branch = _active_item_branch(args.get("workspace", ""), args.get("branch", ""), base)
    if not branch:
        return None

    def rank(repo: str) -> tuple[bool, bool]:
        tip = git(repo, "log", "-1", "--format=%s", branch).stdout
        return tip.startswith("chore: branch closed"), not _has_code_changes(repo, branch, base)

    repos = _repos_with_branch(project, args.get("slot_path", ""), branch)
    repo = min(repos, key=rank) if repos else project
    command = ["python3", str(_PLAN_MANAGER), "mark-done", str(queue_file), f"branch={branch}"]
    return command + [f"repo={repo}"] if repo else command


def _ctx_args(ctx) -> dict[str, str]:
    """The fields of a pipeline context that `_mark_done_command` reads."""
    return {"workspace": str(ctx.workspace), "project": str(ctx.project),
            "slot_path": str(getattr(ctx, "slot_path", None) or ""),
            "branch": ctx.branch, "base_branch": ctx.base_branch}


def _skip_no_deferred(ctx) -> bool:
    return "has_deferred" not in ctx.last_output


def apply_empty_branch_guard(args: dict[str, str]) -> tuple[list[str], bool]:
    """Refuse `work done` when no source code was committed on the branch.

    Pre-pipeline decision: when the branch has no code changes, `done` is
    wrong. Present skip/defer/remove as a decision so the LLM routes the
    user to the right command.

    Looks in every repo of the area that has the branch. When none has it the
    guard says nothing: mark-done names the missing branch.
    """
    if args.get("command", "") != "done" or args.get("step_done"):
        return [], False
    return _refuse_without_code(args)


def _refuse_without_code(args: dict[str, str]) -> tuple[list[str], bool]:
    base = args.get("base_branch", "main")
    project = args.get("project", "")
    slot_path = args.get("slot_path", "")
    if not base or not project:
        return [], False
    branch = _active_item_branch(args.get("workspace", ""), args.get("branch", ""), base)
    repos = _repos_with_branch(project, slot_path, branch) if branch else []
    if not repos or any(_has_code_changes(repo, branch, base) for repo in repos):
        return [], False
    return [
        "ACTION=decision",
        "DECISION=no_code_changes",
        "DETAIL=No code was committed on this branch. The work is not done.",
        "OPTIONS=skip,defer,defer_remove",
        "OPTION_skip=work skip — leave item in queue position, move to next",
        "OPTION_defer=work defer — move item down in queue, move to next",
        "OPTION_defer_remove=work defer --remove — remove from queue (GitHub issue stays open)",
    ], True


def _finish_active_command(ctx) -> list[str] | None:
    """How `work next` leaves the active item.

    On a feature branch the work has not landed, so the item is marked done on
    that branch and stays open: the close ceremony lands and closes it later.
    When the work was done on the base branch there is nothing left to land, so
    the item is closed.
    """
    if not ctx.plan_path:
        return None
    return _mark_done_command(ctx.plan_path, _ctx_args(ctx)) \
        or ["python3", str(_PLAN_MANAGER), "advance", str(ctx.plan_path)]


NEXT_STEPS: list[StepDef] = [
    StepDef("lifecycle_next", "next", StepType.LIFECYCLE,
            from_state="active", to_state="transitioning", event="work_next"),
    StepDef("advance_issue", "next", StepType.MECHANICAL,
            script_fn=_finish_active_command),
    StepDef("tick_github", "next", StepType.MECHANICAL),
    StepDef("context_refresh", "next", StepType.MECHANICAL),
    StepDef("deferred_check", "next", StepType.JUDGMENT,
            skip_fn=_skip_no_deferred,
            action_context_fn=lambda ctx: {"CONTEXT": "deferred_check"},
            handler="handlers/deferred-check.md"),
]


# ---------------------------------------------------------------------------
# Skip / defer pipelines — abandon work without marking done (#711)
# ---------------------------------------------------------------------------


def _skip_active_item(ctx) -> list[str] | None:
    """Skip: leave the item in its current queue position, move past it."""
    if not ctx.plan_path:
        return None
    return ["python3", str(_PLAN_MANAGER), "skip-active", str(ctx.plan_path)]


def _defer_active_item(ctx) -> list[str] | None:
    """Defer: move the item to the deferred section or remove from queue."""
    if not ctx.plan_path:
        return None
    cmd = ["python3", str(_PLAN_MANAGER), "defer-active", str(ctx.plan_path)]
    reason = ctx.progress.get("reason", "")
    if reason:
        cmd.append(f"reason={reason}")
    return cmd


def _remove_active_item(ctx) -> list[str] | None:
    """Defer --remove: remove from queue entirely (GitHub issue stays open)."""
    if not ctx.plan_path:
        return None
    return ["python3", str(_PLAN_MANAGER), "remove-active", str(ctx.plan_path)]


def _checkout_base_script(ctx) -> list[str] | None:
    """Return to the base branch in all repos after skip/defer."""
    if not ctx.base_branch or not ctx.project:
        return None
    if ctx.branch == ctx.base_branch:
        return None
    script = Path("/tmp/work_checkout_base.py")
    repos = [str(ctx.project)]
    if ctx.workspace.resolve() != ctx.project.resolve():
        repos.append(str(ctx.workspace))
    script.write_text(
        "import subprocess, sys\n"
        f"repos = {repos!r}\n"
        f"base = {ctx.base_branch!r}\n"
        "for repo in repos:\n"
        "    r = subprocess.run(['git', '-C', repo, 'checkout', base],\n"
        "                       capture_output=True, text=True)\n"
        "    if r.returncode != 0:\n"
        "        print(f'ERROR=checkout_failed')\n"
        "        print(f'DETAIL={repo}: {r.stderr.strip()}')\n"
        "        sys.exit(1)\n"
        "    print(f'CHECKED_OUT={repo}:{base}')\n"
    )
    return ["python3", str(script)]


def _select_skip_or_defer(ctx) -> list[str] | None:
    """Route to the right queue operation based on command and args."""
    if ctx.command == "skip":
        return _skip_active_item(ctx)
    if ctx.remove:
        return _remove_active_item(ctx)
    return _defer_active_item(ctx)


SKIP_STEPS: list[StepDef] = [
    StepDef("abandon_item", "skip", StepType.MECHANICAL,
            script_fn=_select_skip_or_defer),
    StepDef("return_to_base", "skip", StepType.MECHANICAL,
            script_fn=_checkout_base_script),
]


DEFER_STEPS: list[StepDef] = [
    StepDef("abandon_item", "defer", StepType.MECHANICAL,
            script_fn=_select_skip_or_defer),
    StepDef("return_to_base", "defer", StepType.MECHANICAL,
            script_fn=_checkout_base_script),
]


# ---------------------------------------------------------------------------
# Find pipeline — discover and populate queue
# ---------------------------------------------------------------------------

FIND_STEPS: list[StepDef] = [
    StepDef("refresh_cache", "find", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_ENRICHMENT), "refresh",
                "--repo", ctx.owner_repo] if ctx.owner_repo else None),
    StepDef("query_recommendations", "find", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_ENRICHMENT), "what-next",
                "--repo", ctx.owner_repo, "--mode", "general",
                "--limit", "5"] if ctx.owner_repo else None),
    StepDef("present_candidates", "find", StepType.JUDGMENT,
            action_context_fn=lambda ctx: {
                "CONTEXT": "present_candidates",
                **ctx.last_output},
            handler="handlers/present-candidates.md"),
    StepDef("populate_queue", "find", StepType.MECHANICAL,
            script_fn=lambda ctx: [
                "python3", str(_PLAN_MANAGER), "append",
                str(ctx.plan_path),
                f"issues={ctx.progress.get('selected_issues', '')}"]
            if ctx.plan_path and ctx.progress.get("selected_issues") else None),
]


# ---------------------------------------------------------------------------
# Pipeline registry
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Wrap and end — the end-of-session sequence (#571)
# ---------------------------------------------------------------------------
#
# `wrap` is the session wrap-up: review, diary, loose ends filed and queued,
# the item marked done if it is finished, handoff. Nothing lands or is
# published. `end` is the same steps plus the close, in between marking
# the item done and the handoff: land what is done, publish the repos the
# ceremony covered and post their landed blog entries. The close steps act
# only on what work-end/scope.py says the ceremony covers.

ITEM_FINISHED = "item_finished"                 # the step
ITEM_FINISHED_ANSWER = "item_finished_answer"   # yes or no, kept apart from the step's own record
_SCOPE = _WORK_END_DIR / "scope.py"


def _item_not_finished(ctx) -> bool:
    return ctx.progress.get(ITEM_FINISHED_ANSWER, "") != "yes"


def _item_finished_already_answered(ctx) -> bool:
    answer = ctx.progress.get(ITEM_FINISHED_ANSWER, "")
    if answer in ("yes", "no"):
        print(f"ITEM_FINISHED_REUSED={answer}")
        return True
    return False


def _mark_done_on_branch(ctx) -> list[str] | None:
    """Mark the active item done on its branch.

    When the checkout is on the base branch, fall back to the .plan state's
    branch field (the work may be on a feature branch even though the checkout
    has returned to main). When there is no branch at all, mark the item
    completed directly — the work is on main and there is nothing to land.
    """
    if not ctx.plan_path:
        return None
    from queue_io import read_queue
    q = read_queue(Path(ctx.workspace))
    if q and next((l for l in _plan_manager().flatten_leaves(q) if l.active), None) is None:
        return None
    return _mark_done_command(ctx.plan_path, _ctx_args(ctx)) \
        or ["python3", str(_PLAN_MANAGER), "mark-done", str(ctx.plan_path), "on-main=yes"]


def _queue_file(ctx) -> str:
    from queue_io import queue_dir
    decided = queue_dir(Path(ctx.workspace))
    if decided != Path(ctx.workspace):
        return str(decided / ".plan")
    return str(ctx.plan_path) if ctx.plan_path else str(Path(ctx.workspace) / ".plan")


def _ceremony_root(ctx) -> Path:
    """The directory the ceremony runs from: where the queue is. In a numbered
    slot that is the slot root, above the workspace clone; everywhere else it
    is the workspace."""
    from queue_io import root_queue_area
    area = root_queue_area(Path(ctx.workspace))
    if area is not None:
        return area
    if ctx.plan_path:
        plan = Path(ctx.plan_path)
        notes = Path(ctx.workspace) / ".notes"
        # Plan under .notes/ (flat or slug dir) → ceremony runs from workspace
        if notes.is_dir() and str(plan).startswith(str(notes) + "/"):
            return Path(ctx.workspace)
        if plan.parent.name != ".notes":
            return plan.parent
    return Path(ctx.workspace)


def _scope(command: str, with_covers: bool = False):
    def build(ctx) -> list[str]:
        cmd = ["python3", str(_SCOPE), command, str(_ceremony_root(ctx))]
        if with_covers and ctx.covers:
            cmd.append(f"covers={ctx.covers.split(',')[0].strip()}")
        return cmd
    return build


def _wrap_step(name: str, handler: str, skippable: bool = True) -> StepDef:
    return StepDef(name, "wrap", StepType.JUDGMENT,
                   action_context_fn=lambda ctx, _n=name: {"CONTEXT": _n},
                   handler=f"handlers/{handler}", skippable=skippable)


_WRAP_OPENING: list[StepDef] = [
    _wrap_step("review", "wrap-review.md"),
    _wrap_step("diary", "wrap-diary.md"),
    _wrap_step("file_issues", "wrap-issues.md"),
    StepDef(ITEM_FINISHED, "wrap", StepType.JUDGMENT,
            action_context_fn=lambda ctx: {"CONTEXT": ITEM_FINISHED},
            handler="handlers/wrap-item-finished.md", skippable=False,
            skip_fn=_item_finished_already_answered),
    StepDef("mark_done", "wrap", StepType.MECHANICAL,
            skip_fn=_item_not_finished, script_fn=_mark_done_on_branch),
    # The queue change is committed at once: uncommitted it stops the ceremony
    # and is lost when the branch is switched.
    StepDef("commit_queue", "wrap", StepType.MECHANICAL,
            script_fn=_scope("commit-queue", with_covers=True)),
]

def _skip_squash_all_clear(ctx) -> bool:
    """Skip squash_review when auto_squash handled everything."""
    work_end = str(_WORK_END_DIR)
    if work_end not in sys.path:
        sys.path.insert(0, work_end)
    import squash_marker
    import close as ceremony
    queue = ceremony.read_queue(ctx.workspace)
    if queue is None:
        return True
    entries = ceremony.batch_entries(ctx.workspace, queue)
    all_branches = [b for entry in entries for b in entry.branches if entry.done]
    targets = ceremony.resolve(ctx.workspace, all_branches) if all_branches else []
    for target in targets:
        if target.is_workspace:
            continue
        reason = squash_marker.review_status(target.repo, target.branch, target.base_branch)
        if reason:
            return False
    return True


def _squash_review_context(ctx) -> dict:
    work_end = str(_WORK_END_DIR)
    if work_end not in sys.path:
        sys.path.insert(0, work_end)
    import squash_marker
    import close as ceremony
    queue = ceremony.read_queue(ctx.workspace)
    entries = ceremony.batch_entries(ctx.workspace, queue) if queue else []
    all_branches = [b for entry in entries for b in entry.branches if entry.done]
    targets = ceremony.resolve(ctx.workspace, all_branches) if all_branches else []
    branches_needing_review = []
    for target in targets:
        if target.is_workspace:
            continue
        reason = squash_marker.review_status(target.repo, target.branch, target.base_branch)
        if reason:
            branches_needing_review.append(f"{target.repo.name}:{target.branch}")
    return {"CONTEXT": "squash_review",
            "BRANCHES": ", ".join(branches_needing_review)}


_CLOSE_STEPS: list[StepDef] = [
    StepDef("auto_squash", "close", StepType.MECHANICAL,
            script_fn=_scope("auto-squash"),
            requires=(ITEM_FINISHED,)),
    StepDef("squash_review", "close", StepType.JUDGMENT,
            skip_fn=_skip_squash_all_clear,
            action_context_fn=_squash_review_context,
            handler="handlers/squash-review.md",
            requires=("auto_squash",)),
    StepDef("land", "close", StepType.MECHANICAL, script_fn=_scope("land"),
            requires=("squash_review",), script_timeout=900),
    StepDef("publish", "close", StepType.MECHANICAL, script_fn=_scope("publish"),
            requires=("land",), script_timeout=600),
    StepDef("publish_blog", "close", StepType.MECHANICAL, script_fn=_scope("publish-blog"),
            requires=("publish",)),
]

_WRAP_CLOSING: list[StepDef] = [
    _wrap_step("handoff", "wrap-handoff.md"),
]

WRAP_STEPS: list[StepDef] = _WRAP_OPENING + _WRAP_CLOSING
END_STEPS: list[StepDef] = _WRAP_OPENING + _CLOSE_STEPS + _WRAP_CLOSING

# What each mechanical step printed that the final report repeats.
_REPORTED = ("LANDED", "CLOSED_ITEM", "NOT_LANDED", "CARRIED",
             "PUBLISHED_COUNT", "NOT_PUBLISHED", "BLOG_PUBLISHED_COUNT", "BLOG_HELD",
             "UNPUBLISHED", "WARN", "MARKED_DONE", "AUTO_SQUASH", "AUTO_SQUASH_SKIPPED",
             "AUTO_SQUASH_NOT_NEEDED")


def _preflight_blockers(workspace: Path) -> list[str]:
    """Scan for everything that will block landing — informational, not stopping.

    Runs before mark_done, so the active item is still active and
    queue.state.branch names the working branch. resolve() without
    explicit branches uses discover_active_branches, which is correct here.
    """
    blockers: list[str] = []
    work_end = str(_WORK_END_DIR)
    if work_end not in sys.path:
        sys.path.insert(0, work_end)
    try:
        import close as ceremony_mod
        import squash_marker as sm
        targets = ceremony_mod.resolve(workspace)
        review_needed = sum(1 for t in targets if not t.is_workspace
                           and sm.review_status(t.repo, t.branch, t.base_branch))
        if review_needed:
            blockers.append(f"squash: {review_needed} branch(es)")
    except Exception:
        pass
    return blockers


def sequence_preflight(args: dict[str, str]) -> tuple[list[str], bool]:
    """What a first call of wrap or end checks and says before any step runs.

    Stops, changing nothing, when the active item was started on a branch that
    is not checked out: the sequence would otherwise judge, mark or land the
    wrong thing. Otherwise it says whether an earlier, unfinished run is being
    resumed, and for `end` lists the repos the close will be limited to.
    """
    command = args.get("command", "")
    if command not in ("wrap", "end") or args.get("step_done"):
        return [], False
    lines: list[str] = []
    from queue_io import read_queue
    queue = read_queue(_queue_dir(args))
    branch = args.get("branch", "")
    base = args.get("base_branch", "main")
    _pm = _plan_manager()
    _leaves_here = _pm.flatten_leaves(queue) if queue else []
    active = next((l for l in _leaves_here if l.active), None)
    _state_branch = queue.state.get("branch", "") if queue else ""
    if active is not None and _state_branch:
        # Judged from both repos, and before any alignment repair: when neither
        # is on the branch the queue names, nothing is switched to make them agree.
        from git_util import git
        here = {branch}
        for key in ("project", "workspace"):
            if args.get(key) and Path(args[key]).is_dir():
                head = git(Path(args[key]), "symbolic-ref", "--short", "-q", "HEAD")
                if head.returncode == 0:
                    here.add(head.stdout.strip())
        here.discard("")
        if _state_branch not in here:
            return ["ACTION=decision", "DECISION=active_branch_not_checked_out",
                    f"DETAIL={active.ref} is being worked on {_state_branch}, but the "
                    f"checkouts here are on {', '.join(sorted(here)) or 'no branch'}",
                    "OPTIONS=checkout_the_active_branch_then_retry,"
                    "correct_the_queue_then_retry"], True

    _done_here = [l for l in _leaves_here if l.done_branch]
    if command == "end" and (queue is None or (active is None and not _done_here)):
        # Nothing here to land. The queue lives on the working branch, so a
        # checkout left on the base branch sees none of the work in progress:
        # name the branches that hold unlanded work instead of running on.
        unlanded = ""
        if args.get("project") and Path(args["project"]).is_dir():
            from git_util import git
            refs = git(Path(args["project"]), "for-each-ref", "--format=%(refname)",
                       "refs/soredium/base/").stdout.split()
            unlanded = ", ".join(r.split("refs/soredium/base/", 1)[1] for r in refs)
        return ["ACTION=stop", "STOP_REASON=nothing_to_end",
                "DETAIL=no item is active or marked done in the queue this checkout sees"
                + (f"; branches with unlanded work: {unlanded}" if unlanded else ""),
                "NEXT=check out the branch the work is on and run work end there"], True

    from progress import Progress
    workspace = Path(args.get("workspace", "."))
    progress = Progress.load(workspace) if workspace.is_dir() else None
    if (progress is not None and progress.get(RUN_KEY) == run_key(args)
            and progress.get(RUN_COMPLETE) != "yes"):
        done = [s.name for s in PIPELINES[command] if progress.is_done(s.name)]
        if done:
            lines.append(f"RESUMING={command} steps_already_done={','.join(done)}")
    if command == "end" and workspace.is_dir():
        work_end = str(_WORK_END_DIR)
        if work_end not in sys.path:
            sys.path.insert(0, work_end)
        try:
            import scope
            repos = scope.covered(_queue_dir(args))
            lines.append("SCOPE=" + ", ".join(str(r) for r in repos))
        except Exception as error:
            lines.append(f"SCOPE=unknown ({error})")
        blockers = _preflight_blockers(workspace)
        if blockers:
            lines.append("PREFLIGHT_WARN=" + "; ".join(blockers))
    return lines, False


def sequence_branch_check(args: dict[str, str]) -> tuple[list[str], bool]:
    """The part of the preflight that must come before anything is repaired:
    is the branch the queue names checked out anywhere here?"""
    lines, stop = sequence_preflight(args)
    return (lines, True) if stop and "DECISION=active_branch_not_checked_out" in lines \
        else ([], False)


def stop_on_mechanical_error(step, ctx, result: dict) -> dict:
    """In wrap and end a failed mechanical step stops the sequence, every time.

    The engine's default retries a failed step and then marks it skipped and
    carries on. Carrying on past a failed landing into publishing is exactly
    what must not happen, so the failure is returned as the result. Running
    the command again retries the step.
    """
    return {"ACTION": "error", "STEP": step.name, **result}


def trace_step(sequence: bool):
    """Record each mechanical step as it finishes; keep its report for wrap and end."""
    def on_step_done(step, ctx, result: dict) -> None:
        worktrace.record("step", repo=ctx.workspace, branch=ctx.branch, command=ctx.command,
                         step=step.name, outcome="error" if result.get("ERROR") else "completed",
                         error=result.get("ERROR", ""))
        if sequence:
            record_step_report(step, ctx, result)
    return on_step_done


def trace_stop(args: dict[str, str], lines: list[str]) -> None:
    """A command that stopped before or instead of running: record why."""
    found = dict(l.split("=", 1) for l in lines if "=" in l)
    worktrace.record(
        f"work-{args.get('command', '')}-stopped", repo=args.get("workspace") or None,
        branch=args.get("branch", ""), result=found.get("ACTION", ""),
        reason=found.get("STOP_REASON") or found.get("DECISION") or found.get("ERROR", ""),
        detail=found.get("DETAIL", "")[:300])


def record_step_report(step, ctx, result: dict) -> None:
    """Keep what a mechanical step reported, for the summary at the end."""
    from progress import Progress
    kept = "; ".join(f"{k}={result[k]}" for k in _REPORTED if result.get(k))
    progress = Progress.load(ctx.workspace)
    progress.set(f"report_{step.name}", kept or "ok")
    progress.save(ctx.workspace)


def sequence_report(command: str, workspace: Path) -> tuple[list[str], list[str] | None]:
    """One line per step of a finished wrap or end, and what to run next.

    Returns (lines, then_cmd) where then_cmd is the command to auto-execute
    after the report is printed, or None if no follow-up is needed.
    """
    from progress import Progress
    progress = Progress.load(workspace)
    lines = []
    for step in PIPELINES[command]:
        if progress.get(f"report_{step.name}"):
            state = progress.get(f"report_{step.name}")
        elif progress.is_done(step.name):
            state = progress.get(step.name)
        else:
            state = "not run"
        lines.append(f"STEP_{step.name.upper()}={state}")
    troubled = [step.name for step in PIPELINES[command]
                if any(mark in progress.get(f"report_{step.name}", "")
                       for mark in ("NOT_PUBLISHED", "BLOG_HELD", "NOT_LANDED"))]
    if troubled:
        lines.append("ATTENTION=" + ",".join(troubled)
                     + " reported something they could not do; tell the user what and why")
    finished = progress.get(ITEM_FINISHED_ANSWER, "")
    lines.append(f"ITEM_FINISHED={finished or 'unanswered'}")
    then_cmd = [sys.executable, str(Path(__file__).resolve()), "continue"]
    lines.append("THEN=" + ("scaffold the next item" if finished == "yes"
                            else "continues the current item")
                 + " (auto-executed)")
    from queue_io import read_queue as _rq
    _q = _rq(workspace)
    if _q:
        _pm = _plan_manager()
        _lv = _pm.flatten_leaves(_q)
        _active = next((l for l in _lv if l.active), None)
        _next = _active or next((l for l in _lv
                                 if not l.completed and not l.done_branch), None)
        if _next:
            lines.append(f"NEXT_ITEM={_next.ref}")
            lines.append(f"NEXT_TITLE={_next.title}")
            lines.append(f"NEXT_SCALE={_next.scale or 'unknown'}")
            lines.append(f"NEXT_COMPLEXITY={_next.complexity or 'unknown'}")
        lines.append(f"DONE_WAITING={len([l for l in _lv if l.done_branch])}")
    return lines, then_cmd


PIPELINES: dict[str, list[StepDef]] = {
    "start": START_STEPS,
    "continue": CONTINUE_STEPS,
    "pause": PAUSE_STEPS,
    "resume": RESUME_STEPS,
    # `done` marks the active item finished. `next` names the same pipeline for
    # a call that reports one of its steps; a first call of `next` is routed
    # like `continue` (work_route).
    "next": NEXT_STEPS,
    "done": NEXT_STEPS,
    "skip": SKIP_STEPS,
    "defer": DEFER_STEPS,
    "find": FIND_STEPS,
    "wrap": WRAP_STEPS,
    "end": END_STEPS,
}


def _write_slot_occupant(slot_path: Path) -> None:
    """Write current PID to .occupant-pid so archive-slot can detect active sessions."""
    _slot_dir = str(slot_path.parent.parent / "work-slot")
    if _slot_dir not in sys.path:
        sys.path.insert(0, _slot_dir)
    try:
        from slot_claude import write_occupant_pid
        write_occupant_pid(slot_path)
    except ImportError:
        (slot_path / ".occupant-pid").write_text(str(os.getpid()))


def _complete_summary(command: str, ctx: WorkContext) -> str:
    parts = [f"{command} complete."]
    if ctx.issue_n:
        label = f"#{ctx.issue_n}"
        if ctx.issue_title:
            label = f"#{ctx.issue_n}: {ctx.issue_title}"
        parts.append(label)
    if ctx.branch:
        parts.append(f"branch: {ctx.branch}")
    if ctx.in_slot and ctx.slot_path:
        parts.append(f"slot: {ctx.slot_path.name} at {ctx.slot_path}")
    return " ".join(parts)


def _branch_of(repo: str) -> str:
    done = subprocess.run(["git", "-C", repo, "symbolic-ref", "-q", "--short", "HEAD"],
                          capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def run_audit(args: dict[str, str]) -> int:
    """Check state assertions and report without stopping (#717).

    Runs every assertion and prints results. Does not modify any state.
    Returns 0 regardless — this is informational.
    """
    from queue_io import competing_plans, read_queue
    others = competing_plans(Path(args.get("workspace", ".")))
    queue_dir = _queue_dir(args)
    queue = read_queue(queue_dir)
    if queue is None and not others:
        print("AUDIT=no_queue")
        print("DETAIL=no queue found — nothing to assert against")
        return 0

    branch = args.get("branch", "")
    base = args.get("base_branch", "main")
    failures = [{"assertion": "one_plan_per_area", "detail": f"second plan with open items: {plan}"}
                for plan in others]
    if queue is not None:
        stamped = _is_active_branch_stamped(queue, args)
        paused = _read_paused_branches(args)
        from state_assertions import run_all
        failures += run_all(
            queue, command="continue", branch=branch,
            base_branch=base, stamped=stamped, paused_branches=paused)

    if not failures:
        print("AUDIT=passed")
        print("DETAIL=all state assertions hold")
        return 0

    print(f"AUDIT=failed")
    print(f"FAILURES={len(failures)}")
    for f in failures:
        print(f"ASSERTION_FAILED={f['assertion']}")
        print(f"DETAIL={f['detail']}")
    return 0


def main() -> int:
    args = fill_from_context(parse_args(sys.argv))
    if "error" in args:
        print(f"ERROR={args['error']}")
        return 1
    if args.get("command") == "audit":
        return run_audit(args)
    guard_lines, stop = apply_clone_guard(args)
    if not stop:
        guard_lines, stop = apply_one_plan_gate(args)
    for line in guard_lines:
        print(line)
    if stop:
        trace_stop(args, guard_lines)
        return 0
    for line in unpublished_lines(args) + backup_lines(args):
        print(line)
    refused, stop = sequence_branch_check(args)
    for line in refused:
        print(line)
    if stop:
        trace_stop(args, refused)
        return 0
    args, alignment_lines, stop = apply_alignment(args)
    for line in alignment_lines:
        print(line)
    if stop:
        trace_stop(args, alignment_lines)
        return 0
    args, assertion_lines, assertion_stop = apply_state_assertions(args)
    for line in assertion_lines:
        print(line)
    if assertion_stop:
        trace_stop(args, assertion_lines)
        return 1
    args, gate_lines, gate_stop = apply_move_on_gate(args)
    for line in gate_lines:
        print(line)
    if gate_stop:
        trace_stop(args, gate_lines)
        return 1 if "ACTION=error" in gate_lines else 0
    args, nsg_lines, nsg_stop = apply_named_start_gate(args)
    for line in nsg_lines:
        print(line)
    if nsg_stop:
        trace_stop(args, nsg_lines)
        return 1 if "ACTION=error" in nsg_lines else 0
    args, bd_lines, bd_stop = apply_branch_decision(args)
    for line in bd_lines:
        print(line)
    if bd_stop:
        trace_stop(args, bd_lines)
        return 1 if "ACTION=error" in bd_lines else 0
    args, route_lines, stop = apply_route(args)
    for line in route_lines:
        print(line)
    if stop:
        trace_stop(args, route_lines)
        return 1 if "ACTION=error" in route_lines else 0
    guard_lines, guard_stop = apply_empty_branch_guard(args)
    for line in guard_lines:
        print(line)
    if guard_stop:
        trace_stop(args, guard_lines)
        return 0
    sequence_lines, stop = sequence_preflight(args)
    for line in sequence_lines:
        print(line)
    if stop:
        trace_stop(args, sequence_lines)
        return 0
    begin_run(args)
    ctx = build_context(args)
    command = ctx.command
    if command not in PIPELINES:
        print(f"ERROR=pipeline_not_implemented:{command}")
        return 1

    from progress import Progress

    if args.get("step_done"):
        from orchestrator_engine import apply_step_done, validate_skip
        from judgment import parse_response, validate_response, Outcome, DEFAULT_JUDGMENT_SCHEMA
        step_name = args["step_done"]
        steps = PIPELINES[command]
        mechanical = {s.name for s in steps if s.step_type == StepType.MECHANICAL}

        try:
            response = parse_response(args)
        except ValueError as e:
            print(f"ACTION=error\nERROR=invalid_outcome\nSTEP={step_name}\nDETAIL={e}")
            return 1

        step_def = next((s for s in steps if s.name == step_name), None)
        if step_def:
            schema = step_def.response_schema or DEFAULT_JUDGMENT_SCHEMA
            errors = validate_response(response, schema)
            if errors:
                print(f"ACTION=error\nERROR=schema_violation\nSTEP={step_name}\nDETAIL={'; '.join(errors)}")
                return 1

        if response.outcome == Outcome.SKIPPED:
            err = validate_skip(ctx.workspace, step_name)
            if err:
                for k, v in err.items():
                    print(f"{k}={v}")
                return 1
        elif response.outcome == Outcome.BLOCKED:
            print(f"ACTION=error\nERROR=step_blocked\nSTEP={step_name}\nREASON={response.block_reason or 'no reason'}")
            return 1
        else:
            if step_name == ITEM_FINISHED and args.get("finished") not in ("yes", "no"):
                print("ACTION=error\nERROR=answer_required\nSTEP=item_finished\n"
                      "DETAIL=report this step with finished=yes or finished=no")
                return 1
            err = apply_step_done(ctx.workspace, step_name,
                                  args.get("produced"),
                                  mechanical_steps=mechanical)
            if err:
                for k, v in err.items():
                    print(f"{k}={v}")
                return 1
            if step_name == ITEM_FINISHED:
                answered = Progress.load(ctx.workspace)
                answered.set(ITEM_FINISHED_ANSWER, args["finished"])
                answered.save(ctx.workspace)
            if step_name == "branch_name" and ctx.branch and ctx.branch != ctx.base_branch:
                p = Progress.load(ctx.workspace)
                p.set("branch_name_produced", ctx.branch)
                p.save(ctx.workspace)
        ctx.progress = Progress.load(ctx.workspace)
        worktrace.record("step", repo=ctx.workspace, branch=ctx.branch, command=command,
                         step=step_name, outcome=response.outcome.value,
                         finished=args.get("finished", "") if step_name == ITEM_FINISHED else "")
    else:
        worktrace.record(f"work-{command}-begin", repo=ctx.workspace, branch=ctx.branch,
                         project=str(ctx.project), issue=args.get("covers", ""))

    if ctx.in_slot and ctx.slot_path and command in ("start", "continue"):
        _write_slot_occupant(ctx.slot_path)

    steps = PIPELINES[command]
    sequence = command in ("wrap", "end")
    result = run_loop(
        steps, ctx,
        on_mechanical_error=(stop_on_mechanical_error if sequence
                             else make_rebase_error_handler()),
        on_step_done=trace_step(sequence),
        complete_summary=_complete_summary(command, ctx),
    )
    if result.get("ACTION") == "error":
        worktrace.record(f"work-{command}-stopped", repo=ctx.workspace, branch=ctx.branch,
                         result="error", reason=result.get("ERROR", ""), step=result.get("STEP", ""),
                         detail=str(result.get("DETAIL", ""))[:300])
    then_cmd = None
    if result.get("ACTION") == "complete":
        worktrace.record(f"work-{command}-complete", repo=ctx.workspace, branch=ctx.branch,
                         project=str(ctx.project), issue=args.get("covers", ""),
                         summary=str(result.get("SUMMARY", ""))[:300])
        if command == "start":
            for repo in dict.fromkeys((str(ctx.project), str(ctx.workspace))):
                branch = _branch_of(repo)
                if branch:
                    worktrace.work_started(repo, branch, covers=args.get("covers", ""),
                                           location="slot" if ctx.in_slot else "primary")
        problem = start_made_no_branch(args) if command == "start" else ""
        if problem:
            print(f"ACTION=error\nERROR=start_made_no_branch\nDETAIL={problem}")
            return 1
        if sequence:
            lines, then_cmd = sequence_report(command, ctx.workspace)
            for line in lines:
                print(line)
        end_run(ctx.workspace)
    for k, v in result.items():
        print(f"{k}={v}")
    if then_cmd:
        # Flushed, or the follow-up's output comes out before the report it follows:
        # a pipe is buffered here and not in the child (#723).
        print(f"THEN_EXECUTING={' '.join(then_cmd)}", flush=True)
        proc = subprocess.run(then_cmd)
        return proc.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())

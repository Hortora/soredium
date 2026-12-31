#!/usr/bin/env python3
"""
work-resume executable blocks: pop-stack, checkout, rebase, reset-wip, restore-slug.

Usage:
  resume_exec.py pop-stack <workspace> branch=<name>
  resume_exec.py checkout-branches <project> <workspace> branch=<name>
  resume_exec.py rebase <project> <workspace> base-branch=<base>
  resume_exec.py reset-wip <project> <workspace>
  resume_exec.py restore-slug <workspace> active_slug=<slug>
"""

import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_lib = Path.home() / ".claude" / "lib"
if _lib.exists():
    sys.path.insert(0, str(_lib))
try:
    import worklog as _wl
except ImportError:
    _wl = None


def run(
    cmd: list[str],
    cwd: Path | str | None = None,
    check: bool = True,
    capture: bool = True,
) -> tuple[int, str, str]:
    """Run command as list, return (exit_code, stdout, stderr)."""
    result = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=capture,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, cmd, result.stdout, result.stderr
        )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


# ---------------------------------------------------------------------------
# Library API — typed interface for command layer
# ---------------------------------------------------------------------------

@dataclass
class ResumeCheckoutResult:
    success: bool
    branch: str
    error: str | None = None


@dataclass
class ResumeRebaseResult:
    success: bool
    skipped: bool = False
    error: str | None = None


@dataclass
class ResumeResetResult:
    reset: bool
    reset_count: int = 0


def checkout_branches_typed(project: str, workspace: str, branch: str) -> ResumeCheckoutResult:
    """Checkout branch in both repos and verify. Returns typed result."""
    project_path = Path(project)
    workspace_path = Path(workspace)
    same_repo = project_path.resolve() == workspace_path.resolve()

    exit_code, _, _ = run(["git", "rev-parse", "--verify", branch], cwd=project_path, check=False)
    if exit_code != 0:
        return ResumeCheckoutResult(False, branch, "branch_not_found_in_project")

    if not same_repo:
        exit_code, _, _ = run(["git", "rev-parse", "--verify", branch], cwd=workspace_path, check=False)
        if exit_code != 0:
            return ResumeCheckoutResult(False, branch, "branch_not_found_in_workspace")

    run(["git", "checkout", branch], cwd=project_path)
    if not same_repo:
        run(["git", "checkout", branch], cwd=workspace_path)

    _, project_branch, _ = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=project_path)
    if not same_repo:
        _, workspace_branch, _ = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=workspace_path)
        if project_branch != workspace_branch:
            return ResumeCheckoutResult(False, branch, f"branch_mismatch:{project_branch}!={workspace_branch}")

    return ResumeCheckoutResult(True, branch)


def rebase_typed(project: str, workspace: str, base_branch: str) -> ResumeRebaseResult:
    """Rebase project onto base branch. Returns typed result."""
    project_path = Path(project)
    workspace_path = Path(workspace)

    exit_code, merge_base, _ = run(["git", "merge-base", "HEAD", base_branch], cwd=project_path, check=False)
    _, base_sha, _ = run(["git", "rev-parse", base_branch], cwd=project_path, check=False)

    if merge_base == base_sha:
        return ResumeRebaseResult(True, skipped=True)

    exit_code, _, stderr = run(["git", "rebase", base_branch], cwd=project_path, check=False)
    if exit_code != 0:
        return ResumeRebaseResult(False, error="rebase_conflict")

    if project_path.resolve() != workspace_path.resolve():
        run(["git", "rebase", "main"], cwd=workspace_path, check=False)
    return ResumeRebaseResult(True)


def reset_wip_typed(project: str, workspace: str) -> ResumeResetResult:
    """Reset WIP commits if present. Returns typed result."""
    project_path = Path(project)
    workspace_path = Path(workspace)
    same_repo = project_path.resolve() == workspace_path.resolve()
    reset_count = 0

    _, project_subject, _ = run(["git", "log", "-1", "--format=%s"], cwd=project_path)
    if project_subject.startswith("WIP:"):
        run(["git", "reset", "HEAD~1"], cwd=project_path)
        reset_count += 1

    if not same_repo:
        _, workspace_subject, _ = run(["git", "log", "-1", "--format=%s"], cwd=workspace_path)
        if workspace_subject.startswith("WIP:"):
            run(["git", "reset", "HEAD~1"], cwd=workspace_path)
            reset_count += 1

    return ResumeResetResult(reset_count > 0, reset_count)


# ---------------------------------------------------------------------------
# CLI entry points
# ---------------------------------------------------------------------------

def checkout_branches(project: str, workspace: str, branch: str,
                      slot_path: str = "") -> int:
    """Checkout branch in all repos (project, workspace, and slot siblings)."""
    project_path = Path(project)
    workspace_path = Path(workspace)
    same_repo = project_path.resolve() == workspace_path.resolve()

    exit_code, _, _ = run(
        ["git", "rev-parse", "--verify", branch], cwd=project_path, check=False
    )
    if exit_code != 0:
        print("ERROR=branch_not_found")
        return 1

    if not same_repo:
        exit_code, _, _ = run(
            ["git", "rev-parse", "--verify", branch], cwd=workspace_path, check=False
        )
        if exit_code != 0:
            print("ERROR=branch_not_found")
            return 1

    run(["git", "checkout", branch], cwd=project_path)
    if not same_repo:
        run(["git", "checkout", branch], cwd=workspace_path)

    if slot_path:
        _project_dir = str(Path(__file__).resolve().parent.parent / "project")
        if _project_dir not in sys.path:
            sys.path.insert(0, _project_dir)
        from git_util import collect_slot_repos
        for repo_path, label in collect_slot_repos(slot_path, project, workspace):
            if repo_path in (project, workspace):
                continue
            exit_code, _, _ = run(
                ["git", "rev-parse", "--verify", branch], cwd=repo_path, check=False
            )
            if exit_code == 0:
                run(["git", "checkout", branch], cwd=repo_path, check=False)

    _, project_branch, _ = run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=project_path
    )
    if not same_repo:
        _, workspace_branch, _ = run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=workspace_path
        )
        if project_branch != workspace_branch:
            print(
                f"ERROR=branch_mismatch project={project_branch} workspace={workspace_branch}"
            )
            return 1

    print("CHECKED_OUT=yes")

    if _wl:
        try:
            _conn = _wl.connect()
            _wl.record_work_resume(_conn, branch, project)
            _conn.close()
        except Exception:
            pass

    return 0


def rebase(project: str, workspace: str, base_branch: str) -> int:
    """Rebase project onto base branch, best-effort workspace rebase."""
    project_path = Path(project)
    workspace_path = Path(workspace)

    # Check if already up to date
    exit_code, merge_base, _ = run(
        ["git", "merge-base", "HEAD", base_branch], cwd=project_path, check=False
    )
    _, base_sha, _ = run(
        ["git", "rev-parse", base_branch], cwd=project_path, check=False
    )

    if merge_base == base_sha:
        # Already up to date
        print("REBASED=skipped")
        return 0

    # Rebase project onto base branch
    exit_code, _, stderr = run(
        ["git", "rebase", base_branch], cwd=project_path, check=False
    )
    if exit_code != 0:
        print("ERROR=rebase_conflict")
        return 1

    # Best-effort workspace rebase (don't fail if it errors)
    run(["git", "rebase", "main"], cwd=workspace_path, check=False)

    print("REBASED=yes")
    return 0


def reset_wip(project: str, workspace: str) -> int:
    """Reset WIP commits if present in either repo."""
    project_path = Path(project)
    workspace_path = Path(workspace)

    reset_count = 0

    # Check project for WIP commit
    _, project_subject, _ = run(
        ["git", "log", "-1", "--format=%s"], cwd=project_path
    )
    if project_subject.startswith("WIP:"):
        run(["git", "reset", "HEAD~1"], cwd=project_path)
        reset_count += 1

    # Check workspace for WIP commit
    _, workspace_subject, _ = run(
        ["git", "log", "-1", "--format=%s"], cwd=workspace_path
    )
    if workspace_subject.startswith("WIP:"):
        run(["git", "reset", "HEAD~1"], cwd=workspace_path)
        reset_count += 1

    if reset_count > 0:
        print("RESET=yes")
    else:
        print("RESET=no")

    return 0


def restore_slug(workspace: str, active_slug: str) -> int:
    """Restore the active queue slug pointer after resuming."""
    if not active_slug:
        print("RESTORED_SLUG=skipped")
        return 0
    notes = Path(workspace) / ".notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / ".active-slug").write_text(active_slug + "\n")
    print(f"RESTORED_SLUG={active_slug}")
    return 0


RESUME_STEPS = ["stack_pop", "checkout", "rebase", "wip_reset"]


def _intent_path(workspace: str) -> Path:
    return Path(workspace) / "design" / ".resuming"


def _write_intent_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".resuming.tmp")
    closed = False
    try:
        os.write(fd, content.encode())
        os.close(fd)
        closed = True
        os.replace(tmp, str(path))
    except Exception:
        if not closed:
            os.close(fd)
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_intent(workspace: str, branch: str) -> int:
    lines = [
        f"branch: {branch}",
        f"started: {datetime.now(timezone.utc).isoformat()}",
    ]
    for step in RESUME_STEPS:
        lines.append(f"{step}: pending")
    _write_intent_atomic(_intent_path(workspace), "\n".join(lines) + "\n")
    print("INTENT=written")
    return 0


def update_intent(workspace: str, step: str) -> int:
    path = _intent_path(workspace)
    if not path.exists():
        return 0
    content = path.read_text()
    updated = content.replace(f"{step}: pending", f"{step}: done")
    _write_intent_atomic(path, updated)
    print(f"INTENT_STEP={step}")
    return 0


def clear_intent(workspace: str) -> int:
    path = _intent_path(workspace)
    if path.exists():
        path.unlink()
    print("INTENT=cleared")
    return 0


def pop_stack(workspace: str, branch: str) -> int:
    """Pop an entry from .pause-stack and commit the change (#720).

    Commits .pause-stack on the current (base) branch so that a subsequent
    ``git checkout <branch>`` does not fail with uncommitted-change errors
    when .pause-stack differs between branches.
    """
    ws = Path(workspace)
    _project_dir = Path(__file__).resolve().parent.parent / "project"
    if str(_project_dir) not in sys.path:
        sys.path.insert(0, str(_project_dir))
    from stack import pop_entry
    stack_path = ws / ".pause-stack"
    removed, depth = pop_entry(stack_path, branch)
    print(f"REMOVED={'yes' if removed else 'no'}")
    print(f"STACK_DEPTH={depth}")

    if removed:
        rc, _, stderr = run(["git", "-C", str(ws), "diff", "--quiet", "--", ".pause-stack"],
                            check=False)
        if rc != 0:
            run(["git", "-C", str(ws), "add", ".pause-stack"], check=False)
            run(["git", "-C", str(ws), "commit", "-m",
                 f"chore: resume — pop {branch} from pause stack",
                 "--", ".pause-stack"], check=False)
            print("COMMITTED=yes")
        else:
            print("COMMITTED=no")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1

    cmd = sys.argv[1]

    if cmd == "pop-stack":
        if len(sys.argv) < 3:
            print("Usage: resume_exec.py pop-stack <workspace> branch=<name>")
            return 1
        workspace = sys.argv[2]
        branch_arg = [a for a in sys.argv[3:] if a.startswith("branch=")]
        if not branch_arg:
            print("ERROR=missing_branch")
            return 1
        branch = branch_arg[0].split("=", 1)[1]
        return pop_stack(workspace, branch)

    elif cmd == "checkout-branches":
        if len(sys.argv) != 5:
            print("Usage: resume_exec.py checkout-branches <project> <workspace> branch=<name>")
            return 1

        project = sys.argv[2]
        workspace = sys.argv[3]
        branch_arg = sys.argv[4]

        if not branch_arg.startswith("branch="):
            print("Third argument must be branch=<name>")
            return 1

        branch = branch_arg.split("=", 1)[1]
        kv = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in sys.argv[5:] if "=" in a}
        slot = kv.get("slot_path", "")
        return checkout_branches(project, workspace, branch, slot_path=slot)

    elif cmd == "rebase":
        if len(sys.argv) != 5:
            print("Usage: resume_exec.py rebase <project> <workspace> base-branch=<base>")
            return 1

        project = sys.argv[2]
        workspace = sys.argv[3]
        base_arg = sys.argv[4]

        if not base_arg.startswith("base-branch="):
            print("Third argument must be base-branch=<base>")
            return 1

        base_branch = base_arg.split("=", 1)[1]
        return rebase(project, workspace, base_branch)

    elif cmd == "reset-wip":
        if len(sys.argv) != 4:
            print("Usage: resume_exec.py reset-wip <project> <workspace>")
            return 1

        project = sys.argv[2]
        workspace = sys.argv[3]
        return reset_wip(project, workspace)

    elif cmd == "write-intent":
        if len(sys.argv) < 3:
            print("Usage: resume_exec.py write-intent <workspace> branch=<name>")
            return 1
        workspace = sys.argv[2]
        branch_arg = [a for a in sys.argv[3:] if a.startswith("branch=")]
        if not branch_arg:
            print("ERROR=missing_branch")
            return 1
        branch = branch_arg[0].split("=", 1)[1]
        return write_intent(workspace, branch)

    elif cmd == "update-intent":
        if len(sys.argv) < 3:
            print("Usage: resume_exec.py update-intent <workspace> step=<name>")
            return 1
        workspace = sys.argv[2]
        step_arg = [a for a in sys.argv[3:] if a.startswith("step=")]
        if not step_arg:
            print("ERROR=missing_step")
            return 1
        step = step_arg[0].split("=", 1)[1]
        return update_intent(workspace, step)

    elif cmd == "restore-slug":
        if len(sys.argv) < 3:
            print("ERROR=missing_args")
            return 1
        workspace = sys.argv[2]
        slug_arg = [a for a in sys.argv[3:] if a.startswith("active_slug=")]
        if not slug_arg:
            print("ERROR=missing_active_slug")
            return 1
        slug = slug_arg[0].split("=", 1)[1]
        return restore_slug(workspace, slug)

    elif cmd == "clear-intent":
        if len(sys.argv) < 3:
            print("Usage: resume_exec.py clear-intent <workspace>")
            return 1
        return clear_intent(sys.argv[2])

    else:
        print(f"Unknown command: {cmd}")
        print(__doc__)
        return 1


if __name__ == "__main__":
    sys.exit(main())

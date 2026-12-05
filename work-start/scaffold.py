#!/usr/bin/env python3
"""
Create the workspace branch scaffold: .plan (unified) and JOURNAL.md at workspace root.

Called by work-start Step 9 after branch creation. The unified .plan file
contains both ## State (identity/lifecycle) and ## Queue (work items).
No separate .meta file is created.

Usage:
    python3 ~/.claude/skills/work-start/scaffold.py \\
        <workspace_path> \\
        branch=<name> \\
        project-sha=<sha> \\
        date=<YYYY-MM-DD> \\
        [issue=<N>] \\
        [issue-repo=<owner/repo>] \\
        [covers=<N,M,...>] \\
        [flyway-next-v=<N|none|unknown>] \\
        [design-repo=<workspace|project|cross-repo:name>] \\
        [design-section-hashes=<pipe-sep-pairs>] \\
        [plan-content=<raw content>] \\
        [force=yes]

Output (KEY=value lines):
    PLAN_PATH=/abs/path/to/.plan
    JOURNAL_PATH=/abs/path/to/JOURNAL.md
    CREATED=yes|no   (no = files already existed and were left unchanged)

Exit codes:
    0  success
    1  missing required args or I/O error
"""

import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_lib = Path.home() / ".claude" / "lib"
if _lib.exists():
    sys.path.insert(0, str(_lib))
try:
    import worklog as _wl
except ImportError:
    _wl = None

_slot_dir = str(Path(__file__).resolve().parent.parent / "work-slot")
if _slot_dir not in sys.path:
    sys.path.insert(0, _slot_dir)
_project_dir = str(Path(__file__).resolve().parent.parent / "project")
if _project_dir not in sys.path:
    sys.path.insert(0, _project_dir)
_soredium_root = str(Path(__file__).resolve().parent.parent)
if _soredium_root not in sys.path:
    sys.path.insert(0, _soredium_root)
from plan_io import parse_covers, write_field, write_plan
from queue_io import read_queue


REQUIRED = {"branch", "project-sha"}


@dataclass
class ScaffoldResult:
    plan_path: str
    journal_path: str
    created: bool


def scaffold(workspace: Path, branch: str, project_sha: str,
             issue: str = "", issue_repo: str = "", covers: str = "",
             today: str | None = None, flyway_next_v: str = "unknown",
             design_repo: str = "project",
             design_section_hashes: str = "",
             plan_content: str = "",
             force: bool = False) -> ScaffoldResult:
    """Create workspace branch scaffold: .plan and JOURNAL.md at workspace root."""
    wksp_link = workspace / "wksp"
    if wksp_link.is_symlink() and not (workspace / "proj").is_symlink() and not (workspace / ".workspace").exists():
        raise OSError(
            f"workspace path looks like a project repo (has wksp/ symlink, "
            f"no proj/ symlink, no .workspace marker): {workspace}")

    from queue_io import queue_dir
    qdir = queue_dir(workspace)
    queue_path = qdir / ".queue"
    plan_path = workspace / ".plan"
    journal_path = workspace / "JOURNAL.md"
    if qdir != workspace and not queue_path.exists() and not (qdir / ".plan").exists():
        # A slot or clone using its root queue, or a workspace using its notes
        # store, with no queue yet (#577/#580): the queue starts there.
        if plan_content:
            write_plan(queue_path, plan_content)
        else:
            from plan_manager import build_plan_content as _build, QueueItem as _QI, IssueRef as _IR
            first = covers or (f"{issue_repo}#{issue}" if issue and issue_repo else "")
            if first and issue:
                items = [_QI(ref=_IR(repo=issue_repo, number=int(issue)),
                             title=f"Issue #{issue}", active=True)]
            else:
                items = []
            state = {"branch": branch, "issue-repo": issue_repo,
                     "status": "active", "covers": covers or first,
                     "state": "scaffolded"}
            write_plan(qdir / ".plan", _build(branch, items, None, state=state))
        if not journal_path.exists():
            journal_path.write_text(f"# Design Journal — {branch}\n")
        return ScaffoldResult(plan_path=str(queue_path), journal_path=str(journal_path),
                              created=True)
    if qdir != workspace and (qdir / ".plan").exists():
        queue = read_queue(workspace)
        if queue:
            plan_file = qdir / ".plan"
            if queue.state.get("branch", "") != branch:
                write_field(plan_file, "branch", branch)
            if covers and queue.state.get("covers", "") and covers != queue.state.get("covers", ""):
                write_field(plan_file, "covers", covers)
            return ScaffoldResult(
                plan_path=str(plan_file),
                journal_path=str(journal_path) if journal_path.exists() else "",
                created=False,
            )

    if not force and queue_path.exists():
        queue = read_queue(workspace)
        if queue:
            plan_file = qdir / ".plan" if (qdir / ".plan").exists() else queue_path
            if queue.state.get("branch", "") != branch:
                write_field(plan_file, "branch", branch)
            if covers and queue.state.get("covers", "") and covers != queue.state.get("covers", ""):
                write_field(plan_file, "covers", covers)
            return ScaffoldResult(
                plan_path=str(queue_path),
                journal_path=str(journal_path) if journal_path.exists() else "",
                created=False,
            )

    if not force and plan_path.exists() and journal_path.exists():
        content = plan_path.read_text()
        plan_covers = ""
        plan_branch_field = ""
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("covers:"):
                plan_covers = stripped.split(":", 1)[1].strip()
            elif stripped.startswith("branch:"):
                plan_branch_field = stripped.split(":", 1)[1].strip()
        stale = False
        if covers and plan_covers and covers != plan_covers:
            stale = True
        if not stale:
            if "## State" in content and "\nstate:" not in content:
                write_field(plan_path, "state", "active")
            if plan_branch_field != branch:
                write_field(plan_path, "branch", branch)
            return ScaffoldResult(
                plan_path=str(plan_path),
                journal_path=str(journal_path),
                created=False,
            )

    if today is None:
        today = date.today().isoformat()

    if not covers:
        covers = issue

    if plan_content:
        write_plan(plan_path, plan_content)
    else:
        from plan_manager import build_plan_content, QueueItem, IssueRef

        state = {
            "branch": branch,
            "state": "scaffolded",
            "project-sha": project_sha,
            "date": today,
            "issue-repo": issue_repo,
            "covers": covers,
            "design-repo": design_repo,
            "design-section-hashes": design_section_hashes,
            "flyway-next-v": flyway_next_v,
        }

        if issue:
            items = [QueueItem(ref=IssueRef(repo=issue_repo, number=int(issue)),
                               title=f"Issue #{issue}", active=True)]
        else:
            items = []
        write_plan(plan_path, build_plan_content(branch, items, today, state=state))

    journal_path.write_text(f"# Design Journal — {branch}\n")

    return ScaffoldResult(
        plan_path=str(plan_path),
        journal_path=str(journal_path),
        created=True,
    )


def parse_args(args: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for arg in args:
        if "=" in arg:
            k, _, v = arg.partition("=")
            result[k.strip()] = v.strip()
    return result


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1

    workspace = Path(sys.argv[1]).resolve()
    params = parse_args(sys.argv[2:])

    missing = REQUIRED - params.keys()
    if missing:
        print(f"ERROR=Missing required params: {', '.join(sorted(missing))}", file=sys.stderr)
        return 1

    if not workspace.is_dir():
        print(f"ERROR=Workspace path does not exist: {workspace}", file=sys.stderr)
        return 1

    covers = params.get("covers", "") or params.get("issue", "")
    issue_repo = params.get("issue-repo", "")
    if covers and issue_repo and _wl and params.get("skip-duplicate-check") != "yes":
        try:
            import os as _os
            _db = _os.environ.get("WORKLOG_DB")
            _conn = _wl.connect(_db) if _db else _wl.connect()
            for n in parse_covers(covers):
                active = _wl.check_active_work(_conn, n, issue_repo)
                if active:
                    for item in active:
                        print(f"DUPLICATE_CONFLICT=#{n} active on {item['branch']} ({item['location']}) at {item['repo_path']}")
                    print("DUPLICATE=yes")
                    print(f"HINT=pass skip-duplicate-check=yes to override")
                    _conn.close()
                    return 1
            _conn.close()
        except Exception:
            pass

    from verification.postconditions import pre_work_start
    vfindings = pre_work_start(workspace, branch=params["branch"])
    errors = [f for f in vfindings if f.severity == "ERROR"]
    if errors:
        for f in errors:
            print(f"PRECONDITION_FAILED={f.category} {f.message}")
        return 1

    try:
        result = scaffold(
            workspace=workspace,
            branch=params["branch"],
            project_sha=params["project-sha"],
            issue=params.get("issue", ""),
            issue_repo=issue_repo,
            covers=params.get("covers", ""),
            today=params.get("date"),
            flyway_next_v=params.get("flyway-next-v", "unknown"),
            design_repo=params.get("design-repo", "project"),
            design_section_hashes=params.get("design-section-hashes", ""),
            plan_content=params.get("plan-content", ""),
            force=params.get("force", "") == "yes",
        )
    except OSError as e:
        print(f"ERROR=Failed to write scaffold: {e}", file=sys.stderr)
        return 1

    print(f"PLAN_PATH={result.plan_path}")
    print(f"JOURNAL_PATH={result.journal_path}")
    print(f"CREATED={'yes' if result.created else 'no'}")

    if _wl and result.created:
        try:
            import os as _os
            _db_path = _os.environ.get("WORKLOG_DB")
            _conn = _wl.connect(_db_path) if _db_path else _wl.connect()
            issue_num = int(params.get("issue", "0") or "0")
            issue_repo_str = params.get("issue-repo", "")
            _wl.record_work_start(
                _conn, params["branch"], str(workspace),
                issue_number=issue_num,
                issue_repo=issue_repo_str,
                covers=params.get("covers", ""),
            )
            if issue_num > 0:
                _wl.record_issue_activate(
                    _conn, params["branch"], str(workspace),
                    issue_number=issue_num,
                    issue_repo=issue_repo_str,
                )
            _conn.close()
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    sys.exit(main())

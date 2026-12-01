#!/usr/bin/env python3
"""Unified work state validation.

Single check registry replacing scattered validation across handover
epic hygiene, resume cross-check, ARC42 stale scan, verify_slot_close.py,
and audit_slot_merges.py.

Usage:
    python3 project/work_health.py --scope entry --project P --workspace W
    python3 project/work_health.py --scope wrap  --project P --workspace W
    python3 project/work_health.py --scope close --project P --workspace W --branch B
"""
import argparse
import subprocess
import sys
from enum import Enum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from queue_io import read_queue


class ClosureState(Enum):
    CLOSED = "closed"
    MERGED_UNSTAMPED = "merged_unstamped"
    STAMPED_UNMERGED = "stamped_unmerged"
    OPEN = "open"
    DELETED = "deleted"


_CLOSURE_PRIORITY = [
    ClosureState.CLOSED,
    ClosureState.MERGED_UNSTAMPED,
    ClosureState.OPEN,
    ClosureState.STAMPED_UNMERGED,
    ClosureState.DELETED,
]


def is_closed(
    project: str,
    branch: str,
    workspace: str | None = None,
    base_branch: str = "main",
) -> ClosureState:
    """Single predicate answering 'is this branch done?'

    All checks are local git, sub-second. Returns the worst state
    across project and workspace (if provided).
    """

    def _check_repo(repo_path: str, branch_name: str) -> ClosureState:
        exists = subprocess.run(
            ["git", "-C", repo_path, "branch", "--list", branch_name],
            capture_output=True, text=True, timeout=10,
        )
        if not exists.stdout.strip():
            return ClosureState.DELETED

        ahead = subprocess.run(
            ["git", "-C", repo_path, "log", "--oneline",
             f"{base_branch}..{branch_name}"],
            capture_output=True, text=True, timeout=10,
        )
        non_stamp_commits = []
        if ahead.stdout.strip():
            for line in ahead.stdout.strip().splitlines():
                parts = line.split(" ", 1)
                if len(parts) > 1 and parts[1].startswith("chore: branch closed"):
                    continue
                non_stamp_commits.append(line)

        last_commit = subprocess.run(
            ["git", "-C", repo_path, "log", "-1", "--format=%s", branch_name],
            capture_output=True, text=True, timeout=10,
        )
        is_stamped = last_commit.stdout.strip().startswith("chore: branch closed")

        merged = len(non_stamp_commits) == 0
        if merged and is_stamped:
            return ClosureState.CLOSED
        if merged and not is_stamped:
            return ClosureState.MERGED_UNSTAMPED
        if not merged and is_stamped:
            return ClosureState.STAMPED_UNMERGED
        return ClosureState.OPEN

    project_state = _check_repo(project, branch)

    if workspace is None:
        return project_state

    workspace_state = _check_repo(workspace, branch)

    if workspace_state == ClosureState.DELETED:
        return project_state

    return max(project_state, workspace_state,
               key=lambda s: _CLOSURE_PRIORITY.index(s))


from git_util import git as _canonical_git


def _git(repo, *args, timeout=10):
    try:
        r = _canonical_git(repo, *args, timeout=timeout)
        return r.stdout.strip(), r.returncode
    except subprocess.TimeoutExpired:
        return "", 1


def _parse_pause_stack(workspace):
    stack_path = Path(workspace) / ".pause-stack"
    if not stack_path.exists():
        stack_path = Path(workspace) / "design" / ".pause-stack"
    if not stack_path.exists():
        return []
    entries = []
    current = {}
    for line in stack_path.read_text().splitlines():
        line = line.strip()
        if line.startswith("- branch:"):
            if current:
                entries.append(current)
            current = {"branch": line.split(":", 1)[1].strip()}
        elif ":" in line and current:
            key, val = line.split(":", 1)
            current[key.strip()] = val.strip()
    if current:
        entries.append(current)
    return entries


def _parse_yaml_intent(path):
    if not path.exists():
        return None
    try:
        data = {}
        for line in path.read_text().splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                data[key.strip()] = val.strip()
        return data
    except Exception:
        return {"_parse_error": True}


def check_meta_consistency(project, workspace, base_branch="main"):
    queue = read_queue(Path(workspace))
    if not queue:
        return "CHECK=meta_consistency STATUS=ok"
    meta_branch = queue.state.get("branch", "")
    if not meta_branch:
        return "CHECK=meta_consistency STATUS=ok"
    current, _ = _git(workspace, "branch", "--show-current")
    if current == base_branch and meta_branch == base_branch:
        return "CHECK=meta_consistency STATUS=ok"
    if current == base_branch and meta_branch != base_branch:
        return (f"CHECK=meta_consistency STATUS=warn "
                f"DETAIL=.plan says branch '{meta_branch}' but on {base_branch} — orphaned .plan")
    if current != meta_branch:
        return (f"CHECK=meta_consistency STATUS=warn "
                f"DETAIL=.plan says '{meta_branch}', git says '{current}'")
    return "CHECK=meta_consistency STATUS=ok"


def check_pause_stack(project, workspace):
    entries = _parse_pause_stack(workspace)
    if not entries:
        return "CHECK=pause_stack STATUS=ok"
    warnings = []
    for e in entries:
        branch = e.get("branch", "unknown")
        exists_out, _ = _git(project, "branch", "--list", branch)
        if not exists_out:
            warnings.append(f"{branch} branch deleted")
    if warnings:
        return f"CHECK=pause_stack STATUS=warn DETAIL={'; '.join(warnings)}"
    return "CHECK=pause_stack STATUS=ok"


def check_workspace_alignment(project, workspace):
    if str(Path(project).resolve()) == str(Path(workspace).resolve()):
        return "CHECK=workspace_alignment STATUS=ok"
    w_branch, _ = _git(workspace, "branch", "--show-current")
    p_branch, _ = _git(project, "branch", "--show-current")
    if w_branch != p_branch:
        return (f"CHECK=workspace_alignment STATUS=warn "
                f"DETAIL=workspace on '{w_branch}', project on '{p_branch}'")
    return "CHECK=workspace_alignment STATUS=ok"


def check_workspace_integrity(project, workspace):
    if str(Path(project).resolve()) == str(Path(workspace).resolve()):
        return "CHECK=workspace_integrity STATUS=ok"
    try:
        _ws_init = str(Path(__file__).parent.parent / "workspace-init")
        if _ws_init not in sys.path:
            sys.path.insert(0, _ws_init)
        from workspace_create import validate_workspace_location, validate_workspace_marker
        loc_err = validate_workspace_location(Path(workspace))
        if loc_err:
            return f"CHECK=workspace_integrity STATUS=fail DETAIL={loc_err}"
        marker_err = validate_workspace_marker(Path(workspace), Path(project))
        if marker_err:
            return f"CHECK=workspace_integrity STATUS=warn DETAIL={marker_err}"
    except ImportError:
        pass
    return "CHECK=workspace_integrity STATUS=ok"


def _reference(repo):
    import canonical_sync
    return canonical_sync.reference(repo)


def check_main_divergence(project, workspace):
    """Warn about what needs attention, not about landed work awaiting publish.

    A slot clone ahead of or behind its canonical repo is worth a warning. A
    canonical repo ahead of its remote is the normal state between landing and
    publishing and is not reported here; behind its remote is.
    """
    warnings = []
    for label, repo in [("project", project), ("workspace", workspace)]:
        ref, kind = _reference(repo)
        if not ref:
            continue
        ahead, rc = _git(repo, "log", f"{ref}..main", "--oneline")
        if rc != 0:
            continue
        if ahead and kind == "canonical":
            count = len(ahead.splitlines())
            warnings.append(f"{label} {count} commit(s) on main that canonical lacks")
        behind, rc = _git(repo, "log", f"main..{ref}", "--oneline")
        if rc == 0 and behind:
            count = len(behind.splitlines())
            warnings.append(f"{label} {count} commit(s) behind {ref}")
    if warnings:
        return f"CHECK=main_divergence STATUS=warn DETAIL={'; '.join(warnings)}"
    return "CHECK=main_divergence STATUS=ok"


def check_stale_scaffold_on_main(project, workspace, base_branch="main"):
    current, _ = _git(workspace, "branch", "--show-current")
    if current != base_branch:
        return "CHECK=stale_scaffold_on_main STATUS=ok"
    ws = Path(workspace)
    queue = read_queue(ws)
    if queue:
        status = queue.state.get("status", "")
        if status in ("drained", "active"):
            stale = []
            for name in (".meta", ".epic", "JOURNAL.md", ".execute-progress"):
                if (ws / name).exists():
                    stale.append(name)
            if stale:
                return (f"CHECK=stale_scaffold_on_main STATUS=warn "
                        f"DETAIL=workspace main has stale scaffold: {', '.join(stale)} — run cleanup-scaffold")
            return "CHECK=stale_scaffold_on_main STATUS=ok"
    stale = []
    inherited = (".plan", ".queue") if _queue_is_elsewhere(ws) else ()
    for name in (".plan", ".queue", ".meta", ".epic", "JOURNAL.md", ".execute-progress"):
        if name in inherited:
            continue
        if (ws / name).exists():
            stale.append(name)
    if stale:
        return (f"CHECK=stale_scaffold_on_main STATUS=warn "
                f"DETAIL=workspace main has stale scaffold: {', '.join(stale)} — run cleanup-scaffold")
    return "CHECK=stale_scaffold_on_main STATUS=ok"


def check_dirty_main(project, workspace, base_branch="main"):
    current, _ = _git(project, "branch", "--show-current")
    if current != base_branch:
        return "CHECK=dirty_main STATUS=ok"
    status, _ = _git(project, "status", "--porcelain")
    if status:
        return f"CHECK=dirty_main STATUS=warn DETAIL=project {base_branch} has uncommitted changes"
    return "CHECK=dirty_main STATUS=ok"


def check_partial_pause(project, workspace):
    path = Path(workspace) / ".pausing"
    if not path.exists():
        path = Path(workspace) / "design" / ".pausing"
    data = _parse_yaml_intent(path)
    if data is None:
        return "CHECK=partial_pause STATUS=ok"
    branch = data.get("branch", "unknown")
    current, _ = _git(project, "branch", "--show-current")
    stack_entries = _parse_pause_stack(workspace)
    in_stack = any(e.get("branch") == branch for e in stack_entries)
    if current != branch and in_stack:
        path.unlink()
        return "CHECK=partial_pause STATUS=ok DETAIL=stale .pausing removed (pause completed)"
    steps = [f"{k}={v}" for k, v in data.items()
             if k not in ("branch", "started", "_parse_error")]
    return f"CHECK=partial_pause STATUS=warn DETAIL={branch} pause interrupted ({', '.join(steps)})"


def check_partial_resume(project, workspace):
    path = Path(workspace) / ".resuming"
    if not path.exists():
        path = Path(workspace) / "design" / ".resuming"
    data = _parse_yaml_intent(path)
    if data is None:
        return "CHECK=partial_resume STATUS=ok"
    branch = data.get("branch", "unknown")
    current, _ = _git(project, "branch", "--show-current")
    stack_entries = _parse_pause_stack(workspace)
    in_stack = any(e.get("branch") == branch for e in stack_entries)
    if current == branch and not in_stack:
        path.unlink()
        return "CHECK=partial_resume STATUS=ok DETAIL=stale .resuming removed (resume completed)"
    steps = [f"{k}={v}" for k, v in data.items()
             if k not in ("branch", "started", "_parse_error")]
    return f"CHECK=partial_resume STATUS=warn DETAIL={branch} resume interrupted ({', '.join(steps)})"


def check_branch_closure(project, workspace):
    branches_to_check = set()
    for e in _parse_pause_stack(workspace):
        if "branch" in e:
            branches_to_check.add(e["branch"])
    queue = read_queue(Path(workspace))
    if queue and queue.state.get("branch", ""):
        branches_to_check.add(queue.state["branch"])
    if not branches_to_check:
        return "CHECK=branch_closure STATUS=ok"
    findings = []
    for branch in sorted(branches_to_check):
        state = is_closed(str(project), branch, workspace=str(workspace))
        if state == ClosureState.MERGED_UNSTAMPED:
            findings.append(f"{branch} MERGED_UNSTAMPED — offer stamp")
        elif state == ClosureState.STAMPED_UNMERGED:
            findings.append(f"{branch} STAMPED_UNMERGED — investigate")
    if findings:
        return f"CHECK=branch_closure STATUS=warn DETAIL={'; '.join(findings)}"
    return "CHECK=branch_closure STATUS=ok"


def _queue_is_elsewhere(workspace) -> bool:
    """The area keeps its queue at its root or in a notes store (#577): any
    .queue or .plan in this workspace was inherited from the repo and is not
    this area's work. It is never judged, rewritten or called stale."""
    from queue_io import queue_dir
    return queue_dir(Path(workspace)) != Path(workspace)


def check_plan_state(project, workspace, owner_repo=None):
    if _queue_is_elsewhere(workspace):
        return "CHECK=plan_state STATUS=ok"
    plan_path = Path(workspace) / ".plan"
    if not plan_path.exists():
        return "CHECK=plan_state STATUS=ok"
    if not owner_repo:
        return "CHECK=plan_state STATUS=skip DETAIL=no OWNER_REPO configured"

    sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))
    from plan_manager import parse_plan, flatten_leaves, mark_completed

    tree = parse_plan(plan_path)
    leaves = flatten_leaves(tree)
    open_issues = [l for l in leaves if not l.completed]
    if not open_issues:
        return "CHECK=plan_state STATUS=ok"

    by_repo: dict[str, list] = {}
    for leaf in open_issues:
        by_repo.setdefault(leaf.ref.repo, []).append(leaf)

    changed = []
    for repo, repo_leaves in by_repo.items():
        try:
            result = subprocess.run(
                ["gh", "issue", "list", "--repo", repo, "--state", "all",
                 "--json", "number,state,title", "--limit", "500"],
                capture_output=True, text=True, timeout=15,
            )
            if result.returncode != 0:
                continue
            import json
            issues = {i["number"]: i for i in json.loads(result.stdout)}
        except (subprocess.TimeoutExpired, Exception):
            continue

        for leaf in repo_leaves:
            gh = issues.get(leaf.ref.number)
            if gh and gh["state"] == "CLOSED":
                if leaf.title and gh.get("title"):
                    plan_t = leaf.title.lower()
                    gh_t = gh["title"].lower()
                    if plan_t not in gh_t and gh_t not in plan_t:
                        continue
                mark_completed(plan_path, leaf.ref)
                changed.append(f"{leaf.ref} now CLOSED")
            elif not gh:
                try:
                    result = subprocess.run(
                        ["gh", "issue", "view", str(leaf.ref.number),
                         "--repo", leaf.ref.repo,
                         "--json", "state,title",
                         "--jq", "[.state, .title] | @tsv"],
                        capture_output=True, text=True, timeout=5,
                    )
                    if result.returncode != 0:
                        continue
                    parts = result.stdout.strip().split("\t", 1)
                    if len(parts) != 2:
                        continue
                    gh_state, gh_title = parts
                    if gh_state == "CLOSED":
                        if leaf.title and gh_title:
                            plan_t = leaf.title.lower()
                            gh_t = gh_title.lower()
                            if plan_t not in gh_t and gh_t not in plan_t:
                                continue
                        mark_completed(plan_path, leaf.ref)
                        changed.append(f"{leaf.ref} now CLOSED")
                except subprocess.TimeoutExpired:
                    pass

    if changed:
        return f"CHECK=plan_state STATUS=changed DETAIL={', '.join(changed)}"
    return "CHECK=plan_state STATUS=ok"


def format_resume_display(workspace, health_output=""):
    """Render .queue as a human-readable queue summary for the resume path."""
    tree = read_queue(Path(workspace))
    if not tree:
        return ""
    from plan_manager import flatten_leaves
    items = flatten_leaves(tree)
    if not items:
        return ""

    completed = [i for i in items if i.completed]
    active_items = [i for i in items if i.active]
    pending = [i for i in items if not i.completed and not i.active]

    lines = [f"## Queue ({len(items)} items, {len(completed)} complete, "
             f"{len(active_items)} active):"]
    for i in completed:
        lines.append(f"  ✅ {i.ref} — {i.title}")
    for i in active_items:
        lines.append(f"  → {i.ref} — {i.title} (current)")
    for i in pending:
        lines.append(f"     {i.ref} — {i.title}")

    health_notes = []
    for line in health_output.splitlines():
        if "CHECK=plan_state" in line and "STATUS=changed" in line:
            detail = line.split("DETAIL=", 1)[1] if "DETAIL=" in line else ""
            health_notes.append(f"  work_health: {detail}")
    if health_notes:
        lines.append("")
        lines.extend(health_notes)

    return "\n".join(lines)


def check_recent_notes(project, workspace):
    notes_path = Path(workspace) / "NOTES.md"
    if not notes_path.exists():
        return "CHECK=recent_notes STATUS=ok"
    import time
    now = time.time()
    cutoff_days = 7
    recent = []
    current_date = None
    for line in notes_path.read_text().splitlines():
        if line.startswith("## "):
            current_date = line[3:].strip()
            try:
                from datetime import datetime as _dt
                d = _dt.strptime(current_date, "%Y-%m-%d")
                age = (now - d.timestamp()) / 86400
                if age > cutoff_days:
                    break
            except ValueError:
                continue
        elif current_date and line.startswith("- "):
            recent.append(line)
    if recent:
        return f"CHECK=recent_notes STATUS=info DETAIL={len(recent)} recent note(s)"
    return "CHECK=recent_notes STATUS=ok"


def check_stale_branches(project, workspace):
    out, rc = _git(project, "for-each-ref", "--sort=-committerdate",
                    "--format=%(refname:short) %(committerdate:unix)", "refs/heads/")
    if rc != 0:
        return "CHECK=stale_branches STATUS=ok"
    import time
    now = time.time()
    stale = []
    for line in out.splitlines():
        parts = line.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        branch, ts = parts[0], parts[1]
        if branch == "main":
            continue
        try:
            age_days = (now - float(ts)) / 86400
        except ValueError:
            continue
        if age_days > 7:
            stale.append(f"{branch} ({int(age_days)}d)")
    if stale:
        return f"CHECK=stale_branches STATUS=warn DETAIL={'; '.join(stale)}"
    return "CHECK=stale_branches STATUS=ok"


def check_close_gate(project, workspace, branch):
    if not branch:
        return "CHECK=close_gate STATUS=error DETAIL=no branch specified"
    state = is_closed(str(project), branch, workspace=str(workspace))
    if state == ClosureState.CLOSED:
        ref, kind = _reference(project)
        ahead = _git(project, "log", f"{ref}..main", "--oneline")[0] if ref else ""
        count = len(ahead.splitlines()) if ahead else 0
        if count and kind == "canonical":
            return (f"CHECK=close_gate STATUS=fail "
                    f"DETAIL=branch CLOSED but {count} commit(s) on main never reached canonical")
        if count:
            # Landed on disk; publishing is a separate step and not part of closing.
            return f"CHECK=close_gate STATUS=pass VERIFIED=yes UNPUBLISHED={count}"
        return "CHECK=close_gate STATUS=pass VERIFIED=yes"
    return f"CHECK=close_gate STATUS=fail DETAIL=branch state is {state.value} VERIFIED=no"


def check_prior_findings(project, workspace):
    from findings import read_findings

    findings_path = Path(workspace) / ".audit" / "findings.jsonl"
    if not findings_path.exists():
        return "CHECK=prior_findings STATUS=ok"
    try:
        all_findings = read_findings(findings_path)
        open_findings = [f for f in all_findings if f.get("status") == "open"]
        if not open_findings:
            return "CHECK=prior_findings STATUS=ok"

        def _fmt(f):
            cat = f.get("category", "unknown")
            dim = f.get("dimension")
            sev = (f.get("severity") or "warning").upper()
            tag = f"{cat}/{dim}/{sev}" if dim else f"{cat}/{sev}"
            detail = f.get("detail", f.get("check", ""))
            source = f.get("source", "")
            return f"[{tag}] {detail}" + (f" ({source})" if source else "")

        details = "; ".join(_fmt(f) for f in open_findings[:5])
        suffix = f" (+{len(open_findings) - 5} more)" if len(open_findings) > 5 else ""
        return f"CHECK=prior_findings STATUS=warn DETAIL={len(open_findings)} open finding(s): {details}{suffix}"
    except (ValueError, KeyError):
        return "CHECK=prior_findings STATUS=ok"


ENTRY_CHECKS = [
    lambda p, w, bb: check_meta_consistency(p, w, bb),
    lambda p, w, bb: check_pause_stack(p, w),
    lambda p, w, bb: check_workspace_alignment(p, w),
    lambda p, w, bb: check_workspace_integrity(p, w),
    lambda p, w, bb: check_main_divergence(p, w),
    lambda p, w, bb: check_dirty_main(p, w, bb),
    lambda p, w, bb: check_stale_scaffold_on_main(p, w, bb),
    lambda p, w, bb: check_partial_pause(p, w),
    lambda p, w, bb: check_partial_resume(p, w),
    lambda p, w, bb: check_branch_closure(p, w),
    lambda p, w, bb: check_recent_notes(p, w),
    lambda p, w, bb: check_prior_findings(p, w),
]


WRAP_CHECKS = ENTRY_CHECKS + [
    lambda p, w, bb: check_stale_branches(p, w),
]


def run_checks(scope, project, workspace, branch=None, owner_repo=None, base_branch="main"):
    if scope == "entry":
        checks = list(ENTRY_CHECKS)
        if owner_repo:
            checks.append(lambda p, w, bb: check_plan_state(p, w, owner_repo))
    elif scope == "wrap":
        checks = list(WRAP_CHECKS)
        if owner_repo:
            checks.append(lambda p, w, bb: check_plan_state(p, w, owner_repo))
    elif scope == "close":
        result = check_close_gate(project, workspace, branch)
        print(result)
        verified = "VERIFIED=yes" in result
        print(f"VERIFIED={'yes' if verified else 'no'}")
        return
    else:
        print(f"SCOPE={scope} STATUS=not_implemented")
        return

    fixed = 0
    warnings = 0
    errors = 0

    for check_fn in checks:
        result = check_fn(project, workspace, base_branch)
        print(result)
        if "STATUS=fix" in result or "STATUS=changed" in result:
            fixed += 1
        elif "STATUS=warn" in result:
            warnings += 1
        elif "STATUS=error" in result:
            errors += 1

    print(f"FIXED={fixed} WARNINGS={warnings} ERRORS={errors}")


def main():
    parser = argparse.ArgumentParser(description="Unified work state validation")
    parser.add_argument("--scope", required=True, choices=["entry", "wrap", "close"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--branch", default=None)
    parser.add_argument("--owner-repo", default=None)
    parser.add_argument("--base-branch", default="main")
    args = parser.parse_args()
    run_checks(args.scope, args.project, args.workspace, args.branch,
               owner_repo=args.owner_repo, base_branch=args.base_branch)


if __name__ == "__main__":
    main()

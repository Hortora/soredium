#!/usr/bin/env python3
"""Audit every stamped branch in a repo against the base branch.

Finds branches whose tip commit subject starts with "chore: branch closed"
and verifies that their content is actually on the base branch, using
landed_check.content_on_base.

Usage:
    python3 scripts/audit_stamps.py <repo> [base=main] [--remote]

    --remote  Include remote-tracking branches (refs/remotes/origin/*)

Output (KEY=VALUE lines):
    BRANCH=<name> STATUS=<ok|NOT_LANDED|error> METHOD=<how proved> [MISSING=<files>]
    SUMMARY=<total> checked=<N> ok=<N> not_landed=<N> errors=<N>

Exit code:
    0  all branches verified
    1  at least one branch not landed
    2  usage error
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_project_dir = str(Path(__file__).resolve().parent.parent / "project")
if _project_dir not in sys.path:
    sys.path.insert(0, _project_dir)

import landed_check


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, timeout=30,
    )


def _stamped_branches(repo: Path, include_remote: bool = False) -> list[str]:
    """Find all branches whose tip is a stamp commit."""
    refs = ["refs/heads/"]
    if include_remote:
        refs.append("refs/remotes/origin/")
    result = _git(repo, "for-each-ref", "--format=%(refname:short) %(subject)", *refs)
    if result.returncode != 0:
        return []
    branches = []
    for line in result.stdout.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[1].startswith("chore: branch closed"):
            branches.append(parts[0])
    return branches


def _branch_tip_before_stamp(repo: Path, branch: str) -> str:
    """The commit before the stamp, which holds the actual work."""
    result = _git(repo, "log", "-1", "--format=%s", branch)
    if result.returncode != 0:
        return ""
    if not result.stdout.strip().startswith("chore: branch closed"):
        return _git(repo, "rev-parse", branch).stdout.strip()
    parent = _git(repo, "rev-parse", f"{branch}~1")
    return parent.stdout.strip() if parent.returncode == 0 else ""


def _base_ancestors(repo: Path, base: str) -> set[str]:
    """All commit SHAs reachable from base, read once."""
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-list", base],
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        return set()
    return set(result.stdout.splitlines())


def _batch_work_tips(repo: Path, branches: list[str]) -> dict[str, str]:
    """Resolve the work commit (before the stamp) for each branch.

    Uses one git rev-parse call for all refs. Falls back to per-branch
    on failure.
    """
    if not branches:
        return {}
    refs = [f"{b}~1" for b in branches]
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse"] + refs,
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        return {b: _branch_tip_before_stamp(repo, b) for b in branches}
    shas = [s for s in result.stdout.strip().splitlines() if s]
    if len(shas) != len(branches):
        return {b: _branch_tip_before_stamp(repo, b) for b in branches}
    return dict(zip(branches, shas))


def audit(repo: Path, base: str = "main",
          include_remote: bool = False) -> tuple[list[dict], dict]:
    branches = _stamped_branches(repo, include_remote)
    results: list[dict] = []
    ok = not_landed = errors = 0

    ancestors = _base_ancestors(repo, base)
    tips = _batch_work_tips(repo, branches)

    need_check: list[str] = []
    for branch in branches:
        tip = tips.get(branch, "")
        if not tip:
            results.append({"branch": branch, "status": "error",
                            "detail": "could not find commit before stamp"})
            errors += 1
            continue
        if tip in ancestors:
            results.append({"branch": branch, "status": "ok",
                            "method": "ancestry"})
            ok += 1
        else:
            need_check.append(branch)

    def _check_one(branch: str) -> dict:
        tip = tips[branch]
        try:
            check = landed_check.content_on_base(repo, tip, base)
        except Exception as exc:
            return {"branch": branch, "status": "error",
                    "detail": str(exc)[:200]}
        if check.landed:
            return {"branch": branch, "status": "ok", "method": check.method}
        return {"branch": branch, "status": "NOT_LANDED",
                "detail": check.describe(), "missing": check.missing}

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        for entry in pool.map(_check_one, need_check):
            results.append(entry)
            if entry["status"] == "ok":
                ok += 1
            elif entry["status"] == "NOT_LANDED":
                not_landed += 1
            else:
                errors += 1

    summary = {"total": len(branches), "ok": ok,
               "not_landed": not_landed, "errors": errors}
    return results, summary


def main() -> int:
    if len(sys.argv) < 2:
        print("ERROR=missing_repo")
        print("Usage: audit_stamps.py <repo> [base=main] [--remote]")
        return 2

    repo = Path(sys.argv[1])
    if not repo.is_dir():
        print(f"ERROR=repo_not_found:{repo}")
        return 2

    base = "main"
    include_remote = False
    for arg in sys.argv[2:]:
        if arg.startswith("base="):
            base = arg.split("=", 1)[1]
        elif arg == "--remote":
            include_remote = True

    results, summary = audit(repo, base, include_remote)
    for entry in results:
        parts = [f"BRANCH={entry['branch']}", f"STATUS={entry['status']}"]
        if entry.get("method"):
            parts.append(f"METHOD={entry['method']}")
        if entry.get("detail"):
            parts.append(f"DETAIL={entry['detail']}")
        if entry.get("missing"):
            parts.append(f"MISSING={','.join(entry['missing'][:10])}")
        print(" ".join(parts))
    print(f"SUMMARY={summary['total']} checked={summary['total']} "
          f"ok={summary['ok']} not_landed={summary['not_landed']} "
          f"errors={summary['errors']}")

    return 1 if summary["not_landed"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())

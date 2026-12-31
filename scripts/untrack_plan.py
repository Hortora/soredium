#!/usr/bin/env python3
"""Untrack .plan from git branches in slot project repos.

.plan files committed to code branches (main and feature branches) cause
stale queue copies to appear in the working directory, bypassing queue_dir().
This script removes .plan from the git index on every affected branch and
adds .plan to .gitignore on main.

Usage:
    python3 scripts/untrack_plan.py scan <dir>                # find affected repos
    python3 scripts/untrack_plan.py fix <repo> [--dry-run]    # fix one repo
    python3 scripts/untrack_plan.py fix-all <dir> [--dry-run] # fix all under dir

Refs: Hortora/soredium#709
"""

import subprocess
import sys
from pathlib import Path


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo)] + list(args),
        capture_output=True, text=True,
    )


def _is_plan_tracked(repo: Path, branch: str | None = None) -> bool:
    if branch is None:
        r = _git(repo, "ls-files", ".plan")
        return r.returncode == 0 and bool(r.stdout.strip())
    r = _git(repo, "ls-tree", "--name-only", branch, ".plan")
    return r.returncode == 0 and ".plan" in r.stdout


def _current_branch(repo: Path) -> str:
    r = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    return r.stdout.strip()


def _branches_with_plan(repo: Path) -> list[str]:
    r = _git(repo, "branch", "--list", "--format=%(refname:short)")
    if r.returncode != 0 or not r.stdout.strip():
        return []
    # Skip 'notes' branch — .plan is supposed to be tracked there (it IS the queue)
    return [b for b in r.stdout.strip().split("\n")
            if b != "notes" and _is_plan_tracked(repo, b)]


def _has_uncommitted(repo: Path) -> bool:
    """Check for uncommitted changes, ignoring .plan-related state.

    An untracked .plan or a staged .plan deletion is exactly what this
    migration produces/cleans — not a reason to refuse.
    """
    r = _git(repo, "status", "--porcelain")
    if not r.stdout.strip():
        return False
    for line in r.stdout.rstrip("\n").splitlines():
        filename = line[3:].strip()
        if filename == ".plan":
            continue
        return True
    return False


def _clean_residual_plan(repo: Path) -> str | None:
    """Remove a residual .plan from the working directory if present."""
    plan = repo / ".plan"
    if plan.exists():
        r = _git(repo, "ls-files", ".plan")
        if not (r.returncode == 0 and r.stdout.strip()):
            plan.unlink()
            return "removed residual .plan from working directory"
    return None


def _find_slot_dirs(root: Path) -> list[Path]:
    """Find active slot and clone directories, skipping attic/quarantine."""
    slots: list[Path] = []
    for item in sorted(root.iterdir()):
        if not item.is_dir() or item.name in ("attic", "quarantine", ".git"):
            continue
        if item.name.startswith("."):
            continue
        if (item / ".slot").exists() or (item / ".permanent").exists():
            slots.append(item)
        elif item.name == "clone":
            for sub in sorted(item.iterdir()):
                if sub.is_dir() and (sub / ".slot").exists():
                    slots.append(sub)
        elif item.name == "slots":
            slots.extend(_find_slot_dirs(item))
    return slots


def _find_project_repos(slot: Path) -> list[Path]:
    """Find git repos inside a slot, excluding .notes."""
    repos: list[Path] = []
    for item in sorted(slot.iterdir()):
        if not item.is_dir() or item.name in (".notes", ".git"):
            continue
        if (item / ".git").exists():
            repos.append(item)
    return repos


def scan(root: Path) -> list[dict[str, object]]:
    """Find project repos (not .notes) with .plan tracked in git."""
    results: list[dict[str, object]] = []

    # If root itself is a slot/clone, scan it directly
    if (root / ".slot").exists() or (root / ".permanent").exists():
        slot_dirs = [root]
    else:
        slot_dirs = _find_slot_dirs(root)

    for slot in slot_dirs:
        for repo in _find_project_repos(slot):
            branches = _branches_with_plan(repo)
            if branches:
                results.append({
                    "repo": str(repo),
                    "current_branch": _current_branch(repo),
                    "branches": branches,
                })
    return results


def fix(repo: Path, dry_run: bool = False) -> list[str]:
    """Untrack .plan on all branches of a repo."""
    actions: list[str] = []
    repo = repo.resolve()

    if not (repo / ".git").exists():
        return [f"ERROR: {repo} is not a git repository"]

    # Clean residual .plan from a prior partial run
    if not dry_run:
        cleaned = _clean_residual_plan(repo)
        if cleaned:
            actions.append(cleaned)

    if _has_uncommitted(repo):
        return [f"ERROR: {repo} has uncommitted changes — commit or stash first"]

    branches = _branches_with_plan(repo)
    if not branches:
        return [f"OK: no branches with .plan tracked in {repo.name}"]

    original = _current_branch(repo)
    has_main = "main" in branches

    # Fix main first (adds .gitignore entry)
    if has_main:
        if original != "main":
            if dry_run:
                actions.append(f"WOULD checkout main")
            else:
                r = _git(repo, "checkout", "main")
                if r.returncode != 0:
                    return actions + [f"ERROR: checkout main failed: {r.stderr.strip()}"]

        if _is_plan_tracked(repo):
            if dry_run:
                actions.append("WOULD git rm --cached .plan on main")
            else:
                _git(repo, "rm", "--cached", "-q", ".plan")
                # Remove from working directory so checkout of other branches succeeds
                plan_file = repo / ".plan"
                if plan_file.exists():
                    plan_file.unlink()
                actions.append("untracked .plan on main")

        # Add .plan to .gitignore
        gitignore = repo / ".gitignore"
        has_ignore = False
        if gitignore.exists():
            for line in gitignore.read_text().splitlines():
                if line.strip() == ".plan":
                    has_ignore = True
                    break
        if not has_ignore:
            if dry_run:
                actions.append("WOULD add .plan to .gitignore on main")
            else:
                existing = gitignore.read_text() if gitignore.exists() else ""
                with open(gitignore, "a") as f:
                    if existing and not existing.endswith("\n"):
                        f.write("\n")
                    f.write(".plan\n")
                _git(repo, "add", ".gitignore")
                actions.append("added .plan to .gitignore")

        if not dry_run:
            r = _git(repo, "diff", "--cached", "--quiet")
            if r.returncode != 0:
                _git(repo, "commit", "-m",
                     "chore: untrack .plan — queue lives on notes branch\n\n"
                     "Refs: Hortora/soredium#709")
                actions.append("committed on main")

    # Fix feature branches
    feature_branches = [b for b in branches if b != "main"]
    for branch in feature_branches:
        if dry_run:
            actions.append(f"WOULD untrack .plan on {branch}")
            continue

        r = _git(repo, "checkout", branch)
        if r.returncode != 0:
            actions.append(f"WARNING: checkout {branch} failed: {r.stderr.strip()}")
            continue

        if _is_plan_tracked(repo):
            _git(repo, "rm", "--cached", "-q", ".plan")
            # Remove from working directory so checkout of next branch succeeds
            plan_file = repo / ".plan"
            if plan_file.exists():
                plan_file.unlink()
            r = _git(repo, "diff", "--cached", "--quiet")
            if r.returncode != 0:
                _git(repo, "commit", "-m",
                     "chore: untrack .plan — queue lives on notes branch\n\n"
                     "Refs: Hortora/soredium#709")
                actions.append(f"untracked .plan on {branch}")
            else:
                actions.append(f"{branch}: .plan already clean in index")
        else:
            actions.append(f"{branch}: .plan not in index (tree-only)")

    # Return to original branch
    if not dry_run and original:
        _git(repo, "checkout", original)
        actions.append(f"returned to {original}")

    return actions


def main() -> int:
    if len(sys.argv) < 3:
        print("Usage:", file=sys.stderr)
        print("  untrack_plan.py scan <dir>", file=sys.stderr)
        print("  untrack_plan.py fix <repo> [--dry-run]", file=sys.stderr)
        print("  untrack_plan.py fix-all <dir> [--dry-run]", file=sys.stderr)
        return 1

    command = sys.argv[1]
    target = Path(sys.argv[2]).resolve()
    dry_run = "--dry-run" in sys.argv

    if command == "scan":
        results = scan(target)
        if not results:
            print("No project repos found with .plan tracked.")
            return 0
        for r in results:
            print(f"REPO={r['repo']}")
            print(f"  BRANCH={r['current_branch']}")
            branches = r["branches"]
            assert isinstance(branches, list)
            print(f"  TRACKED_ON={', '.join(branches)}")
            print()
        print(f"Total: {len(results)} repos")
        return 0

    if command == "fix":
        if dry_run:
            print("DRY RUN — no changes\n")
        actions = fix(target, dry_run=dry_run)
        for a in actions:
            print(f"  {a}")
        return 1 if any(a.startswith("ERROR") for a in actions) else 0

    if command == "fix-all":
        if dry_run:
            print("DRY RUN — no changes\n")
        results = scan(target)
        if not results:
            print("No repos to fix.")
            return 0
        errors = False
        for r in results:
            repo_path = Path(str(r["repo"]))
            print(f"\n--- {repo_path.relative_to(target)} ---")
            actions = fix(repo_path, dry_run=dry_run)
            for a in actions:
                print(f"  {a}")
            if any(a.startswith("ERROR") for a in actions):
                errors = True
        return 1 if errors else 0

    print(f"Unknown command: {command}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""One-time sweep: migrate every .queue file under ~/claude to .plan.

When .plan exists beside it: checks each .queue item against .plan.
Items already in .plan → skip. Items whose GitHub issue is closed → skip.
Remaining open items → merge into .plan. Then deletes the .queue.

When only .queue exists: migrates it to .plan (content + rename to .queue.bak).

After cleanup, if .queue was tracked in git, stages the removal and commits.

Dry run by default; pass --apply to execute.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
from queue_io import migrate_queue_to_plan
from plan_manager import parse_plan, flatten_leaves, append_to_queue, QueueItem

SKIP_DIRS = {".git", "node_modules", ".claude", "__pycache__", ".venv",
             "target", ".playwright-mcp", ".worktrees", ".idea"}


def _refs(path: Path) -> set[str]:
    try:
        tree = parse_plan(path)
        return {str(l.ref) for l in flatten_leaves(tree)}
    except Exception:
        return set()


def _issue_state(ref: str) -> str:
    m = re.match(r'(.+)#(\d+)$', ref)
    if not m:
        return "UNKNOWN"
    repo, number = m.group(1), m.group(2)
    try:
        result = subprocess.run(
            ["gh", "issue", "view", number, "--repo", repo,
             "--json", "state", "-q", ".state"],
            capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return result.stdout.strip()
        return "UNKNOWN"
    except Exception:
        return "UNKNOWN"


def _git_root(path: Path):
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, cwd=path)
    if result.returncode == 0:
        return Path(result.stdout.strip())
    return None


def _is_tracked(git_root: Path, file_path: Path) -> bool:
    rel = file_path.relative_to(git_root)
    result = subprocess.run(
        ["git", "ls-files", "--error-unmatch", str(rel)],
        capture_output=True, text=True, cwd=git_root)
    return result.returncode == 0


def _git_rm_and_commit(git_root: Path, removed: list[Path], added: list[Path]):
    for f in removed:
        rel = f.relative_to(git_root)
        subprocess.run(["git", "rm", "--cached", "--quiet", str(rel)],
                       capture_output=True, cwd=git_root)
    for f in added:
        rel = f.relative_to(git_root)
        subprocess.run(["git", "add", str(rel)],
                       capture_output=True, cwd=git_root)
    # Also stage .queue.bak if it was created by migration
    for f in removed:
        bak = f.parent / ".queue.bak"
        if bak.exists():
            rel = bak.relative_to(git_root)
            # Don't track backups — add to .gitignore or just leave unstaged
            pass
    subprocess.run(
        ["git", "commit", "-m", "chore: migrate .queue → .plan"],
        capture_output=True, cwd=git_root)


def find_queues(root: Path) -> list[Path]:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if ".queue" in filenames:
            found.append(Path(dirpath) / ".queue")
    return sorted(found)


def main():
    apply = "--apply" in sys.argv
    root = Path.home() / "claude"
    queues = find_queues(root)

    if not queues:
        print("No .queue files found.")
        return 0

    # Group by git repo for atomic commits
    by_repo: dict[str, list[tuple[Path, str]]] = {}

    for q in queues:
        plan_sibling = q.parent / ".plan"
        action = ""

        if plan_sibling.exists():
            queue_refs = _refs(q)
            plan_refs = _refs(plan_sibling)
            orphaned = queue_refs - plan_refs

            if not orphaned:
                action = "DELETE (all items already in .plan)"
                if apply:
                    q.unlink()
                _print(apply, action, q)
            else:
                tree = parse_plan(q)
                leaves = flatten_leaves(tree)
                to_merge = []
                for leaf in leaves:
                    ref = str(leaf.ref)
                    if ref not in orphaned:
                        continue
                    state = _issue_state(ref)
                    if state == "CLOSED":
                        _print(apply, f"  SKIP {ref} (closed)", q)
                    elif state == "OPEN":
                        to_merge.append(leaf)
                        _print(apply, f"  MERGE {ref} (open)", q)
                    else:
                        _print(apply, f"  SKIP {ref} (state unknown)", q)

                if to_merge and apply:
                    from plan_manager import IssueRef
                    items = []
                    for l in to_merge:
                        ref_str = str(l.ref)
                        m = re.match(r'(.+)#(\d+)$', ref_str)
                        if m:
                            ref = IssueRef(repo=m.group(1), number=int(m.group(2)))
                        else:
                            ref = IssueRef(repo="", number=0)
                        items.append(QueueItem(ref=ref, title=l.title or ref_str))
                    append_to_queue(plan_sibling, items, skip_state_check=True)

                summary = f"{len(to_merge)} merged, {len(orphaned) - len(to_merge)} skipped"
                action = f"DELETE .queue ({summary})"
                if apply:
                    q.unlink()
                _print(apply, action, q)

        elif q.stat().st_size == 0:
            action = "DELETE (empty)"
            if apply:
                q.unlink()
            _print(apply, action, q)
        else:
            action = "MIGRATE → .plan"
            if apply:
                migrate_queue_to_plan(q.parent)
            _print(apply, action, q)

        # Track for git cleanup
        git_root = _git_root(q.parent)
        if git_root and _is_tracked(git_root, q):
            key = str(git_root)
            by_repo.setdefault(key, []).append((q, action))

    # Git cleanup: stage removals and commit per repo
    if apply and by_repo:
        print()
        for repo_path, entries in by_repo.items():
            gr = Path(repo_path)
            removed = [e[0] for e in entries]
            added = []
            for e_path, e_action in entries:
                if "MIGRATE" in e_action:
                    plan = e_path.parent / ".plan"
                    if plan.exists():
                        added.append(plan)
            _git_rm_and_commit(gr, removed, added)
            print(f"  GIT: committed .queue removal in {gr.name}")

    if not apply:
        tracked = sum(len(v) for v in by_repo.values())
        print(f"\n{len(queues)} .queue file(s), {tracked} git-tracked. "
              f"Run with --apply to execute.")
    else:
        print(f"\n{len(queues)} .queue file(s) processed.")
    return 0


def _print(apply: bool, action: str, path: Path):
    prefix = "  " if apply else "  WOULD "
    print(f"{prefix}{action}: {path}")


if __name__ == "__main__":
    sys.exit(main())

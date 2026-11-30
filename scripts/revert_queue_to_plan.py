"""Revert .queue → .plan and .queue-root → .plan-root across all slots, clones, and repos.

The .plan → .queue rename was incomplete and caused dual-name confusion.
All internal code uses "plan" terminology. This script aligns the on-disk
filenames back to .plan.

Rules:
- .queue with no .plan sibling → rename to .plan
- .queue with .plan sibling (both exist) → keep .plan, rename .queue to .queue.bak
- .queue-root → rename to .plan-root

Dry run by default. Pass --apply to execute.

Refs #644
"""

import re
import subprocess
import sys
from pathlib import Path

DRY_RUN = "--apply" not in sys.argv

PRUNE_DIRS = [".git", "node_modules", "__pycache__", "target", ".m2", ".gradle"]


def find_files(roots, name):
    results = []
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        prune_args = []
        for d in PRUNE_DIRS:
            prune_args.extend(["-name", d, "-o"])
        cmd = ["find", str(root), "("] + prune_args[:-1] + [")", "-prune", "-o",
               "-name", name, "-type", "f", "-print"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        for line in r.stdout.strip().splitlines():
            if line:
                results.append(Path(line))
    return sorted(results)


def _is_notes_worktree(path):
    """True if path is inside a .notes/ git worktree on an orphan branch."""
    d = path if path.is_dir() else path.parent
    while d.name == ".notes" or (d / ".notes").is_dir():
        if d.name == ".notes":
            return d.is_dir() and (d / ".git").exists()
        break
    return False


def _git_mv_in_notes(queue_path, plan_path):
    """Rename .queue → .plan on the notes branch with a commit."""
    notes_dir = queue_path.parent
    r = subprocess.run(
        ["git", "-C", str(notes_dir), "mv", ".queue", ".plan"],
        capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        queue_path.rename(plan_path)
        return
    subprocess.run(
        ["git", "-C", str(notes_dir), "commit", "-m",
         "chore: rename .queue → .plan (revert incomplete rename)"],
        capture_output=True, text=True, timeout=10)


def migrate_queue_files(roots):
    queue_files = find_files(roots, ".queue")
    actions = []
    renamed_dirs = set()

    for qf in queue_files:
        if not qf.exists():
            continue
        plan_path = qf.parent / ".plan"
        in_notes = _is_notes_worktree(qf)
        if plan_path.exists():
            action = "ARCHIVE .queue → .queue.bak (keeping existing .plan)"
            if not DRY_RUN:
                if in_notes:
                    subprocess.run(
                        ["git", "-C", str(qf.parent), "rm", "--force", ".queue"],
                        capture_output=True, text=True, timeout=10)
                    subprocess.run(
                        ["git", "-C", str(qf.parent), "commit", "-m",
                         "chore: remove .queue (superseded by .plan)"],
                        capture_output=True, text=True, timeout=10)
                else:
                    qf.rename(qf.parent / ".queue.bak")
        else:
            suffix = " (git rename + commit)" if in_notes else ""
            action = f"RENAME .queue → .plan{suffix}"
            renamed_dirs.add(qf.parent)
            if not DRY_RUN:
                if in_notes:
                    _git_mv_in_notes(qf, plan_path)
                else:
                    qf.rename(plan_path)
        actions.append((qf, action))

    return actions, renamed_dirs


def migrate_queue_root_markers(roots):
    markers = find_files(roots, ".queue-root")
    actions = []

    for m in markers:
        plan_root = m.parent / ".plan-root"
        if plan_root.exists():
            action = "SKIP .queue-root (.plan-root already exists)"
        else:
            action = "RENAME .queue-root → .plan-root"
            if not DRY_RUN:
                m.rename(plan_root)
        actions.append((m, action))

    return actions


def cleanup_plan_bak(roots, renamed_dirs):
    """Remove .plan.bak files left by earlier migration attempts.

    renamed_dirs: set of directories where .queue was just renamed to .plan.
    In those dirs the .plan.bak is the OLD content from the forward migration
    and is stale — the .queue (now .plan) had the latest content.
    """
    bak_files = find_files(roots, ".plan.bak")
    actions = []

    for bak in bak_files:
        if not bak.exists():
            continue
        plan_path = bak.parent / ".plan"
        if plan_path.exists() or bak.parent in renamed_dirs:
            action = "DELETE .plan.bak (stale — .plan has current content)"
            if not DRY_RUN:
                bak.unlink()
        else:
            action = "RENAME .plan.bak → .plan (restoring from backup)"
            if not DRY_RUN:
                bak.rename(plan_path)
        actions.append((bak, action))

    return actions


_STATE_FIELDS = re.compile(
    r'^(branch|status|state|covers|issue-repo|project-sha|date|design-repo|'
    r'design-section-hashes|flyway-next-v):')


def validate_plan_headers(roots):
    """Ensure every .plan file has ## Queue and ## State headers."""
    plan_files = find_files(roots, ".plan")
    actions = []

    for pf in plan_files:
        if not pf.exists():
            continue
        try:
            content = pf.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        lines = content.splitlines()
        if not lines:
            continue

        has_heading = any(l.strip().startswith("# ") for l in lines)
        has_queue_hdr = any(l.strip() == "## Queue" for l in lines)
        has_state_hdr = any(l.strip() == "## State" for l in lines)
        has_items = any(l.strip().startswith("- [") for l in lines)
        has_state_fields = any(_STATE_FIELDS.match(l.strip()) for l in lines)

        if not has_items and not has_state_fields:
            continue

        fixes = []
        new_lines = list(lines)

        if not has_heading and has_items:
            new_lines.insert(0, "# Work Plan\n")
            fixes.append("ADD # Work Plan heading")

        if not has_queue_hdr and has_items:
            first_item = next(i for i, l in enumerate(new_lines) if l.strip().startswith("- ["))
            if first_item == 0 or new_lines[first_item - 1].strip() != "## Queue":
                new_lines.insert(first_item, "## Queue")
                if first_item > 0 and new_lines[first_item - 1].strip():
                    new_lines.insert(first_item, "")
                fixes.append("ADD ## Queue header")

        joined = "\n".join(new_lines)
        new_lines = joined.splitlines()

        if not has_state_hdr and has_state_fields:
            first_state = next((i for i, l in enumerate(new_lines) if _STATE_FIELDS.match(l.strip())), None)
            if first_state is not None:
                prev = new_lines[first_state - 1].strip() if first_state > 0 else ""
                if prev != "## State":
                    new_lines.insert(first_state, "## State")
                    if first_state > 0 and new_lines[first_state - 1].strip():
                        new_lines.insert(first_state, "")
                    fixes.append("ADD ## State header")

        if not fixes:
            continue

        new_content = "\n".join(new_lines)
        if not new_content.endswith("\n"):
            new_content += "\n"

        if not DRY_RUN:
            in_notes = _is_notes_worktree(pf)
            pf.write_text(new_content)
            if in_notes:
                subprocess.run(["git", "-C", str(pf.parent), "add", ".plan"],
                               capture_output=True, text=True, timeout=10)
                subprocess.run(["git", "-C", str(pf.parent), "commit", "-m",
                                "chore: add missing section headers to .plan"],
                               capture_output=True, text=True, timeout=10)

        actions.append((pf, fixes))

    return actions


def _build_roots():
    """Build a targeted list of roots from known locations with queues."""
    home = Path.home()
    roots = []
    for d in ["casehub/slots", "casehub/clone",
              "hortora/clone", "hortora/slots",
              "public", "agents", "overunity"]:
        p = home / "claude" / d
        if p.exists():
            roots.append(p)
    for d in (home / "claude/casehub").iterdir():
        if d.is_dir() and d.name not in ("slots", "clone", "worktrees"):
            notes = d / ".notes"
            if notes.is_dir():
                roots.append(notes)
            if (d / ".queue").exists() or (d / ".plan").exists():
                roots.append(d)
    for d in (home / "claude/hortora").iterdir():
        if d.is_dir() and d.name not in ("slots", "clone"):
            notes = d / ".notes"
            if notes.is_dir():
                roots.append(notes)
            if (d / ".queue").exists() or (d / ".plan").exists():
                roots.append(d)
    casehub_all = home / "claude/casehub/casehub-all"
    if casehub_all.is_dir():
        for sub in casehub_all.iterdir():
            if sub.is_dir() and (sub / ".plan").exists() or (sub / ".queue").exists():
                roots.append(sub)
    return roots


def main():
    home = Path.home()
    roots = _build_roots()

    mode = "DRY RUN" if DRY_RUN else "APPLYING"
    print(f"\n=== {mode} ===\n")

    print("--- .queue → .plan ---")
    queue_actions, renamed_dirs = migrate_queue_files(roots)
    rename_count = sum(1 for _, a in queue_actions if "RENAME" in a)
    archive_count = sum(1 for _, a in queue_actions if "ARCHIVE" in a)
    for path, action in queue_actions:
        rel = path.relative_to(home)
        print(f"  {rel}")
        print(f"    → {action}")
    print(f"\n  Total: {len(queue_actions)} files ({rename_count} rename, {archive_count} archive)\n")

    print("--- .queue-root → .plan-root ---")
    marker_actions = migrate_queue_root_markers(roots)
    for path, action in marker_actions:
        rel = path.relative_to(home)
        print(f"  {rel}")
        print(f"    → {action}")
    print(f"\n  Total: {len(marker_actions)} markers\n")

    print("--- .plan.bak cleanup ---")
    bak_actions = cleanup_plan_bak(roots, renamed_dirs)
    if bak_actions:
        for path, action in bak_actions:
            rel = path.relative_to(home)
            print(f"  {rel}")
            print(f"    → {action}")
        print(f"\n  Total: {len(bak_actions)} files\n")
    else:
        print("  None found.\n")

    print("--- .plan header validation ---")
    header_actions = validate_plan_headers(roots)
    if header_actions:
        for path, fixes in header_actions:
            rel = path.relative_to(home)
            notes_tag = " (notes worktree)" if _is_notes_worktree(path) else ""
            print(f"  {rel}{notes_tag}")
            for f in fixes:
                print(f"    → {f}")
        print(f"\n  Total: {len(header_actions)} files\n")
    else:
        print("  All .plan files have valid headers.\n")

    total = len(queue_actions) + len(marker_actions) + len(bak_actions) + len(header_actions)
    print(f"=== Grand total: {total} actions ===")
    if DRY_RUN:
        print("Re-run with --apply to execute.\n")


if __name__ == "__main__":
    main()

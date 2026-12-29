#!/usr/bin/env python3
"""Retroactively purge regenerable build outputs from archived slots.

    purge_archived_build_outputs.py <family_root>              # dry run
    purge_archived_build_outputs.py <family_root> --apply      # delete

Walks every slot in the attic and removes directories listed in
_REGENERABLE_DIRS (node_modules, target, build, dist, .m2, .gradle, etc.).

Dry run by default — reports what would be removed without deleting.
Only --apply actually deletes.

Maven target/ with tracked files is left in place.
Symlinks are unlinked, never followed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_here = Path(__file__).resolve().parent
sys.path.insert(0, str(_here.parent / "work-slot"))
sys.path.insert(0, str(_here.parent / "project"))

from slot_core import _REGENERABLE_DIRS  # noqa: E402


def _tree_size(path: Path) -> int:
    total = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
            for f in filenames:
                try:
                    total += os.path.getsize(os.path.join(dirpath, f))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _has_tracked_files(repo: Path, subdir: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--", subdir],
        capture_output=True, text=True,
    )
    return result.returncode == 0 and result.stdout.strip() != ""


def purge_attic(family_root: Path, apply: bool = False) -> tuple[int, int]:
    """Walk all attic entries and remove regenerable directories.

    Returns (entries_removed, bytes_freed).
    """
    removed = 0
    freed = 0
    found: list[tuple[Path, int]] = []

    for slot_dir_name in ("slots", "worktrees"):
        attic = family_root / slot_dir_name / "attic"
        if not attic.is_dir():
            continue
        for slot_entry in sorted(attic.iterdir()):
            if not slot_entry.is_dir():
                continue
            for root, dirs, _files in os.walk(slot_entry, topdown=True, followlinks=False):
                root_path = Path(root)
                for name in list(dirs):
                    path = root_path / name
                    if name == ".git":
                        dirs.remove(name)
                        continue
                    if name not in _REGENERABLE_DIRS:
                        continue
                    dirs.remove(name)
                    if name == "target" and (root_path / "pom.xml").is_file():
                        if not path.is_symlink() and _has_tracked_files(root_path, "target"):
                            print(f"SKIP={path} reason=tracked_files")
                            continue
                    size = _tree_size(path) if not path.is_symlink() else 0
                    found.append((path, size))

    if not found:
        print("TOTAL=0 entries=0 nothing to purge")
        return 0, 0

    for path, size in found:
        mb = size / (1024 * 1024)
        if apply:
            try:
                if path.is_symlink():
                    path.unlink()
                else:
                    shutil.rmtree(path)
                removed += 1
                freed += size
                print(f"PURGED={path} freed_mb={mb:.1f}")
            except OSError as e:
                print(f"WARN=purge_failed path={path} detail={e}")
        else:
            print(f"DRY_RUN=WOULD_REMOVE {path} size_mb={mb:.1f}")

    total_mb = sum(s for _, s in found) / (1024 * 1024)
    if apply:
        print(f"TOTAL={removed} freed_mb={freed / (1024 * 1024):.1f}")
    else:
        print(f"DRY_RUN=TOTAL entries={len(found)} total_mb={total_mb:.1f}")
        print("pass --apply to delete")

    return removed, freed


def main():
    if len(sys.argv) < 2:
        print(f"usage: {sys.argv[0]} <family_root> [--apply]", file=sys.stderr)
        sys.exit(1)

    family_root = Path(sys.argv[1])
    if not family_root.is_dir():
        print(f"ERROR=not_a_directory path={family_root}", file=sys.stderr)
        sys.exit(1)

    apply = "--apply" in sys.argv
    purge_attic(family_root, apply=apply)


if __name__ == "__main__":
    main()

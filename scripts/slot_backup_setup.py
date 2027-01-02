#!/usr/bin/env python3
"""Take existing slots off the old backup hook and off their GitHub remotes (#515, #729).

    slot_backup_setup.py hooks <family-root> [--apply]
        Removes the post-commit backup hook from every slot and permanent clone,
        archived slots included, and the failure marker it left. Branches are
        pulled into the area store instead (project/area_backup.py). Only the two
        hooks soredium itself installed are removed; any other is left alone.
        Refuses until the area store's timer has run, so that no clone is ever
        without both.

    slot_backup_setup.py detach <family-root> [--apply]
        Every slot clone under <family-root>/slots/<N>/ loses its GitHub remotes,
        so the only place its work can go is its canonical repo. Before a remote
        is removed, every branch of the clone is copied into the area store; if
        any copy fails the clone is left exactly as it is. A clone whose `origin`
        is a local path to its canonical repo and that has no `local` remote gets
        `origin` renamed to `local`. Remotes that are local paths or non-GitHub
        URLs are kept. A clone that cannot name a canonical repo is left alone
        and reported.

Without --apply nothing is changed: each line says what would be done.
Output is one KEY=value line per repo and a SUMMARY line.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

_root = Path(__file__).resolve().parent.parent
for _sub in ("project", "work-slot"):
    if str(_root / _sub) not in sys.path:
        sys.path.insert(0, str(_root / _sub))

import area_backup  # noqa: E402
import canonical_sync  # noqa: E402

PUSH_HOOK = "#!/bin/sh\ngit push -u origin HEAD 2>/dev/null || true\n"
BACKUP_HOOK = re.compile(
    r"#!/bin/sh\n# soredium slot backup hook: [^\n]*\n"
    r"python3 '[^'\n]*canonical_sync\.py' backup [^\n]*\n?")
FAILURE_MARKER = "soredium-backup-failed"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def hook_state(clone: Path) -> str:
    hook = clone / ".git" / "hooks" / "post-commit"
    if not hook.exists():
        return "missing"
    text = hook.read_text()
    return "ours" if text == PUSH_HOOK or BACKUP_HOOK.fullmatch(text) else "custom"


def slot_clones(family_root: Path) -> list[Path]:
    slots = family_root / "slots"
    if not slots.is_dir():
        return []
    return [clone
            for slot in sorted(slots.iterdir(), key=lambda p: p.name)
            if slot.is_dir() and slot.name.isdigit()
            for clone in sorted(slot.iterdir())
            if (clone / ".git").is_dir()]


def hooked_repos(family_root: Path) -> list[Path]:
    """Every repo of every slot, archived slot and permanent clone."""
    found = []
    for areas in ("slots", "slots/attic", "clone"):
        directory = family_root / areas
        for area in sorted(directory.iterdir()) if directory.is_dir() else []:
            if area.is_dir() and not area.is_symlink() and area.name != "attic":
                found += [repo for repo in [area, *sorted(area.iterdir())]
                          if not repo.is_symlink() and (repo / ".git").is_dir()]
    return found


def cmd_hooks(family_root: Path, apply: bool) -> int:
    if apply and not (area_backup.is_current() and area_backup.timer_is_loaded()):
        print("ERROR=backup_timer_not_running")
        print("ERROR_DETAIL=the hooks are the only backup until the timer runs: "
              "area_backup.py timer install")
        return 1
    counts: dict[str, int] = {}
    # A run that finished can still have failed for some repos. Ask about each one.
    uncopied = {problem.source: problem for problem in
                (area_backup.collect(area_backup.all_sources()) if apply else [])}
    for clone in hooked_repos(family_root):
        state = hook_state(clone)
        if state == "missing":
            action = "NO_HOOK"
        elif state == "custom":
            action = "CUSTOM_LEFT"
        else:
            action = "REMOVED" if apply else "REMOVE"
        problem = uncopied.get(area_backup._name_of(clone))
        if problem and action == "REMOVED":
            action = "KEPT_NO_BACKUP"
            print(f"BACKUP_MISSING={problem}")
        elif apply and state != "custom":
            (clone / ".git" / "hooks" / "post-commit").unlink(missing_ok=True)
            (clone / ".git" / FAILURE_MARKER).unlink(missing_ok=True)
        print(f"{action}={clone.relative_to(family_root)}")
        counts[action] = counts.get(action, 0) + 1
    print("SUMMARY=" + (", ".join(f"{k}:{v}" for k, v in sorted(counts.items())) or "no repos"))
    return 0


def _is_hosted(url: str) -> bool:
    """A remote on a hosting service, as opposed to a path on this machine or a
    private transport. Only hosted remotes are removed from a slot clone."""
    return bool(re.match(r"^(https?://|git@|ssh://|git://)", url))


def _local_branches(clone: Path) -> list[str]:
    return [b for b in _git(clone, "for-each-ref", "--format=%(refname:short)",
                            "refs/heads").splitlines() if b]


def cmd_detach(family_root: Path, apply: bool) -> int:
    counts: dict[str, int] = {}

    def tally(action: str, line: str) -> None:
        print(line)
        counts[action] = counts.get(action, 0) + 1

    for clone in slot_clones(family_root):
        label = f"{clone.parent.name}/{clone.name}"
        remotes = {name: _git(clone, "remote", "get-url", name)
                   for name in _git(clone, "remote").split()}

        rename = False
        if "local" not in remotes:
            origin = remotes.get("origin", "")
            if origin and not _is_hosted(origin) and Path(origin).is_dir() \
                    and (Path(origin) / ".git").exists():
                rename = True
            else:
                tally("NO_CANONICAL", f"NO_CANONICAL={label} remotes={','.join(remotes) or 'none'}")
                continue

        hosted = sorted(name for name, url in remotes.items()
                        if name != "local" and _is_hosted(url) and not (rename and name == "origin"))
        if not hosted and not rename:
            tally("OK", f"OK={label}")
            continue

        plan = ([f"rename origin->local"] if rename else []) + [f"remove {name}" for name in hosted]
        if not apply:
            tally("DETACH", f"DETACH={label} {'; '.join(plan)} branches={len(_local_branches(clone))}")
            continue

        if rename:
            subprocess.run(["git", "-C", str(clone), "remote", "rename", "origin", "local"],
                           capture_output=True)
        failed = area_backup.collect(
            [s for s in area_backup.area_sources(clone.parent) if s.repo == clone])
        if failed:
            # Nothing is removed from a clone whose work is not safely copied.
            if rename:
                subprocess.run(["git", "-C", str(clone), "remote", "rename", "local", "origin"],
                               capture_output=True)
            tally("BACKUP_FAILED", f"BACKUP_FAILED={label} {failed[0]}")
            continue
        for name in hosted:
            subprocess.run(["git", "-C", str(clone), "remote", "remove", name], capture_output=True)
        base = canonical_sync.locate(clone).base
        subprocess.run(["git", "-C", str(clone), "fetch", "-q", "local"], capture_output=True)
        if _git(clone, "rev-parse", "--verify", "-q", f"refs/heads/{base}"):
            subprocess.run(["git", "-C", str(clone), "branch", f"--set-upstream-to=local/{base}", base],
                           capture_output=True)
        tally("DETACHED", f"DETACHED={label} {'; '.join(plan)}")
    print("SUMMARY=" + (", ".join(f"{k}:{v}" for k, v in sorted(counts.items())) or "no slot clones"))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    apply = "--apply" in args
    args = [a for a in args if a != "--apply"]
    if len(args) != 2 or args[0] not in ("hooks", "detach") or not Path(args[1]).is_dir():
        print("usage: slot_backup_setup.py <hooks|detach> <family-root> [--apply]",
              file=sys.stderr)
        return 2
    print("MODE=" + ("apply" if apply else "dry-run"))
    if args[0] == "hooks":
        return cmd_hooks(Path(args[1]), apply)
    return cmd_detach(Path(args[1]), apply)


if __name__ == "__main__":
    sys.exit(main())

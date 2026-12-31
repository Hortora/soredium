#!/usr/bin/env python3
"""Where an area of work keeps its queue (Hortora/soredium#577).

A queue is local to one area of work: a numbered slot, a permanent clone, or
a canonical workspace. It is never synced between areas.

A slot or clone that carries the marker file `.plan-root` uses the queue at
its root and nothing else; the `.plan` its workspace clones inherited from
their repos is ignored there and never removed. A slot without the marker
behaves as it always has: `home()` returns None and the caller's own search
applies. Existing slots are switched one at a time with `adopt`.

Usage:
    queue_home.py show <slot-or-clone-dir>
    queue_home.py adopt <slot-or-clone-dir> [from=<dir-holding-the-queue>] [--apply]
    queue_home.py merge <slot, clone or workspace dir> [drop=<ref,ref>] [--apply]

`merge` leaves an area with one plan at its fixed place (#721): items that only
another plan of the area lists are added to the plan in use, whose own state
wins, and every original file is kept under a dated name. Dry run unless --apply.
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from queue_io import (ROOT_QUEUE_MARKER, area_root, queue_dir, read_queue,  # noqa: E402,F401
                      root_queue_area)
from git_util import git  # noqa: E402
from queue_path import ACTIVE_SLUG_FILE, _has_notes_store, _workspace_of, other_plans  # noqa: E402

MARKER = ROOT_QUEUE_MARKER


class AdoptError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code, self.detail = code, detail


def uses_root(area: Path | str) -> bool:
    return (Path(area) / MARKER).is_file()


def home(path: Path | str) -> Optional[Path]:
    """The area root when `path` is in a slot or clone marked as using its root
    queue; None everywhere else. `queue_io.queue_dir` is what the tools call."""
    return root_queue_area(Path(path))


def mark(area: Path | str, adopted_from: str = "") -> None:
    """Record that this area uses the queue at its root. For new slots and clones."""
    lines = [f"since: {date.today().isoformat()}"]
    if adopted_from:
        lines.append(f"adopted-from: {adopted_from}")
    _write_atomically(Path(area) / MARKER, "\n".join(lines) + "\n")


@dataclass
class Candidate:
    directory: Path
    name: str            # ".plan" or ".queue" (fallback)
    items: int = 0
    open_items: int = 0
    active: str = ""
    branch: str = ""
    status: str = ""
    readable: bool = True

    @property
    def path(self) -> Path:
        return self.directory / self.name


def _candidate(directory: Path) -> Optional[Candidate]:
    name = next((n for n in (".plan", ".queue") if (directory / n).is_file()), None)
    if name is None:
        return None
    try:
        queue = read_queue(directory, exact=True)
    except Exception:
        queue = None
    # read_queue migrates .queue → .plan; reflect the actual file name
    actual = ".plan" if (directory / ".plan").is_file() else name
    found = Candidate(directory=directory, name=actual)
    if queue is None:
        found.readable = False
        return found
    from plan_manager import flatten_leaves
    leaves = flatten_leaves(queue)
    active = next((l for l in leaves if l.active), None)
    found.items = len(leaves)
    found.open_items = sum(1 for l in leaves if not l.completed)
    found.active = str(active.ref) if active else ""
    found.branch = queue.state.get("branch", "")
    found.status = queue.state.get("status", "")
    return found


def candidates(area: Path | str) -> list[Candidate]:
    """Every queue file in the area: the root's, then each workspace clone's."""
    area = Path(area).resolve()
    found = []
    for directory in [area] + sorted(d for d in area.iterdir()
                                     if d.is_dir() and (d / ".workspace").exists()):
        candidate = _candidate(directory)
        if candidate is not None:
            found.append(candidate)
    return found


def _write_atomically(target: Path, content: str) -> None:
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(content)
    os.replace(tmp, target)


def _backup_name(area: Path) -> Path:
    stem = f".plan.before-adopt-{date.today().isoformat()}"
    target, n = area / stem, 1
    while target.exists():
        n += 1
        target = area / f"{stem}.{n}"
    return target


def _queue_text(candidate: Candidate) -> str:
    """The candidate as sanitized .plan text for a new area.

    State is reset: branch cleared, status set to idle, all items deactivated.
    The new area has no branches yet, so inherited state would be misleading.
    """
    _slot_dir = str(Path(__file__).resolve().parent.parent / "work-slot")
    if _slot_dir not in sys.path:
        sys.path.insert(0, _slot_dir)
    from plan_manager import parse_plan, rewrite_plan

    plan_file = candidate.directory / ".plan"
    if not plan_file.exists():
        plan_file = candidate.directory / ".queue"
    tree = parse_plan(plan_file)

    tree.state["branch"] = ""
    tree.state["status"] = "idle"
    for item in tree.queue:
        item.active = False
        if item.children:
            for child in item.children:
                child.active = False

    import tempfile
    with tempfile.TemporaryDirectory() as scratch:
        tmp_plan = Path(scratch) / ".plan"
        rewrite_plan(tmp_plan, tree)
        return tmp_plan.read_text()


def validate_queue(directory: Path | str) -> bool:
    """True if the queue file in directory is structurally valid (no conflict markers)."""
    directory = Path(directory)
    for name in (".plan", ".queue"):
        path = directory / name
        if path.is_file():
            content = path.read_text()
            if any(content.startswith(m) or f"\n{m}" in content
                   for m in ("<<<<<<< ", "======= ", "=======\n", ">>>>>>> ")):
                return False
            return True
    return True


def adopt(area: Path | str, source: Optional[Path | str] = None, apply: bool = False) -> dict:
    """Make one of the area's queues the queue at its root. Dry run unless `apply`.

    Nothing is removed: the previous root queue is kept under a dated name and
    every workspace clone keeps its own file. The marker is written last, so
    an adopt that fails part-way leaves the area behaving as before.
    """
    area = Path(area).resolve()
    if not (area / ".slot").is_file():
        raise AdoptError("not_an_area", f"{area} has no .slot file: not a slot or clone")
    if uses_root(area):
        raise AdoptError("already_adopted", f"{area.name} already uses the queue at its root")
    found = candidates(area)
    if source is not None:
        source = Path(source).resolve()
        chosen = next((c for c in found if c.directory == source), None)
        if chosen is None:
            raise AdoptError("no_queue_there", f"{source} holds no queue file in {area.name}")
    elif len(found) == 1:
        chosen = found[0]
    elif not found:
        chosen = None            # nothing to adopt: the area starts with an empty root queue
    else:
        raise AdoptError(
            "choose_one", f"{area.name} has {len(found)} queues; name the one to keep with "
                          f"from=<directory>")
    if chosen is not None and not chosen.readable:
        raise AdoptError("unreadable", f"{chosen.path} could not be read as a queue")

    plan = {
        "area": str(area),
        "chosen": str(chosen.path) if chosen else "",
        "backup": "",
        "applied": False,
    }
    root_plan = area / ".plan"
    replaces_root = chosen is not None and chosen.directory != area
    if replaces_root and root_plan.exists():
        plan["backup"] = str(_backup_name(area))
    if not apply:
        return plan

    if replaces_root or (chosen is not None and chosen.name == ".queue"):
        text = _queue_text(chosen)
        if plan["backup"]:
            _write_atomically(Path(plan["backup"]), root_plan.read_text())
        _write_atomically(root_plan, text)
        if read_queue(area, exact=True) is None:
            raise AdoptError("unreadable", f"{root_plan} did not read back as a queue; "
                                           f"the marker was not written")
    mark(area, adopted_from=str(chosen.path) if chosen else "")
    plan["applied"] = True
    return plan


_PLACEHOLDER_TITLE = re.compile(r"^(issue )?#?\d+$", re.I)


def _all_items(items):
    for item in items:
        yield item
        yield from _all_items(item.children)


def merge(path: Path | str, drop: tuple[str, ...] = (), apply: bool = False) -> dict:
    """Bring every plan of an area together in one file at the fixed place.

    The plan in use keeps its order, state and item states. From each other plan
    come the items and deferred entries it does not have, and real titles or
    scales where it only has placeholders. Originals are kept in the notes store
    (beside the plan without one) before anything is replaced.
    """
    _slot_dir = str(Path(__file__).resolve().parent.parent / "work-slot")
    if _slot_dir not in sys.path:
        sys.path.insert(0, _slot_dir)
    from plan_manager import build_plan_content, parse_plan

    workspace = _workspace_of(Path(path).absolute())
    owner = root_queue_area(workspace) or workspace
    home = queue_dir(workspace) / ".plan"
    others = other_plans(workspace)
    notes = owner / ".notes" if _has_notes_store(owner) else None
    fixed = (notes or owner) / ".plan"
    report = {"home": str(home), "fixed": str(fixed), "others": [str(p) for p in others],
              "added": [], "dropped": [], "differs": [], "backups": [], "tracked": [],
              "nothing": not others and (home == fixed or not home.is_file()),
              "applied": False}
    if report["nothing"]:
        return report

    sources = ([home] if home.is_file() else []) + others
    for plan in sources:
        if not validate_queue(plan.parent):
            raise AdoptError("unreadable", f"{plan} has conflict markers; resolve them first")
    trees = [parse_plan(plan) for plan in sources]
    result = trees[0]
    known = {str(i.ref): i for i in _all_items(result.queue)}
    unwanted = {ref.strip().lower() for ref in drop if ref.strip()}

    def take(items):
        """The items not known yet, with their place under an epic kept."""
        for item in items:
            ref = str(item.ref)
            have = known.get(ref)
            if have is not None:
                if _PLACEHOLDER_TITLE.match(have.title.strip()):
                    have.title = item.title
                if not have.scale and item.scale:
                    have.scale, have.complexity = item.scale, item.complexity
                if have.completed != item.completed:
                    report["differs"].append(
                        f"{ref} kept={'done' if have.completed else 'open'}")
                yield from take(item.children)
                continue
            if ref in unwanted:
                report["dropped"].append(ref)
                continue
            item.children = list(take(item.children))
            item.active, item.phase = False, ""
            known[ref] = item
            report["added"].append(ref)
            yield item

    entries = {d.title for d in result.deferred}
    for tree in trees[1:]:
        result.queue.extend(take(tree.queue))
        for entry in tree.deferred:
            if entry.title not in entries:
                entries.add(entry.title)
                result.deferred.append(entry)
        result.deferred_raw.extend(l for l in tree.deferred_raw if l not in result.deferred_raw)
    if result.state.get("status") in ("drained", "idle") and any(
            not known[ref].completed for ref in report["added"]):
        result.state["status"] = "active"
    if not apply:
        return report

    from notes_store import NotesStore
    store = NotesStore(owner) if notes else None
    text = build_plan_content(re.sub(r"^(?:Work Plan\s*—\s*)+", "", result.heading).strip(),
                              result.queue, result.started, last_wrap=result.last_wrap,
                              deferred=result.deferred, state=result.state or {"status": "active"},
                              deferred_raw=result.deferred_raw,
                              extra_sections=result.extra_sections)

    def keep(content: str) -> None:
        stem = f".plan.before-merge-{date.today().isoformat()}"
        name, n = stem, 1
        while (fixed.parent / name).exists():
            n += 1
            name = f"{stem}.{n}"
        if store:
            store.write(name, content, "keep a plan as it was before merging")
        else:
            _write_atomically(fixed.parent / name, content)
        report["backups"].append(str(fixed.parent / name))

    for plan in sources:
        keep(plan.read_text())
    if store:
        store.write(".plan", text, "one plan for this area")
    else:
        _write_atomically(fixed, text)
    inside = []
    for plan in sources:
        if plan == fixed:
            continue
        if notes and notes in plan.parents:
            inside.append(str(plan.relative_to(notes)))
            continue
        if git(plan.parent, "ls-files", "--error-unmatch", "--", plan.name).returncode == 0:
            report["tracked"].append(str(plan))
        plan.unlink()
    if store:
        store.remove([*inside, ACTIVE_SLUG_FILE], "retire the plans that were merged")
    report["applied"] = True
    return report


def _main_merge(argv: list[str]) -> int:
    path = Path(argv[0]).resolve()
    options = dict(a.split("=", 1) for a in argv[1:] if "=" in a)
    try:
        done = merge(path, drop=tuple(options.get("drop", "").lower().split(",")),
                     apply="--apply" in argv)
    except AdoptError as error:
        print(f"ERROR={error.code}")
        print(f"DETAIL={error.detail}")
        return 1
    print(f"PLAN_IN_USE={done['home']}")
    if done["nothing"]:
        print("NOTHING_TO_MERGE=yes")
        return 0
    print(f"RESULT={done['fixed']}")
    for key, label in (("others", "OTHER_PLAN"), ("added", "ADD"), ("dropped", "DROPPED"),
                       ("differs", "STATE_DIFFERS"), ("backups", "KEPT"),
                       ("tracked", "TRACKED_FILE_REMOVED")):
        for value in done[key]:
            print(f"{label}={value}")
    print(f"APPLIED={'yes' if done['applied'] else 'no (dry run; add --apply)'}")
    return 0


def _describe(candidate: Candidate, area: Path) -> str:
    where = "(root)" if candidate.directory == area else candidate.directory.name
    if not candidate.readable:
        return f"{where}/{candidate.name}: unreadable"
    return (f"{where}/{candidate.name}: {candidate.items} items, {candidate.open_items} open, "
            f"active={candidate.active or 'none'} branch={candidate.branch or 'none'} "
            f"status={candidate.status or 'none'}")


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in ("show", "adopt", "merge"):
        print(__doc__.strip())
        return 2
    if argv[0] == "merge":
        return _main_merge(argv[1:])
    area = Path(argv[1]).resolve()
    if not (area / ".slot").is_file():
        print("ERROR=not_an_area")
        print(f"DETAIL={area} has no .slot file: not a slot or clone")
        return 1
    print(f"AREA={area}")
    print(f"USES_ROOT_QUEUE={'yes' if uses_root(area) else 'no'}")
    in_use = queue_dir(area) / ".plan"
    print(f"PLAN_IN_USE={in_use if in_use.is_file() else 'none'}")
    for plan in other_plans(area):
        print(f"OTHER_PLAN={plan}")
    for candidate in candidates(area):
        print("QUEUE=" + _describe(candidate, area))
    if argv[0] == "show":
        return 0
    options = dict(a.split("=", 1) for a in argv[2:] if "=" in a)
    try:
        plan = adopt(area, source=options.get("from"), apply="--apply" in argv)
    except AdoptError as error:
        print(f"ERROR={error.code}")
        print(f"DETAIL={error.detail}")
        return 1
    print(f"CHOSEN={plan['chosen'] or 'none: the root queue starts empty'}")
    if plan["backup"]:
        print(f"BACKUP={plan['backup']}")
    print(f"APPLIED={'yes' if plan['applied'] else 'no (dry run; add --apply)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

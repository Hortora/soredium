#!/usr/bin/env python3
"""One store that pulls every branch of every area of work (Hortora/soredium#729).

A slot, a clone and a canonical repo are areas. Their branches exist in one
place only until they land, and notes never land. This module fetches them into
one bare repo outside the family folders:

    refs/areas/<path of the repo>/<branch>/tip

Nothing in an area has to cooperate: no hook, no remote, no marker. The store
only ever gains: a fetch never prunes, reflogs never expire and gc never drops
an object, so a deleted branch keeps its ref and a rewritten one its old tips.

What is collected:
  slots and clones   every branch of every repo directly inside, and of the
                     area's own repo, which holds the notes store
  canonical repos    `notes`, and the branches the lifecycle cut there (those
                     with a base record). Not the rest: one old branch of one
                     repo is 7 GB

Git's exit code is not evidence. A fetch from a shallow clone exits 0 and copies
nothing. Whether a branch is backed up is decided by comparing tips, always.

Code is also copied to the fork its canonical repo already has, as
refs/backup/<area>/<branch>, and only when that fork belongs to the one owner
named with `send-to`. Until an owner is named nothing is sent. Notes and
workspaces are never sent anywhere. This is about backup copies only: publishing
a base branch is `canonical_sync.py publish` and is not affected.
The store is on the same disk as the work: it does not survive losing the disk.

Usage:
    area_backup.py run [offsite=no]        collect everything (what the timer runs)
    area_backup.py collect <dir>           collect one area, without the network
    area_backup.py status                  name every branch with no current copy
    area_backup.py offsite                 list what the next run would send to forks
    area_backup.py send-to <owner>         the only account whose forks get backup copies
    area_backup.py timer <install|show>    the 10-minute timer (macOS launchd)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from git_util import git  # noqa: E402

AREA_REF = "refs/areas"
OFFSITE_REF = "refs/offsite"            # tip of each branch last accepted by the fork
SEND_TO = "soredium.sendTo"            # in the store's config
LAST_RUN = "soredium-last-run.json"
INTERVAL_SECONDS = 600
STALE_AFTER = timedelta(minutes=30)
TIMER_LABEL = "io.hortora.area-backup"
_FETCH_TIMEOUT = 600
_PUSH_TIMEOUT = 120
_AREA_DIRS = ("slots", "worktrees", "clone")    # worktrees: where slots used to be
_WORKERS = 4                            # this runs beside people's work
_STORE_CONFIG = (
    ("core.logAllRefUpdates", "always"),    # refs outside refs/heads get no reflog otherwise
    ("gc.reflogExpire", "never"),
    ("gc.reflogExpireUnreachable", "never"),
    ("gc.pruneExpire", "never"),
    ("gc.autoDetach", "false"),
)


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class Source:
    repo: Path
    name: str           # path below the areas root, "casehub/slots/236/agency"
    area: str           # what the fork's refs are filed under, "236"
    canonical: bool     # a canonical repo: only some of its branches are collected


@dataclass(frozen=True)
class Problem:
    source: str
    branch: str         # "" when the whole repo is affected
    detail: str

    def __str__(self) -> str:
        where = f"{self.source} branch={self.branch}" if self.branch else self.source
        return f"{where} reason={self.detail}"


def areas_root() -> Path:
    return Path(os.environ.get("SOREDIUM_AREAS_ROOT") or Path.home() / "claude")


def store_path() -> Path:
    return Path(os.environ.get("SOREDIUM_AREA_STORE")
                or Path.home() / ".hortora" / "area-backup.git")


# --- names ---

def encode(component: str) -> str:
    """One path or branch name as one ref component git accepts.

    Two names never give the same result. "tip" is escaped as well, so that no
    ref can be a directory of another.
    """
    text = quote(component, safe="+=,").replace("~", "%7E")
    text = re.sub(r"^\.|\.(?=\.)|\.$|\.(?=lock$)", "%2E", text)
    return "%74ip" if text == "tip" else text


def ref_for(source: Source, branch: str) -> str:
    path = "/".join(encode(part) for part in source.name.split("/"))
    return f"{AREA_REF}/{path}/{encode(branch)}/tip"


def _name_of(repo: Path) -> str:
    repo = repo.resolve()
    try:
        return str(repo.relative_to(areas_root().resolve()))
    except ValueError:
        return "elsewhere" + str(repo)


# --- finding repos ---

def _own_repo(path: Path) -> bool:
    """A repo with its own git directory. A linked worktree, such as a notes
    store, shares the branches of the repo it belongs to and is found there."""
    return path.is_dir() and not path.is_symlink() and (path / ".git").is_dir()


def _children(path: Path) -> list[Path]:
    try:
        return sorted(child for child in path.iterdir()
                      if child.is_dir() and not child.is_symlink())
    except OSError:
        return []


def _is_area(path: Path) -> bool:
    """A slot or clone: by its `.slot` file, or by where it is when that is gone."""
    return (path / ".slot").exists() or (
        path.name != "attic" and path.parent.name in _AREA_DIRS
        and path.parent.parent.parent == areas_root().resolve())


def area_sources(area: Path) -> list[Source]:
    """Every repo of one slot or clone."""
    return [Source(repo, _name_of(repo), area.name, False)
            for repo in [area, *_children(area)] if _own_repo(repo)]


def _canonical_sources(repo: Path) -> list[Source]:
    found = [Source(repo, _name_of(repo), repo.name, True)]
    if _own_repo(repo / ".notes"):
        found.append(Source(repo / ".notes", _name_of(repo / ".notes"), repo.name, False))
    return found


def all_sources() -> list[Source]:
    """Every repo of every area under the areas root. The attic is not an area."""
    found: list[Source] = []
    for family in _children(areas_root()):
        if _own_repo(family):
            found += _canonical_sources(family)
        for child in _children(family):
            if _own_repo(child) and child.name != ".notes":
                found += _canonical_sources(child)
        for kind in _AREA_DIRS:
            for area in _children(family / kind):
                if area.name != "attic":
                    found += area_sources(area)
    return found


def sources_of(directory: Path | str) -> list[Source]:
    """The repos of the area `directory` is in."""
    start = Path(directory).resolve()
    for path in (start, *start.parents):
        if _is_area(path):
            return area_sources(path)
    common = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.returncode != 0:
        return []
    owner = Path(common.stdout.strip())
    return _canonical_sources(owner.parent) if owner.name == ".git" else []


def _refs(repo: Path, prefix: str, strip: int = 0) -> dict[str, str]:
    # Named outright: with a damaged git directory, git would walk up and answer
    # for the repo of the slot around it.
    git_dir = repo / ".git" if (repo / ".git").exists() else repo
    try:
        result = git(repo, f"--git-dir={git_dir}", "for-each-ref",
                     f"--format=%(objectname) %(refname:lstrip={strip})", prefix)
    except subprocess.TimeoutExpired as error:
        raise BackupError(f"git did not list its refs in {error.timeout:g} seconds") from error
    if result.returncode != 0:
        raise BackupError(" ".join(result.stderr.split()) or "its refs cannot be read")
    found = {name: sha for sha, _, name in
             (line.partition(" ") for line in result.stdout.splitlines())}
    # Git leaves a damaged ref out and exits 0. Without a tip it matches no copy,
    # so it is reported like any other branch that has none.
    for ref in re.findall(r"ignoring broken ref (refs/\S+)", result.stderr):
        found.setdefault("/".join(ref.split("/")[strip:]), "")
    return found


def branches(source: Source) -> dict[str, str]:
    """branch -> tip, for the branches of this repo that are collected."""
    heads = _refs(source.repo, "refs/heads", 2)
    if not source.canonical:
        return heads
    cut_here = _refs(source.repo, "refs/soredium/base", 3)
    return {name: sha for name, sha in heads.items() if name == "notes" or name in cut_here}


# --- the store ---

def ensure_store() -> Path:
    """The store, created with its settings in one step so it never exists without them."""
    store = store_path()
    if store.is_dir():
        return store
    store.parent.mkdir(parents=True, exist_ok=True)
    fresh = Path(tempfile.mkdtemp(prefix=f".{store.name}-", dir=store.parent))
    try:
        steps = [("init", "-q", "--bare")] + [("config", key, value) for key, value in _STORE_CONFIG]
        for step in steps:
            result = git(fresh, *step)
            if result.returncode != 0:
                raise BackupError(f"cannot create {store}: {result.stderr.strip()}")
        try:
            fresh.rename(store)
        except OSError:
            if not store.is_dir():      # otherwise another process created it first
                raise
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
    return store


def _stored(prefix: str = AREA_REF) -> dict[str, str]:
    return _refs(store_path(), prefix) if store_path().is_dir() else {}


def _fetch(store: Path, source: Source, names: Iterable[str]) -> str:
    """Fetch branches by name. Returns what git said; the caller compares tips."""
    specs = [f"+refs/heads/{name}:{ref_for(source, name)}" for name in names]
    try:
        result = git(store, "fetch", "-q", "--no-tags", "--no-write-fetch-head",
                     "--no-auto-maintenance", "--no-recurse-submodules",
                     str(source.repo), *specs, timeout=_FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"fetch took longer than {_FETCH_TIMEOUT} seconds"
    return " ".join(result.stderr.split())


def _behind(wanted: dict[str, str], source: Source, stored: dict[str, str]) -> list[str]:
    return [name for name, sha in wanted.items() if stored.get(ref_for(source, name)) != sha]


def _collect_one(store: Path, source: Source, stored: dict[str, str]) -> list[Problem]:
    try:
        wanted = branches(source)
        names = _behind(wanted, source, stored)
        if not names:
            return []
        said = _fetch(store, source, names)
        prefix = ref_for(source, "x").rsplit("/", 2)[0]
        held = _refs(store, prefix)
        # A branch may have moved since it was listed: either tip will do.
        now = branches(source)
        left = [n for n in _behind(wanted, source, held) if n in _behind(now, source, held)
                and n in now]
        if left and len(names) > 1:
            # One unreadable branch fails the whole fetch. Take the others singly.
            details = {name: _fetch(store, source, [name]) for name in left}
            held = _refs(store, prefix)
            left = _behind({n: now[n] for n in left}, source, held)
        else:
            details = {name: said for name in left}
    except BackupError as error:
        return [Problem(source.name, "", str(error))]
    shallow = (source.repo / ".git" / "shallow").exists()
    return [Problem(source.name, name,
                    "it is a shallow clone, and git copies nothing from one" if shallow
                    else details[name] or "git reported success but copied nothing")
            for name in left]


def collect(sources: list[Source]) -> list[Problem]:
    """Bring the store up to date with these repos. Returns what has no current copy."""
    store = ensure_store()
    stored = _stored()
    with ThreadPoolExecutor(_WORKERS) as pool:
        found = list(pool.map(lambda source: _collect_one(store, source, stored), sources))
    return [problem for problems in found for problem in problems]


def missing(sources: list[Source]) -> list[Problem]:
    """Compare only: every branch whose tip the store does not hold. Changes nothing."""
    stored = _stored()

    def check(source: Source) -> list[Problem]:
        try:
            wanted = branches(source)
        except BackupError as error:
            return [Problem(source.name, "", str(error))]
        return [Problem(source.name, name,
                        "the copy is out of date" if ref_for(source, name) in stored
                        else "there is no copy")
                for name in _behind(wanted, source, stored)]

    with ThreadPoolExecutor(_WORKERS) as pool:
        return [problem for problems in pool.map(check, sources) for problem in problems]


# --- the copy on the fork ---

@dataclass(frozen=True)
class Outgoing:
    source: Source
    url: str
    branch: str
    sha: str

    @property
    def target(self) -> str:
        return f"refs/backup/{self.source.area}/{self.branch}"

    @property
    def sent_ref(self) -> str:
        return OFFSITE_REF + ref_for(self.source, self.branch)[len(AREA_REF):]


def _owner(url: str) -> str:
    """The account a repo URL belongs to, lower case; "" when it names none."""
    match = re.search(r"[:/]([^/:]+)/[^/:]+/?$", url)
    return match.group(1).lower() if match else ""


def send_to(owner: str) -> None:
    result = git(ensure_store(), "config", SEND_TO, owner)
    if result.returncode != 0:
        raise BackupError(result.stderr.strip())


def allowed_owner() -> str:
    store = store_path()
    return git(store, "config", "--local", "--get", SEND_TO).stdout.strip().lower() \
        if store.is_dir() else ""


def _is_workspace(repo: Path) -> bool:
    return (repo / ".workspace").exists() or repo.name.startswith("wsp-")


def outgoing(sources: list[Source]) -> list[Outgoing]:
    """Collected code branches whose tip the fork was not sent yet.

    Only clones of a canonical repo that has a backup remote (its fork), and only
    when that remote belongs to the allowed owner: a remote's name says nothing
    about whose repo it is. Never a workspace, never `notes`, and not a branch canonical's base already contains.
    """
    import canonical_sync
    owner = allowed_owner()
    if not owner:
        return []
    stored, sent = _stored(), _stored(OFFSITE_REF)

    def waiting(source: Source) -> list[Outgoing]:
        if source.canonical or _is_workspace(source.repo) \
                or not git(source.repo, "remote", "get-url", "local").stdout.strip():
            return []
        try:
            items = [Outgoing(source, "", branch, stored.get(ref_for(source, branch), ""))
                     for branch in _refs(source.repo, "refs/heads", 2) if branch != "notes"]
            items = [i for i in items if i.sha and sent.get(i.sent_ref) != i.sha]
            canon = canonical_sync.locate(source.repo) if items else None
        except (canonical_sync.SyncError, BackupError, subprocess.TimeoutExpired):
            return []               # no canonical repo, so no fork to send to
        remote = canonical_sync.backup_remote(canon) if canon else ""
        if not remote:
            return []
        url = git(canon.repo, "remote", "get-url", "--push", remote).stdout.strip()
        if _owner(url) != owner:
            return []
        base = git(canon.repo, "rev-parse", f"refs/heads/{canon.base}").stdout.strip()
        landed = git(source.repo, "for-each-ref", "--format=%(refname:lstrip=2)",
                     f"--merged={base}", "refs/heads").stdout.splitlines()
        return [Outgoing(source, url, i.branch, i.sha) for i in items if i.branch not in landed]

    with ThreadPoolExecutor(_WORKERS) as pool:
        return [item for items in pool.map(waiting, sources) for item in items]


def send(items: list[Outgoing]) -> list[Problem]:
    """Push to each fork. Returns what it did not take."""
    store = store_path()
    by_url: dict[str, list[Outgoing]] = {}
    for item in items:
        by_url.setdefault(item.url, []).append(item)

    def push(url: str, batch: list[Outgoing]) -> list[Problem]:
        try:
            result = git(store, "push", "--porcelain", url,
                         *[f"+{i.sha}:{i.target}" for i in batch], timeout=_PUSH_TIMEOUT)
            answer, said = result.stdout.splitlines(), result.stderr
        except subprocess.TimeoutExpired:
            answer, said = [], f"the push took longer than {_PUSH_TIMEOUT} seconds"
        taken = {line.split("\t")[1].partition(":")[2] for line in answer
                 if line.count("\t") >= 2 and line[0] in " +*="}
        for item in batch:
            if item.target in taken:
                git(store, "update-ref", item.sent_ref, item.sha)
        left = [item for item in batch if item.target not in taken]
        if len(batch) > 1 and any(line.startswith("!") for line in answer):
            # The fork answered and refused. One branch can fail the whole push.
            return [problem for item in left for problem in push(url, [item])]
        return [Problem(item.source.name, item.branch,
                        f"not copied to the fork: {_plain(said) or 'refused'}") for item in left]

    with ThreadPoolExecutor(_WORKERS) as pool:
        return [problem for problems in pool.map(push, by_url, by_url.values()) for problem in problems]


def _plain(text: str) -> str:
    """Git's message on one line, without credentials from a URL."""
    return re.sub(r"(?<=://)[^/@\s]*@", "", " ".join(text.split()))[:300]


# --- the run the timer makes, and what `work` says about it ---

def _now() -> datetime:
    return datetime.now(timezone.utc)


def last_run() -> Optional[dict]:
    try:
        return json.loads((store_path() / LAST_RUN).read_text())
    except (OSError, ValueError):
        return None


def is_current() -> bool:
    """Whether the timer has finished a run recently enough to be relied on."""
    latest = last_run()
    return bool(latest) and _now() - datetime.fromisoformat(latest["finished"]) <= STALE_AFTER


def run(offsite: bool = True) -> list[Problem]:
    """Collect every area, copy code to the forks, and record how it went."""
    sources = all_sources()
    problems = collect(sources)
    if offsite:
        problems += send(outgoing(sources))
    store = store_path()
    try:
        git(store, "gc", "--auto", "-q", timeout=_FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        pass                        # housekeeping; the next run tries again
    before = (last_run() or {}).get("problems", [])
    record = {"finished": _now().isoformat(), "repos": len(sources),
              "problems": [[p.source, p.branch, p.detail] for p in problems]}
    handle, temporary = tempfile.mkstemp(dir=store)
    with os.fdopen(handle, "w") as out:
        json.dump(record, out)
    os.replace(temporary, store / LAST_RUN)
    if record["problems"] != before:        # every ten minutes would bury the worklog
        import worktrace
        worktrace.record("area-backup", problems=[str(p) for p in problems][:20],
                         outcome="failed" if problems else "recovered")
    return problems


def report(*directories: Path | str) -> list[str]:
    """What a `work` command says about backups; nothing when all is well.

    This area is collected now, so what is still missing is a real failure and
    not a commit younger than the timer. Other areas come from the last run.
    """
    own = list(dict.fromkeys(s for directory in directories for s in sources_of(directory)))
    problems = collect(own)
    names = {source.name for source in own}
    lines = []
    latest = last_run()
    if latest is None:
        lines.append("BACKUP_NOT_RUNNING=the backup timer has never run; "
                     "install it with area_backup.py timer install")
    else:
        problems += [p for p in (Problem(*entry) for entry in latest["problems"])
                     if p.source not in names or p.detail.startswith("not copied to the fork")]
        if not is_current():
            finished = datetime.fromisoformat(latest["finished"]).astimezone()
            lines.append("BACKUP_NOT_RUNNING=the backup timer last finished at "
                         f"{finished:%Y-%m-%d %H:%M}; it should run every "
                         f"{INTERVAL_SECONDS // 60} minutes")
    lines += [f"BACKUP_MISSING={problem}" for problem in problems[:5]]
    if len(problems) > 5:
        lines.append(f"BACKUP_MISSING_MORE={len(problems) - 5} more; see area_backup.py status")
    return lines


def notes_without_backup() -> list[Problem]:
    """Areas whose notes have no current copy. Compares; changes nothing."""
    return [problem for problem in missing(all_sources())
            if problem.branch == "notes" or problem.source.endswith("/.notes")]


# --- the timer ---

def _timer_file() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{TIMER_LABEL}.plist"


def timer_definition(script: Path) -> dict:
    log = str(Path.home() / ".hortora" / "logs" / "area-backup.log")
    environment = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"}
    for name in ("SOREDIUM_AREAS_ROOT", "SOREDIUM_AREA_STORE"):
        if os.environ.get(name):
            environment[name] = os.environ[name]
    return {"Label": TIMER_LABEL, "ProgramArguments": [sys.executable, str(script), "run"],
            "StartInterval": INTERVAL_SECONDS, "RunAtLoad": True, "ProcessType": "Background",
            "EnvironmentVariables": environment,
            "StandardOutPath": log, "StandardErrorPath": log}


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, timeout=30)


def timer_is_loaded() -> bool:
    return sys.platform == "darwin" \
        and _launchctl("print", f"gui/{os.getuid()}/{TIMER_LABEL}").returncode == 0


def timer(action: str) -> int:
    domain = f"gui/{os.getuid()}"
    script = Path.home() / ".claude" / "skills" / "project" / "area_backup.py"
    if sys.platform != "darwin":
        print("ERROR=no_launchd")
        print(f"ERROR_DETAIL=run this every {INTERVAL_SECONDS // 60} minutes with the "
              f"scheduler of this system: {sys.executable} {script} run")
        return 1
    if action == "install":
        if not script.is_file():
            print("ERROR=not_installed")
            print(f"ERROR_DETAIL={script} does not exist; run sync-local first")
            return 1
        import plistlib
        target = _timer_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        (Path.home() / ".hortora" / "logs").mkdir(parents=True, exist_ok=True)
        target.write_bytes(plistlib.dumps(timer_definition(script)))
        _launchctl("bootout", f"{domain}/{TIMER_LABEL}")     # fails when it was not loaded
        loaded = _launchctl("bootstrap", domain, str(target))
        if loaded.returncode != 0:
            print("ERROR=timer_not_loaded")
            print(f"ERROR_DETAIL={' '.join(loaded.stderr.split())}")
            return 1
    running = timer_is_loaded()
    latest = last_run()
    print(f"TIMER={'loaded' if running else 'not_loaded'}")
    print(f"LAST_RUN={latest['finished'] if latest else 'never'}")
    return 0 if running else 1


# --- command line ---

def _print(problems: list[Problem]) -> int:
    for problem in problems:
        print(f"BACKUP_MISSING={problem}")
    return 1 if problems else 0


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args in (["run"], ["run", "offsite=no"]):
            code = _print(run(offsite=len(args) == 1))
            latest = last_run() or {}
            print(f"COLLECTED={latest.get('repos', 0)} repos into {store_path()}")
            return code
        if len(args) == 2 and args[0] == "collect":
            sources = sources_of(args[1])
            if not sources:
                print(f"ERROR=no_area\nERROR_DETAIL={args[1]} is not in a git repo")
                return 1
            code = _print(collect(sources))
            print(f"COLLECTED={len(sources)} repos into {store_path()}")
            return code
        if args == ["status"]:
            code = _print(missing(all_sources()))
            latest = last_run()
            print(f"LAST_RUN={latest['finished'] if latest else 'never'}")
            return code
        if len(args) == 2 and args[0] == "send-to":
            send_to(args[1])
            print(f"SEND_TO={allowed_owner()}")
            return 0
        if args == ["offsite"]:
            print(f"SEND_TO={allowed_owner() or 'nobody'}")
            for item in outgoing(all_sources()):
                print(f"WOULD_SEND={item.source.name} branch={item.branch} "
                      f"to={_plain(item.url)} as={item.target}")
            return 0
        if len(args) == 2 and args[0] == "timer" and args[1] in ("install", "show"):
            return timer(args[1])
    except BackupError as error:
        print(f"ERROR=backup_failed\nERROR_DETAIL={error}")
        return 1
    print(__doc__.partition("Usage:")[2], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

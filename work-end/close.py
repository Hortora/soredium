"""Atomic close ceremony for work-end.

Single entry point: close(workspace) → CloseResult.
Reads .plan and git state; lands branches, stamps, advances queue.
Each step is idempotent — re-running after failure picks up from
committed state.

Landing goes through project/canonical_sync.py: every branch ends on the
canonical repo's base branch by fast-forward, on disk. Nothing is pushed here;
publishing is `canonical_sync.py publish <repo>`, which the ceremony offers when
canonical holds commits its remote lacks. Before landing, each canonical repo is
brought up to date with its remote (`canonical_sync.catch_up`), so work always
lands on top of what the remote has; a conflict stops the ceremony with nothing
landed, and a remote that cannot be reached is a warning. No checkout is
switched while it runs.
"""
from __future__ import annotations

import os
import re

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_project_dir = str(Path(__file__).resolve().parent.parent / "project")
if _project_dir not in sys.path:
    sys.path.insert(0, _project_dir)
_slot_dir = str(Path(__file__).resolve().parent.parent / "work-slot")
if _slot_dir not in sys.path:
    sys.path.insert(0, _slot_dir)

from queue_io import read_queue
from queue_io import queue_dir  # noqa: E402
import plan_manager as pm
import squash_marker
import canonical_sync
import landed_check
from canonical_sync import SyncError
import branch_base
import closure_refs


class SettlementError(Exception):
    """A permanent clone could not be returned to its base branch after landing."""

    def __init__(self, unsettled: list[str]):
        self.unsettled = unsettled
        super().__init__(f"clones not settled: {'; '.join(unsettled)}")


LIFECYCLE_FILES = [
    "JOURNAL.md", ".close-state", ".execute-progress",
    ".land-ledger.jsonl", ".artifacts-promoted", ".squash-plan",
    ".close-progress", ".close-report.json",
    ".close-log.jsonl", ".wrap-log.jsonl", ".work-progress",
]


import worktrace  # noqa: E402

@dataclass(frozen=True)
class CloseTarget:
    repo: Path
    branch: str
    base_branch: str
    transport: str
    canonical: Optional[Path]
    push_target: str
    mirror_target: str
    is_workspace: bool


@dataclass
class CloseResult:
    success: bool
    errors: list[str] = field(default_factory=list)
    landed: dict = field(default_factory=dict)
    workspace_landed: dict = field(default_factory=dict)
    next_item: object = None
    rescued: dict = field(default_factory=dict)
    squash_review: list[str] = field(default_factory=list)
    slot_ready: str = ""
    # Queue items this ceremony closed, in the order they landed, and each one's branch.
    closed_items: list[str] = field(default_factory=list)
    closed_branches: dict = field(default_factory=dict)
    # Slot repos whose own commits, outside the queue's branches, were carried to
    # canonical: {"repo:branch": commits}. And those that could not be: {"repo:branch": why}.
    carried: dict = field(default_factory=dict)
    not_landed: dict = field(default_factory=dict)
    # Canonical repos holding commits their remote lacks: {canonical path: count}.
    unpublished: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    repaired_stamps: list[str] = field(default_factory=list)


@dataclass
class BatchEntry:
    """One queue item's share of a close: its issue and the branches that carry it."""
    issue: str
    branches: list[str]
    done: bool          # marked done earlier in the session, as opposed to the active item
    targets: list = field(default_factory=list)


# --- git helpers ---

def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )


def _branch_exists(repo: Path, branch: str) -> bool:
    result = _git(repo, "rev-parse", "--verify", f"refs/heads/{branch}")
    return result.returncode == 0


def _has_commits_ahead(repo: Path, branch: str, base: str) -> bool:
    result = _git(repo, "rev-list", "--count", f"{base}..{branch}")
    if result.returncode != 0:
        return False
    count = result.stdout.strip()
    return count.isdigit() and int(count) > 0


# --- resolve ---

def discover_repo_topology(workspace: Path) -> list[tuple]:
    """Return list of (repo, base_branch, transport, canonical, push_target, mirror_target).

    Non-slot: project repo (via proj/ symlink) + workspace.
    Slot: all slot repos via slot_core.
    Fork model: upstream remote → push_target='upstream', mirror='origin'.
    """
    from slot_core import get_slot_repos, resolve_canonical_repo, is_workspace_clone

    slot_repos = _get_slot_repos_if_slot(workspace)
    if slot_repos:
        results = []
        for repo_path in slot_repos:
            canonical = resolve_canonical_repo(repo_path)
            base = _get_base_branch(repo_path)
            push, mirror = _detect_fork_model(repo_path)
            transport = "two-hop" if canonical != repo_path else "direct"
            results.append((repo_path, base, transport,
                            canonical if transport == "two-hop" else None,
                            push, mirror))
        return results

    results = []
    project = _resolve_project(workspace)
    if project:
        base = _get_base_branch(project)
        push, mirror = _detect_fork_model(project)
        results.append((project, base, "direct", None, push, mirror))

    if workspace != project:
        base = _get_base_branch(workspace)
        push, mirror = _detect_fork_model(workspace)
        results.append((workspace, base, "direct", None, push, mirror))

    return results


def _get_slot_repos_if_slot(workspace: Path) -> list[Path]:
    """Return slot repo Paths if workspace is inside a slot, else empty list."""
    try:
        from slot_core import get_slot_repos
        for candidate in [workspace, workspace.parent]:
            if (candidate / ".slot").exists():
                repo_names = get_slot_repos(candidate)
                return [candidate / name for name in repo_names]
        return []
    except (ImportError, Exception):
        return []


def _resolve_project(workspace: Path) -> Optional[Path]:
    """Resolve the project repo from workspace's proj/ symlink."""
    proj_link = workspace / "proj"
    if proj_link.is_symlink():
        return proj_link.resolve()
    return None


def _get_base_branch(repo: Path) -> str:
    for candidate in ("main", "master"):
        if _branch_exists(repo, candidate):
            return candidate
    return "main"


def _detect_fork_model(repo: Path) -> tuple[str, str]:
    result = _git(repo, "remote")
    if result.returncode != 0:
        return ("origin", "")
    remotes = result.stdout.strip().split("\n")
    if "upstream" in remotes:
        return ("upstream", "origin")
    return ("origin", "")


def discover_active_branches(workspace: Path, queue) -> list[str]:
    """Return branches to close: only the branch the queue state names.

    An earlier version also discovered branches from slot repo checkouts,
    but that picked up branches belonging to other items when the active
    item was never branched (create_branches failed). The queue state's
    branch field is the single source of truth for the active item's
    branch. When it is empty the item has no branch to close.  Refs #663.
    """
    state_branch = queue.state.get("branch", "")
    if state_branch:
        return [state_branch]
    return []


def _current_branch(repo: Path) -> str:
    result = _git(repo, "branch", "--show-current")
    return result.stdout.strip() if result.returncode == 0 else ""


def batch_entries(workspace: Path, queue) -> list[BatchEntry]:
    """Everything one ceremony closes: each done item in queue order, then the active item."""
    leaves = pm.flatten_leaves(queue)
    done_items = [l for l in leaves if l.done_branch]
    entries = [BatchEntry(issue=str(item.ref), branches=[item.done_branch], done=True)
               for item in done_items]
    done_branches = {item.done_branch for item in done_items}
    active = next((l for l in leaves if l.active), None)
    entries.append(BatchEntry(
        issue=str(active.ref) if active else "",
        branches=[b for b in discover_active_branches(workspace, queue)
                  if b not in done_branches],
        done=False))
    return entries


def _is_companion_workspace(repo: Path, workspace: Path, topology: list[tuple]) -> bool:
    """True when `repo` only holds the queue and notes of a project kept elsewhere.

    A repo that is its own workspace is the project: its commits are code, and
    everything that applies to a project repo applies to it (#735). So is a repo
    of a slot the session happens to stand in, unless it is marked `.workspace`.
    A marked repo whose `proj` link names itself is a project too.
    """
    from slot_core import is_workspace_clone
    if repo.resolve() != workspace.resolve():
        return False
    if is_workspace_clone(repo):
        return (repo / "proj").resolve() != repo.resolve()
    return len(topology) > 1 and not _get_slot_repos_if_slot(workspace)


def resolve(workspace: Path, branches: Optional[list[str]] = None) -> list[CloseTarget]:
    """Determine what to close. Returns a CloseTarget per repo×branch with commits."""
    queue = read_queue(workspace)
    if queue is None:
        return []

    if branches is None:
        branches = discover_active_branches(workspace, queue)
    topology = discover_repo_topology(workspace)
    targets = []

    for branch in branches:
        for repo, base, transport, canonical, push, mirror in topology:
            if not _branch_exists(repo, branch):
                continue
            # A stamp is an empty commit ahead of base: it is not work to land.
            if _is_stamp_commit(repo, branch):
                continue
            if _has_commits_ahead(repo, branch, base):
                is_ws = _is_companion_workspace(repo, workspace, topology)
                targets.append(CloseTarget(
                    repo=repo, branch=branch, base_branch=base,
                    transport=transport, canonical=canonical,
                    push_target=push, mirror_target=mirror,
                    is_workspace=is_ws,
                ))

    return targets


def stamped_branches(workspace: Path) -> list[str]:
    """Return 'repo:branch' for every candidate branch that is already stamped closed."""
    queue = read_queue(workspace)
    if queue is None:
        return []
    found = []
    for branch in discover_active_branches(workspace, queue):
        for repo, *_ in discover_repo_topology(workspace):
            if _branch_exists(repo, branch) and _is_stamp_commit(repo, branch):
                found.append(f"{repo.name}:{branch}")
    return found


_IN_PROGRESS_MARKERS = (
    ("rebase-merge", "rebase"), ("rebase-apply", "rebase"), ("MERGE_HEAD", "merge"),
    ("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert"), ("BISECT_LOG", "bisect"),
)


def _busy_reason(repo: Path) -> Optional[str]:
    """Return why the repo cannot take part in a close, or None when it is idle."""
    for marker, operation in _IN_PROGRESS_MARKERS:
        result = _git(repo, "rev-parse", "--git-path", marker)
        if result.returncode != 0:
            continue
        marker_path = Path(result.stdout.strip())
        if not marker_path.is_absolute():
            marker_path = repo / marker_path
        if marker_path.exists():
            return (f"a {operation} is in progress — finish or abort it first; commits made "
                    f"during it are on a detached HEAD and are lost if it is aborted")
    if _git(repo, "symbolic-ref", "-q", "HEAD").returncode != 0:
        return "HEAD is detached — check out a branch first"
    return None


def check_repos_idle(workspace: Path) -> list[str]:
    """Return an error for each repo that is mid-operation or on a detached HEAD."""
    repos = [repo for repo, *_ in discover_repo_topology(workspace)]
    if all(r.resolve() != workspace.resolve() for r in repos) and (workspace / ".git").exists():
        repos.append(workspace)
    errors = []
    for repo in repos:
        reason = _busy_reason(repo)
        if reason:
            errors.append(f"{repo.name}: {reason}")
    return errors


def check_branch_alignment(workspace: Path) -> list[str]:
    """Return an error for each project repo sitting on a feature branch the queue does not name."""
    queue = read_queue(workspace)
    if queue is None:
        return []
    branches = discover_active_branches(workspace, queue)
    done_items = [l for l in pm.flatten_leaves(queue) if l.done_branch]
    branches += [i.done_branch for i in done_items if i.done_branch not in branches]
    topology = discover_repo_topology(workspace)
    named = ", ".join(branches) if branches else "no branch"
    errors = []
    for repo, base, *_ in topology:
        # The workspace repo may legitimately sit on its base branch or lag the project.
        if _is_companion_workspace(repo, workspace, topology):
            continue
        current = _current_branch(repo)
        if current and current != base and current not in branches:
            errors.append(
                f"{repo.name} is on branch '{current}' but the queue names {named} — "
                f"refusing to close. Set the queue branch to '{current}' or check out "
                f"the queued branch, then retry.")
    return errors


# --- preflight ---

_LIFECYCLE_IGNORE = frozenset({
    ".queue", ".plan", ".close-state", ".work-progress", ".close-progress",
    ".execute-progress", ".land-ledger.jsonl", ".close-log.jsonl",
    ".wrap-log.jsonl", ".artifacts-promoted", "JOURNAL.md",
    ".close-report.json", ".squash-plan", ".workspace",
})


def _is_dirty(repo: Path) -> bool:
    result = _git(repo, "status", "--porcelain")
    if result.returncode != 0:
        return False
    for line in result.stdout.splitlines():
        filename = line[3:].strip().strip('"')
        if filename not in _LIFECYCLE_IGNORE:
            return True
    return False


def commit_pipeline_files(repo: Path, issue: str) -> list[str]:
    """Commit tracked lifecycle-ignored files that are modified, so rebase can proceed.

    Only tracked and modified files from _LIFECYCLE_IGNORE are touched. Untracked
    files and non-lifecycle files are never committed. .plan is never committed
    on a code branch — queue state belongs on the notes branch or main, not on
    feature branches where it causes rebase conflicts.
    """
    candidates = []
    for name in sorted(_LIFECYCLE_IGNORE):
        if name == ".plan":
            continue
        result = _git(repo, "status", "--porcelain", "--", name)
        if result.returncode != 0 or not result.stdout.strip():
            continue
        status_code = result.stdout[:2]
        if status_code.strip() == "??":
            continue
        candidates.append(name)

    if not candidates:
        return []

    add = _git(repo, "add", "--", *candidates)
    if add.returncode != 0:
        raise RuntimeError(f"git add failed in {repo}: {add.stderr}")
    trailer = _issue_trailer(issue, repo)
    commit = _git(repo, "commit", "-m", "chore: pipeline state files", "-m", trailer,
                  "--", *candidates)
    if commit.returncode != 0:
        raise RuntimeError(f"git commit failed in {repo}: {commit.stderr}")
    return candidates


def _remote_reachable(repo: Path, remote: str) -> bool:
    result = _git(repo, "remote", "get-url", remote)
    if result.returncode != 0:
        return False
    url = result.stdout.strip()
    if Path(url).is_dir():
        return True
    result = _git(repo, "ls-remote", "--exit-code", remote)
    return result.returncode == 0


def _commits_ahead_of_remote(repo: Path, base: str, remote: str) -> int:
    result = _git(repo, "rev-list", "--count", f"{remote}/{base}..{base}")
    if result.returncode != 0:
        return 0
    count = result.stdout.strip()
    return int(count) if count.isdigit() else 0


def preflight(targets: list[CloseTarget]) -> dict:
    """Verify preconditions before mutating. Returns {errors, rescued}."""
    errors: list[str] = []
    rescued: dict[str, str] = {}

    for t in targets:
        if _is_dirty(t.repo):
            errors.append(f"{t.repo.name}: uncommitted changes")
        if not _branch_exists(t.repo, t.base_branch):
            errors.append(f"{t.repo.name}: no {t.base_branch} branch")
        try:
            canon = canonical_sync.locate(t.repo)
            state = canonical_sync.follow(t.repo, canon)
            if state == "diverged":
                errors.append(
                    f"{t.repo.name}: base branch {t.base_branch} has diverged from "
                    f"canonical — resolve the divergence before landing")
        except SyncError as error:
            errors.append(error.detail)
        if not _remote_reachable(t.repo, t.push_target):
            pass

        local_only = _commits_ahead_of_remote(t.repo, t.base_branch, t.push_target)
        if local_only > 0:
            rescued[t.repo.name] = f"{local_only} commit(s) ahead of {t.push_target}/{t.base_branch}"

    return {"errors": errors, "rescued": rescued}


# --- land ---

def _checkout(repo: Path, branch: str) -> bool:
    result = _git(repo, "checkout", branch)
    return result.returncode == 0



def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    result = _git(repo, "merge-base", "--is-ancestor", ancestor, descendant)
    return result.returncode == 0


def _rev_parse(repo: Path, ref: str) -> str:
    result = _git(repo, "rev-parse", ref)
    return result.stdout.strip() if result.returncode == 0 else ""


def strip_lifecycle_files(repo: Path, branch: str, files: list[str]) -> None:
    """Remove tracked lifecycle files from the branch, as a commit on the branch.

    Done before landing, so no commit is ever added to the base branch afterwards.
    """
    tracked = [f for f in files
               if _git(repo, "ls-tree", "--name-only", branch, "--", f).stdout.strip()]
    if not tracked:
        return
    with canonical_sync.checked_out(repo, branch) as tree:
        _git(tree, "rm", "-q", "-f", "--", *tracked)
        result = _git(tree, "commit", "-m", "chore: strip lifecycle files before merge",
                      "-m", _issue_trailer(""))
        if result.returncode != 0:
            raise RuntimeError(
                f"{repo.name}: could not strip lifecycle files from {branch}: "
                f"{result.stderr.strip()}")


def verify_content_landed(target: CloseTarget, landed_sha: str) -> None:
    """The branch tip must be on canonical's base branch. Checked, never assumed."""
    canon = canonical_sync.locate(target.repo)
    tip = _rev_parse(target.repo, target.branch)
    base_tip = _rev_parse(canon.repo, canon.base)
    if not tip or base_tip != landed_sha or not _is_ancestor(canon.repo, tip, canon.base):
        raise RuntimeError(
            f"Content from {target.branch} not landed on {canon.repo.name}:{canon.base} "
            f"(branch {tip[:12]}, base {base_tip[:12]})")


def land_targets(targets: list[CloseTarget]) -> dict:
    """Land every target in canonical, on disk. Returns {target: LandResult}.

    Project and workspace repos take the same linear path: rebase, then
    fast-forward the canonical base branch. No network is used and nothing is pushed.
    Only a branch's own commits are replayed: what it was stacked on has landed
    with its own item.
    """
    own_bases = {target: branch_base.base_of(target.repo, target.branch, target.base_branch)
                 for target in targets}
    for target in targets:
        strip_lifecycle_files(target.repo, target.branch, LIFECYCLE_FILES)
    results = canonical_sync.land_all(
        [(target.repo, target.branch, own_bases[target]) for target in targets])
    landed = dict(zip(targets, results))
    for target, result in landed.items():
        verify_content_landed(target, result.sha)
        if result.already_landed and result.before_sha == result.sha:
            tip = _rev_parse(target.repo, target.branch)
            if tip and tip != result.sha and not _is_ancestor(target.repo, tip, result.sha):
                raise RuntimeError(
                    f"{target.repo.name}: branch {target.branch} reported already_landed "
                    f"but its tip ({tip[:12]}) is not on {target.base_branch} ({result.sha[:12]})")
    return landed


def verify_landing_advanced(landed: dict) -> list[str]:
    """Post-landing check: main must have advanced and history must be linear.

    Returns error strings for any target whose canonical base did not advance
    or gained merge commits during the landing.
    """
    errors: list[str] = []
    for target, result in landed.items():
        if result.already_landed:
            continue
        if not result.sha:
            errors.append(f"{target.repo.name}: landing produced no SHA for {target.branch}")
            continue
        if result.sha == result.before_sha:
            errors.append(
                f"{target.repo.name}: {target.base_branch} did not advance after "
                f"landing {target.branch} (SHA unchanged: {result.sha[:12]})")
            continue
        canon = canonical_sync.locate(target.repo)
        merge_count = _git(canon.repo, "rev-list", "--merges", "--count",
                           f"{result.before_sha}..{result.sha}")
        count = merge_count.stdout.strip() if merge_count.returncode == 0 else "0"
        if count.isdigit() and int(count) > 0:
            errors.append(
                f"{target.repo.name}: {count} merge commit(s) introduced on "
                f"{target.base_branch} between {result.before_sha[:12]} and "
                f"{result.sha[:12]}")
    return errors


_STAMP_WARNINGS_SHOWN = 3


def _stamped_without_landing(repo: Path, branch: str) -> str:
    """Why the work under `branch`'s stamp is not on the base branch, "" when it is.

    A stamp can name a commit that is on the base branch and still be wrong: one
    made by hand names any commit it likes. What is checked is the commit the
    stamp was put on, not the tip: commits added after the stamp, such as a
    handoff, were never part of what it claims (#706).
    """
    if not _branch_exists(repo, branch):
        return ""
    stamped = _git(repo, "log", "-1", "--format=%P", "--grep=^chore: branch closed",
                   branch).stdout.split()
    if not stamped:
        return ""
    try:
        canon = canonical_sync.locate(repo)
    except SyncError:
        return ""
    if _is_ancestor(canon.repo, stamped[0], canon.base):
        return ""
    here = landed_check.content_on_base(repo, stamped[0], _get_base_branch(repo))
    there = here if here.landed else landed_check.content_on_base(
        canon.repo, stamped[0], canon.base)
    return "" if there.landed else here.describe()


def _had_branch(repo: Path, branch: str) -> bool:
    """Whether `repo` ever had this branch: cut there by the lifecycle, or checked out."""
    if _rev_parse(repo, f"refs/soredium/base/{branch}"):
        return True
    moves = _git(repo, "reflog", "show", "--format=%gs", "HEAD", "--").stdout.splitlines()
    return any(move.endswith(f" to {branch}") for move in moves)


def _area_repos(workspace: Path) -> list[Path]:
    return list(dict.fromkeys(
        [workspace, *(entry[0] for entry in discover_repo_topology(workspace))]))


def _canonicals(repos: list[Path]) -> list[canonical_sync.Canonical]:
    found: dict[str, canonical_sync.Canonical] = {}
    for repo in repos:
        try:
            canon = canonical_sync.locate(repo)
        except SyncError:
            continue
        found.setdefault(str(canon.repo), canon)
    return list(found.values())


def repair_stamps(workspace: Path) -> list[str]:
    """Correct each closure record whose commit was rebased after it landed (#738).

    `closure_refs.remap` does this for the area whose command did the rebase. The
    records of every other area still name the old commit, and nothing tells them.
    A record is corrected only when one commit on the base branch is the same
    commit rebased, and everything that had landed up to it is on the base branch.
    Any other stale record is left for `reconcile_stamps` to warn about.
    """
    closed = closure_refs.list_closed(workspace)
    canonicals = _canonicals(_area_repos(workspace)) if closed else []
    repaired: list[str] = []
    for branch in closed:
        sha = closure_refs.closed_sha(workspace, branch)
        if not sha or any(_is_ancestor(c.repo, sha, c.base) for c in canonicals):
            continue
        for canon in canonicals:
            copy = landed_check.rebased_copy(canon.repo, sha, canon.base)
            if not copy or not landed_check.content_on_base(canon.repo, sha, canon.base).landed:
                continue
            closure_refs.remap(workspace, {sha: copy})
            if closure_refs.closed_sha(workspace, branch) == copy:
                worktrace.record("stamp-repaired", repo=workspace, branch=branch,
                                 was=sha, sha=copy)
                repaired.append(f"{branch}: landed as {copy[:12]} on {canon.base}, "
                                f"which was {sha[:12]} before a rebase")
            break
    return repaired


def reconcile_stamps(workspace: Path) -> list[str]:
    """Name every closed branch whose recorded landing is not on a base branch,
    or whose own work is not.

    The commit is looked for in the canonical repos of this area, not in the
    workspace alone: a workspace that is its own repo never holds the project's
    commits. Returns warnings, the first few in full and the rest as a count.
    """
    closed = closure_refs.list_closed(workspace)
    if not closed:
        return []
    repos = _area_repos(workspace)
    canonicals = _canonicals(repos)
    warnings: list[str] = []
    for branch in closed:
        sha = closure_refs.closed_sha(workspace, branch)
        if not sha:
            continue
        if any(_is_ancestor(c.repo, sha, c.base) for c in canonicals):
            for repo in repos:
                why = _stamped_without_landing(repo, branch)
                if why:
                    warnings.append(f"{branch}: stamped closed in {repo.name}, but its work "
                                    f"is not on the base branch ({why})")
            continue
        bases = ", ".join(sorted({c.base for c in canonicals})) or "the base branch"
        warnings.append(
            f"{branch}: stamp SHA {sha[:12]} is not reachable from {bases} — "
            f"the stamp disagrees with what is on main")
    extra = len(warnings) - _STAMP_WARNINGS_SHOWN
    if extra > 0:
        warnings = warnings[:_STAMP_WARNINGS_SHOWN] + [
            f"{extra} more closed branch(es) have a stamp SHA that is not reachable"]
    return warnings


def land(target: CloseTarget, issue: str = "") -> str:
    """Land one target; returns the canonical base SHA it landed as."""
    return land_targets([target])[target].sha


def slot_strays(slot_dir: Path, covered: set) -> list[tuple[Path, str, int]]:
    """Commits in a slot that no queue branch carries and canonical lacks.

    Only project repos are checked. Workspace clones are excluded: their
    base-branch commits (queue, handoff, pipeline state) are local to the
    slot and must never be carried into canonical.
    """
    from slot_core import get_all_slot_repos, is_workspace_clone
    strays = []
    for name in get_all_slot_repos(slot_dir):
        repo = slot_dir / name
        if is_workspace_clone(repo):
            continue
        branches = [_get_base_branch(repo)]
        current = _current_branch(repo)
        if current and current not in branches:
            branches.append(current)
        for branch in branches:
            if (repo, branch) in covered or _is_stamp_commit(repo, branch):
                continue
            try:
                count = canonical_sync.ahead_of_canonical(repo, branch)
            except SyncError:
                continue
            if count:
                strays.append((repo, branch, count))
    return strays


def diverged_bases(slot_dir: Optional[Path]) -> set:
    """Slot repos whose own base branch has diverged from canonical, as it stands now.

    Taken before the ceremony lands anything: afterwards every clone base that
    was merely ahead looks diverged too, because canonical has just moved.
    """
    if slot_dir is None:
        return set()
    from slot_core import get_all_slot_repos, is_workspace_clone
    found = set()
    for name in get_all_slot_repos(slot_dir):
        repo = slot_dir / name
        if is_workspace_clone(repo):
            continue
        try:
            if canonical_sync.follow(repo) == "diverged":
                found.add(repo.resolve())
        except SyncError:
            continue
    return found


def carry_strays(slot_dir: Path, covered: set, diverged: Optional[set] = None) -> tuple[dict, dict]:
    """Land every stray in canonical. Returns (carried, not_landed), keyed "repo:branch"."""
    carried: dict[str, int] = {}
    not_landed: dict[str, str] = {}
    for repo, branch, count in slot_strays(slot_dir, covered):
        key = f"{repo.name}:{branch}"
        try:
            # A clone's own base branch is carried only when it simply holds extra
            # commits. One that has diverged from canonical (commits on both sides:
            # an old clone, or history rewritten since it was made) is not replayed
            # onto canonical; that would re-apply its whole divergent history.
            if branch == _get_base_branch(repo) and repo.resolve() in (diverged or set()):
                not_landed[key] = (f"{branch} has diverged from canonical ({count} commits "
                                   f"canonical lacks, and canonical has commits it lacks); "
                                   f"not carried. Compare the two by hand")
                continue
            current = _current_branch(repo)
            if current and current == branch:
                commit_pipeline_files(repo, "")
            canonical_sync.land(repo, branch)
            carried[key] = count
        except SyncError as error:
            not_landed[key] = error.detail
    return carried, not_landed


def settle_permanent_clone(slot_dir: Path, keep_branches: Optional[set] = None) -> None:
    """After a ceremony in a permanent clone: every clone returns to its base
    branch and follows canonical, ready for the next item.

    A clone on one of `keep_branches` stays there: that is an active item the
    ceremony deliberately did not land, and its work continues on that branch.

    Raises SettlementError when any clone cannot be returned to its base branch.
    """
    from slot_core import get_all_slot_repos, is_workspace_clone
    unsettled: list[str] = []
    for name in get_all_slot_repos(slot_dir):
        repo = slot_dir / name
        if is_workspace_clone(repo):
            continue
        base = _get_base_branch(repo)
        current = _current_branch(repo)
        if current and current != base and current in (keep_branches or set()):
            try:
                canonical_sync.follow(repo)
            except SyncError:
                pass
            continue
        if current and current != base:
            commit_pipeline_files(repo, "")
            if _git(repo, "status", "--porcelain").stdout.strip():
                unsettled.append(f"{name}: left on {current} with uncommitted changes")
                continue
            try:
                ahead = canonical_sync.ahead_of_canonical(repo, current)
            except SyncError:
                ahead = 0
            if ahead and not _is_stamp_commit(repo, current):
                unsettled.append(f"{name}: left on {current}, {ahead} commit(s) not in canonical")
                continue
            if _git(repo, "checkout", "-q", base).returncode != 0:
                unsettled.append(f"{name}: could not return to {base}")
                continue
        try:
            state = canonical_sync.follow(repo)
        except SyncError as error:
            unsettled.append(f"{name}: {error.detail}")
            continue
        if state == "diverged":
            unsettled.append(f"{name}: {base} has diverged from canonical")
        elif state == "blocked":
            unsettled.append(f"{name}: {base} is behind canonical and could not be moved")
    if unsettled:
        raise SettlementError(unsettled)


def _branch_landed(repo: Path, branch: str, base: str) -> bool:
    """A branch that is gone, stamped closed, or wholly on the base branch has landed."""
    if not _branch_exists(repo, branch):
        return True
    return _is_stamp_commit(repo, branch) or _is_ancestor(repo, branch, base)


def order_entries(entries: list[BatchEntry]) -> tuple[list[BatchEntry], list[str]]:
    """Put a batch in an order that is safe to land, derived from the repos themselves.

    An entry lands after the entry whose branch it was stacked on. That comes
    from each repo's record of what a branch was cut from; for branches cut
    before records existed it comes from ancestry (a branch whose tip is inside
    another's history lands first). Queue order only breaks ties.

    Returns (ordered entries, errors). Errors: a branch stacked on one that has
    not landed and is not in this batch; a record the branch no longer sits on;
    repos that disagree about the order.
    """
    errors: list[str] = []
    owner: dict[str, int] = {}
    for index, entry in enumerate(entries):
        for branch in entry.branches:
            owner.setdefault(branch, index)

    after: dict[int, set[int]] = {i: set() for i in range(len(entries))}
    why: dict[tuple[int, int], str] = {}

    def depend(later: int, earlier: int, reason: str) -> None:
        if later != earlier:
            after[later].add(earlier)
            why.setdefault((later, earlier), reason)

    for index, entry in enumerate(entries):
        for target in entry.targets:
            name = f"{target.repo.name}:{target.branch}"
            if branch_base.record_is_stale(target.repo, target.branch):
                stale_parent = branch_base.parent_of(target.repo, target.branch)
                if stale_parent and _branch_landed(target.repo, stale_parent, target.base_branch):
                    branch_base.clear(target.repo, target.branch)
                else:
                    errors.append(
                        f"{name} no longer sits on the commit it was recorded as cut from, so its "
                        f"own commits cannot be told apart from what it was stacked on. Nothing was "
                        f"landed. Rebase it back onto its parent, or clear the record if it was "
                        f"deliberately rebuilt.")
                    continue
            parent = branch_base.parent_of(target.repo, target.branch)
            if parent:
                if parent in owner:
                    depend(index, owner[parent], f"{name} was stacked on {parent}")
                elif not _branch_landed(target.repo, parent, target.base_branch):
                    errors.append(
                        f"{name} was stacked on {parent}, which has not landed and is not part "
                        f"of this close. Nothing was landed. Land {parent} first, or mark its "
                        f"item done so that it lands in this batch.")
                continue
            # No record: fall back to what the commits themselves say.
            for other_index, other in enumerate(entries):
                if other_index == index:
                    continue
                for other_target in other.targets:
                    if other_target.repo != target.repo:
                        continue
                    mine = _rev_parse(target.repo, target.branch)
                    theirs = _rev_parse(target.repo, other_target.branch)
                    if mine and theirs and mine != theirs and \
                            _is_ancestor(target.repo, theirs, mine):
                        depend(index, other_index,
                               f"{name} contains {other_target.branch}")

    if errors:
        return entries, errors

    ordered: list[int] = []
    remaining = list(range(len(entries)))
    while remaining:
        ready = [i for i in remaining if not (after[i] - set(ordered))]
        if not ready:
            names = ", ".join(entries[i].issue or entry_branch(entries[i]) for i in remaining)
            reasons = "; ".join(sorted({why[(a, b)] for a in remaining for b in after[a]
                                        if b in remaining and (a, b) in why}))
            return entries, [
                f"the repos disagree about the order to land {names} in ({reasons}). "
                f"Nothing was landed."]
        ordered.append(ready[0])            # queue order breaks ties
        remaining.remove(ready[0])
    return [entries[i] for i in ordered], []


# --- stamp ---

def _is_stamp_commit(repo: Path, branch: str) -> bool:
    result = _git(repo, "log", "-1", "--format=%s", branch)
    if result.returncode != 0:
        return False
    return result.stdout.strip().startswith("chore: branch closed")


_QUALIFIED_REF = re.compile(r"^(?P<repo>[^#\s]+)#(?P<number>\d+)$")
_REMOTE_SLUG = re.compile(r"[:/]([^/:\s]+/[^/\s]+?)(?:\.git)?/?$")


def _published_as(repo: Path) -> str:
    """owner/name this repository's commits are published under; "" when unknown.

    Read from the remote its canonical repo publishes to, so a slot clone and a
    linked worktree answer the same as the canonical checkout.
    """
    try:
        canon = canonical_sync.locate(repo)
    except SyncError:
        return ""
    if not canon.blessed:
        return ""
    url = _git(canon.repo, "remote", "get-url", canon.blessed).stdout.strip()
    m = _REMOTE_SLUG.search(url)
    return m.group(1) if m else ""


def _issue_trailer(issue: str, repo: Optional[Path] = None) -> str:
    """Issue reference for a commit made in `repo` by the ceremony.

    A bare number means "an issue of the repository this commit is in", so it is
    used only there. Anywhere else the reference keeps its repository: a bare
    number would link to an unrelated issue. Installed commit-msg hooks come in
    two generations, one accepting only a bare number, so the qualified form
    carries a no-issue note that the older one accepts as well.
    """
    if not issue:
        return "no-issue: close ceremony bookkeeping"
    if issue.isdigit():
        return f"Refs #{issue}"
    m = _QUALIFIED_REF.match(issue)
    if not m:
        return "no-issue: close ceremony bookkeeping"
    home = _published_as(repo) if repo is not None else ""
    if home and home.lower() == m.group("repo").lower():
        return f"Refs #{m.group('number')}"
    return f"Refs {issue} (no-issue: the reference is repository-qualified)"


def stamp(target: CloseTarget, landed_sha: str, issue: str = "") -> None:
    if _is_stamp_commit(target.repo, target.branch):
        return

    branch_tip = _rev_parse(target.repo, target.branch)
    if branch_tip:
        # Work lands in canonical, so that is where the proof is. A clone's own base
        # branch may not have followed: one with extra commits of its own cannot.
        canon = canonical_sync.locate(target.repo)
        landed = landed_check.content_on_base(canon.repo, branch_tip, canon.base)
        if not landed.landed:
            raise RuntimeError(
                f"{target.repo.name}: refusing to stamp {target.branch} — "
                f"content not on {target.base_branch} ({landed.describe()})")

    stamp_env = {**os.environ, "SOREDIUM_STAMP_VERIFIED": "1"}
    with canonical_sync.checked_out(target.repo, target.branch) as tree:
        result = subprocess.run(
            ["git", "-C", str(tree), "commit", "--allow-empty",
             "-m", f"chore: branch closed — landed as {landed_sha} on {target.base_branch}",
             "-m", _issue_trailer(issue, target.repo)],
            capture_output=True, text=True, env=stamp_env,
        )
    if result.returncode != 0:
        raise RuntimeError(
            f"stamp commit failed in {target.repo.name}: {result.stderr.strip()}")


# --- advance ---
#
# Queue mutations use plan_manager (full-fidelity parser) instead of
# queue_io (flat parser). queue_io silently drops epics, batches, and
# nested children on round-trip, truncating the queue.  Refs #646.


def _plan_path(workspace: Path) -> Optional[Path]:
    """Resolve the .plan file path for a workspace."""
    qdir = queue_dir(workspace)
    p = qdir / ".plan"
    return p if p.exists() else None



_DRAIN_CLEAR = ("branch", "Current", "covers", "issue-repo")


def _clear_drained_state(state: dict) -> None:
    """Remove fields that describe the active item when the queue has drained."""
    for key in _DRAIN_CLEAR:
        state.pop(key, None)


def advance(workspace: Path, expected_issue: str):
    plan = _plan_path(workspace)
    if plan is None:
        return None

    tree = pm.parse_plan(plan)
    leaves = pm.flatten_leaves(tree)
    active = next((l for l in leaves if l.active), None)
    if active is None or str(active.ref).lower() != expected_issue.lower():
        tree = read_queue(workspace)
        if tree is None:
            return None
        return next((l for l in pm.flatten_leaves(tree) if l.active), None)
    pm._mark_completed(tree.queue, active.ref)
    next_leaf = pm._next_open_leaf(leaves, next(i for i, l in enumerate(leaves) if l.active))
    if next_leaf:
        pm._mark_active(tree.queue, next_leaf.ref)
        tree.state["status"] = "active"
        _clear_drained_state(tree.state)
    else:
        tree.state["status"] = "drained"
        _clear_drained_state(tree.state)
    pm.rewrite_plan(plan, tree)
    tree = read_queue(workspace)
    if tree is None:
        return None
    return next((l for l in pm.flatten_leaves(tree) if l.active), None)


def complete_item(workspace: Path, issue: str) -> None:
    """Check one done item, once its own landing and stamp have succeeded."""
    plan = _plan_path(workspace)
    if plan is None:
        return
    try:
        ref = pm.IssueRef.parse(issue)
        pm.mark_completed(plan, ref)
    except ValueError:
        pass


def settle_queue(workspace: Path):
    """After done items were closed: activate the next open item, or drain the queue."""
    plan = _plan_path(workspace)
    if plan is None:
        return None

    tree = pm.parse_plan(plan)
    leaves = pm.flatten_leaves(tree)
    has_active = any(l.active for l in leaves)
    if not has_active:
        next_open = next((l for l in leaves if not l.completed and not l.done_branch), None)
        if next_open:
            pm._mark_active(tree.queue, next_open.ref)
            tree.state["status"] = "active"
            _clear_drained_state(tree.state)
        elif not any(l.done_branch for l in leaves):
            tree.state["status"] = "drained"
            _clear_drained_state(tree.state)
        pm.rewrite_plan(plan, tree)
    tree = read_queue(workspace)
    if tree is None:
        return None
    return next((l for l in pm.flatten_leaves(tree) if l.active), None)


def commit_and_push_queue(workspace: Path, closing_issue: str, refs_issue: str = "") -> None:
    if queue_dir(workspace) != workspace:
        return      # the queue is at the area root or in the notes store: not a file tracked here
    plan_name = ".plan"
    if not (workspace / plan_name).exists():
        return
    _git(workspace, "add", plan_name)
    result = _git(workspace, "commit", "-m", f"chore: advance queue — completed {closing_issue}",
                  "-m", _issue_trailer(refs_issue or closing_issue, workspace), "--", plan_name)
    if result.returncode != 0 and _git(workspace, "status", "--porcelain", "--", plan_name).stdout.strip():
        raise RuntimeError(
            f"queue commit failed in {workspace.name}: {result.stderr.strip()}")


# --- checkout ---

def checkout_all(targets: list[CloseTarget],
                 topology: Optional[list[tuple]] = None,
                 closed_branches: Optional[set[str]] = None) -> list[str]:
    """Move the session's own checkouts off the closed branch, onto the base branch.

    Only a repo that is sitting on the branch just closed is moved; a repo that is
    on anything else is someone's work in progress and is left where it is.

    Repos that had commits to land are covered by ``targets``. Repos that are on
    a closed branch but had no commits (e.g. a workspace whose queue was committed
    on main before the branch was created) are covered by ``topology`` +
    ``closed_branches`` (#634).

    Returns a list of warnings for repos where checkout failed (#664).
    """
    warnings: list[str] = []
    checked_out: set[Path] = set()
    for target in targets:
        if _current_branch(target.repo) == target.branch:
            if _checkout(target.repo, target.base_branch):
                checked_out.add(target.repo.resolve())
            else:
                warnings.append(
                    f"{target.repo.name}: checkout to {target.base_branch} failed — "
                    f"repo may still be on {target.branch}")

    if topology and closed_branches:
        for repo, base, *_ in topology:
            if repo.resolve() in checked_out:
                continue
            current = _current_branch(repo)
            if current in closed_branches:
                if _checkout(repo, base):
                    checked_out.add(repo.resolve())
                else:
                    warnings.append(
                        f"{repo.name}: checkout to {base} failed — "
                        f"repo may still be on {current}")

    return warnings


# --- close-state ---

def _generate_session_id() -> str:
    import secrets
    return secrets.token_hex(3)


def _write_close_state(workspace: Path, data: dict) -> None:
    lines = [f"{k}: {v}" for k, v in data.items()]
    (workspace / ".close-state").write_text("\n".join(lines) + "\n")


def _remove_close_state(workspace: Path) -> None:
    state_path = workspace / ".close-state"
    if state_path.exists():
        state_path.unlink()


def _read_close_state(workspace: Path) -> Optional[dict]:
    state_path = workspace / ".close-state"
    if not state_path.exists():
        return None
    data = {}
    for line in state_path.read_text().splitlines():
        if ": " in line:
            key, _, val = line.partition(": ")
            data[key.strip()] = val.strip()
    return data


def _detect_slot_root(workspace: Path) -> Optional[Path]:
    return _slot_dir_of(workspace)


def _slot_dir_of(workspace: Path) -> Optional[Path]:
    """The slot directory when the ceremony runs in a slot, whichever level it was given."""
    for candidate in (workspace, workspace.parent):
        if (candidate / ".slot").exists():
            return candidate
    return None


def mark_slot_landed(slot_dir: Path, branch: str, project_shas: dict[str, str]) -> None:
    """Record that every issue in this slot has landed, so it is ready to archive.

    The marker is a claim, not a proof: archive-slot checks each SHA against the
    canonical repo's base branch before it moves anything. Repos landed by an
    earlier close in the same slot are kept.
    """
    marker = slot_dir / ".landed"
    shas: dict[str, str] = {}
    if marker.exists():
        for line in marker.read_text().splitlines():
            if line.startswith("landed_shas="):
                for entry in line.split("=", 1)[1].split(","):
                    if ":" in entry:
                        name, sha = entry.split(":", 1)
                        shas[name] = sha
    shas.update({name: sha for name, sha in project_shas.items() if sha})
    if not shas:
        return
    import datetime
    marker.write_text("\n".join([
        f"branch={branch}",
        f"repos={','.join(shas)}",
        f"landed_shas={','.join(f'{n}:{s}' for n, s in shas.items())}",
        f"timestamp={datetime.datetime.now(datetime.timezone.utc).isoformat()}",
    ]) + "\n")


def _purge_stale_pause_entries(workspace: Path, closed_branches: set[str]) -> None:
    """Remove pause stack entries for branches that just landed."""
    if not closed_branches:
        return
    import stack
    candidates = [
        workspace / ".pause-stack",
        workspace / ".notes" / ".pause-stack",
    ]
    slot_dir = _slot_dir_of(workspace)
    if slot_dir is not None:
        candidates.append(slot_dir / ".pause-stack")
    for stack_path in candidates:
        if stack_path.exists():
            stack.purge_branches(stack_path, closed_branches)


def catch_up_repos(workspace: Path, targets: list[CloseTarget],
                   slot_root: Optional[Path]) -> list[Path]:
    """The repos this ceremony is about to commit to or publish from.

    Every repo it lands in and the workspace. Of a slot's other repos, only
    those already holding unpublished commits: `work end` will publish them.
    A slot's local workspace has no canonical repo and is never published, so
    there is nothing to bring up to date; preflight has already refused a repo
    to be landed that lacks one.
    """
    repos = [t.repo for t in targets]
    others = [(workspace, True)] if (workspace / ".git").exists() else []
    if slot_root is not None:
        from slot_core import get_all_slot_repos
        others += [(slot_root / name, False) for name in get_all_slot_repos(slot_root)]
    for repo, always in others:
        try:
            canon = canonical_sync.locate(repo)
        except SyncError:
            continue
        if always or canonical_sync.unpublished(canon):
            repos.append(repo)
    return repos


# --- close orchestration ---

def close(workspace: Path, land_active: bool = True) -> CloseResult:
    """Run the ceremony and record what it did, whether or not it succeeded."""
    result = _close(workspace, land_active)
    for ref in result.closed_items:
        worktrace.record("issue-close", repo=workspace,
                         branch=result.closed_branches.get(ref, ""), issue=ref)
    worktrace.record(
        "close-ceremony", repo=workspace, success=result.success,
        land_active=land_active, closed=result.closed_items,
        landed=result.landed, carried=result.carried,
        not_landed=result.not_landed, squash_review=result.squash_review,
        slot_ready=result.slot_ready, errors=[str(e)[:200] for e in result.errors])
    return result


def _close(workspace: Path, land_active: bool = True) -> CloseResult:
    """Run the ceremony. `land_active=False` lands only the items marked done and
    leaves the active item exactly as it is: still active, its branch unlanded
    and still checked out (#571). That is `work end` run part-way through the
    queue while the current item is unfinished."""
    from work import one_plan_problem
    detail, _, repair = one_plan_problem(workspace)
    if detail:
        return CloseResult(success=False, errors=[f"{detail}; repair it with {repair}"])

    busy = check_repos_idle(workspace)
    if busy:
        return CloseResult(success=False, errors=busy)

    misaligned = check_branch_alignment(workspace)
    if misaligned:
        return CloseResult(success=False, errors=misaligned)

    already_diverged = diverged_bases(_slot_dir_of(workspace))

    queue = read_queue(workspace)
    entries = batch_entries(workspace, queue) if queue else []
    topology = discover_repo_topology(workspace)
    repos = [repo for repo, *_ in topology]

    slot_root = _slot_dir_of(workspace)

    if not slot_root:
        for ancestor in (workspace, workspace.parent, workspace.parent.parent):
            if ancestor.parent.name == "slots":
                return CloseResult(
                    success=False,
                    errors=[f"workspace is under slots/{ancestor.name} "
                            f"which looks like a slot directory, but no .slot file exists. "
                            f"The ceremony cannot discover project repos without it. "
                            f"Restore the .slot file before retrying."])

    missing = []
    coordination_only: set[str] = set()
    for entry in entries:
        if not entry.done and not land_active:
            entry.targets = []      # handled below like an active item that was never started
            continue
        entry.targets = resolve(workspace, entry.branches)
        if entry.done and not entry.targets:
            already_stamped = any(
                _branch_exists(repo, b) and _is_stamp_commit(repo, b)
                for repo in repos for b in entry.branches)
            if already_stamped:
                entry.targets = []
                continue
            in_project = any(_branch_exists(repo, b) for repo in repos for b in entry.branches)
            in_slot_root = (slot_root is not None and
                            any(_branch_exists(slot_root, b) for b in entry.branches))
            lost_from = [repo.name for repo in repos
                         if any(_had_branch(repo, b) for b in entry.branches)]
            if in_slot_root and not in_project and repos and not lost_from:
                # #655: the item only coordinated others. No repo has or had its
                # branch, so there is nothing to land and nothing that could be lost.
                # The branch in the slot root proves nothing: every item gets one.
                coordination_only.add(entry.issue)
            elif not in_project:
                was = f" It was in {', '.join(lost_from)}: renamed or deleted?" if lost_from else ""
                missing.append(
                    f"{entry.issue} is marked done on branch '{entry.branches[0]}', which exists "
                    f"in no repo — nothing was landed. Restore the branch or correct the queue.{was}")
            else:
                missing.append(
                    f"{entry.issue} is marked done but has no landable targets — "
                    f"branch '{entry.branches[0]}' exists but no repo in the topology "
                    f"has commits ahead of its base branch to land. "
                    f"Check that the .slot file exists and project repos are visible.")
    if missing:
        return CloseResult(success=False, errors=missing)

    entries, order_errors = order_entries(entries)
    if order_errors:
        return CloseResult(success=False, errors=order_errors)

    targets = [t for entry in entries for t in entry.targets]
    # Not the branch of an active item that is left out: its checkout stays (#737).
    all_closed_branches = {b for entry in entries if entry.done or entry.targets
                           for b in entry.branches}
    done_entries = [e for e in entries if e.done]

    if not targets and not done_entries:
        stamped = stamped_branches(workspace)
        if stamped:
            return CloseResult(
                success=False,
                errors=[f"branch already closed (stamped): {', '.join(stamped)} — "
                        f"nothing was landed. The queue names a branch that has "
                        f"already been closed."],
            )
        if not land_active:
            return CloseResult(
                success=False,
                errors=["nothing to land: no item is marked done, and the active item "
                        "was left out because it is not finished"])
        return CloseResult(
            success=False,
            errors=["no targets found — branch may not exist or has no commits"],
        )

    _leaves = pm.flatten_leaves(queue) if queue else []
    active = next((l for l in _leaves if l.active), None)
    closing_issue = str(active.ref) if active else ""
    covers_issue = queue.state.get("covers", "").split(",")[0].strip() if queue else ""

    pre = preflight(targets)
    if pre["errors"]:
        return CloseResult(success=False, errors=list(dict.fromkeys(pre["errors"])))

    # Checked here and not only by the pipeline step before it, so no caller can
    # land around it (#735). Before anything is rebased: that changes every SHA.
    # One branch that needs review holds back the batch, so nothing lands out of order.
    review_needed = squash_reviews_needed(targets)
    if review_needed:
        return CloseResult(success=False, squash_review=review_needed)
    reviewed = {t: (_rev_parse(t.repo, t.branch), _own_commits(t))
                for t in targets if not t.is_workspace}

    # Last check, and the first thing that writes. After it nothing but a race
    # can make the commits landed below be rewritten when they are published.
    caught_up = canonical_sync.catch_up(catch_up_repos(workspace, targets, slot_root))
    closure_refs.remap(workspace, caught_up.rebase_map)
    landing_in = {str(canonical_sync.locate(t.repo).repo.resolve()) for t in targets}
    refused = caught_up.errors + [f"{why}; nothing was landed"
                                  for repo, why in caught_up.blocked.items() if repo in landing_in]
    if refused:
        return CloseResult(success=False, errors=refused)

    session_id = _generate_session_id()
    _write_close_state(workspace, {
        "step": "landing",
        "closing_issue": ", ".join(e.issue for e in entries if e.issue and (e.done or e.targets)),
        "session_id": session_id,
        "repos": ", ".join(f"{t.repo.name}:{t.branch}" for t in targets),
    })

    slot_root = _detect_slot_root(workspace)

    landed: dict[CloseTarget, str] = {}
    unpublished: dict[str, int] = {}
    warnings: list[str] = caught_up.warnings + list(caught_up.blocked.values())
    closed: list[str] = []
    closed_branches: dict[str, str] = {}
    active_landed = False

    try:
        for entry in entries:
            if not entry.done and not entry.targets:
                continue  # the active item was never started: it stays active
            if entry.done and not entry.targets:
                complete_item(workspace, entry.issue)
                closed.append(entry.issue)
                closed_branches[entry.issue] = entry.branches[0] if entry.branches else ""
                warnings.append(
                    f"{entry.issue}: no repo has its branch, only the slot root — "
                    f"marked complete with nothing to land"
                    if entry.issue in coordination_only else
                    f"{entry.issue}: branch already stamped closed — "
                    f"marked complete without re-landing")
                continue
            issue = entry.issue or covers_issue
            # Two items finished on one branch: it landed, and was stamped, with the first.
            entry.targets = [t for t in entry.targets if t not in landed]
            moved = [t for t in entry.targets if t in reviewed
                     and _rev_parse(t.repo, t.branch) != reviewed[t][0]]
            if moved:
                for target in moved:
                    del reviewed[target]    # what is there now is not what was reviewed
                raise RuntimeError(
                    f"{', '.join(f'{t.repo.name}: {t.branch}' for t in moved)} changed after "
                    f"the squash review was checked; not landed. Run the command again")
            for target in entry.targets:
                current = _current_branch(target.repo)
                if current and current == target.branch:
                    committed = commit_pipeline_files(target.repo, issue)
                    if committed:
                        warnings.append(
                            f"{target.repo.name}: committed pipeline files "
                            f"before landing: {', '.join(committed)}")
            try:
                results = land_targets(entry.targets)
            except SyncError as error:
                raise RuntimeError(error.detail) from error
            for target, outcome in results.items():
                landed[target] = outcome.sha
                warnings.extend(outcome.warnings)
                if outcome.already_landed:
                    warnings.append(
                        f"{target.repo.name}: {target.branch} already on main "
                        f"(landed via a prior ceremony or stacked branch)")
                canonical = str(canonical_sync.locate(target.repo).repo)
                unpublished.pop(canonical, None)
                if outcome.unpublished:
                    unpublished[canonical] = outcome.unpublished
            unlanded = [t for t in entry.targets if not landed.get(t)]
            if unlanded:
                names = ", ".join(f"{t.repo.name}:{t.branch}" for t in unlanded)
                raise RuntimeError(
                    f"stage invariant: landing produced no SHA for {names} — "
                    f"refusing to stamp")
            advance_errors = verify_landing_advanced(
                {t: results[t] for t in entry.targets})
            if advance_errors:
                raise RuntimeError(
                    f"post-landing verification failed: {'; '.join(advance_errors)}")
            for target in entry.targets:
                stamp(target, landed[target], issue)
                worktrace.record("stamp", repo=target.repo, branch=target.branch,
                                 sha=landed[target], issue=issue)
                worktrace.work_ended(target.repo, target.branch, landed[target])
                squash_marker.clear(target.repo, target.branch)
                branch_base.clear(target.repo, target.branch)
            if entry.done:
                # Checked only now, so a later failure leaves the rest done-but-not-closed.
                complete_item(workspace, entry.issue)
                closed.append(entry.issue)
                closed_branches[entry.issue] = entry.branches[0]
            else:
                active_landed = True

        def finish_queue():
            item = advance(workspace, closing_issue) if active_landed else None
            if active_landed and closing_issue:
                closed.append(closing_issue)
                active_entry = next((e for e in entries if not e.done), entries[-1])
                closed_branches[closing_issue] = entry_branch(active_entry)
            if done_entries:
                item = settle_queue(workspace)
            return item

        if slot_root:
            next_item = finish_queue()
            if (slot_root / ".permanent").exists() and (workspace / ".git").exists():
                commit_and_push_queue(workspace, ", ".join(closed) or closing_issue,
                                      closed[-1] if closed else covers_issue)
            warnings.extend(checkout_all(targets, topology, all_closed_branches))
        else:
            warnings.extend(checkout_all(targets, topology, all_closed_branches))
            next_item = finish_queue()
            commit_and_push_queue(workspace, ", ".join(closed) or closing_issue,
                                  closed[-1] if closed else covers_issue)

        _remove_close_state(workspace)

        slot_ready = ""
        slot_dir = _slot_dir_of(workspace)
        carried: dict = {}
        not_landed: dict = {}
        if slot_dir is not None:
            carried, not_landed = carry_strays(
                slot_dir, {(t.repo, t.branch) for t in targets}, diverged=already_diverged)
        # A slot with anything still stranded in it is not ready to archive.
        # A permanent clone (#553) is never archived: it is where the repo's
        # work continues, so a drained queue leaves it exactly as it is.
        permanent = slot_dir is not None and (slot_dir / ".permanent").exists()
        if permanent:
            kept = set() if active_landed or not queue else {
                b for b in discover_active_branches(workspace, queue)}
            try:
                settle_permanent_clone(slot_dir, keep_branches=kept)
            except SettlementError as error:
                warnings.extend(error.unsettled)

        # Counted last: after the queue commit and after strays were carried, and
        # for the workspace even when it had no branch to land. Commits made
        # straight onto a base branch (queue, handoff, diary) are unpublished
        # work too (#559, #563).
        covered = [t.repo for t in targets]
        if (workspace / ".git").exists():
            covered.append(workspace)
        if slot_dir is not None:
            from slot_core import get_all_slot_repos
            covered += [slot_dir / name for name in get_all_slot_repos(slot_dir)]
        for repo in covered:
            try:
                canon = canonical_sync.locate(repo)
            except SyncError:
                continue
            count = canonical_sync.unpublished(canon)
            if count:
                unpublished[str(canon.repo)] = count
            else:
                unpublished.pop(str(canon.repo), None)
        if slot_dir is not None and not permanent and next_item is None and not not_landed:
            mark_slot_landed(
                slot_dir, queue.state.get("branch", "") if queue else "",
                {t.repo.name: sha for t, sha in landed.items() if not t.is_workspace})
            if (slot_dir / ".landed").exists():
                slot_ready = str(slot_dir)

        base = _get_base_branch(workspace)
        branch_landed = {t.branch: sha for t, sha in landed.items() if not t.is_workspace}
        for issue_ref, branch in closed_branches.items():
            landed_sha = branch_landed.get(branch)
            if not landed_sha:
                continue
            closure_refs.record(workspace, branch,
                                landed_sha=landed_sha,
                                base_branch=base,
                                issue=issue_ref)

        _purge_stale_pause_entries(workspace, set(closed_branches.values()))

        repaired_stamps: list[str] = []
        try:
            repaired_stamps = repair_stamps(workspace)
            warnings.extend(reconcile_stamps(workspace))
        except Exception as error:      # the work has landed: a check must not hide that
            warnings.append(f"closure records were not checked: {error}")

        return CloseResult(
            success=True,
            slot_ready=slot_ready,
            landed={t.repo.name: sha for t, sha in landed.items() if not t.is_workspace},
            workspace_landed={t.repo.name: sha for t, sha in landed.items() if t.is_workspace},
            next_item=next_item,
            rescued=pre["rescued"],
            closed_items=closed,
            closed_branches=closed_branches,
            unpublished=unpublished,
            warnings=list(dict.fromkeys(warnings)),
            carried=carried,
            not_landed=not_landed,
            repaired_stamps=repaired_stamps,
        )
    except Exception:
        _keep_reviews(reviewed)
        if closed:
            try:
                if slot_root:
                    if (slot_root / ".permanent").exists() and (workspace / ".git").exists():
                        commit_and_push_queue(workspace, ", ".join(closed), closed[-1])
                else:
                    commit_and_push_queue(workspace, ", ".join(closed), closed[-1])
            except RuntimeError as commit_error:
                print(f"WARN=queue_progress_not_committed detail={commit_error}", file=sys.stderr)
        raise


def squash_reviews_needed(targets: list[CloseTarget]) -> list[str]:
    """'repo:branch: why' for each project branch whose commits nobody has reviewed."""
    needed = []
    for target in targets:
        if target.is_workspace:
            continue
        reason = squash_marker.review_status(target.repo, target.branch, target.base_branch)
        if reason:
            needed.append(f"{target.repo.name}:{target.branch}: {reason}")
    return needed


def _own_commits(target: CloseTarget) -> dict[tuple[str, str, str], str]:
    """{(author, author date, message): sha} of the branch's own commits. A rebase
    changes the sha and keeps the rest."""
    span = branch_base.own_range(target.repo, target.branch, target.base_branch)
    out = _git(target.repo, "log", "-z", "--format=%H%x1f%an <%ae>%x1f%at%x1f%B", span).stdout
    commits = {}
    for entry in out.split("\0"):
        if entry:
            sha, author, when, message = entry.split("\x1f", 3)
            commits[(author, when, message.strip())] = sha
    return commits


def _keep_reviews(reviewed: dict[CloseTarget, tuple[str, dict]]) -> None:
    """Carry each review over to the tip the ceremony itself produced before it failed.

    Landing strips pipeline files from a branch and rebases it, which makes the
    recorded tip stale. What was reviewed is unchanged, so a retry must not ask
    for it again. A commit that is neither a reviewed one replayed nor confined to
    pipeline files came from somebody else, and the review stays stale.
    """
    for target, (old_tip, known) in reviewed.items():
        tip = _rev_parse(target.repo, target.branch)
        if not tip or tip == old_tip or _is_stamp_commit(target.repo, target.branch):
            continue
        added = [sha for key, sha in _own_commits(target).items() if key not in known]
        touched = {name for sha in added for name in _git(
            target.repo, "show", "--format=", "--name-only", sha).stdout.splitlines() if name}
        if touched <= _LIFECYCLE_IGNORE | set(LIFECYCLE_FILES):
            squash_marker.mark(target.repo, target.branch)


def entry_branch(entry: BatchEntry) -> str:
    return entry.branches[0] if entry.branches else ""


def render(result: CloseResult) -> list[str]:
    """KEY=value lines describing a ceremony result."""
    if result.success:
        lines = ["ACTION=complete"]
        lines += [f"LANDED_{repo}={sha}" for repo, sha in result.landed.items()]
        lines += [f"WORKSPACE_LANDED_{repo}={sha}" for repo, sha in result.workspace_landed.items()]
        lines += [f"CLOSED_ITEM={ref} branch={result.closed_branches.get(ref, '')}"
                  for ref in result.closed_items]
        if result.next_item:
            lines.append(f"NEXT_ITEM={result.next_item.ref}")
        lines += [f"CARRIED={key} commits={count}" for key, count in result.carried.items()]
        lines += [f"NOT_LANDED={key} reason={why}" for key, why in result.not_landed.items()]
        if result.not_landed:
            lines.append(f"ATTENTION={len(result.not_landed)} not landed")
        lines += [f"STAMP_REPAIRED={repair}" for repair in result.repaired_stamps]
        lines += [f"WARN={warning}" for warning in result.warnings]
        lines += [f"UNPUBLISHED={repo} commits={count}"
                  for repo, count in result.unpublished.items()]
        if result.unpublished:
            lines.append("OFFER=publish")
        if result.slot_ready:
            lines.append(f"SLOT_READY_FOR_ARCHIVE={result.slot_ready}")
        return lines
    if result.squash_review:
        return ["ACTION=squash_review_needed"] + [f"SQUASH_REVIEW={r}" for r in result.squash_review]
    return ["ACTION=error"] + [f"ERROR={e}" for e in result.errors]


def main() -> int:
    if len(sys.argv) < 2:
        print("ERROR=missing_workspace")
        return 1
    workspace = Path(sys.argv[1])
    if not workspace.is_dir():
        print(f"ERROR=workspace_not_found:{workspace}")
        return 1
    land_active = "land_active=no" not in sys.argv[2:]
    try:
        result = close(workspace, land_active=land_active)
    except Exception as e:
        print(f"ACTION=error\nERROR={e}")
        return 1
    for line in render(result):
        print(line)
    if result.success:
        return 0
    return 2 if result.squash_review else 1


if __name__ == "__main__":
    sys.exit(main())

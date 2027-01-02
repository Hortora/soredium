#!/usr/bin/env python3
"""What one ceremony covers, and the follow-up actions limited to exactly that (#571).

    scope.py covered <workspace>            the canonical repos this ceremony covers
    scope.py commit-queue <workspace> [covers=<ref>]
                                            commit the queue file alone, if it changed
    scope.py land <workspace>               land every item marked done; never the active item
    scope.py publish <workspace>            publish each of those that is ahead of its remote
    scope.py publish-blog <workspace>       post the covered projects' landed blog entries to
                                            the destinations the routing names

"Publish all" means all of what `covered` prints: the project and workspace
the ceremony ran in, or every repo of the slot or clone it ran in.
Nothing here ever looks for other repos that happen to be ahead. That boundary
is the point of this module: left to wording, "all" has been read as every
repo on the machine.

Nothing is pushed except through canonical_sync.publish_base, which never forces.

`land` and `publish` fail loudly. `publish` tries every covered repo, names each
one it could not publish (NOT_PUBLISHED=) and then exits 1, so the sequence
stops there and a rerun retries it: work that is not on GitHub is not finished
(#730). `publish-blog` exits 1 when entries were committed to a site but not
pushed; an entry held back for any other reason (BLOG_HELD=) is reported under
ATTENTION and does not stop the handoff. `work wrap` writes a handoff without
publishing, for a session that has to end before the cause is fixed.
"""
from __future__ import annotations

import sys
from pathlib import Path

_here = Path(__file__).resolve().parent
for _entry in (str(_here), str(_here.parent / "project"), str(_here.parent / "work-slot")):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import re  # noqa: E402
import subprocess  # noqa: E402

import canonical_sync  # noqa: E402
from canonical_sync import SyncError  # noqa: E402
import close as ceremony  # noqa: E402
import worktrace  # noqa: E402

_QUALIFIED_REF = re.compile(r"^(?P<repo>[^#\s]+)#(?P<number>\d+)$")


def close_github_issues(closed_items: list[str]) -> list[str]:
    """Call gh issue close for each qualified ref. Never fails the ceremony.

    Since #680, mark_done closes issues at done-time, so this is a
    secondary safety net — closing an already-closed issue is a no-op.
    """
    lines: list[str] = []
    for ref in closed_items:
        m = _QUALIFIED_REF.match(ref)
        if not m:
            lines.append(f"WARN=gh_issue_close_failed ref={ref} reason=unqualified ref")
            continue
        repo_slug, number = m.group("repo"), m.group("number")
        try:
            result = subprocess.run(
                ["gh", "issue", "close", "--repo", repo_slug, "--reason", "completed", number],
                capture_output=True, text=True, timeout=30,
            )
            if result.returncode == 0:
                lines.append(f"GH_ISSUE_CLOSED={ref}")
            else:
                detail = (result.stderr or result.stdout).strip()[:200]
                lines.append(f"WARN=gh_issue_close_failed ref={ref} reason={detail}")
        except FileNotFoundError:
            lines.append(f"WARN=gh_issue_close_failed ref={ref} reason=gh not installed")
            break
        except subprocess.TimeoutExpired:
            lines.append(f"WARN=gh_issue_close_failed ref={ref} reason=timeout")
    return lines


def covered(workspace: Path) -> list[Path]:
    """Canonical repos the ceremony run from `workspace` covers, each once, in order.

    The same repos the ceremony itself resolves (its topology), plus the
    workspace and, in a slot or clone, every repo in it. A clone answers as its
    canonical repo, because that is what gets published.
    """
    workspace = Path(workspace)
    repos: list[Path] = [entry[0] for entry in ceremony.discover_repo_topology(workspace)]
    if (workspace / ".git").exists():
        repos.append(workspace)
    slot_dir = ceremony._slot_dir_of(workspace)
    if slot_dir is not None:
        from slot_core import get_all_slot_repos
        repos += [slot_dir / name for name in get_all_slot_repos(slot_dir)]
    seen: list[Path] = []
    for repo in repos:
        try:
            canonical = canonical_sync.locate(repo).repo.resolve()
        except SyncError:
            continue
        if canonical not in seen:
            seen.append(canonical)
    return seen


def publish(workspace: Path) -> tuple[dict[str, int], dict[str, str]]:
    """Publish every covered repo that is ahead of its remote.

    Returns ({repo: commits pushed}, {repo: why it was not published}). One
    repo failing does not stop the others. A repo with no remote, or with
    nothing to publish, appears in neither.

    When settle_base rebases unpublished commits onto a remote that moved,
    the old landing SHAs in closure refs become unreachable. This function
    remaps affected closure refs after each publish.
    """
    import closure_refs

    pushed: dict[str, int] = {}
    failed: dict[str, str] = {}
    combined_map: dict[str, str] = {}
    for repo in covered(workspace):
        try:
            canon = canonical_sync.locate(repo)
            if not canon.blessed or not canonical_sync.unpublished(canon):
                continue
            result = canonical_sync.publish_base(repo)
            pushed[str(repo)] = result.pushed
            if result.rebase_map:
                combined_map.update(result.rebase_map)
        except SyncError as error:
            failed[str(repo)] = f"{error.code}: {error.detail}"
            combined_map.update(error.rebase_map)
    if combined_map:
        closure_refs.remap(workspace, combined_map)
    return pushed, failed


def commit_queue(workspace: Path, covers: str = "") -> tuple[int, list[str]]:
    """Commit the workspace's queue file, that path only, when it has changed.

    Marking an item done rewrites the queue. Left uncommitted it stops the
    ceremony, which will not land from a workspace with changes outside the
    lifecycle files, and it is lost if the branch is switched.
    """
    import subprocess
    from queue_io import queue_dir
    workspace = Path(workspace)
    if queue_dir(workspace) != workspace or not (workspace / ".git").exists():
        # At the area root, or in the notes store (which commits its own writes):
        # there is no queue file tracked in this workspace to commit.
        return 0, ["QUEUE_COMMITTED=not_tracked_here"]
    plan_name = ".plan"
    changed = subprocess.run(["git", "-C", str(workspace), "status", "--porcelain", "--", plan_name],
                             capture_output=True, text=True).stdout.strip()
    if not changed:
        return 0, ["QUEUE_COMMITTED=unchanged"]
    subprocess.run(["git", "-C", str(workspace), "add", "--", plan_name],
                   capture_output=True, text=True)
    done = subprocess.run(
        ["git", "-C", str(workspace), "commit", "-q",
         "-m", "chore: queue records the item marked done",
         "-m", ceremony._issue_trailer(covers, workspace), "--", plan_name],
        capture_output=True, text=True)
    if done.returncode != 0:
        return 1, ["ERROR=queue_commit_failed",
                   "DETAIL=" + " ".join((done.stderr or done.stdout).split())[:300]]
    return 0, ["QUEUE_COMMITTED=yes"]


def auto_squash(workspace: Path) -> tuple[int, list[str]]:
    """Mechanically squash trivially-squashable branches. Returns (exit code, lines).

    Runs before squash_review. Branches with one substantive commit plus
    wip:/chore:/style: ones, or only chore: or style: ones, are squashed in place
    and their review marker is recorded. The rest are left for the git-squash
    skill. Every branch is named with what was decided about it.
    """
    import auto_squash as asq
    import squash_marker
    queue = ceremony.read_queue(workspace)
    if queue is None:
        return 0, ["AUTO_SQUASH=nothing"]
    entries = ceremony.batch_entries(workspace, queue)
    all_branches = [b for entry in entries for b in entry.branches if entry.done]
    targets = ceremony.resolve(workspace, all_branches) if all_branches else []
    squashed = []
    skipped = []
    clear = []
    for target in targets:
        if target.is_workspace:
            continue
        reason = squash_marker.review_status(target.repo, target.branch, target.base_branch)
        if not reason:
            reviewed = squash_marker.is_reviewed(target.repo, target.branch)
            clear.append(f"{target.repo.name}:{target.branch} "
                         f"({'reviewed' if reviewed else 'one commit'})")
            continue
        classification = asq.classify_branch(target.repo, target.branch, target.base_branch)
        if classification.trivial and classification.pattern not in ("single_commit", "no_commits"):
            try:
                issue_ref = ""
                for entry in entries:
                    if target.branch in entry.branches and entry.issue:
                        issue_ref = f"Refs {entry.issue}"
                        break
                asq.squash_trivial(target.repo, target.branch, target.base_branch,
                                   issue_ref=issue_ref)
                squashed.append(f"{target.repo.name}:{target.branch} ({classification.pattern})")
            except RuntimeError as exc:
                skipped.append(f"{target.repo.name}:{target.branch}: {exc}")
        else:
            skipped.append(f"{target.repo.name}:{target.branch} ({classification.pattern})")
    lines = []
    if squashed:
        lines.append("AUTO_SQUASH=" + ", ".join(squashed))
    if skipped:
        lines.append("AUTO_SQUASH_SKIPPED=" + ", ".join(skipped))
    if clear:
        lines.append("AUTO_SQUASH_NOT_NEEDED=" + ", ".join(clear))
    if not lines:
        lines.append("AUTO_SQUASH=nothing")
    return 0, lines


def squash_review(workspace: Path) -> tuple[int, list[str]]:
    """Check squash review status for all project targets. Returns (exit code, lines).

    Exit 0: all reviewed or single-commit. Exit 2: review needed.
    Called as a pipeline step before land, so the session can invoke git-squash
    and retry without re-running the whole ceremony.

    Uses batch_entries() to discover targets — the same resolution as close() —
    because mark_done has already run and the done item's branch is only in
    item.done_branch, not in queue.state.branch.
    """
    queue = ceremony.read_queue(workspace)
    if queue is None:
        return 0, ["SQUASH_REVIEW=all_clear"]
    entries = ceremony.batch_entries(workspace, queue)
    all_branches = [b for entry in entries for b in entry.branches if entry.done]
    targets = ceremony.resolve(workspace, all_branches) if all_branches else []
    review_needed = ceremony.squash_reviews_needed(targets)
    if review_needed:
        return 2, ["ERROR=squash_review_needed",
                   "SQUASH_REVIEW=" + " ;; ".join(review_needed)]
    return 0, ["SQUASH_REVIEW=all_clear"]


def land(workspace: Path) -> tuple[int, list[str]]:
    """Land every item marked done, for the work end pipeline. Returns (exit code, lines).

    The active item is never landed here: by the time the pipeline lands, a
    finished item has been marked done, and an unfinished one must stay as it
    is. Having nothing to land is not a failure. A stop that needs a person
    (a squash review) is one ERROR line with everything
    needed to act on it, so the pipeline halts instead of carrying on.
    """
    try:
        result = ceremony.close(Path(workspace), land_active=False)
    except Exception as exc:
        import traceback
        tb = traceback.format_exc()
        return 1, [f"ERROR=land_exception", f"DETAIL={type(exc).__name__}: {exc}",
                    f"TRACEBACK={tb.replace(chr(10), ' | ')}"]
    if result.success:
        lines = [l for l in ceremony.render(result) if not l.startswith(("ACTION=", "OFFER="))]
        closed = ",".join(result.closed_items)
        if result.closed_items:
            lines += close_github_issues(result.closed_items)
        if result.not_landed:
            details = "; ".join(f"{k}: {v}" for k, v in result.not_landed.items())
            return 1, lines + [f"ERROR=not_landed", f"DETAIL={details}"]
        return 0, lines + [f"LANDED={closed or 'nothing'}"]
    if result.squash_review:
        return 1, ["ERROR=squash_review_needed",
                   "DETAIL=" + " ;; ".join(result.squash_review) + ". Nothing was landed"]
    if result.errors and result.errors[0].startswith("nothing to land"):
        return 0, ["LANDED=nothing"]
    detail = " ;; ".join(result.errors) if result.errors else "close() failed with no detail"
    return 1, ["ERROR=land_failed", f"DETAIL={detail}"]


def _blog_modules():
    publish_dir = str(_here.parent / "publish-blog")
    if publish_dir not in sys.path:
        sys.path.insert(0, publish_dir)
    import blog_publish
    import blog_routing
    return blog_routing, blog_publish


# The trailer on every commit `publish_blog` makes at a site, and how a push that
# failed is reported. A rerun finds the unpushed commit by its trailer.
_BLOG_TRAILER = "no-issue: published by work end"
_NOT_PUSHED = "committed, not pushed: "


def _has_unpushed_entries(canon) -> bool:
    """True when this step committed entries at a site and the push failed (#730)."""
    import subprocess
    if not canonical_sync.unpublished(canon):
        return False
    return bool(subprocess.run(
        ["git", "-C", str(canon.repo), "log", "--format=%H", "--fixed-strings",
         f"--grep={_BLOG_TRAILER}",
         f"refs/remotes/{canon.blessed}/{canon.base}..refs/heads/{canon.base}"],
        capture_output=True, text=True).stdout.strip())


def publish_blog(workspace: Path, routing_path: Path | None = None
                 ) -> tuple[dict[str, int], dict[str, str]]:
    """Post this ceremony's blog entries to the destinations the routing names.

    Only what has landed is published: entries are read from each covered
    project's base branch, never from a working branch, and a project whose
    base-branch checkout has uncommitted changes under docs/blog waits. An
    entry goes out when its destination lacks it or holds an older version.

    Returns ({destination name: entries posted}, {what was held back: why}).
    Each destination repo gets one commit holding only the files written, and
    is then published through canonical_sync. A destination that is not on its
    base branch is left alone.
    """
    import contextlib
    import io
    import subprocess
    blog_routing, blog_publish = _blog_modules()

    posted: dict[str, int] = {}
    held: dict[str, str] = {}
    written: dict[Path, list[Path]] = {}      # destination repo -> files written
    names: dict[Path, set[str]] = {}
    sites: dict[str, str] = {}                # destination directory -> its name

    for project in covered(Path(workspace)):
        label = project.name
        try:
            base = canonical_sync.locate(project).base
            canonical_project = canonical_sync.locate(project).repo
        except SyncError as error:
            held[label] = error.detail
            continue
        has_entries = subprocess.run(
            ["git", "-C", str(canonical_project), "ls-tree", "--name-only", base, "docs/blog/"],
            capture_output=True, text=True).stdout.strip()
        if not has_entries:
            continue        # nothing has landed there to publish
        if not blog_routing.source_identity(canonical_project):
            held[label] = "project has no remote to identify it by; nothing is routed on a guess"
            continue
        override = project / "blog-routing.yaml"
        try:
            with canonical_sync.checked_out(canonical_project, base) as tree:
                tree = Path(tree)
                dirty = subprocess.run(
                    ["git", "-C", str(tree), "status", "--porcelain", "--", "docs/blog"],
                    capture_output=True, text=True).stdout.strip()
                if dirty:
                    held[label] = f"uncommitted changes under docs/blog on {base}"
                    continue
                entries, missing, _ = blog_routing.plan(
                    tree, routing_path,
                    workspace_routing=override if override.is_file() else None)
                sites.update({entry["path"]: entry["dest"] for entry in entries})
                for record in missing:
                    dest_dir = Path(record["path"])
                    captured = io.StringIO()
                    try:
                        with contextlib.redirect_stdout(captured):
                            blog_publish.copy_entry(record["source"], str(dest_dir))
                    except SystemExit:
                        problem = [l for l in captured.getvalue().splitlines()
                                   if l.startswith("ERROR")]
                        held[f"{label}:{record['file']} -> {record['dest']}"] = \
                            "; ".join(problem) or "copy failed"
                        continue
                    top = subprocess.run(
                        ["git", "-C", str(dest_dir), "rev-parse", "--show-toplevel"],
                        capture_output=True, text=True).stdout.strip()
                    if not top:
                        held[f"{label}:{record['file']} -> {record['dest']}"] = \
                            f"{dest_dir} is not in a git repository"
                        continue
                    repo = Path(top)
                    written.setdefault(repo, []).append(dest_dir / record["file"])
                    for raw_ref, resolved in blog_publish.extract_image_refs(Path(record["source"])):
                        if resolved.is_file():
                            written[repo].append(blog_publish._image_dest(dest_dir, raw_ref))
                    names.setdefault(repo, set()).add(record["dest"])
                    posted[record["dest"]] = posted.get(record["dest"], 0) + 1
        except SyncError as error:
            held[label] = error.detail

    for repo, files in written.items():
        label = ", ".join(sorted(names[repo]))
        try:
            canon = canonical_sync.locate(repo)
        except SyncError as error:
            held[label] = error.detail
            continue
        current = subprocess.run(["git", "-C", str(repo), "symbolic-ref", "-q", "--short", "HEAD"],
                                 capture_output=True, text=True).stdout.strip()
        rel = sorted({str(f.resolve().relative_to(repo.resolve())) for f in files})
        if current != canon.base:
            held[label] = (f"{repo.name} is on {current or 'no branch'}, not {canon.base}; "
                           f"the files were written but not committed")
            continue
        subprocess.run(["git", "-C", str(repo), "add", "--", *rel], capture_output=True, text=True)
        done = subprocess.run(
            ["git", "-C", str(repo), "commit", "-q", "-m",
             f"chore: publish {len([r for r in rel if r.endswith('.md')])} blog entries\n\n"
             f"{_BLOG_TRAILER}", "--", *rel],
            capture_output=True, text=True)
        if done.returncode != 0 and "nothing to commit" not in (done.stdout + done.stderr):
            held[label] = "commit refused: " + " ".join((done.stderr or done.stdout).split())[:200]
            continue
        try:
            canonical_sync.publish_base(repo)
        except SyncError as error:
            held[label] = _NOT_PUSHED + canonical_sync.redact(error.detail)
            continue
        worktrace.record("blog-publish", repo=repo, files=rel, published_from=str(workspace))

    # Entries an earlier run committed but could not push: they are at the site
    # already, so nothing above sees them as missing.
    for directory, name in sites.items():
        if name in held or not Path(directory).is_dir():
            continue
        try:
            canon = canonical_sync.locate(Path(directory))
            if not _has_unpushed_entries(canon):
                continue
            canonical_sync.publish_base(canon.repo)
            worktrace.record("blog-publish", repo=canon.repo, files=[],
                             published_from=str(workspace), retried=True)
        except SyncError as error:
            held[name] = _NOT_PUSHED + canonical_sync.redact(error.detail)
    for label, reason in held.items():
        worktrace.record("blog-held", repo=workspace, entries=label, reason=reason[:300])
    return posted, held


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2 or args[0] not in ("covered", "commit-queue", "auto-squash",
                                        "squash-review", "land", "publish",
                                        "publish-blog"):
        print("usage: scope.py <covered|land|publish|publish-blog> <workspace> "
              "[covers=<ref>] [routing=<path>]", file=sys.stderr)
        return 2
    command, workspace = args[0], Path(args[1])
    if not workspace.is_dir():
        print(f"ERROR=workspace_not_found:{workspace}")
        return 1
    options = dict(a.split("=", 1) for a in args[2:] if "=" in a)
    if command == "commit-queue":
        code, lines = commit_queue(workspace, options.get("covers", ""))
        for line in lines:
            print(line)
        return code
    if command == "auto-squash":
        code, lines = auto_squash(workspace)
        for line in lines:
            print(line)
        return code
    if command == "squash-review":
        code, lines = squash_review(workspace)
        for line in lines:
            print(line)
        return code
    if command == "land":
        code, lines = land(workspace)
        for line in lines:
            print(line)
        return code
    if command == "covered":
        for repo in covered(workspace):
            print(f"COVERED={repo}")
        return 0
    if command == "publish":
        pushed, failed = publish(workspace)
        for repo, count in pushed.items():
            print(f"PUBLISHED={repo} commits={count}")
        for repo, why in failed.items():
            print(f"NOT_PUBLISHED={repo} reason={canonical_sync.redact(why)}")
        print(f"PUBLISHED_COUNT={len(pushed)}")
        if failed:
            print("ERROR=not_published")
            print("DETAIL=" + " ;; ".join(
                f"{repo}: {canonical_sync.redact(' '.join(why.split()))}"
                for repo, why in failed.items()))
            return 1
        return 0
    if command == "publish-blog":
        routing = Path(options["routing"]).expanduser() if options.get("routing") else None
        posted, held = publish_blog(workspace, routing)
        for destination, count in posted.items():
            print(f"BLOG_PUBLISHED={destination} entries={count}")
        for what, why in held.items():
            print(f"BLOG_HELD={what} reason={why}")
        print(f"BLOG_PUBLISHED_COUNT={sum(posted.values())}")
        unpushed = {what: why for what, why in held.items() if why.startswith(_NOT_PUSHED)}
        if unpushed:
            print("ERROR=blog_not_published")
            print("DETAIL=" + " ;; ".join(
                f"{what}: {' '.join(why.split())}" for what, why in unpushed.items()))
            return 1
        return 0
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        print(f"ERROR=scope_crash")
        print(f"DETAIL={type(exc).__name__}: {exc}")
        print(f"TRACEBACK={traceback.format_exc().replace(chr(10), ' | ')}", file=sys.stderr)
        sys.exit(1)

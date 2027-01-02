"""#517: one close ceremony lands every done item, in queue order, then the active one.

Real git repos, real ceremony. An item is checked only after its own landing and
stamp succeeded, so a failure part-way leaves the rest done-but-not-closed.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "work-end"))
sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))

from queue_io import read_queue, Queue, QueueItem, QueueState  # noqa: E402
from queue_test_helpers import write_queue  # noqa: E402
from close import close, render  # noqa: E402
import squash_marker  # noqa: E402
import plan_manager  # noqa: E402


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=check)


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main", "--template=")
    (path / ".git" / "hooks").mkdir(exist_ok=True)
    _git(path, "commit", "--allow-empty", "-m", "init")
    return path


@pytest.fixture
def repos(tmp_path):
    proj = _init_repo(tmp_path / "project")
    ws = _init_repo(tmp_path / "workspace")
    (ws / "proj").symlink_to(proj)
    return proj, ws


def _branch(repo: Path, name: str, files: dict[str, str], start: str = "main",
            reviewed: bool = True) -> None:
    """Cut a branch from `start` with one commit per file, and leave the repo on main."""
    _git(repo, "checkout", "-b", name, start)
    for fname, content in files.items():
        (repo / fname).write_text(content)
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", f"feat: {name} adds {fname} Refs #1")
    if reviewed:
        squash_marker.mark(repo, name)
    _git(repo, "checkout", "main")


def _queue(ws: Path, items: list[tuple[str, str]], active: str = "", branch: str = "") -> None:
    """items: (ref, done_branch). `active` names the active ref; `branch` is its branch."""
    write_queue(ws, Queue(
        items=[QueueItem(ref=ref, title=f"title {ref}", completed=False,
                         active=(ref == active), done_branch=done)
               for ref, done in items],
        state=QueueState(branch=branch, issue_repo="test/repo", status="active"),
    ))


def _close(proj: Path, ws: Path):
    with patch("close.discover_repo_topology") as m, \
         patch("close._detect_slot_root", return_value=None):
        m.return_value = [(proj, "main", "direct", None, "origin", ""),
                          (ws, "main", "direct", None, "origin", "")]
        return close(ws)


def _main(repo: Path) -> str:
    return _git(repo, "rev-parse", "main").stdout.strip()


def _subjects(repo: Path, since: str) -> list[str]:
    """Commit subjects on main after `since`, oldest first."""
    out = _git(repo, "log", "--reverse", "--format=%s", f"{since}..main").stdout.strip()
    return out.splitlines() if out else []


def _merge_commits(repo: Path, since: str) -> int:
    return len(_git(repo, "rev-list", "--merges", f"{since}..main").stdout.split())


def _state(ws: Path) -> dict[str, tuple[bool, bool, str]]:
    tree = read_queue(ws)
    return {str(i.ref): (i.completed, i.active, i.done_branch) for i in plan_manager.flatten_leaves(tree)}


def _tip_message(repo: Path, branch: str) -> str:
    return _git(repo, "log", "-1", "--format=%B", branch).stdout


class TestBatchLandsInQueueOrder:

    def test_two_done_items_and_the_active_one_all_land(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"})
        _branch(proj, "b3", {"three.txt": "3"})
        _git(proj, "checkout", "b3")
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2"), ("test/repo#3", "")], active="test/repo#3", branch="b3")

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1",
                                        "feat: b3 adds three.txt Refs #1"]
        assert _merge_commits(proj, pre) == 0
        assert result.closed_items == ["test/repo#1", "test/repo#2", "test/repo#3"]
        assert all(completed for completed, _, _ in _state(ws).values())
        assert read_queue(ws).state.get("status", "") == "drained"
        assert _git(proj, "branch", "--show-current").stdout.strip() == "main"

    def test_every_branch_is_stamped_with_its_own_issue(self, repos):
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        assert _close(proj, ws).success

        for branch, issue in (("b1", "test/repo#1"), ("b2", "test/repo#2")):
            message = _tip_message(proj, branch)
            assert message.startswith("chore: branch closed"), message
            assert f"Refs {issue}" in message

    def test_only_done_items_and_nothing_active_drains_the_queue(self, repos):
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert result.next_item is None
        assert read_queue(ws).state.get("status", "") == "drained"

    def test_an_active_item_that_was_never_started_stays_active(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "")], active="test/repo#2", branch="")

        result = _close(proj, ws)

        assert result.success, result.errors
        assert result.closed_items == ["test/repo#1"]
        assert len(_subjects(proj, pre)) == 1
        assert _state(ws)["test/repo#2"] == (False, True, "")
        assert result.next_item is not None and str(result.next_item.ref) == "test/repo#2"
        assert read_queue(ws).state.get("status", "") == "active"

    def test_a_branch_stacked_on_an_earlier_done_branch_lands_without_duplicates(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"}, start="b1")
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1"]
        assert _merge_commits(proj, pre) == 0

    def test_stacked_branch_after_main_moved_does_not_replay_the_earlier_branch(self, repos):
        """The first branch is rebased, so its commits get new SHAs; the second branch
        still carries the old copies and must not land them a second time."""
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1", "one-b.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"}, start="b1")
        (proj / "elsewhere.txt").write_text("x")
        _git(proj, "add", ".")
        _git(proj, "commit", "-m", "feat: landed by someone else Refs #9")
        pre = _main(proj)
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b1 adds one-b.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1"]
        assert _merge_commits(proj, pre) == 0

    def test_main_moved_on_since_the_branches_were_cut(self, repos):
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"})
        (proj / "elsewhere.txt").write_text("x")
        _git(proj, "add", ".")
        _git(proj, "commit", "-m", "feat: landed by someone else Refs #9")
        pre = _main(proj)
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert len(_subjects(proj, pre)) == 2
        assert _merge_commits(proj, pre) == 0


class TestNothingLandsWhenTheBatchIsNotReady:

    def test_a_done_item_whose_branch_exists_nowhere_is_an_error(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "gone")])

        result = _close(proj, ws)

        assert not result.success
        assert any("test/repo#2" in e and "gone" in e for e in result.errors), result.errors
        assert _main(proj) == pre
        assert _state(ws)["test/repo#1"] == (False, False, "b1")


class TestFailurePartWay:

    def _conflicting(self, repos):
        proj, ws = repos
        _branch(proj, "b1", {"same.txt": "from b1"})
        _branch(proj, "b2", {"same.txt": "from b2"})
        _branch(proj, "b3", {"three.txt": "3"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2"), ("test/repo#3", "b3")])
        return proj, ws

    def test_items_before_the_failure_are_closed_and_the_rest_stay_done(self, repos):
        proj, ws = self._conflicting(repos)
        pre = _main(proj)

        with pytest.raises(RuntimeError):
            _close(proj, ws)

        assert _subjects(proj, pre) == ["feat: b1 adds same.txt Refs #1"]
        state = _state(ws)
        assert state["test/repo#1"][0] is True
        assert state["test/repo#2"] == (False, False, "b2")
        assert state["test/repo#3"] == (False, False, "b3")

    def test_repos_are_left_on_the_base_branch_with_no_rebase_in_progress(self, repos):
        proj, ws = self._conflicting(repos)

        with pytest.raises(RuntimeError):
            _close(proj, ws)

        assert _git(proj, "branch", "--show-current").stdout.strip() == "main"
        assert not (proj / ".git" / "rebase-merge").exists()
        assert _git(proj, "status", "--porcelain").stdout.strip() == ""

    def test_progress_is_committed_in_the_workspace(self, repos):
        proj, ws = self._conflicting(repos)

        with pytest.raises(RuntimeError):
            _close(proj, ws)

        # The queue is kept on the workspace's notes branch.
        committed = _git(ws, "show", "notes:.plan").stdout
        assert "- [x] test/repo#1" in committed
        assert "done on b2" in committed

    def test_a_rerun_closes_an_item_whose_branch_was_already_stamped(self, repos):
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1")])
        assert _close(proj, ws).success
        _queue(ws, [("test/repo#1", "b1")])          # the queue write was lost; the stamp was not
        pre = _main(proj)

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _main(proj) == pre
        assert _state(ws)["test/repo#1"][0] is True


class TestRendering:

    def test_each_closed_item_is_reported_for_issue_closure(self, repos):
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        lines = render(_close(proj, ws))

        assert "CLOSED_ITEM=test/repo#1 branch=b1" in lines
        assert "CLOSED_ITEM=test/repo#2 branch=b2" in lines
        assert lines.index("CLOSED_ITEM=test/repo#1 branch=b1") < lines.index("CLOSED_ITEM=test/repo#2 branch=b2")


# --- #526: a real remote, with local main ahead of it ---

def _with_remote(tmp_path: Path, proj: Path) -> Path:
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    _git(proj, "remote", "add", "origin", str(bare))
    _git(proj, "push", "-q", "origin", "main")
    return bare


class TestLocalBaseAheadOfRemote:
    """Fixtures without a remote hid this: the rebase targeted the remote-tracking
    base and ignored a local base that had moved on."""

    def test_two_branches_cut_from_the_pushed_base_both_land(self, repos, tmp_path):
        proj, ws = repos
        _with_remote(tmp_path, proj)
        pre = _main(proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1"]
        assert _merge_commits(proj, pre) == 0

    def test_single_branch_lands_when_local_main_has_unpushed_commits(self, repos, tmp_path):
        proj, ws = repos
        _with_remote(tmp_path, proj)
        _branch(proj, "b1", {"one.txt": "1"})
        (proj / "local-only.txt").write_text("x")
        _git(proj, "add", ".")
        _git(proj, "commit", "-m", "feat: landed locally, not pushed Refs #9")
        pre = _main(proj)
        _queue(ws, [("test/repo#1", "b1")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1"]
        assert _git(proj, "show", "main:local-only.txt").stdout == "x"

    def test_remote_ahead_of_local_main_is_brought_in_before_landing(self, repos, tmp_path):
        proj, ws = repos
        bare = _with_remote(tmp_path, proj)
        _branch(proj, "b1", {"one.txt": "1"})
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", "--template=", str(bare), str(other)], check=True)
        (other / "remote-only.txt").write_text("r")
        _git(other, "add", ".")
        _git(other, "commit", "-m", "feat: pushed by someone else Refs #9")
        _git(other, "push", "-q", "origin", "main")
        _queue(ws, [("test/repo#1", "b1")])

        result = _close(proj, ws)

        # #730: canonical catches up with GitHub first, so the work lands on top.
        assert result.success, result.errors
        assert _git(proj, "show", "main:one.txt").stdout == "1"
        assert _git(proj, "show", "main:remote-only.txt").stdout == "r"
        assert _git(proj, "rev-parse", "main~1").stdout == _git(bare, "rev-parse", "main").stdout
        assert _merge_commits(proj, "HEAD~1") == 0

    def test_split_local_and_remote_base_is_settled_before_landing(self, repos, tmp_path):
        proj, ws = repos
        bare = _with_remote(tmp_path, proj)
        _branch(proj, "b1", {"one.txt": "1"})
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", "--template=", str(bare), str(other)], check=True)
        (other / "remote-only.txt").write_text("r")
        _git(other, "add", ".")
        _git(other, "commit", "-m", "feat: pushed by someone else Refs #9")
        _git(other, "push", "-q", "origin", "main")
        (proj / "local-only.txt").write_text("x")
        _git(proj, "add", ".")
        _git(proj, "commit", "-m", "feat: landed locally, not pushed Refs #9")
        pre = _main(proj)
        _queue(ws, [("test/repo#1", "b1")])

        result = _close(proj, ws)

        # #730: the unpublished commit goes on top of what GitHub gained, then
        # the branch lands on that. Publishing then has nothing left to rewrite,
        # so the SHA the ceremony recorded is the one that is published.
        assert result.success, result.errors
        assert pre != _git(proj, "rev-parse", "main~1").stdout.strip()
        import canonical_sync
        published = canonical_sync.publish_base(proj)
        assert published.rebased == 0
        assert result.landed[proj.name] == _main(proj)
        assert _git(proj, "show", "main:remote-only.txt").stdout == "r"
        assert _git(proj, "show", "main:local-only.txt").stdout == "x"
        assert _git(proj, "show", "main:one.txt").stdout == "1"
        assert _git(bare, "rev-parse", "main").stdout.strip() == _main(proj)
        assert _git(proj, "rev-list", "--merges", "--count", "main").stdout.strip() == "0"

    def test_the_record_of_an_earlier_landing_follows_the_rewrite(self, repos, tmp_path):
        import closure_refs
        proj, ws = repos
        bare = _with_remote(tmp_path, proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1")])
        assert _close(proj, ws).success
        first = closure_refs.closed_sha(ws, "b1")
        assert first == _main(proj)
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", "--template=", str(bare), str(other)], check=True)
        (other / "remote-only.txt").write_text("r")
        _git(other, "add", ".")
        _git(other, "commit", "-m", "feat: pushed by someone else Refs #9")
        _git(other, "push", "-q", "origin", "main")
        _branch(proj, "b2", {"two.txt": "2"})
        _queue(ws, [("test/repo#2", "b2")])

        assert _close(proj, ws).success

        moved = closure_refs.closed_sha(ws, "b1")
        assert moved != first
        assert _git(proj, "merge-base", "--is-ancestor", moved, "main", check=False).returncode == 0
        assert _git(proj, "log", "-1", "--format=%s", moved).stdout.strip() == "feat: b1 adds one.txt Refs #1"

    def test_a_landing_record_is_checked_in_the_repo_that_holds_the_commit(self, repos):
        """The workspace is a separate repo here: asking it about a project
        commit would call every landing unreachable."""
        import closure_refs
        from close import reconcile_stamps
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1")])
        result = _close(proj, ws)
        assert result.success and not any("not reachable" in w for w in result.warnings), result.warnings

        _branch(proj, "never", {"never.txt": "n"})
        stray = _git(proj, "rev-parse", "never").stdout.strip()
        for n in range(5):
            closure_refs.record(ws, f"lost-{n}", landed_sha=stray, base_branch="main")
        with patch("close.discover_repo_topology",
                   return_value=[(proj, "main", "direct", None, "origin", "")]):
            warnings = reconcile_stamps(ws)
        assert len(warnings) == 4 and "lost-0" in warnings[0] and "2 more" in warnings[-1]

    def _split(self, tmp_path, repo, name):
        """`repo` holds an unpublished commit and its remote gained another one."""
        bare = tmp_path / f"{name}.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        _git(repo, "remote", "add", "origin", str(bare))
        _git(repo, "push", "-q", "origin", "main")
        other = tmp_path / f"{name}-other"
        subprocess.run(["git", "clone", "-q", "--template=", str(bare), str(other)], check=True)
        (other / "theirs.txt").write_text("t")
        _git(other, "add", ".")
        _git(other, "commit", "-m", "feat: theirs Refs #9")
        _git(other, "push", "-q", "origin", "main")
        (repo / "edited.txt").write_text("committed")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "feat: ours Refs #9")
        (repo / "edited.txt").write_text("being edited")

    def test_uncommitted_work_in_a_repo_not_being_landed_does_not_stop_the_rest(self, repos, tmp_path):
        proj, ws = repos
        _branch(proj, "b1", {"one.txt": "1"})
        _queue(ws, [("test/repo#1", "b1")])
        self._split(tmp_path, ws, "ws")

        result = _close(proj, ws)

        assert result.success, result.errors
        assert any("workspace" in w and "GitHub" in w for w in result.warnings), result.warnings
        assert (ws / "edited.txt").read_text() == "being edited"

    def test_a_conflict_with_the_remote_stops_before_anything_lands(self, repos, tmp_path):
        proj, ws = repos
        bare = _with_remote(tmp_path, proj)
        _branch(proj, "b1", {"one.txt": "1"})
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", "--template=", str(bare), str(other)], check=True)
        (other / "same.txt").write_text("theirs")
        _git(other, "add", ".")
        _git(other, "commit", "-m", "feat: theirs Refs #9")
        _git(other, "push", "-q", "origin", "main")
        (proj / "same.txt").write_text("ours")
        _git(proj, "add", ".")
        _git(proj, "commit", "-m", "feat: ours Refs #9")
        main, tip = _main(proj), _git(proj, "rev-parse", "b1").stdout
        _queue(ws, [("test/repo#1", "b1")])

        result = _close(proj, ws)

        assert not result.success
        assert any("same.txt" in e for e in result.errors), result.errors
        assert _main(proj) == main
        assert _git(proj, "rev-parse", "b1").stdout == tip, "nothing landed, nothing stamped"


class TestLandsOnDiskOnly:
    """#515: the ceremony lands in canonical and pushes nothing; publishing is offered."""

    @pytest.fixture
    def published(self, repos, tmp_path):
        proj, ws = repos
        remote = tmp_path / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)],
                       capture_output=True, check=True)
        _git(proj, "remote", "add", "origin", str(remote))
        _git(proj, "push", "-q", "origin", "main")
        _git(proj, "fetch", "-q", "origin")
        return proj, ws, remote

    def _remote_main(self, remote: Path) -> str:
        return _git(remote, "rev-parse", "main").stdout.strip()

    def test_nothing_is_pushed_and_publishing_is_offered(self, published):
        proj, ws, remote = published
        before = self._remote_main(remote)
        _branch(proj, "issue-1-a", {"a.txt": "a", "b.txt": "b"})
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")

        result = _close(proj, ws)

        assert result.success, result.errors
        assert self._remote_main(remote) == before
        assert result.unpublished == {str(proj.resolve()): 2}
        lines = render(result)
        assert f"UNPUBLISHED={proj.resolve()} commits=2" in lines
        assert "OFFER=publish" in lines

    def test_publish_command_then_puts_it_on_the_remote(self, published):
        import canonical_sync
        proj, ws, remote = published
        _branch(proj, "issue-1-a", {"a.txt": "a"})
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")
        _close(proj, ws)

        assert canonical_sync.main(["publish", str(proj)]) == 0

        assert self._remote_main(remote) == _git(proj, "rev-parse", "main").stdout.strip()

    def test_no_offer_when_the_repo_has_no_remote(self, repos):
        proj, ws = repos
        _branch(proj, "issue-1-a", {"a.txt": "a"})
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")

        result = _close(proj, ws)

        assert result.success, result.errors
        assert "OFFER=publish" not in render(result)

    def test_reported_sha_is_the_tip_of_main(self, repos):
        """casehub-pages#666 bug 3: no commit is added to main after the landing."""
        proj, ws = repos
        _git(proj, "checkout", "-b", "issue-1-a")
        (proj / "a.txt").write_text("a")
        (proj / ".close-state").write_text("leaked\n")
        _git(proj, "add", "-A", "-f")
        _git(proj, "commit", "-m", "feat: a with a leaked lifecycle file Refs #1")
        _git(proj, "checkout", "main")
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")

        result = _close(proj, ws)

        assert result.success, result.errors
        main = _git(proj, "rev-parse", "main").stdout.strip()
        assert result.landed["project"] == main
        assert _git(proj, "ls-tree", "--name-only", "main", "--", ".close-state").stdout == ""
        assert (proj / "a.txt").exists()

    def test_unreachable_remote_still_lands_and_says_so(self, published, tmp_path):
        proj, ws, remote = published
        _git(proj, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
        _branch(proj, "issue-1-a", {"a.txt": "a"})
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")

        result = _close(proj, ws)

        assert result.success, result.errors
        assert any("could not be checked" in w for w in result.warnings), result.warnings
        assert _git(proj, "rev-parse", "main").stdout.strip() == result.landed["project"]

    def test_a_failed_landing_leaves_every_checkout_where_it_was(self, repos):
        proj, ws = repos
        _branch(proj, "issue-1-a", {"a.txt": "branch"})
        (proj / "a.txt").write_text("main")
        _git(proj, "add", ".")
        _git(proj, "commit", "-m", "feat: main changes a Refs #1")
        _git(proj, "checkout", "-b", "other-work")
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")
        squash_marker.mark(proj, "issue-1-a")

        try:
            result = _close(proj, ws)
            failed = not result.success
        except RuntimeError:
            failed = True

        assert failed
        assert _git(proj, "branch", "--show-current").stdout.strip() == "other-work"
        assert not (proj / ".git" / "rebase-merge").exists()

    def test_slot_clone_with_no_canonical_is_refused_before_anything_changes(self, repos, tmp_path):
        proj, ws = repos
        slot = tmp_path / "slot"
        slot.mkdir()
        (slot / ".slot").write_text("# Slot\n")
        clone = slot / "project"
        subprocess.run(["git", "clone", "-q", "--template=", str(proj), str(clone)],
                       capture_output=True, check=True)
        _git(clone, "remote", "remove", "origin")
        _branch(clone, "issue-1-a", {"a.txt": "a", ".close-state": "x"})
        tip = _git(clone, "rev-parse", "issue-1-a").stdout.strip()
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="issue-1-a")

        with patch("close.discover_repo_topology") as m, \
             patch("close._detect_slot_root", return_value=None):
            m.return_value = [(clone, "main", "two-hop", None, "origin", "")]
            result = close(ws)

        assert not result.success
        assert any("no `local` remote" in e for e in result.errors)
        assert _git(clone, "rev-parse", "issue-1-a").stdout.strip() == tip


import branch_base  # noqa: E402


def _stack(repo: Path, name: str, parent: str, files: dict[str, str], reviewed: bool = True) -> None:
    """Cut `name` from `parent` the way work start does, recording what it was cut from."""
    start = _git(repo, "rev-parse", parent).stdout.strip()
    _git(repo, "checkout", "-q", "-b", name, start)
    branch_base.record(repo, name, start, "" if parent == "main" else parent)
    for fname, content in files.items():
        (repo / fname).write_text(content)
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", f"feat: {name} adds {fname} Refs #1")
    if reviewed:
        squash_marker.mark(repo, name)
    _git(repo, "checkout", "-q", "main")


def _squash_in_place(repo: Path, name: str, onto: str, message: str) -> None:
    """What a squash review leaves: one commit, same branch name, same base."""
    _git(repo, "checkout", "-q", name)
    _git(repo, "reset", "-q", "--soft", onto)
    _git(repo, "commit", "-q", "-m", message)
    squash_marker.mark(repo, name)
    _git(repo, "checkout", "-q", "main")


class TestStackedBranches:
    """#539: order comes from what each branch was cut from, not from the queue;
    a branch lands only its own commits."""

    def test_stacked_items_land_in_order_with_each_commit_once(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _stack(proj, "b3", "b2", {"three.txt": "3"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2"), ("test/repo#3", "b3")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1",
                                        "feat: b3 adds three.txt Refs #1"]
        assert _merge_commits(proj, pre) == 0
        assert result.closed_items == ["test/repo#1", "test/repo#2", "test/repo#3"]

    def test_order_comes_from_the_records_when_the_queue_is_in_another_order(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _stack(proj, "b3", "b2", {"three.txt": "3"})
        _queue(ws, [("test/repo#3", "b3"), ("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert result.closed_items == ["test/repo#1", "test/repo#2", "test/repo#3"]
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1",
                                        "feat: b3 adds three.txt Refs #1"]

    def test_parent_squashed_after_the_child_was_stacked(self, repos):
        """The usual case at wrap: each branch is squashed, so the child still sits on
        the parent's old commits. Only the child's own commits are replayed."""
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1", "shared.txt": "from b1"})
        _stack(proj, "b2", "b1", {"shared.txt": "from b1, then b2"})
        _squash_in_place(proj, "b1", "main", "feat: b1 squashed Refs #1")
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 squashed Refs #1",
                                        "feat: b2 adds shared.txt Refs #1"]
        assert _git(proj, "show", "main:shared.txt").stdout == "from b1, then b2"
        assert _git(proj, "show", "main:one.txt").stdout == "1"
        assert _merge_commits(proj, pre) == 0

    def test_parent_that_changed_a_file_twice_then_was_squashed(self, repos):
        """Replaying the parent's old commits onto its squashed form conflicts here: the
        first old commit sets the file to a value the squash has already moved past.
        Landing only the child's own commits never replays them."""
        proj, ws = repos
        pre = _main(proj)
        _git(proj, "checkout", "-q", "-b", "b1")
        branch_base.record(proj, "b1", pre, "")
        for text in ("first draft", "second draft"):
            (proj / "shared.txt").write_text(text)
            _git(proj, "add", ".")
            _git(proj, "commit", "-q", "-m", f"feat: b1 writes {text} Refs #1")
        _git(proj, "checkout", "-q", "main")
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _squash_in_place(proj, "b1", "main", "feat: b1 squashed Refs #1")
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 squashed Refs #1",
                                        "feat: b2 adds two.txt Refs #1"]
        assert _git(proj, "show", "main:shared.txt").stdout == "second draft"
        assert not (proj / ".git" / "rebase-merge").exists()

    def test_child_squashed_too(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        b1_tip = _git(proj, "rev-parse", "b1").stdout.strip()
        _stack(proj, "b2", "b1", {"two.txt": "2", "three.txt": "3"}, reviewed=False)
        _squash_in_place(proj, "b2", b1_tip, "feat: b2 squashed Refs #1")
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1", "feat: b2 squashed Refs #1"]

    def test_squash_review_counts_only_the_branchs_own_commits(self, repos):
        proj, ws = repos
        _stack(proj, "b1", "main", {"one.txt": "1", "uno.txt": "1"})          # 2 commits, reviewed
        _stack(proj, "b2", "b1", {"two.txt": "2"}, reviewed=False)            # 1 own commit
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, (result.errors, result.squash_review)

    def test_child_of_an_unlanded_branch_outside_the_batch_is_refused(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _queue(ws, [("test/repo#2", "b2")])                       # b1 is not in the queue at all

        result = _close(proj, ws)

        assert not result.success
        assert "stacked on b1" in result.errors[0] and "has not landed" in result.errors[0]
        assert _main(proj) == pre

    def test_child_lands_alone_once_its_parent_has_landed(self, repos):
        proj, ws = repos
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "")], active="test/repo#1", branch="b1")
        _git(proj, "checkout", "-q", "b1")
        assert _close(proj, ws).success
        pre = _main(proj)
        _queue(ws, [("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b2 adds two.txt Refs #1"]

    def test_record_the_branch_no_longer_sits_on_is_refused(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _git(proj, "checkout", "-q", "b2")
        _git(proj, "rebase", "-q", "--onto", "main", "b1")       # rebuilt by hand, record untouched
        _git(proj, "checkout", "-q", "main")
        _queue(ws, [("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert not result.success
        assert "no longer sits on the commit it was recorded as cut from" in result.errors[0]
        assert _main(proj) == pre

    def test_repos_that_disagree_about_the_order_stop_the_ceremony(self, repos):
        proj, ws = repos
        pre_proj, pre_ws = _main(proj), _main(ws)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _stack(ws, "b2", "main", {"notes-two.md": "2"})
        _stack(ws, "b1", "b2", {"notes-one.md": "1"})            # the other way round
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        result = _close(proj, ws)

        assert not result.success
        assert "disagree about the order" in result.errors[0]
        assert (_main(proj), _main(ws)) == (pre_proj, pre_ws)

    def test_unrecorded_branches_are_ordered_by_ancestry(self, repos):
        """Branches cut before records existed: the one inside the other's history lands first."""
        proj, ws = repos
        pre = _main(proj)
        _branch(proj, "b1", {"one.txt": "1"})
        _branch(proj, "b2", {"two.txt": "2"}, start="b1")
        _queue(ws, [("test/repo#2", "b2"), ("test/repo#1", "b1")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert result.closed_items == ["test/repo#1", "test/repo#2"]
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1"]

    def test_unrelated_branches_keep_queue_order(self, repos):
        proj, ws = repos
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "main", {"two.txt": "2"})
        _queue(ws, [("test/repo#2", "b2"), ("test/repo#1", "b1")])

        result = _close(proj, ws)

        assert result.success, result.errors
        assert result.closed_items == ["test/repo#2", "test/repo#1"]

    def test_the_record_is_cleared_once_the_branch_has_landed(self, repos):
        proj, ws = repos
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2")])

        assert _close(proj, ws).success

        assert _git(proj, "for-each-ref", "refs/soredium").stdout == ""


def _close_done_only(proj: Path, ws: Path):
    with patch("close.discover_repo_topology") as m, \
         patch("close._detect_slot_root", return_value=None):
        m.return_value = [(proj, "main", "direct", None, "origin", ""),
                          (ws, "main", "direct", None, "origin", "")]
        return close(ws, land_active=False)


class TestWorkEndAtIntervals:
    """#571: run part-way through the queue, the ceremony lands what is done and
    leaves an unfinished active item alone."""

    def _two_done_and_one_in_progress(self, proj, ws):
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _stack(proj, "b2", "b1", {"two.txt": "2"})
        _stack(proj, "b3", "b2", {"three.txt": "3"})
        _git(proj, "checkout", "-q", "b3")
        _queue(ws, [("test/repo#1", "b1"), ("test/repo#2", "b2"), ("test/repo#3", "")], active="test/repo#3", branch="b3")

    def test_done_items_land_and_the_active_item_does_not(self, repos):
        proj, ws = repos
        pre = _main(proj)
        self._two_done_and_one_in_progress(proj, ws)
        active_tip = _git(proj, "rev-parse", "b3").stdout.strip()

        result = _close_done_only(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, pre) == ["feat: b1 adds one.txt Refs #1",
                                        "feat: b2 adds two.txt Refs #1"]
        assert result.closed_items == ["test/repo#1", "test/repo#2"]
        assert _git(proj, "show", "main:three.txt", check=False).returncode != 0
        assert _git(proj, "rev-parse", "b3").stdout.strip() == active_tip
        assert not _tip_message(proj, "b3").startswith("chore: branch closed")

    def test_the_active_item_stays_active_on_its_branch(self, repos):
        proj, ws = repos
        self._two_done_and_one_in_progress(proj, ws)

        _close_done_only(proj, ws)

        state = _state(ws)
        assert state["test/repo#1"][0] and state["test/repo#2"][0]
        assert state["test/repo#3"] == (False, True, "")
        queue = read_queue(ws)
        assert queue.state.get("status", "") == "active" and queue.state.get("branch", "") == "b3"
        assert _git(proj, "branch", "--show-current").stdout.strip() == "b3"

    def test_a_failing_stamp_check_does_not_hide_what_landed(self, repos, monkeypatch):
        import close as module
        proj, ws = repos
        self._two_done_and_one_in_progress(proj, ws)
        def slow(workspace):
            raise subprocess.TimeoutExpired("git", 120)
        monkeypatch.setattr(module, "repair_stamps", slow)

        result = _close_done_only(proj, ws)

        assert result.success and len(result.closed_items) == 2, result.errors
        assert any("closure records were not checked" in w for w in result.warnings)

    def test_a_done_item_s_own_checkout_still_goes_to_the_base_branch(self, repos):
        """Only the branch of the item left out is kept checked out (#737)."""
        proj, ws = repos
        self._two_done_and_one_in_progress(proj, ws)
        _git(proj, "checkout", "-q", "b2")

        _close_done_only(proj, ws)

        assert _git(proj, "branch", "--show-current").stdout.strip() == "main"

    def test_the_active_item_lands_later_with_only_its_own_commit(self, repos):
        proj, ws = repos
        pre = _main(proj)
        self._two_done_and_one_in_progress(proj, ws)
        _close_done_only(proj, ws)
        after_interval = _main(proj)

        result = _close(proj, ws)

        assert result.success, result.errors
        assert _subjects(proj, after_interval) == ["feat: b3 adds three.txt Refs #1"]
        assert _subjects(proj, pre).count("feat: b1 adds one.txt Refs #1") == 1
        assert _merge_commits(proj, pre) == 0
        assert result.closed_items == ["test/repo#3"]

    def test_nothing_done_and_active_left_out_lands_nothing(self, repos):
        proj, ws = repos
        pre = _main(proj)
        _stack(proj, "b1", "main", {"one.txt": "1"})
        _git(proj, "checkout", "-q", "b1")
        _queue(ws, [("test/repo#1", "")], active="test/repo#1", branch="b1")

        result = _close_done_only(proj, ws)

        assert not result.success
        assert "nothing to land" in result.errors[0]
        assert _main(proj) == pre
        assert _state(ws)["test/repo#1"] == (False, True, "")

    def test_default_still_lands_the_active_item(self, repos):
        proj, ws = repos
        self._two_done_and_one_in_progress(proj, ws)
        result = _close(proj, ws)
        assert result.success and result.closed_items == ["test/repo#1", "test/repo#2", "test/repo#3"]


class TestSlotCoordinationBranch:
    """#655: a done item whose branch exists only in the slot root (coordination
    branch) should complete without landing, not error."""

    def test_done_item_with_coordination_only_branch_succeeds(self, repos):
        """When a sub-project's done_branch exists in the slot root but not in
        project repos, the ceremony completes that item without landing it."""
        proj, ws = repos
        slot_root = ws.parent / "slot"
        _init_repo(slot_root)
        (slot_root / ".slot").write_text("# Slot\n")

        _branch(slot_root, "issue-1022-runtime-statement-match",
                {"notes.md": "coordination"}, reviewed=True)

        _queue(ws, [("test/repo#1022", "issue-1022-runtime-statement-match")],
               active="", branch="")

        with patch("close.discover_repo_topology") as m, \
             patch("close._detect_slot_root", return_value=slot_root), \
             patch("close._slot_dir_of", return_value=slot_root):
            m.return_value = [(proj, "main", "direct", None, "origin", "")]
            result = close(ws, land_active=False)

        assert result.success, f"ceremony failed: {result.errors}"
        assert "test/repo#1022" in result.closed_items

    @pytest.mark.parametrize("evidence", ["base record", "renamed", "deleted"])
    def test_a_branch_that_was_in_a_project_is_not_coordination(self, repos, evidence):
        """Every item gets a branch in the slot root. When the project's own is gone,
        its work would be closed without being landed."""
        proj, ws = repos
        slot_root = ws.parent / "slot"
        _init_repo(slot_root)
        (slot_root / ".slot").write_text("# Slot\n")
        _branch(slot_root, "issue-5-x", {"notes.md": "n"}, reviewed=True)
        if evidence == "base record":
            branch_base.record(proj, "issue-5-x", _git(proj, "rev-parse", "main").stdout.strip())
        else:
            _branch(proj, "issue-5-x", {"work.py": "x"}, reviewed=True)
            branch_base.clear(proj, "issue-5-x")
            change = ("-m", "issue-5-x", "issue-5-y") if evidence == "renamed" else ("-D", "issue-5-x")
            _git(proj, "branch", *change)
        _queue(ws, [("test/repo#5", "issue-5-x")], active="", branch="")

        with patch("close.discover_repo_topology") as m, \
             patch("close._detect_slot_root", return_value=slot_root), \
             patch("close._slot_dir_of", return_value=slot_root):
            m.return_value = [(proj, "main", "direct", None, "origin", "")]
            result = close(ws, land_active=False)

        assert not result.success and not result.closed_items
        assert any("renamed or deleted" in e for e in result.errors), result.errors

    def test_done_item_with_truly_missing_branch_still_errors(self, repos):
        """When a done item's branch exists nowhere — not in project repos and
        not in the slot root — the ceremony still errors."""
        proj, ws = repos
        slot_root = ws.parent / "slot"
        _init_repo(slot_root)
        (slot_root / ".slot").write_text("# Slot\n")

        _queue(ws, [("test/repo#99", "branch-that-exists-nowhere")],
               active="", branch="")

        with patch("close.discover_repo_topology") as m, \
             patch("close._detect_slot_root", return_value=slot_root), \
             patch("close._slot_dir_of", return_value=slot_root):
            m.return_value = [(proj, "main", "direct", None, "origin", "")]
            result = close(ws, land_active=False)

        assert not result.success
        assert any("exists in no repo" in e for e in result.errors)


class TestActiveItemNeverBranched:
    """#663: when the active item was never branched (create_branches failed),
    the ceremony must not discover branches from other items via slot repo
    checkout state."""

    @pytest.fixture
    def slot(self, tmp_path):
        """A slot with a project repo (clone of canonical) and a workspace repo.

        The project repo is cloned from canonical so they share history and
        canonical_sync can land branches.
        """
        canonical = _init_repo(tmp_path / "canonical")
        slot_root = tmp_path / "slot"
        slot_root.mkdir()
        (slot_root / ".slot").write_text("# Slot\n")
        subprocess.run(["git", "clone", "-q", "--template=",
                         str(canonical), str(slot_root / "project")],
                        capture_output=True, check=True)
        proj = slot_root / "project"
        _git(proj, "remote", "rename", "origin", "local")
        ws = _init_repo(slot_root / "workspace")
        (ws / ".workspace").write_text("")
        (ws / "proj").symlink_to(proj)
        _git(ws, "add", ".")
        _git(ws, "commit", "-m", "workspace init")
        return proj, ws, slot_root

    def _close_slot(self, proj, ws, slot_root):
        with patch("close.discover_repo_topology") as m, \
             patch("close._detect_slot_root", return_value=slot_root), \
             patch("close._slot_dir_of", return_value=slot_root):
            m.return_value = [(proj, "main", "two-hop", slot_root.parent / "canonical",
                               "origin", "")]
            return close(ws)

    def test_slot_repo_checkout_not_attributed_to_unbranched_active_item(self, slot):
        """Bug: in a slot, a pushed-down item's branch leaks into the active
        entry via slot repo checkout discovery. The ceremony then lands it
        under the active item's issue, closing the wrong issue."""
        proj, ws, slot_root = slot
        pre = _main(proj)
        _branch(proj, "branch-a", {"one.txt": "1"})
        _git(proj, "checkout", "branch-a")

        # A is pushed down (open, NOT done), B is active but never branched
        _queue(ws, [("test/repo#2", ""), ("test/repo#1", "")],
               active="test/repo#2", branch="")

        result = self._close_slot(proj, ws, slot_root)

        assert _main(proj) == pre, "nothing should have landed"
        assert "test/repo#2" not in result.closed_items, (
            "the active item should not be closed — it was never branched")
        assert "test/repo#1" not in result.closed_items, (
            "the pushed-down item should not be closed either")

    def test_done_item_lands_while_active_unbranched_in_slot(self, slot):
        """The done_branches filter correctly prevents the done item's branch
        from leaking into the active entry — even in a slot."""
        proj, ws, slot_root = slot
        pre = _main(proj)
        _branch(proj, "branch-a", {"one.txt": "1"})
        _git(proj, "checkout", "branch-a")

        # A is done on branch-a, B is active but never branched
        _queue(ws, [("test/repo#1", "branch-a"), ("test/repo#2", "")],
               active="test/repo#2", branch="")

        result = self._close_slot(proj, ws, slot_root)

        assert result.success, result.errors
        assert result.closed_items == ["test/repo#1"]
        assert _state(ws)["test/repo#2"] == (False, True, "")

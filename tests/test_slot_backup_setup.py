"""scripts/slot_backup_setup.py: take existing slots off the old hook and off GitHub remotes."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import slot_backup_setup as setup  # noqa: E402


def g(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def init(path: Path) -> Path:
    path.mkdir(parents=True)
    g(path, "init", "-q", "-b", "main")
    g(path, "-c", "user.name=T", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    return path


def hook(clone: Path) -> Path:
    return clone / ".git" / "hooks" / "post-commit"


@pytest.fixture
def family(tmp_path):
    root = tmp_path / "family"
    canon = init(root / "engine")
    slot = root / "slots" / "7"
    slot.mkdir(parents=True)
    (slot / ".slot").write_text("# Slot 7\n")

    def clone(name: str, local: bool = True) -> Path:
        dest = slot / name
        subprocess.run(["git", "clone", "-q", str(canon), str(dest)], capture_output=True, check=True)
        if local:
            g(dest, "remote", "rename", "origin", "local")
        else:
            g(dest, "remote", "remove", "origin")
        return dest

    return root, clone


def lines(capsys) -> list[str]:
    return capsys.readouterr().out.splitlines()


BACKUP_HOOK = ("#!/bin/sh\n"
               "# soredium slot backup hook: canonical takes a copy of every commit.\n"
               "python3 '/h/.claude/skills/project/canonical_sync.py' backup "
               "\"$(git rev-parse --show-toplevel)\" offsite=yes >/dev/null\n")


class TestHooks:
    @pytest.fixture(autouse=True)
    def store(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOREDIUM_AREAS_ROOT", str(tmp_path))
        monkeypatch.setenv("SOREDIUM_AREA_STORE", str(tmp_path / "store.git"))
        monkeypatch.setattr(setup.area_backup, "timer_is_loaded", lambda: True)

    def test_dry_run_reports_and_changes_nothing(self, family, capsys):
        root, clone = family
        old = clone("old")
        hook(old).write_text(BACKUP_HOOK)

        assert setup.main(["hooks", str(root)]) == 0

        assert lines(capsys)[:2] == ["MODE=dry-run", "REMOVE=slots/7/old"]
        assert hook(old).read_text() == BACKUP_HOOK

    def test_apply_removes_both_soredium_hooks_everywhere_and_nothing_else(self, family, capsys):
        root, clone = family
        backup, push, custom, near = clone("a"), clone("b"), clone("c"), clone("d")
        permanent = init(root / "clone" / "engine" / "engine")
        archived = init(root / "slots" / "attic" / "3" / "engine")
        for repo in (backup, permanent, archived):
            hook(repo).write_text(BACKUP_HOOK)
        hook(push).write_text(setup.PUSH_HOOK)
        hook(custom).write_text("#!/bin/sh\necho mine\n")
        hook(near).write_text(BACKUP_HOOK + "echo mine too\n")
        marker = backup / ".git" / "soredium-backup-failed"
        marker.write_text("old failure\n")
        setup.area_backup.run()

        assert setup.main(["hooks", str(root), "--apply"]) == 0

        for repo in (backup, push, permanent, archived):
            assert not hook(repo).exists(), repo
        assert not marker.exists()
        assert hook(custom).read_text() == "#!/bin/sh\necho mine\n"
        assert hook(near).read_text().endswith("echo mine too\n")
        assert lines(capsys)[-1] == "SUMMARY=CUSTOM_LEFT:2, REMOVED:4"

    def test_no_hook_is_removed_before_the_timer_has_run(self, family, capsys):
        root, clone = family
        repo = clone("a")
        hook(repo).write_text(BACKUP_HOOK)
        assert setup.main(["hooks", str(root), "--apply"]) == 1
        assert "ERROR=backup_timer_not_running" in lines(capsys)
        assert hook(repo).exists()

    def test_a_run_by_hand_is_not_the_timer(self, family, capsys, monkeypatch):
        root, clone = family
        repo = clone("a")
        hook(repo).write_text(BACKUP_HOOK)
        setup.area_backup.run()
        monkeypatch.setattr(setup.area_backup, "timer_is_loaded", lambda: False)
        assert setup.main(["hooks", str(root), "--apply"]) == 1
        assert hook(repo).exists()

    def test_a_repo_the_store_could_not_copy_keeps_its_hook(self, family, capsys):
        root, clone = family
        # With a left-out parent of its own: one the store holds already, such as an
        # identical first commit made in the same second, would let git copy it.
        other = init(root / "other")
        for message in ("left out of the clone", "in the clone"):
            g(other, "-c", "user.name=T", "-c", "user.email=t@t",
              "commit", "-q", "--allow-empty", "-m", message)
        good, shallow = clone("good"), root / "slots" / "7" / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth=1", f"file://{root / 'other'}", str(shallow)],
                       capture_output=True, check=True)
        for repo in (good, shallow):
            hook(repo).write_text(BACKUP_HOOK)
        setup.area_backup.run()

        assert setup.main(["hooks", str(root), "--apply"]) == 0

        out = lines(capsys)
        assert "KEPT_NO_BACKUP=slots/7/shallow" in out and "REMOVED=slots/7/good" in out
        assert hook(shallow).exists() and not hook(good).exists()


class TestDetach:
    """Existing slot clones lose their GitHub remotes, after their branches are safely copied."""

    @pytest.fixture(autouse=True)
    def store(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SOREDIUM_AREAS_ROOT", str(tmp_path))
        monkeypatch.setenv("SOREDIUM_AREA_STORE", str(tmp_path / "store.git"))
        self.copies = tmp_path / "store.git"

    def _slot(self, tmp_path):
        root = tmp_path / "family"
        canon = init(root / "engine")
        slot = root / "slots" / "7"
        slot.mkdir(parents=True)
        (slot / ".slot").write_text("# Slot 7\n")
        clone = slot / "engine"
        subprocess.run(["git", "clone", "-q", str(canon), str(clone)], capture_output=True, check=True)
        g(clone, "config", "user.name", "T")
        g(clone, "config", "user.email", "t@t")
        g(clone, "remote", "rename", "origin", "local")
        g(clone, "remote", "add", "origin", "https://tok3n@github.com/me/engine.git")
        g(clone, "remote", "add", "upstream", "https://github.com/org/engine.git")
        g(clone, "checkout", "-q", "-b", "issue-1")
        (clone / "work.txt").write_text("work\n")
        g(clone, "add", ".")
        g(clone, "commit", "-q", "-m", "feat: work")
        return root, canon, clone

    def test_dry_run_lists_and_changes_nothing(self, tmp_path, capsys):
        root, canon, clone = self._slot(tmp_path)

        assert setup.main(["detach", str(root)]) == 0

        out = capsys.readouterr().out
        assert "DETACH=7/engine remove origin; remove upstream branches=2" in out
        assert "tok3n" not in out
        assert sorted(g(clone, "remote").split()) == ["local", "origin", "upstream"]

    def test_apply_backs_up_every_branch_then_removes_the_remotes(self, tmp_path, capsys):
        root, canon, clone = self._slot(tmp_path)
        tip = g(clone, "rev-parse", "issue-1")

        assert setup.main(["detach", str(root), "--apply"]) == 0

        assert g(clone, "remote").split() == ["local"]
        kept = "refs/areas/family/slots/7/engine"
        assert g(self.copies, "rev-parse", f"{kept}/issue-1/tip") == tip
        assert g(self.copies, "rev-parse", f"{kept}/main/tip") == g(clone, "rev-parse", "main")
        assert g(clone, "rev-parse", "issue-1") == tip                  # the work is untouched
        assert g(clone, "rev-parse", "--abbrev-ref", "main@{upstream}") == "local/main"
        assert "DETACHED=7/engine" in capsys.readouterr().out

    def test_nothing_is_removed_when_a_branch_cannot_be_backed_up(self, tmp_path, capsys, monkeypatch):
        root, canon, clone = self._slot(tmp_path)

        monkeypatch.setattr(setup.area_backup, "_fetch", lambda *a: "disk full")

        setup.main(["detach", str(root), "--apply"])

        assert sorted(g(clone, "remote").split()) == ["local", "origin", "upstream"]
        assert "BACKUP_FAILED=7/engine" in capsys.readouterr().out

    def test_origin_that_is_the_canonical_path_becomes_local(self, tmp_path, capsys):
        root = tmp_path / "family"
        canon = init(root / "wsp-notes")
        slot = root / "slots" / "7"
        slot.mkdir(parents=True)
        clone = slot / "wsp-notes"
        subprocess.run(["git", "clone", "-q", str(canon), str(clone)], capture_output=True, check=True)

        setup.main(["detach", str(root), "--apply"])

        assert g(clone, "remote").split() == ["local"]
        assert Path(g(clone, "remote", "get-url", "local")).resolve() == canon.resolve()
        assert "DETACHED=7/wsp-notes rename origin->local" in capsys.readouterr().out

    def test_non_github_remotes_and_local_paths_are_kept(self, tmp_path, capsys):
        root, canon, clone = self._slot(tmp_path)
        g(clone, "remote", "add", "hub", "isx://hub/home/agent/engine")
        g(clone, "remote", "add", "sibling", str(canon))

        setup.main(["detach", str(root), "--apply"])

        assert sorted(g(clone, "remote").split()) == ["hub", "local", "sibling"]

    def test_clone_with_no_way_to_name_canonical_is_left_alone(self, tmp_path, capsys):
        root, canon, clone = self._slot(tmp_path)
        g(clone, "remote", "remove", "local")

        setup.main(["detach", str(root), "--apply"])

        assert sorted(g(clone, "remote").split()) == ["origin", "upstream"]
        assert "NO_CANONICAL=7/engine" in capsys.readouterr().out

    def test_running_again_finds_nothing_to_do(self, tmp_path, capsys):
        root, canon, clone = self._slot(tmp_path)
        setup.main(["detach", str(root), "--apply"])
        capsys.readouterr()
        setup.main(["detach", str(root), "--apply"])
        assert capsys.readouterr().out.splitlines()[-1] == "SUMMARY=OK:1"


def test_usage_error():
    assert setup.main(["hooks"]) == 2

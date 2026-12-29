"""Tests for scripts/purge_archived_build_outputs.py — retroactive cleanup of attic slots.

Safety-critical: the attic was once accidentally deleted. Every test verifies
that only _REGENERABLE_DIRS are removed and nothing else is touched.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "work-slot"))
sys.path.insert(0, str(ROOT / "project"))

SCRIPT = ROOT / "scripts" / "purge_archived_build_outputs.py"


def _make_attic(tmp_path, slot_num=42):
    """Create a realistic archived slot in an attic."""
    family = tmp_path / "family"
    attic = family / "slots" / "attic" / str(slot_num)
    repo = attic / "myproject"
    repo.mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / "pom.xml").write_text("<project/>")
    (repo / "src").mkdir()
    (repo / "src" / "Main.java").write_text("class Main {}")
    return family, attic, repo


def _run(family, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(family), *args],
        capture_output=True, text=True,
    )


class TestDryRunIsDefault:
    """The script must report but NOT delete unless --apply is passed."""

    def test_dry_run_does_not_delete(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        nm = repo / "node_modules"
        nm.mkdir()
        (nm / "lodash").mkdir()
        (nm / "lodash" / "index.js").write_text("module.exports = {}")

        result = _run(family)
        assert result.returncode == 0
        assert nm.exists(), "dry run must NOT delete anything"
        assert "node_modules" in result.stdout
        assert "DRY_RUN" in result.stdout

    def test_apply_deletes(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        nm = repo / "node_modules"
        nm.mkdir()
        (nm / "lodash").mkdir()
        (nm / "lodash" / "index.js").write_text("module.exports = {}")

        result = _run(family, "--apply")
        assert result.returncode == 0
        assert not nm.exists(), "apply must delete regenerable dirs"
        assert "PURGED" in result.stdout


class TestOnlyRegenerableDirsRemoved:
    """Nothing outside _REGENERABLE_DIRS is ever touched."""

    def test_source_code_untouched(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        (repo / "node_modules").mkdir()
        (repo / "target").mkdir()

        _run(family, "--apply")
        assert (repo / "src" / "Main.java").exists()
        assert (repo / "pom.xml").exists()
        assert (repo / ".git").exists()

    def test_non_regenerable_dirs_untouched(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        custom = repo / "my-data"
        custom.mkdir()
        (custom / "important.txt").write_text("keep this")
        (repo / "node_modules").mkdir()

        _run(family, "--apply")
        assert custom.exists()
        assert (custom / "important.txt").read_text() == "keep this"

    def test_slot_file_untouched(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        slot_file = attic / ".slot"
        slot_file.write_text("# Slot 42\n")
        (repo / "build").mkdir()

        _run(family, "--apply")
        assert slot_file.exists()
        assert slot_file.read_text() == "# Slot 42\n"


class TestAllRegenerableDirsCleaned:
    """Every directory in _REGENERABLE_DIRS is removed."""

    def test_all_types_removed(self, tmp_path):
        from slot_core import _REGENERABLE_DIRS
        family, attic, repo = _make_attic(tmp_path)
        for name in _REGENERABLE_DIRS:
            d = repo / name
            d.mkdir(exist_ok=True)
            (d / "dummy.txt").write_text("x")

        _run(family, "--apply")
        for name in _REGENERABLE_DIRS:
            assert not (repo / name).exists(), f"{name} should have been removed"

    def test_m2_at_slot_root_removed(self, tmp_path):
        """Some slots have .m2 at the slot root, not inside a repo."""
        family, attic, repo = _make_attic(tmp_path)
        m2 = attic / ".m2"
        m2.mkdir()
        (m2 / "repository").mkdir()
        (m2 / "repository" / "junit.jar").write_text("fake jar")

        _run(family, "--apply")
        assert not m2.exists()


class TestMavenTargetSafety:
    """Maven target/ with tracked files is left in place."""

    def test_target_with_tracked_files_preserved(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        target = repo / "target"
        target.mkdir()
        (target / "classes").mkdir()
        subprocess.run(["git", "-C", str(repo), "init"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], capture_output=True)
        (target / "tracked.txt").write_text("tracked")
        subprocess.run(["git", "-C", str(repo), "add", "target/tracked.txt"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], capture_output=True)

        _run(family, "--apply")
        assert target.exists(), "target/ with tracked files must be preserved"


class TestSymlinkSafety:
    """Symlinked regenerable dirs are unlinked, not followed."""

    def test_symlink_unlinked_not_followed(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        real_nm = tmp_path / "real_node_modules"
        real_nm.mkdir()
        (real_nm / "pkg.json").write_text("{}")
        (repo / "node_modules").symlink_to(real_nm)

        _run(family, "--apply")
        assert not (repo / "node_modules").exists(), "symlink should be removed"
        assert real_nm.exists(), "symlink target must NOT be deleted"
        assert (real_nm / "pkg.json").exists()


class TestMultipleSlots:
    """Script processes all archived slots, not just one."""

    def test_multiple_slots_cleaned(self, tmp_path):
        family = tmp_path / "family"
        for n in (10, 20, 30):
            attic = family / "slots" / "attic" / str(n)
            repo = attic / "repo"
            repo.mkdir(parents=True)
            (repo / ".git").mkdir()
            (repo / "node_modules").mkdir()
            (repo / "node_modules" / "x.js").write_text("x")

        result = _run(family, "--apply")
        assert result.returncode == 0
        for n in (10, 20, 30):
            nm = family / "slots" / "attic" / str(n) / "repo" / "node_modules"
            assert not nm.exists(), f"slot {n} node_modules should be removed"


class TestReporting:
    """The script reports what it found and freed."""

    def test_reports_space_freed(self, tmp_path):
        family, attic, repo = _make_attic(tmp_path)
        nm = repo / "node_modules"
        nm.mkdir()
        (nm / "big.js").write_text("x" * 10000)

        result = _run(family)
        assert "WOULD_REMOVE" in result.stdout or "TOTAL" in result.stdout

    def test_empty_attic_reports_nothing(self, tmp_path):
        family = tmp_path / "family"
        attic = family / "slots" / "attic"
        attic.mkdir(parents=True)

        result = _run(family)
        assert result.returncode == 0

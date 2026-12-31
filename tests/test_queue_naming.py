"""The queue file is `.plan`; docs must not name the older `.queue` (#574, #721).

The file was `.queue` for a while and was renamed back. A handler or skill that
still says `.queue` sends a session looking for a file that does not exist, or
has it write one that nothing reads.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

HANDLER_DIRS = [
    REPO / "work" / "handlers",
]

SKILL_DOCS = [
    REPO / "work" / "SKILL.md",
    REPO / "work-start" / "SKILL.md",
    REPO / "work-end" / "SKILL.md",
    REPO / "work-pause" / "SKILL.md",
    REPO / "work-resume" / "SKILL.md",
    REPO / "executing-plans" / "SKILL.md",
    REPO / "writing-plans" / "SKILL.md",
    REPO / "work-slot" / "SKILL.md",
    REPO / "handover" / "SKILL.md",
]

OLD_NAME = re.compile(r"(?<![\w*])\.queue\b")


def _collect_files():
    files = []
    for d in HANDLER_DIRS:
        if d.exists():
            files.extend(d.glob("*.md"))
    for f in SKILL_DOCS:
        if f.exists():
            files.append(f)
    return files


def _find_stale_refs(path: Path) -> list[tuple[int, str]]:
    hits = []
    for i, line in enumerate(path.read_text().splitlines(), 1):
        if OLD_NAME.search(line):
            hits.append((i, line.strip()))
    return hits


@pytest.mark.parametrize("path", _collect_files(), ids=lambda p: str(p.relative_to(REPO)))
def test_no_doc_names_the_old_queue_file(path):
    hits = _find_stale_refs(path)
    if hits:
        detail = "\n".join(f"  line {n}: {text}" for n, text in hits)
        pytest.fail(
            f"{path.relative_to(REPO)} names the old queue file "
            f"(it is .plan):\n{detail}"
        )

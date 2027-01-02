#!/usr/bin/env python3
"""
Check whether the issue(s) being started are already active elsewhere.

Extracted from scaffold.py (#659) so that duplicate detection is independent
from queue activation and .plan header updates.  When this step fails and the
user overrides it, the scaffold step still runs normally.

Usage:
    python3 duplicate_check.py covers=<N,M,...> issue-repo=<owner/repo>

Output (KEY=value lines):
    DUPLICATE_CONFLICT=...   (one per active conflict)
    DUPLICATE=yes            (if any conflict found)
    HINT=...                 (override instruction)
    CHECKED=yes              (if check ran without conflicts)
    SKIPPED=yes              (if worklog unavailable)

Exit codes:
    0  no conflicts (or worklog unavailable — silent pass)
    1  duplicate conflict detected
"""

import sys
from pathlib import Path

_project_dir = str(Path(__file__).resolve().parent.parent / "project")
if _project_dir not in sys.path:
    sys.path.insert(0, _project_dir)
for _lib in (Path.home() / ".claude" / "lib", Path(__file__).resolve().parent.parent / "scripts"):
    if (_lib / "worklog.py").is_file():
        sys.path.insert(0, str(_lib))
        break
try:
    import worklog as _wl
except ImportError:
    _wl = None

from plan_io import parse_covers


def parse_args(args: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for arg in args:
        if "=" in arg:
            k, _, v = arg.partition("=")
            result[k.strip()] = v.strip()
    return result


def main() -> int:
    params = parse_args(sys.argv[1:])
    covers = params.get("covers", "")
    issue_repo = params.get("issue-repo", "")

    if not covers or not issue_repo or not _wl:
        print("SKIPPED=yes")
        return 0

    try:
        import os as _os
        _db = _os.environ.get("WORKLOG_DB")
        _conn = _wl.connect(_db) if _db else _wl.connect()
        for n in parse_covers(covers):
            active = _wl.check_active_work(_conn, n, issue_repo)
            if active:
                for item in active:
                    print(f"DUPLICATE_CONFLICT=#{n} active on {item['branch']} ({item['location']}) at {item['repo_path']}")
                print("DUPLICATE=yes")
                print("HINT=skip this step to override (step_done=duplicate_check outcome=skipped)")
                _conn.close()
                return 1
        _conn.close()
    except Exception:
        print("SKIPPED=yes")
        return 0

    print("CHECKED=yes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

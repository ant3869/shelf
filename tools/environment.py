"""Record the interpreter, SQLite and locked dependency versions this build was verified against."""
from __future__ import annotations

import platform
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
WAL_FIXED_SQLITE = (3, 51, 3)


def main() -> None:
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze", "--exclude-editable"],
                            capture_output=True, text=True, check=True).stdout
    (PROJECT / "requirements.lock").write_text(freeze, encoding="utf-8")
    sqlite_ok = sqlite3.sqlite_version_info >= WAL_FIXED_SQLITE
    record = f"""# Build environment

Recorded {date.today().isoformat()} by `tools/environment.py`.

| Item | Value |
|---|---|
| Python | {platform.python_version()} ({platform.python_implementation()}, {platform.architecture()[0]}) |
| SQLite | {sqlite3.sqlite_version} |
| Platform | {platform.platform()} |
| Journal mode | rollback (`DELETE`). WAL stays off until a SQLite {'.'.join(map(str, WAL_FIXED_SQLITE))} or documented fixed backport is confirmed{'' if not sqlite_ok else '; this runtime qualifies, but WAL is still not enabled in this milestone'}. |
| Locked dependencies | `requirements.lock` ({len(freeze.splitlines())} packages) |

The plan targets CPython 3.12. This build was verified on the interpreter above; `requires-python` allows 3.12 and later.
"""
    (PROJECT / "docs").mkdir(exist_ok=True)
    (PROJECT / "docs" / "environment.md").write_text(record, encoding="utf-8")


if __name__ == "__main__":
    main()

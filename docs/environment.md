# Build environment

Recorded 2026-12-27 by `tools/environment.py`.

| Item | Value |
|---|---|
| Python | 3.13.12 (CPython, 64bit) |
| SQLite | 3.50.4 |
| Platform | Windows-11-10.0.26300-SP0 |
| Journal mode | rollback (`DELETE`). WAL stays off until a SQLite 3.51.3 or documented fixed backport is confirmed. |
| Locked dependencies | `requirements.lock` (21 packages) |

The plan targets CPython 3.12. This build was verified on the interpreter above; `requires-python` allows 3.12 and later.

# Contributing to Shelf

Thanks for helping. Shelf reads people's own folders, so a few rules matter more than usual.

## Ground rules

- **Never scan a real drive from tests or scripts.** Use `shelf_app.demo.build()` or files you create in a pytest temp folder.
- **Never read or write another application's catalog.** `%LOCALAPPDATA%\ShelfVisual` belongs to the old prototype and is off limits;
  `%LOCALAPPDATA%\ShelfDemo` is the demo catalog.
- **Scanning only reads.** Nothing a scan finds is executed, modified, moved or deleted.
- **`reference/` is frozen.** `reference/Shelf.py` is verified by SHA-256; do not edit it (`.gitattributes` also keeps its bytes unchanged).
- **Owner choices win.** A scan, a rescan or a privacy change never overwrites a title, note, cover or collection the owner chose,
  except where the owner asked for the purge (metadata only, exclude, forget).

## Set up

Requires Windows and Python 3.12 or newer.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
```

## Check your change

```powershell
.\.venv\Scripts\python.exe -m ruff check shelf_app tests tools checks   # lint (pip install -e ".[lint]"); CI runs it too
.\.venv\Scripts\python.exe -m pytest                       # the whole suite, headless
.\.venv\Scripts\python.exe -B checks\check_baseline.py     # the frozen reference: Ran 9 tests, OK
.\.venv\Scripts\python.exe -m pytest --cov=shelf_app       # coverage; keep it at or above 80%
```

`tools/screenshots.py` regenerates `docs/screenshots/`. On a machine without a display it needs `QT_QPA_FONTDIR=C:\Windows\Fonts`.

## Making a change

1. Branch from `main`: `git switch -c feat/short-name`.
2. Write the test first when you can. New behavior needs a test; a bug fix needs a test that failed before the fix.
3. Keep files under about 800 lines, functions short, and data immutable where practical (`@dataclass(frozen=True)`).
4. Add type annotations to function signatures. No `print()` in `shelf_app/`; use `logging`, and never log paths, notes or file content.
5. A schema change is a new `shelf_app/migrations/00N.sql`, never an edit to an old one. Each file ends every statement with `;` at the
   end of a line, bumps `schema_info` itself, and raises `SCHEMA_VERSION` in `store.py`.
6. Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
7. Open a pull request using the template. Describe what you checked and what you did not.

## Commit messages

Conventional style: `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`, `perf:`, `ci:`, then a short description.

## Releasing

1. Move **Unreleased** entries under a new `## [x.y.z] - YYYY-MM-DD` heading in `CHANGELOG.md`.
2. Set `__version__` in `shelf_app/__init__.py` (the one place the version lives; `pyproject.toml` reads it).
3. Run the checks above, commit as `chore: release x.y.z`, and tag `vx.y.z`.

`tests/test_repo.py` fails if the changelog and `__version__` disagree.

## Reporting security problems

Please do not open a public issue. See [SECURITY.md](SECURITY.md).

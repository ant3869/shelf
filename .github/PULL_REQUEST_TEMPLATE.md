## What and why

<!-- One or two sentences. Link the plan ticket or issue if there is one. -->

## How I checked it

- [ ] `python -m ruff check shelf_app tests tools checks` is clean
- [ ] `python -m pytest` passes
- [ ] `python -B checks/check_baseline.py` still says `Ran 9 tests, OK`
- [ ] New behavior has a test (a bug fix has a test that failed before)
- [ ] Tests use only synthetic files; nothing scans a real drive or another app's catalog
- [ ] Schema change? New `migrations/00N.sql`, `SCHEMA_VERSION` raised, upgrade from the previous version tested
- [ ] `CHANGELOG.md` has a line under **Unreleased**
- [ ] Docs or screenshots updated if the behavior or the UI changed

## Not checked / risks

<!-- Say what you did not test and anything a reviewer should look at twice. -->

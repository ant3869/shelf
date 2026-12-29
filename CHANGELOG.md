# Changelog

All notable changes to Shelf are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/). Before 1.0, a minor version may change the catalog schema;
every release upgrades older catalogs in place when they are opened.

## [Unreleased]

## [0.6.0] - 2026-12-29

### Added
- **Show everything in this folder**: the inspector has a button that filters the gallery to the folder a card probably belongs to
  (the add-on folder for a `custom_nodes` file), with support files and grouped items included, so one file is seen with what is around it.
  It matches the real folder and what is under it (not look-alike names), and a "Folder: …" chip in the rail clears it.
- The status bar says how many support files are hidden ("60 of 88 cards · 12 support files hidden").
- **Lint**: ruff runs in CI and is a `lint` extra (`pip install -e ".[test,lint]"`).
- **Smarter "Why you might have it"**: it now reads the folders a file sits in. A file in `ComfyUI/custom_nodes/<add-on>/` says it is
  probably part of a ComfyUI add-on you installed, and names the add-on. Known tool and add-on folders (ComfyUI, Stable Diffusion,
  Arduino, Blender, Obsidian, Unity, Godot, installed libraries and more) are recognised, and every line is worded as a guess.
- **Support files**: `__init__.py`, `setup.py`, `conftest.py`, PowerShell module settings and anything inside installed libraries are
  recognised as files that make little sense alone. The inspector says so and points at the whole add-on or folder instead.
- **Hide support files** (on by default): these files leave the library and the overview, so the one-file noise stops hiding real
  things. Untick it to see them. A card you saved, noted or marked is never hidden.

### Changed
- The main window's helpers (scan thread, Explorer reveal, evidence text) moved to `shelf_app/ui/helpers.py`, which brings
  `ui/window.py` back under 800 lines. No behavior change.
- Dead imports, an undefined name in a type hint (`Callable` in `readers/__init__.py`) and similar lint findings were cleaned up.

### Performance
- Measured on about 22,000 cards: filtering takes about 100 ms, the overview about 30 ms, and the why/how text under 1 ms.

## [0.5.0] - 2026-12-28

### Added
- **Your shelf at a glance**: with nothing selected, the right pane is now an overview: colour-coded bars for what kind of thing you
  have (scripts, pictures and design, projects, downloads and installers) and for when you last touched things (this week to over two
  years ago). Click a bar to show only those; short lists point to things left half-done, forgotten things you know the purpose of, and
  new arrivals.
- **Tiles that say what they are**: each card has a coloured top edge for its family of file, a kind chip (PY, PS, PSD, ZIP, EXE, PRJ,
  SET...) and how long ago it was last changed, from green (fresh) to purple (over two years).
- **Why you might have it / How you could use it** in the inspector: where it lives and what is beside it, when it last changed, what you
  did with it, and a run line, options or next step built from what was read (nothing is guessed; it says so when it cannot tell).
- Filters for a whole family of files ("Scripts & code (all)") and for when you last touched a card.

### Changed
- The right pane is a little wider.

## [0.4.0] - 2026-12-28

Catalog schema 6 → 7 (applied automatically).

### Added
- **Import the earlier Shelf** (`shelf --import-legacy`): brings titles, notes, chosen covers, saved flags, sections (as collections) and
  links across from the prototype's catalog, read-only and safe to repeat. Cards for files Shelf does not know yet wait in
  "Earlier Shelf" and move onto the real card once the folder is added. A bad row is skipped and reported.
- **Backups and restore**: a rolling seven daily backups beside the catalog (made at start-up), each with a checksum manifest;
  `shelf --restore` verifies a backup, keeps a copy of the catalog it replaces, and applies today's privacy choices first.

## [0.3.0] - 2026-12-28

### Added
- Shelf brand: the logo now sits beside the title in the left rail, and the Shelf icon is used for the window, the taskbar and the tray.
- The version ("Shelf v0.3.0") is shown at the bottom left of the window.
- Logo banner at the top of the README.

### Changed
- The tray icon is the Shelf icon instead of a drawn placeholder.
- On Windows, Shelf declares its own application identity so the taskbar shows its icon rather than Python's.

## [0.2.0] - 2026-12-28

Foundation release: the first recognition demo becomes a catalog that is safe to point at real folders. Catalog schema 1 → 6.

### Added
- **Contained reading** (B1). Every file is read in a separate worker process with a per-kind time limit, a 1 GiB memory cap and
  kill-on-close. Over-budget, hung, crashed and garbled reads each end in a stored outcome and the next file still renders;
  the worker's replies are validated before anything is stored.
- **File identity** (B2). Renames, moves, folder renames, case-only renames and leave-and-return keep a card and its notes;
  a different file at a reused path starts fresh and the old card is kept as detached.
- **Watching and repair** (B3). Opt-in per folder, with a tray mode and **Pause watching**. Bursts of events are coalesced, files are
  read only once they finish saving, and a full check runs at start-up, after sleep, on queue overflow and daily. A file is marked
  missing only after two complete walks at least a minute apart.
- **Organize without moving files** (B4). Collections (a card can sit in several), an Inbox for work that arrives after a folder's
  first import, **Always show its items separately**, and PSD ↔ picture suggestions that count only once confirmed.
- **Finished inspector** (B5). **Hide**, **Link / Unlink**, **Split from group**, **Reuse notes from an earlier file**, and a session
  **Undo** for organizing changes.
- **Reversible privacy** (B6). Per-folder **Metadata only**, owner exclusions, **Forget this folder** with an optional export of your own
  words, and a restore path that applies today's policy to an older backup.
- **Nexco Dark** interface theme (`shelf_app/theme.py`, `shelf_app/ui/style.py`).
- `shelf --version`, this changelog, the MIT license, contribution and security documents, and CI.

### Changed
- The catalog schema is now 6. Migrations `002`–`006` are applied automatically, in one step, to a catalog of any older version.
- The build plan moved to `docs/Shelf-Build-Plan.md`.

### Fixed
- Review findings from B3, B4 and the earlier security review: slow scan endings, an Inbox blocked by one unreadable folder, badge and
  list disagreeing, counts pointing at hidden cards, stale selection after a refresh, and file text being shown as rich text.

### Known limits
See [docs/handoff.md](docs/handoff.md). Notably: no network or filesystem sandbox around the reader, no lint or type-check tooling
yet, an editor that saves by replacing a file looks like an unrelated replacement, and nothing has been measured on a drive with
tens of thousands of cards.

## [0.1.0] - 2026-12-27

First recognition demo (plan tickets A1–A6).

### Added
- Frozen reference prototype and a baseline check (`checks/check_baseline.py`).
- Readers for Python and PowerShell scripts, pictures, Photoshop files, ZIP archives, projects and picture packs. Each is read-only
  and reports what it found and why.
- Cards that choose a title, a meaning and a cover independently, each with its reason; **Show evidence** lists every claim with its
  rule and line number.
- Gallery with a larger inspector, **Open folder**, **Paste cover** with **Undo**, **Use automatic**, and rescans that keep your edits.
- A synthetic demo collection, a recorded build environment (`docs/environment.md`, `requirements.lock`), and the recognition trial
  procedure (`docs/recognition.md`).

[Unreleased]: https://github.com/ant3869/shelf/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/ant3869/shelf/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/ant3869/shelf/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/ant3869/shelf/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/ant3869/shelf/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/ant3869/shelf/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/ant3869/shelf/releases/tag/v0.1.0

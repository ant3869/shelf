<p align="center">
  <img src="docs/assets/shelf-logo.png" alt="Shelf: a visual library for the things you make and the things you find." width="720">
</p>

Shelf is a Windows gallery that points at your own folders
and shows each script, PowerShell example, Photoshop file, ZIP, assorted folder and project as a card with a cover **and the
reason for it**. It only ever reads: nothing is moved, edited or deleted, and your own titles, notes and collections are
never overwritten by a scan.

![Shelf library view](docs/screenshots/01-library.png)

**Status:** pre-1.0 (alpha), version in [CHANGELOG.md](CHANGELOG.md). Built for Windows 10/11 with Python 3.12 or newer.
What is built, what is not, and how each part was verified is in [docs/handoff.md](docs/handoff.md).

**Contents:** [Run it](#run-it) · [Review flow](#try-the-review-flow) · [Watching](#keep-a-folder-up-to-date) ·
[Organizing](#organize-without-moving-files) · [Privacy](#privacy-you-can-undo) · [Tests](#test-it) · [Layout](#layout) ·
[Contributing](#contributing) · [License](#license)

## Run it

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m shelf_app
```

With no arguments Shelf builds a synthetic collection under `%LOCALAPPDATA%\ShelfDemo\demo-collection` and scans it.
It never touches `%LOCALAPPDATA%\ShelfVisual` (the old prototype's catalog) and never scans a real drive unless you
approve a folder with **Add folder…** or `--add <folder>`. Scanning only reads; nothing is executed or modified.

| Option | Meaning |
|---|---|
| `--catalog <dir>` | Keep the catalog elsewhere (default `%LOCALAPPDATA%\ShelfDemo`) |
| `--add <dir>` | Approve and scan a folder (repeatable) |
| `--version` | Print the version and exit |
| `--import-legacy [file]` | Import the earlier Shelf's catalog, then exit |
| `--restore <backup>` | Restore a verified backup, then exit |

## See what you have at a glance

Every tile has a coloured top edge for its family (blue scripts and code, purple pictures and design, green projects, amber downloads
and installers), a kind chip (PY, PS, PSD, ZIP, EXE, PRJ, SET) and how long ago it was last changed, from green (fresh) to purple
(over two years). With no card selected, the right pane is **Your shelf at a glance**: bars for what kind of thing you have and when
you last touched things (click one to filter), and lists of things left half-done, forgotten things you know the purpose of, and new
arrivals. Select a card and the inspector adds **Why you might have it** and **How you could use it**, built only from what was read.

## Try the review flow

Select a card, then: **Open folder** (or Enter) reveals the original · **Show evidence** lists every claim with its
rule and line number · double-click the title to change only the label · copy an image and press **Ctrl+V** on a
card (or **Paste cover**) · **Undo** restores the old cover · **Rescan** keeps all of your changes.

## Keep a folder up to date

Select a folder under **Sources** and tick **Watch this folder** (off by default). Changes show up a few seconds after
the files finish saving. **Keep watching in tray** keeps Shelf running in the notification area when you close the window;
**Pause watching** stops it, and resuming re-checks everything. A file is marked missing only after two complete scans at
least a minute apart, so a quiet moment on a drive never hides a card.

## Organize without moving files

**New collection** (left rail) makes a named view; tick it on any card to add the card, and a card can sit in several.
Nothing is copied or moved, and deleting a collection leaves its cards alone. Items that appear in a folder after its first
complete import land in **Inbox**; **Mark as seen** (or **Mark all seen**) clears the badge without filing them. A script
group or project has **Always show its items separately**, which swaps the group card for its items (tick **Show individual
items** to get the group card back). A PSD and a same-named picture in one folder show a suggestion under **Related**; it
only becomes a link when you press **Confirm**, and **Not related** is remembered.

The inspector's **Organize** block also has **Hide** (the card moves to **Hidden** in the rail; **Show again** brings it
back), **Link to…** (any two cards; **Unlink** removes it and the pair is not suggested again), **Split from group** (an item
stays out of its group through rescans until **Return to group**), and **Reuse notes from an earlier file…** (when a file was
replaced and its notes were kept, you choose to give them to the new card; nothing moves without your confirmation, and never
onto a card that already has your own words). The rail's **Undo** reverses this session's collection, hide, link, split and
reuse-notes changes; none of it ever touches a file.

## Privacy you can undo

**Privacy…** in the Sources panel (select a folder first) offers three separate choices; none touches an original file.
**Metadata only** never opens the folder's files, and removes every stored description and picture, including covers you
pasted (it shows the counts first, and a pasted cover cannot be rebuilt); your own titles and notes stay, and switching back
rebuilds automatic previews. **Exclude** a folder or file inside it: it is never walked, its cards leave the shelf, and your
notes wait for you if you stop excluding it. **Forget this folder** erases its cards and notes from the catalog (with an optional
export of your own words first) and Shelf will not import it again until you choose **Allow this folder again**. Backups can
still hold older data; restoring one through `privacy.restore_backup` first applies today's choices.

## Bring over the old Shelf, and back up

```powershell
shelf --import-legacy "$env:LOCALAPPDATA\ShelfVisual\library.sqlite3"   # read-only copy; safe to repeat
shelf --restore "$env:LOCALAPPDATA\ShelfDemo\backups\catalog-20261228-090000.sqlite3"
```

The import brings your titles, notes, chosen covers, saved flags, sections (as collections) and links from the earlier Shelf.
It never writes to the old catalog; cards for files Shelf does not know yet wait in **Earlier Shelf** until you add their folder and
run the import again. A bad row is skipped and listed in the report. Shelf keeps a rolling seven daily backups of the catalog in
`backups\` beside it (they hold your private notes, not your files). A restore checks the backup first, keeps a copy of the catalog it
replaces, and applies today's privacy choices before switching.

## Look and feel

The interface uses the Nexco Dark design tokens (`shelf_app/theme.py`, applied in `ui/style.py`): near-black surfaces,
6/8/12 px radii, soft tinted badges, no shadows or gradients. It uses Outfit and JetBrains Mono when installed and falls back to
Segoe UI and Consolas; to bundle them, drop the `.ttf` files into `shelf_app/assets/fonts/` (not shipped: licences unchecked).

## Test it

```powershell
.\.venv\Scripts\python.exe -m pytest                 # 294 pass
.\.venv\Scripts\python.exe -B checks\check_baseline.py   # the frozen reference: Ran 9 tests, OK
.\.venv\Scripts\python.exe tools\screenshots.py      # docs\screenshots\*.png (headless)
```

## Layout

```text
shelf_app/        the application
  store.py          the catalog (SQLite, one writer) · migrations/  numbered schema upgrades
  scan.py           walk, group, publish · watch.py  change feed, settling, repair
  grouping.py       group, pack and relation rules · privacy.py  metadata only, exclusions, forget
  identity.py, reconcile.py   file identity across moves and replacements
  jobs.py, worker.py          contained reading in a separate process
  readers/          script, image, psd, archive, project, pack (read-only, no database access)
  compose.py        title, meaning and cover, each with its reason · query.py  filtering
  ui/               gallery, inspector, sources, privacy dialog, window · theme.py  Nexco Dark tokens
  demo.py           the synthetic collection used by the demo and the tests
tests/            the suite (headless; synthetic files only)
checks/           the frozen-reference baseline check
tools/            environment recorder and screenshot generator
reference/        the frozen prototype and concept image (never edited)
docs/             handoff record, build plan, recognition trial, environment, screenshots
```

See [docs/README.md](docs/README.md) for the document index and [docs/handoff.md](docs/handoff.md) for what is and is not built.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) first: the ground rules (synthetic data only in tests, scanning only reads, `reference/` is
frozen), how to run the checks, and how releases are cut. Report vulnerabilities privately as described in
[SECURITY.md](SECURITY.md). Participation is covered by the [code of conduct](CODE_OF_CONDUCT.md).

## License

Shelf is released under the [MIT License](LICENSE). Third-party dependencies keep their own licenses (PySide6 is LGPL/GPL-licensed;
check its terms before redistributing a packaged build).

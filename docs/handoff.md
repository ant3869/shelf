# Handoff: what is built and how it was verified (version 0.3.0; plan tickets A1–A6 and B1–B6)

## Run
```powershell
.\.venv\Scripts\python.exe -m shelf_app
```
Builds a synthetic collection in `%LOCALAPPDATA%\ShelfDemo` and scans it. The old `ShelfVisual` catalog is never opened.

## Results
| Check | Result |
|---|---|
| Frozen reference (`checks\check_baseline.py`) | Ran 9 tests, OK. `reference\Shelf.py` hash unchanged (`d97b1369…c2dd`) |
| Test suite | 243 passed (coverage 91%; `worker.py` runs in a child process, so its coverage is under-reported) |
| Watching, live | Real window, real timer and OS feed on a synthetic folder: a saved file became a card in about 5 s; closing left no watcher running |
| Design | Nexco Dark ported to Qt (`theme.py`, `ui/style.py`); screenshots regenerated and checked by eye |
| Real launch | Window opened on the desktop, scanned 16 cards, stopped by its own process id |
| Screenshots | `docs\screenshots\01…09`, rendered headless |
| Reviews | Code review and security review run; every HIGH finding and the cheap MEDIUMs fixed (below) |

Environment: Python **3.13.12**, not the plan's 3.12 (3.12 is not installed here); `requires-python >=3.12`.
Versions are in `docs\environment.md` and `requirements.lock`.

## Fixed after review
Quadratic regex backtracking (script help block, README image links) · file text shown as rich text in the UI ·
Pillow content sniffing (a `.png` that is really PostScript) · failed COMMIT left the catalog wedged ·
a folder that became a pack kept its old per-picture cards · a transient read failure was cached forever ·
one oversized image made a whole project/ZIP "unreadable" · EXIF-rotated size · "Cover replaced" shown after a refused edit ·
store write failures during a scan are now counted and stop files being marked missing.

## Unsupported or deferred (known, not hidden)
- **Identity (B2) is built for scans** (`identity.py`, `reconcile.py`, schema 2, `tests\test_identity.py`): renames, moves, folder renames,
  case-only renames and leave-and-return keep the card and notes; a different file at a reused path starts fresh and the old card is
  hidden as `detached` with its notes kept; hard links are separate files. A schema 1 catalog upgrades in place on open.
  Limits: detached notes are reattached by hand with **Reuse notes** (B5); an editor that saves by
  replacing the file looks like an unrelated replacement until file watching (B3) can confirm it; a rename combined with a new
  file at the old name is treated as unrelated; overlapping roots and removable-drive return (R07) are not tested.
- **Contained reading (B1) is built** (`jobs.py`, `worker.py`, `readers/pack.py`, `tests\test_workers.py`): the app reads every file in a
  separate worker process with a per-kind time limit (script 2 s, image 5 s, PSD 15 s, ZIP and project 10 s, pack 15 s), a 1 GiB memory cap
  and kill-on-close (Windows Job Object; verified that force-killing the app leaves no worker). Over-budget, hung, crashed and garbled
  reads each end in a stored outcome (`over_budget`, `timeout`, `quarantined`, `unreadable`) and the next file still renders; a first crash
  is retried once, a second quarantines that revision. Stop kills a read in progress and stores nothing for it.
  The worker's replies are treated as hostile: every field is type- and size-checked (and covers must be small real PNGs) before anything
  is stored, a reply that breaks the parser is just a failed read, a worker that cannot start fails the rest of the scan fast, and a move
  is only recognised when size and write time also match, so a reused file id on unrelated content inherits no notes.
  Not done or not verified: **no network or filesystem sandbox** (a process boundary is not one; per the plan, complex readers should be
  metadata-only for untrusted downloads until that is validated); no generated-art cache (`cache.py`); no durable job queue, leases or
  priorities (B3); permission-downgrade handling belongs to privacy modes (B6); one worker at a time, no pooling; the memory cap and
  kill-on-close are Windows-only; the 2-second script limit has not been measured on slow disks or antivirus.
  **Next: C2 (measure scale)**; A7 (recognition trial) needs a person.
- **Visual layer (0.5.0)** (`visuals.py`, `ui/overview.py`, `tests\test_visuals.py`, `tests\test_visuals_ui.py`): file families and colours,
  how long since a file changed (from the file's modified time), the overview pane, and the why/how text. Not done or not verified:
  the family colours are a design choice (not from the Nexco Dark spec, which reserves accents for meaning); "last touched" is the file or
  folder's modified time, which a copy or an unzip resets, so it can read newer than the real history; "forgotten" lists only cards with a
  stated purpose, and many scripts have none, so the list can be short; the how line is a template (run line, options, start-with file)
  and is never checked by running anything; the tile and overview were checked on a copy of the real catalog by eye, not by users; there
  is no map or graph of related cards yet (the next step if this is not enough); the overview recounts the whole library on every refresh
  (measured at about 22,000 cards by multiplying a copy of a real catalog: filter ~100 ms, overview ~30 ms; that is not a real scan of
  that many files, see C2).
- **Folder context and support files (0.6.0)** (`visuals.py`: `_ECOSYSTEMS`, `_SUPPORT_NOTES`, `support_reason`, `Guidance.folder`;
  `query.Filter.hide_support`; the "Hide support files" box and "Show everything in this folder" button): the "why" text reads the
  folders on the path (ComfyUI, `custom_nodes`, installed-library folders and a few more) and says what the file is probably part of.
  Not done or not verified: the folder and file-name list is hard-coded and short, so most of the user's tools are not recognised;
  only `__init__.py`, `setup.py`, `conftest.py`, `_version.py`, `.psd1` and files inside installed-library folders count as support
  files, so an add-on's own code (`nodes.py`) still shows; there is no card for the add-on folder itself unless the scan made a project
  card for it; the box is on by default and its state is not remembered between runs; the real `ComfyUI` case was only exercised with
  synthetic paths.
- **Import and recover (C1)** (`legacy.py`, `backup.py`, schema 7, `tests\test_migration.py`): `shelf --import-legacy [library.sqlite3]`
  reads the earlier prototype's catalog through a read-only copy (default `%LOCALAPPDATA%\ShelfVisual\library.sqlite3`) and writes
  nothing to it. The whole import is one transaction keyed by database and card id, so an interrupted run changes nothing and a repeat
  adds nothing or overwrites a later edit. Titles, notes, chosen covers (byte for byte) and saved flags go onto the card for the same file
  when the catalog has one, filling only what you have not written; other cards wait, marked missing, in a never-scanned "Earlier Shelf"
  folder and move onto the real card when you add the folder and run the import again. `section` becomes a collection, `links` become
  confirmed links when both ends are known (the rest are kept for repair). A bad row is quarantined with a reason in the printed report.
  `backup.py` makes SQLite online backups with a manifest (format, schema, counts, checksum), keeps the newest 7 daily ones in
  `<catalog>\backups` (one is made at start-up if today's is missing), and `shelf --restore BACKUP` verifies, keeps a copy of the old catalog
  in `backups\before-restore`, applies today's privacy policy to the backup, then switches. Not done or not verified: **never run against
  the real ShelfVisual data** (only synthetic fixtures; run the import on a copy first); no window for import, backup or restore yet
  (command line only); backups are not encrypted, have no storage limit or separate-drive export yet, and nothing rebuilds previews after a
  restore except the next scan; `names` and `counts` from the old catalog are checked but not kept.
- **Privacy is reversible (B6)** (`privacy.py`, `ui/privacy_dialog.py`, schema 6, `tests\test_privacy.py`, `tests\test_privacy_ui.py`):
  per-folder **metadata only** (`roots.privacy`; the scan swaps in a reader that opens nothing, purges stored readings and every cover
  including pasted ones in one transaction, keeps owner text, shows the affected counts first), owner **exclusions** (`exclusions` table;
  `_listing` stops before any content access, cards become `excluded` with notes kept, removing the rule and rescanning restores them) and
  **Forget** (cards, notes and files erased, `roots.suppressed` blocks every scan until allowed; optional export of owner words only: path,
  title, note, next action, purpose). The store re-checks the policy on every write: `publish` refuses a restricted or excluded card (this
  is what stops a reader that was already running), and `edit` refuses a new cover on a metadata-only folder. `compose` never shows a
  stored reading or cover for a restricted card. `restore_backup` makes a backup follow today's policy before it replaces the catalog.
  Logs name folders by id only (tested); the export holds no pictures, readings or absolute paths. A copy of the real catalog upgrades 5 to 6.
  **Not built or not checked:** no UI to restore a backup (only the function; the app has no backup feature yet); excluded paths are matched
  by name below the folder, not by pattern; metadata-only does not yet limit *hashing* (none is done today); the preview counts rows, not
  bytes; the Online-only (cloud placeholder) rule from the plan's section 9 is still open (C); no agent review of B6 yet; the privacy dialog
  has not been looked at in a screenshot.
- **The inspector is finished (B5)** (schema 5, `tests\test_inspector.py`): titles, notes, next action, Saved and paste/undo/automatic
  cover were already there; B5 adds **Hide** (`cards.hidden`, a Hidden section), **Link / Unlink** (`relations` kind `linked`; unlink is the
  stored `rejected` decision), **Split / Return to group** (`cards.split_from`; scans keep a split item out of its group), **Reuse notes**
  (`relinks`: copies a detached card's words, cover and collections onto a card that has none of its own; refused otherwise; the old card
  becomes `relinked` and is restored by undo) and a rail **Undo** for this session (20 steps, in memory, not kept across restarts; undoing a
  relink is refused once the new card was edited). The whole-session test compares source file hashes before and after and reopens the
  catalog. A copy of the real catalog upgrades 4 to 5. **Not built or not checked:** undo across restarts; an undo history list; a picker
  with search (Link and Reuse notes use a plain list, slow to scan with tens of thousands of cards); Reuse notes only looks at detached
  cards in the same folder root and ranks by folder, with no content comparison; no review by an agent yet.
- **Organize without moving files (B4) is built** (`grouping.py`, schema 4, `tests\test_grouping.py`, `tests\test_grouping_ui.py`): the
  folder rules (project, group of 8+ scripts, pack of 4+ pictures, root never swallowed) live in `grouping.folder_shape`; many-to-many
  **collections** (rail, tick boxes in the inspector, delete leaves cards alone); **Inbox** = cards created after a root's first
  whole-folder walk finished (the walk may have had unreadable folders; an interrupted one never sets it), cleared by **Seen**; per-card
  **Always show items separately**; **relations** with pending/confirmed/rejected states (only rule so far: a PSD and a same-named picture
  in one folder; a rejected pair returns only with different evidence). A catalog of any older schema, including a copy of the real one,
  upgrades in one step. A review found 11 points; fixed: slow per-suggestion commits and full card loads on every scan end, Inbox blocked by
  one unreadable folder, Inbox badge disagreeing with its list, new children of a group announced while hidden, Mark all seen ignoring the
  filter, suggestions and counts pointing at hidden cards, and the separate rule hiding cards in Saved and collections.
  **Open:** an editor that saves by replacing a file creates a new card that lands in the Inbox and leaves its collections (same
  owner decision as B3's save-by-replace). Not built: reordering or pinning collections in the UI (the columns exist), a manual
  link/unlink or split (done in B5), the Unfiled/First-import filter, tests on a drive with tens of thousands of cards.
- **Watching and repair (B3) is built** (`watch.py`, `ui/watching.py`, schema 3, `tests\test_watch.py`, `tests\test_watch_ui.py`): per-folder
  opt-in; watchdog events only name a top-level folder or file, which is re-walked once its burst is quiet (1.5 s) and its files hold the
  same size and time for two samples 1 s apart (locked files retried at 2, 5, 15, 60 s, then every 5 min); a full check runs at start-up,
  after sleep or resume, when the event queue overflowed or the OS feed died, and every 24 h; a file is marked missing only by a second
  complete walk at least 60 s after the first (a follow-up walk is scheduled automatically). The tray option keeps watching after the
  window closes. Replayed in tests: burst, half-written file, lock, lost event, overflow, sleep, pause, restart, interrupted import, and
  the repaired catalog equals a clean inventory of the same tree.
  A review of this code found nine issues; fixed: Quit from the tray left a hidden process running, a stopped or failed scan re-armed
  a follow-up walk forever, one locked file held back its whole folder, sleep detection relied on one clock, case-variant names were
  treated as separate folders, the "a minute apart" test used walk ends instead of starts, and two small races in the event queue.
  **Open, by choice:** (1) an editor that saves by replacing the file (Word, Photoshop) still looks like a different file, so that card
  is hidden and the new one starts without your notes; the watcher could confirm it, but letting notes follow replaced content is a
  privacy decision for the owner (R06). (2) The one-second tick samples file sizes on the UI thread, so a stalled network folder can
  freeze the window; stopping a watcher can block up to 5 s. (3) A rename of a top-level folder is two scopes, repaired by the
  confirming walk. No per-file priorities or durable job queue. Only tried on a local synthetic folder: not network drives, OneDrive
  placeholders, a real sleep/resume cycle or a real taskbar tray; the light theme is ported but has no toggle.
- **Nexco Dark**: tokens come from the user's `ant3869/Nexco-Dark` kit; one deliberate deviation, `text_secondary` is lightened from
  `#7a7a8a` (4.36:1 on cards) to `#868696` so file names and paths pass AA. The transparent-image matte stays a mid grey on purpose.
  Fonts are not bundled (no licence file in the kit).
- No privacy modes or purge (B6).
- ZIP central directory is parsed by `zipfile` before the 30,000-entry and 12 MiB limits are applied; a hostile 512 MiB ZIP can still
  cost memory and time. Fix: read the end-of-central-directory record first.
- Project member gathering ignores Stop inside one huge project folder; no depth cap on directories.
- Links are skipped at listing time only; a file swapped for a link mid-scan is followed.
- Purpose text cannot be overridden in the UI (title, note, next time, flags and cover can).
- Group cards are not recomputed when a folder drops below the grouping threshold.
- No legacy import or backup (C1), no measured performance (C2), no installer (C4). Filtering and paging are in memory.
- Group summaries are drawn in the app process (they only combine already-read results). PowerShell parsing is partial for some valid syntax (shown as a warning).
- Recognition trial (A7) is written down in `recognition.md` but **not run**; it needs a person and their own items.
- Not checked: type checking (ruff lint runs in CI since 0.6.0; there is no formatter), any real drive.

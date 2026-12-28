# Shelf Implementation Plan

**A visual library for the things you make and the things you find**

Working document 1.0 · December 26, 2026 · Windows desktop · Proposed build, ready for review

> **The test that matters**  
> Open Shelf six months after a weekend project. Without remembering a filename, typing a search, or having tagged anything, recognize what you made, see the result, and open the right folder.

**Goal** — Give a person with several cluttered drives a stable, visual way to remember what they have, what it does, and where to pick it up again.

**Architecture** — A Windows application maintains a private catalog over selected folders. A background worker observes changes. Local readers produce previews and descriptions. User edits survive rescans. Originals stay in their existing locations.

**Recommended stack** — Python, PySide6, SQLite, Pillow, psd-tools, Python AST, Tree-sitter for PowerShell, and a Windows file watcher. These are implementation recommendations. The product requirements and the existing prototype are separated below.

**For the builder** — The product specification is in sections 1–6. Use sections 7–10 for engineering decisions, section 11 as the work list, and sections 12–14 to verify and release. Check boxes only when the named evidence exists. The design stands on its own without the original conversation.

## Start here

| If you have… | Read | Decision |
|---|---|---|
| Two minutes | [The experience](#1-the-experience) | What should this feel like? |
| Ten minutes | [Starting point](#2-starting-point) through [Covers and meaning](#5-covers-and-meaning) | What is already possible and what comes next? |
| A build session | [First assignment](#14-first-assignment) and [Work list](#11-work-list) | What can ship independently? |
| A release candidate | [Acceptance](#12-acceptance) and [Operations](#13-operations) | What evidence is still missing? |

| Delivery | Outcome | Status |
|---|---|---|
| Reference | Manually scan selected files, show some real covers, edit titles and notes | Existing prototype |
| Proof | Recognize a homemade script, Photoshop artwork, and a downloaded tool on one screen | Planned |
| Personal beta | Watch chosen drives, save corrections, connect related material, and recover after interruptions | Planned |
| 1.0 | Migrate the old catalog, prove scale, package for Windows, test backup and restore | Planned |
| Extensions | Remember download context, add optional local inference, deepen media previews, and optionally use a small display | Separate, after the core works |

## 1. The experience

Someone opens Downloads and sees `portable_x64.zip`. A side project lives under `D:\Experiments\whatever.py`. The artwork for it lives under `E:\Design\Untitled-7.psd`. Each is familiar once opened. The difficult part is knowing which one is worth opening.

Shelf gives each meaningful item a **cover, an understandable title, a short explanation, and a route back to the original**. Everything useful should still work on a day when the owner types zero notes.

### A first screen worth building

The examples below are fictional. Each row describes a card and what selecting it should reveal.

| What the owner recognizes | What the grid shows | What the inspector explains |
|---|---|---|
| A ten-minute Python experiment | **Rename photos by date** with a small before-and-after filename example marked *Illustration* | The script declares that purpose and uses a rename operation. Show the source, line numbers and any write indicators. |
| An unfinished poster | **Blue neon poster** with the actual saved artwork | The owner chose that title. The source is `Untitled-7.psd`. Show the preview source, dimensions, and matched export if confirmed. |
| A downloaded utility | **Remove backgrounds** with a before-and-after screenshot | The ZIP contains a README and a demo image. Keep the package, setup notes and sample photo accessible together. |
| A directory full of small experiments | **Weekend scripts** with four useful examples and a count | Show independent tools as children. Let any one become its own library card. |
| A half-built application | **LED clock build** with its latest selected screenshot | Show the project root, local README, principal files, and optional note *Next time, check the brightness slider.* |
| An opaque installer | **Setup 2.1** with verified file facts and a clear missing-preview state | The program's purpose is unknown. Let the owner paste a screenshot or attach its source. |

An understandable title needs evidence. If only the name `Untitled-7.psd` and a preview exist, show the picture with the original name. Choosing a descriptive title is optional.

### Three journeys to demonstrate

1. **The old hard drive.** Add a drive folder, see useful cards arrive, open a forgotten collection, promote one item, and reveal its path. Stop the scan midway. Resume without duplicate cards.
2. **The thing made on a whim.** Save a single script outside a repository. Close the editor. Shelf adds it to a watched library with a short purpose or honest clues. A later save refreshes the same card. No separate import or filing ritual.
3. **The unfinished design.** Save a PSD, export a PNG, then move the source within the same drive. The artwork stays recognizable. Shelf keeps the editable master distinct from the export and retains the owner's chosen cover and note.

### Decisions that follow from the problem

- Recognition comes first. Keep an orderly gallery with stable positions, a separate Inbox, and useful groupings. No shuffle mode, arbitrary resurfacing, or mandatory search.
- A collection is a view. Putting a file in several collections incurs no extra copies of the original.
- Display names are independent of disk names. User intent belongs to the user. A machine may suggest what a tool does. It cannot know why someone wanted it.
- Cover the existing backlog and future saves equally well. A browser integration alone misses the entire creative workflow.
- Keep a visible way back. Every card offers **Open folder**, **Copy path**, and **Show evidence** or a concrete recovery action when offline.
- Make the PC app useful on its own. A Pi, CYD, remote agents, hosted AI, and account sign-in are optional.

## 2. Starting point

### What was verified

The reference is the 705-line `Shelf.py` prototype, SHA-256 `d97b1369880a4d93a9a4aa8efab5503a0f5b3ce9e522366be0b72ff294b2c8dd`. The accompanying design image is a visual target. Its polished example cards do not establish format support.

Nine synthetic checks passed against this exact file in Linux with Python 3.12 and Pillow 13. They exercise catalog behavior, including present limitations. They do not establish Windows compatibility, full PSD fidelity, or production throughput. No private drives were scanned.

| Current behavior | Where to look in the prototype | Decision for the new build |
|---|---|---|
| A queue and worker thread feed a Tkinter grid. Scanning starts through file selection or arguments. | `Shelf.start`, `tick`, `render` | Retain incremental feedback. Add a durable queue, a virtualized grid, and opt-in watching. |
| Images, ZIP members, some embedded thumbnails, README text and contact sheets can produce useful previews. | `prio`, `readme_info`, `evidence`, `zip_evidence`, `sheet` | Preserve successful examples as fixtures. Isolate parsing and record why each cover won. |
| Python and PowerShell samples were listed with a name and no purpose. A readable PSD was cataloged without art. | `CODE`, `KIT`, `IMG`, `card` | Add dedicated readers before expanding the catalog. |
| Nested scripts can disappear into one folder card. Project membership stores only the first 80 names. | `scan.walk`, `card`, `associate` | Persist full membership for eligible items and page the display. Expose independent work at any depth. |
| Normalized absolute path is the primary key. A rename created two rows. Reusing a path inherited an unrelated note. | `key`, `database`, `insert` | Separate stable card identity from location, physical file identity, and revision. |
| Rescanning the same path preserves manual title, note, cover, collection, saved flag and links. | `insert`, `edit`, `save`, `associate` | Carry all six forward. Allow more than one collection. |
| A walk can stop at 10,000 directories, 80,000 eligible files or depth 26. | `scan` | Convert limits into resumable work units. Report exactly what remains. |
| Removing a card can lose its notes and scanning may recreate it. | `edit.forget` | Separate hiding, exclusion and deliberate catalog erasure. Provide undo for organization changes. |

### Reproduce the reference

The optional developer kit contains `reference/Shelf.py`, `reference/Shelf-Concept.png`, `checks/check_baseline.py` and a copy of this plan. Keep the reference frozen. The check creates an isolated temporary catalog and synthetic files. It exercises rename and replacement only inside that temporary directory.

From the extracted kit directory in PowerShell, with Python 3.12 including Tk, run these lines in order. The second line installs the image dependency inside the private environment.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "Pillow>=10"
.\.venv\Scripts\python.exe -B checks\check_baseline.py
```

Expect `Ran 9 tests` and `OK`. For the new application, write separate tests that expect the improved behavior. Keep the old results reproducible.

## 3. Scope and choices

### Delivery decisions

| Choice | Benefit | Cost | Recommendation |
|---|---|---|---|
| Expand the existing Tkinter script | Fastest small experiment | Scanning, UI, rendering and storage already share one file | Use as a reference and reuse tested logic. |
| Modular Python desktop application with Qt | Keeps access to current readers and adds a model-driven gallery | Requires packaging native libraries and validating display scaling | **Use this path for the personal beta and 1.0.** |
| Native Windows application in C# with separate readers | Strong Windows integration | Porting or packaging a second runtime adds delivery work | Revisit only if the measured desktop experience or distribution fails. |

The proposed first platform is Windows 11 x64 under a standard user account. Local internal and removable drives are in scope. Validate NTFS first. Treat other volumes without reliable IDs conservatively. Defer network shares, synchronous multi-PC catalogs, managed copies, automatic deletion, duplicate cleanup, physical reorganization, background app launching and system-wide screen capture.

The first release includes automatic monitoring for selected locations, visual grouping, editable enrichment, local static script descriptions, PSD preview fallbacks, downloaded archives, source evidence, and backup. Browser capture, model-based naming and dedicated hardware can be enabled independently later. Do not make the first release wait for them.

### Who decides what

| Owner | Decisions |
|---|---|
| Person using Shelf | Watched roots, exclusions, start at sign-in, cover choices, confirmed relationships, personal notes and any external data sharing |
| Builder | Exact dependency pins after a Windows packaging trial, component boundaries, performance tuning and accessible implementation of the specified flows |
| Release reviewer | Evidence for recognition, safety, migration, accessibility, package and recovery checks |

**Default recommendation** — No roots selected at installation. Offer Downloads, Desktop, Documents and a folder picker. Let the user approve multiple roots, including a whole data drive, with a visible exclusion list. Keep background startup and external integrations off until chosen.

## 4. Visual design and interaction

Use the three-pane Shelf concept as the visual reference. The center should read like a collection of work at a glance. Keep actions close to the selected item.

| Surface | Normal state | Key actions and edge states |
|---|---|---|
| Left rail | Library, Inbox, Saved, In progress, collections and sources | Add a collection, reorder pinned collections, filter by kind or source, view offline locations, pause watching |
| Center | Consistent cover sizes, short titles and one line of meaning when useful | Keyboard navigation, zoom, multi-select, stable scroll, progressive thumbnails, **Show individual items** |
| Inspector | Larger preview, purpose, personal note, next action, real paths and related files | Reveal original, edit metadata, paste cover, choose version, explain a match, detach, relink |
| Sources and status | Root, watch state, last successful scan, pending work, skipped counts | Pause, retry, refresh, inspect a reason, disconnect, or explicitly forget catalog data |
| Review | Only actionable suggestions such as uncertain links or possible replacements | Side-by-side evidence, accept, dismiss, restore. No mandatory review for ordinary imports. |

**Visual system.** Use a charcoal canvas, slightly lighter side panels, white primary text, restrained blue selection and consistent 6–10 px corners. Start around a 200 px rail, 340 px inspector, 16 px gaps and 280–400 px tiles. Preserve the artwork's aspect ratio in the inspector. Give portrait artwork a neutral matte. Use a clear focus ring and labels alongside color. Avoid decorating cards with unrelated stock photos or generated imagery presented as real output.

**Responsive behavior.** At narrow widths collapse the rail to a menu and make the inspector a drawer. At high DPI reduce columns before shrinking text. Keep every action reachable by keyboard and expose title, kind, purpose, source state and action names to assistive technology. Verify high contrast, reduced motion, keyboard-only use and 100%, 150% and 200% scaling.

### Organization without another chore

1. **First launch.** Choose roots, review exclusions, and opt into watching. Show real cards as soon as available. Allow browsing while the backlog continues.
2. **Initial import.** Existing items go directly to Library with a **First import** filter. Avoid a six-figure unread count. Existing prototype cards without a section live under **Unfiled**.
3. **New arrivals.** After a root's initial scan boundary, new items enter Inbox and Library once. Updates and renames refresh existing cards. **Seen** clears an Inbox badge without forcing a collection. **Saved** is an independent bookmark.
4. **Follow-through.** An optional **Next time** note and **In progress** state keep unfinished work together. **Done** clears the active state but retains the note. A progress state is a choice, never guessed from inactivity.
5. **Stable browsing.** Default to pinned items then title, with card ID as the final tie-breaker. Keep current selection and scroll anchor while asynchronous updates arrive. Apply reordering on explicit refresh or the next visit. Offer type, modified date, first seen, origin, source, and missing-preview filters.
6. **Editing.** Double-click a title to change only the label. Paste an image with `Ctrl+V` while a card has focus. In a text field, paste text normally. Show the previous cover and **Undo**. Allow **Use automatic** separately for title, purpose and cover.
7. **Find the original.** Double-click or press Enter to reveal the item in Explorer. Never launch a script or installer as a side effect of browsing. For ZIP members reveal the archive and show the internal path.
8. **Empty and failed states.** Distinguish *No folders added*, *No items match*, *Waiting for a save to finish*, *Drive disconnected*, *File missing*, *Preview unavailable*, and *Needs permission*. Each state has a useful next action.

A selected item belongs to any number of virtual collections. Links and group membership are separate. A script can belong to **Tools to try** and **Photo workflows** and still live next to its source code.

## 5. Covers and meaning

### Three separate choices on every card

**Cover** — Owner-selected image → preview of current work → confirmed matching export → relevant local screenshot → contact sheet → factual summary tile. Mark a cached cover stale if its source changes. Never replace a chosen cover during a rescan.

**Title** — Owner title → explicit project title or useful code documentation → high-confidence description from a tested rule → cleaned filename. Preserve the original name and path. Keep `Untitled-7.psd` if the picture is all we have. Do not invent a project name.

**Meaning** — Keep *What it does*, *Why I saved it* and *Next time* independent. Explain the evidence for the first. Only the owner writes the other two. Each generated field has its own override and reset. Changing a display name has no effect on disk.

### Reader requirements

| Input | First useful representation | Limits and fallback |
|---|---|---|
| Python, including `.pyw` | Read a bounded, correctly decoded buffer. Use [Python AST](https://docs.python.org/3.12/library/ast.html) for docstrings, functions, parameters and recognized calls. | With invalid syntax show available names or comments and a parse warning. No imports, execution, package installation or environment activation. |
| PowerShell | Parse comment help, parameters, command nodes and literal switches with [Tree-sitter](https://github.com/tree-sitter/py-tree-sitter) and the [PowerShell grammar](https://pypi.org/project/tree-sitter-powershell/). | Where parsing fails show verified help text or the language. Keep aliases, dynamic commands and conditional behavior uncertain. |
| JS, C#, batch, Arduino and notebooks | Use type, nearby README, project markers, headings and declared names where supported. | No notebook execution, builds or command interpretation. Richer readers come after Python and PowerShell. |
| PSD | Prefer the saved merged image, then embedded thumbnail. Show dimensions, useful layer count and preview source. | Offer a confirmed export, bounded approximate rendering, or a factual fallback with **Choose cover**. PSB is best effort. |
| JPEG, PNG, WebP, GIF, TIFF, BMP | Orientation-corrected image, transparent pixels on a neutral background. Full-frame fit in inspector. | On unsupported or over-budget files show metadata and a cover action. |
| Texture or image directory | Up to four representative, distinct samples. Prefer content to logos or icons. | Show counts by kind and let the owner inspect every indexed member. |
| Repository, solution or creative project | Local README screenshot, demo, main artwork or contact sheet. README title and entry points. | Show languages, project markers, meaningful file counts and primary files. Do not run the project. |
| ZIP, CBZ, JAR, packaged documents, 3MF | Inspect bounded member streams. Prefer README, embedded thumbnail or demo. Distinguish internal paths. | Display the container even if encrypted, over budget or using unsupported compression. |
| EXE, MSI, 7z, RAR, unknown download | Available product metadata, confirmed source, owner screenshot or associated documentation. | Product and publisher strings are unverified. Keep the item visible without claiming authenticity or running it. |
| Other documents, video, audio, 3D | In 1.0 show accessible embedded art plus verified metadata. | Later add PDF first pages, sampled frames, measured waveforms and isolated mesh renders. Avoid fake previews. |

**Example script.** A hypothetical `whatever.py` contains a docstring about renaming photos, a date extraction call and a rename operation. Show **Rename photos by date** and *Can rename files*. A small example such as `IMG_0193.jpg → 2025-05-18.jpg` must be marked **Illustration**. Let the owner inspect relevant line numbers. Never claim the script ran, succeeded, or is safe.

Use versioned rules. A lone import or command mentioned in a comment does not establish behavior. If descriptions conflict with operations, show both. Prefer *Contains Rename-Item* over an unsupported statement about the target files. Do not persist unfiltered string literals, secrets or whole source files.

**Example artwork.** With `Untitled-7.psd` and `Untitled-7.png`, keep the PSD as the editable master and propose the PNG as a related export. Same name alone cannot confirm the link. A newer PNG cannot silently replace the source.

Use [psd-tools](https://psd-tools.readthedocs.io/en/latest/reference/psd_tools.html) under resource limits. Check preview availability before using the saved composite. Try a thumbnail when needed. Only attempt layer compositing under a separate budget. Label any reconstruction **Approximate**. Compare against owner-provided Photoshop exports for artboards, text effects, masks, embedded objects, CMYK, transparency and 16-bit channels. The preview is a recognition aid. Keep the export available for checking color and detail.

### Grouping rules

| Evidence | Proposed behavior |
|---|---|
| A solution, repository or strong manifest | Create a project with browsable members. Independently identified nested projects get linked child cards. |
| A lone PSD, script, installer or archive in a general folder at any depth | Create an independent card. A single manifest cannot swallow an entire approved drive, Downloads or Documents root. |
| Eight or more loose scripts in an ordinary folder | Offer a collapsible group. Expose all entries through **Individual items**, language filters and **Always show separately**. |
| Four or more related pictures | Offer a pack with real samples. Allow split and promotion. |
| Possible copy | Compare complete digests before labeling *Identical bytes*. Preserve paths and notes independently. |
| ZIP and extracted folder, cross-drive work, versions | Suggest a relationship with specific shared evidence. A nearby timestamp, similar look or shared filename is insufficient for automatic merge. |
| Manual split, link, primary choice or rejected suggestion | Persist the decision. Reoffer a rejected link only on material new evidence. |

Prefer local README-linked art within the same approved boundary, then `screenshot`, `preview` and `demo` names. Demote small icons. Break ties by area, depth and relative path. Sample different subfolders and skip exact duplicates. Show why the grouping happened.

## 6. Capture, follow-up and privacy

**Backlog.** Keep file creation, modification and *First seen by Shelf* separate. An old file is not proof of disuse. Origin can be unknown, observed download, owner-marked creation or imported reference. Retain separate evidence for original download and later personal edits. A *Usually my own work* setting is a folder filter. Never silently claim authorship.

**New work.** Register a watcher before the first walk. Buffer changes, record the initial boundary and reconcile changed directories after traversal. Files known to be created after that boundary enter Inbox once after settling. Preexisting items found on resumed scans stay in First import. If timing is unclear keep the card visible without guessing its age.

**Future browser integration.** Two independent, opt-in features keep the workflow understandable.

- **Remember the source** matches a completed [browser download](https://developer.chrome.com/docs/extensions/reference/api/downloads) using final local path, download ID, time and size. Require a unique match. Keep a sanitized site and approved page title. Strip credentials, queries, fragments and sensitive URL segments. The host serving the file may differ from the page that inspired the download.
- **Save this view** captures a demo after an explicit gesture with [temporary active-tab access](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab). Offer preview and crop. Exclude private windows. No automatic screenshots of unrelated activity, clipboard monitoring or history scraping.

Use [native messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging), an allowlisted extension ID, versioned messages, strict field limits and no command execution. A browser cannot add a watch root. Validate browser-specific permissions separately. Old downloads with no evidence remain unattributed.

**Privacy defaults**

- Store the catalog in the signed-in user's local application-data directory. Treat paths, previews, source sites and notes as private. No outbound telemetry or file content in the default configuration.
- Exclude system, credential, browser-profile, cache and dependency directories, private keys, secrets, partial downloads and Shelf's own files. Show exclusion reasons without exposing secrets.
- **Metadata only** per root disables content reads, hashing, previews, content inference and model processing. Tightening policy cancels jobs and purges restricted derivatives, including indexed text. Handle owner-written notes separately.
- **Hide** is reversible. **Stop watching** keeps cards. **Forget** lists affected records, offers export, erases approved catalog data and suppresses reimport until re-enabled. Backups can retain older data. None deletes originals.
- Keep private previews off other screens. Document the actual storage protection. Do not claim encryption by default.

## 7. System design

```mermaid
flowchart TD
    A["Approved folders"] --> B["Initial scan"]
    A --> C["Change monitor"]
    B --> D["Reconcile files and revisions"]
    C --> D
    D --> E["Bounded preview jobs"]
    E --> F["Isolated readers"]
    F --> G["Catalog writer"]
    D --> G
    H["User corrections"] --> G
    G --> I["Local catalog and cache"]
    I --> J["Gallery and inspector"]
    J --> H
```

**Runtime.** Target CPython 3.12 x64. Pin compatible versions after a clean Windows packaging trial. One user application owns the database. Use a single writer queue, short transactions, separate read connections and bounded reader processes. Keep Qt model mutations on the UI thread following [Qt's threading guidance](https://doc.qt.io/qtforpython-6/PySide6/QtCore/QAbstractItemModel.html).

**Rendering.** Use a list model, delegate and [batched layout](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QListView.html). Fetch pages by stable sort keys. Load thumbnails only for visible cards and one adjacent page. Keep the current card anchored. Cancel obsolete requests as the user scrolls.

**Storage.** Use `%LOCALAPPDATA%\Shelf\` with `catalog.sqlite3`, `cache\`, `backups\`, `logs\` and bounded scratch space. Keep manual covers durable in the database. Generated thumbnails are disposable. Key them by revision, reader version and display size.

### Proposed module map

Use the package name `shelf_app` to avoid shadowing the original `Shelf.py` on Windows. Paths are relative to the proposed project root. Secondary filenames in each row share the first file's directory.

| Area | Files | Responsibility |
|---|---|---|
| Launch | `shelf_app/__main__.py`, `settings.py`, `tray.py` | Single instance, sources, optional startup, shutdown |
| Domain | `shelf_app/model.py`, `policy.py` | Inputs, versions, privacy and field priority |
| Storage | `shelf_app/store.py`, `migrations/001.sql`, `legacy.py`, `backup.py` | Writes, reads, migration, recovery |
| Discovery | `shelf_app/scan.py`, `identity.py`, `watch.py`, `reconcile.py` | Enumeration, movement, offline drives, repair |
| Jobs | `shelf_app/jobs.py`, `worker.py`, `cache.py` | Budgets, timeout, cancellation and publication |
| Evidence | `shelf_app/readers/image.py`, `archive.py`, `script.py`, `psd.py`, `project.py` | Bounded readers with no database writes |
| Cards | `shelf_app/compose.py`, `grouping.py`, `query.py` | Selection, grouping, filtering |
| Desktop | `shelf_app/ui/window.py`, `gallery.py`, `inspector.py`, `sources.py` | Browsing, feedback and editing |
| Release | `tests/`, `bench/`, `packaging/`, `docs/` | Fixtures, performance, packaging and operating guide |

### Interface agreements

| Interface | Result |
|---|---|
| `scan(root, cursor, policy) → ScanBatch` | Observations, skip reasons, cursor, covered directories, completion status |
| `reconcile(batch, prior) → ChangeSet` | Creates, moves, replacements, conflicts and invalidations. Replaying a batch has no additional effect. |
| `read(request) → Evidence` | Receive a permitted source, revision, policy version and budget. Return claims, provenance, optional art and result code. |
| `compose(card_id, evidence, overrides) → CardView` | Resolve cover, title, purpose and relations independently. |
| `publish(result, expected_revision) → Outcome` | Recheck revision and privacy policy. Publish atomically or discard. |
| `page(filter, anchor, limit) → Page` | Stable summaries, preview references and next cursor |
| `edit(card_id, expected_edit_version, patch) → Outcome` | Change user fields. Reload and compare on stale edits. |

Fictional evidence example for a script card

```json
{
  "schema": 1,
  "subject": "file-18",
  "revision": 4,
  "policy_version": 2,
  "reader": "python-static/1",
  "outcome": "ok",
  "claims": [
    {"field": "purpose", "text": "Rename photos by date", "basis": "module_docstring", "line": 1},
    {"field": "operation", "text": "Contains a rename call", "basis": "ast_call", "line": 18}
  ],
  "cover": {"type": "script_summary", "illustration": true}
}
```

## 8. Data, identity and migration

A **card** is what someone recognizes. A **file** is a logical source. A **location** is where that source lives today. A **revision** describes what the reader actually saw. A card may have many members. Identical copies may belong to different projects.

Use local SQLite with foreign keys enabled on every connection. Prefer one writer, short transactions and rollback journaling for initial development. Enable WAL only on a local disk with a [patched SQLite runtime](https://www.sqlite.org/wal.html), preferably 3.51.3 or later or a documented fixed backport. Probe [FTS5](https://sqlite.org/fts5.html) and retain ordinary filters without it.

| Record | Required data and constraints |
|---|---|
| `roots` | UUID, display name, volume identity, base path, include/exclude rules, privacy mode, watch state, generation and last successful scan |
| `files`, `locations` | Logical UUID, revision, physical ID when available, root, relative and exact display paths, last confirmed observation, status. Preserve path history and enforce one active owner per root and path. |
| `revisions` | File ID, increasing revision number, time, size, optional full digest, reader version. Size and time are change hints. |
| `cards`, `members` | Card UUID, kind, primary source, creation order and state. Members have role, position, source and revision. Index both directions. |
| `annotations` | Display name, personal note, next action, purpose override, cover, bookmark, work state and edit version. Distinguish intentional blanks from absent overrides. |
| `evidence`, `covers` | Subject, revision, reader version, fact, confidence class, locator, preview key or reason for failure. Separate durable and disposable objects. |
| `collections`, `collection_cards` | Many-to-many membership, ordering and pins. Unique collection and card pairs. |
| `relations` | Both subject IDs, type, evidence, pending/confirmed/rejected state and decision time |
| `scans`, `jobs`, `exclusions` | Cursor, coverage, retries, lease expiry, job key, cancellation, policy version and suppressed paths |
| `search`, `events` | Rebuildable index of allowed text and a bounded redacted log. No raw scripts, prompts or private URLs. |

### Identity rules

1. Resolve known active paths and file identity together. Increment the revision on change. Invalidate only dependent evidence.
2. For a witnessed same-volume rename, correlate [volume and file IDs](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_id_info) with continuity of events. [Identifiers can be reused](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/ns-fileapi-by_handle_file_information). A drive letter alone is inadequate.
3. Preserve a card on a confirmed editor save-and-replace sequence. A separately observed deletion followed by a new file at the same name gets a fresh source. Ambiguous replacements keep old annotations detached pending review.
4. Hard links may share one file with several paths. A cross-drive copy starts separately. Offer **Relink** using a full match, surrounding context and confirmation. Do not transfer private notes based only on matching bytes.
5. Distinguish **Offline**, **Inaccessible** and **Missing**. Only mark a file missing after two complete observations of its reachable parent at least 60 seconds apart. Retain user data.
6. Coalesce overlapping roots. Use the stricter privacy policy. Preserve exact Unicode names, account for case-sensitive directories, test [long paths](https://learn.microsoft.com/en-us/windows/win32/fileio/maximum-file-path-limitation) and skip junctions or symlinks that could leave the approved boundary.

### Migrate the prototype

Close the old application. Take a consistent backup of `%LOCALAPPDATA%\ShelfVisual\library.sqlite3`. Read a copy into a separate staging catalog. Use a unique import key per legacy database and card ID.

| Old fields | Mapping |
|---|---|
| `id`, `path`, `kind` | New stable card with legacy mapping and a provisional location. Retain missing references. |
| `label`, `summary`, `art`, `names`, `amount`, `counts` | Reference evidence and cached art. Mark membership incomplete until refreshed. |
| `custom`, `memo`, `chosen`, `saved` | Preserve owner fields including the chosen cover bytes. |
| `section`, `links` | Collection membership and explicit relationships. Retain broken references for repair. |

Verify counts, field parity, chosen-cover bytes, links and repeat-import behavior. Quarantine malformed rows with a readable report. Switch only after validation. Keep the old catalog unchanged for rollback.

## 9. Monitoring and safe processing

### What a whole-drive scan includes

| Class | Catalog rule | Gallery rule |
|---|---|---|
| A supported user file or known project | Record the location and eligible evidence | Show independently or as a visible member using section 5. |
| Unsupported file in an approved location | Keep minimal path, type, size, status and observed dates. Do not read contents. | Include in **All files**. Show a top-level card only on direct addition, explicit promotion or a confirmed new download. |
| Ordinary or empty directory | Keep traversal and coverage information. Skip empty directories as cards. | Create a card only for an identified project, a meaningful set, or a folder explicitly pinned by the owner. |
| Online-only file | Inspect [Windows file attributes](https://learn.microsoft.com/en-us/windows/win32/fileio/file-attribute-constants) before opening. Skip data access on recall, offline or uncertain provider state. Never trigger hydration for preview, matching or hashing. | Show **Online only** and a refresh option. Let the owner make it available in the provider first. |
| Excluded path, unapproved link or system folder | Stop traversal before content access. Count skips by reason. | No gallery or search record. Never follow a link or mount into another scope implicitly. |

**When privacy overrides a chosen cover.** Record cover provenance, including pasted art. Switching to metadata-only hides every cover and disables content-derived titles and summaries in that scope immediately. Show the affected count before committing the change. Purge existing images, including manual and pasted covers, plus restricted derived text and cache entries. Clear any visible linked copy sourced from that root. Preserve owner-written notes and labels as local text, editable separately. An explicit cover export before confirmation is optional. Returning to full access can rebuild automatic previews. It cannot reconstruct a purged personal cover. Backups require the same policy check on restore.

### How a save becomes a card

1. Use [watchdog](https://pypi.org/project/watchdog/) recursively on each enabled local root. Route events into a bounded queue. Ignore temporary files such as `.crdownload`, `.part` and `~$` documents until the final name appears.
2. Coalesce changes per candidate for 1.5 seconds. Require two stable size and write-time samples one second apart. Retry busy files after 2, 5, 15 and 60 seconds. Then show **Waiting for file** and revisit on change or repair.
3. Resolve identity and policy before opening content. Record the new revision in a transaction. Keep the old cover visibly stale while refreshing. Deduplicate jobs by subject, revision, reader version and policy generation.
4. Prioritize visible cards, new arrivals, then the backlog. Reserve periodic capacity for old items. Start with two readers and one heavy PSD job. Persist a checkpoint per directory and at least every 500 observations.
5. Validate returned results against the latest revision, edit and policy state. Drop stale results. Move completed cache files from temporary names atomically before publishing their references.
6. Reconcile on startup, resume, root reconnection, queue loss, observer failure and once every 24 hours while running. [Windows change notifications can lose events](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-readdirectorychangesw). Compare the affected subtree even if no explicit loss event arrived.
7. Resume expired jobs after a crash. A paused, incomplete or denied scan cannot declare items missing. Keep the last successful snapshot until coverage is complete.

**Background mode** is opt-in per root. Offer **Keep watching in tray** and **Start at sign-in** independently. On first close explain the active setting. **Quit** stops all workers. Launching again catches up on changes while closed. No privileged service is required.

### Processing limits

These are starting budgets for measurement, not throughput claims. Always retain a basic catalog entry and an explicit reason when a reader reaches its limit.

| Resource | Proposed limit | Behavior at limit |
|---|---|---|
| Text or script | 512 KiB input, 2 seconds | Read bounded documentation only. Label incomplete analysis. |
| Ordinary image | 32 MiB compressed, 40 megapixels, 5 seconds | Use embedded art if available or fall back to metadata. Retain [Pillow safeguards](https://pillow.readthedocs.io/en/stable/reference/Image.html). |
| ZIP | 512 MiB container, 30,000 entries, 12 MiB central directory, 18 MiB per sampled member, 48 MiB total decoded, no nested walks | Skip encrypted, unsafe, unsupported or excessive entries. Enforce limits while streaming. Follow [archive handling guidance](https://docs.python.org/3.12/library/zipfile.html). |
| PSD | 1 GiB source, 100 megapixels, 1 GiB worker memory, 15 seconds | Attempt permitted embedded preview first. Stop expensive work and offer confirmed export or pasted art. |
| Events and workers | 10,000 pending path signals, 60-second job lease renewed by the owner | On overflow mark the root dirty. Reclaim expired work. After two repeat reader crashes quarantine that revision. |
| Generated art | 2 GiB initially, configurable | Evict least recently viewed generated art. Keep personal choices. Pause caching on low space. |

Never execute indexed files. Limit readers to vetted formats. Treat project text as untrusted data. No shell interpolation, macro processing, external asset fetch, automatic archive extraction or arbitrary plug-ins. Use constrained processes with read-only inputs, no catalog write handle, bounded output, timeouts and [Windows Job Object limits](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects). A process boundary by itself is not a security sandbox. Verify actual permissions and no-network behavior before enabling complex readers for untrusted downloads. If isolation cannot be validated, default those readers to metadata only.

## 10. Extensions after the core works

| Extension | Concrete implementation | Proof before enabling |
|---|---|---|
| Download context | Separate browser companion as described in section 6, local matching and a source inspector | Simultaneous same-name downloads cannot inherit each other's pages. Disabling the extension leaves normal capture intact. |
| Optional local AI | Send only approved, bounded facts to a selected local model. Require structured suggestions with evidence IDs. Check the IDs and reject unsupported statements. Track model and prompt versions. | Works offline with AI off. In an annotated 50-item trial compare usefulness and false claims with static cards. No model writes to owner fields or original files. |
| Additional previews | Add one reader at a time for PDF, video, audio, STL and other formats. Record supported variants and dependencies. | A corrupt asset affects one card. A measured waveform matches the source. A mesh renderer needs no user scripts. |
| Project continuity | Capture an explicitly selected screenshot, useful entry point, optional next action and confirmed working copy. Offer a read-only context export for an agent. | Show the exact fields before export. Omit private paths, credentials and unselected material. |
| Pi and touchscreen | Let Nexus publish a small approved Saved or In progress collection through a paired, read-only local interface. The Pi may cache redacted cards. The CYD can navigate them. | Verify board model, pairing, revocation and offline indication. Send no raw paths or originals. A tap requests desktop focus only. |

The first useful hardware feature would be a **current-project display** showing the chosen cover and *Next time* note. Keep the order intentional. Nexus remains the catalog owner. Do not mount its live SQLite database over the network.

## 11. Work list

Use the following as an editable delivery board. Each ticket produces a reviewable result. No production implementation is claimed here. Proposed tests and modules below belong in the future repository. The reference checks are the only tests already supplied.

**Test cycle for each ticket.** Write the named regression first. Run it against the current code and identify the expected failure. Implement the contract in section 7. Run the same test and the whole suite. Record measurements or a screenshot when relevant. Commit one reviewed change with its ticket ID and test evidence. Keep the reference untouched.

After the project and test dependencies exist, use `.\.venv\Scripts\python.exe -m pytest tests\test_scripts.py -q` for one module and `.\.venv\Scripts\python.exe -m pytest -q` for the suite. Substitute the named test module as needed. Run Windows-specific tests on Windows. A skipped platform test is not a pass.

### A · Prove recognition

**Exit condition** — One small local collection demonstrates the three signature cards. A person can identify the purpose of a script, the artwork in a PSD and the utility inside a ZIP without opening any original.

- [ ] **A1 · Freeze the baseline.** In `pyproject.toml`, define importable `shelf_app`, a Windows test environment, and locked dependencies. Record the interpreter and SQLite versions. Copy the reference material outside the import path. Use `tests/test_reference.py` to check the fixture manifest and run the nine original assertions. Preserve their expected limitations.
- [ ] **A2 · Stand up the catalog.** Create `model.py`, `store.py`, `policy.py` and `migrations/001.sql` under `shelf_app/`. Implement the minimum records for roots, files, locations, revisions, cards, members, annotations and evidence. In `tests/test_store.py` prove a repeated upsert creates one card and cannot overwrite a person’s note or cover.
- [ ] **A3 · Make the first screen real.** Introduce `scan.py`, `compose.py`, `query.py` and `ui/window.py`, `ui/gallery.py`, `ui/inspector.py`. Add one approved directory. Render progressively. Include a single-card title correction and cover paste backed by A2 so the proof can demonstrate persistence. In `tests/test_gallery.py` verify selection, keyboard navigation, reveal, path display, zero-result message and retained selection after refresh.
- [ ] **A4 · Make scripts understandable.** Implement `readers/script.py`. In `tests/test_scripts.py` check docstring-based purpose, PowerShell help, multiline source, comments that mention commands, dynamic operations, syntax errors and an unmistakable sentinel that would write a marker if executed. Assert no marker exists and the card exposes evidence.
- [ ] **A5 · Make artwork recognizable.** Implement `readers/image.py` and `readers/psd.py`. In `tests/test_artwork.py` compare a known flat image, real layered file and missing-composite case with reference exports. Require a real preview, an approximate label or an explicit unsupported state. Check portrait fit and a pasted cover after rescan.
- [ ] **A6 · Show what is inside a package.** Implement `readers/archive.py` and `readers/project.py`. In `tests/test_archive.py` prove a vague ZIP becomes a titled screenshot card, a logo loses to a real demo, and a truncated ZIP leaves the app usable. Scan only trusted fixtures until the worker boundary is verified.
- [ ] **A7 · Run the recognition trial.** Save the procedure and anonymous score sheet in `docs/recognition.md`. Run the test in section 12. Review misses before adding more categories. Record the biggest source of failed recognition and repeat with different examples.

### B · Make it useful every day

**Dependencies** — Start after A2. Integrate A3–A6 before the beta review. B1 and B2 precede broad drive scanning.

- [ ] **B1 · Contain expensive work.** Build `jobs.py`, `worker.py` and `cache.py`. In `tests/test_workers.py` force an over-budget image, hung parser, stale result, permission downgrade and crash. Each case must finish with a clear state. The next valid item must still render.
- [ ] **B2 · Preserve identity.** Build `identity.py` and `reconcile.py`. In `tests/test_identity.py` cover moves, same-path replacement, editor saves, hard links, overlapping roots, Unicode, case changes, removable volumes and path reuse. Separate unproven replacements from old annotations.
- [ ] **B3 · Watch and repair.** Build `watch.py`, `tray.py` and `ui/sources.py`. In `tests/test_watch.py` replay a burst, interrupted import, missing event, queue overflow, lock, sleep, pause and restart. Compare the reconciled catalog to an independent clean inventory.
- [ ] **B4 · Organize without moving files.** Implement `grouping.py` and the memberships, relation states, multiple collections, Inbox boundary and overrides in storage and UI. In `tests/test_grouping.py` confirm nested one-off scripts stay reachable, a dismissed relationship stays dismissed, and edits to one collection cannot mutate another.
- [ ] **B5 · Finish the inspector.** Add manual titles, notes, next actions, Save, manual cover reset, link, unlink, split, hide, undo and relink. In `tests/test_inspector.py` compare source hashes before and after a complete session. Reopen the catalog and verify all owner choices.
- [ ] **B6 · Make privacy reversible.** Add rule preview, metadata-only roots, exclusion refresh, derived-data purge and explicit forget. In `tests/test_privacy.py` change policy while a cover is being computed. Verify no cached image, indexed excerpt or late worker result leaks back. Check a pasted cover, linked cover, owner text and a restored backup against the policy in section 9. Check logs and exports for sensitive data.

### C · Make it safe to adopt

**Dependencies** — The personal beta passes B1–B6. Stop promotion if a source was modified or an owner decision was lost.

- [ ] **C1 · Import and recover.** Implement `legacy.py` and `backup.py`. In `tests/test_migration.py` import the same legacy fixture twice, interrupt halfway, supply a bad row and restore from backup. Confirm counts, byte equality of chosen covers, annotations, links, saved flags and rollback.
- [ ] **C2 · Measure scale.** Add `bench/catalog.py` and `bench/results.md`. Compare 1,000, 100,000 and 1,000,000 metadata entries, plus a mixed real preview set. Record database growth, peak memory, CPU, time, render latency, skipped items and cold versus warm behavior. Optimize measured hotspots.
- [ ] **C3 · Validate Windows.** Add `tests/test_windows.py` and `docs/windows-checklist.md`. Test the package on a clean standard account with no development tools. Verify long paths, Explorer reveal, file locks, removable media, online-only placeholders, clipboard images, tray shutdown, sign-in opt-in and control scaling.
- [ ] **C4 · Package and release.** Create `packaging/` with a repeatable [PySide6 deployment](https://doc.qt.io/qtforpython-6/deployment/deployment-pyside6-deploy.html), locked build inputs and third-party notices. In `docs/release.md` record build ID, checksum, supported readers, known limits, install, upgrade, rollback and uninstall results. Ensure package startup finds all reader libraries offline.

### Effort and dependencies

[Estimate] For one experienced desktop developer working full-time, allow 2–3 weeks for the proof, 3–5 additional weeks for daily use and 2–4 more for stabilization and packaging. This is a planning range of 7–12 weeks for A through C. It excludes optional extensions and assumes access to representative test data and a Windows test machine. Re-estimate after A7 using measured preview and migration results.

The core can be tested on the existing PC. Budget storage for the catalog, manual covers, the generated-art cap and backup copies. Measure bytes per item on a 1,000-item sample before projecting a full-drive footprint. Distribution signing, paid model access and dedicated hardware are separate decisions. Do not make them prerequisites for the recognition trial.

### D · Independent additions

Start each only after a passing core release. Pick the one that resolves the largest measured set of unrecognizable items.

- [ ] **D1 · Origin capture.** Build `extensions/browser/` and `shelf_app/origins.py`. Prove unique matching and redaction in `tests/test_origins.py`.
- [ ] **D2 · Local suggestions.** Build `shelf_app/suggestions.py`. In `tests/test_suggestions.py` reject missing evidence IDs, malformed output, attempted instructions in source and edits to locked fields. Compare with non-AI results.
- [ ] **D3 · New preview types.** Add one module per format under `shelf_app/readers/` and a matching `tests/test_media.py` case for correct, malformed and oversized inputs.
- [ ] **D4 · Continuity and display.** Add `shelf_app/share.py` only after designing the explicit field allowlist. In `tests/test_share.py` prove private cards and raw paths are absent, pairing is revocable, and a disconnected display shows a stale state.

## 12. Acceptance

### The recognition trial

The most important test is whether a forgotten item looks familiar. The following thresholds are proposed release goals. They have not been measured on Nexus.

1. Select 20 permitted, previously seen items with unhelpful names. Include four scripts, four designs, four tools or archives, four folders or packs and four projects. Set aside five additional ambiguous items as negative controls.
2. Make an answer key before presenting the cards. Record the actual function, intended artwork or project and correct folder for each item. Exclude personal material from shared test reports.
3. Give the tester a time-limited look at each automatically created card. Hide paths and raw filenames. Ask what it does or what work it belongs to. Record correct, uncertain and confidently wrong answers. No prior tagging, personal notes or manually chosen art in this round.
4. Use a matched set of ordinary filename-and-icon entries as a baseline. Swap the sets for a second tester or repeat after a delay with fresh items. Avoid testing the same answer twice in quick succession.
5. Target at least **16 of 20** recognized within five seconds, at least **3 of 4** in every category, **zero invented definitive purposes** on the five negative controls, and the right folder in two actions or fewer for every available item. Record manual corrections separately.
6. Recheck after a week. If recognition is weak, inspect misses by cause. Improve screenshot choice, grouping, source evidence or wording before expanding feature scope.

| Trial field | Record |
|---|---|
| Build and test set | Version, date, anonymized set ID, enabled readers |
| Recognition | Correct within five seconds out of 20 and per category |
| Baseline | Filename-and-icon score, median time and difference |
| Calibration | Unsupported confident claims out of 5, false joins, unknown items |
| Friction | Actions to reveal, manual interventions, lost selections |
| Follow-up | Three largest failure causes and next ticket |

### Release checks

| ID | Scenario | Observable pass condition | Ticket |
|---|---|---|---|
| R01 | Script with generic name and clear documentation | Meaning and evidence shown. No code executed. | A4 |
| R02 | PSD with and without usable composite | Actual artwork or labeled fallback. No substitute art presented as original. | A5 |
| R03 | Portable ZIP with a screenshot and README | Correct title and image. No extracted files on disk. | A6 |
| R04 | Mixed folder with 150 items and dependency trees | Eligible items remain reachable beyond the old 80-name limit. Dependency trees stay excluded. | B4 |
| R05 | File is saved 30 times during a long preview | Only the newest stable revision becomes current. One Inbox entry. | B1, B3 |
| R06 | Rename, same-name replacement, drive letter reused | Real moves keep decisions. Unrelated content inherits no private note. | B2 |
| R07 | Pull a drive during scan and reconnect later | Offline state, no mass deletion, then repair and preserved annotations. | B2, B3 |
| R08 | Pause, crash and miss several events | Restart catches up. Same inventory as a fresh scan. | B3 |
| R09 | Link files on separate drives and split a group | All references survive restart. Source paths and contents stay unchanged. | B4, B5 |
| R10 | Restricted root, malicious archive, huge image, filled cache | Clear skipped reasons, bounded work, responsive UI, no unauthorized writes or transfers. | B1, B6 |
| R11 | Restore after a broken upgrade | Previous catalog opens with identical manual data. Regenerable previews may rebuild. | C1 |
| R12 | Install and use offline on a clean Windows PC | Core workflow, clipboard, Explorer, settings and uninstall all tested. | C3, C4 |

### Additional review cases

- **Inventory boundaries · B4.** Scan an empty directory, an unknown extension, an explicitly added unknown file and an excluded directory. Compare the result to the inclusion table in section 9.
- **Cloud recall · C3.** On a Windows test account with an online-only sample, verify that indexing, thumbnail requests, repair and lookup leave it online-only. Repeat after the user makes it local.
- **Private covers · B6.** Change a root to metadata-only with manual and automatic art already cached. Reopen Shelf, use search and check linked cards. The restricted material must stay absent.

### Performance targets

Use a recorded Windows 11 machine profile and local SSD. Publish hardware, reader set, cache state, sample sizes and timings. Test slower removable storage separately. Treat the numbers as goals pending measurement.

| Measure | Initial target |
|---|---|
| Existing library startup | First usable cached page within 2 seconds on 100,000 entries |
| First import | First 12 eligible metadata cards within 5 seconds in a prepared local fixture. Covers stream separately. |
| Gallery interaction | 95th percentile input-to-response under 100 ms for 100 actions during a scan |
| New local save | 95th percentile stable-save-to-card under 10 seconds across 100 ordinary files. Heavy previews may remain pending. |
| Sustained use | Under 500 MiB for the idle UI with 100,000 entries. Under 1% average CPU while idle over five minutes. Measure workers separately. |
| Recovery and integrity | No source-content changes, no lost owner overrides, no duplicate active entries after a completed reconciliation |

## 13. Operations

**Backup.** Use the [SQLite online backup API](https://www.sqlite.org/backup.html) or a consistent closed-database snapshot. Include owner covers, annotations, relations, collection order, exclusions and source mappings. Capture a manifest and format version. Exclude disposable thumbnail files. Keep a rolling seven local daily backups by default with a visible storage limit and an explicit export location for a separate drive. The catalog backup contains private information and does not back up the original projects.

**Restore.** Pause jobs, copy the current database to a recovery location and restore into staging. Verify integrity, foreign keys, schema version and manual-cover counts. Reattach drives explicitly where identity is uncertain. Switch catalogs only after verification. Rebuild derived previews. If anything fails, reopen the prior catalog with monitoring paused.

**Failure handling.** Show per-root health, queue depth, last successful scan and counts by skip reason. Offer **Retry failed**, **Rebuild generated previews**, **Repair this folder** and **Export redacted diagnostics**. On disk-full conditions stop writes, preserve manual data, signal unsaved edits and offer cache cleanup. Keep rotating logs local, with a proposed cap of 10 MiB and seven days.

**Updates.** Test upgrades against a copy. Preserve the last compatible executable and a pre-upgrade backup. A rollback must use their matching schema versions. Uninstall should offer to retain the catalog and disclose what remains. Never send an uninstaller into approved source trees.

**Release record.** Keep build version, dependency lock, test results, recognition trial, Windows screenshots, benchmark report, migration log, recovery demonstration and unresolved issues together. Block release on source mutation, silent data loss, unintended execution, misleading high-confidence claims about unknown files or an unbounded parser.

## 14. First assignment

Return here for the first development session. The long-term plan should not turn the first milestone into a rewrite of everything on the PC.

> **Build the first recognition demo for Shelf.** Start with A1–A6 and the trusted test collection. Keep the original prototype and its database intact. Create a small Windows gallery that shows a generic Python script, a PowerShell example, a PSD, a ZIP with a README and screenshot, and an assorted folder. Show real cover art or defensible purpose evidence. Include one deliberately ambiguous file. Let the person reveal the source, correct a label, paste a cover, and rescan without losing the correction. Do not scan the user's real drives during development. Return a runnable build, the single launch command, screenshots, test results, a short list of unsupported cases and the next failing acceptance check. Leave model inference, full-drive monitoring, remote access and physical displays for their scheduled phases.

**First review**

- [ ] Walk through all six examples without search or prior tagging.
- [ ] Explain why every title and cover was selected.
- [ ] Confirm a blank or misleading filename does not imply a fabricated purpose.
- [ ] Show a manual correction after restart and rescan.
- [ ] Verify the source inventory and contents are unchanged.
- [ ] Record the recognition trial before expanding to the real archive.

### Record each handoff

| Field | What the builder records |
|---|---|
| Build and scope | Commit, ticket IDs, build artifact and supported Windows versions |
| Verification | Exact commands, pass and fail counts, skipped cases, screenshot and benchmark paths |
| User data | Schema version, backup location, recovery test and any catalog changes |
| Next session | Smallest incomplete acceptance case, known issue and recommended next ticket |

### Decision log

| Decision | Starting position | Revisit when |
|---|---|---|
| Physical organization | Keep originals in place and use collections | An explicit requirement for managed copies exists |
| Desktop technology | Reuse validated Python logic with a PySide6 desktop | Packaging or measured responsiveness misses the targets |
| Automation | Watch only approved locations, with visible state | The owner changes privacy or startup preferences |
| AI | Optional and local, after the deterministic trial | A measured gap justifies additional inference |
| Hardware | Standalone Windows app first | The gallery already makes forgotten work recognizable |

**Definition of done** — A person can save something on a whim, leave it alone for months and confidently recognize it again without remembering the name, filing it by hand or reconstructing their own history.

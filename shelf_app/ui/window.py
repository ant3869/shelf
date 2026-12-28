"""Three panes: rail, gallery, inspector. Owns the catalog on the UI thread; scanning runs in a worker thread."""
from __future__ import annotations

import io
import logging
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
from threading import Event
from typing import Callable

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
                               QSplitter, QVBoxLayout, QWidget)

from .. import __version__, compose, grouping, privacy, query, scan, visuals
from ..jobs import LocalRunner, Runner, WorkerRunner
from ..model import ReaderError
from ..policy import DEFAULT_LIMITS, Limits
from ..readers import image as image_reader
from ..store import LINKED, Store
from .gallery import CardModel, GalleryView
from .inspector import MEMBER_PAGE, Inspector
from .sources import SourcesPanel
from .style import ASSETS, app_icon, fonts, install_bundled_fonts, qpalette, stylesheet
from .watching import WatchController
from ..theme import DARK

log = logging.getLogger(__name__)
REFRESH_DELAY_MS = 350
CHANGES_FILES = ("rename", "delete", "write", "copy")

def reveal_in_explorer(path: Path) -> None:
    """Show the original in Explorer. Never launches it."""
    if sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{path}"])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


class ScanThread(QThread):
    """Reads the disk and builds entries. It never touches the catalog."""

    entry = Signal(object)
    finished_scan = Signal(object)

    def __init__(self, root_id: str, root: Path, known: dict, limits: Limits, isolate: bool = True,
                 scopes: tuple[str, ...] | None = None, rules: privacy.ScanRules | None = None) -> None:
        super().__init__()
        self.root_id, self.root, self.known, self.limits, self.scopes = root_id, root, known, limits, scopes
        self.cancel = Event()
        self.report = scan.ScanReport(rules=rules or privacy.ScanRules())  # the folder's privacy choices, read on the UI thread
        # Untrusted files are read in a worker process with time and memory limits; tests may read in-process.
        self.runner: Runner = WorkerRunner() if isolate else LocalRunner()

    def stop(self) -> None:
        """Ask the scan to end now, even if a reader is in the middle of a file."""
        self.cancel.set()
        self.runner.abort()

    def run(self) -> None:
        try:
            walks = ([scan.scan(self.root, self.known, self.cancel, self.limits, self.report, self.runner)]
                     if self.scopes is None else
                     [scan.scan_scope(self.root, s, self.known, self.cancel, self.limits, self.report, self.runner)
                      for s in self.scopes])
            for walk in walks:
                for item in walk:
                    self.entry.emit(item)
        except Exception:  # noqa: BLE001 - report it; never leave the UI waiting
            log.exception("scan stopped unexpectedly")
            self.report.errors.append("The scan stopped unexpectedly.")
            self.report.complete = False
        finally:
            self.runner.close()
        self.finished_scan.emit(self.report)


def evidence_text(view: compose.CardView) -> str:
    lines = [view.title, "", f"Reader: {view.reader or 'none yet'}    Result: {view.outcome}",
             f"File revision: {view.file_revision}" + ("    (preview is being refreshed)" if view.cover_stale else ""),
             f"Title: {view.title_why}", f"Cover: {view.cover_why}" + (f" [{view.cover_label}]" if view.cover_label else ""),
             f"Original: {view.abs_path}", ""]
    source: list[str] = []
    if view.kind in ("python", "powershell") and view.abs_path.is_file():
        try:
            with view.abs_path.open("rb") as handle:
                source = handle.read(DEFAULT_LIMITS.text_bytes).decode("utf-8", "replace").splitlines()
        except OSError:
            source = []
    lines.append("What the reader found:" if view.claims else "The reader found no claims it can defend.")
    for claim in view.claims:
        place = f", line {claim.line}" if claim.line else ""
        flag = "   <- can change files" if claim.field == "operation" and any(w in claim.text.lower() for w in CHANGES_FILES) else ""
        lines.append(f"  [{claim.basis}{place}] {claim.text}{flag}")
        if claim.line and 0 < claim.line <= len(source):
            lines.append(f"      {claim.line:>4} | {source[claim.line - 1][:160]}")
    if view.warnings:
        lines += ["", "Limits and warnings:"] + [f"  {w}" for w in view.warnings]
    return "\n".join(lines)


class MainWindow(QMainWindow):
    def __init__(self, store: Store, *, reveal: Callable[[Path], None] = reveal_in_explorer,
                 pick_folder: Callable[[], Path | None] | None = None, limits: Limits = DEFAULT_LIMITS,
                 isolate: bool = True) -> None:
        super().__init__()
        self.store, self.limits, self._reveal, self.isolate = store, limits, reveal, isolate
        self._pick_folder = pick_folder or self._dialog_pick_folder
        self.flt = query.Filter()
        self._views: list[compose.CardView] = []
        self._titles: dict[str, str] = {}
        self._undo: list[tuple[str, Callable[[], bool]]] = []  # this session's organizing changes, newest last
        self._thread: ScanThread | None = None
        self._write_failures = 0
        self._queue: list[tuple[str, tuple[str, ...] | None]] = []  # (root id, top-level names, or None for everything)
        self._scopes: tuple[str, ...] | None = None  # what the running scan covers
        self._scan_started = datetime.now(timezone.utc)
        self._seen: set[str] = set()
        self.modal_dialogs = True  # tests and screenshots switch this off
        self.setWindowTitle("Shelf")
        self.setWindowIcon(app_icon())
        self.resize(1360, 820)
        install_bundled_fonts()
        sans, mono = fonts()  # Outfit and JetBrains Mono when installed, else the kit's documented fallbacks
        self.setPalette(qpalette(DARK))
        self.setStyleSheet(stylesheet(DARK, sans, mono))

        self.model = CardModel(lambda view: compose.cover_png(self.store, view))
        self.gallery = GalleryView(self.model, DARK)
        self.inspector = Inspector()
        self.sources = SourcesPanel()
        self._build_rail()

        splitter = QSplitter()
        splitter.addWidget(self.rail)
        splitter.addWidget(self.gallery)
        splitter.addWidget(self.inspector)
        splitter.setStretchFactor(1, 1)
        splitter.setCollapsible(0, False)
        splitter.setSizes([232, 740, 388])
        self.setCentralWidget(splitter)
        self.count_label = QLabel("")
        self.count_label.setTextFormat(Qt.TextFormat.PlainText)
        self.statusBar().addPermanentWidget(self.count_label)

        self.gallery.current_card_changed.connect(lambda _view: self._show_current())
        self.gallery.activated_card.connect(lambda _id: self.reveal_current())
        self.gallery.paste_requested.connect(self.paste_cover)
        self.inspector.edit_requested.connect(self.apply_edit)
        self.inspector.paste_cover.connect(self.paste_cover)
        self.inspector.undo_cover.connect(self.undo_cover)
        self.inspector.reveal.connect(self.reveal_current)
        self.inspector.copy_path.connect(self.copy_path)
        self.inspector.show_evidence.connect(self.show_evidence)
        self.inspector.more_members.connect(self._more_members)
        self.inspector.collection_toggled.connect(self.toggle_collection)
        self.inspector.seen_requested.connect(self.mark_seen)
        self.inspector.relation_decided.connect(self.decide_relation)
        self.inspector.hide_requested.connect(self.hide_card)
        self.inspector.link_requested.connect(lambda _id: self.link_cards())
        self.inspector.split_requested.connect(self.split_card)
        self.inspector.relink_requested.connect(lambda _id: self.relink_card())
        self.inspector.overview.family_chosen.connect(lambda key: self._choose(self.kind_box, f"family:{key}"))
        self.inspector.overview.age_chosen.connect(lambda key: self._choose(self.age_box, key))
        self.inspector.overview.card_chosen.connect(self.open_from_overview)
        self.sources.add_requested.connect(self.add_folder_dialog)
        self.sources.rescan_requested.connect(self.rescan_all)
        self.sources.stop_requested.connect(self.stop_scan)
        self.sources.privacy_requested.connect(self.open_privacy)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self.watching = WatchController(self)
        self.refresh()
        self.watching.start()

    # ---------------------------------------------------------------- rail and filters

    def _build_rail(self) -> None:
        self.rail = QWidget()
        self.rail.setFixedWidth(232)
        col = QVBoxLayout(self.rail)
        col.setContentsMargins(12, 12, 12, 12)
        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QPixmap(str(ASSETS / "shelf-64.png")).scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAccessibleName("Shelf logo")
        title = QLabel("Shelf")
        title.setObjectName("appTitle")
        brand.addWidget(logo)
        brand.addWidget(title, 1)
        col.addLayout(brand)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setAccessibleName("Sections and collections")
        self._nav_entries: list[tuple[str, str]] = []
        self._rebuild_nav()
        self.nav.currentRowChanged.connect(self._filters_changed)
        col.addWidget(self.nav)
        shelf_actions = QHBoxLayout()
        self.new_collection_button = QPushButton("New collection")
        self.new_collection_button.clicked.connect(lambda: self.new_collection())
        self.delete_collection_button = QPushButton("Delete")
        self.delete_collection_button.setAccessibleName("Delete collection")
        self.delete_collection_button.setToolTip("Delete the selected collection. Its items are not deleted.")
        self.delete_collection_button.clicked.connect(lambda: self.delete_collection())
        self.seen_all_button = QPushButton("Mark all seen")
        self.seen_all_button.clicked.connect(self.mark_all_seen)
        shelf_actions.addWidget(self.new_collection_button)
        shelf_actions.addWidget(self.delete_collection_button)
        col.addLayout(shelf_actions)
        col.addWidget(self.seen_all_button)
        self.undo_button = QPushButton("Undo")
        self.undo_button.setAccessibleName("Undo last change")
        self.undo_button.setEnabled(False)
        self.undo_button.clicked.connect(self.undo_last)
        col.addWidget(self.undo_button)
        self.delete_collection_button.setEnabled(False)
        self.seen_all_button.hide()
        self.kind_box = QComboBox()
        self.kind_box.setAccessibleName("Filter by kind")
        self.kind_box.addItem("All kinds", "")
        for family in (*visuals.FAMILIES, visuals.OTHER):
            if family.key != "other":
                self.kind_box.addItem(f"{family.label} (all)", f"family:{family.key}")
        for key, label in compose.KIND_LABELS.items():
            if key != "file":
                self.kind_box.addItem(label, key)
        self.kind_box.currentIndexChanged.connect(self._filters_changed)
        col.addWidget(self.kind_box)
        self.age_box = QComboBox()
        self.age_box.setAccessibleName("Filter by when you last touched it")
        self.age_box.addItem("Any time", "")
        for bucket in visuals.AGE_BUCKETS:
            self.age_box.addItem(f"Touched: {bucket.label.lower()}", bucket.key)
        self.age_box.currentIndexChanged.connect(self._filters_changed)
        col.addWidget(self.age_box)
        self.individual = QCheckBox("Show individual items")
        self.individual.toggled.connect(self._filters_changed)
        col.addWidget(self.individual)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter (optional)")
        self.search.setAccessibleName("Filter text")
        self.search.textChanged.connect(self._filters_changed)
        col.addWidget(self.search)
        col.addStretch(1)
        col.addWidget(self.sources)
        self.version_label = QLabel(f"Shelf v{__version__}")
        self.version_label.setObjectName("muted")
        self.version_label.setAccessibleName("Shelf version")
        col.addWidget(self.version_label)

    def _nav_key(self) -> str:
        item = self.nav.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else "library"

    def _rebuild_nav(self) -> None:
        """Library, Inbox, Saved, In progress, then the owner's collections. Keeps the selection by key, not row."""
        collections = self.store.collections()
        inbox = len(query.select(self._views, query.Filter("inbox")))  # the badge counts what the Inbox will show
        entries = [("library", "Library"), ("inbox", f"Inbox ({inbox})" if inbox else "Inbox"), ("saved", "Saved"),
                   ("in_progress", "In progress")]
        entries += [(f"collection:{cid}", f"{name} ({n})") for cid, name, n in collections]
        hidden = len(query.select(self._views, query.Filter("hidden")))
        if hidden:
            entries.append(("hidden", f"Hidden ({hidden})"))
        if entries == self._nav_entries:
            return
        keep = self._nav_key() if self._nav_entries else "library"
        self._nav_entries = entries
        self.nav.blockSignals(True)
        self.nav.clear()
        for key, label in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.nav.addItem(item)
        row = next((i for i, (key, _) in enumerate(entries) if key == keep), 0)
        self.nav.setCurrentRow(row)
        self.nav.blockSignals(False)
        rows = min(len(entries), 9)
        self.nav.setFixedHeight(rows * 28 + 8)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        if row == 0 and keep != "library":  # the selected collection was deleted: fall back to the library
            self._filters_changed()

    def show_section(self, key: str) -> None:
        """Select 'library', 'inbox', 'saved', 'in_progress' or 'collection:<id>' in the rail."""
        row = next((i for i, (k, _) in enumerate(self._nav_entries) if k == key), -1)
        if row >= 0:
            self.nav.setCurrentRow(row)

    def _filters_changed(self, *_args) -> None:
        key = self._nav_key()
        section, _, collection = key.partition(":")
        kind = self.kind_box.currentData() or ""
        family = visuals.family(kind.partition(":")[2]) if kind.startswith("family:") else None
        kinds = frozenset(family.kinds) if family else frozenset({kind}) if kind else frozenset()
        self.flt = query.Filter(section, kinds, self.search.text(), self.individual.isChecked(), collection,
                                self.age_box.currentData() or "")
        self.delete_collection_button.setEnabled(section == "collection")
        self.seen_all_button.setVisible(section == "inbox")
        self.refresh()

    # ---------------------------------------------------------------- collections, Inbox and relations

    def new_collection(self, name: str | None = None) -> bool:
        if name is None:
            name, ok = QInputDialog.getText(self, "New collection", "Name:") if self.modal_dialogs else ("", False)
            if not ok:
                return False
        outcome = self.store.create_collection(name)
        if not outcome.ok:
            self.status(f"Could not make the collection: {outcome.reason}.")
            return False
        self.refresh()
        self.show_section(f"collection:{outcome.reason}")
        return True

    def delete_collection(self, confirmed: bool | None = None) -> None:
        """Remove the selected collection. Its cards and files stay where they are."""
        section, _, cid = self._nav_key().partition(":")
        if section != "collection":
            return
        if confirmed is None:
            confirmed = not self.modal_dialogs or QMessageBox.question(
                self, "Delete collection", "Delete this collection? The items in it are not deleted.") == QMessageBox.StandardButton.Yes
        if confirmed:
            self.store.delete_collection(cid)
            self.refresh()

    def toggle_collection(self, card_id: str, collection_id: str, member: bool) -> None:
        if self.store.set_membership(collection_id, card_id, member).ok:
            self._remember("collection change", lambda: self.store.set_membership(collection_id, card_id, not member).ok)
        else:
            self.status("Could not change that collection.")
        self.refresh()

    def mark_seen(self, card_id: str) -> None:
        self.store.mark_seen([card_id])
        self.refresh()

    def mark_all_seen(self) -> None:
        self.store.mark_seen([v.id for v in query.select(self._views, self.flt)])  # only what the Inbox is showing now
        self.refresh()

    def decide_relation(self, subject: str, other: str, kind: str, state: str) -> None:
        before = next((r["state"] for r in self.store.relations(subject)
                       if (r["subject"], r["other"], r["kind"]) == (subject, other, kind)), None)
        if self.store.decide_relation(subject, other, kind, state).ok and before:
            self._remember("relation change", lambda: self.store.decide_relation(subject, other, kind, before).ok)
        self.refresh()

    def _relation_rows(self, view: compose.CardView) -> list[tuple[str, str, str, str, str]]:
        """(subject, other, kind, state, text) for each suggestion or confirmed link that names this card."""
        rows = []
        for r in self.store.relations(view.id):
            if r["state"] == "rejected":
                continue
            mine = r["subject"] == view.id
            title = self._titles.get(r["other"] if mine else r["subject"], "another card")
            if r["kind"] == LINKED:
                rows.append((r["subject"], r["other"], r["kind"], r["state"], f"Linked to {title}."))
                continue
            lead = ("Export of" if mine else "Exported as") if r["state"] == "confirmed" else ("May be an export of" if mine else "May be exported as")
            rows.append((r["subject"], r["other"], r["kind"], r["state"], f"{lead} {title}. {r['evidence']}."))
        return rows

    # ---------------------------------------------------------------- hide, link, split, relink and undo

    def _remember(self, label: str, undo: Callable[[], bool]) -> None:
        """Keep a way back for this session. Undo changes the catalog only, never a file."""
        self._undo = [*self._undo[-19:], (label, undo)]
        self._sync_undo_button()

    def _sync_undo_button(self) -> None:
        self.undo_button.setEnabled(bool(self._undo))
        self.undo_button.setToolTip(f"Undo: {self._undo[-1][0]}" if self._undo else "Nothing to undo")

    def undo_last(self) -> None:
        if not self._undo:
            return
        label, undo = self._undo[-1]
        self._undo = self._undo[:-1]
        self._sync_undo_button()
        self.status(f"Undid: {label}." if undo() else f"Could not undo {label}: something changed since.")
        self.refresh()

    def hide_card(self, card_id: str, hidden: bool = True) -> None:
        if self.store.set_hidden(card_id, hidden).ok:
            self._remember("hide" if hidden else "show again", lambda: self.store.set_hidden(card_id, not hidden).ok)
            self.status("Hidden. Find it under Hidden in the rail." if hidden else "Shown again.")
        self.refresh()

    def link_cards(self, other_id: str | None = None, card_id: str | None = None) -> None:
        """Link the selected card (or `card_id`) to another one, chosen from a list unless `other_id` is given."""
        view = self.gallery.current_view()
        card_id = card_id or (view.id if view else None)
        if card_id is None:
            return
        if other_id is None:
            choices = {f"{v.title}  ·  {v.abs_path}": v.id for v in sorted(self._views, key=lambda v: v.sort_title) if v.id != card_id}
            if not self.modal_dialogs or not choices:
                return
            text, ok = QInputDialog.getItem(self, "Link", "Link this card to:", list(choices), 0, False)
            if not ok:
                return
            other_id = choices[text]
        first, second = sorted((card_id, other_id))
        if self.store.link(card_id, other_id).ok:
            self._remember("link", lambda: self.store.decide_relation(first, second, LINKED, "rejected").ok)
        else:
            self.status("Could not link those cards.")
        self.refresh()

    def split_card(self, card_id: str, split: bool = True) -> None:
        """Pull an item out of its group, or put it back."""
        outcome = self.store.split(card_id) if split else self.store.unsplit(card_id)
        if outcome.ok:
            self._remember("split from group" if split else "return to group",
                           lambda: (self.store.unsplit(card_id) if split else self.store.split(card_id)).ok)
        else:
            self.status(f"Could not do that: {outcome.reason}.")
        self.refresh()

    def relink_card(self, old_id: str | None = None, confirmed: bool | None = None) -> None:
        """Give the selected card the notes of one that lost its file. The owner picks the old card and confirms."""
        view = self.gallery.current_view()
        if view is None:
            return
        if old_id is None:
            labels = {f"{label}  ·  was {path}": i for i, label, path in self.store.relink_candidates(view.id)}
            if not self.modal_dialogs or not labels:
                return
            text, ok = QInputDialog.getItem(self, "Reuse notes", f"Give “{view.title}” the notes, cover and collections of:",
                                            list(labels), 0, False)
            if not ok:
                return
            old_id = labels[text]
        if confirmed is None:
            confirmed = not self.modal_dialogs or QMessageBox.question(
                self, "Reuse notes", "Use these notes for the file now at this path? Only do this if it is the same work."
            ) == QMessageBox.StandardButton.Yes
        if not confirmed:
            return
        outcome = self.store.relink(old_id, view.id)
        if not outcome.ok:
            self.status(f"Could not reuse the notes: {outcome.reason}.")
            return
        new_id = view.id
        self.refresh()
        after = next(v.edit_version for v in self._views if v.id == new_id)
        self._remember("reuse notes", lambda: self.store.unrelink(old_id, new_id, after).ok)

    # ---------------------------------------------------------------- showing cards

    def refresh(self) -> None:
        """Reload cards. Selection and the top visible card stay anchored; order changes only here."""
        current, top = self.gallery.current_view(), self.gallery.top_card_id()
        self._views = [compose.compose(c) for c in self.store.cards()]
        self._titles = {v.id: v.title for v in self._views}
        self._beside = Counter(v.abs_path.parent for v in self._views if not v.parent_id)  # cards per folder, for "beside N others"
        self.inspector.set_overview(visuals.overview(query.select(self._views, query.Filter()), time.time()))
        self._rebuild_nav()
        visible = query.select(self._views, self.flt)
        roots = self.store.roots()
        self.gallery.empty_text = query.empty_message(self.flt, len(self._views), len(roots))
        stable = self.model.set_views(visible)
        if not stable:
            row = self.model.row_of(top) if top else -1
            if row >= 0:
                self.gallery.scrollTo(self.model.index(row), self.gallery.ScrollHint.PositionAtTop)
        if current:
            row = self.model.row_of(current.id)
            if row >= 0:
                self.gallery.select_row(row, scroll=False)
        self._show_current()
        self.count_label.setText(f"{len(visible)} of {len(self._views)} cards")
        self.sources.set_roots([(r["id"], r["name"], r["last_scan"]) for r in roots],
                               {r["id"]: bool(r["watch"]) for r in roots})
        self.sources.set_busy(self._thread is not None)

    def schedule_refresh(self) -> None:
        if not self._timer.isActive():
            self._timer.start(REFRESH_DELAY_MS)

    def _show_current(self) -> None:
        view = self.gallery.current_view()
        if view is None:
            self.inspector.clear()
            return
        members = self.store.members_page(view.id, 0, MEMBER_PAGE) if view.members else []
        self.inspector.set_card(view, self.model.pixmap(view), members, view.members)
        self.inspector.set_collections([(cid, name) for cid, name, _ in self.store.collections()], view.collections)
        self.inspector.set_relations(self._relation_rows(view))
        self.inspector.set_organize(bool(self.store.relink_candidates(view.id)))
        advice = visuals.guidance(view, time.time(), max(0, self._beside[view.abs_path.parent] - 1),
                                  len(self.store.relations(view.id, "confirmed")))
        self.inspector.set_guidance(advice.why, advice.how)

    def _more_members(self) -> None:
        view = self.gallery.current_view()
        if view:
            self.inspector.append_members(self.store.members_page(view.id, self.inspector.member_offset, MEMBER_PAGE),
                                          view.members)

    @staticmethod
    def _choose(box: QComboBox, data: str) -> None:
        """Pick the entry with this data in a filter box (which refreshes the gallery); the same entry again clears it."""
        index = box.findData(data)
        box.setCurrentIndex(0 if index == box.currentIndex() else max(index, 0))

    def open_from_overview(self, card_id: str) -> None:
        """A card chosen from the overview: show everything again, so the card is certainly in the gallery, then select it."""
        for box in (self.kind_box, self.age_box):
            box.blockSignals(True)
            box.setCurrentIndex(0)
            box.blockSignals(False)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.nav.setCurrentRow(0)
        self._filters_changed()
        self.select_card(card_id)

    def select_card(self, card_id: str) -> None:
        row = self.model.row_of(card_id)
        if row >= 0:
            self.gallery.select_row(row)

    def status(self, text: str) -> None:
        self.statusBar().showMessage(text, 7000)

    # ---------------------------------------------------------------- owner edits

    def apply_edit(self, card_id: str, patch: dict) -> bool:
        view = next((v for v in self._views if v.id == card_id), None)
        if view is None:
            return False
        outcome = self.store.edit(card_id, view.edit_version, patch)
        if not outcome.ok:
            self.status("This card changed elsewhere. It was reloaded; please make the edit again."
                        if outcome.reason == "stale edit" else f"Could not save: {outcome.reason}")
        self.refresh()
        return outcome.ok

    def paste_cover(self) -> None:
        view = self.gallery.current_view()
        if view is None:
            return
        picture = QGuiApplication.clipboard().image()
        if picture.isNull():
            self.status("There is no picture on the clipboard.")
            return
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        picture.save(buffer, "PNG")
        try:
            png, _ = image_reader.load_cover(io.BytesIO(bytes(buffer.data())), self.limits)
        except ReaderError as err:
            self.status(err.message)
            return
        if self.apply_edit(view.id, {"cover": png}):
            self.status("Cover replaced. Undo is in the inspector.")

    def undo_cover(self) -> None:
        view = self.gallery.current_view()
        if view is None:
            return
        if self.store.undo_cover(view.id, view.edit_version).ok:
            self.refresh()
        else:
            self.status("Nothing to undo, or this card changed elsewhere.")

    # ---------------------------------------------------------------- the way back

    def reveal_current(self) -> None:
        view = self.gallery.current_view()
        if view is None:
            return
        if not view.abs_path.exists():
            self.status(f"The original is missing: {view.abs_path}")
            return
        self._reveal(view.abs_path)

    def copy_path(self) -> None:
        view = self.gallery.current_view()
        if view:
            QGuiApplication.clipboard().setText(str(view.abs_path))
            self.status("Path copied.")

    def show_evidence(self) -> None:
        view = self.gallery.current_view()
        if view is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Evidence")
        dialog.resize(720, 460)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(evidence_text(view))
        text.setReadOnly(True)
        text.setObjectName("evidence")
        text.setAccessibleName("Evidence")
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        layout.addWidget(text)
        layout.addWidget(close)
        self.evidence_dialog = dialog
        if self.modal_dialogs:
            dialog.exec()
        else:
            dialog.show()

    # ---------------------------------------------------------------- sources and scanning

    def _dialog_pick_folder(self) -> Path | None:
        chosen = QFileDialog.getExistingDirectory(self, "Add a folder to Shelf")
        return Path(chosen) if chosen else None

    def add_folder_dialog(self) -> None:
        path = self._pick_folder()
        if path:
            self.add_folder(path)

    def add_folder(self, path: Path, blocking: bool = False) -> str:
        root_id = self.store.add_root(path)
        self.refresh()
        if blocking:
            self.scan_now(root_id)
        else:
            self._enqueue(root_id)
        return root_id

    def rescan_all(self) -> None:
        for root in self.store.roots():
            self._enqueue(root["id"])

    def scan_now(self, root_id: str) -> None:
        """Synchronous scan on this thread, for tests and screenshots."""
        root = Path(next(r["base_path"] for r in self.store.roots() if r["id"] == root_id))
        report = scan.ingest(self.store, root_id, root, limits=self.limits)
        self.status(self._summary(report))
        self.refresh()

    def _enqueue(self, root_id: str, scopes: tuple[str, ...] | None = None) -> None:
        """Queue a scan of the whole folder, or of the named top-level items. Whole-folder work absorbs scoped work."""
        queued = next(((i, s) for i, (rid, s) in enumerate(self._queue) if rid == root_id), None)
        if queued is None:
            self._queue.append((root_id, scopes))
        elif queued[1] is not None:  # an existing scoped entry widens; an existing whole-folder entry already covers this
            merged = None if scopes is None else tuple({s.casefold(): s for s in queued[1] + scopes}.values())
            self._queue[queued[0]] = (root_id, merged)
        if self._thread is None:
            self._next_scan()

    def _next_scan(self) -> None:
        if not self._queue:
            return
        root_id, scopes = self._queue.pop(0)
        root = Path(next(r["base_path"] for r in self.store.roots() if r["id"] == root_id))
        self._seen, self._scopes = set(), scopes
        self._scan_started = datetime.now(timezone.utc)  # "a minute apart" is measured between walk starts, not ends
        self._thread = ScanThread(root_id, root, self.store.known(root_id), self.limits, self.isolate, scopes,
                                  privacy.rules_for(self.store, root_id))
        self._thread.entry.connect(lambda item, rid=root_id: self._on_entry(rid, item))
        self._thread.finished_scan.connect(lambda report, rid=root_id: self._on_done(rid, report))
        self.sources.set_busy(True)
        self.sources.set_status(f"Scanning {root.name}…")
        self._thread.start()

    def _on_entry(self, root_id: str, item: scan.Entry) -> None:
        try:
            scan.apply_entry(self.store, root_id, item, self._seen)
        except Exception as exc:  # noqa: BLE001 - a failed write must be counted, never silently dropped
            log.warning("could not store %s: %s", item.rel, type(exc).__name__)
            self._write_failures += 1
            return
        self.sources.set_status(f"Scanning… {item.rel}")
        self.schedule_refresh()

    def _on_done(self, root_id: str, report: scan.ScanReport) -> None:
        thread, self._thread = self._thread, None
        try:
            if self._write_failures:
                report.errors.append(f"{self._write_failures} items could not be saved")
            complete = report.complete and not report.errors
            for scope in self._scopes if self._scopes is not None else (None,):
                report.missing += self.store.finish_scan(root_id, self._seen, complete, scope, self._scan_started,
                                                         report.complete)
            grouping.refresh_relations(self.store)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not finish scan: %s", type(exc).__name__)
            self.status("The scan could not be finished. Nothing was removed.")
        finally:
            self._write_failures = 0
            self.watching.scan_finished(root_id, report.complete and not report.errors)
            if thread:
                thread.wait()
            self.sources.set_status(self._summary(report))
            self.refresh()
            self._next_scan()

    @staticmethod
    def _summary(report: scan.ScanReport) -> str:
        parts = [f"{report.entries} cards"]
        if report.skipped:
            parts.append("skipped " + ", ".join(f"{n} {why}" for why, n in report.skipped.most_common()))
        if report.errors:
            parts.append(f"{len(report.errors)} folder(s) could not be read")
        if report.missing:
            parts.append(f"{report.missing} file(s) missing")
        state = "Scan complete" if report.complete else "Scan stopped; the next scan picks up from here"
        return f"{state}: " + " · ".join(parts)

    # ---------------------------------------------------------------- privacy (B6)

    @staticmethod
    def _affects(p: privacy.Preview) -> str:
        pasted = f", including {p.pasted_covers} you pasted (those cannot be rebuilt)" if p.pasted_covers else ""
        return (f"{p.cards} cards are affected: {p.readings} stored descriptions and {p.covers} pictures would be removed{pasted}. "
                f"Your own titles and notes ({p.owner_text}) stay. No original file is touched.")

    def _confirm(self, title: str, text: str, confirmed: bool | None) -> bool:
        if confirmed is not None:
            return confirmed
        return not self.modal_dialogs or QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def _privacy_changed(self, root_id: str, rescan: bool) -> None:
        self.refresh()
        if rescan:
            self._enqueue(root_id)

    def set_privacy(self, root_id: str, mode: str, confirmed: bool | None = None) -> bool:
        """Metadata only purges stored readings and pictures at once and cancels reading; full access rebuilds automatic previews."""
        if mode == privacy.METADATA_ONLY and not self._confirm(
                "Metadata only", self._affects(privacy.preview_privacy(self.store, root_id)) + " Continue?", confirmed):
            return False
        self.stop_scan()  # a reader already running must not outlive the choice
        outcome = privacy.set_privacy(self.store, root_id, mode)
        if outcome.ok:
            self.status("This folder is now metadata only." if mode == privacy.METADATA_ONLY else
                        "This folder is read normally again; previews are being rebuilt.")
        else:
            self.status(f"Could not change privacy: {outcome.reason}.")
        self._privacy_changed(root_id, rescan=outcome.ok and mode == privacy.FULL)
        return outcome.ok

    def add_exclusion(self, root_id: str, rel: str, confirmed: bool | None = None) -> bool:
        if not self._confirm("Exclude", self._affects(privacy.preview_exclusion(self.store, root_id, rel)) +
                             " The cards leave the shelf and the path is never read. Continue?", confirmed):
            return False
        self.stop_scan()
        outcome = privacy.add_exclusion(self.store, root_id, rel)
        self.status("Excluded." if outcome.ok else f"Could not exclude that: {outcome.reason}.")
        self._privacy_changed(root_id, rescan=False)
        return outcome.ok

    def remove_exclusion(self, root_id: str, rel: str) -> bool:
        outcome = privacy.remove_exclusion(self.store, root_id, rel)
        self.status("No longer excluded; scanning." if outcome.ok else f"Could not change that: {outcome.reason}.")
        self._privacy_changed(root_id, rescan=outcome.ok)
        return outcome.ok

    def forget_root(self, root_id: str, confirmed: bool | None = None, export_to: Path | None = None) -> bool:
        """Erase this folder's cards and notes from the catalog; it is not imported again until allowed. Originals stay."""
        p = privacy.preview_forget(self.store, root_id)
        text = (f"Forget this folder? {p.cards} cards, {p.owner_text} of them with your own words, are erased from the catalog "
                "and the folder is not imported again until you allow it. Original files are not touched. Backups may keep older data.")
        if not self._confirm("Forget folder", text, confirmed):
            return False
        if export_to is not None:
            privacy.export_owner_text(self.store, root_id, export_to)
        self.stop_scan()
        self.watching.set_watch(root_id, False)
        outcome = privacy.forget_root(self.store, root_id)
        self.status("Forgotten." if outcome.ok else f"Could not forget that folder: {outcome.reason}.")
        self._privacy_changed(root_id, rescan=False)
        return outcome.ok

    def allow_again(self, root_id: str) -> bool:
        outcome = privacy.allow_again(self.store, root_id)
        self._privacy_changed(root_id, rescan=outcome.ok)
        return outcome.ok

    def open_privacy(self, root_id: str | None = None) -> None:
        root_id = root_id or self.sources.current_root()
        if root_id is None:
            return
        from .privacy_dialog import PrivacyDialog  # imported here: only this dialog needs it
        self.privacy_dialog = PrivacyDialog(self, root_id)
        if self.modal_dialogs:
            self.privacy_dialog.exec()
        else:
            self.privacy_dialog.show()

    def stop_scan(self) -> None:
        if self._thread:
            self._thread.stop()
            self.sources.set_status("Stopping…")

    def wait_for_scan(self, timeout_ms: int = 30000) -> None:
        """Block until queued scans finish (tests and screenshots)."""
        app = QGuiApplication.instance()
        waited = 0
        while (self._thread is not None or self._queue) and waited < timeout_ms:
            app.processEvents()
            QThread.msleep(10)
            waited += 10

    def closeEvent(self, event) -> None:
        if self.watching.hide_to_tray():
            event.ignore()
            return
        self._queue.clear()
        self.watching.shutdown()
        if self._thread:
            self._thread.stop()
            self._thread.wait(5000)
        super().closeEvent(event)

"""The right pane: a larger preview, the meaning behind the card, your own words, and the way back."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import visuals
from ..compose import CardView, humanize
from ..theme import DARK
from .overview import Overview

MEMBER_PAGE = 100


class NoteEdit(QPlainTextEdit):
    """Commits when focus leaves, so a note is never lost by clicking elsewhere. Paste stays ordinary text paste."""

    committed = Signal()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.committed.emit()


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("heading")
    return label


def _muted(wrap: bool = True) -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)  # file-derived text must never be parsed as HTML
    label.setObjectName("muted")
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class Inspector(QScrollArea):
    edit_requested = Signal(str, dict)
    paste_cover = Signal()
    undo_cover = Signal()
    reveal = Signal()
    copy_path = Signal()
    show_evidence = Signal()
    more_members = Signal()
    collection_toggled = Signal(str, str, bool)  # card id, collection id, now a member
    seen_requested = Signal(str)
    relation_decided = Signal(str, str, str, str)  # subject, other, kind, new state
    hide_requested = Signal(str, bool)  # card id, hide (False brings it back)
    link_requested = Signal(str)
    split_requested = Signal(str, bool)  # card id, split (False returns it to its group)
    relink_requested = Signal(str)
    folder_requested = Signal(str)  # a folder path relative to the scanned root

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._view: CardView | None = None
        self._loading = False
        self._member_offset = 0
        self._collection_boxes: dict[str, QCheckBox] = {}
        self.setWidgetResizable(True)
        self.setMinimumWidth(340)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAccessibleName("Inspector")
        body = QWidget()
        self.setWidget(body)
        col = QVBoxLayout(body)
        col.setContentsMargins(16, 16, 16, 16)
        col.setSpacing(6)

        self.placeholder = QLabel("Select a card to see what it is, why it looks this way, and where it lives.")
        self.placeholder.setWordWrap(True)
        self.placeholder.setObjectName("muted")
        col.addWidget(self.placeholder)
        self.overview = Overview()  # shown, with the placeholder, until a card is selected
        col.addWidget(self.overview)

        self.panel = QWidget()
        col.addWidget(self.panel)
        col.addStretch(1)
        inner = QVBoxLayout(self.panel)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(6)

        self.cover = QLabel()
        self.cover.setObjectName("cover")
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setFixedHeight(240)
        self.cover.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)  # never widen the pane
        self.cover.setAccessibleName("Cover preview")
        inner.addWidget(self.cover)
        self.cover_badge = _muted(False)
        inner.addWidget(self.cover_badge)

        inner.addWidget(_heading("Title"))
        row = QHBoxLayout()
        self.title = QLineEdit()
        self.title.setAccessibleName("Title")
        self.title.editingFinished.connect(self._commit_title)
        self.title_auto = QPushButton("Use automatic")
        self.title_auto.clicked.connect(lambda: self._emit({"display_name": None}))
        row.addWidget(self.title, 1)
        row.addWidget(self.title_auto)
        inner.addLayout(row)
        self.title_why = _muted()
        inner.addWidget(self.title_why)
        self.kind = _muted(False)
        inner.addWidget(self.kind)

        inner.addWidget(_heading("What it does"))
        self.purpose = QLabel()
        self.purpose.setTextFormat(Qt.TextFormat.PlainText)
        self.purpose.setWordWrap(True)
        self.purpose.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inner.addWidget(self.purpose)
        self.purpose_why = _muted()
        inner.addWidget(self.purpose_why)
        self.claims = _muted()
        inner.addWidget(self.claims)

        inner.addWidget(_heading("Why you might have it"))
        self.why = _muted()
        inner.addWidget(self.why)
        inner.addWidget(_heading("How you could use it"))
        self.how = _muted()
        inner.addWidget(self.how)
        self._folder = ""
        self.folder_button = QPushButton()
        self.folder_button.setToolTip("Filter the gallery to this folder, support files and grouped items included.")
        self.folder_button.clicked.connect(lambda: self._folder and self.folder_requested.emit(self._folder))
        inner.addWidget(self.folder_button)

        inner.addWidget(_heading("Why I saved it"))
        self.note = NoteEdit()
        self.note.setFixedHeight(64)
        self.note.setAccessibleName("Why I saved it")
        self.note.committed.connect(self._commit_note)
        inner.addWidget(self.note)
        inner.addWidget(_heading("Next time"))
        self.next_action = QLineEdit()
        self.next_action.setAccessibleName("Next time")
        self.next_action.editingFinished.connect(self._commit_next)
        inner.addWidget(self.next_action)
        flags = QHBoxLayout()
        self.saved = QCheckBox("Saved")
        self.in_progress = QCheckBox("In progress")
        self.saved.toggled.connect(lambda on: self._emit({"saved": on}))
        self.in_progress.toggled.connect(lambda on: self._emit({"work_state": "in_progress" if on else None}))
        flags.addWidget(self.saved)
        flags.addWidget(self.in_progress)
        flags.addStretch(1)
        inner.addLayout(flags)
        self.separate = QCheckBox("Always show its items separately")
        self.separate.toggled.connect(lambda on: self._emit({"separate": on}))
        inner.addWidget(self.separate)
        self.seen = QPushButton("Mark as seen")
        self.seen.clicked.connect(lambda: self.seen_requested.emit(self._view.id) if self._view else None)
        inner.addWidget(self.seen)

        self.collections_heading = _heading("Collections")
        inner.addWidget(self.collections_heading)
        self.collections_empty = _muted()
        self.collections_empty.setText("No collections yet. Choose New collection in the left rail.")
        inner.addWidget(self.collections_empty)
        self.collections_box = QVBoxLayout()
        inner.addLayout(self.collections_box)
        self.related_heading = _heading("Related")
        inner.addWidget(self.related_heading)
        self.related_box = QVBoxLayout()
        inner.addLayout(self.related_box)

        inner.addWidget(_heading("Organize"))
        organize = QHBoxLayout()
        self.hide_button = QPushButton("Hide")
        self.hide_button.clicked.connect(lambda: self._view and self.hide_requested.emit(self._view.id, not self._view.hidden))
        self.link_button = QPushButton("Link to…")
        self.link_button.clicked.connect(lambda: self._view and self.link_requested.emit(self._view.id))
        organize.addWidget(self.hide_button)
        organize.addWidget(self.link_button)
        organize.addStretch(1)
        inner.addLayout(organize)
        self.split_button = QPushButton("Split from group")
        self.split_button.clicked.connect(lambda: self._view and self.split_requested.emit(self._view.id, not self._view.split))
        inner.addWidget(self.split_button)
        self.relink_button = QPushButton("Reuse notes from an earlier file…")
        self.relink_button.setToolTip("An earlier file at this place was replaced and its notes were kept. "
                                      "You decide whether this is the same work.")
        self.relink_button.clicked.connect(lambda: self._view and self.relink_requested.emit(self._view.id))
        inner.addWidget(self.relink_button)

        inner.addWidget(_heading("Cover"))
        self.cover_why = _muted()
        inner.addWidget(self.cover_why)
        covers = QHBoxLayout()
        for text, signal in (("Paste cover", self.paste_cover), ("Undo", self.undo_cover)):
            button = QPushButton(text)
            button.clicked.connect(signal.emit)
            covers.addWidget(button)
            if text == "Undo":
                self.undo_button = button
        self.cover_auto = QPushButton("Use automatic")
        self.cover_auto.clicked.connect(lambda: self._emit({"cover": None}))
        covers.addWidget(self.cover_auto)
        inner.addLayout(covers)

        inner.addWidget(_heading("Original"))
        self.path = QLineEdit()  # a read-only field scrolls long paths instead of widening the pane
        self.path.setReadOnly(True)
        self.path.setAccessibleName("Original path")
        inner.addWidget(self.path)
        self.path_note = _muted()
        self.path_note.setObjectName("warning")
        inner.addWidget(self.path_note)
        for pair in ((("Open folder", self.reveal), ("Copy path", self.copy_path)), (("Show evidence", self.show_evidence),)):
            actions = QHBoxLayout()
            for text, signal in pair:
                button = QPushButton(text)
                button.clicked.connect(signal.emit)
                actions.addWidget(button)
            if len(pair) == 1:
                actions.addStretch(1)
            inner.addLayout(actions)
        self.warnings = _muted()
        self.warnings.setObjectName("warning")
        inner.addWidget(self.warnings)

        self.members_heading = _heading("Contains")
        inner.addWidget(self.members_heading)
        self.members = QListWidget()
        self.members.setFixedHeight(130)
        self.members.setAccessibleName("Members")
        inner.addWidget(self.members)
        self.members_more = QPushButton("Show more")
        self.members_more.clicked.connect(self.more_members.emit)
        inner.addWidget(self.members_more)
        self.panel.hide()

    # ---------------------------------------------------------------- showing a card

    def clear(self) -> None:
        self._view = None
        self.panel.hide()
        self.placeholder.show()
        self.overview.show()

    def set_overview(self, data: visuals.Overview | None) -> None:
        self.overview.set_data(data)

    def set_guidance(self, why: tuple[str, ...], how: tuple[str, ...], folder: str = "") -> None:
        """Plain-words lines from `visuals.guidance`: why the card may be here and how it could be used. `folder` is the
        relative path of the folder it probably belongs to; when given, a button shows everything in it."""
        self.why.setText("\n".join(f"• {line}" for line in why))
        self.how.setText("\n".join(f"• {line}" for line in how))
        self._folder = folder
        self.folder_button.setVisible(bool(folder))
        self.folder_button.setText(f"Show everything in “{folder.rpartition('/')[2]}”")

    def set_card(self, view: CardView, pixmap: QPixmap, members: list[tuple[str, str, int]], total_members: int,
                 offset: int = 0) -> None:
        self._loading = True
        self._view = view
        self.placeholder.hide()
        self.overview.hide()
        self.panel.show()
        self._pixmap = pixmap
        self._fit_cover()
        badge = " · ".join(x for x in (view.cover_label, "Refreshing preview" if view.cover_stale else None) if x)
        self.cover_badge.setText(badge)
        self.cover_badge.setVisible(bool(badge))
        if not self.title.hasFocus():
            self.title.setText(view.title)
        self.title_auto.setVisible(view.title_is_owner)
        self.title_why.setText(view.title_why)
        self.kind.setText(f"{view.kind_label} · {humanize(view.size)}")
        self.kind.setStyleSheet(f"color: {getattr(DARK, visuals.family_of(view.kind).token)};")  # the family colour of its tile
        self.purpose.setText(view.purpose or "Unknown. Nothing in this item says what it is for.")
        self.purpose_why.setText(view.purpose_why or "")
        self.purpose_why.setVisible(bool(view.purpose_why))
        facts = [c.text for c in view.claims if c.field in ("operation", "options", "functions", "parameters", "commands", "fact")]
        self.claims.setText("\n".join(f"• {t}" for t in facts[:6]))
        self.claims.setVisible(bool(facts))
        if not self.note.hasFocus():
            self.note.setPlainText(view.note)
        if not self.next_action.hasFocus():
            self.next_action.setText(view.next_action)
        self.saved.setChecked(view.saved)
        self.in_progress.setChecked(view.work_state == "in_progress")
        self.separate.setVisible(view.children > 0)
        self.separate.setChecked(view.separate)
        self.seen.setVisible(view.inbox)
        self.hide_button.setText("Show again" if view.hidden else "Hide")
        self.split_button.setVisible(bool(view.parent_id) or view.split)
        self.split_button.setText("Return to group" if view.split else "Split from group")
        self.cover_why.setText(view.cover_why)
        self.cover_auto.setVisible(view.cover_owner)
        self.undo_button.setEnabled(view.can_undo_cover)
        self.path.setText(str(view.abs_path))
        self.path.setCursorPosition(0)
        self.path_note.setText("The original is missing. Your notes are kept." if view.status == "missing" else "")
        self.path_note.setVisible(view.status == "missing")
        self.warnings.setText("\n".join(f"Note: {w}" for w in view.warnings))
        self.warnings.setVisible(bool(view.warnings))
        self._show_members(members, total_members, offset)
        self._loading = False

    def set_collections(self, options: list[tuple[str, str]], member_of: frozenset[str]) -> None:
        """One tick box per collection. The boxes are rebuilt only when the list of collections changes."""
        if list(self._collection_boxes) != [cid for cid, _ in options]:
            for box in self._collection_boxes.values():
                self.collections_box.removeWidget(box)
                box.deleteLater()  # the click that caused this refresh may have come from one of these boxes
            self._collection_boxes = {}
            for cid, name in options:
                box = QCheckBox(name)
                box.setAccessibleName(f"In collection {name}")
                box.toggled.connect(lambda on, cid=cid: self._view and self.collection_toggled.emit(self._view.id, cid, on))
                self.collections_box.addWidget(box)
                self._collection_boxes[cid] = box
        for cid, box in self._collection_boxes.items():
            box.blockSignals(True)
            box.setChecked(cid in member_of)
            box.blockSignals(False)
        self.collections_empty.setVisible(not options)

    def set_organize(self, can_relink: bool) -> None:
        """Whether an earlier card lost its file but kept the owner's words, so Reuse notes has something to offer."""
        self.relink_button.setVisible(can_relink)

    def set_relations(self, rows: list[tuple[str, str, str, str, str]]) -> None:
        """(subject, other, kind, state, text) per suggestion or link. Suggestions can be confirmed or dismissed; links undone."""
        while self.related_box.count():
            item = self.related_box.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()  # gone from view now; deleted once the click that caused this has finished
                widget.deleteLater()
        for subject, other, kind, state, text in rows:
            label = _muted()
            label.setText(text)
            self.related_box.addWidget(label)
            choices = {"pending": (("Confirm", "confirmed"), ("Not related", "rejected")),
                       "confirmed": (("Unlink", "rejected"),)}.get(state)
            if choices:
                buttons = QWidget()
                row = QHBoxLayout(buttons)
                row.setContentsMargins(0, 0, 0, 0)
                for caption, new_state in choices:
                    button = QPushButton(caption)
                    button.clicked.connect(lambda _=False, s=subject, o=other, k=kind, n=new_state:
                                           self.relation_decided.emit(s, o, k, n))
                    row.addWidget(button)
                row.addStretch(1)
                self.related_box.addWidget(buttons)
        self.related_heading.setVisible(bool(rows))

    def _show_members(self, members: list[tuple[str, str, int]], total: int, offset: int) -> None:
        if offset == 0:
            self.members.clear()
        self._member_offset = offset + len(members)
        for rel, _role, size in members:
            self.members.addItem(f"{rel}  ·  {humanize(size)}")
        visible = total > 0
        self.members_heading.setVisible(visible)
        self.members.setVisible(visible)
        self.members_heading.setText(f"Contains {total} items")
        self.members_more.setVisible(visible and self._member_offset < total)

    @property
    def member_offset(self) -> int:
        return self._member_offset

    def append_members(self, members: list[tuple[str, str, int]], total: int) -> None:
        self._show_members(members, total, self._member_offset)

    def _fit_cover(self) -> None:
        if self._view is None or self._pixmap.isNull():
            return
        width = max(self.viewport().width() - 40, 120)
        self.cover.setPixmap(self._pixmap.scaled(width, self.cover.height() - 4, Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_cover()

    # ---------------------------------------------------------------- committing edits

    def _emit(self, patch: dict) -> None:
        if self._view is not None and not self._loading:
            self.edit_requested.emit(self._view.id, patch)

    def _commit_title(self) -> None:
        if self._view is None or self._loading:
            return
        text = self.title.text().strip()
        if text == self._view.title:
            return
        self._emit({"display_name": text or None})

    def _commit_note(self) -> None:
        if self._view is not None and self.note.toPlainText() != self._view.note:
            self._emit({"note": self.note.toPlainText()})

    def _commit_next(self) -> None:
        if self._view is not None and self.next_action.text() != self._view.next_action:
            self._emit({"next_action": self.next_action.text()})

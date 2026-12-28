"""One folder's privacy choices: how much Shelf may read, paths it must never read, and forgetting the folder.

The dialog only collects intent. The window's methods show what a change affects, ask, and do it."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton,
                               QVBoxLayout)

from .. import privacy

if TYPE_CHECKING:
    from .window import MainWindow


class PrivacyDialog(QDialog):
    def __init__(self, window: "MainWindow", root_id: str) -> None:
        super().__init__(window)
        self.window_, self.root_id = window, root_id
        self.setWindowTitle("Privacy")
        self.resize(520, 440)
        col = QVBoxLayout(self)
        self.heading = QLabel()
        self.heading.setObjectName("heading")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self.heading)

        self.mode = QComboBox()
        self.mode.setAccessibleName("How much Shelf may read")
        self.mode.addItem("Read this folder normally", privacy.FULL)
        self.mode.addItem("Metadata only: never read file contents", privacy.METADATA_ONLY)
        self.apply = QPushButton("Apply")
        self.apply.clicked.connect(self._apply)
        row = QHBoxLayout()
        row.addWidget(self.mode, 1)
        row.addWidget(self.apply)
        col.addLayout(row)
        self.mode_note = QLabel("Metadata only keeps names, sizes and dates, removes every stored description and picture "
                                "(including ones you pasted), and keeps your own titles and notes.")
        self.mode_note.setObjectName("muted")
        self.mode_note.setWordWrap(True)
        col.addWidget(self.mode_note)

        heading = QLabel("Never read these paths")
        heading.setObjectName("heading")
        col.addWidget(heading)
        self.excluded = QListWidget()
        self.excluded.setAccessibleName("Excluded paths")
        col.addWidget(self.excluded, 1)
        self.path = QLineEdit()
        self.path.setPlaceholderText("A folder or file inside this folder, such as Projects/Private")
        self.path.setAccessibleName("Path to exclude")
        self.add = QPushButton("Exclude")
        self.add.clicked.connect(self._add)
        self.remove = QPushButton("Stop excluding")
        self.remove.clicked.connect(self._remove)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(self.add)
        row.addWidget(self.remove)
        col.addLayout(row)

        self.forget = QPushButton("Forget this folder…")
        self.forget.setProperty("variant", "danger")
        self.forget.clicked.connect(self._forget)
        self.allow = QPushButton("Allow this folder again")
        self.allow.clicked.connect(self._allow)
        row = QHBoxLayout()
        row.addWidget(self.forget)
        row.addWidget(self.allow)
        row.addStretch(1)
        col.addLayout(row)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        col.addWidget(close)
        self._load()

    def _load(self) -> None:
        store = self.window_.store
        row = next((r for r in store.roots() if r["id"] == self.root_id), None)
        if row is None:
            self.reject()
            return
        self.heading.setText(f"Privacy for {row['name']}")
        self.mode.setCurrentIndex(self.mode.findData(row["privacy"]))
        self.excluded.clear()
        self.excluded.addItems(privacy.exclusions(store, self.root_id))
        forgotten = bool(row["suppressed"])
        self.forget.setVisible(not forgotten)
        self.allow.setVisible(forgotten)
        for widget in (self.mode, self.apply, self.add, self.remove, self.path):
            widget.setEnabled(not forgotten)

    def _apply(self) -> None:
        self.window_.set_privacy(self.root_id, self.mode.currentData())
        self._load()

    def _add(self) -> None:
        if self.window_.add_exclusion(self.root_id, self.path.text()):
            self.path.clear()
        self._load()

    def _remove(self) -> None:
        item = self.excluded.currentItem()
        if item is not None:
            self.window_.remove_exclusion(self.root_id, item.text())
        self._load()

    def _allow(self) -> None:
        self.window_.allow_again(self.root_id)
        self._load()

    def _forget(self) -> None:
        export_to = None
        if self.window_.modal_dialogs:  # offer to keep your own words before they are erased
            name, _ = QFileDialog.getSaveFileName(self, "Save your notes first (optional)", "shelf-notes.json", "JSON (*.json)")
            export_to = Path(name) if name else None
        self.window_.forget_root(self.root_id, export_to=export_to)
        self._load()

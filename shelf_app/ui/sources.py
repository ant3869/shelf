"""Approved folders, scan progress and the controls to add, rescan, stop and watch."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget

ROOT_ID = Qt.ItemDataRole.UserRole


class SourcesPanel(QWidget):
    add_requested = Signal()
    rescan_requested = Signal()
    stop_requested = Signal()
    watch_requested = Signal(str, bool)  # root id, watch it
    tray_requested = Signal(bool)  # keep watching in the tray when the window closes
    pause_requested = Signal(bool)
    privacy_requested = Signal(str)  # root id

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Sources")
        heading.setObjectName("heading")
        col.addWidget(heading)
        self.roots = QListWidget()
        self.roots.setAccessibleName("Approved folders")
        self.roots.setFixedHeight(84)
        self.roots.currentRowChanged.connect(self._selection_changed)
        col.addWidget(self.roots)
        self.add = QPushButton("Add folder…")
        self.rescan = QPushButton("Rescan")
        self.stop = QPushButton("Stop")
        self.add.setProperty("variant", "primary")  # styled by the Nexco Dark sheet
        self.stop.setProperty("variant", "danger")
        self.add.clicked.connect(self.add_requested.emit)
        self.rescan.clicked.connect(self.rescan_requested.emit)
        self.stop.clicked.connect(self.stop_requested.emit)
        col.addWidget(self.add)
        row = QHBoxLayout()
        row.addWidget(self.rescan)
        row.addWidget(self.stop)
        col.addLayout(row)

        self.watch = QCheckBox("Watch this folder")
        self.watch.setAccessibleName("Watch the selected folder for changes")
        self.watch.toggled.connect(self._watch_toggled)
        self.tray = QCheckBox("Keep watching in tray")
        self.tray.toggled.connect(self.tray_requested.emit)
        self.pause = QPushButton("Pause watching")
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self._pause_toggled)
        self.privacy = QPushButton("Privacy…")
        self.privacy.setToolTip("Metadata-only mode, excluded paths, and forgetting the selected folder")
        self.privacy.clicked.connect(lambda: self.current_root() and self.privacy_requested.emit(self.current_root()))
        col.addWidget(self.watch)
        col.addWidget(self.privacy)
        col.addWidget(self.tray)
        col.addWidget(self.pause)
        self.watch_state = QLabel("")
        self.watch_state.setObjectName("muted")
        self.watch_state.setTextFormat(Qt.TextFormat.PlainText)
        self.watch_state.setWordWrap(True)
        self.watch_state.setAccessibleName("Watch status")
        col.addWidget(self.watch_state)

        self.status = QLabel("")
        self.status.setTextFormat(Qt.TextFormat.PlainText)  # shows file names from the scan
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.status.setAccessibleName("Scan status")
        col.addWidget(self.status)
        self._watching: dict[str, bool] = {}
        self._loading = False
        self.set_busy(False)
        self._selection_changed(-1)

    def set_roots(self, roots: list[tuple[str, str, str | None]], watching: dict[str, bool] | None = None) -> None:
        """roots: (id, display name, last scan time). `watching` maps root id to whether it is watched."""
        current = self.current_root()
        self._loading = True
        self._watching = dict(watching or {})
        self.roots.clear()
        for root_id, name, last in roots:
            eye = "watching · " if self._watching.get(root_id) else ""
            self.roots.addItem(f"{name}  ·  {eye}{'scanned ' + last[:10] if last else 'not scanned yet'}")
            self.roots.item(self.roots.count() - 1).setData(ROOT_ID, root_id)
        rows = [r for r in range(self.roots.count()) if self.roots.item(r).data(ROOT_ID) == current]
        self.roots.setCurrentRow(rows[0] if rows else 0)  # always something selected so "Watch this folder" is usable
        self._loading = False
        self.rescan.setEnabled(bool(roots) and self.add.isEnabled())
        self._selection_changed(self.roots.currentRow())

    def current_root(self) -> str | None:
        item = self.roots.currentItem()
        return item.data(ROOT_ID) if item else None

    def _selection_changed(self, _row: int) -> None:
        root_id = self.current_root()
        self.watch.setEnabled(root_id is not None)
        self.privacy.setEnabled(root_id is not None)
        was, self._loading = self._loading, True
        self.watch.setChecked(bool(root_id and self._watching.get(root_id)))
        self._loading = was

    def _watch_toggled(self, on: bool) -> None:
        root_id = self.current_root()
        if root_id and not self._loading:
            self.watch_requested.emit(root_id, on)

    def _pause_toggled(self, on: bool) -> None:
        self.pause.setText("Resume watching" if on else "Pause watching")
        self.pause_requested.emit(on)

    def set_watch_state(self, text: str) -> None:
        self.watch_state.setText(text)

    def set_busy(self, busy: bool) -> None:
        self.add.setEnabled(not busy)
        self.rescan.setEnabled(not busy and self.roots.count() > 0)
        self.stop.setEnabled(busy)

    def set_status(self, text: str) -> None:
        self.status.setText(text)

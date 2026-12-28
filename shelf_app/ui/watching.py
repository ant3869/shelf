"""Glue between the window and the watch engine: one-second ticks, the watch toggles, and the tray icon."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QObject, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..theme import DARK
from ..watch import WatchManager

if TYPE_CHECKING:
    from .window import MainWindow

log = logging.getLogger(__name__)
TICK_MS = 1000
TRAY_SETTING = "keep_watching_in_tray"


def tray_icon() -> QIcon:
    """A plain rounded square in the theme's blue; drawn here so no image file is needed."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(DARK.blue_500))
    painter.setPen(QColor(DARK.blue))
    painter.drawRoundedRect(3, 3, 26, 26, 6, 6)
    painter.setBrush(QColor(DARK.text))
    painter.setPen(QColor(0, 0, 0, 0))
    painter.drawRoundedRect(9, 10, 14, 3, 1, 1)
    painter.drawRoundedRect(9, 16, 14, 3, 1, 1)
    painter.drawRoundedRect(9, 22, 9, 3, 1, 1)
    painter.end()
    return QIcon(pixmap)


class WatchController(QObject):
    def __init__(self, window: "MainWindow", manager: WatchManager | None = None) -> None:
        super().__init__(window)
        self.window, self.manager = window, manager or WatchManager()
        self.quitting = False
        self.tray: QSystemTrayIcon | None = None
        self._pause_action: QAction | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        sources = window.sources
        sources.watch_requested.connect(self.set_watch)
        sources.tray_requested.connect(self.set_tray)
        sources.pause_requested.connect(self.set_paused)
        sources.tray.setChecked(window.store.setting(TRAY_SETTING) == "1")

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        for root in self.window.store.roots():
            if root["watch"]:
                self.manager.watch(root["id"], Path(root["base_path"]))
        self._timer.start(TICK_MS)
        self._show_state()

    def shutdown(self) -> None:
        self._timer.stop()
        self.manager.shutdown()
        if self.tray is not None:
            self.tray.hide()

    def tick(self) -> None:
        for work in self.manager.tick():
            self.window._enqueue(work.root_id, work.scopes)
        self._show_state()

    def scan_finished(self, root_id: str, complete: bool = True) -> None:
        self.manager.scan_finished(root_id, self.window.store.pending_gone(root_id), complete)

    # ------------------------------------------------------------------ the owner's choices

    def set_watch(self, root_id: str, watch: bool) -> None:
        store = self.window.store
        store.set_watch(root_id, watch)
        if watch:
            row = next((r for r in store.roots() if r["id"] == root_id), None)
            if row is not None:
                self.manager.watch(root_id, Path(row["base_path"]))
        else:
            self.manager.unwatch(root_id)
        self.window.refresh()
        self._show_state()

    def set_paused(self, paused: bool) -> None:
        self.manager.pause() if paused else self.manager.resume()
        if self._pause_action is not None:
            self._pause_action.setText("Resume watching" if paused else "Pause watching")
        if self.window.sources.pause.isChecked() != paused:
            self.window.sources.pause.setChecked(paused)
        self._show_state()

    def set_tray(self, keep: bool) -> None:
        self.window.store.set_setting(TRAY_SETTING, "1" if keep else "0")
        if keep and self.tray is None and QSystemTrayIcon.isSystemTrayAvailable():
            self._build_tray()

    def _show_state(self) -> None:
        count = len(self.manager.watching())
        if not count:
            text = ""
        elif self.manager.paused:
            text = "Watching is paused. Resuming checks every folder for changes."
        else:
            text = f"Watching {count} folder{'s' if count != 1 else ''}. Changes appear after files finish saving."
        self.window.sources.set_watch_state(text)
        if self.tray is not None:
            self.tray.setToolTip("Shelf · " + (text.split(".")[0] if text else "not watching"))

    # ------------------------------------------------------------------ tray

    def _build_tray(self) -> None:
        tray = QSystemTrayIcon(tray_icon(), self.window)
        menu = QMenu(self.window)
        menu.addAction("Open Shelf", self.show_window)
        self._pause_action = menu.addAction("Pause watching", lambda: self.set_paused(not self.manager.paused))
        menu.addSeparator()
        menu.addAction("Quit Shelf", self.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: self.show_window()
                               if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray = tray
        tray.show()

    def hide_to_tray(self) -> bool:
        """True when closing the window should leave Shelf watching in the tray instead of quitting."""
        if self.quitting or not self.manager.watching() or self.window.store.setting(TRAY_SETTING) != "1":
            return False
        if self.tray is None and QSystemTrayIcon.isSystemTrayAvailable():
            self._build_tray()
        if self.tray is None:
            return False  # nowhere for the owner to find it again: quit instead of vanishing
        self.window.hide()
        self.tray.showMessage("Shelf is still watching", "Open it from the tray icon. Quit from its menu.",
                              QSystemTrayIcon.MessageIcon.Information, 4000)
        return True

    def show_window(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def quit(self) -> None:
        self.quitting = True
        self.window.close()
        QCoreApplication.quit()  # closing a hidden window does not end the event loop, which left a zombie process

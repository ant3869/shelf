"""B3 in the window: the watch toggles, the one-second tick feeding scans, pause, and the tray."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from shelf_app.ui.window import MainWindow
from shelf_app.ui import watching

from conftest import card_of
from test_watch import Clock, make_manager


@pytest.fixture
def window(qapp, store, collection):
    win = MainWindow(store, isolate=False)
    win.modal_dialogs = False
    win.add_folder(collection, blocking=True)
    clock = Clock()
    win.watching.manager.shutdown()
    win.watching.manager = make_manager(clock)
    win.clock = clock
    win.show()
    qapp.processEvents()
    yield win
    win.watching.quitting = True
    win.close()


def _select_first_folder(win) -> str:
    win.sources.roots.setCurrentRow(0)
    return win.sources.current_root()


def test_watching_is_off_until_the_owner_turns_it_on(window):
    assert window.watching.manager.watching() == []
    assert not window.sources.watch.isChecked() and window.sources.watch.isEnabled()
    root_id = _select_first_folder(window)
    window.sources.watch.setChecked(True)
    assert window.store.roots()[0]["watch"] and window.watching.manager.watching() == [root_id]
    assert "Watching 1 folder" in window.sources.watch_state.text()
    assert "watching" in window.sources.roots.item(0).text()
    window.sources.watch.setChecked(False)
    assert not window.store.roots()[0]["watch"] and window.watching.manager.watching() == []
    assert window.sources.watch_state.text() == ""


def test_a_file_saved_in_a_watched_folder_appears_without_a_rescan(window, collection, qapp):
    _select_first_folder(window)
    window.sources.watch.setChecked(True)
    window.watching.tick()  # the start-up check
    window.wait_for_scan()
    before = window.model.rowCount()
    (collection / "Downloads" / "just_saved.py").write_text('"""Saved a moment ago."""\n', encoding="utf-8")
    root_id = window.sources.current_root()
    window.watching.manager._roots[root_id].watcher.push(str(collection / "Downloads" / "just_saved.py"), False)
    for _ in range(8):
        window.clock.advance(1)
        window.watching.tick()
        window.wait_for_scan()
    window.refresh()
    assert card_of(window.store, "Downloads/just_saved.py")
    assert window.model.rowCount() >= before


def test_queued_scans_merge_and_a_whole_folder_scan_absorbs_scoped_ones(window):
    root_id = _select_first_folder(window)
    window._thread = object()  # pretend a scan is running so nothing starts
    window._enqueue(root_id, ("a",))
    window._enqueue(root_id, ("b", "a"))
    assert window._queue == [(root_id, ("a", "b"))]
    window._enqueue(root_id, None)
    assert window._queue == [(root_id, None)]
    window._enqueue(root_id, ("c",))
    assert window._queue == [(root_id, None)]
    window._thread = None
    window._queue.clear()


def test_pause_and_resume_from_the_panel(window):
    _select_first_folder(window)
    window.sources.watch.setChecked(True)
    window.sources.pause.setChecked(True)
    assert window.watching.manager.paused and window.sources.pause.text() == "Resume watching"
    assert "paused" in window.sources.watch_state.text()
    window.sources.pause.setChecked(False)
    assert not window.watching.manager.paused and window.sources.pause.text() == "Pause watching"


def test_closing_quits_unless_the_owner_chose_to_keep_watching_in_the_tray(window):
    _select_first_folder(window)
    window.sources.watch.setChecked(True)
    assert window.watching.hide_to_tray() is False  # the tray option is off
    window.sources.tray.setChecked(True)
    assert window.store.setting(watching.TRAY_SETTING) == "1"


def test_with_the_tray_option_on_closing_hides_the_window_and_keeps_watching(window, monkeypatch):
    shown = []

    class FakeTray:
        def showMessage(self, *args):
            shown.append(args)

        def hide(self):
            pass

        def setToolTip(self, _text):
            pass

    _select_first_folder(window)
    window.sources.watch.setChecked(True)
    window.store.set_setting(watching.TRAY_SETTING, "1")
    window.watching.tray = FakeTray()
    assert window.watching.hide_to_tray() is True and not window.isVisible() and shown
    assert window.watching.manager.watching()  # still watching while hidden
    window.watching.quitting = True
    assert window.watching.hide_to_tray() is False


def test_without_a_tray_to_return_to_the_window_just_quits(window, monkeypatch):
    _select_first_folder(window)
    window.sources.watch.setChecked(True)
    window.store.set_setting(watching.TRAY_SETTING, "1")
    monkeypatch.setattr(watching.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    assert window.watching.hide_to_tray() is False


def test_closing_the_window_stops_every_watcher(window):
    _select_first_folder(window)
    window.sources.watch.setChecked(True)
    window.close()
    assert window.watching.manager.watching() == []


def test_the_tray_icon_draws(qapp):
    assert not watching.tray_icon().isNull()


def test_the_window_shows_the_brand_and_its_version(window):
    import shelf_app

    assert not window.windowIcon().isNull()
    assert window.version_label.text() == f"Shelf v{shelf_app.__version__}"
    assert window.version_label.parent() is window.rail  # bottom of the left rail
    assert window.rail.layout().itemAt(window.rail.layout().count() - 1).widget() is window.version_label

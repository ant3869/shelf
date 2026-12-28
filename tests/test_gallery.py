"""A3: the first screen is real. Selection, keyboard, reveal, persistence and honest empty states."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest

from shelf_app import scan
from shelf_app.store import Store
from shelf_app.ui.window import MainWindow, evidence_text

from conftest import card_of, view_of

TOP_LEVEL = 7  # six examples plus the ambiguous installer; group members stay folded away


@pytest.fixture
def revealed():
    return []


@pytest.fixture
def window(qapp, store, collection, revealed):
    win = MainWindow(store, isolate=False, reveal=revealed.append)
    win.modal_dialogs = False
    win.resize(1360, 820)
    win.show()
    win.add_folder(collection, blocking=True)
    qapp.processEvents()
    yield win
    win.close()


def select(win, rel):
    card_id = card_of(win.store, rel).id
    win.select_card(card_id)
    return card_id


def test_gallery_shows_one_card_per_recognisable_item(window):
    assert window.model.rowCount() == TOP_LEVEL
    assert window.count_label.text() == f"{TOP_LEVEL} of 16 cards"


def test_show_individual_items_unfolds_the_group(window):
    window.individual.setChecked(True)
    assert window.model.rowCount() == 16
    window.individual.setChecked(False)
    assert window.model.rowCount() == TOP_LEVEL


def test_order_is_stable_by_title(window):
    titles = [window.model.view_at(i).title.casefold() for i in range(window.model.rowCount())]
    assert titles == sorted(titles)


def test_arrow_keys_move_the_selection(window, qapp):
    window.gallery.select_row(0)
    window.gallery.setFocus()
    qapp.processEvents()
    QTest.keyClick(window.gallery, Qt.Key.Key_Right)
    assert window.gallery.currentIndex().row() == 1
    QTest.keyClick(window.gallery, Qt.Key.Key_Left)
    assert window.gallery.currentIndex().row() == 0


def test_enter_reveals_the_original_and_never_runs_it(window, revealed):
    select(window, "Downloads/whatever.py")
    QTest.keyClick(window.gallery, Qt.Key.Key_Return)
    assert [p.name for p in revealed] == ["whatever.py"]


def test_inspector_shows_the_real_path_and_the_reasons(window):
    select(window, "Downloads/whatever.py")
    view = view_of(window.store, "Downloads/whatever.py")
    assert str(view.abs_path) in window.inspector.path.text()
    assert "module docstring" in window.inspector.title_why.text()
    assert "Illustration" in window.inspector.cover_badge.text()
    assert window.inspector.purpose.text() == "Rename photos by date"


def test_unknown_purpose_is_stated_not_invented(window):
    select(window, "Downloads/setup_2.1.exe")
    assert window.inspector.purpose.text().startswith("Unknown")


def test_missing_original_is_reported_instead_of_opened(window, collection, revealed):
    select(window, "Downloads/whatever.py")
    (collection / "Downloads" / "whatever.py").unlink()
    window.reveal_current()
    assert revealed == [] and "missing" in window.statusBar().currentMessage()


def test_zero_results_explain_themselves(window):
    window.search.setText("zzzz-no-such-thing")
    assert window.model.rowCount() == 0
    assert window.gallery.empty_text == "No items match."


def test_no_folders_added_is_its_own_state(qapp, tmp_path):
    store = Store.open(tmp_path / "empty" / "c.sqlite3")
    win = MainWindow(store, isolate=False)
    assert win.gallery.empty_text.startswith("No folders added")
    win.close()
    store.close()


def test_selection_is_retained_across_refresh_and_rescan(window):
    card_id = select(window, "Downloads/trial.ps1")
    window.refresh()
    assert window.gallery.current_view().id == card_id
    window.scan_now(window.store.roots()[0]["id"])
    assert window.gallery.current_view().id == card_id


def test_title_correction_survives_restart_and_rescan(window, tmp_path, collection):
    select(window, "Downloads/Untitled-7.psd")
    window.inspector.title.setText("Blue neon poster")
    window.inspector.title.editingFinished.emit()
    assert window.gallery.current_view().title == "Blue neon poster"
    path = window.store.conn.execute("PRAGMA database_list").fetchone()["file"]
    window.store.close()

    reopened = Store.open(__import__("pathlib").Path(path))
    root_id = reopened.roots()[0]["id"]
    scan.ingest(reopened, root_id, collection)
    again = MainWindow(reopened, isolate=False)
    titles = {again.model.view_at(i).title for i in range(again.model.rowCount())}
    again.close()
    reopened.close()
    assert "Blue neon poster" in titles


def test_pasted_cover_replaces_and_can_be_undone(window):
    card_id = select(window, "Downloads/trial.ps1")
    picture = QImage(80, 60, QImage.Format.Format_RGB32)
    picture.fill(QColor("#aa3355"))
    QGuiApplication.clipboard().setImage(picture)
    window.paste_cover()
    view = window.gallery.current_view()
    assert view.cover_owner and window.store.owner_cover(card_id)
    assert window.inspector.undo_button.isEnabled()
    window.undo_cover()
    assert not window.gallery.current_view().cover_owner


def test_empty_clipboard_leaves_the_cover_alone(window):
    select(window, "Downloads/trial.ps1")
    QGuiApplication.clipboard().clear()
    window.paste_cover()
    assert not window.gallery.current_view().cover_owner
    assert "no picture" in window.statusBar().currentMessage().lower()


def test_ctrl_v_in_the_note_field_pastes_text_not_a_cover(window):
    select(window, "Downloads/trial.ps1")
    QGuiApplication.clipboard().setText("remember the --top flag")
    window.inspector.note.setFocus()
    window.inspector.note.paste()
    assert window.inspector.note.toPlainText() == "remember the --top flag"
    assert not window.gallery.current_view().cover_owner


def test_note_and_next_time_persist_and_saved_filter_works(window):
    select(window, "Downloads/whatever.py")
    window.inspector.note.setPlainText("for the holiday photos")
    window.inspector.note.committed.emit()
    window.inspector.next_action.setText("check the date format")
    window.inspector.next_action.editingFinished.emit()
    window.inspector.saved.setChecked(True)
    window.show_section("saved")
    assert [window.model.view_at(i).title for i in range(window.model.rowCount())] == ["Rename photos by date"]
    saved = window.model.view_at(0)
    assert (saved.note, saved.next_action) == ("for the holiday photos", "check the date format")
    window.show_section("in_progress")
    assert window.gallery.empty_text == "Nothing is in progress."


def test_stale_edit_reloads_instead_of_overwriting(window):
    card_id = select(window, "Downloads/whatever.py")
    window.store.edit(card_id, 0, {"note": "changed elsewhere"})
    window.apply_edit(card_id, {"note": "mine"})  # built from the old edit version
    assert "reloaded" in window.statusBar().currentMessage()
    assert card_of(window.store, "Downloads/whatever.py").annotation.note == "changed elsewhere"


def test_evidence_report_shows_source_lines_and_write_indicators(window):
    select(window, "Downloads/whatever.py")
    text = evidence_text(window.gallery.current_view())
    assert "[module_docstring, line 1] Rename photos by date" in text
    assert "14 | " in text and "os.rename(" in text
    assert "can change files" in text


def test_background_scan_fills_the_gallery_progressively(qapp, tmp_path, collection):
    store = Store.open(tmp_path / "bg" / "c.sqlite3")
    win = MainWindow(store, isolate=False)
    win.add_folder(collection)
    win.wait_for_scan()
    assert win.model.rowCount() == TOP_LEVEL
    assert "Scan complete" in win.sources.status.text()
    win.close()
    store.close()


def test_stopping_a_background_scan_never_marks_anything_missing(qapp, tmp_path, collection):
    store = Store.open(tmp_path / "bg2" / "c.sqlite3")
    win = MainWindow(store, isolate=False)
    win.add_folder(collection)
    win.stop_scan()
    win.wait_for_scan()
    assert not [c for c in store.cards() if c.status == "missing"]
    win.add_folder(collection)
    win.wait_for_scan()
    assert win.model.rowCount() == TOP_LEVEL
    win.close()
    store.close()

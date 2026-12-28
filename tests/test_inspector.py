"""B5: the finished inspector. Hide, link, split and relink are reversible; every owner choice survives a restart;
no source file is touched."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtWidgets import QPushButton

from conftest import card_of, inventory
from shelf_app.compose import compose
from shelf_app.store import LINKED, Store
from test_gallery import revealed, select, window  # noqa: F401 - fixtures

SCRIPT = "Downloads/whatever.py"
OTHER = "Downloads/trial.ps1"


def _view(store, card_id):
    return compose(store.card(card_id))


def _group_child(window):
    group = next(c for c in window.store.cards() if c.kind == "group")
    return group, window.store.children(group.id)[0]


def _replace_file(window, rel):
    """What an unproven replacement leaves behind: the old card detached with its notes, a fresh card at the path."""
    store = window.store
    root_id = store.roots()[0]["id"]
    old = card_of(store, rel)
    with store.tx():
        store.detach_file(store.file_at(root_id, rel)["id"])
    window.scan_now(root_id)
    return old, card_of(store, rel)


def test_a_whole_session_changes_the_catalog_and_never_the_files(window, collection, tmp_path):
    before = inventory(collection)
    store = window.store
    script = select(window, SCRIPT)
    other = card_of(store, OTHER).id
    box = window.inspector

    box.title.setText("My tool")
    box.title.editingFinished.emit()
    box.note.setPlainText("Fixes the export names")
    box.note.committed.emit()
    box.next_action.setText("Try the --top flag")
    box.next_action.editingFinished.emit()
    box.saved.setChecked(True)
    picture = QImage(80, 60, QImage.Format.Format_RGB32)
    picture.fill(QColor("#aa3355"))
    QGuiApplication.clipboard().setImage(picture)
    window.paste_cover()
    window.new_collection("Keep")
    window.toggle_collection(script, store.collections()[0][0], True)
    window.link_cards(other_id=other, card_id=script)
    window.hide_card(other)
    group, child = _group_child(window)
    window.split_card(child)

    again = Store.open(tmp_path / "catalog" / "catalog.sqlite3")  # the catalog as a restart would find it
    mine = _view(again, script)
    assert (mine.title, mine.note, mine.next_action, mine.saved, mine.cover_owner) == (
        "My tool", "Fixes the export names", "Try the --top flag", True, True)
    assert mine.collections == frozenset({again.collections()[0][0]})
    assert [(r["kind"], r["state"]) for r in again.relations(script)] == [(LINKED, "confirmed")]
    assert again.card(other).hidden and not again.card(script).hidden
    assert again.card(child).parent_id is None and again.card(child).split
    again.close()
    assert inventory(collection) == before


def test_hiding_takes_a_card_off_the_shelf_and_keeps_it_findable(window):
    card_id = select(window, SCRIPT)
    total = window.model.rowCount()
    window.hide_card(card_id)
    assert window.model.row_of(card_id) == -1 and window.model.rowCount() == total - 1
    assert window.nav.item(window.nav.count() - 1).text() == "Hidden (1)"

    window.show_section("hidden")
    assert [window.model.view_at(i).id for i in range(window.model.rowCount())] == [card_id]
    window.select_card(card_id)
    assert window.inspector.hide_button.text() == "Show again"
    window.hide_card(card_id, hidden=False)
    assert window.nav.currentItem().text() == "Library" and window.model.row_of(card_id) >= 0


def test_undo_walks_back_through_this_sessions_changes(window):
    store = window.store
    assert not window.undo_button.isEnabled()
    first = select(window, SCRIPT)
    second = card_of(store, OTHER).id
    window.new_collection("Keep")
    cid = store.collections()[0][0]
    window.toggle_collection(first, cid, True)
    window.link_cards(other_id=second, card_id=first)
    window.hide_card(second)
    assert window.undo_button.isEnabled() and "hide" in window.undo_button.toolTip()

    window.undo_last()  # hide
    assert not store.card(second).hidden
    window.undo_last()  # link
    assert store.relations(first, "confirmed") == []
    window.undo_last()  # collection
    assert store.card(first).collections == frozenset()
    assert not window.undo_button.isEnabled()
    window.undo_last()  # nothing left is harmless
    assert store.card(first) is not None


def test_a_split_item_stays_out_of_its_group_through_a_rescan_and_can_return(window):
    store = window.store
    group, child = _group_child(window)
    window.split_card(child)
    window.scan_now(store.roots()[0]["id"])
    assert store.card(child).parent_id is None and store.card(child).split
    assert store.card(group.id).children == group.children - 1
    assert window.model.row_of(child) >= 0  # on the shelf by itself

    window.select_card(child)
    assert window.inspector.split_button.text() == "Return to group"
    window.split_card(child, split=False)
    assert store.card(child).parent_id == group.id and not store.card(child).split
    window.scan_now(store.roots()[0]["id"])
    assert store.card(child).parent_id == group.id


def test_a_link_can_be_removed_and_made_again(window):
    store = window.store
    one = select(window, SCRIPT)
    two = card_of(store, OTHER).id
    window.link_cards(other_id=two, card_id=one)
    window.select_card(one)
    assert "Unlink" in [b.text() for b in window.inspector.findChildren(QPushButton) if not b.isHidden()]

    first, second = sorted((one, two))
    window.decide_relation(first, second, LINKED, "rejected")
    assert store.relations(one, "confirmed") == []
    window.link_cards(other_id=two, card_id=one)
    assert len(store.relations(one, "confirmed")) == 1


def test_notes_move_to_a_replacement_only_when_the_owner_says_so(window):
    store = window.store
    old = card_of(store, SCRIPT)
    assert store.edit(old.id, old.annotation.edit_version, {"note": "why", "saved": True}).ok
    old, new = _replace_file(window, SCRIPT)
    assert store.card(old.id) is None and not _view(store, new.id).note  # nothing moved on its own

    window.select_card(new.id)
    assert store.relink_candidates(new.id)[0][0] == old.id
    assert not window.inspector.relink_button.isHidden()
    window.relink_card(old.id, confirmed=False)
    assert not _view(store, new.id).note

    window.relink_card(old.id)
    assert (_view(store, new.id).note, _view(store, new.id).saved) == ("why", True)
    assert store.relink_candidates(new.id) == []

    window.undo_last()
    assert _view(store, new.id).note == "" and store.relink_candidates(new.id)[0][0] == old.id


def test_relinking_never_overwrites_the_new_cards_own_words(window):
    store = window.store
    old = card_of(store, SCRIPT)
    store.edit(old.id, old.annotation.edit_version, {"note": "old words"})
    old, new = _replace_file(window, SCRIPT)
    assert store.edit(new.id, new.annotation.edit_version, {"note": "new words"}).ok
    window.select_card(new.id)
    window.relink_card(old.id)
    assert _view(store, new.id).note == "new words"
    assert "already has your own choices" in window.statusBar().currentMessage()


def test_undoing_a_relink_is_refused_once_the_card_was_edited(window):
    store = window.store
    old = card_of(store, SCRIPT)
    store.edit(old.id, old.annotation.edit_version, {"note": "old words"})
    old, new = _replace_file(window, SCRIPT)
    window.select_card(new.id)
    window.relink_card(old.id)
    window.apply_edit(new.id, {"next_action": "do the thing"})
    window.undo_last()
    assert _view(store, new.id).next_action == "do the thing" and _view(store, new.id).note == "old words"
    assert "Could not undo" in window.statusBar().currentMessage()

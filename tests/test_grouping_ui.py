"""B4 in the window: the rail lists the Inbox and collections, and the inspector ticks a card into them."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PIL import Image
from PySide6.QtWidgets import QCheckBox, QPushButton

from conftest import card_of
from test_gallery import revealed, select, window  # noqa: F401 - fixtures


def _labels(win):
    return [win.nav.item(i).text() for i in range(win.nav.count())]


def _button(win, caption):
    return next(b for b in win.inspector.findChildren(QPushButton) if b.text() == caption)


def test_rail_lists_sections_and_new_collections(window):
    assert _labels(window) == ["Library", "Inbox", "Saved", "In progress"]
    assert window.new_collection("Tools to try")
    assert _labels(window)[-1] == "Tools to try (0)" and window.nav.currentItem().text() == "Tools to try (0)"
    assert window.model.rowCount() == 0 and "empty" in window.gallery.empty_text
    assert not window.new_collection("tools TO try")
    assert "exists" in window.statusBar().currentMessage()


def test_ticking_a_collection_in_the_inspector_adds_the_card(window):
    window.new_collection("Tools to try")
    window.show_section("library")
    card_id = select(window, "Downloads/whatever.py")
    box = next(b for b in window.inspector.findChildren(QCheckBox) if b.accessibleName() == "In collection Tools to try")
    box.setChecked(True)
    assert _labels(window)[-1] == "Tools to try (1)"

    cid = window.store.collections()[0][0]
    window.show_section(f"collection:{cid}")
    assert [window.model.view_at(i).id for i in range(window.model.rowCount())] == [card_id]

    window.toggle_collection(card_id, cid, False)
    assert _labels(window)[-1] == "Tools to try (0)" and window.model.rowCount() == 0


def test_deleting_a_collection_keeps_its_cards_and_returns_to_the_library(window):
    window.new_collection("Tools to try")
    cid = window.store.collections()[0][0]
    window.store.set_membership(cid, card_of(window.store, "Downloads/whatever.py").id, True)
    window.refresh()
    window.show_section(f"collection:{cid}")
    assert window.delete_collection_button.isEnabled()
    window.delete_collection(confirmed=True)
    assert _labels(window) == ["Library", "Inbox", "Saved", "In progress"]
    assert window.nav.currentItem().text() == "Library" and window.model.rowCount() == 7
    assert card_of(window.store, "Downloads/whatever.py")


def test_new_arrivals_land_in_the_inbox_until_seen(window, collection):
    root_id = window.store.roots()[0]["id"]
    assert _labels(window)[1] == "Inbox"  # the first import is not news
    (collection / "Downloads" / "fresh.py").write_text('"""Fresh."""\n', encoding="utf-8")
    window.scan_now(root_id)
    assert _labels(window)[1] == "Inbox (1)"

    window.show_section("inbox")
    assert [window.model.view_at(i).rel_path for i in range(window.model.rowCount())] == ["Downloads/fresh.py"]
    assert not window.seen_all_button.isHidden()
    select(window, "Downloads/fresh.py")
    assert not window.inspector.seen.isHidden()
    window.inspector.seen.click()
    assert _labels(window)[1] == "Inbox" and window.model.rowCount() == 0
    assert "Nothing new" in window.gallery.empty_text
    assert card_of(window.store, "Downloads/fresh.py")  # still in the library


def test_mark_all_seen_clears_the_inbox(window, collection):
    root_id = window.store.roots()[0]["id"]
    for name in ("a.py", "b.py"):
        (collection / "Downloads" / name).write_text('"""x"""\n', encoding="utf-8")
    window.scan_now(root_id)
    assert _labels(window)[1] == "Inbox (2)"
    window.show_section("inbox")
    window.seen_all_button.click()
    assert _labels(window)[1] == "Inbox" and window.model.rowCount() == 0


def test_mark_all_seen_only_clears_what_the_current_filter_shows(window, collection):
    root_id = window.store.roots()[0]["id"]
    (collection / "Downloads" / "a.py").write_text('"""x"""\n', encoding="utf-8")
    Image.new("RGB", (20, 20), (9, 9, 9)).save(collection / "Downloads" / "pic.png")
    window.scan_now(root_id)
    assert _labels(window)[1] == "Inbox (2)"
    window.show_section("inbox")
    window.search.setText("pic")  # the owner is looking at one card only
    window.seen_all_button.click()
    window.search.setText("")
    assert _labels(window)[1] == "Inbox (1)"


def test_a_group_can_be_shown_separately_and_brought_back(window):
    group = next(c for c in window.store.cards() if c.kind == "group")
    total = window.model.rowCount()
    select(window, group.rel_path)
    assert not window.inspector.separate.isHidden()
    window.inspector.separate.setChecked(True)
    assert window.model.row_of(group.id) == -1 and window.model.rowCount() == total - 1 + group.children

    window.individual.setChecked(True)  # the group card is reachable again, so the choice can be undone
    select(window, group.rel_path)
    window.inspector.separate.setChecked(False)
    window.individual.setChecked(False)
    assert window.model.row_of(group.id) >= 0 and window.model.rowCount() == total


def test_a_suggested_relationship_can_be_confirmed_or_dismissed(window, collection):
    root_id = window.store.roots()[0]["id"]
    (collection / "Art").mkdir()
    (collection / "Art" / "Untitled-7.psd").write_bytes(b"8BPS" + b"\x00" * 40)
    Image.new("RGB", (30, 30), (200, 30, 30)).save(collection / "Art" / "Untitled-7.png")
    window.scan_now(root_id)

    psd = select(window, "Art/Untitled-7.psd")
    assert not window.inspector.related_heading.isHidden()
    _button(window, "Confirm").click()
    assert [r["state"] for r in window.store.relations(psd)] == ["confirmed"]
    box = window.inspector.related_box  # a confirmed link shows as a fact, with only a way to undo it
    assert box.count() == 2 and box.itemAt(0).widget().text().startswith("Export of")
    assert [b.text() for b in box.itemAt(1).widget().findChildren(QPushButton)] == ["Unlink"]

    png = select(window, "Art/Untitled-7.png")
    assert [r["state"] for r in window.store.relations(png)] == ["confirmed"]  # the other side sees it too


def test_dismissing_a_suggestion_hides_it_for_good(window, collection):
    root_id = window.store.roots()[0]["id"]
    (collection / "Art").mkdir()
    (collection / "Art" / "Untitled-7.psd").write_bytes(b"8BPS" + b"\x00" * 40)
    Image.new("RGB", (30, 30), (200, 30, 30)).save(collection / "Art" / "Untitled-7.png")
    window.scan_now(root_id)
    psd = select(window, "Art/Untitled-7.psd")
    _button(window, "Not related").click()
    window.scan_now(root_id)
    select(window, "Art/Untitled-7.psd")
    assert [r["state"] for r in window.store.relations(psd)] == ["rejected"]
    assert window.inspector.related_box.count() == 0

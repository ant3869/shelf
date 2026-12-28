"""B6 in the window: preview and confirm before tightening, nothing restricted shown or searchable, and every choice reversible."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QColor, QGuiApplication, QImage

from conftest import card_of
from shelf_app import privacy
from test_gallery import revealed, select, window  # noqa: F401 - fixtures

SCRIPT = "Downloads/whatever.py"


def _root(window):
    return window.store.roots()[0]["id"]


def _count(window):
    return window.model.rowCount()


def test_metadata_only_removes_descriptions_pictures_and_search_hits(window):
    root_id = _root(window)
    view = window.model.view_at(window.model.row_of(select(window, SCRIPT)))
    needle = view.purpose.split()[0]
    window.search.setText(needle)
    assert _count(window) >= 1
    window.search.setText("")

    assert window.set_privacy(root_id, privacy.METADATA_ONLY, confirmed=True)
    assert window.statusBar().currentMessage().startswith("This folder is now metadata only")
    assert {window.model.view_at(i).outcome for i in range(_count(window))} == {"withheld"}
    assert all(not window.model.view_at(i).has_evidence_cover for i in range(_count(window)))
    window.search.setText(needle)
    assert all(needle.casefold() not in f"{v.title} {v.purpose or ''}".casefold()
               for v in (window.model.view_at(i) for i in range(_count(window))))
    window.search.setText("")
    select(window, SCRIPT)
    assert "Unknown" in window.inspector.purpose.text() and "metadata only" in window.inspector.cover_why.text()


def test_declining_the_confirmation_changes_nothing(window):
    root_id = _root(window)
    assert not window.set_privacy(root_id, privacy.METADATA_ONLY, confirmed=False)
    assert window.store.conn.execute("SELECT privacy FROM roots").fetchone()[0] == privacy.FULL
    assert privacy.preview_privacy(window.store, root_id).readings > 0
    assert not window.forget_root(root_id, confirmed=False) and _count(window) > 0


def test_a_cover_cannot_be_pasted_while_a_folder_is_metadata_only(window):
    window.set_privacy(_root(window), privacy.METADATA_ONLY, confirmed=True)
    card_id = select(window, SCRIPT)
    picture = QImage(80, 60, QImage.Format.Format_RGB32)
    picture.fill(QColor("#aa3355"))
    QGuiApplication.clipboard().setImage(picture)
    window.paste_cover()
    assert window.store.owner_cover(card_id) is None
    assert "metadata only" in window.statusBar().currentMessage()


def test_full_access_returns_and_previews_are_rebuilt(window):
    root_id = _root(window)
    window.set_privacy(root_id, privacy.METADATA_ONLY, confirmed=True)
    window.set_privacy(root_id, privacy.FULL)
    window.wait_for_scan()
    assert any(window.model.view_at(i).has_evidence_cover for i in range(_count(window)))
    assert "withheld" not in {window.model.view_at(i).outcome for i in range(_count(window))}


def test_an_excluded_path_leaves_the_shelf_and_comes_back(window):
    root_id = _root(window)
    total = _count(window)
    assert window.add_exclusion(root_id, "Downloads", confirmed=True)
    assert _count(window) < total and window.model.row_of(card_of(window.store, "Experiments/LED clock build").id) >= 0
    assert not window.add_exclusion(root_id, "../elsewhere", confirmed=True)
    assert "Could not exclude" in window.statusBar().currentMessage()

    assert window.remove_exclusion(root_id, "Downloads")
    window.wait_for_scan()
    assert _count(window) == total


def test_the_privacy_dialog_drives_every_choice(window):
    root_id = _root(window)
    window.open_privacy(root_id)
    dialog = window.privacy_dialog
    assert dialog.heading.text().startswith("Privacy for ") and dialog.forget.isVisible() and not dialog.allow.isVisible()

    dialog.mode.setCurrentIndex(dialog.mode.findData(privacy.METADATA_ONLY))
    dialog.apply.click()
    assert window.store.conn.execute("SELECT privacy FROM roots").fetchone()[0] == privacy.METADATA_ONLY

    dialog.path.setText("Downloads")
    dialog.add.click()
    assert [dialog.excluded.item(i).text() for i in range(dialog.excluded.count())] == ["Downloads"]
    dialog.excluded.setCurrentRow(0)
    dialog.remove.click()
    assert dialog.excluded.count() == 0

    dialog.forget.click()  # tests run without modal questions, so this is confirmed
    assert _count(window) == 0 and dialog.allow.isVisible() and not dialog.mode.isEnabled()
    assert window.sources.roots.count() == 1  # the folder stays listed so it can be allowed again
    dialog.allow.click()
    window.wait_for_scan()
    assert dialog.mode.isEnabled() and _count(window) > 0


def test_forgetting_can_save_your_words_first(window, tmp_path):
    root_id = _root(window)
    card = card_of(window.store, SCRIPT)
    window.store.edit(card.id, card.annotation.edit_version, {"note": "keep this wording"})
    out = tmp_path / "notes.json"
    assert window.forget_root(root_id, confirmed=True, export_to=out)
    assert "keep this wording" in out.read_text(encoding="utf-8")
    assert window.store.cards() == []

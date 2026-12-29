"""The visual layer on screen: tiles carry their family colour, the empty pane is a clickable overview, and a selected card
explains why it may be here and how it could be used."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QColor

from conftest import card_of
from shelf_app import visuals
from shelf_app.theme import DARK
from test_gallery import TOP_LEVEL, revealed, select, window  # noqa: F401 - fixtures


def row(win, label):
    return next(r for r in win.inspector.overview.rows if r.label == label)


def test_with_nothing_selected_the_right_pane_is_the_overview(window):
    views = [window.model.view_at(i) for i in range(window.model.rowCount())]
    assert window.inspector.overview.isVisible() and not window.inspector.panel.isVisible()
    code = sum(1 for v in views if visuals.family_of(v.kind).key == "code")
    assert row(window, "Scripts & code").count == code > 0
    assert sum(r.count for r in window.inspector.overview.rows if r.count is not None) == 2 * TOP_LEVEL  # families and ages each add up


def test_rebuilding_the_overview_leaves_no_old_rows_behind(window):
    overview = window.inspector.overview
    for _ in range(3):
        window.refresh()
    assert len(overview.findChildren(type(overview.rows[0]))) == len(overview.rows)
    assert sum(1 for label in overview.findChildren(type(window.count_label)) if label.text() == "Your shelf at a glance") == 1


def test_clicking_a_family_bar_filters_the_gallery_and_clicking_it_again_clears_it(window):
    expected = sum(1 for i in range(window.model.rowCount()) if visuals.family_of(window.model.view_at(i).kind).key == "code")
    row(window, "Scripts & code").click()
    assert window.kind_box.currentData() == "family:code" and window.model.rowCount() == expected
    assert {window.model.view_at(i).kind for i in range(expected)} <= set(visuals.family("code").kinds)
    row(window, "Scripts & code").click()
    assert window.kind_box.currentData() == "" and window.model.rowCount() == TOP_LEVEL


def test_clicking_an_age_bar_filters_by_when_it_was_touched_and_empty_ages_cannot_be_clicked(window):
    assert not row(window, "Over 2 years ago").isEnabled()
    row(window, "This week").click()  # the demo files were just written
    assert window.age_box.currentData() == "week" and window.model.rowCount() == TOP_LEVEL
    window.age_box.setCurrentIndex(window.age_box.findData("ancient"))
    assert window.model.rowCount() == 0 and "match" in window.gallery.empty_text


def test_a_card_chosen_in_the_overview_opens_even_if_a_filter_would_hide_it(window):
    row(window, "Pictures & design").click()
    target = card_of(window.store, "Downloads/whatever.py").id
    window.open_from_overview(target)
    assert window.gallery.current_view().id == target and window.kind_box.currentData() == ""


def test_selecting_a_card_swaps_the_overview_for_why_and_how(window):
    select(window, "Downloads/whatever.py")
    assert not window.inspector.overview.isVisible() and window.inspector.panel.isVisible()
    assert window.inspector.how.text().startswith('• To run it: python "whatever.py"')
    assert "It lives in “Downloads”" in window.inspector.why.text()
    assert window.inspector.kind.styleSheet() == f"color: {DARK.blue};"


def test_support_files_are_hidden_by_default_and_come_back_when_asked(window, monkeypatch):
    from dataclasses import replace

    from shelf_app import compose
    real = compose.compose
    monkeypatch.setattr(compose, "compose", lambda c: replace(real(c), rel_path="pkg/__init__.py") if c.rel_path.endswith("whatever.py") else real(c))
    target = card_of(window.store, "Downloads/whatever.py").id
    window.refresh()
    shown = lambda: {window.model.view_at(i).id for i in range(window.model.rowCount())}  # noqa: E731
    assert window.hide_support.isChecked() and target not in shown() and len(shown()) == TOP_LEVEL - 1
    window.hide_support.setChecked(False)
    assert target in shown()


def test_the_status_bar_counts_hidden_support_files_and_a_folder_button_shows_them(window, monkeypatch):
    from dataclasses import replace

    from shelf_app import compose
    real = compose.compose
    def moved(c):
        view = real(c)
        if not view.rel_path.endswith("whatever.py"):
            return view
        rel = "ComfyUI/custom_nodes/Nodes/__init__.py"  # as if the scan had found it there
        return replace(view, rel_path=rel, abs_path=view.abs_path.parents[1] / rel)

    monkeypatch.setattr(compose, "compose", moved)
    target = card_of(window.store, "Downloads/whatever.py").id
    window.refresh()
    assert window.count_label.text() == f"{TOP_LEVEL - 1} of 16 cards · 1 support file hidden"
    window.hide_support.setChecked(False)
    assert window.count_label.text() == f"{TOP_LEVEL} of 16 cards"
    window.select_card(target)
    assert window.inspector.folder_button.isVisible() and window.inspector.folder_button.text() == "Show everything in “Nodes”"
    window.individual.setChecked(False)
    window.inspector.folder_button.click()
    assert not window.hide_support.isChecked() and window.individual.isChecked()
    assert window.search.text() == "" and window.folder_chip.isVisible() and window.folder_chip.text() == "Folder: Nodes  ✕"
    assert window.model.rowCount() == 1 and window.model.view_at(0).id == target
    window.folder_chip.click()
    assert not window.folder_chip.isVisible() and window.flt.folder is None


def test_tiles_are_drawn_in_their_family_colours(window):
    image = window.gallery.viewport().grab().toImage()
    seen = {QColor(image.pixel(x, y)).name() for x in range(0, image.width(), 2) for y in range(0, image.height(), 2)}
    for family in ("code", "design", "projects", "bundles"):
        assert getattr(DARK, visuals.family(family).token) in seen, family

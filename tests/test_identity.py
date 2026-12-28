"""Ticket B2 / release check R06: real moves keep the owner's decisions; unrelated content inherits none."""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from importlib import resources

import pytest

from shelf_app import scan
from shelf_app.store import SCHEMA_VERSION, Store

from conftest import card_of


def _annotate(store, rel, note):
    card = card_of(store, rel)
    assert store.edit(card.id, card.annotation.edit_version, {"note": note, "display_name": "Mine"}).ok
    return card.id


def _rescan(store, root_id, root):
    return scan.ingest(store, root_id, root)


def _rescan_until_missing(store, root_id, root):
    """A file is marked missing only by a second complete walk a minute after the first."""
    _rescan(store, root_id, root)
    return scan.ingest(store, root_id, root, now=datetime.now(timezone.utc) + timedelta(seconds=61))


def _detached_notes(store):
    return [r["note"] for r in store.conn.execute(
        "SELECT a.note FROM annotations a JOIN cards c ON c.id=a.card_id WHERE c.state='detached'")]


def test_rename_keeps_the_card_and_the_owners_decisions(scanned):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Downloads/whatever.py", "keep me")
    (root / "Downloads" / "whatever.py").rename(root / "Downloads" / "renamed.py")
    _rescan(store, root_id, root)
    moved = card_of(store, "Downloads/renamed.py")
    assert (moved.id, moved.annotation.note, moved.annotation.display_name) == (card_id, "keep me", "Mine")
    assert not any(c.rel_path == "Downloads/whatever.py" for c in store.cards())


def test_moving_into_another_folder_keeps_the_card(scanned):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Downloads/whatever.py", "keep me")
    (root / "Experiments").mkdir(exist_ok=True)
    (root / "Downloads" / "whatever.py").rename(root / "Experiments" / "whatever.py")
    _rescan(store, root_id, root)
    assert card_of(store, "Experiments/whatever.py").id == card_id


def test_case_only_rename_is_a_move_not_a_new_file(scanned):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Downloads/whatever.py", "keep me")
    (root / "Downloads" / "whatever.py").rename(root / "Downloads" / "Whatever.py")
    _rescan(store, root_id, root)
    assert card_of(store, "Downloads/Whatever.py").id == card_id
    assert len([c for c in store.cards() if c.rel_path.lower() == "downloads/whatever.py"]) == 1


def test_renaming_a_project_folder_keeps_its_card(scanned):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Experiments/LED clock build", "my clock")
    (root / "Experiments" / "LED clock build").rename(root / "Experiments" / "Clock v2")
    _rescan(store, root_id, root)
    moved = card_of(store, "Experiments/Clock v2")
    assert (moved.id, moved.annotation.note) == (card_id, "my clock")
    assert moved.members == 6


def test_unrelated_file_at_a_reused_path_inherits_no_private_note(scanned):
    store, root_id, root, _ = scanned
    _annotate(store, "Downloads/whatever.py", "private")
    path = root / "Downloads" / "whatever.py"
    path.unlink()
    path.write_text('"""A different project entirely."""\n', encoding="utf-8")
    _rescan(store, root_id, root)
    fresh = card_of(store, "Downloads/whatever.py")
    assert fresh.annotation.note in (None, "")
    assert fresh.annotation.display_name is None
    assert _detached_notes(store) == ["private"]  # kept for review, not shown and not lost


def test_a_reused_file_id_on_unrelated_content_inherits_no_notes(scanned):
    store, root_id, root, _ = scanned
    _annotate(store, "Downloads/whatever.py", "private")
    (root / "Downloads" / "whatever.py").unlink()
    other = root / "Downloads" / "other.py"
    other.write_text('"""Something unrelated, and a different size."""\nprint(1)\n', encoding="utf-8")
    key = scan.file_key(other)
    store.conn.execute("UPDATE files SET file_key=? WHERE rel_path='Downloads/whatever.py'", (key,))  # id reuse
    _rescan(store, root_id, root)
    assert card_of(store, "Downloads/other.py").annotation.note in (None, "")


def test_a_hard_link_is_a_second_file_not_a_move(scanned):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Downloads/whatever.py", "original")
    os.link(root / "Downloads" / "whatever.py", root / "Downloads" / "linked.py")
    _rescan(store, root_id, root)
    assert card_of(store, "Downloads/whatever.py").id == card_id
    assert card_of(store, "Downloads/linked.py").id != card_id
    assert card_of(store, "Downloads/linked.py").annotation.note in (None, "")


def test_a_file_that_left_the_root_and_came_back_renamed_is_still_the_same_card(scanned, tmp_path):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Downloads/whatever.py", "round trip")
    away = tmp_path / "away.py"
    (root / "Downloads" / "whatever.py").rename(away)
    _rescan_until_missing(store, root_id, root)
    assert card_of(store, "Downloads/whatever.py").status == "missing"
    away.rename(root / "Downloads" / "back.py")
    _rescan(store, root_id, root)
    assert card_of(store, "Downloads/back.py").id == card_id


def test_unstable_filesystem_ids_do_not_detach_an_unchanged_file(scanned):
    store, root_id, root, _ = scanned
    card_id = _annotate(store, "Downloads/whatever.py", "keep me")
    store.conn.execute("UPDATE files SET file_key='ffff:1' WHERE rel_path='Downloads/whatever.py'")
    _rescan(store, root_id, root)
    assert card_of(store, "Downloads/whatever.py").id == card_id
    assert _detached_notes(store) == []


def test_a_version_one_catalog_upgrades_and_keeps_its_cards(tmp_path):
    path = tmp_path / "old" / "catalog.sqlite3"
    path.parent.mkdir()
    conn = sqlite3.connect(path)
    conn.executescript(resources.files("shelf_app").joinpath("migrations/001.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO roots (id, name, base_path) VALUES ('r', 'old', 'C:/old')")
    conn.commit()
    conn.close()
    store = Store.open(path)
    assert store.conn.execute("SELECT version FROM schema_info").fetchone()[0] == SCHEMA_VERSION
    assert store.conn.execute("SELECT COUNT(*) FROM roots").fetchone()[0] == 1
    assert store.conn.execute("SELECT file_key FROM files").fetchall() == []
    store.close()
    Store.open(path).close()  # opening an up-to-date catalog is a no-op


def test_a_catalog_from_a_newer_build_is_refused(tmp_path):
    path = tmp_path / "new" / "catalog.sqlite3"
    Store.open(path).close()
    conn = sqlite3.connect(path)
    conn.execute("UPDATE schema_info SET version=99")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError, match="newer"):
        Store.open(path)

"""B4: organize without moving files. Groups, collections, relation decisions, the Inbox boundary and the show-separately choice."""
from __future__ import annotations

import sqlite3
from importlib import resources

import pytest
from PIL import Image

from shelf_app import grouping, query, scan
from shelf_app.compose import compose
from shelf_app.grouping import EXPORT_OF, folder_shape
from shelf_app.store import SCHEMA_VERSION, Store

from conftest import card_of, inventory


def _views(store):
    return [compose(c) for c in store.cards()]


def _titles(store, flt=None):
    return sorted(v.title for v in query.select(_views(store), flt or query.Filter()))


def _write_scripts(folder, count):
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        (folder / f"s{i:03d}.py").write_text(f'"""Tool {i}."""\n', encoding="utf-8")


def _ingest(store, root, root_id=None):
    root_id = root_id or store.add_root(root)
    scan.ingest(store, root_id, root)
    return root_id


# ------------------------------------------------------------------ shapes

@pytest.mark.parametrize("kinds, project, top, shape", [
    (["python"] * 8, False, False, "group"),
    (["python"] * 7, False, False, "loose"),
    (["python"] * 8, False, True, "loose"),          # the root is never swallowed
    (["python"], True, False, "project"),
    (["python"] * 8, True, True, "loose"),           # a manifest at the root cannot swallow a whole drive
    (["image"] * 4, False, False, "pack"),
    (["image"] * 4 + [None] * 5, False, False, "loose"),   # pictures must be most of the folder
    (["image"] * 3, False, False, "loose"),
    (["python", "powershell"] * 4, False, False, "group"),
])
def test_folder_shape(kinds, project, top, shape):
    assert folder_shape(kinds, project, top) == shape


def test_nested_one_off_scripts_stay_reachable(tmp_path, store):
    deep = tmp_path / "Archive" / "2019" / "misc" / "bits"
    deep.mkdir(parents=True)
    (deep / "one_off.py").write_text('"""Rename photos."""\n', encoding="utf-8")
    (tmp_path / "Archive" / "2019" / "other.ps1").write_text("Get-ChildItem\n", encoding="utf-8")
    _ingest(store, tmp_path)
    shown = {v.rel_path for v in query.select(_views(store), query.Filter())}
    assert shown == {"Archive/2019/misc/bits/one_off.py", "Archive/2019/other.ps1"}


def test_a_big_mixed_folder_keeps_every_eligible_item_reachable(tmp_path, store):
    folder = tmp_path / "Mixed"
    _write_scripts(folder, 150)
    (folder / "notes.txt").write_text("not a supported type", encoding="utf-8")
    (folder / "node_modules").mkdir()
    (folder / "node_modules" / "dep.py").write_text("x = 1\n", encoding="utf-8")
    _ingest(store, tmp_path)
    group = card_of(store, "Mixed")
    assert group.kind == "group" and store.member_count(group.id) == 150
    assert len(store.children(group.id)) == 150
    assert not any("node_modules" in c.rel_path for c in store.cards())


# ------------------------------------------------------------------ show separately

def test_a_group_can_be_dissolved_into_its_items_and_the_choice_survives_a_rescan(tmp_path, store):
    _write_scripts(tmp_path / "Many", 9)
    root_id = _ingest(store, tmp_path)
    group = card_of(store, "Many")
    assert len(_titles(store)) == 1  # one group card, its nine scripts tucked inside

    assert store.edit(group.id, group.annotation.edit_version, {"separate": True}).ok
    assert len(_titles(store)) == 9
    assert all(v.id != group.id for v in query.select(_views(store), query.Filter()))
    assert any(v.id == group.id for v in query.select(_views(store), query.Filter(show_individual=True)))  # reachable to undo

    _ingest(store, tmp_path, root_id)
    assert len(_titles(store)) == 9  # a rescan does not take the choice back
    assert card_of(store, "Many").annotation.separate

    group = card_of(store, "Many")
    assert store.edit(group.id, group.annotation.edit_version, {"separate": False}).ok
    assert len(_titles(store)) == 1


# ------------------------------------------------------------------ collections

def test_collections_are_independent_views_and_never_touch_files(tmp_path, store):
    files = tmp_path / "files"  # the catalog lives beside it, so only the user's files are compared
    _write_scripts(files, 2)
    before = inventory(files)
    _ingest(store, files)
    first, second = (card_of(store, f"s00{i}.py") for i in (0, 1))
    a = store.create_collection("Tools to try").reason
    b = store.create_collection("Photo workflows").reason
    assert store.set_membership(a, first.id, True).ok and store.set_membership(b, first.id, True).ok
    assert store.set_membership(a, second.id, True).ok

    in_a = query.Filter("collection", collection=a)
    in_b = query.Filter("collection", collection=b)
    assert len(query.select(_views(store), in_a)) == 2 and len(query.select(_views(store), in_b)) == 1

    store.set_membership(a, first.id, False)  # editing one collection cannot change the other
    assert len(query.select(_views(store), in_a)) == 1 and len(query.select(_views(store), in_b)) == 1

    store.edit(first.id, first.annotation.edit_version, {"note": "keep me"})
    store.delete_collection(b)  # deleting a collection leaves the card and its note, and the other collection
    assert card_of(store, "s000.py").annotation.note == "keep me"
    assert [(n, k) for _, n, k in store.collections()] == [("Tools to try", 1)]
    assert inventory(files) == before


def test_collection_names_are_unique_ignoring_case_and_never_empty(store):
    assert store.create_collection("  Tools  to try ").ok
    assert not store.create_collection("tools to TRY").ok
    assert not store.create_collection("   ").ok
    assert not store.set_membership("nope", "nope", True).ok


def test_a_card_in_two_collections_appears_in_both(tmp_path, store):
    _write_scripts(tmp_path, 1)
    _ingest(store, tmp_path)
    card = card_of(store, "s000.py")
    ids = [store.create_collection(n).reason for n in ("One", "Two")]
    for cid in ids:
        store.set_membership(cid, card.id, True)
        store.set_membership(cid, card.id, True)  # asking twice adds nothing
    assert card_of(store, "s000.py").collections == frozenset(ids)
    assert [count for _, _, count in store.collections()] == [1, 1]


# ------------------------------------------------------------------ inbox

def test_first_import_is_not_news_but_later_arrivals_are(tmp_path, store):
    _write_scripts(tmp_path, 2)
    root_id = _ingest(store, tmp_path)
    assert not any(c.inbox for c in store.cards())

    (tmp_path / "later.py").write_text('"""New."""\n', encoding="utf-8")
    _ingest(store, tmp_path, root_id)
    assert [c.rel_path for c in store.cards() if c.inbox] == ["later.py"]
    assert [v.rel_path for v in query.select(_views(store), query.Filter("inbox"))] == ["later.py"]

    _ingest(store, tmp_path, root_id)  # arriving once means once: a rescan adds no second Inbox entry
    assert [c.rel_path for c in store.cards() if c.inbox] == ["later.py"]

    store.mark_seen([card_of(store, "later.py").id])  # Seen clears the badge without forcing a collection
    assert not any(c.inbox for c in store.cards())
    assert len(store.cards()) == 3


def test_an_interrupted_first_scan_never_sets_the_boundary(tmp_path, store):
    _write_scripts(tmp_path, 5)
    root_id = store.add_root(tmp_path)
    seen: set[str] = set()
    for n, entry in enumerate(scan.scan(tmp_path, store.known(root_id))):
        scan.apply_entry(store, root_id, entry, seen)
        if n == 1:
            break
    store.finish_scan(root_id, seen, complete=False)
    assert store.conn.execute("SELECT boundary FROM roots").fetchone()[0] is None

    _ingest(store, tmp_path, root_id)  # the resumed scan finds the rest: all of it is still first import
    assert len(store.cards()) == 5 and not any(c.inbox for c in store.cards())
    assert store.conn.execute("SELECT boundary FROM roots").fetchone()[0] is not None


def test_a_folder_that_cannot_be_read_does_not_block_the_inbox(tmp_path, store):
    root_id = store.add_root(tmp_path)
    store.finish_scan(root_id, set(), complete=False, walked=True)  # the walk ended, one folder was unreadable
    assert store.conn.execute("SELECT boundary FROM roots").fetchone()[0] is not None
    _write_scripts(tmp_path, 1)
    _ingest(store, tmp_path, root_id)
    assert [c.rel_path for c in store.cards() if c.inbox] == ["s000.py"]


def test_a_script_added_to_an_existing_group_is_not_announced_on_its_own(tmp_path, store):
    _write_scripts(tmp_path / "Many", 9)
    root_id = _ingest(store, tmp_path)
    (tmp_path / "Many" / "extra.py").write_text('"""More."""\n', encoding="utf-8")
    _ingest(store, tmp_path, root_id)
    assert len(store.children(card_of(store, "Many").id)) == 10
    assert not any(c.inbox for c in store.cards())  # it was never visible, so it cannot be news


def test_the_inbox_count_matches_what_the_inbox_shows(tmp_path, store):
    root_id = _ingest(store, tmp_path)
    _write_scripts(tmp_path / "Many", 9)
    _ingest(store, tmp_path, root_id)
    group = card_of(store, "Many")
    assert group.inbox and len(query.select(_views(store), query.Filter("inbox"))) == 1
    store.edit(group.id, group.annotation.edit_version, {"separate": True})
    assert len(query.select(_views(store), query.Filter("inbox"))) == 0  # children are not news; the group stepped aside


def test_relations_and_counts_ignore_cards_that_are_no_longer_on_the_shelf(tmp_path, store):
    _psd_and_export(tmp_path)
    _ingest(store, tmp_path)
    psd, png = card_of(store, "Art/Untitled-7.psd"), card_of(store, "Art/Untitled-7.png")
    cid = store.create_collection("Art").reason
    store.set_membership(cid, png.id, True)
    store.conn.execute("UPDATE cards SET state='absorbed' WHERE id=?", (png.id,))
    assert store.relations(psd.id) == []
    assert [n for *_, n in store.collections()] == [0]


def test_a_batch_of_suggestions_is_one_transaction_and_counts_only_new_ones(tmp_path, store):
    _psd_and_export(tmp_path)
    _ingest(store, tmp_path)
    assert grouping.refresh_relations(store) == 0  # the scan already wrote it
    psd, png = card_of(store, "Art/Untitled-7.psd"), card_of(store, "Art/Untitled-7.png")
    assert store.propose_relations([(psd.id, png.id, "other_kind", "x"), (png.id, psd.id, EXPORT_OF, "y")]) == 2


def test_a_scoped_scan_before_the_first_full_walk_does_not_set_the_boundary(tmp_path, store):
    _write_scripts(tmp_path / "Sub", 1)
    root_id = store.add_root(tmp_path)
    scan.ingest(store, root_id, tmp_path, scopes=["Sub"])
    assert store.conn.execute("SELECT boundary FROM roots").fetchone()[0] is None


# ------------------------------------------------------------------ relations

def _psd_and_export(tmp_path, stem="Untitled-7"):
    folder = tmp_path / "Art"
    folder.mkdir(exist_ok=True)
    (folder / f"{stem}.psd").write_bytes(b"8BPS" + b"\x00" * 40)
    Image.new("RGB", (30, 30), (200, 30, 30)).save(folder / f"{stem}.png")


def test_a_psd_and_a_same_named_picture_are_only_suggested_as_related(tmp_path, store):
    _psd_and_export(tmp_path)
    _ingest(store, tmp_path)
    psd, png = card_of(store, "Art/Untitled-7.psd"), card_of(store, "Art/Untitled-7.png")
    rows = store.relations(psd.id)
    assert [(r["subject"], r["other"], r["kind"], r["state"]) for r in rows] == [(psd.id, png.id, EXPORT_OF, "pending")]
    assert "Same name in the same folder" in rows[0]["evidence"]
    assert [tuple(r) for r in store.relations(png.id)] == [tuple(r) for r in rows]  # both sides see it


def test_names_in_different_folders_are_not_related(tmp_path, store):
    _psd_and_export(tmp_path)
    (tmp_path / "Other").mkdir()
    Image.new("RGB", (30, 30), (1, 2, 3)).save(tmp_path / "Other" / "Untitled-7.png")
    _ingest(store, tmp_path)
    assert len(store.relations(card_of(store, "Art/Untitled-7.psd").id)) == 1


def test_a_dismissed_relationship_stays_dismissed(tmp_path, store):
    _psd_and_export(tmp_path)
    root_id = _ingest(store, tmp_path)
    psd, png = card_of(store, "Art/Untitled-7.psd"), card_of(store, "Art/Untitled-7.png")
    assert store.decide_relation(psd.id, png.id, EXPORT_OF, "rejected").ok

    for _ in range(2):
        _ingest(store, tmp_path, root_id)
        assert grouping.refresh_relations(store) == 0
    assert [r["state"] for r in store.relations(psd.id)] == ["rejected"]

    # Different evidence is material new information, so it may be offered again.
    assert store.propose_relation(psd.id, png.id, EXPORT_OF, "Exported from this file (metadata match)")
    assert [r["state"] for r in store.relations(psd.id)] == ["pending"]


def test_a_confirmed_relationship_is_not_reopened(tmp_path, store):
    _psd_and_export(tmp_path)
    root_id = _ingest(store, tmp_path)
    psd, png = card_of(store, "Art/Untitled-7.psd"), card_of(store, "Art/Untitled-7.png")
    store.decide_relation(psd.id, png.id, EXPORT_OF, "confirmed")
    assert not store.propose_relation(psd.id, png.id, EXPORT_OF, "different words")
    _ingest(store, tmp_path, root_id)
    assert [r["state"] for r in store.relations(png.id, "confirmed")] == ["confirmed"]


def test_unknown_relation_states_are_refused(tmp_path, store):
    _psd_and_export(tmp_path)
    _ingest(store, tmp_path)
    psd, png = card_of(store, "Art/Untitled-7.psd"), card_of(store, "Art/Untitled-7.png")
    assert not store.decide_relation(psd.id, png.id, EXPORT_OF, "maybe").ok
    assert not store.decide_relation(png.id, psd.id, EXPORT_OF, "confirmed").ok  # direction matters


# ------------------------------------------------------------------ upgrade

def test_a_schema_3_catalog_upgrades_and_keeps_its_boundary(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    for step in (1, 2, 3):
        conn.executescript(resources.files("shelf_app").joinpath(f"migrations/{step:03d}.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO roots (id, name, base_path, last_scan) VALUES ('r', 'x', 'C:/x', '2026-01-02T03:04:05+00:00')")
    conn.execute("INSERT INTO roots (id, name, base_path) VALUES ('n', 'never scanned', 'C:/y')")
    conn.commit()
    conn.close()
    store = Store.open(path)
    try:
        assert store.conn.execute("SELECT version FROM schema_info").fetchone()[0] == SCHEMA_VERSION
        bounds = dict(store.conn.execute("SELECT id, boundary FROM roots").fetchall())
        assert bounds == {"r": "2026-01-02T03:04:05+00:00", "n": None}
        assert store.collections() == []
    finally:
        store.close()

"""The first-assignment journey: scan a trusted collection, recognise it, stop midway, resume, change nothing."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import Event

import pytest

from shelf_app import readers, scan
from shelf_app.compose import compose

from conftest import card_of, inventory, view_of

RECOGNISED = {
    "Downloads/whatever.py": "Rename photos by date",
    "Downloads/trial.ps1": "List the largest files in a folder",
    "Downloads/portable_x64.zip": "Cutout utility",
    "Experiments/LED clock build": "LED clock build",
    "Experiments/Weekend scripts": "Weekend scripts",
}


def test_six_example_cards_are_recognisable(scanned):
    store = scanned[0]
    for rel, title in RECOGNISED.items():
        assert view_of(store, rel).title == title
    assert view_of(store, "Downloads/Untitled-7.psd").title == "Untitled-7.psd"
    assert view_of(store, "Downloads/Untitled-7.psd").has_evidence_cover


def test_every_title_and_cover_says_why(scanned):
    for card in scanned[0].cards():
        view = compose(card)
        assert view.title_why and view.cover_why


def test_ambiguous_installer_gets_no_invented_purpose(scanned):
    view = view_of(scanned[0], "Downloads/setup_2.1.exe")
    assert view.purpose is None
    assert view.outcome == "metadata_only"
    assert view.cover_label is None and not view.has_evidence_cover
    assert any("unknown" in w for w in view.warnings)


def test_undocumented_script_has_no_purpose_but_shows_operations(scanned):
    store = scanned[0]
    child = view_of(store, "Experiments/Weekend scripts/scratch.py")
    assert child.purpose is None and child.title == "scratch"
    assert any("delete" in c.text for c in child.claims)


def test_group_keeps_every_script_reachable(scanned):
    store = scanned[0]
    group = card_of(store, "Experiments/Weekend scripts")
    assert group.children == 9 and store.member_count(group.id) == 9
    assert all(compose(c).parent_id == group.id for c in store.cards() if "Weekend scripts/" in c.rel_path)


def test_scan_leaves_source_bytes_intact(collection, store):
    before = inventory(collection)
    root_id = store.add_root(collection)
    scan.ingest(store, root_id, collection)
    scan.ingest(store, root_id, collection)
    assert inventory(collection) == before


def test_rescan_adds_no_cards_and_reads_nothing(scanned, monkeypatch):
    store, root_id, root, _ = scanned
    before = len(store.cards())
    monkeypatch.setattr(readers, "read", lambda *a, **k: pytest.fail("unchanged file was re-read"))
    scan.ingest(store, root_id, root)
    assert len(store.cards()) == before


def test_stopped_scan_resumes_without_duplicates(collection, store):
    root_id = store.add_root(collection)
    stop, seen = Event(), set()
    for i, entry in enumerate(scan.scan(collection, store.known(root_id), stop)):
        scan.apply_entry(store, root_id, entry, seen)
        if i == 2:
            stop.set()
    assert store.finish_scan(root_id, seen, complete=False) == 0
    partial = len(store.cards())
    assert 0 < partial < 16
    scan.ingest(store, root_id, collection)
    assert len(store.cards()) == 16
    assert len({c.rel_path for c in store.cards()}) == 16


def test_removed_file_is_marked_missing_not_forgotten(scanned):
    store, root_id, root, _ = scanned
    card = card_of(store, "Downloads/whatever.py")
    store.edit(card.id, 0, {"note": "keep me"})
    (root / "Downloads" / "whatever.py").unlink()
    scan.ingest(store, root_id, root)  # the first complete walk only notes it
    assert card_of(store, "Downloads/whatever.py").status == "present"
    report = scan.ingest(store, root_id, root, now=datetime.now(timezone.utc) + timedelta(seconds=61))
    gone = card_of(store, "Downloads/whatever.py")
    assert report.missing == 1 and gone.status == "missing"
    assert gone.annotation.note == "keep me"


def test_project_membership_is_complete_and_dependencies_stay_out(tmp_path, store):
    repo = tmp_path / "Sample"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]", encoding="utf-8")
    for i in range(101):
        (repo / f"unit{i}.py").write_text("pass", encoding="utf-8")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "dep.js").write_text("x", encoding="utf-8")
    root_id = store.add_root(tmp_path)
    scan.ingest(store, root_id, tmp_path)
    card = card_of(store, "Sample")
    assert store.member_count(card.id) == 102
    assert not any("node_modules" in rel for rel, _, _ in store.members_page(card.id, 0, 500))
    assert len(store.members_page(card.id, 100, 100)) == 2


def test_picture_pack_samples_are_distinct(tmp_path, store):
    from PIL import Image
    folder = tmp_path / "Textures"
    folder.mkdir()
    for i in range(5):
        Image.new("RGB", (40, 40), (i * 40, 20, 90)).save(folder / f"tex{i}.png")
    Image.new("RGB", (40, 40), (0, 20, 90)).save(folder / "copy_of_tex0.png")  # exact duplicate of tex0
    root_id = store.add_root(tmp_path)
    scan.ingest(store, root_id, tmp_path)
    pack = card_of(store, "Textures")
    assert pack.kind == "pack" and store.member_count(pack.id) == 6
    assert store.evidence_cover(pack.id) is not None


def test_unreadable_reader_leaves_a_card_and_the_next_item_renders(tmp_path, store, monkeypatch):
    (tmp_path / "a.py").write_text('"""Alpha."""', encoding="utf-8")
    (tmp_path / "b.py").write_text('"""Beta."""', encoding="utf-8")
    real = readers.script.read

    def flaky(path, limits):
        if path.name == "a.py":
            raise RuntimeError("boom")
        return real(path, limits)

    monkeypatch.setitem(readers.READERS, "python", flaky)
    root_id = store.add_root(tmp_path)
    scan.ingest(store, root_id, tmp_path)
    assert view_of(store, "a.py").outcome == "unreadable"
    assert view_of(store, "b.py").title == "Beta"

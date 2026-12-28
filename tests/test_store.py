"""A2: the catalog never lets a scan overwrite what a person decided."""
from __future__ import annotations

import os

from shelf_app import scan
from shelf_app.model import Evidence

from conftest import card_of


def test_repeated_scans_keep_one_card_and_the_owners_choices(scanned):
    store, root_id, root, _ = scanned
    card = card_of(store, "Downloads/whatever.py")
    assert store.edit(card.id, 0, {"display_name": "Photo renamer", "note": "for holiday pics", "cover": b"MYCOVER"}).ok
    scan.ingest(store, root_id, root)
    scan.ingest(store, root_id, root)
    same = [c for c in store.cards() if c.rel_path == "Downloads/whatever.py"]
    assert len(same) == 1
    ann = same[0].annotation
    assert (ann.display_name, ann.note, ann.has_cover) == ("Photo renamer", "for holiday pics", True)
    assert store.owner_cover(card.id) == b"MYCOVER"


def test_owner_choices_survive_a_content_change(scanned):
    store, root_id, root, _ = scanned
    card = card_of(store, "Downloads/whatever.py")
    store.edit(card.id, 0, {"note": "keep", "cover": b"MYCOVER"})
    path = root / "Downloads" / "whatever.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    os.utime(path, ns=(1, 2_000_000_000))
    scan.ingest(store, root_id, root)
    after = card_of(store, "Downloads/whatever.py")
    assert after.file_revision == 2 and after.evidence_current
    assert (after.annotation.note, store.owner_cover(card.id)) == ("keep", b"MYCOVER")


def test_stale_edit_is_refused_and_changes_nothing(scanned):
    store = scanned[0]
    card = card_of(store, "Downloads/whatever.py")
    assert store.edit(card.id, 0, {"note": "first"}).ok
    refused = store.edit(card.id, 0, {"note": "second"})
    assert not refused.ok and refused.reason == "stale edit"
    assert card_of(store, "Downloads/whatever.py").annotation.note == "first"


def test_blank_override_differs_from_no_override(scanned):
    store = scanned[0]
    card = card_of(store, "Downloads/whatever.py")
    assert card.annotation.purpose is None
    store.edit(card.id, 0, {"purpose": ""})
    assert card_of(store, "Downloads/whatever.py").annotation.purpose == ""
    store.edit(card.id, 1, {"purpose": None})
    assert card_of(store, "Downloads/whatever.py").annotation.purpose is None


def test_evidence_read_from_an_old_revision_is_discarded(scanned):
    store = scanned[0]
    card = card_of(store, "Downloads/whatever.py")
    late = store.publish(card.id, card.file_revision - 1, Evidence("python-static/1", "ok"))
    assert not late.ok and late.reason == "stale revision"


def test_cover_change_can_be_undone(scanned):
    store = scanned[0]
    card = card_of(store, "Downloads/whatever.py")
    store.edit(card.id, 0, {"cover": b"ONE"})
    store.edit(card.id, 1, {"cover": b"TWO"})
    assert store.undo_cover(card.id, 2).ok
    assert store.owner_cover(card.id) == b"ONE"


def test_first_cover_can_be_undone_back_to_automatic(scanned):
    store = scanned[0]
    card = card_of(store, "Downloads/whatever.py")
    assert not card.annotation.can_undo_cover
    store.edit(card.id, 0, {"cover": b"ONE"})
    assert card_of(store, "Downloads/whatever.py").annotation.can_undo_cover
    assert store.undo_cover(card.id, 1).ok
    after = card_of(store, "Downloads/whatever.py")
    assert store.owner_cover(card.id) is None and not after.annotation.has_cover
    assert store.undo_cover(card.id, 2).ok and store.owner_cover(card.id) == b"ONE"  # undo is reversible
    assert not store.undo_cover(card.id, 99).ok


def test_unknown_fields_cannot_be_edited(scanned):
    store = scanned[0]
    card = card_of(store, "Downloads/whatever.py")
    assert not store.edit(card.id, 0, {"kind": "image"}).ok

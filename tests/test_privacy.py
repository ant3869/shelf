"""B6: privacy that can be undone. Metadata-only folders, exclusions and Forget purge what they must, never touch a
source file, and nothing restricted leaks back through a late result, a rescan, a log, an export or a restored backup."""
from __future__ import annotations

import io
import json
import logging
import shutil
import sqlite3
from importlib import resources
from pathlib import Path

import pytest
from PIL import Image

from conftest import card_of, inventory
from shelf_app import privacy, scan
from shelf_app.compose import compose, cover_png
from shelf_app.jobs import LocalRunner
from shelf_app.model import Evidence
from shelf_app.store import SCHEMA_VERSION, Store

_buffer = io.BytesIO()
Image.new("RGB", (40, 30), (170, 51, 85)).save(_buffer, "PNG")
PASTED_PNG = _buffer.getvalue()
SCRIPT = "Downloads/whatever.py"
NOTE = "SECRET-NOTE-123 try the --top flag"


class Counting(LocalRunner):
    """Counts every file the scanner tries to read."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def read(self, path, kind, limits):
        self.reads += 1
        return super().read(path, kind, limits)


def _own(store, rel=SCRIPT):
    card = card_of(store, rel)
    assert store.edit(card.id, card.annotation.edit_version, {"note": NOTE, "display_name": "Mine", "cover": PASTED_PNG}).ok
    return card.id


def _stored(store, root_id):
    row = store.conn.execute(
        "SELECT (SELECT COUNT(*) FROM evidence e JOIN cards c ON c.id=e.card_id WHERE c.root_id=?), "
        "(SELECT COUNT(*) FROM annotations a JOIN cards c ON c.id=a.card_id WHERE c.root_id=? AND "
        "(a.cover IS NOT NULL OR a.previous_cover IS NOT NULL))", (root_id, root_id)).fetchone()
    return tuple(row)  # (stored readings, stored owner pictures)


def test_metadata_only_purges_readings_and_every_picture_but_keeps_the_owners_words(scanned):
    store, root_id, collection, _ = scanned
    card_id = _own(store)
    preview = privacy.preview_privacy(store, root_id)
    assert preview.cards == 16 and preview.readings == 16 and preview.pasted_covers == 1 and preview.owner_text == 1
    before = inventory(collection)

    assert privacy.set_privacy(store, root_id, privacy.METADATA_ONLY).ok
    assert _stored(store, root_id) == (0, 0)
    view = compose(store.card(card_id))
    assert (view.note, view.title) == (NOTE, "Mine")  # your words stay, editable
    assert view.purpose is None and view.outcome == "withheld" and not view.cover_owner and not view.has_evidence_cover
    assert "Metadata only" in view.summary_line
    assert cover_png(store, view)[:4] == b"\x89PNG" and cover_png(store, view) != PASTED_PNG  # a plain tile, not the old cover
    assert inventory(collection) == before


def test_a_metadata_only_scan_opens_no_file_and_stores_no_reading(scanned):
    store, root_id, collection, _ = scanned
    privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)
    (collection / "Downloads" / "fresh.py").write_text('"""SECRET-DOC fresh."""\n', encoding="utf-8")
    runner = Counting()
    scan.ingest(store, root_id, collection, runner=runner)
    assert runner.reads == 0 and _stored(store, root_id) == (0, 0)
    fresh = compose(card_of(store, "Downloads/fresh.py"))
    assert fresh.outcome == "withheld" and fresh.purpose is None and "SECRET-DOC" not in fresh.title


def test_returning_to_full_access_rebuilds_automatic_previews_but_not_a_pasted_cover(scanned):
    store, root_id, collection, _ = scanned
    card_id = _own(store)
    privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)
    privacy.set_privacy(store, root_id, privacy.FULL)
    scan.ingest(store, root_id, collection)
    view = compose(store.card(card_id))
    assert view.has_evidence_cover and view.purpose is not None  # rebuilt from the file
    assert not view.cover_owner and view.note == NOTE  # the pasted picture is gone for good; the note is not


def test_a_reader_that_finishes_after_the_policy_tightened_stores_nothing(scanned):
    store, root_id, collection, _ = scanned
    store.conn.execute("DELETE FROM evidence")  # start from a catalog with no readings, as a first import would
    (collection / "Downloads" / "late.py").write_text('"""A late description."""\n', encoding="utf-8")

    class Tightening(LocalRunner):
        done = False

        def read(self, path, kind, limits):
            result = super().read(path, kind, limits)  # the cover and description are computed...
            if not self.done:
                self.done = True
                privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)  # ...and the policy tightens before they are stored
            return result

    scan.ingest(store, root_id, collection, runner=Tightening())
    assert _stored(store, root_id) == (0, 0)
    late = card_of(store, "Downloads/late.py")
    outcome = store.publish(late.id, late.file_revision, Evidence("python/1", "ok"))
    assert not outcome.ok and outcome.reason == "restricted"


def test_a_cover_cannot_be_pasted_onto_a_metadata_only_folder(scanned):
    store, root_id, _, _ = scanned
    privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)
    card = card_of(store, SCRIPT)
    outcome = store.edit(card.id, card.annotation.edit_version, {"cover": PASTED_PNG})
    assert not outcome.ok and "metadata only" in outcome.reason
    assert store.edit(card.id, card.annotation.edit_version, {"note": "still editable"}).ok


def test_an_exclusion_stops_the_walk_and_hides_what_was_there_until_removed(scanned):
    store, root_id, collection, _ = scanned
    scripts = "Experiments/Weekend scripts"
    child = card_of(store, f"{scripts}/ping_nas.py")
    store.edit(child.id, child.annotation.edit_version, {"note": NOTE})
    assert privacy.preview_exclusion(store, root_id, scripts).cards == 10

    assert privacy.add_exclusion(store, root_id, "experiments\\Weekend scripts").ok  # spelling and slashes do not matter
    assert [c for c in store.cards() if c.rel_path.startswith(scripts)] == []
    assert store.conn.execute("SELECT COUNT(*) FROM evidence e JOIN cards c ON c.id=e.card_id WHERE c.state='excluded'").fetchone()[0] == 0

    runner = Counting()
    report = scan.ingest(store, root_id, collection, runner=runner)
    assert report.skipped["excluded by you"] == 1 and report.missing == 0
    assert [c for c in store.cards() if c.rel_path.startswith(scripts)] == []
    assert all(not r["rel_path"].startswith(scripts) for r in store.conn.execute("SELECT rel_path FROM files WHERE status='present'"))

    assert privacy.remove_exclusion(store, root_id, scripts).ok
    scan.ingest(store, root_id, collection)
    back = compose(card_of(store, f"{scripts}/ping_nas.py"))
    assert back.note == NOTE and back.has_evidence_cover  # notes survived; the reading was rebuilt


@pytest.mark.parametrize("bad", ["", "  ", "..", "../outside", "Downloads/../..", "C:/Windows"])
def test_an_exclusion_cannot_name_something_outside_the_folder(scanned, bad):
    store, root_id, _, _ = scanned
    assert not privacy.add_exclusion(store, root_id, bad).ok
    assert privacy.exclusions(store, root_id) == []


def test_forgetting_erases_the_folder_and_it_is_not_imported_again_until_allowed(scanned, tmp_path):
    store, root_id, collection, _ = scanned
    _own(store)
    dest = tmp_path / "my-words.json"
    assert privacy.export_owner_text(store, root_id, dest) == 1
    exported = dest.read_text(encoding="utf-8")
    assert NOTE in exported and "cover" not in exported and str(collection) not in exported
    assert json.loads(exported) == [{"path": SCRIPT, "display_name": "Mine", "note": NOTE}]

    before = inventory(collection)
    assert privacy.forget_root(store, root_id).ok
    assert store.cards() == [] and store.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    assert store.conn.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 0
    report = scan.ingest(store, root_id, collection)
    assert store.cards() == [] and not report.complete and "forgotten" in report.errors[0]

    assert privacy.allow_again(store, root_id).ok
    scan.ingest(store, root_id, collection)
    assert len(store.cards()) == 16 and compose(card_of(store, SCRIPT)).note == ""  # fresh cards, none of the old words
    assert inventory(collection) == before


def test_a_restored_backup_follows_todays_policy(scanned, tmp_path):
    store, root_id, collection, _ = scanned
    _own(store)
    live = tmp_path / "catalog" / "catalog.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    shutil.copyfile(live, backup)  # taken while everything was allowed

    privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)
    privacy.add_exclusion(store, root_id, "Downloads")
    policy = privacy.policy_of(store)
    store.close()

    privacy.restore_backup(backup, live, policy)
    restored = Store.open(live)
    try:
        assert _stored(restored, root_id) == (0, 0)
        assert restored.conn.execute("SELECT privacy FROM roots").fetchone()[0] == privacy.METADATA_ONLY
        assert privacy.exclusions(restored, root_id) == ["Downloads"]
        assert [c for c in restored.cards() if c.rel_path.startswith("Downloads")] == []
        hidden = restored.conn.execute("SELECT a.note FROM annotations a JOIN cards c ON c.id=a.card_id "
                                       "WHERE c.state='excluded' AND a.note IS NOT NULL").fetchone()
        assert hidden[0] == NOTE  # the owner's words come back too, still hidden with their card
    finally:
        restored.close()
    assert not live.with_name(live.name + ".restoring").exists()


def test_logs_carry_no_private_content(scanned, caplog):
    store, root_id, collection, _ = scanned
    _own(store)
    caplog.set_level(logging.DEBUG)
    privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)
    privacy.add_exclusion(store, root_id, "Downloads")
    privacy.forget_root(store, root_id)
    scan.ingest(store, root_id, collection)
    text = caplog.text
    assert text and "SECRET" not in text and str(collection) not in text
    assert "whatever" not in text and "Downloads" not in text


def test_a_schema_5_catalog_upgrades_with_every_folder_left_fully_open(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    for step in range(1, 6):
        conn.executescript(resources.files("shelf_app").joinpath(f"migrations/{step:03d}.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO roots (id, name, base_path) VALUES ('r', 'x', 'C:/x')")
    conn.commit()
    conn.close()
    store = Store.open(path)
    try:
        assert store.conn.execute("SELECT version FROM schema_info").fetchone()[0] == SCHEMA_VERSION
        assert tuple(store.conn.execute("SELECT privacy, suppressed FROM roots").fetchone()) == ("full", 0)
        assert privacy.rules_for(store, "r") == privacy.ScanRules(Path("C:/x"), False, False, frozenset())
        assert privacy.rules_for(store, "nope").suppressed  # a folder the catalog does not know may not be scanned
    finally:
        store.close()

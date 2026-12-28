"""C1: import the earlier Shelf's catalog and recover from a backup. Synthetic legacy databases only; the real
ShelfVisual folder is never opened."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from conftest import card_of
from shelf_app import backup, legacy, privacy, scan
from shelf_app.__main__ import main
from shelf_app.compose import compose
from shelf_app.store import LINKED, SCHEMA_VERSION, Store

SCRIPT = "Downloads/whatever.py"


def _png(color):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buffer, "PNG")
    return buffer.getvalue()


CHOSEN, ART = _png((200, 30, 30)), _png((30, 30, 200))
TABLES = ("roots", "files", "cards", "annotations", "evidence", "collections", "collection_cards", "relations",
          "legacy_imports", "legacy_links", "legacy_quarantine")


def make_legacy(path, rows):
    """A database shaped like the prototype's (reference/Shelf.py `database()`), holding `rows`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE cards(id TEXT PRIMARY KEY, path TEXT, kind TEXT, label TEXT, summary TEXT, art BLOB,
      names TEXT, amount INTEGER, counts TEXT, custom TEXT DEFAULT '', memo TEXT DEFAULT '', section TEXT DEFAULT '',
      chosen BLOB, saved INTEGER DEFAULT 0, links TEXT DEFAULT '[]')""")
    for row in rows:
        db.execute("INSERT INTO cards VALUES (:id,:path,:kind,:label,:summary,:art,:names,:amount,:counts,:custom,:memo,"
                   ":section,:chosen,:saved,:links)", row)
    db.commit()
    db.close()
    return path


def card_row(legacy_id, path, **over):
    row = dict(id=legacy_id, path=str(path) if path is not None else None, kind="Project", label="", summary="", art=None,
               names="[]", amount=0, counts="[]", custom="", memo="", section="", chosen=None, saved=0, links="[]")
    row.update(over)
    return row


def snapshot(store):
    return {t: store.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------------------ the import

def test_the_catalog_schema_has_the_import_tables(store):
    assert store.conn.execute("SELECT version FROM schema_info").fetchone()[0] == SCHEMA_VERSION >= 7
    assert snapshot(store)["legacy_imports"] == 0


def test_owner_fields_land_on_the_card_for_the_same_file_and_the_old_database_is_untouched(scanned, tmp_path):
    store, _, collection, _ = scanned
    db = make_legacy(tmp_path / "old" / "library.sqlite3",
                     [card_row("a", (collection / SCRIPT).resolve(), custom="My script", memo="keep this", saved=1,
                               chosen=CHOSEN, section="Favourites")])
    before = sha(db)
    report = legacy.import_legacy(store, db)
    card = card_of(store, SCRIPT)
    assert (report.placed, report.held, report.unchanged, report.quarantined) == (1, 0, 0, ())
    assert (card.annotation.display_name, card.annotation.note, card.annotation.saved) == ("My script", "keep this", True)
    assert store.owner_cover(card.id) == CHOSEN  # the chosen cover, byte for byte
    assert [(name, n) for _, name, n in store.collections()] == [("Favourites", 1)]
    assert sha(db) == before and not list(db.parent.glob("*-journal"))


def test_what_the_owner_already_wrote_is_never_replaced(scanned, tmp_path):
    store, _, collection, _ = scanned
    card = card_of(store, SCRIPT)
    assert store.edit(card.id, card.annotation.edit_version, {"display_name": "Already mine"}).ok
    db = make_legacy(tmp_path / "old" / "library.sqlite3",
                     [card_row("a", (collection / SCRIPT).resolve(), custom="Old title", memo="old note")])
    legacy.import_legacy(store, db)
    ann = card_of(store, SCRIPT).annotation
    assert (ann.display_name, ann.note) == ("Already mine", "old note")  # the title stays, the empty note is filled


def test_a_card_whose_file_is_not_in_the_catalog_is_kept_with_its_owner_fields(store, tmp_path):
    db = make_legacy(tmp_path / "old" / "library.sqlite3",
                     [card_row("b", tmp_path / "elsewhere" / "thing.psd", kind="Image", label="Auto title", summary="Does stuff",
                               custom="Thing", memo="m", art=ART, chosen=CHOSEN, saved=1)])
    report = legacy.import_legacy(store, db)
    card = store.cards()[0]
    view = compose(card)
    assert (report.placed, report.held) == (0, 1)
    assert (view.title, view.title_is_owner, card.status, card.annotation.saved) == ("Thing", True, "missing", True)
    assert store.owner_cover(card.id) == CHOSEN
    assert view.purpose == "Does stuff" and "earlier Shelf" in view.purpose_why
    assert tuple(store.conn.execute("SELECT name, suppressed FROM roots").fetchone()) == ("Earlier Shelf", 1)
    assert "earlier Shelf" in report.text()


def test_importing_the_same_database_twice_adds_nothing_and_keeps_later_edits(scanned, tmp_path):
    store, _, collection, _ = scanned
    db = make_legacy(tmp_path / "old" / "library.sqlite3", [
        card_row("a", (collection / SCRIPT).resolve(), custom="Mine", section="Favourites"),
        card_row("b", tmp_path / "elsewhere" / "x.py", custom="Other", section="Favourites")])
    first = legacy.import_legacy(store, db)
    card = card_of(store, SCRIPT)
    assert store.edit(card.id, card.annotation.edit_version, {"note": "changed after import"}).ok
    after_first = snapshot(store)
    second = legacy.import_legacy(store, db)
    assert (first.placed, first.held) == (1, 1) and (second.placed, second.held, second.unchanged) == (0, 0, 2)
    assert snapshot(store) == after_first
    assert card_of(store, SCRIPT).annotation.note == "changed after import"


def test_an_interrupted_import_changes_nothing_and_can_be_run_again(scanned, tmp_path):
    store, _, collection, _ = scanned
    db = make_legacy(tmp_path / "old" / "library.sqlite3",
                     [card_row(str(i), tmp_path / "elsewhere" / f"{i}.py", custom=f"c{i}", section="S") for i in range(5)])
    before = snapshot(store)

    def stop_halfway(done, total):
        if done == 3:
            raise RuntimeError("power cut")

    with pytest.raises(RuntimeError):
        legacy.import_legacy(store, db, stop_halfway)
    assert snapshot(store) == before and not store.conn.in_transaction
    report = legacy.import_legacy(store, db)
    assert (report.held, report.total) == (5, 5)


def test_a_bad_row_is_quarantined_with_a_reason_and_the_rest_are_imported(store, tmp_path):
    rows = [card_row("good", tmp_path / "ok.py", custom="Fine"),
            card_row("badlinks", tmp_path / "1.py", links='{"not": "a list"}'),
            card_row("badcover", tmp_path / "2.py", chosen=b"this is not a picture"),
            card_row("badsaved", tmp_path / "3.py", saved=7),
            card_row("nopath", None),
            card_row("badnames", tmp_path / "4.py", names="[unclosed")]
    db = make_legacy(tmp_path / "old" / "library.sqlite3", rows)
    report = legacy.import_legacy(store, db)
    reasons = {legacy_id: reason for legacy_id, _, reason in report.quarantined}
    assert report.held == 1 and report.total == 6 and len(report.quarantined) == 5
    assert "links is not a list" in reasons["badlinks"] and "chosen is not a readable picture" in reasons["badcover"]
    assert "saved" in reasons["badsaved"] and "path is missing" in reasons["nopath"] and "names" in reasons["badnames"]
    assert "could not be imported" in report.text() and "skipped" in report.text()
    legacy.import_legacy(store, db)  # the report is rewritten, not piled up
    assert snapshot(store)["legacy_quarantine"] == 5


def test_a_picture_that_cannot_be_read_costs_only_the_picture(store, tmp_path):
    db = make_legacy(tmp_path / "old" / "library.sqlite3", [card_row("a", tmp_path / "a.py", custom="Mine", art=b"junk")])
    report = legacy.import_legacy(store, db)
    view = compose(store.cards()[0])
    assert (report.held, report.quarantined) == (1, ()) and view.title == "Mine"
    assert any("picture" in w for w in view.warnings)


def test_a_waiting_card_moves_onto_the_real_card_once_its_folder_is_added(store, collection, tmp_path):
    target = (collection / SCRIPT).resolve()
    db = make_legacy(tmp_path / "old" / "library.sqlite3",
                     [card_row("a", target, custom="Mine", memo="m", chosen=CHOSEN, section="Favourites")])
    assert legacy.import_legacy(store, db).held == 1
    root_id = store.add_root(collection)
    scan.ingest(store, root_id, collection)
    second = legacy.import_legacy(store, db)
    real = card_of(store, SCRIPT)
    assert (second.placed, second.held) == (1, 0)
    assert (real.annotation.display_name, real.annotation.note) == ("Mine", "m")
    assert store.owner_cover(real.id) == CHOSEN and len(real.collections) == 1
    assert [c for c in store.cards() if c.root_path.startswith("legacy:")] == []  # the stand-in is retired
    assert legacy.import_legacy(store, db).unchanged == 1


def test_links_become_confirmed_links_where_both_ends_exist_and_the_rest_wait(scanned, tmp_path):
    store, _, collection, _ = scanned
    a, b = (collection / SCRIPT).resolve(), tmp_path / "elsewhere" / "b.py"
    db = make_legacy(tmp_path / "old" / "library.sqlite3", [
        card_row("a", a, links=json.dumps([str(b)])),
        card_row("b", b, links=json.dumps([str(tmp_path / "nowhere.py")]))])
    report = legacy.import_legacy(store, db)
    assert (report.links_made, report.links_waiting) == (1, 1)
    related = store.relations(card_of(store, SCRIPT).id, "confirmed")
    assert [r["kind"] for r in related] == [LINKED]
    assert snapshot(store)["legacy_links"] == 1  # the broken one is kept for repair


@pytest.mark.parametrize("make", ["missing", "not_shelf"])
def test_a_file_that_is_not_an_earlier_catalog_is_refused(store, tmp_path, make):
    db = tmp_path / "x.sqlite3"
    if make == "not_shelf":
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE other(a)")
        conn.commit()
        conn.close()
    before = snapshot(store)
    with pytest.raises(legacy.LegacyError):
        legacy.import_legacy(store, db)
    assert snapshot(store) == before and not db.with_name(db.name + "-journal").exists()


def test_the_command_line_imports_and_reports(tmp_path, capsys):
    db = make_legacy(tmp_path / "old" / "library.sqlite3", [card_row("a", tmp_path / "a.py", custom="Mine")])
    assert main(["--catalog", str(tmp_path / "cat"), "--import-legacy", str(db)]) == 0
    assert "Read 1 cards" in capsys.readouterr().out
    assert main(["--catalog", str(tmp_path / "cat"), "--import-legacy", str(tmp_path / "none.sqlite3")]) == 1
    assert "Not done" in capsys.readouterr().err


# ------------------------------------------------------------------ backup and restore

def _own(store):
    card = card_of(store, SCRIPT)
    assert store.edit(card.id, card.annotation.edit_version, {"note": "before backup", "cover": CHOSEN}).ok
    return card.id


def test_a_backup_verifies_and_records_what_it_holds(scanned, tmp_path):
    store = scanned[0]
    _own(store)
    made = backup.make(store, tmp_path / "bk")
    manifest = json.loads(made.with_suffix(".json").read_text(encoding="utf-8"))
    assert backup.verify(made) == []
    assert manifest["schema"] == SCHEMA_VERSION and manifest["manual_covers"] == 1 and manifest["cards"] == len(store.cards())


def test_a_damaged_or_unlabelled_backup_is_refused(scanned, tmp_path):
    store = scanned[0]
    made = backup.make(store, tmp_path / "bk")
    data = bytearray(made.read_bytes())
    data[-20] ^= 0xFF
    made.write_bytes(bytes(data))
    assert any("checksum" in p for p in backup.verify(made))
    made.with_suffix(".json").unlink()
    assert backup.verify(made) and "manifest" in backup.verify(made)[0]


def test_only_the_newest_seven_daily_backups_are_kept_and_one_is_made_per_day(scanned, tmp_path):
    store, folder = scanned[0], tmp_path / "bk"
    start = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    for day in range(10):
        backup.make(store, folder, start + timedelta(days=day))
    assert len(backup.rotate(folder)) == 3
    assert len(backup.backups(folder)) == 7 and len(list(folder.glob("*.json"))) == 7
    today = start + timedelta(days=20)
    assert backup.daily(store, folder, now=today) is not None
    assert backup.daily(store, folder, now=today + timedelta(hours=3)) is None
    assert len(backup.backups(folder)) == 7


def test_a_restore_brings_back_the_catalog_and_keeps_the_one_it_replaced(scanned, tmp_path):
    store = scanned[0]
    _own(store)
    made = backup.make(store, tmp_path / "bk")
    card = card_of(store, SCRIPT)
    assert store.edit(card.id, card.annotation.edit_version, {"note": "written after the backup"}).ok
    live = tmp_path / "catalog" / "catalog.sqlite3"
    store.close()
    kept = backup.restore(made, live, tmp_path / "bk" / "before")
    restored, previous = Store.open(live), Store.open(kept)
    try:
        assert card_of(restored, SCRIPT).annotation.note == "before backup"
        assert restored.owner_cover(card_of(restored, SCRIPT).id) == CHOSEN
        assert card_of(previous, SCRIPT).annotation.note == "written after the backup"
    finally:
        restored.close()
        previous.close()
    assert backup.verify(kept) == []


def test_a_bad_backup_leaves_the_catalog_exactly_as_it_was(scanned, tmp_path):
    store = scanned[0]
    made = backup.make(store, tmp_path / "bk")
    bad = tmp_path / "bad" / made.name
    bad.parent.mkdir()
    shutil.copyfile(made, bad)
    shutil.copyfile(made.with_suffix(".json"), bad.with_suffix(".json"))
    bad.write_bytes(bad.read_bytes()[:-512])
    live = tmp_path / "catalog" / "catalog.sqlite3"
    store.close()
    before = sha(live)
    with pytest.raises(backup.BackupError):
        backup.restore(bad, live, tmp_path / "before")
    assert sha(live) == before and not list(live.parent.glob("*.restoring"))


def test_a_restore_follows_the_policy_in_force_today(scanned, tmp_path):
    store, root_id, _, _ = scanned
    _own(store)
    made = backup.make(store, tmp_path / "bk")  # taken while the folder was fully open
    privacy.set_privacy(store, root_id, privacy.METADATA_ONLY)
    live = tmp_path / "catalog" / "catalog.sqlite3"
    store.close()
    backup.restore(made, live, tmp_path / "before")
    restored = Store.open(live)
    try:
        assert restored.conn.execute("SELECT privacy FROM roots").fetchone()[0] == privacy.METADATA_ONLY
        assert restored.conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0
        assert restored.conn.execute("SELECT COUNT(*) FROM annotations WHERE cover IS NOT NULL").fetchone()[0] == 0
    finally:
        restored.close()


def test_the_command_line_restores_and_refuses(scanned, tmp_path, capsys):
    store = scanned[0]
    made = backup.make(store, tmp_path / "bk")
    store.close()
    cat = tmp_path / "catalog"
    assert main(["--catalog", str(cat), "--restore", str(made)]) == 0
    assert "Restored" in capsys.readouterr().out
    assert main(["--catalog", str(cat), "--restore", str(tmp_path / "bk" / "catalog-nope.sqlite3")]) == 1
    assert "Not done" in capsys.readouterr().err

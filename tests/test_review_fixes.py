"""Regression tests for defects found in review: each one failed before its fix."""
from __future__ import annotations

import io
import sqlite3
import time

import pytest
from PIL import Image

from shelf_app import scan
from shelf_app.policy import DEFAULT_LIMITS
from shelf_app.readers import image as image_reader
from shelf_app.readers import project, script
from shelf_app.store import Store

from conftest import card_of


def _png(path, size=(40, 40), colour=(200, 60, 60)):
    Image.new("RGB", size, colour).save(path)


def test_failed_commit_rolls_back_and_the_catalog_stays_usable(tmp_path):
    store = Store.open(tmp_path / "c" / "catalog.sqlite3")
    store.conn.execute("PRAGMA busy_timeout=50")
    reader = sqlite3.connect(tmp_path / "c" / "catalog.sqlite3")
    reader.execute("BEGIN")
    reader.execute("SELECT * FROM roots").fetchall()  # holds a read lock, so COMMIT cannot finish
    with pytest.raises(sqlite3.OperationalError):
        store.add_root(tmp_path)
    reader.rollback()
    reader.close()
    assert not store.conn.in_transaction
    assert store.add_root(tmp_path)  # the next write is not wedged
    store.close()


def test_unreadable_result_is_read_again_on_the_next_scan(scanned):
    store, root_id, root, _ = scanned
    card = card_of(store, "Downloads/whatever.py")
    store.conn.execute("UPDATE evidence SET outcome='unreadable' WHERE card_id=?", (card.id,))
    assert store.known(root_id)["Downloads/whatever.py"][2] is False


def test_folder_that_becomes_a_pack_replaces_its_single_picture_cards(store, tmp_path):
    folder = tmp_path / "root" / "Art"
    folder.mkdir(parents=True)
    for n in range(3):
        _png(folder / f"p{n}.png", colour=(n * 70, 90, 200))
    root_id = store.add_root(tmp_path / "root")
    scan.ingest(store, root_id, tmp_path / "root")
    assert len(store.cards()) == 3
    _png(folder / "p3.png", colour=(10, 200, 30))
    scan.ingest(store, root_id, tmp_path / "root")
    assert [c.kind for c in store.cards()] == ["pack"]


def test_exif_rotation_is_reflected_in_the_reported_size(tmp_path):
    path = tmp_path / "phone.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (4000, 3000), (10, 120, 200)).save(path, exif=exif)
    _, shown = image_reader.load_cover(path, DEFAULT_LIMITS)
    assert shown == (3000, 4000)


def test_a_png_that_is_really_postscript_is_refused(tmp_path):
    path = tmp_path / "x.png"
    path.write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n")
    with pytest.raises(image_reader.ReaderError):
        image_reader.load_cover(path, DEFAULT_LIMITS)


def test_hostile_unterminated_markup_stays_fast(tmp_path):
    started = time.perf_counter()
    ps1 = tmp_path / "h.ps1"
    ps1.write_text("<#" * 100_000, encoding="utf-8")
    script.read(ps1, DEFAULT_LIMITS)
    readme = tmp_path / "README.md"
    readme.write_text("<img" * 25_000 + "\n" + "![" * 25_000 + "\n", encoding="utf-8")
    project.readme_info(readme.read_text(encoding="utf-8"))
    assert time.perf_counter() - started < 5


def test_a_huge_header_image_does_not_make_the_whole_archive_unreadable():
    buffer = io.BytesIO()
    Image.new("1", (14000, 14000)).save(buffer, "PNG")
    data = buffer.getvalue()
    candidates = [project.Candidate("big.png", len(data), False)]
    assert project.pick_cover(candidates, lambda rel: data, DEFAULT_LIMITS) is None

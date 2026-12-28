"""A6: a package shows what is inside it, safely, without extracting anything."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from shelf_app import demo, readers, scan
from shelf_app.compose import compose
from shelf_app.policy import Limits

from conftest import card_of, view_of


def make_zip(path: Path, members: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def png(color, size=(64, 64)) -> bytes:
    return demo.png_bytes(Image.new("RGB", size, color))


def test_vague_zip_becomes_a_titled_screenshot_card(scanned):
    view = view_of(scanned[0], "Downloads/portable_x64.zip")
    assert view.title == "Cutout utility"
    assert view.purpose == "Remove a plain background from a picture."
    assert "demo.png" in view.cover_why and "nothing was extracted" in view.cover_why


def test_a_real_demo_beats_a_logo(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"logo.png": png((1, 2, 3), (300, 300)), "docs/demo.png": png((9, 9, 9), (200, 120))})
    ev = readers.read(z, "archive")
    assert "demo.png" in ev.cover.source


def test_a_large_icon_still_loses_to_a_small_screenshot(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"icon.png": png((1, 2, 3), (500, 500)), "screenshot.png": png((9, 9, 9), (100, 60))})
    assert "screenshot.png" in readers.read(z, "archive").cover.source


def test_nothing_is_extracted_and_the_source_is_untouched(collection):
    before = sorted(p.relative_to(collection).as_posix() for p in collection.rglob("*"))
    readers.read(collection / "Downloads" / "portable_x64.zip", "archive")
    assert sorted(p.relative_to(collection).as_posix() for p in collection.rglob("*")) == before


def test_dependency_folders_are_skipped_and_counted(tmp_path):
    ev = readers.read(make_zip(tmp_path / "a.zip", {"app/run.py": "x", "app/node_modules/dep.js": "y"}), "archive")
    assert ev.facts["skipped"] == {"dependency folder": 1}
    assert ev.facts["members"] == ["app/run.py"]


def test_unsafe_member_paths_are_skipped(tmp_path):
    ev = readers.read(make_zip(tmp_path / "a.zip", {"../evil.txt": "x", "/abs.txt": "x", "ok.txt": "x"}), "archive")
    assert ev.facts["skipped"] == {"unsafe path": 2} and ev.facts["members"] == ["ok.txt"]
    assert not (tmp_path.parent / "evil.txt").exists()


def test_encrypted_members_are_skipped(tmp_path):
    z = make_zip(tmp_path / "enc.zip", {"README.md": "# Secret\n\nHidden."})
    raw = bytearray(z.read_bytes())
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):  # local header, central directory
        raw[raw.index(signature) + offset] |= 0x1  # general-purpose flag bit 0: encrypted
    z.write_bytes(bytes(raw))
    ev = readers.read(z, "archive")
    assert ev.facts["skipped"] == {"encrypted": 1} and ev.first("title") is None


def test_truncated_zip_leaves_a_card_and_the_scan_continues(tmp_path, store):
    good = make_zip(tmp_path / "good.zip", {"README.md": "# Good\n\nWorks."})
    data = good.read_bytes()
    (tmp_path / "cut.zip").write_bytes(data[: len(data) // 2])
    (tmp_path / "next.py").write_text('"""Next."""', encoding="utf-8")
    root_id = store.add_root(tmp_path)
    scan.ingest(store, root_id, tmp_path)
    cut = view_of(store, "cut.zip")
    assert cut.outcome == "unreadable" and cut.title == "cut" and cut.warnings
    assert view_of(store, "next.py").title == "Next"
    assert view_of(store, "good.zip").title == "Good"


def test_member_over_budget_is_not_read(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"README.md": "# Title\n\n" + "x" * 500})
    ev = readers.read(z, "archive", Limits(zip_member=100))
    assert ev.first("title") is None


def test_total_decoded_budget_stops_reading(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"README.md": "# T\n\nbody", "a.png": png((1, 1, 1)), "b.png": png((2, 2, 2))})
    ev = readers.read(z, "archive", Limits(zip_total=50))
    assert any("decoded-size budget" in w for w in ev.warnings)


def test_too_many_entries_is_over_budget(tmp_path):
    z = make_zip(tmp_path / "a.zip", {f"f{i}.txt": "x" for i in range(5)})
    ev = readers.read(z, "archive", Limits(zip_entries=3))
    assert ev.outcome == "over_budget" and ev.cover is None


def test_container_over_budget_is_not_opened(tmp_path):
    z = make_zip(tmp_path / "a.zip", {"README.md": "# T"})
    assert readers.read(z, "archive", Limits(zip_container=10)).outcome == "over_budget"


def test_zip_without_readme_still_gets_a_picture(tmp_path):
    ev = readers.read(make_zip(tmp_path / "pics.zip", {"shot.png": png((5, 5, 5))}), "archive")
    assert ev.cover is not None and ev.first("title") is None
    assert compose(_card_for(tmp_path, ev)).title == "pics"


def _card_for(tmp_path, ev):
    from shelf_app.store import Annotation, CardData
    ann = Annotation(None, None, None, None, False, None, 0, False, False)
    return CardData("id", "r", str(tmp_path), "archive", "pics.zip", "present", 1, 1, 1, None, 1, 0, 0, ann, ev, True,
                    ev.cover is not None, ev.cover.source if ev.cover else None, None)

"""A5: artwork is recognisable, or the card says exactly why it is not."""
from __future__ import annotations

import io
import struct

from PIL import Image, ImageChops, ImageStat

from shelf_app import demo, readers, scan
from shelf_app.policy import Limits

from conftest import card_of


def cover_image(ev):
    return Image.open(io.BytesIO(ev.cover.png))


def closeness(a: Image.Image, b: Image.Image) -> float:
    b = b.convert("RGB").resize(a.size)
    return sum(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b)).mean) / 3


def test_transparent_png_sits_on_a_neutral_matte(tmp_path):
    path = tmp_path / "logo.png"
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(path)
    pixel = cover_image(readers.read(path, "image")).getpixel((5, 5))
    assert pixel == (46, 48, 54)


def test_portrait_picture_keeps_its_aspect_ratio(tmp_path):
    path = tmp_path / "tall.png"
    Image.new("RGB", (100, 400), (200, 50, 50)).save(path)
    ev = readers.read(path, "image")
    w, h = cover_image(ev).size
    assert (w, h) == (100, 400) and ev.facts["height"] == 400


def test_exif_orientation_is_applied(tmp_path):
    path = tmp_path / "turned.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to display
    Image.new("RGB", (120, 60), (10, 120, 10)).save(path, exif=exif)
    assert cover_image(readers.read(path, "image")).size == (60, 120)


def test_over_budget_picture_falls_back_to_facts(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (50, 50)).save(path)
    ev = readers.read(path, "image", Limits(image_pixels=100))
    assert ev.outcome == "over_budget" and ev.cover is None and ev.warnings


def test_corrupt_picture_is_unreadable_not_fatal(tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\nnot really")
    ev = readers.read(path, "image")
    assert ev.outcome == "unreadable" and ev.cover is None


def test_psd_uses_the_saved_composite(tmp_path):
    path = tmp_path / "Untitled-7.psd"
    demo.make_psd(path, demo.poster())
    ev = readers.read(path, "psd")
    assert ev.outcome == "ok" and ev.cover.label is None
    assert "composite saved inside" in ev.cover.source
    assert ev.facts["layers"] == 3
    assert closeness(cover_image(ev), demo.poster()) < 10


def test_psd_without_composite_is_rebuilt_and_labelled_approximate(tmp_path):
    path = tmp_path / "layers.psd"
    demo.make_psd(path, demo.poster(), composite=False)
    ev = readers.read(path, "psd")
    assert ev.outcome == "ok" and ev.cover.label == "Approximate"
    assert "layers" in ev.cover.source


def test_psd_without_composite_or_layers_says_so(tmp_path):
    path = tmp_path / "empty.psd"
    demo.make_psd(path, demo.poster(), layers=False, composite=False)
    ev = readers.read(path, "psd")
    assert ev.outcome == "no_preview" and ev.cover is None
    assert any("Choose a cover" in w for w in ev.warnings)


def test_psd_over_budget_offers_a_way_out(tmp_path):
    path = tmp_path / "huge.psd"
    demo.make_psd(path, demo.poster())
    ev = readers.read(path, "psd", Limits(psd_pixels=100))
    assert ev.outcome == "over_budget" and "choose a cover" in ev.warnings[0].lower()


def test_truncated_psd_is_unreadable_not_fatal(tmp_path):
    path = tmp_path / "cut.psd"
    demo.make_psd(path, demo.poster())
    path.write_bytes(path.read_bytes()[:300])
    assert readers.read(path, "psd").outcome == "unreadable"


def test_minimal_prototype_psd_does_not_break_the_reader(tmp_path):
    w, h = 64, 48
    header = struct.pack(">4sH6xHIIHHIIIH", b"8BPS", 1, 3, h, w, 8, 3, 0, 0, 0, 0)
    path = tmp_path / "baseline.psd"
    path.write_bytes(header + b"\x00" * (2 * w * h) + b"\xff" * (w * h))
    assert readers.read(path, "psd").outcome in {"ok", "no_preview", "unreadable"}


def test_pasted_cover_survives_a_rescan_of_a_changed_psd(scanned):
    store, root_id, root, _ = scanned
    card = card_of(store, "Downloads/Untitled-7.psd")
    pasted = demo.png_bytes(Image.new("RGB", (20, 20), (1, 2, 3)))
    assert store.edit(card.id, 0, {"cover": pasted}).ok
    demo.make_psd(root / "Downloads" / "Untitled-7.psd", demo.poster((240, 320)))
    scan.ingest(store, root_id, root)
    assert store.owner_cover(card.id) == pasted
    assert card_of(store, "Downloads/Untitled-7.psd").file_revision == 2

"""Read-only regression checks of the supplied Shelf prototype. Uses synthetic files."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import struct
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / "reference" / "Shelf.py"
EXPECTED = "d97b1369880a4d93a9a4aa8efab5503a0f5b3ce9e522366be0b72ff294b2c8dd"


def load_reference():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != EXPECTED:
        raise SystemExit("The reference file changed. Test an unmodified copy of the developer kit.")
    spec = importlib.util.spec_from_file_location("shelf_reference", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shelf = load_reference()


def sample_psd():
    w, h = 64, 48
    header = struct.pack(">4sH6xHIIHHIIIH", b"8BPS", 1, 3, h, w, 8, 3, 0, 0, 0, 0)
    return header + b"\x00" * (2 * w * h) + b"\xff" * (w * h)


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "Downloads"
        self.root.mkdir()
        self.png = self.root / "preview.png"
        self.psd = self.root / "Untitled-7.psd"
        self.psd.write_bytes(sample_psd())
        with shelf.Image.open(self.psd) as im:
            self.assertEqual((im.format, im.size), ("PSD", (64, 48)))
            im.save(self.png, "PNG")
        self.py = self.root / "whatever.py"
        self.py.write_text('"""Rename photos by date."""\nraise RuntimeError("Do not run scanned code")\n', encoding="utf-8")
        self.ps1 = self.root / "trial.ps1"
        self.ps1.write_text('# List file sizes\nthrow "Do not run scanned code"\n', encoding="utf-8")
        self.zip = self.root / "portable_x64.zip"
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("tools/README.md", "# Cutout utility\n\nRemove a plain background from a picture.")
            bundle.write(self.png, "tools/docs/demo.png")
            bundle.writestr("tools/node_modules/junk.js", "irrelevant")
        self.db = shelf.database(self.base / "isolated-catalog")
        self.addCleanup(self.db.close)

    def scan(self):
        items = []
        def receive(kind, row):
            if kind == "item":
                items.append(row)
        report = shelf.scan(self.root, receive, threading.Event())
        self.assertFalse(report["errors"])
        with self.db:
            for row in items:
                shelf.insert(self.db, row)
        return items

    def record(self, path):
        return self.db.execute("SELECT * FROM cards WHERE id=?", (shelf.key(path),)).fetchone()

    def inventory(self):
        return {p.relative_to(self.root): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob("*") if p.is_file()}

    def test_scripts_are_listed_without_purpose(self):
        self.scan()
        for file in (self.py, self.ps1):
            row = self.record(file)
            self.assertEqual((row["label"], row["summary"], row["art"]), (file.stem, "", None))

    def test_valid_psd_is_listed_without_automatic_art(self):
        self.scan()
        self.assertEqual(self.record(self.psd)["kind"], "PSD")
        self.assertIsNone(self.record(self.psd)["art"])
        self.assertTrue(shelf.card(self.png)[5])

    def test_zip_uses_readme_and_cover(self):
        self.scan()
        row = self.record(self.zip)
        self.assertEqual(row["label"], "Cutout utility")
        self.assertTrue(row["art"])
        self.assertEqual(row["amount"], 2)

    def test_same_path_preserves_manual_choices(self):
        self.scan()
        cover = self.record(self.zip)["art"]
        links = json.dumps([str(self.png)])
        with self.db:
            self.db.execute("UPDATE cards SET custom=?, memo=?, section=?, chosen=?, saved=1, links=? WHERE id=?",
                            ("Clock", "Retry", "Weekend", cover, links, shelf.key(self.py)))
        self.scan()
        row = self.record(self.py)
        self.assertEqual(tuple(row[k] for k in ("custom","memo","section","chosen","saved","links")),
                         ("Clock","Retry","Weekend",cover,1,links))

    def test_move_leaves_old_id_and_new_unannotated_row(self):
        self.scan()
        old = self.py
        with self.db:
            self.db.execute("UPDATE cards SET memo='Keep me' WHERE id=?", (shelf.key(old),))
        new = old.rename(self.root / "renamed.py")
        self.scan()
        self.assertEqual(self.record(old)["memo"], "Keep me")
        self.assertEqual(self.record(new)["memo"], "")

    def test_nested_loose_scripts_are_grouped(self):
        misc = self.root / "Misc"
        misc.mkdir()
        for name in ("test.py", "test2.ps1"):
            (misc / name).write_text("# sample", encoding="utf-8")
        self.scan()
        self.assertEqual(self.record(misc)["amount"], 2)
        self.assertIsNone(self.record(misc / "test.py"))

    def test_project_summary_names_stop_at_eighty(self):
        repo = self.root / "Sample"
        repo.mkdir()
        (repo / "pyproject.toml").write_text("[project]", encoding="utf-8")
        for i in range(101):
            (repo / f"unit{i}.py").write_text("pass", encoding="utf-8")
        self.scan()
        row = self.record(repo)
        self.assertEqual((row["amount"],len(json.loads(row["names"]))), (102,80))

    def test_same_path_replacement_retains_old_annotation(self):
        self.scan()
        with self.db:
            self.db.execute("UPDATE cards SET memo='Old purpose' WHERE id=?", (shelf.key(self.py),))
        self.py.unlink()
        self.py.write_text('"""Different project."""', encoding="utf-8")
        self.scan()
        self.assertEqual(self.record(self.py)["memo"], "Old purpose")

    def test_scan_leaves_source_bytes_intact(self):
        before = self.inventory()
        self.scan()
        self.scan()
        self.assertEqual(before, self.inventory())


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Render review screenshots of the demo collection, headless. Usage: python tools/screenshots.py [OUT_DIR]"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":  # the offscreen plugin does not find system fonts on its own
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PySide6.QtWidgets import QApplication

from shelf_app import demo
from shelf_app.store import Store
from shelf_app.ui.window import MainWindow

PROJECT = Path(__file__).resolve().parents[1]
SHOTS = (
    ("01-library", None),
    ("02-script", "Downloads/whatever.py"),
    ("03-photoshop", "Downloads/Untitled-7.psd"),
    ("04-archive", "Downloads/portable_x64.zip"),
    ("05-ambiguous-installer", "Downloads/setup_2.1.exe"),
    ("06-project", "Experiments/LED clock build"),
    ("07-group", "Experiments/Weekend scripts"),
)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        root = demo.build(Path(tmp) / "collection")
        store = Store.open(Path(tmp) / "catalog" / "catalog.sqlite3")
        win = MainWindow(store)
        win.modal_dialogs = False
        win.resize(1360, 820)
        win.show()
        win.add_folder(root, blocking=True)
        app.processEvents()
        cards = {c.rel_path: c.id for c in store.cards()}
        for name, rel in SHOTS:
            if rel:
                win.select_card(cards[rel])
            app.processEvents()
            win.grab().save(str(out / f"{name}.png"))
        win.select_card(cards["Downloads/whatever.py"])
        win.show_evidence()
        app.processEvents()
        win.evidence_dialog.grab().save(str(out / "08-evidence.png"))
        win.evidence_dialog.close()
        win.individual.setChecked(True)
        app.processEvents()
        win.grab().save(str(out / "09-individual-items.png"))
        win.close()
        store.close()
    print(f"Wrote {len(SHOTS) + 2} screenshots to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT / "docs" / "screenshots")

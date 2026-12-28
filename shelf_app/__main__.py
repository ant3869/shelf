"""Launch: `python -m shelf_app`. With no arguments it opens a private demo catalog over a synthetic collection."""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from . import __version__, demo
from .store import Store


def default_catalog_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "ShelfDemo"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shelf", description="A visual library for the things you make and find.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--catalog", type=Path, help="folder for the catalog (default: %%LOCALAPPDATA%%\\ShelfDemo)")
    parser.add_argument("--add", type=Path, action="append", default=[],
                        help="approve a folder and scan it (read-only). May be repeated.")
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication
    from .ui.style import app_icon
    from .ui.window import MainWindow

    logging.basicConfig(level=logging.WARNING)
    catalog = args.catalog or default_catalog_dir()
    store = Store.open(catalog / "catalog.sqlite3")
    if sys.platform == "win32":  # without its own id the taskbar groups Shelf under python.exe and shows Python's icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Shelf.App")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setWindowIcon(app_icon())
    window = MainWindow(store)

    folders = list(args.add)
    if not folders and not store.roots():
        sample = catalog / "demo-collection"
        if not sample.exists():
            demo.build(sample)
        folders = [sample]
    for folder in folders:
        if not folder.is_dir():
            print(f"Not a folder: {folder}", file=sys.stderr)
            return 2
        window.add_folder(folder)
    window.show()
    code = app.exec()
    store.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())

"""Launch: `python -m shelf_app`. With no arguments it opens a private demo catalog over a synthetic collection."""
from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
from pathlib import Path

from . import __version__, backup, demo, legacy
from .store import Store

log = logging.getLogger(__name__)


def default_catalog_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "ShelfDemo"


def maintenance(args: argparse.Namespace, catalog: Path) -> int:
    """The commands that change the catalog and exit without opening a window."""
    file = catalog / "catalog.sqlite3"
    try:
        if args.restore:
            kept = backup.restore(args.restore, file, catalog / "backups" / "before-restore")
            print(f"Restored {args.restore.name}." + (f" The previous catalog was kept as {kept}." if kept else ""))
            return 0
        store = Store.open(file)
        try:
            print(legacy.import_legacy(store, args.import_legacy).text())
        finally:
            store.close()
        return 0
    except (backup.BackupError, legacy.LegacyError, RuntimeError, OSError) as exc:
        print(f"Not done: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shelf", description="A visual library for the things you make and find.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--catalog", type=Path, help="folder for the catalog (default: %%LOCALAPPDATA%%\\ShelfDemo)")
    parser.add_argument("--add", type=Path, action="append", default=[],
                        help="approve a folder and scan it (read-only). May be repeated.")
    parser.add_argument("--import-legacy", type=Path, nargs="?", const=legacy.default_path(), metavar="LIBRARY",
                        help="import the earlier Shelf's library.sqlite3 (read-only copy; safe to repeat) and exit")
    parser.add_argument("--restore", type=Path, metavar="BACKUP",
                        help="replace the catalog with a verified backup (the old one is kept) and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    catalog = args.catalog or default_catalog_dir()
    if args.restore or args.import_legacy:
        return maintenance(args, catalog)

    from PySide6.QtWidgets import QApplication
    from .ui.style import app_icon
    from .ui.window import MainWindow

    store = Store.open(catalog / "catalog.sqlite3")
    try:
        backup.daily(store, catalog / "backups")
    except (OSError, sqlite3.Error):  # a full disk must not stop the app from opening
        log.warning("Today's catalog backup could not be made.")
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

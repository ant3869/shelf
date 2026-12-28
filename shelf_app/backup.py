"""C1: backups of the catalog and a restore that checks before it switches.

A backup is SQLite's online backup of the open catalog (consistent while the app runs), written beside a small manifest that
records the format, schema, counts and a checksum. It holds your private notes and covers but not your original files.
A restore verifies the backup, keeps a copy of the catalog it replaces, makes the backup follow today's privacy choices
(`privacy.restore_backup`), and only then switches. If anything fails the previous catalog is still in place.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from . import __version__, privacy
from .store import SCHEMA_VERSION, Store

FORMAT = 1
KEEP = 7  # rolling daily backups kept by default
STAMP = "%Y%m%d-%H%M%S"


class BackupError(Exception):
    """A backup is damaged or unusable, or a restore could not be completed."""


def _manifest_path(backup: Path) -> Path:
    return backup.with_suffix(".json")


def _digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _open_readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _counts(conn: sqlite3.Connection) -> tuple[int, int, int]:
    """(schema version, cards, owner covers) of a catalog."""
    schema = conn.execute("SELECT version FROM schema_info").fetchone()[0]
    cards = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    covers = conn.execute("SELECT COUNT(*) FROM annotations WHERE cover IS NOT NULL").fetchone()[0]
    return schema, cards, covers


def make(store: Store, folder: Path, now: datetime | None = None) -> Path:
    """Back up the open catalog into `folder`. Returns the backup file; its manifest is beside it."""
    folder.mkdir(parents=True, exist_ok=True)
    moment = now or datetime.now(timezone.utc)
    final = folder / f"catalog-{moment.strftime(STAMP)}.sqlite3"
    partial = final.with_name(final.name + ".part")
    target = sqlite3.connect(partial)
    try:
        store.conn.backup(target)
    finally:
        target.close()
    copy = _open_readonly(partial)
    try:
        schema, cards, covers = _counts(copy)
    finally:
        copy.close()
    manifest = {"format": FORMAT, "app_version": __version__, "schema": schema, "made_at": moment.isoformat(timespec="seconds"),
                "cards": cards, "manual_covers": covers, "sha256": _digest(partial)}
    os.replace(partial, final)
    _manifest_path(final).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return final


def verify(backup: Path) -> list[str]:
    """What is wrong with a backup, in plain words. An empty list means it can be restored."""
    problems: list[str] = []
    try:
        manifest = json.loads(_manifest_path(backup).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"the manifest cannot be read ({exc.__class__.__name__})"]
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        return ["the backup was made by an incompatible version"]
    if manifest.get("sha256") != _digest(backup):
        problems.append("the file does not match its checksum")
    try:
        conn = _open_readonly(backup)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                problems.append("the database fails its integrity check")
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                problems.append("the database has broken references")
            schema, cards, covers = _counts(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return problems + [f"the database cannot be read ({exc})"]
    if schema > SCHEMA_VERSION:
        problems.append(f"it is from a newer Shelf (schema {schema})")
    if (schema, cards, covers) != (manifest.get("schema"), manifest.get("cards"), manifest.get("manual_covers")):
        problems.append("its contents do not match its manifest")
    return problems


def backups(folder: Path) -> list[Path]:
    """The backups in a folder, newest first."""
    return sorted(folder.glob("catalog-*.sqlite3"), reverse=True)


def rotate(folder: Path, keep: int = KEEP) -> list[Path]:
    """Delete all but the newest `keep` backups (and their manifests) in `folder`. Returns what was deleted."""
    removed = backups(folder)[keep:]
    for old in removed:
        old.unlink(missing_ok=True)
        _manifest_path(old).unlink(missing_ok=True)
    return removed


def daily(store: Store, folder: Path, keep: int = KEEP, now: datetime | None = None) -> Path | None:
    """Make today's backup unless there already is one, then trim old ones. Returns the new backup, or None."""
    moment = now or datetime.now(timezone.utc)
    if any(p.name.startswith(f"catalog-{moment.strftime('%Y%m%d')}-") for p in backups(folder)):
        return None
    made = make(store, folder, moment)
    rotate(folder, keep)
    return made


def restore(backup: Path, catalog: Path, recovery_folder: Path) -> Path | None:
    """Replace the catalog file at `catalog` (which must not be open) with `backup`. Returns the copy kept of the old one."""
    problems = verify(backup)
    if problems:
        raise BackupError("; ".join(problems))
    policies: list[privacy.RootPolicy] = []
    kept: Path | None = None
    if catalog.exists():
        current = Store.open(catalog)
        try:
            policies = privacy.policy_of(current)
            kept = make(current, recovery_folder)
        finally:
            current.close()
    try:
        privacy.restore_backup(backup, catalog, policies)
        check = Store.open(catalog)
        check.close()
    except Exception as exc:
        if kept is not None:  # put back exactly what was there
            shutil.copyfile(kept, catalog)
        raise BackupError(f"the restore failed and the previous catalog was kept: {exc}") from exc
    return kept

"""Privacy that can be undone (plan B6, sections 6 and 9).

Three separate choices, none of which touches an original file:

- **Metadata only** for a folder: nothing is read, and every stored reading result and picture (automatic or pasted) is purged.
  The owner's own words stay. Returning to full access rebuilds automatic previews; a purged pasted cover is gone.
- **Exclude** a folder or file inside a folder: it is never walked, and its cards leave the shelf with their readings purged.
  Notes are kept, so removing the exclusion and rescanning brings the cards back.
- **Forget** a folder: its cards, notes and files are erased from the catalog and the folder is not imported again until allowed.

Every write path re-checks this policy inside its own transaction, so a reader that was already running when the policy
tightened cannot store its answer afterwards.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from .jobs import Runner
from .model import Evidence, Outcome
from .policy import Limits
from .store import Store

log = logging.getLogger(__name__)

FULL, METADATA_ONLY = "full", "metadata_only"
MODES = (FULL, METADATA_ONLY)
CHUNK = 500
OWNER_FIELDS = ("display_name", "note", "next_action", "purpose")
REPLACED = "#replaced-"  # what detach_file appends to a path it frees


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_rel(text: str) -> str | None:
    """A folder or file name inside a root, as '/'-separated parts. Anything that could leave the root is refused."""
    parts = [p.strip() for p in text.replace("\\", "/").split("/") if p.strip() not in ("", ".")]
    if not parts or ".." in parts or any(":" in p for p in parts):
        return None
    return "/".join(parts)


def _under(rel_path: str, prefix_folded: str) -> bool:
    path = rel_path.split(REPLACED)[0].casefold()
    return path == prefix_folded or path.startswith(prefix_folded + "/")


@dataclass(frozen=True)
class ScanRules:
    """What a scan may do in one folder. Read when the scan starts; the store checks again on every write."""

    root: Path | None = None
    metadata_only: bool = False
    suppressed: bool = False
    excluded: frozenset[str] = frozenset()  # case-folded paths below the root

    def blocks(self, rel: str) -> bool:
        return any(_under(rel, prefix) for prefix in self.excluded)


class Withholding(Runner):
    """Stands in for a reader on a metadata-only folder: every question gets no answer and no file is opened."""

    def read(self, path: Path, kind: str, limits: Limits) -> Evidence | None:
        return None

    def project(self, path: Path, members: Sequence[tuple[str, int]], limits: Limits) -> Evidence | None:
        return None

    def pack(self, paths: Sequence[Path], limits: Limits) -> Evidence | None:
        return None


def rules_for(store: Store, root_id: str) -> ScanRules:
    row = store.conn.execute("SELECT base_path, privacy, suppressed FROM roots WHERE id=?", (root_id,)).fetchone()
    if row is None:
        return ScanRules(suppressed=True)  # a folder the catalog does not know may not be scanned
    excluded = frozenset(r[0].casefold() for r in store.conn.execute("SELECT rel_path FROM exclusions WHERE root_id=?", (root_id,)))
    return ScanRules(Path(row["base_path"]), row["privacy"] == METADATA_ONLY, bool(row["suppressed"]), excluded)


# ----------------------------------------------------------------------------- what a change would affect

@dataclass(frozen=True)
class Preview:
    cards: int
    readings: int  # cards holding a stored reading (description, summary, automatic cover)
    covers: int  # pictures that would be removed: automatic and pasted
    pasted_covers: int  # of those, the owner's own, which cannot be rebuilt
    owner_text: int  # cards whose own titles, notes or next actions stay


def _chunks(ids: list[str]) -> Iterable[list[str]]:
    for i in range(0, len(ids), CHUNK):
        yield ids[i:i + CHUNK]


def _card_ids(store: Store, root_id: str, rel: str | None = None) -> list[str]:
    rows = store.conn.execute("SELECT c.id, f.rel_path FROM cards c JOIN files f ON f.id=c.primary_file WHERE c.root_id=?",
                              (root_id,)).fetchall()
    prefix = rel.casefold() if rel else None
    return [r["id"] for r in rows if prefix is None or _under(r["rel_path"], prefix)]


def _preview(store: Store, ids: list[str]) -> Preview:
    readings = automatic = pasted = text = 0
    owner = " OR ".join(f"{f} IS NOT NULL" for f in OWNER_FIELDS)
    for chunk in _chunks(ids):
        marks = ",".join("?" * len(chunk))
        row = store.conn.execute(f"SELECT COUNT(*), COALESCE(SUM(cover IS NOT NULL), 0) FROM evidence WHERE card_id IN ({marks})",
                                 chunk).fetchone()
        readings, automatic = readings + row[0], automatic + row[1]
        row = store.conn.execute(f"SELECT COALESCE(SUM(cover IS NOT NULL OR previous_cover IS NOT NULL), 0), "
                                 f"COALESCE(SUM({owner}), 0) FROM annotations WHERE card_id IN ({marks})", chunk).fetchone()
        pasted, text = pasted + row[0], text + row[1]
    return Preview(len(ids), readings, automatic + pasted, pasted, text)


def preview_privacy(store: Store, root_id: str) -> Preview:
    """What metadata-only would purge in this folder."""
    return _preview(store, _card_ids(store, root_id))


def preview_exclusion(store: Store, root_id: str, rel: str) -> Preview:
    clean = clean_rel(rel)
    return _preview(store, _card_ids(store, root_id, clean) if clean else [])


def preview_forget(store: Store, root_id: str) -> Preview:
    return _preview(store, _card_ids(store, root_id))


# ----------------------------------------------------------------------------- the changes

def _purge_derived(store: Store, ids: list[str]) -> None:
    """Delete stored readings and every picture. Call inside a transaction. Owner text is left alone."""
    for chunk in _chunks(ids):
        marks = ",".join("?" * len(chunk))
        store.conn.execute(f"DELETE FROM evidence WHERE card_id IN ({marks})", chunk)
        store.conn.execute("UPDATE annotations SET cover=NULL, previous_cover=NULL, edit_version=edit_version+1 "
                           f"WHERE card_id IN ({marks}) AND (cover IS NOT NULL OR previous_cover IS NOT NULL)", chunk)


def set_privacy(store: Store, root_id: str, mode: str) -> Outcome:
    if mode not in MODES:
        return Outcome(False, "unknown privacy mode")
    with store.tx():
        if not store.conn.execute("UPDATE roots SET privacy=? WHERE id=?", (mode, root_id)).rowcount:
            return Outcome(False, "unknown folder")
        if mode == METADATA_ONLY:
            _purge_derived(store, _card_ids(store, root_id))
    log.info("folder %s: privacy mode %s", root_id, mode)
    return Outcome(True)


def add_exclusion(store: Store, root_id: str, rel: str) -> Outcome:
    clean = clean_rel(rel)
    if clean is None:
        return Outcome(False, "enter a folder or file inside this folder")
    prefix = clean.casefold()
    with store.tx():
        if not store.conn.execute("SELECT 1 FROM roots WHERE id=?", (root_id,)).fetchone():
            return Outcome(False, "unknown folder")
        store.conn.execute("INSERT OR IGNORE INTO exclusions (root_id, rel_path, made_at) VALUES (?,?,?)", (root_id, clean, _now()))
        ids = _card_ids(store, root_id, clean)
        _purge_derived(store, ids)
        for chunk in _chunks(ids):
            store.conn.execute(f"UPDATE cards SET state='excluded' WHERE state='active' AND id IN ({','.join('?' * len(chunk))})", chunk)
        files = [r["id"] for r in store.conn.execute("SELECT id, rel_path FROM files WHERE root_id=? AND status='present'", (root_id,))
                 if _under(r["rel_path"], prefix)]
        for chunk in _chunks(files):
            store.conn.execute(f"UPDATE files SET status='excluded' WHERE id IN ({','.join('?' * len(chunk))})", chunk)
    log.info("folder %s: one path excluded", root_id)
    return Outcome(True)


def remove_exclusion(store: Store, root_id: str, rel: str) -> Outcome:
    """Stop excluding a path. Its cards return the next time the folder is scanned."""
    clean = clean_rel(rel)
    with store.tx():
        removed = bool(clean) and store.conn.execute("DELETE FROM exclusions WHERE root_id=? AND rel_path=? COLLATE NOCASE",
                                                     (root_id, clean)).rowcount
    return Outcome(bool(removed), "" if removed else "that path was not excluded")


def exclusions(store: Store, root_id: str) -> list[str]:
    return [r[0] for r in store.conn.execute("SELECT rel_path FROM exclusions WHERE root_id=? ORDER BY rel_path", (root_id,))]


def forget_root(store: Store, root_id: str) -> Outcome:
    """Erase this folder's cards, notes, readings and file records, and refuse to scan it until `allow_again`."""
    with store.tx():
        if not store.conn.execute("SELECT 1 FROM roots WHERE id=?", (root_id,)).fetchone():
            return Outcome(False, "unknown folder")
        store.conn.execute("DELETE FROM cards WHERE root_id=?", (root_id,))  # annotations, members, readings, links cascade
        store.conn.execute("DELETE FROM files WHERE root_id=?", (root_id,))
        store.conn.execute("UPDATE roots SET suppressed=1, watch=0, last_scan=NULL, boundary=NULL WHERE id=?", (root_id,))
    log.info("folder %s: forgotten", root_id)
    return Outcome(True)


def allow_again(store: Store, root_id: str) -> Outcome:
    with store.tx():
        changed = store.conn.execute("UPDATE roots SET suppressed=0 WHERE id=?", (root_id,)).rowcount
    return Outcome(bool(changed), "" if changed else "unknown folder")


def owner_text(store: Store, root_id: str) -> list[dict[str, str]]:
    """The owner's own words for a folder, as an export: paths relative to the folder, titles, notes, next actions.
    No pictures, no stored readings, no absolute paths."""
    owner = " OR ".join(f"a.{f} IS NOT NULL" for f in OWNER_FIELDS)
    rows = store.conn.execute(
        "SELECT f.rel_path, a.display_name, a.note, a.next_action, a.purpose FROM cards c JOIN files f ON f.id=c.primary_file "
        f"JOIN annotations a ON a.card_id=c.id WHERE c.root_id=? AND ({owner}) ORDER BY f.rel_path", (root_id,)).fetchall()
    return [{"path": r["rel_path"].split(REPLACED)[0], **{f: r[f] for f in OWNER_FIELDS if r[f] is not None}} for r in rows]


def export_owner_text(store: Store, root_id: str, dest: Path) -> int:
    rows = owner_text(store, root_id)
    dest.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(rows)


# ----------------------------------------------------------------------------- a restored backup obeys today's policy

@dataclass(frozen=True)
class RootPolicy:
    base_path: str
    privacy: str = FULL
    suppressed: bool = False
    excluded: tuple[str, ...] = ()


def policy_of(store: Store) -> list[RootPolicy]:
    return [RootPolicy(r["base_path"], r["privacy"], bool(r["suppressed"]), tuple(exclusions(store, r["id"])))
            for r in store.roots()]


def apply_policy(store: Store, policies: Sequence[RootPolicy]) -> None:
    """Make this catalog follow `policies`, purging whatever they no longer allow."""
    for p in policies:
        row = store.conn.execute("SELECT id FROM roots WHERE base_path=?", (p.base_path,)).fetchone()
        if row is None:
            continue
        root_id = row["id"]
        set_privacy(store, root_id, p.privacy)
        for rel in exclusions(store, root_id):
            if rel not in p.excluded:
                remove_exclusion(store, root_id, rel)
        for rel in p.excluded:
            add_exclusion(store, root_id, rel)
        if p.suppressed:
            forget_root(store, root_id)
        else:
            allow_again(store, root_id)


def restore_backup(backup: Path, target: Path, policies: Sequence[RootPolicy]) -> None:
    """Replace the catalog at `target` with a backup, after the backup has been made to follow `policies`. The old catalog
    must not be open. Nothing from the backup that today's policy forbids ever appears at `target`."""
    staged = target.with_name(target.name + ".restoring")
    shutil.copyfile(backup, staged)
    try:
        restored = Store.open(staged)
        try:
            apply_policy(restored, policies)
        finally:
            restored.close()
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)

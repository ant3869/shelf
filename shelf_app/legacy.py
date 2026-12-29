"""C1: bring the earlier Shelf's catalog (`ShelfVisual\\library.sqlite3`) into this one without touching it.

The old database is opened read-only and copied (SQLite's online backup, so a half-written page is never read) into a staging
file; only the copy is read. Importing is repeatable: each legacy card is keyed by the legacy database and its card id, so a
second run adds nothing, never overwrites a choice made since, and tries again to place cards and links that were waiting.
The whole run is one transaction: if it is interrupted, the catalog is exactly as it was.

Mapping (plan section 8): the owner's own fields (`custom`, `memo`, `chosen`, `saved`) go onto the card for the same file when
the catalog already has one, filling only what the owner has not already written; otherwise onto a card in the "Earlier Shelf"
folder that stays in the library, marked missing, until the folder is added and the import is run again. `section` becomes a
collection and `links` become confirmed links where both ends are known; the rest are kept for repair. A row that cannot be
read is quarantined with its reason and the rest are imported.
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from collections.abc import Callable

from PIL import Image

from .model import Claim, Cover, Evidence
from .policy import DEFAULT_LIMITS, PILLOW_FORMATS
from .store import LINKED, Store, _now

READER = "legacy/1"
HOLDER_NAME = "Earlier Shelf"
HOLDER_PREFIX = "legacy:"
ORIGIN = "the earlier Shelf"
KINDS = {"project": "project", "image": "image", "archive": "archive", "python": "python", "powershell": "powershell",
         "photoshop": "psd", "psd": "psd"}
Progress = Callable[[int, int], None]


class LegacyError(Exception):
    """The file is not an earlier Shelf catalog, or cannot be read at all."""


@dataclass(frozen=True)
class LegacyCard:
    id: str
    path: str
    kind: str
    label: str
    summary: str
    art: bytes | None
    amount: int
    custom: str
    memo: str
    section: str
    chosen: bytes | None
    saved: bool
    links: tuple[str, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImportReport:
    key: str
    placed: int
    held: int
    unchanged: int
    quarantined: tuple[tuple[str, str, str], ...]  # (legacy id, path, reason)
    links_made: int
    links_waiting: int

    @property
    def total(self) -> int:
        return self.placed + self.held + self.unchanged + len(self.quarantined)

    def text(self) -> str:
        lines = [f"Read {self.total} cards from the earlier Shelf.",
                 f"  {self.placed} added to cards for files already in the catalog",
                 f"  {self.held} kept in \"{HOLDER_NAME}\" until their folder is added (run the import again after adding it)",
                 f"  {self.unchanged} already imported, left as they are",
                 f"  {len(self.quarantined)} could not be imported",
                 f"Links: {self.links_made} made, {self.links_waiting} waiting for their other end."]
        lines += [f"  skipped {path or legacy_id}: {reason}" for legacy_id, path, reason in self.quarantined]
        return "\n".join(lines)


def default_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "ShelfVisual" / "library.sqlite3"


def import_key(db_path: Path) -> str:
    return "legacy-" + sha256(os.path.normcase(str(db_path.resolve())).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ reading the old database

def _stage(db_path: Path, staging: Path) -> sqlite3.Connection:
    """Copy the old database read-only into `staging` and open the copy."""
    try:
        source = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise LegacyError(f"cannot open {db_path.name}: {exc}") from exc
    try:
        copy = sqlite3.connect(staging)
        source.backup(copy)
    except sqlite3.Error as exc:
        raise LegacyError(f"cannot read {db_path.name}: {exc}") from exc
    finally:
        source.close()
    copy.row_factory = sqlite3.Row
    if not copy.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cards'").fetchone():
        copy.close()
        raise LegacyError(f"{db_path.name} has no cards table; it is not an earlier Shelf catalog")
    return copy


def _field(raw: sqlite3.Row, name: str, kind: type, required: bool = False) -> object:
    value = raw[name] if name in raw.keys() else None
    if value is None:
        if required:
            raise ValueError(f"{name} is missing")
        return kind()
    if not isinstance(value, kind):
        raise ValueError(f"{name} is not {kind.__name__}")
    return value


def _json_list(raw: sqlite3.Row, name: str) -> list:
    text = _field(raw, name, str)
    try:
        value = json.loads(text or "[]")
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} is not valid JSON") from exc
    if not isinstance(value, list):
        raise ValueError(f"{name} is not a list")
    return value


def _picture(raw: sqlite3.Row, name: str) -> bytes | None:
    data = _field(raw, name, bytes)
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data), formats=PILLOW_FORMATS) as im:
            width, height = im.size
            im.verify()
    except Exception as exc:  # noqa: BLE001 - any decoder failure means the bytes are not a usable picture
        raise ValueError(f"{name} is not a readable picture") from exc
    if width * height > DEFAULT_LIMITS.image_pixels:
        raise ValueError(f"{name} is too large a picture")
    return data


def _clean(raw: sqlite3.Row) -> LegacyCard:
    """Check one old row field by field; raise ValueError with a plain reason if anything is wrong."""
    legacy_id, path = str(_field(raw, "id", str, True)), str(_field(raw, "path", str, True))
    if not legacy_id.strip() or not path.strip():
        raise ValueError("id or path is empty")
    links = _json_list(raw, "links")
    if not all(isinstance(p, str) and p.strip() for p in links):
        raise ValueError("links holds something that is not a path")
    _json_list(raw, "names")
    _json_list(raw, "counts")
    saved = _field(raw, "saved", int)
    if saved not in (0, 1):
        raise ValueError("saved is not 0 or 1")
    amount = _field(raw, "amount", int)
    warnings: tuple[str, ...] = ()
    try:
        art = _picture(raw, "art")
    except ValueError:
        art, warnings = None, ("The earlier Shelf's picture could not be read, so none is shown.",)
    return LegacyCard(legacy_id, path, str(_field(raw, "kind", str)).strip(), str(_field(raw, "label", str)),
                      str(_field(raw, "summary", str)), art, amount, str(_field(raw, "custom", str)).strip(),
                      str(_field(raw, "memo", str)), " ".join(str(_field(raw, "section", str)).split()),
                      _picture(raw, "chosen"), bool(saved), tuple(links), warnings)


# ------------------------------------------------------------------ writing to this catalog

def _holder(conn: sqlite3.Connection, key: str) -> str:
    """The folder for cards whose files are not in an approved folder. It is never scanned: it is suppressed, and not a path."""
    root_id = HOLDER_PREFIX + key
    if not conn.execute("SELECT 1 FROM roots WHERE id=?", (root_id,)).fetchone():
        conn.execute("INSERT INTO roots (id, name, base_path, suppressed) VALUES (?,?,?,1)", (root_id, HOLDER_NAME, root_id))
    return root_id


def _real_card(conn: sqlite3.Connection, path: str) -> sqlite3.Row | None:
    """The active card for this path if it lies inside an approved folder the catalog already has: (id, privacy)."""
    for root in conn.execute("SELECT id, base_path, privacy FROM roots WHERE base_path NOT LIKE ?", (HOLDER_PREFIX + "%",)):
        try:
            rel = Path(path).relative_to(root["base_path"]).as_posix()
        except ValueError:
            continue
        hit = conn.execute("SELECT c.id FROM cards c JOIN files f ON f.id=c.primary_file "
                           "WHERE f.root_id=? AND f.rel_path=? AND c.state='active'", (root["id"], rel)).fetchone()
        if hit:
            return conn.execute("SELECT ? AS id, ? AS privacy", (hit["id"], root["privacy"])).fetchone()
    return None


def _fill_owner(conn: sqlite3.Connection, card_id: str, name: str, note: str, cover: bytes | None, saved: bool,
                allow_cover: bool) -> None:
    """Put the owner's fields on a card, only where the card has none of its own. An owner's words are never replaced."""
    conn.execute("UPDATE annotations SET display_name=COALESCE(display_name, ?), note=COALESCE(note, ?), "
                 "cover=COALESCE(cover, ?), saved=MAX(saved, ?), edit_version=edit_version+1 WHERE card_id=?",
                 (name or None, note or None, cover if allow_cover else None, int(saved), card_id))


def _join_collection(conn: sqlite3.Connection, name: str, card_id: str) -> None:
    row = conn.execute("SELECT id FROM collections WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if row:
        collection_id = row["id"]
    else:
        collection_id = f"{HOLDER_PREFIX}collection:{sha256(name.casefold().encode('utf-8')).hexdigest()[:16]}"
        position = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM collections").fetchone()[0]
        conn.execute("INSERT INTO collections (id, name, position) VALUES (?,?,?)", (collection_id, name, position))
    position = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM collection_cards WHERE collection_id=?",
                            (collection_id,)).fetchone()[0]
    conn.execute("INSERT OR IGNORE INTO collection_cards VALUES (?,?,?)", (collection_id, card_id, position))


def _evidence(card: LegacyCard) -> Evidence:
    claims = tuple(c for c in (Claim("title", card.label, f"{ORIGIN}'s title") if card.label else None,
                               Claim("purpose", card.summary, f"{ORIGIN}'s summary") if card.summary else None) if c)
    cover = Cover(card.art, f"the picture {ORIGIN} made", "Approximate") if card.art else None
    return Evidence(READER, "ok", claims, cover, {"files": card.amount, "from": ORIGIN}, card.warnings)


def _hold(store: Store, key: str, card: LegacyCard) -> str:
    """Make (or find) the card in "Earlier Shelf" for a file the catalog does not know yet."""
    root_id = _holder(store.conn, key)
    kind = KINDS.get(card.kind.casefold(), "file")
    file_id, revision = store.observe(root_id, card.path, kind, 0, 0)
    store.conn.execute("UPDATE files SET status='missing' WHERE id=?", (file_id,))
    card_id = store.ensure_card(root_id, file_id, kind)
    store.publish(card_id, revision, _evidence(card))
    return card_id


def _move_ties(conn: sqlite3.Connection, old: str, new: str) -> None:
    """Everything the owner attached to a held card follows it to the real card."""
    conn.execute("UPDATE OR IGNORE collection_cards SET card_id=? WHERE card_id=?", (new, old))
    conn.execute("UPDATE OR IGNORE relations SET subject=? WHERE subject=?", (new, old))
    conn.execute("UPDATE OR IGNORE relations SET other=? WHERE other=?", (new, old))
    conn.execute("DELETE FROM relations WHERE subject=other OR subject=? OR other=?", (old, old))


def _adopt(conn: sqlite3.Connection, key: str, legacy_id: str, held: str, target: sqlite3.Row) -> None:
    """A held card's file is now in the catalog: move the owner's fields over, and retire the stand-in."""
    ann = conn.execute("SELECT display_name, note, cover, saved FROM annotations WHERE card_id=?", (held,)).fetchone()
    _fill_owner(conn, target["id"], ann["display_name"] or "", ann["note"] or "", ann["cover"], bool(ann["saved"]),
                target["privacy"] == "full")
    _move_ties(conn, held, target["id"])
    conn.execute("UPDATE cards SET state='absorbed' WHERE id=?", (held,))
    conn.execute("UPDATE legacy_imports SET card_id=?, state='placed' WHERE import_key=? AND legacy_id=?",
                 (target["id"], key, legacy_id))


def _place(store: Store, key: str, card: LegacyCard) -> str:
    """Import one legacy card. Returns "placed", "held" or "unchanged"."""
    conn = store.conn
    seen = conn.execute("SELECT card_id, state FROM legacy_imports WHERE import_key=? AND legacy_id=?", (key, card.id)).fetchone()
    target = _real_card(conn, card.path)
    if seen:  # imported before: never reapply, so edits made since stay; only move a waiting card once its file is known
        if seen["state"] == "held" and target:
            _adopt(conn, key, card.id, seen["card_id"], target)
            return "placed"
        return "unchanged"
    if target:
        card_id, state = target["id"], "placed"
        _fill_owner(conn, card_id, card.custom, card.memo, card.chosen, card.saved, target["privacy"] == "full")
    else:
        card_id, state = _hold(store, key, card), "held"
        _fill_owner(conn, card_id, card.custom, card.memo, card.chosen, card.saved, True)
    conn.execute("INSERT INTO legacy_imports VALUES (?,?,?,?,?)", (key, card.id, card_id, card.path, state))
    if card.section:
        _join_collection(conn, card.section, card_id)
    conn.executemany("INSERT OR IGNORE INTO legacy_links VALUES (?,?,?)", [(key, card_id, link) for link in card.links])
    return state


def _resolve_links(conn: sqlite3.Connection, key: str) -> tuple[int, int]:
    """Turn waiting links into confirmed links where the other file now has a card. Returns (made, still waiting)."""
    made = 0
    for row in conn.execute("SELECT card_id, path FROM legacy_links WHERE import_key=?", (key,)).fetchall():
        real = _real_card(conn, row["path"])
        held = conn.execute("SELECT card_id AS id FROM legacy_imports WHERE import_key=? AND path=? COLLATE NOCASE LIMIT 1",
                            (key, row["path"])).fetchone()
        other = real or held
        if other is None or other["id"] == row["card_id"]:
            continue
        first, second = sorted((row["card_id"], other["id"]))
        conn.execute("INSERT INTO relations (subject, other, kind, evidence, state, decided_at) VALUES (?,?,?,?, 'confirmed', ?) "
                     "ON CONFLICT(subject, other, kind) DO NOTHING", (first, second, LINKED, f"Linked in {ORIGIN}", _now()))
        conn.execute("DELETE FROM legacy_links WHERE import_key=? AND card_id=? AND path=?", (key, row["card_id"], row["path"]))
        made += 1
    waiting = conn.execute("SELECT COUNT(*) FROM legacy_links WHERE import_key=?", (key,)).fetchone()[0]
    return made, waiting


def _describe(raw: sqlite3.Row, position: int) -> tuple[str, str]:
    keys = raw.keys()
    who = raw["id"] if "id" in keys and isinstance(raw["id"], str) else f"row {position + 1}"
    where = raw["path"] if "path" in keys and isinstance(raw["path"], str) else ""
    return who, where


def import_legacy(store: Store, db_path: Path, progress: Progress | None = None) -> ImportReport:
    """Import (or re-import) an earlier Shelf catalog. All or nothing: an exception leaves the catalog untouched."""
    key = import_key(db_path)
    counts = {"placed": 0, "held": 0, "unchanged": 0}
    quarantined: list[tuple[str, str, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        staged = _stage(db_path, Path(tmp) / "staging.sqlite3")
        try:
            raw_rows = staged.execute("SELECT * FROM cards ORDER BY rowid").fetchall()
        finally:
            staged.close()
    with store.tx() as conn:
        conn.execute("DELETE FROM legacy_quarantine WHERE import_key=?", (key,))
        for position, raw in enumerate(raw_rows):
            if progress:
                progress(position, len(raw_rows))
            try:
                card = _clean(raw)
            except ValueError as exc:
                who, where = _describe(raw, position)
                quarantined.append((who, where, str(exc)))
                conn.execute("INSERT OR REPLACE INTO legacy_quarantine VALUES (?,?,?,?)", (key, who, where, str(exc)))
                continue
            counts[_place(store, key, card)] += 1
        made, waiting = _resolve_links(conn, key)
    return ImportReport(key, counts["placed"], counts["held"], counts["unchanged"], tuple(quarantined), made, waiting)

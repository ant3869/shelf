"""The catalog: one SQLite file, one writer, short transactions. Owner choices are never overwritten by scans."""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, UTC
from importlib import resources
from pathlib import Path
from typing import Any, NamedTuple
from collections.abc import Iterator

from .model import Cover, Evidence, Outcome
from .policy import MISSING_CONFIRM_SECONDS, POLICY_VERSION

SCHEMA_VERSION = 7
EDITABLE = frozenset({"display_name", "note", "next_action", "purpose", "cover", "saved", "work_state", "separate"})
RELATION_STATES = frozenset({"pending", "confirmed", "rejected"})
LINKED = "linked"  # a relation the owner made by hand


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Annotation:
    display_name: str | None
    note: str | None
    next_action: str | None
    purpose: str | None
    saved: bool
    work_state: str | None
    edit_version: int
    has_cover: bool
    can_undo_cover: bool
    separate: bool = False  # show this group's or project's children on their own instead of the card


class Candidate(NamedTuple):
    id: str
    root_id: str
    rel_path: str
    kind: str


@dataclass(frozen=True)
class CardData:
    id: str
    root_id: str
    root_path: str
    kind: str
    rel_path: str
    status: str
    file_revision: int
    size: int
    mtime_ns: int
    parent_id: str | None
    seq: int
    children: int
    members: int
    annotation: Annotation
    evidence: Evidence | None
    evidence_current: bool
    has_evidence_cover: bool
    cover_source: str | None
    cover_label: str | None
    inbox: bool = False
    collections: frozenset[str] = frozenset()
    parent_separate: bool = False
    hidden: bool = False
    split: bool = False  # the owner pulled this item out of its group
    restricted: bool = False  # its folder is metadata-only: no readings or pictures are kept or shown


class Store:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @classmethod
    def open(cls, path: Path) -> Store:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, isolation_level=None, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")  # rollback journal until WAL is validated on a patched SQLite
        store = cls(conn)
        store._migrate()
        return store

    def _migrate(self) -> None:
        has_schema = self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='schema_info'").fetchone()
        version = self.conn.execute("SELECT version FROM schema_info").fetchone()[0] if has_schema else 0
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"Catalog schema {version} is newer than this build (expects {SCHEMA_VERSION}).")
        for step in range(version + 1, SCHEMA_VERSION + 1):  # each step is one transaction and bumps schema_info itself
            script = resources.files("shelf_app").joinpath(f"migrations/{step:03d}.sql").read_text(encoding="utf-8")
            with self.tx():
                for statement in script.split(";\n"):
                    if statement.strip():
                        self.conn.execute(statement)

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        try:
            self.conn.execute("COMMIT")
        except BaseException:  # e.g. "database is locked": never leave the transaction open
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ roots and files

    def add_root(self, path: Path) -> str:
        base = str(path.resolve())
        row = self.conn.execute("SELECT id FROM roots WHERE base_path=?", (base,)).fetchone()
        if row:
            return row["id"]
        root_id = str(uuid.uuid4())
        with self.tx():
            self.conn.execute("INSERT INTO roots (id, name, base_path) VALUES (?,?,?)",
                              (root_id, path.resolve().name or base, base))
        return root_id

    def card_id_for(self, root_id: str, rel: str) -> str | None:
        row = self.conn.execute("SELECT c.id FROM cards c JOIN files f ON f.id=c.primary_file "
                                "WHERE f.root_id=? AND f.rel_path=?", (root_id, rel)).fetchone()
        return row["id"] if row else None

    def roots(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM roots ORDER BY name").fetchall()

    def known(self, root_id: str) -> dict[str, tuple[int, int, bool]]:
        """rel_path -> (size, mtime_ns, evidence_is_current): what the scanner may skip re-reading."""
        rows = self.conn.execute(
            "SELECT f.rel_path, f.size, f.mtime_ns, (e.revision = f.revision AND e.outcome NOT IN ('unreadable','timeout')) AS current "
            "FROM files f LEFT JOIN cards c ON c.primary_file=f.id LEFT JOIN evidence e ON e.card_id=c.id "
            "WHERE f.root_id=? AND f.status='present'", (root_id,)).fetchall()
        return {r["rel_path"]: (r["size"], r["mtime_ns"], bool(r["current"])) for r in rows}

    def root_base(self, root_id: str) -> Path:
        return Path(self.conn.execute("SELECT base_path FROM roots WHERE id=?", (root_id,)).fetchone()["base_path"])

    def file_at(self, root_id: str, rel: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT id, file_key, size, mtime_ns FROM files WHERE root_id=? AND rel_path=?",
                                 (root_id, rel)).fetchone()

    def files_with_key(self, root_id: str, key: str) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT id, rel_path, size, mtime_ns FROM files WHERE root_id=? AND file_key=? "
                                 "AND status IN ('present','missing') ORDER BY rel_path", (root_id, key)).fetchall()

    def move_file(self, file_id: str, rel: str) -> None:
        """The same file under a new path: its card, notes and cover come with it."""
        self.conn.execute("UPDATE files SET rel_path=? WHERE id=?", (rel, file_id))

    def detach_file(self, file_id: str) -> None:
        """A different file took this path. Hide the old card and free the path; the owner's notes stay in the catalog."""
        self.conn.execute("UPDATE cards SET state='detached' WHERE primary_file=?", (file_id,))
        self.conn.execute("UPDATE files SET rel_path=rel_path || '#replaced-' || id, status='replaced' WHERE id=?", (file_id,))

    def observe(self, root_id: str, rel: str, kind: str, size: int, mtime_ns: int,
                key: str | None = None) -> tuple[str, int]:
        """Record a sighting. Returns (file_id, revision); the revision rises only when size or time changed."""
        now = _now()
        row = self.conn.execute("SELECT id, revision, size, mtime_ns FROM files WHERE root_id=? AND rel_path=?",
                                (root_id, rel)).fetchone()
        if row is None:
            file_id = str(uuid.uuid4())
            self.conn.execute("INSERT INTO files (id, root_id, rel_path, kind, size, mtime_ns, last_seen, file_key) "
                              "VALUES (?,?,?,?,?,?,?,?)", (file_id, root_id, rel, kind, size, mtime_ns, now, key))
            self.conn.execute("INSERT INTO revisions VALUES (?,?,?,?,?)", (file_id, 1, now, size, mtime_ns))
            return file_id, 1
        revision = row["revision"]
        if (row["size"], row["mtime_ns"]) != (size, mtime_ns):
            revision += 1
            self.conn.execute("INSERT INTO revisions VALUES (?,?,?,?,?)", (row["id"], revision, now, size, mtime_ns))
        self.conn.execute("UPDATE files SET kind=?, status='present', gone_since=NULL, revision=?, size=?, mtime_ns=?, "
                          "last_seen=?, file_key=COALESCE(?, file_key) WHERE id=?",
                          (kind, revision, size, mtime_ns, now, key, row["id"]))
        return row["id"], revision

    def ensure_card(self, root_id: str, file_id: str, kind: str, parent_id: str | None = None) -> str:
        """Create the card for a file once. Re-running never touches its annotations."""
        row = self.conn.execute("SELECT id, split_from FROM cards WHERE primary_file=?", (file_id,)).fetchone()
        if row:
            if row["split_from"]:  # the owner pulled this out of its group: it stays out, and still remembers where from
                self.conn.execute("UPDATE cards SET kind=?, parent_id=NULL, split_from=?, state='active' WHERE id=?",
                                  (kind, parent_id, row["id"]))
            else:
                self.conn.execute("UPDATE cards SET kind=?, parent_id=?, state='active' WHERE id=?", (kind, parent_id, row["id"]))
            return row["id"]
        card_id = str(uuid.uuid4())
        seq = self.conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM cards").fetchone()[0]
        # Only work that appears after the root's first complete walk is news; the first import goes straight to the library.
        # A child inside a group or project is hidden behind its parent, so it is not announced on its own.
        arrived = self.conn.execute("SELECT boundary IS NOT NULL FROM roots WHERE id=?", (root_id,)).fetchone()[0]
        self.conn.execute("INSERT INTO cards (id, root_id, primary_file, kind, parent_id, seq, inbox) VALUES (?,?,?,?,?,?,?)",
                          (card_id, root_id, file_id, kind, parent_id, seq, int(bool(arrived) and parent_id is None)))
        self.conn.execute("INSERT INTO annotations (card_id) VALUES (?)", (card_id,))
        return card_id

    def set_members(self, card_id: str, members: list[tuple[str, str]]) -> None:
        """Replace a card's members with [(file_id, role)] in order. The whole list is kept, not a prefix."""
        self.conn.execute("DELETE FROM members WHERE card_id=?", (card_id,))
        self.conn.executemany("INSERT INTO members VALUES (?,?,?,?)",
                              [(card_id, fid, role, pos) for pos, (fid, role) in enumerate(members)])
        # A file now shown inside this card no longer needs a card of its own (it returns if it stands alone again).
        self.conn.executemany("UPDATE cards SET state='absorbed' WHERE primary_file=? AND id!=? AND parent_id IS NULL",
                              [(fid, card_id) for fid, _ in members])

    def publish(self, card_id: str, file_revision: int, evidence: Evidence) -> Outcome:
        """Store evidence only if it was read from the file's current revision."""
        row = self.conn.execute("SELECT f.revision, r.privacy, c.state FROM cards c JOIN files f ON f.id=c.primary_file "
                                "JOIN roots r ON r.id=c.root_id WHERE c.id=?", (card_id,)).fetchone()
        if row is None:
            return Outcome(False, "unknown card")
        if row["privacy"] != "full" or row["state"] == "excluded":
            return Outcome(False, "restricted")  # a reader that finished after the policy tightened must not store anything
        if row["revision"] != file_revision:
            return Outcome(False, "stale revision")
        cover = evidence.cover
        self.conn.execute(
            "INSERT OR REPLACE INTO evidence (card_id, revision, reader, outcome, policy_version, json, cover, cover_source, cover_label) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (card_id, file_revision, evidence.reader, evidence.outcome, POLICY_VERSION, evidence.to_json(),
             cover.png if cover else None, cover.source if cover else None, cover.label if cover else None))
        return Outcome(True)

    def finish_scan(self, root_id: str, seen: set[str], complete: bool, scope: str | None = None,
                    now: datetime | None = None, walked: bool | None = None) -> int:
        """After a complete walk of the whole root (or of one folder or file, `scope`, inside it) files not seen are noted
        as gone. They become 'missing' (never deleted) only when a later complete walk, at least MISSING_CONFIRM_SECONDS
        after the first, also misses them: one odd listing must not hide a card. A partial walk changes nothing.
        `walked` is true when the walk ran to the end even if some folder could not be read (default: same as `complete`);
        the first such walk of the whole root sets the Inbox boundary, so a folder that always errors cannot block the Inbox.
        Returns how many files were marked missing now."""
        if (complete if walked is None else walked) and scope is None:
            with self.tx():
                self.conn.execute("UPDATE roots SET boundary=COALESCE(boundary, ?) WHERE id=?", (_now(), root_id))
        if not complete:
            return 0
        now = now or datetime.now(UTC)
        sql, args = "SELECT id, gone_since FROM files WHERE root_id=? AND status='present'", [root_id]
        if scope:
            sql += " AND (rel_path=? OR substr(rel_path, 1, ?)=?)"
            args += [scope, len(scope) + 1, scope + "/"]
        gone = [r for r in self.conn.execute(sql, args).fetchall() if r["id"] not in seen]
        confirmed = [r["id"] for r in gone if r["gone_since"] and
                     (now - datetime.fromisoformat(r["gone_since"])).total_seconds() >= MISSING_CONFIRM_SECONDS]
        first = [r["id"] for r in gone if not r["gone_since"]]
        with self.tx():
            self.conn.executemany("UPDATE files SET gone_since=? WHERE id=?",
                                  [(now.isoformat(timespec="seconds"), g) for g in first])
            self.conn.executemany("UPDATE files SET status='missing' WHERE id=?", [(g,) for g in confirmed])
            if scope is None:
                self.conn.execute("UPDATE roots SET last_scan=? WHERE id=?", (_now(), root_id))
        return len(confirmed)

    def pending_gone(self, root_id: str) -> int:
        """Files one complete walk has missed that a second walk must confirm."""
        return self.conn.execute("SELECT COUNT(*) FROM files WHERE root_id=? AND status='present' AND gone_since IS NOT NULL",
                                 (root_id,)).fetchone()[0]

    def set_watch(self, root_id: str, watch: bool) -> None:
        with self.tx():
            self.conn.execute("UPDATE roots SET watch=? WHERE id=?", (int(watch), root_id))

    def setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.tx():
            self.conn.execute("INSERT INTO settings (key, value) VALUES (?,?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ------------------------------------------------------------------ reading

    _SELECT = (
        "SELECT c.id, c.root_id, r.base_path, c.kind, f.rel_path, f.status, f.revision AS file_revision, f.size, f.mtime_ns, "
        "c.parent_id, c.seq, "
        "(SELECT COUNT(*) FROM cards k WHERE k.parent_id=c.id AND k.state='active') AS children, "
        "(SELECT COUNT(*) FROM members m WHERE m.card_id=c.id) AS members, "
        "a.display_name, a.note, a.next_action, a.purpose, a.saved, a.work_state, a.edit_version, a.separate, "
        "a.cover IS NOT NULL AS has_cover, a.previous_cover IS NOT NULL AS can_undo, c.inbox, c.hidden, "
        "c.split_from IS NOT NULL AS split, r.privacy != 'full' AS restricted, "
        "(SELECT COALESCE(p.separate, 0) FROM annotations p WHERE p.card_id=c.parent_id) AS parent_separate, "
        "(SELECT GROUP_CONCAT(cc.collection_id) FROM collection_cards cc WHERE cc.card_id=c.id) AS collections, "
        "e.revision AS ev_revision, e.reader, e.outcome, e.json, e.cover IS NOT NULL AS has_ev_cover, e.cover_source, e.cover_label "
        "FROM cards c JOIN files f ON f.id=c.primary_file JOIN roots r ON r.id=c.root_id "
        "JOIN annotations a ON a.card_id=c.id LEFT JOIN evidence e ON e.card_id=c.id WHERE c.state='active'"
    )

    @staticmethod
    def _card(row: sqlite3.Row) -> CardData:
        ann = Annotation(row["display_name"], row["note"], row["next_action"], row["purpose"], bool(row["saved"]),
                         row["work_state"], row["edit_version"], bool(row["has_cover"]), bool(row["can_undo"]),
                         bool(row["separate"]))
        evidence = Evidence.from_json(row["reader"], row["outcome"], row["json"]) if row["reader"] else None
        return CardData(row["id"], row["root_id"], row["base_path"], row["kind"], row["rel_path"], row["status"],
                        row["file_revision"], row["size"], row["mtime_ns"], row["parent_id"], row["seq"],
                        row["children"], row["members"], ann, evidence,
                        row["ev_revision"] == row["file_revision"], bool(row["has_ev_cover"]),
                        row["cover_source"], row["cover_label"], bool(row["inbox"]),
                        frozenset((row["collections"] or "").split(",")) - {""}, bool(row["parent_separate"]),
                        bool(row["hidden"]), bool(row["split"]), bool(row["restricted"]))

    def cards(self) -> list[CardData]:
        return [self._card(r) for r in self.conn.execute(self._SELECT + " ORDER BY c.seq")]

    def card(self, card_id: str) -> CardData | None:
        row = self.conn.execute(self._SELECT + " AND c.id=?", (card_id,)).fetchone()
        return self._card(row) if row else None

    def owner_cover(self, card_id: str) -> bytes | None:
        row = self.conn.execute("SELECT cover FROM annotations WHERE card_id=?", (card_id,)).fetchone()
        return row["cover"] if row else None

    def evidence_cover(self, card_id: str) -> Cover | None:
        row = self.conn.execute("SELECT cover, cover_source, cover_label FROM evidence WHERE card_id=?", (card_id,)).fetchone()
        return Cover(row["cover"], row["cover_source"] or "", row["cover_label"]) if row and row["cover"] else None

    def member_count(self, card_id: str) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM members WHERE card_id=?", (card_id,)).fetchone()[0]

    def members_page(self, card_id: str, offset: int, limit: int) -> list[tuple[str, str, int]]:
        rows = self.conn.execute(
            "SELECT f.rel_path, m.role, f.size FROM members m JOIN files f ON f.id=m.file_id "
            "WHERE m.card_id=? ORDER BY m.position LIMIT ? OFFSET ?", (card_id, limit, offset)).fetchall()
        return [(r["rel_path"], r["role"], r["size"]) for r in rows]

    def children(self, card_id: str) -> list[str]:
        return [r["id"] for r in self.conn.execute("SELECT id FROM cards WHERE parent_id=? ORDER BY seq", (card_id,))]

    # ------------------------------------------------------------------ owner edits

    def edit(self, card_id: str, expected_edit_version: int, patch: dict[str, Any]) -> Outcome:
        """Apply owner changes. None resets a field to automatic; '' is an intentional blank. Stale edits are refused."""
        unknown = set(patch) - EDITABLE
        if unknown:
            return Outcome(False, f"cannot edit: {', '.join(sorted(unknown))}")
        with self.tx():
            row = self.conn.execute("SELECT a.edit_version, a.cover, r.privacy FROM annotations a JOIN cards c ON c.id=a.card_id "
                                    "JOIN roots r ON r.id=c.root_id WHERE a.card_id=?", (card_id,)).fetchone()
            if row is None:
                return Outcome(False, "unknown card")
            if "cover" in patch and patch["cover"] is not None and row["privacy"] != "full":
                return Outcome(False, "this folder is metadata only, so it keeps no pictures")
            if row["edit_version"] != expected_edit_version:
                return Outcome(False, "stale edit")
            sets, args = [], []
            for key, value in patch.items():
                if key in ("saved", "separate"):
                    value = int(bool(value))
                sets.append(f"{key}=?")
                args.append(value)
                if key == "cover":
                    sets.append("previous_cover=?")
                    args.append(row["cover"] if row["cover"] is not None else b"")  # b"" = "was automatic"
            self.conn.execute(f"UPDATE annotations SET {', '.join(sets)}, edit_version=edit_version+1 WHERE card_id=?",
                              (*args, card_id))
        return Outcome(True)

    def undo_cover(self, card_id: str, expected_edit_version: int) -> Outcome:
        with self.tx():
            row = self.conn.execute("SELECT edit_version, cover, previous_cover FROM annotations WHERE card_id=?",
                                    (card_id,)).fetchone()
            if row is None or row["edit_version"] != expected_edit_version:
                return Outcome(False, "stale edit")
            if row["previous_cover"] is None:
                return Outcome(False, "nothing to undo")
            self.conn.execute("UPDATE annotations SET cover=NULLIF(previous_cover, x''), previous_cover=COALESCE(cover, x''), "
                              "edit_version=edit_version+1 WHERE card_id=?", (card_id,))
        return Outcome(True)

    # ------------------------------------------------------------------ inbox, collections and relations
    # Collections are views: a card can be in any number of them, and nothing here touches a file or another collection.

    def mark_seen(self, card_ids: list[str]) -> None:
        """Clear the Inbox badge. The card stays in the library and in any collection."""
        with self.tx():
            self.conn.executemany("UPDATE cards SET inbox=0 WHERE id=?", [(c,) for c in card_ids])

    def create_collection(self, name: str) -> Outcome:
        """Make a collection. Names are unique ignoring case; the new id is returned in `reason` on success."""
        name = " ".join(name.split())
        if not name:
            return Outcome(False, "a collection needs a name")
        with self.tx():
            if self.conn.execute("SELECT 1 FROM collections WHERE name=?", (name,)).fetchone():
                return Outcome(False, "a collection with that name exists")
            cid = str(uuid.uuid4())
            position = self.conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM collections").fetchone()[0]
            self.conn.execute("INSERT INTO collections (id, name, position) VALUES (?,?,?)", (cid, name, position))
        return Outcome(True, cid)

    def collections(self) -> list[tuple[str, str, int]]:
        """[(id, name, card count)], pinned first, then in the order they were made."""
        rows = self.conn.execute(
            "SELECT c.id, c.name, (SELECT COUNT(*) FROM collection_cards x JOIN cards k ON k.id=x.card_id AND k.state='active' "
            "WHERE x.collection_id=c.id) AS n "
            "FROM collections c ORDER BY c.pinned DESC, c.position, c.id").fetchall()
        return [(r["id"], r["name"], r["n"]) for r in rows]

    def delete_collection(self, collection_id: str) -> None:
        """Remove the collection only. Its cards and their annotations are untouched."""
        with self.tx():
            self.conn.execute("DELETE FROM collections WHERE id=?", (collection_id,))

    def set_membership(self, collection_id: str, card_id: str, member: bool) -> Outcome:
        with self.tx():
            if not self.conn.execute("SELECT 1 FROM collections WHERE id=?", (collection_id,)).fetchone():
                return Outcome(False, "unknown collection")
            if not self.conn.execute("SELECT 1 FROM cards WHERE id=?", (card_id,)).fetchone():
                return Outcome(False, "unknown card")
            if member:
                position = self.conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM collection_cards WHERE collection_id=?",
                                             (collection_id,)).fetchone()[0]
                self.conn.execute("INSERT OR IGNORE INTO collection_cards VALUES (?,?,?)", (collection_id, card_id, position))
            else:
                self.conn.execute("DELETE FROM collection_cards WHERE collection_id=? AND card_id=?", (collection_id, card_id))
        return Outcome(True)

    def relation_candidates(self) -> list[Candidate]:
        """The few columns needed to look for related cards, without loading evidence for every card."""
        rows = self.conn.execute("SELECT c.id, c.root_id, f.rel_path, c.kind FROM cards c JOIN files f ON f.id=c.primary_file "
                                 "WHERE c.state='active' AND c.kind IN ('psd', 'image')")
        return [Candidate(*r) for r in rows]

    def propose_relations(self, items: list[tuple[str, str, str, str]]) -> int:
        """Suggest relationships, (subject, other, kind, evidence) each, in one transaction. A decided pair is left alone
        unless the evidence changed: a rejected one is then offered again, and a confirmed one keeps its state.
        Returns how many pending suggestions were written."""
        written = 0
        with self.tx():
            for subject, other, kind, evidence in items:
                row = self.conn.execute("SELECT evidence, state FROM relations WHERE subject=? AND other=? AND kind=?",
                                        (subject, other, kind)).fetchone()
                if row is None:
                    self.conn.execute("INSERT INTO relations (subject, other, kind, evidence) VALUES (?,?,?,?)",
                                      (subject, other, kind, evidence))
                elif row["state"] == "rejected" and row["evidence"] != evidence:
                    self.conn.execute("UPDATE relations SET state='pending', evidence=?, decided_at=NULL "
                                      "WHERE subject=? AND other=? AND kind=?", (evidence, subject, other, kind))
                else:
                    continue
                written += 1
        return written

    def propose_relation(self, subject: str, other: str, kind: str, evidence: str) -> bool:
        return bool(self.propose_relations([(subject, other, kind, evidence)]))

    def decide_relation(self, subject: str, other: str, kind: str, state: str) -> Outcome:
        if state not in RELATION_STATES:
            return Outcome(False, "unknown state")
        with self.tx():
            changed = self.conn.execute("UPDATE relations SET state=?, decided_at=? WHERE subject=? AND other=? AND kind=?",
                                        (state, _now(), subject, other, kind)).rowcount
        return Outcome(bool(changed), "" if changed else "no such relation")

    def relations(self, card_id: str, state: str | None = None) -> list[sqlite3.Row]:
        """Relations that name this card on either side, optionally in one state. Both cards must still be on the shelf."""
        sql = ("SELECT r.subject, r.other, r.kind, r.evidence, r.state FROM relations r "
               "JOIN cards a ON a.id=r.subject AND a.state='active' JOIN cards b ON b.id=r.other AND b.state='active' "
               "WHERE (r.subject=? OR r.other=?)")
        args: list[Any] = [card_id, card_id]
        if state:
            sql, args = sql + " AND r.state=?", args + [state]
        return self.conn.execute(sql + " ORDER BY r.kind, r.subject, r.other", args).fetchall()

    # ------------------------------------------------------------------ hide, link, split and relink
    # Every one of these can be reversed with its opposite, and none touches a source file.
    # Unlinking is `decide_relation(..., "rejected")`: the decision is kept, so a scan does not offer the pair again.

    def set_hidden(self, card_id: str, hidden: bool) -> Outcome:
        """Take a card off the shelf without forgetting it. Its notes, collections and links stay."""
        with self.tx():
            changed = self.conn.execute("UPDATE cards SET hidden=? WHERE id=? AND state='active'", (int(hidden), card_id)).rowcount
        return Outcome(bool(changed), "" if changed else "unknown card")

    def link(self, a: str, b: str) -> Outcome:
        """Say two cards belong together. Linking a pair that was unlinked brings the link back."""
        if a == b:
            return Outcome(False, "a card cannot link to itself")
        first, second = sorted((a, b))
        with self.tx():
            found = self.conn.execute("SELECT COUNT(*) FROM cards WHERE id IN (?,?) AND state='active'", (a, b)).fetchone()[0]
            if found != 2:
                return Outcome(False, "unknown card")
            self.conn.execute(
                "INSERT INTO relations (subject, other, kind, evidence, state, decided_at) VALUES (?,?,?,?, 'confirmed', ?) "
                "ON CONFLICT(subject, other, kind) DO UPDATE SET state='confirmed', decided_at=excluded.decided_at",
                (first, second, LINKED, "You linked them", _now()))
        return Outcome(True)

    def split(self, card_id: str) -> Outcome:
        """Pull one item out of its group so it stands on its own. Scans keep it out until `unsplit`."""
        with self.tx():
            changed = self.conn.execute("UPDATE cards SET split_from=parent_id, parent_id=NULL WHERE id=? AND parent_id IS NOT NULL",
                                        (card_id,)).rowcount
        return Outcome(bool(changed), "" if changed else "not part of a group")

    def unsplit(self, card_id: str) -> Outcome:
        with self.tx():
            changed = self.conn.execute(
                "UPDATE cards SET parent_id=split_from, split_from=NULL WHERE id=? AND EXISTS "
                "(SELECT 1 FROM cards p WHERE p.id=cards.split_from AND p.state='active')", (card_id,)).rowcount
        return Outcome(bool(changed), "" if changed else "no group to return to")

    _OWNER_WORDS = ("a.display_name IS NOT NULL OR a.note IS NOT NULL OR a.next_action IS NOT NULL OR a.purpose IS NOT NULL "
                    "OR a.cover IS NOT NULL OR a.saved=1 OR a.work_state IS NOT NULL OR a.separate=1 "
                    "OR EXISTS (SELECT 1 FROM collection_cards x WHERE x.card_id=a.card_id)")

    def relink_candidates(self, card_id: str) -> list[tuple[str, str, str]]:
        """Cards that lost their file but kept the owner's words, in the same folder as this card first: [(id, label, old path)].
        The owner decides; matching bytes alone never move private notes."""
        me = self.conn.execute("SELECT c.root_id, f.rel_path FROM cards c JOIN files f ON f.id=c.primary_file "
                               "WHERE c.id=? AND c.state='active'", (card_id,)).fetchone()
        if me is None:
            return []
        rows = self.conn.execute(
            "SELECT c.id, f.rel_path, a.display_name, a.note FROM cards c JOIN files f ON f.id=c.primary_file "
            f"JOIN annotations a ON a.card_id=c.id WHERE c.state='detached' AND c.root_id=? AND ({self._OWNER_WORDS})",
            (me["root_id"],)).fetchall()

        def folder(rel: str) -> str:
            return rel.replace("\\", "/").rpartition("/")[0].casefold()

        found = []
        for r in rows:
            path = r["rel_path"].split("#replaced-")[0]
            label = r["display_name"] or (r["note"] or "").strip()[:40] or path.replace("\\", "/").rpartition("/")[2]
            found.append((folder(path) != folder(me["rel_path"]), path.casefold(), r["id"], label, path))
        return [(i, label, path) for _, _, i, label, path in sorted(found)]

    def relink(self, old_id: str, new_id: str) -> Outcome:
        """Give a replaced file's notes, cover and collections to the card now at its place. Only onto a card with
        no choices of its own, so nothing the owner wrote is overwritten; `unrelink` puts everything back."""
        with self.tx():
            old = self.conn.execute("SELECT 1 FROM cards WHERE id=? AND state='detached'", (old_id,)).fetchone()
            new = self.conn.execute("SELECT 1 FROM cards c JOIN annotations a ON a.card_id=c.id WHERE c.id=? AND c.state='active' "
                                    f"AND NOT ({self._OWNER_WORDS})", (new_id,)).fetchone()
            if old is None:
                return Outcome(False, "that card is not waiting for a file")
            if new is None:
                return Outcome(False, "the new card already has your own choices")
            self.conn.execute(
                "UPDATE annotations SET (display_name, note, next_action, purpose, cover, saved, work_state, separate) = "
                "(SELECT display_name, note, next_action, purpose, cover, saved, work_state, separate FROM annotations "
                "WHERE card_id=?), edit_version=edit_version+1 WHERE card_id=?", (old_id, new_id))
            self.conn.execute("INSERT OR IGNORE INTO collection_cards (collection_id, card_id, position) "
                              "SELECT collection_id, ?, position FROM collection_cards WHERE card_id=?", (new_id, old_id))
            self.conn.execute("INSERT INTO relinks (old_card, new_card, made_at) VALUES (?,?,?)", (old_id, new_id, _now()))
            self.conn.execute("UPDATE cards SET state='relinked' WHERE id=?", (old_id,))
        return Outcome(True)

    def unrelink(self, old_id: str, new_id: str, expected_edit_version: int) -> Outcome:
        """Undo `relink`, unless the new card has been edited since: that would lose the edit."""
        with self.tx():
            row = self.conn.execute("SELECT a.edit_version FROM relinks l JOIN annotations a ON a.card_id=l.new_card "
                                    "WHERE l.old_card=? AND l.new_card=?", (old_id, new_id)).fetchone()
            if row is None:
                return Outcome(False, "not relinked")
            if row["edit_version"] != expected_edit_version:
                return Outcome(False, "stale edit")
            self.conn.execute("UPDATE annotations SET display_name=NULL, note=NULL, next_action=NULL, purpose=NULL, cover=NULL, "
                              "previous_cover=NULL, saved=0, work_state=NULL, separate=0, edit_version=edit_version+1 "
                              "WHERE card_id=?", (new_id,))
            self.conn.execute("DELETE FROM collection_cards WHERE card_id=?", (new_id,))
            self.conn.execute("UPDATE cards SET state='detached' WHERE id=?", (old_id,))
            self.conn.execute("DELETE FROM relinks WHERE old_card=? AND new_card=?", (old_id, new_id))
        return Outcome(True)

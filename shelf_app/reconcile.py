"""Before a sighting is recorded, decide whether it is a move, a replacement or the same file (plan B2, R06)."""
from __future__ import annotations

from pathlib import Path

from .identity import still_there
from .store import Store


def reconcile(store: Store, root_id: str, root: Path, rel: str, key: str | None, size: int, mtime_ns: int) -> None:
    """Call inside the writer's transaction, before `observe`.

    - A different file now has this path: the old card is detached (hidden, notes kept) and the path starts fresh.
      Without file-change events a scan cannot prove an editor's save-and-replace, so an unproven replacement
      never inherits private notes.
    - A new path whose key matches a catalogued file that is no longer listed where it was: that file moved.
      A second path to a file that is still there (a hard link) is not a move.
    """
    if not key:
        return
    row = store.file_at(root_id, rel)
    if row is not None:
        stored = row["file_key"]
        if stored is None or stored == key:
            return
        if (row["size"], row["mtime_ns"]) == (size, mtime_ns):
            return  # same size and time under a new id: the filesystem's ids are not stable, so trust the path
        store.detach_file(row["id"])
    for candidate in store.files_with_key(root_id, key):
        # A plain rename or move keeps size and write time. A reused id on unrelated content does not, so it gets no notes.
        if (candidate["size"], candidate["mtime_ns"]) == (size, mtime_ns) and not still_there(root, candidate["rel_path"]):
            store.move_file(candidate["id"], rel)
            return

"""Which file is this? A volume and file id survive renames and moves on the same volume; a path does not."""
from __future__ import annotations

import os
from pathlib import Path


def file_key(path: str | Path) -> str | None:
    """Opaque "volume:file id" for a path, or None when the filesystem gives no usable id.

    DirEntry.stat() leaves these fields zero on Windows, so this asks the OS directly. Ids can be reused after a
    delete, so callers treat a key as strong evidence for a move, never as proof of the same content.
    """
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return f"{st.st_dev:x}:{st.st_ino:x}" if st.st_ino else None


def still_there(root: Path, rel: str) -> bool:
    """Is a file listed under exactly this spelling? A case-only rename therefore counts as gone."""
    parent, _, name = rel.rpartition("/")
    try:
        return name in os.listdir(root / parent)
    except OSError:
        return False

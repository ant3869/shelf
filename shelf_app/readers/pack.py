"""A folder of pictures becomes one contact sheet of distinct samples."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

from ..model import Claim, Cover, Evidence, ReaderError
from ..policy import Limits
from . import image, project, tiles

READER = "pack/1"
SAMPLES = 4
INSPECT_LIMIT = 12


def read(paths: list[Path], limits: Limits) -> Evidence:
    """Up to four distinct pictures, preferring real content over icons and logos, skipping exact duplicates."""
    sized = [(p, p.stat().st_size) for p in paths]
    ranked = sorted(sized, key=lambda ps: (bool(project.BAD_NAME.search(ps[0].stem)), -ps[1], ps[0].name.lower()))
    seen: set[str] = set()
    covers: list[bytes] = []
    for path, size in ranked[:INSPECT_LIMIT]:
        if len(covers) == SAMPLES:
            break
        if size > limits.image_bytes:
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        try:
            covers.append(image.load_cover(io.BytesIO(data), limits)[0])
        except ReaderError:
            continue
    claims = (Claim("fact", f"{len(paths)} pictures", "directory_listing"),)
    cover = Cover(tiles.contact_sheet(covers), f"{len(covers)} distinct pictures from this folder") if covers else None
    return Evidence(READER, "ok", claims, cover, {"kind": "Picture pack", "pictures": len(paths)})

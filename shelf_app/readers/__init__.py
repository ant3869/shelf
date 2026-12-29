"""Readers turn one permitted source into Evidence. They never touch the catalog."""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from ..model import Evidence
from ..policy import DEFAULT_LIMITS, Limits
from . import archive, image, psd, script

log = logging.getLogger(__name__)

OPAQUE_READER = "file-facts/1"


def _opaque(path: Path, limits: Limits) -> Evidence:
    """Installers and unknown downloads: size only. The file is not opened, so no purpose is claimed."""
    size = path.stat().st_size
    return Evidence(OPAQUE_READER, "metadata_only", facts={"kind": "Installer", "size": size},
                    warnings=("Contents were not read. What this program does is unknown.",))


READERS = {
    "python": script.read, "powershell": script.read, "image": image.read, "psd": psd.read,
    "archive": archive.read, "installer": _opaque,
}
FALLBACK = {"python": script.PY_READER, "powershell": script.PS_READER, "image": image.READER,
            "psd": psd.READER, "archive": archive.READER, "installer": OPAQUE_READER}


def guarded(reader_id: str, run: Callable[[], Evidence]) -> Evidence:
    """Run one reader. Any exception becomes an "unreadable" result with a reason, never a crash."""
    try:
        return run()
    except Exception as exc:  # noqa: BLE001 - the isolation boundary: one bad file must not stop a scan
        log.warning("%s failed: %s", reader_id, type(exc).__name__)
        return Evidence(reader_id, "unreadable", warnings=(f"Could not read this item ({type(exc).__name__}).",))


def read(path: Path, kind: str, limits: Limits = DEFAULT_LIMITS) -> Evidence:
    """Run the reader for `kind`. A reader that fails leaves a card with a reason, never a crash."""
    return guarded(FALLBACK.get(kind, "unknown/1"), lambda: READERS[kind](path, limits))

"""Photoshop files. Preview order: saved composite, embedded thumbnail, bounded layer compositing (Approximate)."""
from __future__ import annotations

from pathlib import Path

from ..model import Claim, Cover, Evidence
from ..policy import GIB, Limits
from . import tiles

READER = "psd/1"


def _layer_count(psd) -> int:
    return sum(1 for layer in psd.descendants() if not layer.is_group())


def read(path: Path, limits: Limits) -> Evidence:
    from psd_tools import PSDImage  # imported lazily: it is the heaviest dependency

    size = path.stat().st_size
    facts: dict = {"kind": "PSD", "size": size}
    if size > limits.psd_bytes:
        return Evidence(READER, "over_budget", facts=facts,
                        warnings=(f"File is over the {limits.psd_bytes // GIB} GiB PSD budget; choose a cover or use an export.",))
    try:
        psd = PSDImage.open(path)
    except Exception as exc:  # psd-tools raises many types on damaged files; the card must survive
        return Evidence(READER, "unreadable", facts=facts, warnings=(f"Could not open this PSD ({type(exc).__name__}).",))

    w, h = psd.size
    facts.update(width=w, height=h)
    if w * h > limits.psd_pixels:
        return Evidence(READER, "over_budget", facts=facts,
                        warnings=("Canvas is over the 100 megapixel budget; choose a cover or use an export.",))

    layers = _layer_count(psd)
    facts["layers"] = layers
    claims = [Claim("fact", f"{w}×{h} pixels, {layers} layer{'s' if layers != 1 else ''}", "psd_header")]

    image, source, label = None, "", None
    try:
        if psd.has_preview():
            image, source = psd.topil(), "the composite saved inside the PSD"
        if image is None and psd.has_thumbnail():
            image, source = psd.thumbnail(), "the thumbnail embedded in the PSD"
        if image is None and layers and w * h <= limits.composite_pixels:
            image, source, label = psd.composite(), "rebuilt from the layers; may differ from Photoshop", "Approximate"
    except Exception as exc:
        return Evidence(READER, "unreadable", tuple(claims), facts=facts,
                        warnings=(f"Could not render a preview ({type(exc).__name__}).",))

    if image is None:
        return Evidence(READER, "no_preview", tuple(claims), facts=facts,
                        warnings=("No saved preview. Choose a cover or keep an export next to the PSD.",))
    facts["preview_source"] = source
    return Evidence(READER, "ok", tuple(claims),
                    Cover(tiles.to_png(tiles.fit(image, limits.cover_edge)), source, label), facts)

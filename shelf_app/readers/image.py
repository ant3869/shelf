"""Ordinary pictures: orientation-corrected, bounded, never executed."""
from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps, UnidentifiedImageError

from ..model import Claim, Cover, Evidence, ReaderError
from ..policy import MIB, PILLOW_FORMATS, Limits
from . import tiles

READER = "image/1"


def load_cover(source: Path | BinaryIO, limits: Limits) -> tuple[bytes, tuple[int, int]]:
    """Decode under the pixel budget. Returns (cover PNG, displayed size) or raises ReaderError."""
    try:
        with Image.open(source, formats=PILLOW_FORMATS) as im:
            w, h = im.size
            if w * h > limits.image_pixels:
                raise ReaderError("over_budget", f"{w}×{h} pixels is over the {limits.image_pixels // 1_000_000} megapixel budget")
            turned = im.getexif().get(0x0112, 1) in (5, 6, 7, 8)  # read before draft() shrinks the image
            shown = (h, w) if turned else (w, h)
            im.draft("RGB", (limits.cover_edge * 2, limits.cover_edge * 2))  # cheap JPEG downscale
            upright = ImageOps.exif_transpose(im)
            return tiles.to_png(tiles.fit(upright, limits.cover_edge)), shown
    except ReaderError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ReaderError("unreadable", f"Could not decode this image ({type(exc).__name__}).") from exc


def read(path: Path, limits: Limits) -> Evidence:
    size = path.stat().st_size
    facts = {"kind": "Image", "size": size}
    if size > limits.image_bytes:
        return Evidence(READER, "over_budget", facts=facts,
                        warnings=(f"File is over the {limits.image_bytes // MIB} MiB image budget; showing facts only.",))
    try:
        png, (w, h) = load_cover(path, limits)
    except ReaderError as err:
        return Evidence(READER, err.code, facts=facts, warnings=(err.message,))
    return Evidence(READER, "ok", (Claim("fact", f"{w}×{h} pixels", "image_header"),),
                    Cover(png, "the picture itself"), {**facts, "width": w, "height": h})

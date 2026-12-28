"""Pillow helpers that fit real images and draw plain factual tiles. No file access."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..theme import DARK, RADIUS, rgb

MATTE = (46, 48, 54)  # deliberately not a theme colour: dark logos on transparent must stay visible
PANEL = rgb(DARK.card)
TEXT = rgb(DARK.text)
MUTED = rgb(DARK.text_secondary)
ACCENT = rgb(DARK.blue)
TILE_SIZE = (480, 320)

_fonts: dict[tuple[int, bool], ImageFont.ImageFont] = {}


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    key = (size, bold)
    if key not in _fonts:
        try:
            _fonts[key] = ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
        except OSError:  # not Windows, or font missing
            _fonts[key] = ImageFont.load_default(size)
    return _fonts[key]


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def flatten(img: Image.Image) -> Image.Image:
    """RGB copy; transparent pixels sit on the neutral matte."""
    if img.mode == "P" and "transparency" in img.info:
        img = img.convert("RGBA")
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "RGBA"):
        rgba = img.convert("RGBA")
        base = Image.new("RGBA", rgba.size, MATTE + (255,))
        return Image.alpha_composite(base, rgba).convert("RGB")
    return img.convert("RGB")


def fit(img: Image.Image, edge: int) -> Image.Image:
    out = flatten(img)
    out.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    return out


def _wrap(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.ImageFont, width: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=fnt) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .,;") + "…"
    return lines


def summary_tile(title: str, lines: list[str], tag: str, badge: str | None = None,
                 size: tuple[int, int] = TILE_SIZE) -> bytes:
    """A factual tile: kind tag, title, a few evidence lines, optional Illustration badge."""
    w, h = size
    img = Image.new("RGB", size, PANEL)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 6, h), fill=ACCENT)
    d.text((28, 22), tag.upper(), font=font(15, True), fill=MUTED)
    y = 56
    for line in _wrap(d, title, font(30, True), w - 56, 3):
        d.text((28, y), line, font=font(30, True), fill=TEXT)
        y += 38
    y += 8
    for text in lines[:4]:
        for line in _wrap(d, text, font(17), w - 56, 2):
            d.text((28, y), line, font=font(17), fill=MUTED)
            y += 23
        y += 4
    if badge:
        bw = int(d.textlength(badge, font=font(14, True))) + 20
        d.rounded_rectangle((w - bw - 20, h - 44, w - 20, h - 18), radius=RADIUS, outline=MUTED, width=1)
        d.text((w - bw - 10, h - 40), badge, font=font(14, True), fill=MUTED)
    return to_png(img)


def contact_sheet(pngs: list[bytes], size: tuple[int, int] = TILE_SIZE) -> bytes:
    """Up to four covers in a grid, each cropped to its cell."""
    pngs = pngs[:4]
    w, h = size
    sheet = Image.new("RGB", size, MATTE)
    cols = 1 if len(pngs) == 1 else 2
    rows = 1 if len(pngs) <= 2 else 2
    gap = 4
    cw, ch = (w - gap * (cols - 1)) // cols, (h - gap * (rows - 1)) // rows
    for i, data in enumerate(pngs):
        with Image.open(io.BytesIO(data)) as im:
            cell = ImageOps.fit(flatten(im), (cw, ch), Image.Resampling.LANCZOS)
        sheet.paste(cell, ((i % cols) * (cw + gap), (i // cols) * (ch + gap)))
    return to_png(sheet)

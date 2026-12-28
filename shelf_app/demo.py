"""The trusted demo collection. Every file is synthetic; the demo never scans a real drive."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from .readers import tiles

NAVY, CYAN, MAGENTA, WHITE = (8, 12, 44), (0, 220, 255), (255, 60, 190), (240, 245, 255)


def poster(size: tuple[int, int] = (480, 640)) -> Image.Image:
    """A blue neon poster: the artwork the PSD saves as its merged image."""
    w, h = size
    img = Image.new("RGB", size, NAVY)
    d = ImageDraw.Draw(img)
    for y in range(h):
        shade = int(60 * y / h)
        d.line((0, y, w, y), fill=(8, 12 + shade // 2, 44 + shade))
    for inset, width in ((30, 6), (50, 3), (66, 1)):
        d.rounded_rectangle((inset, inset, w - inset, h - inset), radius=28, outline=CYAN, width=width)
    d.ellipse((w // 2 - 90, h // 2 - 150, w // 2 + 90, h // 2 + 30), outline=MAGENTA, width=10)
    for i, word in enumerate(("NEON", "NIGHTS")):
        fnt = tiles.font(64, True)
        d.text((w // 2 - d.textlength(word, font=fnt) / 2, h // 2 + 70 + i * 76), word, font=fnt, fill=WHITE)
    return img


def make_psd(path: Path, art: Image.Image, *, layers: bool = True, composite: bool = True) -> None:
    """Write a PSD. `composite=False` marks it as saved without a merged preview."""
    from psd_tools import PSDImage
    from psd_tools.api.layers import PixelLayer
    from psd_tools.constants import Resource
    from psd_tools.psd.image_resources import ImageResource, VersionInfo

    rgb = art.convert("RGB")
    w, h = rgb.size
    psd = PSDImage.frompil(rgb)
    if layers:
        for name, box in (("Background", (0, 0, w, h)), ("Neon frame", (30, 30, w - 30, h - 30)),
                          ("Title", (40, h // 2 + 60, w - 40, h - 60))):
            psd.append(PixelLayer.frompil(rgb.crop(box).convert("RGBA"), psd, name, top=box[1], left=box[0]))
        # adding layers invalidates the stored merged image; write the artwork back
        r, g, b = rgb.split()
        psd.low_level.image_data.set_data([r.tobytes(), g.tobytes(), b.tobytes()], psd.low_level.header)
    if not composite:
        psd.image_resources[Resource.VERSION_INFO] = ImageResource(
            key=Resource.VERSION_INFO, data=VersionInfo(1, False, "shelf-demo", "shelf-demo", 1))
    psd.save(path)


def screenshot(title: str, size: tuple[int, int] = (640, 400)) -> Image.Image:
    """A stand-in application window."""
    w, h = size
    img = Image.new("RGB", size, (236, 238, 242))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 34), fill=(52, 58, 72))
    d.text((14, 6), title, font=tiles.font(18, True), fill=WHITE)
    d.rectangle((0, 34, 150, h), fill=(214, 218, 226))
    for i in range(6):
        d.rounded_rectangle((14, 54 + i * 40, 136, 80 + i * 40), radius=6, fill=(255, 255, 255))
    for i in range(3):
        d.rounded_rectangle((176 + i * 150, 60, 308 + i * 150, 180), radius=10, fill=(74, 144, 226 - i * 40))
    d.rounded_rectangle((176, 210, w - 26, h - 30), radius=10, fill=(255, 255, 255))
    return img


def before_after(size: tuple[int, int] = (640, 360)) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, (250, 250, 250))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w // 2, h), fill=(150, 160, 120))
    for x in range(w // 2, w, 32):
        for y in range(0, h, 32):
            if (x // 32 + y // 32) % 2 == 0:
                d.rectangle((x, y, x + 31, y + 31), fill=(225, 225, 225))
    for cx in (w // 4, 3 * w // 4):
        d.ellipse((cx - 70, h // 2 - 90, cx + 70, h // 2 + 90), fill=(230, 120, 40))
    d.text((16, 12), "BEFORE", font=tiles.font(22, True), fill=WHITE)
    d.text((w // 2 + 16, 12), "AFTER", font=tiles.font(22, True), fill=(40, 40, 40))
    return img


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


WHATEVER_PY = '''"""Rename photos by date.

Reads each photo's modified time and renames it to YYYY-MM-DD.jpg.
"""
import os
import sys
from datetime import datetime
from pathlib import Path


def rename_all(folder: str) -> None:
    for path in Path(folder).glob("*.jpg"):
        stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
        os.rename(path, path.with_name(f"{stamp}.jpg"))


if __name__ == "__main__":
    rename_all(sys.argv[1])
'''

TRIAL_PS1 = '''<#
.SYNOPSIS
List the largest files in a folder.
#>
param([string]$Path = ".", [int]$Top = 10)
Get-ChildItem -Path $Path -File -Recurse |
    Sort-Object Length -Descending |
    Select-Object -First $Top
'''

WEEKEND_SCRIPTS = {
    "resize_pictures.py": '"""Resize every picture in a folder."""\nfrom PIL import Image\n',
    "clean_downloads.py": '"""Move old downloads into dated folders."""\nimport shutil\nshutil.move("a", "b")\n',
    "backup_notes.py": '"""Copy notes to a backup drive."""\nimport shutil\nshutil.copytree("notes", "E:/backup")\n',
    "ping_nas.py": '"""Check that the NAS answers."""\nimport subprocess\nsubprocess.run(["ping", "nas"])\n',
    "disk_report.ps1": "<#\n.SYNOPSIS\nReport free space on each drive.\n#>\nGet-PSDrive -PSProvider FileSystem\n",
    "tidy_desktop.ps1": "# Tidy the desktop\nMove-Item $HOME\\Desktop\\*.png $HOME\\Pictures\n",
    "test.py": 'print("hi")\n',
    "test2.ps1": 'Write-Host "x"\n',
    "scratch.py": 'import os\nos.remove("old.tmp")\n',
}

LED_README = """# LED clock build

A desk clock driven by a Raspberry Pi and an LED matrix.

![screenshot](docs/screenshot.png)

Run `python src/clock.py` after wiring the matrix.
"""

ZIP_README = """# Cutout utility

Remove a plain background from a picture.

![demo](docs/demo.png)
"""


def write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def build(dest: Path) -> Path:
    """Create the collection under `dest` and return it."""
    downloads, experiments = dest / "Downloads", dest / "Experiments"
    write(downloads / "whatever.py", WHATEVER_PY)
    write(downloads / "trial.ps1", TRIAL_PS1)
    make_psd(downloads / "Untitled-7.psd", poster())
    write(downloads / "setup_2.1.exe", b"MZ" + bytes(range(256)) * 256)
    with zipfile.ZipFile(downloads / "portable_x64.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("cutout/README.md", ZIP_README)
        bundle.writestr("cutout/docs/demo.png", png_bytes(before_after()))
        bundle.writestr("cutout/docs/logo.png", png_bytes(Image.new("RGB", (64, 64), (200, 40, 60))))
        bundle.writestr("cutout/cutout.exe", b"MZ" + b"\0" * 512)
        bundle.writestr("cutout/node_modules/junk.js", "irrelevant")
    for name, text in WEEKEND_SCRIPTS.items():
        write(experiments / "Weekend scripts" / name, text)
    clock = experiments / "LED clock build"
    write(clock / "README.md", LED_README)
    write(clock / "pyproject.toml", '[project]\nname = "led-clock"\n')
    write(clock / "src" / "clock.py", '"""Draw the time on the matrix."""\n')
    write(clock / "src" / "display.py", "# matrix driver\n")
    write(clock / "docs" / "screenshot.png", png_bytes(screenshot("LED clock")))
    write(clock / "assets" / "icon.png", png_bytes(Image.new("RGB", (32, 32), (40, 160, 80))))
    return dest

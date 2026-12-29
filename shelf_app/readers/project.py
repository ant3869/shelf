"""README parsing, the shared cover-picking rules, and the project-folder reader."""
from __future__ import annotations

import io
import posixpath
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from collections.abc import Callable

from PIL import Image

from ..model import Claim, Cover, Evidence, ReaderError
from ..policy import IMAGE_SUFFIXES, PILLOW_FORMATS, PROJECT_MARKER_SUFFIXES, PROJECT_MARKERS, Limits
from . import image

READER = "project/1"
README_NAME = re.compile(r"^readme(\.(md|markdown|txt|rst))?$", re.I)
GOOD_NAME = re.compile(r"screenshot|preview|demo|example|sample|result|before|after|capture", re.I)
BAD_NAME = re.compile(r"logo|icon|favicon|badge|banner|avatar|sprite|thumb", re.I)
IMG_MD = re.compile(r"!\[[^\]]{0,200}\]\(([^)\s]{1,300})")  # bounded quantifiers: no quadratic backtracking
IMG_HTML = re.compile(r"""<img[^>]{0,300}?src=["']([^"']{1,300})""", re.I)
MAX_README_LINE = 2000
LANGUAGES = {
    ".py": "Python", ".pyw": "Python", ".ps1": "PowerShell", ".js": "JavaScript", ".ts": "TypeScript",
    ".cs": "C#", ".ino": "Arduino", ".cpp": "C++", ".c": "C", ".rs": "Rust", ".go": "Go", ".bat": "Batch",
}
MAX_SUMMARY = 200
CANDIDATES_TO_MEASURE = 6
ICON_EDGE = 128


@dataclass(frozen=True)
class ReadmeInfo:
    title: str | None = None
    title_line: int | None = None
    summary: str | None = None
    images: tuple[str, ...] = ()


@dataclass(frozen=True)
class Candidate:
    rel: str
    size: int
    linked: bool = False


@dataclass(frozen=True)
class CoverPick:
    png: bytes
    rel: str
    why: str


def _is_local(ref: str) -> bool:
    return "://" not in ref and not ref.startswith(("data:", "#", "/"))


def _plain(text: str) -> str:
    return re.sub(r"[`*_]{1,3}", "", text).strip()


def readme_info(text: str) -> ReadmeInfo:
    """Title is the first Markdown heading only; nothing is guessed from a bare first line."""
    title, title_line, summary = None, None, None
    paragraph: list[str] = []
    images: list[str] = []
    fenced = False
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if len(raw) <= MAX_README_LINE:
            images += [m for m in IMG_MD.findall(raw) + IMG_HTML.findall(raw) if _is_local(m)]
        if title is None and line.startswith("#"):
            title, title_line = _plain(line.lstrip("#")), number
            continue
        if summary is not None:
            continue
        if not line or line.startswith(("#", "![", "[!", "<", ">", "|", "-", "*", "=")):
            if paragraph:
                summary = " ".join(paragraph)
                paragraph = []
            continue
        paragraph.append(line)
    if summary is None and paragraph:
        summary = " ".join(paragraph)
    if summary:
        summary = _plain(summary)
        summary = summary if len(summary) <= MAX_SUMMARY else summary[: MAX_SUMMARY - 1].rstrip() + "…"
    return ReadmeInfo(title or None, title_line, summary or None, tuple(images))


def resolve_links(readme_rel: str, refs: tuple[str, ...]) -> set[str]:
    base = posixpath.dirname(readme_rel)
    return {posixpath.normpath(posixpath.join(base, ref.split("?")[0].split("#")[0])) for ref in refs}


def _name_score(c: Candidate) -> float:
    score = 50.0 if c.linked else 0.0
    if GOOD_NAME.search(c.rel):
        score += 30
    if BAD_NAME.search(PurePosixPath(c.rel).stem):
        score -= 40
    return score - 2 * c.rel.count("/")


def pick_cover(candidates: list[Candidate], loader: Callable[[str], bytes | None], limits: Limits) -> CoverPick | None:
    """Prefer README-linked art, then names like screenshot/demo; demote icons and logos; break ties by area."""
    ranked = sorted(candidates, key=lambda c: (-_name_score(c), c.rel))[:CANDIDATES_TO_MEASURE]
    best: tuple[float, str, bytes, Candidate] | None = None
    for cand in ranked:
        data = loader(cand.rel)
        if data is None:
            continue
        try:
            with Image.open(io.BytesIO(data), formats=PILLOW_FORMATS) as im:
                w, h = im.size
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            continue
        if w * h > limits.image_pixels:
            continue
        score = _name_score(cand) + min(w * h / 1e6, 10) - (30 if max(w, h) < ICON_EDGE else 0)
        if best is None or score > best[0] or (score == best[0] and cand.rel < best[1]):
            best = (score, cand.rel, data, cand)
    if best is None:
        return None
    _, rel, data, cand = best
    try:
        png, _ = image.load_cover(io.BytesIO(data), limits)
    except ReaderError:
        return None
    reasons = []
    if cand.linked:
        reasons.append("linked from the README")
    if GOOD_NAME.search(rel):
        reasons.append("named like a screenshot or demo")
    if not reasons:
        reasons.append("the largest picture that is not an icon or logo")
    return CoverPick(png, rel, f"{PurePosixPath(rel).name}: {', '.join(reasons)}")


def find_readme(rels: list[str]) -> str | None:
    """Shallowest README; Markdown before plain text."""
    matches = [r for r in rels if README_NAME.match(PurePosixPath(r).name)]
    return min(matches, key=lambda r: (r.count("/"), 0 if r.lower().endswith(".md") else 1, r), default=None)


def decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def is_project_dir(names: list[str]) -> list[str]:
    """Names in `names` that mark a project: manifests, solutions, firmware sketches."""
    return sorted(n for n in names if n.lower() in PROJECT_MARKERS or Path(n).suffix.lower() in PROJECT_MARKER_SUFFIXES)


def _bounded(path: Path, cap: int) -> bytes | None:
    try:
        if path.stat().st_size > cap:
            return None
        with path.open("rb") as handle:
            return handle.read(cap + 1)[:cap]
    except OSError:
        return None


def read(root: Path, members: list[tuple[str, int]], limits: Limits) -> Evidence:
    """Describe a project folder from its member list: (path relative to `root` in POSIX form, size)."""
    rels = [rel for rel, _ in members]
    markers = is_project_dir([r for r in rels if "/" not in r])
    readme = find_readme(rels)
    info = ReadmeInfo()
    claims: list[Claim] = []
    if readme:
        data = _bounded(root / readme, limits.text_bytes)
        if data is not None:
            info = readme_info(decode_text(data))
        if info.title:
            claims.append(Claim("title", info.title, "readme_heading", info.title_line))
        if info.summary:
            claims.append(Claim("purpose", info.summary, "readme_paragraph"))

    languages = Counter(LANGUAGES[Path(r).suffix.lower()] for r in rels if Path(r).suffix.lower() in LANGUAGES)
    lang_text = ", ".join(f"{name} {count}" for name, count in languages.most_common(3))
    claims.append(Claim("fact", f"{len(rels)} files" + (f" · {lang_text}" if lang_text else ""), "directory_listing"))
    if markers:
        claims.append(Claim("fact", "Project files: " + ", ".join(markers), "directory_listing"))

    linked = resolve_links(readme, info.images) if readme else set()
    candidates = [Candidate(rel, size, rel in linked) for rel, size in members
                  if Path(rel).suffix.lower() in IMAGE_SUFFIXES and size <= limits.image_bytes]
    pick = pick_cover(candidates, lambda rel: _bounded(root / rel, limits.image_bytes), limits)
    cover = Cover(pick.png, pick.why) if pick else None
    facts = {"kind": "Project", "files": len(rels), "markers": markers, "readme": readme,
             "languages": dict(languages)}
    return Evidence(READER, "ok", tuple(claims), cover, facts)

"""ZIP-family containers inspected as bounded streams. Nothing is extracted to disk and nested archives are not opened."""
from __future__ import annotations

import posixpath
import zipfile
import zlib
from collections import Counter
from pathlib import Path, PurePosixPath

from ..model import Claim, Cover, Evidence
from ..policy import IMAGE_SUFFIXES, MIB, Limits, is_excluded_dir
from . import project

READER = "archive/1"
CENTRAL_DIRECTORY_LIMIT = 12 * MIB
LISTED_MEMBERS = 200
MEMBER_ERRORS = (RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error, EOFError, OSError)


def _safe(name: str) -> str | None:
    """Normalised internal path, or None for absolute, drive-lettered or parent-escaping names."""
    name = name.replace("\\", "/")
    parts = PurePosixPath(name)
    if parts.is_absolute() or ".." in parts.parts or (len(name) > 1 and name[1] == ":"):
        return None
    return posixpath.normpath(name)


class _Reader:
    """Streams members under the per-member and total decoded budgets."""

    def __init__(self, zf: zipfile.ZipFile, entries: dict[str, zipfile.ZipInfo], limits: Limits) -> None:
        self.zf, self.entries, self.limits = zf, entries, limits
        self.used = 0
        self.failed = 0
        self.exhausted = False

    def read(self, rel: str, cap: int | None = None) -> bytes | None:
        info = self.entries.get(rel)
        cap = min(cap or self.limits.zip_member, self.limits.zip_member)
        if info is None or info.file_size > cap:
            return None
        if self.used + info.file_size > self.limits.zip_total:
            self.exhausted = True
            return None
        try:
            with self.zf.open(info) as handle:
                data = handle.read(cap + 1)  # a header may lie about file_size; the stream cannot
        except MEMBER_ERRORS:
            self.failed += 1
            self.used += cap  # a failed or lying member still cost work; charge the worst case
            return None
        if len(data) > cap:
            self.used += cap
            return None
        self.used += len(data)
        return data


def read(path: Path, limits: Limits) -> Evidence:
    size = path.stat().st_size
    facts: dict = {"kind": "Archive", "size": size}
    if size > limits.zip_container:
        return Evidence(READER, "over_budget", facts=facts,
                        warnings=(f"Container is over the {limits.zip_container // MIB} MiB budget; contents were not read.",))
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        return Evidence(READER, "unreadable", facts=facts,
                        warnings=("This archive is damaged, truncated or not a ZIP. Its contents could not be listed.",))
    with zf:
        infos = zf.infolist()
        central = sum(46 + len(i.orig_filename.encode("utf-8", "replace")) + len(i.extra) + len(i.comment) for i in infos)
        if len(infos) > limits.zip_entries or central > CENTRAL_DIRECTORY_LIMIT:
            return Evidence(READER, "over_budget", facts={**facts, "entries": len(infos)},
                            warnings=("This archive has too many entries to inspect safely; contents were not read.",))
        entries: dict[str, zipfile.ZipInfo] = {}
        skipped: Counter[str] = Counter()
        for info in infos:
            if info.is_dir():
                continue
            rel = _safe(info.filename)
            if rel is None:
                skipped["unsafe path"] += 1
            elif any(is_excluded_dir(p) for p in PurePosixPath(rel).parts[:-1]):
                skipped["dependency folder"] += 1
            elif info.flag_bits & 0x1:
                skipped["encrypted"] += 1
            else:
                entries[rel] = info

        reader = _Reader(zf, entries, limits)
        rels = sorted(entries)
        claims: list[Claim] = [Claim("fact", f"{len(rels)} files inside", "zip_directory")]
        readme = project.find_readme(rels)
        info_text = project.ReadmeInfo()
        if readme:
            data = reader.read(readme, limits.text_bytes)
            if data is not None:
                info_text = project.readme_info(project.decode_text(data))
            claims.append(Claim("fact", f"Setup notes: {readme}", "zip_directory"))
            if info_text.title:
                claims.append(Claim("title", info_text.title, "readme_heading", info_text.title_line))
            if info_text.summary:
                claims.append(Claim("purpose", info_text.summary, "readme_paragraph"))

        linked = project.resolve_links(readme, info_text.images) if readme else set()
        candidates = [project.Candidate(rel, i.file_size, rel in linked) for rel, i in entries.items()
                      if PurePosixPath(rel).suffix.lower() in IMAGE_SUFFIXES and i.file_size <= limits.zip_member]
        pick = project.pick_cover(candidates, reader.read, limits)
        cover = Cover(pick.png, f"{pick.why}, read from inside the ZIP (nothing was extracted)") if pick else None

        warnings = []
        if reader.exhausted:
            warnings.append("Stopped reading members at the decoded-size budget.")
        if reader.failed:
            warnings.append(f"{reader.failed} member(s) could not be read.")
        # Names come from the archive: clip them so one absurd name cannot make the whole result fail validation.
        facts.update(entries=len(rels), skipped=dict(skipped), members=[r[:300] for r in rels[:LISTED_MEMBERS]],
                     readme=readme[:300] if readme else readme)
        return Evidence(READER, "ok", tuple(claims), cover, facts, tuple(warnings))

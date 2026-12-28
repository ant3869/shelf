"""Resolve what a card shows. Title, meaning and cover are chosen independently, and each says why."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .model import Claim
from .readers import tiles
from .store import CardData, Store

KIND_LABELS = {
    "python": "Python script", "powershell": "PowerShell script", "image": "Picture", "psd": "Photoshop file",
    "archive": "Archive", "installer": "Installer", "project": "Project", "group": "Script group",
    "pack": "Picture pack", "file": "File",
}
BASIS_TEXT = {
    "module_docstring": "the module docstring", "comment_help": "the comment-based help",
    "leading_comment": "the first comment in the file", "readme_paragraph": "the README",
    "readme_heading": "the README heading",
}
GENERIC_STEM = re.compile(r"^(untitled|img|dsc|image|new|document|copy of|scan)[\s_\-]*\d*$", re.I)
SHORT_TITLE = 60


@dataclass(frozen=True)
class CardView:
    id: str
    kind: str
    kind_label: str
    title: str
    title_why: str
    title_is_owner: bool
    purpose: str | None
    purpose_why: str | None
    note: str
    next_action: str
    saved: bool
    work_state: str | None
    cover_why: str
    cover_label: str | None
    cover_owner: bool
    cover_stale: bool
    has_evidence_cover: bool
    can_undo_cover: bool
    rel_path: str
    abs_path: Path
    status: str
    children: int
    members: int
    edit_version: int
    outcome: str
    claims: tuple[Claim, ...]
    warnings: tuple[str, ...]
    facts: dict[str, Any] = field(default_factory=dict)
    parent_id: str | None = None
    size: int = 0
    reader: str = ""
    file_revision: int = 1
    inbox: bool = False  # arrived after the folder's first import and not yet marked Seen
    separate: bool = False  # the owner chose to show this card's children on their own
    parent_separate: bool = False
    collections: frozenset[str] = frozenset()
    hidden: bool = False  # the owner took it off the shelf; the Hidden section still lists it
    split: bool = False  # the owner pulled this item out of its group
    touched: float | None = None  # when the file last changed, as epoch seconds; None when unknown (e.g. a held legacy card)

    @property
    def sort_title(self) -> str:
        return self.title.casefold()

    @property
    def summary_line(self) -> str:
        """One line of meaning for the grid: what it does, else a plain fact, else an honest unknown."""
        if self.purpose:
            return self.purpose
        fact = next((c.text for c in self.claims if c.field == "fact"), None)
        if fact:
            return fact
        if self.outcome == "withheld":
            return "Metadata only: content is not read"
        return "Reading…" if self.outcome == "pending" else "Purpose unknown"

    @property
    def cover_key(self) -> tuple:
        return (self.id, self.edit_version, self.file_revision, self.cover_owner, self.has_evidence_cover)


def clean_name(name: str, is_folder: bool) -> str:
    if is_folder:
        return name
    stem = Path(name).stem
    return name if GENERIC_STEM.match(stem) else stem.replace("_", " ")


def humanize(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _line(claim: Claim) -> str:
    return f", line {claim.line}" if claim.line else ""


def _title(data: CardData) -> tuple[str, str, bool]:
    ann, ev = data.annotation, data.evidence
    if ann.display_name:
        return ann.display_name, "You chose this title.", True
    if ev:
        claim = ev.first("title")
        if claim:
            return claim.text, f"Taken from {BASIS_TEXT.get(claim.basis, claim.basis)}{_line(claim)}.", False
        claim = ev.first("purpose")
        if claim and claim.basis in ("module_docstring", "comment_help") and len(claim.text) <= SHORT_TITLE:
            return claim.text, f"First line of {BASIS_TEXT[claim.basis]}{_line(claim)}.", False
    name = Path(data.rel_path).name
    folder = data.kind in ("project", "group", "pack")
    return clean_name(name, folder), "From the file name. Nothing better was found.", False


def _purpose(data: CardData) -> tuple[str | None, str | None]:
    ann, ev = data.annotation, data.evidence
    if ann.purpose is not None:
        return (ann.purpose or None), "You wrote this."
    claim = ev.first("purpose") if ev else None
    if claim:
        return claim.text, f"Taken from {BASIS_TEXT.get(claim.basis, claim.basis)}{_line(claim)}."
    return None, None


def compose(data: CardData) -> CardView:
    if data.restricted:  # metadata only: whatever might still be stored is never shown, so nothing can leak back
        data = replace(data, evidence=None, has_evidence_cover=False,
                       annotation=replace(data.annotation, has_cover=False, can_undo_cover=False))
    ann, ev = data.annotation, data.evidence
    title, title_why, title_owner = _title(data)
    purpose, purpose_why = _purpose(data)
    if ann.has_cover:
        cover_why, label, owner = "You pasted this cover.", None, True
    elif data.has_evidence_cover:
        cover_why, label, owner = (data.cover_source or "Chosen automatically."), data.cover_label, False
    elif data.restricted:
        cover_why, label, owner = "This folder is metadata only, so no picture is made for it.", None, False
    else:
        cover_why, label, owner = "No picture was found, so this tile only states facts about the file.", None, False
    return CardView(
        id=data.id, kind=data.kind, kind_label=KIND_LABELS.get(data.kind, "File"), title=title, title_why=title_why,
        title_is_owner=title_owner, purpose=purpose, purpose_why=purpose_why, note=ann.note or "",
        next_action=ann.next_action or "", saved=ann.saved, work_state=ann.work_state, cover_why=cover_why,
        cover_label=label, cover_owner=owner, cover_stale=bool(ev and not data.evidence_current and not owner),
        has_evidence_cover=data.has_evidence_cover, can_undo_cover=ann.can_undo_cover,
        rel_path=data.rel_path, abs_path=Path(data.root_path) / data.rel_path, status=data.status,
        children=data.children, members=data.members, edit_version=ann.edit_version,
        outcome=ev.outcome if ev else ("withheld" if data.restricted else "pending"), claims=ev.claims if ev else (),
        warnings=ev.warnings if ev else (), facts=ev.facts if ev else {}, parent_id=data.parent_id,
        size=data.size, reader=ev.reader if ev else "", file_revision=data.file_revision, inbox=data.inbox,
        separate=ann.separate, parent_separate=data.parent_separate, collections=data.collections,
        hidden=data.hidden, split=data.split, touched=data.mtime_ns / 1e9 if data.mtime_ns > 0 else None)


def fact_lines(view: CardView) -> list[str]:
    lines = [f"{view.kind_label} · {humanize(view.size)}"]
    if "width" in view.facts and "height" in view.facts:
        lines.append(f"{view.facts['width']}×{view.facts['height']} pixels")
    lines += list(view.warnings[:2])
    return lines


def cover_png(store: Store, view: CardView) -> bytes:
    """The image to draw: your pasted cover, then the reader's cover, then a plain factual tile."""
    if view.cover_owner:
        owner = store.owner_cover(view.id)
        if owner:
            return owner
    if view.has_evidence_cover:
        cover = store.evidence_cover(view.id)
        if cover:
            return cover.png
    return tiles.summary_tile(view.title, fact_lines(view), view.kind_label)

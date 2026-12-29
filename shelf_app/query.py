"""Filtering and stable ordering of composed cards. Search is optional; browsing never requires it."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from . import visuals
from .compose import CardView

SECTIONS = ("library", "inbox", "saved", "in_progress", "collection", "hidden")


@dataclass(frozen=True)
class Filter:
    section: str = "library"
    kinds: frozenset[str] = frozenset()
    text: str = ""
    show_individual: bool = False  # members of a group appear on their own only when asked
    collection: str = ""  # a collection id, used with section "collection"
    age: str = ""  # an AgeBucket key from visuals: only cards last touched in that window
    hide_support: bool = False  # leave out files that only make sense with their folder (__init__.py, installed libraries)
    folder: Path | None = None  # only cards at or under this real folder (never a text match: "tools" is not "tools-backup")


@dataclass(frozen=True)
class Page:
    items: list[CardView]
    next_anchor: tuple[str, str] | None


def select(views: list[CardView], flt: Filter, now: float | None = None) -> list[CardView]:
    """Matching cards ordered by title, with the card id as the final tie-breaker so the order never shuffles."""
    needle = flt.text.casefold().strip()
    clock = time.time() if now is None else now
    out = []
    for v in views:
        if v.parent_id and not (flt.show_individual or v.parent_separate):
            continue
        if v.separate and v.children and not flt.show_individual and flt.section in ("library", "inbox"):
            continue  # the owner asked for this group's items to stand alone; "Show individual items" brings the card back
        if v.hidden != (flt.section == "hidden"):
            continue  # hidden cards appear only in the Hidden section, and nothing else appears there
        if flt.section == "inbox" and not v.inbox:
            continue
        if flt.section == "collection" and flt.collection not in v.collections:
            continue
        if flt.section == "saved" and not v.saved:
            continue
        if flt.section == "in_progress" and v.work_state != "in_progress":
            continue
        if flt.kinds and v.kind not in flt.kinds:
            continue
        if flt.hide_support and flt.section in ("library", "inbox") and visuals.support_reason(v):
            continue
        if flt.folder and flt.folder != v.abs_path and flt.folder not in v.abs_path.parents:
            continue
        if flt.age and getattr(visuals.bucket_of(v.touched, clock), "key", None) != flt.age:
            continue
        if needle and needle not in f"{v.title} {v.purpose or ''} {v.rel_path}".casefold():
            continue
        out.append(v)
    return sorted(out, key=lambda v: (v.sort_title, v.id))


def page(views: list[CardView], flt: Filter, anchor: tuple[str, str] | None, limit: int) -> Page:
    ordered = select(views, flt)
    start = 0
    if anchor is not None:
        start = next((i for i, v in enumerate(ordered) if (v.sort_title, v.id) > anchor), len(ordered))
    items = ordered[start:start + limit]
    more = start + limit < len(ordered)
    return Page(items, (items[-1].sort_title, items[-1].id) if items and more else None)


def empty_message(flt: Filter, total_cards: int, root_count: int) -> str:
    if root_count == 0:
        return "No folders added. Choose Add folder to begin."
    if total_cards == 0:
        return "Nothing recognizable was found in these folders yet."
    if flt.section == "inbox":
        return "Nothing new. Items that appear in your folders after the first import show up here."
    if flt.section == "collection":
        return "This collection is empty. Tick it on a card to add the card; the file stays where it is."
    if flt.section == "hidden":
        return "Nothing is hidden. Hide a card to take it off the shelf without forgetting it."
    if flt.section == "saved":
        return "Nothing is saved yet. Mark a card Saved to keep it here."
    if flt.section == "in_progress":
        return "Nothing is in progress."
    return "No items match."

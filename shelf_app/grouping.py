"""How a folder's files become cards, and which cards look related. Pure rules: nothing here reads or changes a file."""
from __future__ import annotations

import posixpath
from collections import defaultdict

from .store import Candidate, Store

GROUP_MIN_SCRIPTS = 8
PACK_MIN_PICTURES = 4
SCRIPT_KINDS = ("python", "powershell")
EXPORT_OF = "export_of"


def folder_shape(kinds: list[str | None], is_project: bool, top: bool) -> str:
    """'project', 'group' (eight or more loose scripts), 'pack' (four or more pictures that are most of the folder) or
    'loose' (every file is its own card). `kinds` has one entry per file, None for a type Shelf does not read.

    The root itself is never grouped, and a lone manifest cannot swallow it, so a whole drive stays browsable."""
    if top:
        return "loose"
    if is_project:
        return "project"
    if sum(k in SCRIPT_KINDS for k in kinds) >= GROUP_MIN_SCRIPTS:
        return "group"
    pictures = sum(k == "image" for k in kinds)
    if pictures >= PACK_MIN_PICTURES and pictures * 2 >= len(kinds):
        return "pack"
    return "loose"


def export_suggestions(cards: list[Candidate]) -> list[tuple[str, str, str]]:
    """(PSD card, picture card, evidence) where a PSD and a picture share a folder and a name. A shared name cannot
    confirm a link, so these are only ever suggestions."""
    keyed: dict[tuple[str, str, str], dict[str, list[Candidate]]] = defaultdict(lambda: defaultdict(list))
    for c in cards:
        if c.kind in ("psd", "image"):
            folder, name = posixpath.split(c.rel_path)
            keyed[(c.root_id, folder.casefold(), posixpath.splitext(name)[0].casefold())][c.kind].append(c)
    out = []
    for kinds in keyed.values():
        for psd in kinds["psd"]:
            for picture in kinds["image"]:
                names = f"{posixpath.basename(psd.rel_path)} and {posixpath.basename(picture.rel_path)}"
                out.append((psd.id, picture.id, f"Same name in the same folder: {names}"))
    return out


def refresh_relations(store: Store) -> int:
    """Write new suggestions. Confirmed and rejected pairs are not disturbed (see Store.propose_relation)."""
    return store.propose_relations([(a, b, EXPORT_OF, why) for a, b, why in export_suggestions(store.relation_candidates())])

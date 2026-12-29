"""What a card means at a glance: its family and colour, how long since it was touched, a one-screen overview of the whole shelf,
and plain-words suggestions for why it might be here and how it could be used.

Pure Python (no Qt) so all of it is testable. Nothing here guesses a purpose: every line is built from what the readers recorded
(names, sizes, dates, parameters, file counts) or from what the owner marked, and says so when it knows nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path, PurePosixPath

from .compose import CardView

DAY = 86400.0


@dataclass(frozen=True)
class Family:
    key: str
    label: str
    token: str  # the theme palette attribute that colours it
    kinds: tuple[str, ...]


FAMILIES = (
    Family("code", "Scripts & code", "blue", ("python", "powershell", "group")),
    Family("design", "Pictures & design", "purple", ("image", "psd", "pack")),
    Family("projects", "Projects", "green", ("project",)),
    Family("bundles", "Downloads & installers", "amber", ("archive", "installer")),
)
OTHER = Family("other", "Other files", "text_secondary", ("file",))
KIND_CODE = {"python": "PY", "powershell": "PS", "image": "IMG", "psd": "PSD", "archive": "ZIP", "installer": "EXE",
             "project": "PRJ", "pack": "SET", "group": "SCR", "file": "FILE"}


def family_of(kind: str) -> Family:
    return next((f for f in FAMILIES if kind in f.kinds), OTHER)


def family(key: str) -> Family | None:
    return next((f for f in (*FAMILIES, OTHER) if f.key == key), None)


@dataclass(frozen=True)
class AgeBucket:
    key: str
    label: str
    max_days: float | None  # None: no upper limit
    token: str


AGE_BUCKETS = (
    AgeBucket("week", "This week", 7, "green"),
    AgeBucket("month", "This month", 31, "green"),
    AgeBucket("quarter", "Last 3 months", 92, "teal"),
    AgeBucket("year", "Within a year", 365, "blue"),
    AgeBucket("old", "1–2 years ago", 730, "amber"),
    AgeBucket("ancient", "Over 2 years ago", None, "purple"),
)


def age_days(touched: float | None, now: float) -> float | None:
    return None if touched is None else max(0.0, (now - touched) / DAY)


def bucket_of(touched: float | None, now: float) -> AgeBucket | None:
    days = age_days(touched, now)
    if days is None:
        return None
    return next(b for b in AGE_BUCKETS if b.max_days is None or days < b.max_days)


def age_text(touched: float | None, now: float) -> str:
    days = age_days(touched, now)
    if days is None:
        return "date unknown"
    if days < 1:
        return "today"
    if days < 2:
        return "yesterday"
    if days < 14:
        return f"{int(days)} days ago"
    if days < 60:
        return f"{int(days // 7)} weeks ago"
    if days < 700:
        return f"{round(days / 30.44)} months ago"
    years = int(days // 365.25)
    return f"{years} year{'s' if years != 1 else ''} ago"


def short_age(touched: float | None, now: float) -> str:
    """The age in a few characters, for a tile: 3d, 5w, 8mo, 2y."""
    days = age_days(touched, now)
    if days is None:
        return ""
    if days < 1:
        return "today"
    if days < 14:
        return f"{int(days)}d"
    if days < 60:
        return f"{int(days // 7)}w"
    if days < 700:
        return f"{round(days / 30.44)}mo"
    return f"{int(days // 365.25)}y"


# ------------------------------------------------------------------ the whole shelf at a glance

@dataclass(frozen=True)
class Count:
    key: str
    label: str
    count: int
    token: str


@dataclass(frozen=True)
class Pick:
    card_id: str
    title: str
    line: str
    token: str


@dataclass(frozen=True)
class Overview:
    total: int
    families: tuple[Count, ...]  # biggest first, only those present
    ages: tuple[Count, ...]  # newest first, every bucket, so the timeline keeps its shape
    unfinished: tuple[Pick, ...]
    forgotten: tuple[Pick, ...]
    arrivals: tuple[Pick, ...]


def _pick(view: CardView, line: str) -> Pick:
    return Pick(view.id, view.title, line, family_of(view.kind).token)


def overview(views: list[CardView], now: float, limit: int = 5) -> Overview:
    """Numbers and short lists for the whole library. `views` are the cards the gallery would show with no filter."""
    by_family: dict[str, int] = {}
    by_age = {b.key: 0 for b in AGE_BUCKETS}
    for v in views:
        key = family_of(v.kind).key
        by_family[key] = by_family.get(key, 0) + 1
        bucket = bucket_of(v.touched, now)
        if bucket:
            by_age[bucket.key] += 1
    families = tuple(Count(f.key, f.label, by_family[f.key], f.token)
                     for f in sorted((*FAMILIES, OTHER), key=lambda f: -by_family.get(f.key, 0)) if by_family.get(f.key))
    ages = tuple(Count(b.key, b.label, by_age[b.key], b.token) for b in AGE_BUCKETS)

    def recency(v: CardView) -> tuple:
        return (v.touched is None, -(v.touched or 0.0), v.id)

    marked = [v for v in views if v.work_state == "in_progress" or v.next_action.strip()]
    unfinished = tuple(_pick(v, v.next_action.strip() or f"In progress · {age_text(v.touched, now)}")
                       for v in sorted(marked, key=recency)[:limit])
    old = [v for v in views if v.purpose and (age_days(v.touched, now) or 0) >= 365]
    forgotten = tuple(_pick(v, f"{v.purpose} · {age_text(v.touched, now)}")
                      for v in sorted(old, key=lambda v: (v.touched or 0.0, v.id))[:limit])
    new = [v for v in views if v.inbox]
    arrivals = tuple(_pick(v, f"{v.kind_label} · new") for v in sorted(new, key=recency)[:limit])
    return Overview(len(views), families, ages, unfinished, forgotten, arrivals)


# ------------------------------------------------------------------ why it might be here, how it could be used

@dataclass(frozen=True)
class Guidance:
    why: tuple[str, ...]
    how: tuple[str, ...]
    folder: str = ""  # the folder this card is probably part of, so the window can show everything in it


def _after_colon(text: str) -> str:
    return text.partition(":")[2].strip() or text


def _claim(view: CardView, field: str) -> str | None:
    return next((c.text for c in view.claims if c.field == field), None)


# Folder names that say what a file is part of: (name starts with, what it is, role). Role "installed": its contents belong to a
# program or library, not to you; "addons": a folder where add-ons for some program are kept. Guesses, and worded as guesses.
_ECOSYSTEMS = (
    ("comfyui", "ComfyUI, an image-generation tool", ""),
    ("custom_nodes", "where ComfyUI keeps its add-ons (custom nodes)", "addons"),
    ("stable-diffusion", "Stable Diffusion, an image-generation tool", ""),
    ("site-packages", "where Python keeps installed libraries", "installed"),
    ("node_modules", "where Node keeps installed libraries", "installed"),
    ("venv", "a Python virtual environment, made by a tool", "installed"),
    (".venv", "a Python virtual environment, made by a tool", "installed"),
    (".git", "git's own bookkeeping", "installed"),
    ("arduino", "Arduino, the microcontroller tool", ""),
    ("blender", "Blender, the 3D tool", ""),
    ("obsidian", "Obsidian, the notes app", ""),
    ("minecraft", "Minecraft", ""),
    ("unity", "Unity, the game engine", ""),
    ("godot", "Godot, the game engine", ""),
    ("plugins", "a folder of add-ons for some program", "addons"),
    ("extensions", "a folder of add-ons for some program", "addons"),
)
# Files that only make sense with the folder around them, and what each does.
_SUPPORT_NOTES = {"__init__.py": "only marks its folder as a Python package", "conftest.py": "holds shared test setup",
                  "setup.py": "holds packaging instructions", "_version.py": "records a version number",
                  ".psd1": "is a PowerShell module's settings"}


def _ecosystems(dirs: tuple[str, ...]) -> list[tuple[int, str, str, str]]:
    """(index, folder name, what it is, role) for each folder on the path that looks like a known tool or add-on folder."""
    found = []
    for i, name in enumerate(dirs):
        key = name.casefold()
        # Markers with a role must be the whole folder name (".git" is not ".github", "venv" is not "venv-tools");
        # tool names may be a prefix ("ComfyUI_windows_portable").
        match = next(((what, role) for prefix, what, role in _ECOSYSTEMS if (key == prefix if role else key.startswith(prefix))), None)
        if match:
            found.append((i, name, *match))
    return found


def _folder(dirs: tuple[str, ...], found: list[tuple[int, str, str, str]]) -> str:
    """The path of the thing this file is probably part of: the folder just inside the first add-on or installed folder,
    else its own folder. Relative to the scanned root, '/'-separated, and empty when the file sits directly in the root."""
    marked = next((i for i, _n, _w, role in found if role), None)
    end = marked + 2 if marked is not None and marked + 1 < len(dirs) else len(dirs)
    return "/".join(dirs[:end])


def _container(dirs: tuple[str, ...], found: list[tuple[int, str, str, str]]) -> str:
    """Just the name of that folder."""
    return _folder(dirs, found).rpartition("/")[2]


def folder_path(view: CardView, folder: str) -> Path:
    """The real folder for a relative `folder` path (as `Guidance.folder` gives it) on the same scanned root as `view`."""
    root = view.abs_path
    for _part in PurePosixPath(view.rel_path).parts:
        root = root.parent
    return root / folder


@lru_cache(maxsize=8192)
def _support(rel_path: str, kind: str) -> str:
    path = PurePosixPath(rel_path)
    note = _SUPPORT_NOTES.get(path.name.casefold()) or _SUPPORT_NOTES.get(path.suffix.casefold(), "")
    if not note and kind in ("python", "powershell") and any(f[3] == "installed" for f in _ecosystems(path.parent.parts)):
        note = "belongs to a program or library that was installed"
    return note


def support_reason(view: CardView) -> str:
    """Why this card is a support file (empty when it is not): it makes little sense without the folder around it.
    A card the owner has saved, noted, or marked is never treated as one."""
    if view.saved or view.work_state or view.note:
        return ""
    return _support(view.rel_path, view.kind)


def _why(view: CardView, now: float, siblings: int, linked: int) -> list[str]:
    path = PurePosixPath(view.rel_path)
    dirs = path.parent.parts
    parent = dirs[-1] if dirs else ""
    found = _ecosystems(dirs)
    container = _container(dirs, found)
    lines = []
    if parent:
        near = f", beside {siblings} other thing{'s' if siblings != 1 else ''}" if siblings else ""
        lines.append(f"It lives in “{parent}”{near}.")
        if "download" in parent.casefold():
            lines.append("That is a Downloads folder, so it probably came from somewhere else.")
    guessed = bool(found)
    for _i, name, what, _role in found:
        lines.append(f"“{name}” is {what}.")
    roles = {role for *_, role in found}
    if "addons" in roles and container:
        lines.append(f"So it is probably part of an add-on you installed: “{container}”.")
    if "installed" in roles:
        lines.append("So it is probably part of something installed, not something you made.")
    if note := _SUPPORT_NOTES.get(path.name.casefold()) or _SUPPORT_NOTES.get(path.suffix.casefold()):
        lines.append(f"{path.name} {note}, so it is a support file: you probably wanted "
                     f"{f'“{container}”' if container else 'the folder around it'} as a whole, not this one file.")
        guessed = True
    if view.touched is not None:
        lines.append(f"Last changed {age_text(view.touched, now)} ({datetime.fromtimestamp(view.touched):%b %Y}).")
    if view.saved:
        lines.append("You saved it.")
    if view.work_state == "in_progress":
        lines.append("You marked it in progress.")
    if linked:
        lines.append(f"You linked it to {linked} other card{'s' if linked != 1 else ''}.")
    if not (view.note or view.saved or linked):
        lines.append("Shelf is guessing from the folders. A line in “Why I saved it” would settle it." if guessed else
                     "Shelf cannot tell why you kept it. A line in “Why I saved it” would answer that next time.")
    return lines


def _script_how(view: CardView, run: str) -> list[str]:
    lines = [run]
    if opts := _claim(view, "parameters") or _claim(view, "options"):
        lines.append(f"It takes: {_after_colon(opts)}.")
    if funcs := _claim(view, "functions"):
        lines.append(f"Reuse its pieces: {_after_colon(funcs)}.")
    return lines


def _how(view: CardView) -> list[str]:
    name, facts = PurePosixPath(view.rel_path).name, view.facts
    if view.status == "missing":
        return ["The original is missing. Reconnect the drive or use Reuse notes on its replacement."]
    if note := support_reason(view):
        dirs = PurePosixPath(view.rel_path).parent.parts
        whole = _container(dirs, _ecosystems(dirs))
        return [f"On its own it does little: {name} {note}.",
                f"Use “{whole}” as a whole, or leave it alone." if whole else "Use the folder around it as a whole."]
    if view.kind == "python":
        return _script_how(view, f'To run it: python "{name}"')
    if view.kind == "powershell":
        raw = _claim(view, "parameters")
        params = [p.strip() for p in _after_colon(raw).split(",") if p.strip()] if raw else []
        return _script_how(view, f"To run it: .\\{name}" + "".join(f" -{p} <value>" for p in params))
    if view.kind == "psd":
        size = f"{facts['width']}×{facts['height']}" if "width" in facts else ""
        layers = f"{facts['layers']} layers" if "layers" in facts else ""
        detail = ", ".join(x for x in (size, layers) if x)
        return [f"Open it in Photoshop to keep working{f' ({detail})' if detail else ''}."]
    if view.kind == "image":
        size = f" ({facts['width']}×{facts['height']})" if "width" in facts else ""
        return [f"Use it as a reference or an asset{size}."]
    if view.kind == "archive":
        lines = [f"Extract it to use it; Shelf only looked inside ({facts.get('entries', '?')} files)."]
        return lines + ([f"Start with {facts['readme']}."] if facts.get("readme") else [])
    if view.kind == "installer":
        return ["Shelf did not read this installer, so what it installs is unknown. Check where it came from before running it."]
    if view.kind == "project":
        languages = facts.get("languages") or {}
        main = f", mostly {max(languages, key=languages.get)}" if languages else ""
        lines = [f"Open the folder to carry on: {facts.get('files', view.members)} files{main}."]
        return lines + ([f"Start with {facts['readme']}."] if facts.get("readme") else [])
    if view.kind == "pack":
        return [f"{facts.get('pictures', view.members)} pictures to browse and reuse."]
    if view.kind == "group":
        return [f"{facts.get('scripts', view.children)} loose scripts. Open the folder and pick the one that fits."]
    return ["Open its folder to see it in context."]


def guidance(view: CardView, now: float, siblings: int = 0, linked: int = 0) -> Guidance:
    dirs = PurePosixPath(view.rel_path).parent.parts
    return Guidance(tuple(_why(view, now, siblings, linked)), tuple(_how(view)), _folder(dirs, _ecosystems(dirs)))

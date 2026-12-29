"""Walk an approved folder, decide which cards exist, and read their evidence.

`scan` only reads the disk. `apply_entry` is the single place that writes the catalog, so a worker thread can
produce entries while the thread that owns the store applies them.
"""
from __future__ import annotations

import logging
import os
import posixpath
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from threading import Event
from collections.abc import Iterator

from . import readers
from .grouping import SCRIPT_KINDS, folder_shape, refresh_relations
from .identity import file_key
from .jobs import LocalRunner, Runner
from .model import Claim, Cover, Evidence, Outcome
from .policy import (ARCHIVE_SUFFIXES, DEFAULT_LIMITS, IMAGE_SUFFIXES, OPAQUE_SUFFIXES, POWERSHELL_SUFFIXES,
                     PSD_SUFFIXES, PYTHON_SUFFIXES, Limits, is_excluded_dir, is_excluded_file)
from .privacy import ScanRules, Withholding, rules_for
from .readers import project, tiles
from .reconcile import reconcile
from .store import Store

log = logging.getLogger(__name__)

MAX_MEMBERS = 50_000
SAMPLES = 4
KNOWN = dict[str, tuple[int, int, bool]]


def classify(name: str) -> str | None:
    suffix = Path(name).suffix.lower()
    for kind, suffixes in (("python", PYTHON_SUFFIXES), ("powershell", POWERSHELL_SUFFIXES), ("image", IMAGE_SUFFIXES),
                           ("psd", PSD_SUFFIXES), ("archive", ARCHIVE_SUFFIXES), ("installer", OPAQUE_SUFFIXES)):
        if suffix in suffixes:
            return kind
    return None


@dataclass(frozen=True)
class Member:
    rel: str
    kind: str
    size: int
    mtime_ns: int
    role: str = "file"
    key: str | None = None


@dataclass
class Entry:
    """One card to publish. `evidence` is None when the source is unchanged since it was last read."""

    rel: str
    kind: str
    size: int
    mtime_ns: int
    members: list[Member] | None = None
    parent_rel: str | None = None
    evidence: Evidence | None = None
    key: str | None = None


@dataclass
class ScanReport:
    skipped: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)
    entries: int = 0
    complete: bool = True
    missing: int = 0
    rules: ScanRules = field(default_factory=ScanRules)  # the folder's privacy choices; see privacy.rules_for


def _fresh(known: KNOWN, rel: str, size: int, mtime_ns: int) -> bool:
    seen = known.get(rel)
    return bool(seen and seen[0] == size and seen[1] == mtime_ns and seen[2])


def _listing(path: Path, report: ScanReport) -> tuple[list[os.DirEntry], list[os.DirEntry]]:
    """Files and folders to consider. Links, junctions, dependency folders, temp and secret files stop here."""
    files: list[os.DirEntry] = []
    dirs: list[os.DirEntry] = []
    try:
        with os.scandir(path) as it:
            items = sorted(it, key=lambda e: e.name.lower())
    except OSError as exc:
        report.errors.append(f"{path.name}: {exc.strerror}")
        return files, dirs
    for item in items:
        try:
            if item.is_symlink() or os.path.isjunction(item.path):
                report.skipped["link"] += 1
            elif report.rules.root and report.rules.blocks(_rel(report.rules.root, item.path)):
                report.skipped["excluded by you"] += 1  # stops before any content access
            elif item.is_dir(follow_symlinks=False):
                if is_excluded_dir(item.name):
                    report.skipped["excluded folder"] += 1
                else:
                    dirs.append(item)
            elif item.is_file(follow_symlinks=False):
                if is_excluded_file(item.name):
                    report.skipped["temporary or secret file"] += 1
                else:
                    files.append(item)
        except OSError as exc:
            report.errors.append(f"{item.name}: {exc.strerror}")
    return files, dirs


def _rel(root: Path, path: str | Path) -> str:
    return Path(path).relative_to(root).as_posix()


def _file_entry(item: os.DirEntry, root: Path, known: KNOWN, limits: Limits, runner: Runner,
                parent_rel: str | None = None, force_read: bool = False) -> Entry:
    kind = classify(item.name) or "file"
    st = item.stat(follow_symlinks=False)
    rel = _rel(root, item.path)
    evidence = None
    if force_read or not _fresh(known, rel, st.st_size, st.st_mtime_ns):
        evidence = runner.read(Path(item.path), kind, limits)  # None if the scan was stopped mid-read
    return Entry(rel, kind, st.st_size, st.st_mtime_ns, None, parent_rel, evidence, file_key(item.path))


# ----------------------------------------------------------------------------- projects

def _gather(path: Path, root: Path, report: ScanReport, members: list[Member], nested: list[Path], top: bool) -> None:
    files, dirs = _listing(path, report)
    if not top and project.is_project_dir([f.name for f in files]):
        nested.append(path)  # an independent project inside this one gets its own linked card
        return
    for item in files:
        if len(members) >= MAX_MEMBERS:
            report.skipped["project member limit"] += 1
            continue
        st = item.stat(follow_symlinks=False)
        members.append(Member(_rel(root, item.path), classify(item.name) or "file", st.st_size, st.st_mtime_ns,
                              key=file_key(item.path)))
    for sub in dirs:
        _gather(Path(sub.path), root, report, members, nested, False)


def _project_entries(path: Path, root: Path, known: KNOWN, limits: Limits, report: ScanReport, runner: Runner,
                     parent_rel: str | None = None) -> Iterator[Entry]:
    members: list[Member] = []
    nested: list[Path] = []
    _gather(path, root, report, members, nested, True)
    rel = _rel(root, path)
    size = sum(m.size for m in members)
    mtime = max((m.mtime_ns for m in members), default=0)
    evidence = None
    if not _fresh(known, rel, size, mtime):
        local = [(posixpath.relpath(m.rel, rel), m.size) for m in members]
        evidence = runner.project(path, local, limits)
    yield Entry(rel, "project", size, mtime, members, parent_rel, evidence, file_key(path))
    for sub in nested:
        yield from _project_entries(sub, root, known, limits, report, runner, rel)


# ----------------------------------------------------------------------------- groups and packs

def _group_evidence(name: str, children: list[Entry]) -> Evidence:
    langs = Counter("PowerShell" if c.kind == "powershell" else "Python" for c in children)
    described = [c for c in children if c.evidence and c.evidence.first("purpose")]
    claims = [Claim("fact", f"{len(children)} loose scripts · " + ", ".join(f"{k} {v}" for k, v in langs.most_common()),
                    "directory_listing"),
              Claim("fact", f"{len(described)} of {len(children)} say what they do", "directory_listing")]
    examples = [c.evidence.first("purpose").text for c in described[:SAMPLES - 1]]
    lines = [f"{len(children)} scripts, {len(described)} describe themselves"] + examples
    cover = Cover(tiles.summary_tile(name, lines, "Script group"),
                  "a list of examples taken from what the scripts say about themselves", "Illustration")
    return Evidence("group/1", "ok", tuple(claims), cover, {"kind": "Script group", "scripts": len(children)})


def _group_entries(path: Path, root: Path, scripts: list[os.DirEntry], known: KNOWN, limits: Limits,
                   runner: Runner) -> Iterator[Entry]:
    rel = _rel(root, path)
    stats = [(s, s.stat(follow_symlinks=False)) for s in scripts]
    size = sum(st.st_size for _, st in stats)
    mtime = max(st.st_mtime_ns for _, st in stats)
    changed = not _fresh(known, rel, size, mtime)
    children = [_file_entry(s, root, known, limits, runner, rel, force_read=changed) for s, _ in stats]
    members = [Member(c.rel, c.kind, c.size, c.mtime_ns, "script", c.key) for c in children]
    summarise = changed and not runner.aborted  # a stopped scan must not store a summary of unread children
    evidence = readers.guarded("group/1", lambda: _group_evidence(path.name, children)) if summarise else None
    yield Entry(rel, "group", size, mtime, members, None, evidence, file_key(path))
    yield from children


def _pack_entry(path: Path, root: Path, images: list[os.DirEntry], known: KNOWN, limits: Limits,
                runner: Runner) -> Entry:
    rel = _rel(root, path)
    stats = [(i, i.stat(follow_symlinks=False)) for i in images]
    size, mtime = sum(st.st_size for _, st in stats), max(st.st_mtime_ns for _, st in stats)
    members = [Member(_rel(root, i.path), "image", st.st_size, st.st_mtime_ns, "picture", file_key(i.path))
               for i, st in stats]
    evidence = None if _fresh(known, rel, size, mtime) else runner.pack([Path(i.path) for i in images], limits)
    return Entry(rel, "pack", size, mtime, members, None, evidence, file_key(path))


# ----------------------------------------------------------------------------- the walk

def _walk(path: Path, root: Path, known: KNOWN, cancel: Event | None, limits: Limits, report: ScanReport,
          runner: Runner, top: bool) -> Iterator[Entry]:
    if cancel and cancel.is_set():
        report.complete = False
        return
    files, dirs = _listing(path, report)
    kinds = {f.name: classify(f.name) for f in files}
    shape = folder_shape(list(kinds.values()), project.is_project_dir([f.name for f in files]), top)
    if shape == "project":
        yield from _project_entries(path, root, known, limits, report, runner)
        return

    taken: set[str] = set()
    if shape == "group":
        scripts = [f for f in files if kinds[f.name] in SCRIPT_KINDS]
        yield from _group_entries(path, root, scripts, known, limits, runner)
        taken = {f.name for f in scripts}
    elif shape == "pack":
        pictures = [f for f in files if kinds[f.name] == "image"]
        yield _pack_entry(path, root, pictures, known, limits, runner)
        taken = {f.name for f in pictures}

    for item in files:
        if item.name in taken:
            continue
        if kinds[item.name] is None:
            report.skipped["unsupported file type"] += 1
            continue
        if cancel and cancel.is_set():
            report.complete = False
            return
        yield _file_entry(item, root, known, limits, runner)
    for sub in dirs:
        yield from _walk(Path(sub.path), root, known, cancel, limits, report, runner, False)


def _begin(root: Path, report: ScanReport, runner: Runner | None) -> Runner | None:
    """Apply the folder's privacy choices before anything is read. None means this folder may not be scanned at all."""
    report.rules = replace(report.rules, root=root)
    if report.rules.suppressed:
        report.errors.append("This folder was forgotten. Allow it again before scanning.")
        report.complete = False
        return None
    return Withholding() if report.rules.metadata_only else (runner or LocalRunner())


def scan(root: Path, known: KNOWN, cancel: Event | None = None, limits: Limits = DEFAULT_LIMITS,
         report: ScanReport | None = None, runner: Runner | None = None) -> Iterator[Entry]:
    """Yield cards for everything under `root`. Nothing is opened for execution and no file is modified.

    Readers run through `runner`; the default reads in this process, so pass a `jobs.WorkerRunner` for untrusted files.
    """
    report = report if report is not None else ScanReport()
    runner = _begin(root, report, runner)
    if runner is None:
        return
    for entry in _walk(root, root, known, cancel, limits, report, runner, True):
        report.entries += 1
        yield entry


# ----------------------------------------------------------------------------- the writer

def apply_entry(store: Store, root_id: str, entry: Entry, seen: set[str]) -> Outcome | None:
    """Write one entry in one short transaction. Idempotent: replaying it adds no cards and edits no annotation."""
    base = store.root_base(root_id)
    with store.tx():
        reconcile(store, root_id, base, entry.rel, entry.key, entry.size, entry.mtime_ns)
        file_id, revision = store.observe(root_id, entry.rel, entry.kind, entry.size, entry.mtime_ns, entry.key)
        seen.add(file_id)
        parent_id = store.card_id_for(root_id, entry.parent_rel) if entry.parent_rel else None
        card_id = store.ensure_card(root_id, file_id, entry.kind, parent_id)
        if entry.members is not None:
            ordered = []
            for m in entry.members:
                reconcile(store, root_id, base, m.rel, m.key, m.size, m.mtime_ns)
                member_id, _ = store.observe(root_id, m.rel, m.kind, m.size, m.mtime_ns, m.key)
                seen.add(member_id)
                ordered.append((member_id, m.role))
            store.set_members(card_id, ordered)
        return store.publish(card_id, revision, entry.evidence) if entry.evidence is not None else None


def scan_scope(root: Path, scope: str, known: KNOWN, cancel: Event | None = None, limits: Limits = DEFAULT_LIMITS,
               report: ScanReport | None = None, runner: Runner | None = None) -> Iterator[Entry]:
    """Walk one top-level folder or file of `root`, as `scan` would. The whole top-level folder is walked, because a
    project, script group or picture pack is decided from the folder around a changed file. A scope that no longer
    exists yields nothing: the caller's complete walk of it is what records the absence."""
    report = report if report is not None else ScanReport()
    runner = _begin(root, report, runner)
    if runner is None:
        return
    files, dirs = _listing(root, report)
    wanted = scope.casefold()  # exact spelling wins, so a case-sensitive folder holding "Foo" and "foo" is not confused
    folder = next((d for d in dirs if d.name == scope), None) or next((d for d in dirs if d.name.casefold() == wanted), None)
    if folder is not None:
        for entry in _walk(Path(folder.path), root, known, cancel, limits, report, runner, False):
            report.entries += 1
            yield entry
        return
    item = next((f for f in files if f.name == scope), None) or next((f for f in files if f.name.casefold() == wanted), None)
    if item is None:
        return
    if classify(item.name) is None:
        report.skipped["unsupported file type"] += 1
        return
    report.entries += 1
    yield _file_entry(item, root, known, limits, runner)


def ingest(store: Store, root_id: str, root: Path, cancel: Event | None = None,
           limits: Limits = DEFAULT_LIMITS, runner: Runner | None = None,
           scopes: list[str] | None = None, now: datetime | None = None) -> ScanReport:
    """Scan and write on the calling thread. Stopping midway leaves a consistent catalog that a rescan completes.

    `scopes` limits the walk to those top-level names (what the watcher found changed); `now` is for tests."""
    report = ScanReport(rules=rules_for(store, root_id))
    seen: set[str] = set()
    if scopes is None:
        for entry in scan(root, store.known(root_id), cancel, limits, report, runner):
            apply_entry(store, root_id, entry, seen)
        if cancel and cancel.is_set():
            report.complete = False
        report.missing = store.finish_scan(root_id, seen, report.complete and not report.errors, None, now, report.complete)
        refresh_relations(store)
        return report
    for scope in scopes:
        for entry in scan_scope(root, scope, store.known(root_id), cancel, limits, report, runner):
            apply_entry(store, root_id, entry, seen)
        if cancel and cancel.is_set():
            report.complete = False
            break
        report.missing += store.finish_scan(root_id, seen, report.complete and not report.errors, scope, now)
    refresh_relations(store)
    return report

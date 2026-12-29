"""Pieces of the main window that do not need the window: showing a file in Explorer, the scan worker thread, and the evidence text."""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from threading import Event

from PySide6.QtCore import QThread, Signal

from .. import compose, privacy, scan
from ..jobs import LocalRunner, Runner, WorkerRunner
from ..policy import DEFAULT_LIMITS, Limits

log = logging.getLogger(__name__)
CHANGES_FILES = ("rename", "delete", "write", "copy")


def reveal_in_explorer(path: Path) -> None:
    """Show the original in Explorer. Never launches it."""
    if sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{path}"])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


class ScanThread(QThread):
    """Reads the disk and builds entries. It never touches the catalog."""

    entry = Signal(object)
    finished_scan = Signal(object)

    def __init__(self, root_id: str, root: Path, known: dict, limits: Limits, isolate: bool = True,
                 scopes: tuple[str, ...] | None = None, rules: privacy.ScanRules | None = None) -> None:
        super().__init__()
        self.root_id, self.root, self.known, self.limits, self.scopes = root_id, root, known, limits, scopes
        self.cancel = Event()
        self.report = scan.ScanReport(rules=rules or privacy.ScanRules())  # the folder's privacy choices, read on the UI thread
        # Untrusted files are read in a worker process with time and memory limits; tests may read in-process.
        self.runner: Runner = WorkerRunner() if isolate else LocalRunner()

    def stop(self) -> None:
        """Ask the scan to end now, even if a reader is in the middle of a file."""
        self.cancel.set()
        self.runner.abort()

    def run(self) -> None:
        try:
            walks = ([scan.scan(self.root, self.known, self.cancel, self.limits, self.report, self.runner)]
                     if self.scopes is None else
                     [scan.scan_scope(self.root, s, self.known, self.cancel, self.limits, self.report, self.runner)
                      for s in self.scopes])
            for walk in walks:
                for item in walk:
                    self.entry.emit(item)
        except Exception:  # noqa: BLE001 - report it; never leave the UI waiting
            log.exception("scan stopped unexpectedly")
            self.report.errors.append("The scan stopped unexpectedly.")
            self.report.complete = False
        finally:
            self.runner.close()
        self.finished_scan.emit(self.report)


def evidence_text(view: compose.CardView) -> str:
    lines = [view.title, "", f"Reader: {view.reader or 'none yet'}    Result: {view.outcome}",
             f"File revision: {view.file_revision}" + ("    (preview is being refreshed)" if view.cover_stale else ""),
             f"Title: {view.title_why}", f"Cover: {view.cover_why}" + (f" [{view.cover_label}]" if view.cover_label else ""),
             f"Original: {view.abs_path}", ""]
    source: list[str] = []
    if view.kind in ("python", "powershell") and view.abs_path.is_file():
        try:
            with view.abs_path.open("rb") as handle:
                source = handle.read(DEFAULT_LIMITS.text_bytes).decode("utf-8", "replace").splitlines()
        except OSError:
            source = []
    lines.append("What the reader found:" if view.claims else "The reader found no claims it can defend.")
    for claim in view.claims:
        place = f", line {claim.line}" if claim.line else ""
        flag = "   <- can change files" if claim.field == "operation" and any(w in claim.text.lower() for w in CHANGES_FILES) else ""
        lines.append(f"  [{claim.basis}{place}] {claim.text}{flag}")
        if claim.line and 0 < claim.line <= len(source):
            lines.append(f"      {claim.line:>4} | {source[claim.line - 1][:160]}")
    if view.warnings:
        lines += ["", "Limits and warnings:"] + [f"  {w}" for w in view.warnings]
    return "\n".join(lines)

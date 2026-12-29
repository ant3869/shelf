"""Keep the catalog true while folders change. Events only say "look here"; a scan decides what is real.

Pieces, all free of Qt so they can be replayed in tests with fake clocks:
  RootWatcher  - the OS file-change feed for one approved folder, in a bounded queue (overflow means "do a full check").
  Settler      - waits for a burst of events to go quiet and for the files to stop changing, then names the top-level
                 folders or files to re-walk. Locked files are retried at 2, 5, 15 and 60 seconds.
  WatchManager - owns one of each per watched folder and decides what work is due: a scoped re-walk, or a full check
                 (on start, after the PC sleeps or watching resumes, when events were lost, and every 24 hours).

A file is only marked missing after two complete walks at least a minute apart (see Store.finish_scan), so a missed or
odd event can never hide a card.
"""
from __future__ import annotations

import logging
import queue
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from collections.abc import Callable

from .policy import (MISSING_CONFIRM_SECONDS, WATCH_COALESCE_SECONDS, WATCH_FULL_CHECK_SECONDS, WATCH_QUEUE_MAX,
                     WATCH_RETRY_SECONDS, WATCH_SAMPLE_FILES, WATCH_SLEEP_GAP_SECONDS, WATCH_STABLE_GAP_SECONDS,
                     is_excluded_dir, is_excluded_file)

log = logging.getLogger(__name__)

LOCKED = "locked"
RESTART_WATCHER_SECONDS = 30.0
Sample = tuple[int, int] | str | None  # (size, mtime_ns), LOCKED, or None when the file is gone


def sample_file(path: Path) -> Sample:
    """Size and time if the file can be opened for reading; a writer that holds it exclusively makes this LOCKED."""
    try:
        st = path.lstat()
        with path.open("rb"):
            pass
    except FileNotFoundError:
        return None
    except OSError:
        return LOCKED
    return st.st_size, st.st_mtime_ns


@dataclass
class _Pending:
    name: str
    last_event: float
    check_at: float
    files: set[str] = field(default_factory=set)
    first: dict[str, Sample] | None = None
    attempt: int = 0


class Settler:
    """Turns a stream of "this path changed" into "this top-level name is safe to re-walk"."""

    def __init__(self, root: Path, clock: Callable[[], float] = time.monotonic,
                 sampler: Callable[[Path], Sample] = sample_file) -> None:
        self._root, self._clock, self._sampler = root, clock, sampler
        self._pending: dict[str, _Pending] = {}

    def note(self, rel: str, is_dir: bool = False) -> None:
        scope = rel.split("/", 1)[0]
        if not scope:
            return
        now = self._clock()
        # Windows names are case-insensitive: "Foo" and "foo" are one folder, so they are one pending item.
        pending = self._pending.setdefault(scope.casefold(), _Pending(scope, now, now + WATCH_COALESCE_SECONDS))
        pending.last_event, pending.check_at = now, now + WATCH_COALESCE_SECONDS
        pending.first, pending.attempt = None, 0  # new activity: start settling again
        if not is_dir and len(pending.files) < WATCH_SAMPLE_FILES:
            pending.files.add(rel)

    def clear(self) -> None:
        self._pending.clear()

    def pending(self) -> int:
        return len(self._pending)

    def ready(self) -> list[str]:
        """Top-level names whose burst has ended and whose files are stable and readable."""
        now, out = self._clock(), []
        for scope, item in list(self._pending.items()):
            if now < item.check_at:
                continue
            samples = {rel: self._sampler(self._root / rel) for rel in sorted(item.files)}
            locked = {rel for rel, s in samples.items() if s == LOCKED}
            if locked and item.attempt < len(WATCH_RETRY_SECONDS):
                item.check_at, item.first = now + WATCH_RETRY_SECONDS[item.attempt], None
                item.attempt += 1
                continue
            if locked:  # still locked after the last retry: scan the rest; the scan records this file as unreadable
                item.files -= locked  # and the next scan that sees it change tries it again
                samples = {rel: s for rel, s in samples.items() if rel not in locked}
            if not samples or item.first == samples:
                out.append(item.name)
                del self._pending[scope]
            else:
                item.first, item.check_at = samples, now + WATCH_STABLE_GAP_SECONDS
        return out


class RootWatcher:
    """The OS change feed for one folder. Runs on watchdog's thread; the app drains it on its own."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.events: queue.Queue[tuple[str, bool]] = queue.Queue(WATCH_QUEUE_MAX)
        self.overflowed = Event()
        self._observer = None

    def start(self) -> None:
        from watchdog.events import FileSystemEventHandler  # imported late: tests of the engine need no OS watcher
        from watchdog.observers import Observer

        owner = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event) -> None:  # noqa: ANN001 - watchdog's event type
                if event.event_type in ("opened", "closed_no_write"):
                    return
                owner.push(event.src_path, event.is_directory)
                dest = getattr(event, "dest_path", "")
                if dest:
                    owner.push(dest, event.is_directory)

        observer = Observer()
        observer.schedule(Handler(), str(self.root), recursive=True)
        observer.start()
        self._observer = observer

    def stop(self) -> None:
        observer, self._observer = self._observer, None
        if observer is not None:
            observer.stop()
            observer.join(timeout=5)

    def alive(self) -> bool:
        return self._observer is not None and self._observer.is_alive()

    def push(self, path: str | bytes, is_dir: bool) -> None:
        """Queue one changed path (as a posix path relative to the folder). Never blocks the OS thread."""
        try:
            rel = Path(str(path, "utf-8", "replace") if isinstance(path, bytes) else path).relative_to(self.root).as_posix()
        except ValueError:
            return  # outside the folder
        parts = [p for p in rel.split("/") if p and p != "."]
        if not parts or ".." in parts or any(is_excluded_dir(p) for p in parts[:-1]) or (
                is_excluded_dir(parts[-1]) if is_dir else is_excluded_file(parts[-1])):
            return
        try:
            self.events.put_nowait(("/".join(parts), is_dir))
        except queue.Full:
            self.overflowed.set()  # events were lost: the manager will schedule a full check

    def drain(self) -> tuple[list[tuple[str, bool]], bool]:
        items: list[tuple[str, bool]] = []
        while True:
            try:
                items.append(self.events.get_nowait())
            except queue.Empty:
                break
        lost = self.overflowed.is_set()
        if lost:
            self.overflowed.clear()  # not cleared unconditionally: a set() between the check and the clear would be lost
        return items, lost


@dataclass(frozen=True)
class Work:
    """Something to re-walk: the named top-level folders or files, or the whole folder when `scopes` is None."""

    root_id: str
    scopes: tuple[str, ...] | None


@dataclass
class _Watched:
    watcher: RootWatcher
    settler: Settler
    full_pending: bool = True  # a check right after start-up finds what changed while nothing was watching
    next_full: float = 0.0
    confirm_at: float | None = None
    restart_at: float = 0.0


class WatchManager:
    def __init__(self, clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 watcher_factory: Callable[[Path], RootWatcher] = RootWatcher,
                 sampler: Callable[[Path], Sample] = sample_file) -> None:
        self._clock, self._wall, self._factory, self._sampler = clock, wall, watcher_factory, sampler
        self._roots: dict[str, _Watched] = {}
        self.paused = False
        self._last = (clock(), wall())

    def watching(self) -> list[str]:
        return list(self._roots)

    def watch(self, root_id: str, path: Path) -> None:
        if root_id in self._roots:
            return
        watcher = self._factory(path)
        try:
            watcher.start()
        except Exception:  # noqa: BLE001 - e.g. the folder is gone; the retry in tick() will try again
            log.warning("could not start watching %s", path.name, exc_info=True)
        self._roots[root_id] = _Watched(watcher, Settler(path, self._clock, self._sampler),
                                        next_full=self._clock() + WATCH_FULL_CHECK_SECONDS)

    def unwatch(self, root_id: str) -> None:
        entry = self._roots.pop(root_id, None)
        if entry is not None:
            entry.watcher.stop()

    def shutdown(self) -> None:
        for root_id in list(self._roots):
            self.unwatch(root_id)

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        """Changes made while paused were dropped, so every folder gets a full check."""
        self.paused = False
        for entry in self._roots.values():
            entry.full_pending = True

    def request_full(self, root_id: str) -> None:
        if root_id in self._roots:
            self._roots[root_id].full_pending = True

    def scan_finished(self, root_id: str, pending_gone: int, complete: bool = True) -> None:
        """Files one walk missed need a second complete walk a minute later before they are marked missing.
        An incomplete walk (stopped, or a folder could not be read) arms nothing: it would only repeat forever."""
        entry = self._roots.get(root_id)
        if entry is not None:
            entry.confirm_at = self._clock() + MISSING_CONFIRM_SECONDS + 5 if pending_gone and complete else None

    def tick(self) -> list[Work]:
        """Call every second or so. Returns the work that is due now."""
        now, wall = self._clock(), self._wall()
        # Ticks come every second, so a long gap on either clock means the process was suspended (the monotonic clock may
        # keep counting through sleep on some systems, so the wall clock alone is not trusted to differ).
        slept = max(wall - self._last[1], now - self._last[0]) > WATCH_SLEEP_GAP_SECONDS
        self._last = (now, wall)
        work: list[Work] = []
        for root_id, entry in self._roots.items():
            events, lost = entry.watcher.drain()
            if self.paused:
                continue
            if lost or slept:
                entry.full_pending = True
            if not entry.watcher.alive() and now >= entry.restart_at:
                entry.restart_at = now + RESTART_WATCHER_SECONDS
                entry.watcher.stop()
                try:
                    entry.watcher.start()
                    entry.full_pending = True  # events may have been lost while it was down
                except Exception:  # noqa: BLE001
                    log.warning("watching %s could not restart", entry.watcher.root.name)
            for rel, is_dir in events:
                entry.settler.note(rel, is_dir)
            if entry.confirm_at is not None and now >= entry.confirm_at or now >= entry.next_full:
                entry.full_pending = True
            if entry.full_pending:
                entry.full_pending, entry.confirm_at = False, None
                entry.next_full = now + WATCH_FULL_CHECK_SECONDS
                entry.settler.clear()  # a full check covers everything noted so far
                work.append(Work(root_id, None))
                continue
            scopes = entry.settler.ready()
            if scopes:
                work.append(Work(root_id, tuple(scopes)))
        return work

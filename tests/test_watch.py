"""Ticket B3: watch and repair. Bursts, half-written files, locks, lost events, sleep, pause and restart are replayed
with fake clocks and synthetic folders, and the repaired catalog is compared with a clean inventory of the same tree."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event

import pytest

from shelf_app import policy, scan
from shelf_app.store import SCHEMA_VERSION, Store
from shelf_app.watch import LOCKED, RootWatcher, Settler, WatchManager, Work, sample_file

from conftest import card_of


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.wall = 1_700_000_000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float, sleeping: bool = False) -> None:
        self.t += seconds
        self.wall += seconds + (3600 if sleeping else 0)  # a sleeping PC stops the monotonic clock but not the wall clock


class FakeWatcher(RootWatcher):
    """No OS feed: the test pushes events itself."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.running = False

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False

    def alive(self) -> bool:
        return self.running


def make_manager(clock: Clock, sampler=sample_file) -> WatchManager:
    return WatchManager(clock, lambda: clock.wall, FakeWatcher, sampler)


def snapshot(store: Store) -> set[tuple[str, str, int]]:
    return {(c.rel_path, c.kind, c.size) for c in store.cards() if c.status == "present"}


def clean_inventory(tmp_path: Path, root: Path) -> set[tuple[str, str, int]]:
    """What a brand-new catalog finds in the same tree: the independent answer the repaired one must match."""
    fresh = Store.open(tmp_path / "fresh" / "catalog.sqlite3")
    try:
        scan.ingest(fresh, fresh.add_root(root), root)
        return snapshot(fresh)
    finally:
        fresh.close()


def later(seconds: int = 61) -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


# ----------------------------------------------------------------------------- the settler

def test_a_burst_of_events_becomes_one_scan_after_it_goes_quiet(tmp_path):
    clock = Clock()
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.py").write_text("print(1)", encoding="utf-8")
    settler = Settler(tmp_path, clock)
    for _ in range(200):
        settler.note("a/x.py")
        clock.advance(0.01)
    assert settler.ready() == []  # still inside the coalescing window
    clock.advance(policy.WATCH_COALESCE_SECONDS)
    assert settler.ready() == []  # first stable sample taken
    clock.advance(policy.WATCH_STABLE_GAP_SECONDS)
    assert settler.ready() == ["a"] and settler.pending() == 0


def test_a_file_still_being_written_is_not_scanned_until_it_stops_growing(tmp_path):
    clock, size = Clock(), [10]
    settler = Settler(tmp_path, clock, lambda _p: (size[0], 1))
    settler.note("big.psd")
    clock.advance(2)
    assert settler.ready() == []
    for _ in range(3):  # grows between every sample
        size[0] += 1
        clock.advance(1.1)
        assert settler.ready() == []
    clock.advance(1.1)
    assert settler.ready() == ["big.psd"]


def test_a_locked_file_is_retried_at_2_5_15_and_60_seconds_then_scanned_when_free(tmp_path):
    clock, state, tried = Clock(), [LOCKED], []

    def sampler(_path):
        tried.append(clock.t)
        return state[0]

    settler = Settler(tmp_path, clock, sampler)
    settler.note("doc.psd")
    noted = clock.t
    for _ in range(int((policy.WATCH_COALESCE_SECONDS + 2 + 5 + 15 + 60 + 1) * 10)):
        settler.ready()
        clock.advance(0.1)
    gaps = [round(b - a) for a, b in zip(tried, tried[1:])]
    assert gaps == [2, 5, 15, 60] and round(tried[0] - noted, 1) == policy.WATCH_COALESCE_SECONDS

    clock2, state[0], tried[:] = Clock(), (5, 5), []  # a file that frees up during the ladder is scanned normally
    free = Settler(tmp_path, clock2, lambda _p: LOCKED if clock2.t < 1004 else (5, 5))
    free.note("doc.psd")
    got = []
    for _ in range(100):
        got += free.ready()
        clock2.advance(0.1)
    assert got == ["doc.psd"]


def test_a_file_that_stays_locked_does_not_hold_back_the_rest_of_its_folder(tmp_path):
    clock = Clock()
    settler = Settler(tmp_path, clock, lambda p: LOCKED if p.name == "held.psd" else (1, 1))
    for name in ("held.psd", "a.py", "b.py"):
        settler.note(f"proj/{name}")
    released = []
    for _ in range(1000):
        released += settler.ready()
        clock.advance(0.1)
    assert released == ["proj"] and settler.pending() == 0  # scanned once the retries ran out; the scan marks held.psd unreadable


def test_names_that_differ_only_in_case_are_one_pending_folder(tmp_path):
    clock = Clock()
    settler = Settler(tmp_path, clock, lambda _p: (1, 1))
    settler.note("Foo/a.py")
    settler.note("foo/b.py")
    assert settler.pending() == 1
    clock.advance(1.6)
    settler.ready()
    clock.advance(1.1)
    assert settler.ready() == ["Foo"]


def test_new_activity_restarts_settling(tmp_path):
    clock = Clock()
    settler = Settler(tmp_path, clock, lambda _p: (1, 1))
    settler.note("a/x.py")
    clock.advance(1.4)
    settler.note("a/y.py")
    clock.advance(1.4)
    assert settler.ready() == []
    clock.advance(0.2)
    settler.ready()
    clock.advance(1.1)
    assert settler.ready() == ["a"]


def test_a_deleted_file_settles_immediately_as_gone(tmp_path):
    clock = Clock()
    settler = Settler(tmp_path, clock)
    settler.note("gone/x.py")
    clock.advance(2)
    settler.ready()
    clock.advance(1.1)
    assert settler.ready() == ["gone"]


# ----------------------------------------------------------------------------- the OS feed

def test_events_inside_dependency_folders_and_temp_files_are_ignored(tmp_path):
    watcher = RootWatcher(tmp_path)
    for name, is_dir in (("proj/node_modules/x/y.js", False), ("proj/.git/index", False), ("notes.tmp", False),
                         ("proj/src/app.py", False), ("proj/src", True)):
        watcher.push(str(tmp_path / name), is_dir)
    watcher.push(str(tmp_path.parent / "elsewhere.py"), False)
    events, lost = watcher.drain()
    assert events == [("proj/src/app.py", False), ("proj/src", True)] and not lost


def test_queue_overflow_is_reported_not_blocked_on(tmp_path, monkeypatch):
    monkeypatch.setattr("shelf_app.watch.WATCH_QUEUE_MAX", 3)
    watcher = RootWatcher(tmp_path)
    started = time.monotonic()
    for i in range(10):
        watcher.push(str(tmp_path / f"f{i}.py"), False)
    assert time.monotonic() - started < 1
    events, lost = watcher.drain()
    assert len(events) == 3 and lost
    assert watcher.drain() == ([], False)


def test_the_real_os_feed_reports_a_new_file(tmp_path):
    watcher = RootWatcher(tmp_path)
    watcher.start()
    try:
        (tmp_path / "hello.py").write_text("print(1)", encoding="utf-8")
        deadline, seen = time.monotonic() + 10, []
        while time.monotonic() < deadline and "hello.py" not in {rel for rel, _ in seen}:
            seen += watcher.drain()[0]
            time.sleep(0.05)
        assert "hello.py" in {rel for rel, _ in seen}
        assert watcher.alive()
    finally:
        watcher.stop()
    assert not watcher.alive()


# ----------------------------------------------------------------------------- the manager

def test_start_sleep_overflow_and_the_daily_check_each_ask_for_a_full_check(tmp_path):
    clock = Clock()
    manager = make_manager(clock)
    manager.watch("r", tmp_path)
    assert manager.tick() == [Work("r", None)]  # start-up
    assert manager.tick() == []
    clock.advance(5, sleeping=True)  # the PC slept
    assert manager.tick() == [Work("r", None)]
    manager._roots["r"].watcher.overflowed.set()  # events were lost
    assert manager.tick() == [Work("r", None)]
    clock.advance(policy.WATCH_FULL_CHECK_SECONDS + 1)
    assert manager.tick() == [Work("r", None)]
    assert manager.tick() == []


def test_a_long_gap_on_either_clock_means_the_pc_slept(tmp_path):
    clock = Clock()
    manager = make_manager(clock)
    manager.watch("r", tmp_path)
    manager.tick()
    clock.t += 100  # only the monotonic clock jumped: it kept counting, then the process was suspended
    assert manager.tick() == [Work("r", None)]
    clock.wall += 100
    assert manager.tick() == [Work("r", None)]


def test_a_stopped_or_failed_scan_does_not_schedule_an_endless_follow_up(tmp_path):
    clock = Clock()
    manager = make_manager(clock)
    manager.watch("r", tmp_path)
    manager.tick()
    manager.scan_finished("r", pending_gone=3, complete=False)
    for _ in range(600):  # ticks arrive every second, as the real timer fires them
        clock.advance(1)
        assert manager.tick() == []
    manager.scan_finished("r", pending_gone=3, complete=True)
    due = []
    for _ in range(70):
        clock.advance(1)
        due += manager.tick()
    assert due == [Work("r", None)]


def test_paths_that_climb_out_of_the_folder_are_ignored(tmp_path):
    watcher = RootWatcher(tmp_path)
    watcher.push(str(tmp_path / ".." / "x.py"), False)
    watcher.push(str(tmp_path / "a" / ".." / ".." / "y.py"), False)
    assert watcher.drain() == ([], False)


def test_pause_drops_events_and_resume_checks_everything(tmp_path):
    clock = Clock()
    manager = make_manager(clock)
    manager.watch("r", tmp_path)
    manager.tick()
    manager.pause()
    manager._roots["r"].watcher.push(str(tmp_path / "x.py"), False)
    clock.advance(10)
    assert manager.tick() == []
    assert manager._roots["r"].settler.pending() == 0  # dropped, not queued for later
    manager.resume()
    assert manager.tick() == [Work("r", None)]


def test_restarting_the_app_checks_again_and_a_dead_watcher_is_restarted(tmp_path):
    clock = Clock()
    manager = make_manager(clock)
    manager.watch("r", tmp_path)
    manager.tick()
    manager._roots["r"].watcher.running = False  # the OS feed died
    clock.advance(1)
    assert manager.tick() == [Work("r", None)] and manager._roots["r"].watcher.running
    manager.shutdown()
    assert manager.watching() == []
    second = make_manager(clock)  # app restart
    second.watch("r", tmp_path)
    assert second.tick() == [Work("r", None)]


def test_changed_folders_are_named_and_a_full_check_covers_them(tmp_path):
    clock = Clock()
    (tmp_path / "a").mkdir()
    manager = make_manager(clock, lambda _p: (1, 1))
    manager.watch("r", tmp_path)
    manager.tick()
    manager._roots["r"].watcher.push(str(tmp_path / "a" / "x.py"), False)
    manager._roots["r"].watcher.push(str(tmp_path / "top.py"), False)
    manager.tick()
    for _ in range(6):
        clock.advance(1)
        due = manager.tick()
        if due:
            break
    assert due == [Work("r", ("a", "top.py"))] or due == [Work("r", ("top.py", "a"))]


def test_files_one_walk_missed_get_a_second_walk_after_a_minute(tmp_path):
    clock = Clock()
    manager = make_manager(clock)
    manager.watch("r", tmp_path)
    manager.tick()
    manager.scan_finished("r", pending_gone=2)
    clock.advance(30)
    assert manager.tick() == []
    clock.advance(40)
    assert manager.tick() == [Work("r", None)]


# ----------------------------------------------------------------------------- repair against the catalog

def test_a_new_file_with_no_event_is_found_by_the_full_check(scanned, tmp_path):
    store, root_id, root, _ = scanned
    (root / "Downloads" / "late.py").write_text('"""Appeared without any event."""\n', encoding="utf-8")
    scan.ingest(store, root_id, root)
    assert snapshot(store) == clean_inventory(tmp_path, root)
    assert card_of(store, "Downloads/late.py")


def test_a_deleted_file_is_hidden_only_after_a_second_walk_a_minute_later(scanned):
    store, root_id, root, _ = scanned
    (root / "Downloads" / "whatever.py").unlink()
    first = scan.ingest(store, root_id, root, scopes=["Downloads"])
    assert first.missing == 0 and card_of(store, "Downloads/whatever.py").status == "present"
    assert store.pending_gone(root_id) == 1
    soon = scan.ingest(store, root_id, root, scopes=["Downloads"], now=later(30))
    assert soon.missing == 0
    second = scan.ingest(store, root_id, root, scopes=["Downloads"], now=later(61))
    assert second.missing == 1 and card_of(store, "Downloads/whatever.py").status == "missing"
    assert store.pending_gone(root_id) == 0


def test_a_file_that_comes_back_before_confirmation_is_never_marked_missing(scanned):
    store, root_id, root, _ = scanned
    path = root / "Downloads" / "whatever.py"
    saved = path.read_bytes()
    path.unlink()
    scan.ingest(store, root_id, root)
    path.write_bytes(saved)  # an editor's save-by-replace
    report = scan.ingest(store, root_id, root, now=later())
    assert report.missing == 0 and store.pending_gone(root_id) == 0
    assert card_of(store, "Downloads/whatever.py").status == "present"


def test_a_scoped_walk_never_hides_files_outside_its_scope(scanned):
    store, root_id, root, _ = scanned
    before = snapshot(store)
    scan.ingest(store, root_id, root, scopes=["Experiments"])
    scan.ingest(store, root_id, root, scopes=["Experiments"], now=later())
    assert snapshot(store) == before


def test_a_move_between_folders_keeps_the_card_and_notes(scanned):
    store, root_id, root, _ = scanned
    card = card_of(store, "Downloads/whatever.py")
    assert store.edit(card.id, card.annotation.edit_version, {"note": "mine"}).ok
    (root / "Downloads" / "whatever.py").rename(root / "Experiments" / "whatever.py")
    scan.ingest(store, root_id, root, scopes=["Experiments"])
    scan.ingest(store, root_id, root, scopes=["Downloads"], now=later())
    moved = card_of(store, "Experiments/whatever.py")
    assert moved.id == card.id and moved.annotation.note == "mine"


def test_a_new_top_level_file_is_scanned_on_its_own(scanned):
    store, root_id, root, _ = scanned
    (root / "fresh.py").write_text('"""Fresh."""\n', encoding="utf-8")
    report = scan.ingest(store, root_id, root, scopes=["fresh.py"])
    assert report.entries == 1 and card_of(store, "fresh.py")


def test_an_interrupted_import_is_repaired_by_the_next_check(collection, store, tmp_path):
    root_id = store.add_root(collection)
    stop = Event()
    seen: set[str] = set()
    for i, entry in enumerate(scan.scan(collection, store.known(root_id), stop)):
        scan.apply_entry(store, root_id, entry, seen)
        if i == 4:
            stop.set()
    assert 0 < len(store.cards()) < 16
    (collection / "Downloads" / "added_meanwhile.py").write_text('"""Added during the gap."""\n', encoding="utf-8")
    scan.ingest(store, root_id, collection)
    assert snapshot(store) == clean_inventory(tmp_path, collection)


def test_after_a_messy_afternoon_the_catalog_matches_a_clean_inventory(scanned, tmp_path):
    store, root_id, root, _ = scanned
    downloads, experiments = root / "Downloads", root / "Experiments"
    (downloads / "new_tool.py").write_text('"""A new tool."""\n', encoding="utf-8")  # created
    (downloads / "trial.ps1").write_text("# Notes\nGet-ChildItem\n", encoding="utf-8")  # modified
    (downloads / "whatever.py").rename(experiments / "renamed.py")  # moved across folders
    (experiments / "Weekend scripts").rename(experiments / "Weekend scripts v2")  # folder renamed
    for name in ("setup 2.1.exe", "setup_2.1.exe"):  # whichever spelling the demo used is removed
        (downloads / name).unlink(missing_ok=True)
    scan.ingest(store, root_id, root, scopes=["Downloads", "Experiments"])  # what the watcher would send
    scan.ingest(store, root_id, root, scopes=["Downloads", "Experiments"], now=later(61))  # the confirming walk
    scan.ingest(store, root_id, root, now=later(125))  # a later full reconcile
    assert snapshot(store) == clean_inventory(tmp_path, root)


# ----------------------------------------------------------------------------- the owner's choices

def test_watching_is_opt_in_and_remembered(scanned):
    store, root_id, _root, _ = scanned
    assert not store.roots()[0]["watch"]
    store.set_watch(root_id, True)
    assert store.roots()[0]["watch"]
    store.set_watch(root_id, False)
    assert not store.roots()[0]["watch"]


def test_the_tray_choice_is_remembered(store):
    assert store.setting("keep_watching_in_tray") == ""
    store.set_setting("keep_watching_in_tray", "1")
    store.set_setting("keep_watching_in_tray", "0")
    assert store.setting("keep_watching_in_tray") == "0"


@pytest.mark.parametrize("old", (1, 2))
def test_older_catalogs_upgrade_to_watching(tmp_path, old):
    import sqlite3
    from importlib import resources

    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    for step in range(1, old + 1):
        conn.executescript(resources.files("shelf_app").joinpath(f"migrations/{step:03d}.sql").read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    store = Store.open(path)
    try:
        assert store.conn.execute("SELECT version FROM schema_info").fetchone()[0] == SCHEMA_VERSION
        assert store.setting("x", "d") == "d"
    finally:
        store.close()

"""Ticket B1: every way a reader can go wrong ends in a clear state, and the next file still renders.

These tests start real worker processes. The crash, hang, garbage and allocation switches exist only when the parent
sets SHELF_WORKER_TEST, which the app never does.
"""
from __future__ import annotations

import base64
import dataclasses
import io
import json
import queue
import struct
import sys
import threading
import time
import types

import pytest

from shelf_app import jobs, readers, scan
from shelf_app.jobs import LocalRunner, WorkerRunner
from shelf_app.model import PNG_SIGNATURE, Evidence
from shelf_app.policy import DEFAULT_LIMITS, GIB, MIB, Limits
from shelf_app.store import Store

HOOKS = {"SHELF_WORKER_TEST": "1"}


@pytest.fixture(scope="module")
def runner():
    r = WorkerRunner(env=HOOKS)  # the real 1 GiB cap: a PSD read needs more than 512 MiB
    yield r
    r.close()


def hook(runner: WorkerRunner, op: str, timeout: float = 20, **fields):
    req = {"op": op, "limits": dataclasses.asdict(DEFAULT_LIMITS), **fields}
    return runner.submit(req, "test/1", timeout)


def test_worker_answers_exactly_like_the_in_process_reader(runner, collection):
    for rel, kind in (("Downloads/whatever.py", "python"), ("Downloads/trial.ps1", "powershell"),
                      ("Downloads/Untitled-7.psd", "psd"), ("Downloads/portable_x64.zip", "archive")):
        local = readers.read(collection / rel, kind, DEFAULT_LIMITS)
        remote = runner.read(collection / rel, kind, DEFAULT_LIMITS)
        assert (remote.reader, remote.outcome, remote.to_json()) == (local.reader, local.outcome, local.to_json())
        assert (remote.cover.png if remote.cover else None) == (local.cover.png if local.cover else None)


def test_over_budget_image_is_a_clear_state_and_the_next_file_renders(runner, collection):
    icon = collection / "Experiments" / "LED clock build" / "assets" / "icon.png"
    over = runner.read(icon, "image", Limits(image_pixels=100))
    assert over.outcome == "over_budget" and over.warnings
    assert runner.read(collection / "Downloads" / "whatever.py", "python", DEFAULT_LIMITS).outcome == "ok"


def test_a_hung_reader_is_stopped_and_the_next_file_renders(runner, collection):
    started = time.perf_counter()
    result = hook(runner, "test_hang", timeout=0.5)
    assert result.outcome == "timeout" and "0.5 seconds" in result.warnings[0]
    assert time.perf_counter() - started < 15
    assert runner.read(collection / "Downloads" / "whatever.py", "python", DEFAULT_LIMITS).outcome == "ok"


def test_one_crash_is_retried_in_a_fresh_worker(runner, tmp_path):
    assert hook(runner, "test_crash_once", path=str(tmp_path / "marker")).outcome == "ok"


def test_a_file_that_crashes_the_reader_twice_is_quarantined(runner, collection):
    result = hook(runner, "test_crash")
    assert result.outcome == "quarantined" and "not be read again" in result.warnings[0]
    assert runner.read(collection / "Downloads" / "whatever.py", "python", DEFAULT_LIMITS).outcome == "ok"


def test_a_malformed_reply_is_treated_like_a_crash(runner):
    assert hook(runner, "test_garbage").outcome == "quarantined"


@pytest.mark.skipif(sys.platform != "win32", reason="the memory cap is a Windows Job Object")
def test_the_memory_cap_is_enforced(runner):
    assert hook(runner, "test_alloc", bytes=1 * MIB).outcome == "ok"
    assert hook(runner, "test_alloc", bytes=2 * GIB).outcome == "over_budget"


def test_an_unknown_request_is_an_error_not_a_crash(runner):
    assert hook(runner, "no_such_op").outcome == "unreadable"


def test_test_switches_are_off_unless_the_parent_enables_them(collection):
    plain = WorkerRunner()
    try:
        assert hook(plain, "test_hang", timeout=20).outcome == "unreadable"  # refused at once, not hung
    finally:
        plain.close()


def test_stopping_a_scan_ends_a_hung_read_and_the_worker_process():
    stopper = WorkerRunner(env=HOOKS)
    hook(stopper, "test_alloc", bytes=1)  # start the worker
    proc = stopper._proc
    threading.Timer(0.4, stopper.abort).start()
    started = time.perf_counter()
    assert hook(stopper, "test_hang", timeout=60) is None
    assert time.perf_counter() - started < 10
    assert proc.poll() is not None


def _wire(**changes):
    good = {"reader": "x/1", "outcome": "ok", "cover": None, "cover_source": None, "cover_label": None,
            "json": json.dumps({"claims": [{"field": "title", "text": "T", "basis": "b", "line": None}],
                                "facts": {"width": 3}, "warnings": []})}
    return {**good, **changes}


def _png(width, height):
    return base64.b64encode(PNG_SIGNATURE + b"\x00\x00\x00\rIHDR" + struct.pack(">II", width, height) + b"\x00" * 20).decode()


@pytest.mark.parametrize("bad", [
    _wire(outcome="exploded"),
    _wire(json=json.dumps({"claims": [{"field": "title", "text": 5, "basis": "b", "line": None}], "facts": {}, "warnings": []})),
    _wire(json=json.dumps({"claims": [], "facts": ["w"], "warnings": []})),
    _wire(json=json.dumps({"claims": [], "facts": {}, "warnings": "abc"})),
    _wire(json=json.dumps({"claims": [{"field": "t", "text": "x" * 5000, "basis": "b", "line": None}], "facts": {}, "warnings": []})),
    _wire(cover="bm90IGEgcG5n", cover_source="s"),
    _wire(cover=_png(99999, 10), cover_source="s"),
    _wire(cover=_png(10, 10), cover_source="s", cover_label="Genuine"),
    ["not", "an", "object"],
])
def test_a_hostile_reply_is_rejected_before_it_reaches_the_catalog(bad):
    with pytest.raises(ValueError):
        Evidence.from_wire(bad)


def test_a_well_formed_reply_is_accepted():
    ev = Evidence.from_wire(_wire(cover=_png(64, 64), cover_source="s", cover_label="Illustration"))
    assert ev.claims[0].text == "T" and ev.cover.label == "Illustration"


def test_a_reply_that_breaks_the_json_parser_is_a_failed_read_not_a_dead_scan():
    lines = queue.Queue()
    lines.put(b"[" * 200_000 + b"\n")
    proc = types.SimpleNamespace(stdin=io.BytesIO())
    assert WorkerRunner._exchange(proc, lines, {"op": "read"}, 1) == ("crash", None)


def test_a_worker_that_cannot_start_fails_fast_for_the_rest_of_the_scan(monkeypatch, collection):
    monkeypatch.setattr(jobs.sys, "executable", str(collection / "no-such-python.exe"))
    broken = WorkerRunner()
    started = time.perf_counter()
    first = broken.read(collection / "Downloads" / "whatever.py", "python", DEFAULT_LIMITS)
    second = broken.read(collection / "Downloads" / "whatever.py", "python", DEFAULT_LIMITS)
    assert first.outcome == second.outcome == "unreadable" and "could not start" in second.warnings[0]
    assert broken._broken and time.perf_counter() - started < 5


def test_a_timed_out_read_is_tried_again_on_the_next_scan(scanned):
    store, root_id, _, _ = scanned
    store.conn.execute("UPDATE evidence SET outcome='timeout'")
    assert not any(current for _, _, current in store.known(root_id).values())


def test_scan_through_the_worker_gives_the_same_catalog(runner, collection, tmp_path):
    def snapshot(runner_, name):
        store = Store.open(tmp_path / name / "catalog.sqlite3")
        root_id = store.add_root(collection)
        scan.ingest(store, root_id, collection, runner=runner_)
        rows = sorted((c.rel_path, c.kind, c.evidence.outcome if c.evidence else None,
                       c.evidence.to_json() if c.evidence else None) for c in store.cards())
        store.close()
        return rows

    assert snapshot(runner, "worker") == snapshot(LocalRunner(), "local")


def test_a_stopped_read_stores_nothing_and_the_next_scan_reads_the_file(store, collection):
    class StopsOnce(LocalRunner):
        stopped = False

        def read(self, path, kind, limits):
            if path.name == "whatever.py" and not self.stopped:
                self.stopped = True
                return None
            return super().read(path, kind, limits)

    root_id = store.add_root(collection)
    scan.ingest(store, root_id, collection, runner=StopsOnce())
    card = next(c for c in store.cards() if c.rel_path == "Downloads/whatever.py")
    assert card.evidence is None
    scan.ingest(store, root_id, collection)
    card = next(c for c in store.cards() if c.rel_path == "Downloads/whatever.py")
    assert card.evidence is not None and card.evidence.outcome == "ok"

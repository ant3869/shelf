"""The reader worker: a separate process that reads untrusted files and answers with Evidence.

It has no catalog handle and writes nothing. The parent (`jobs.WorkerRunner`) bounds its time and memory and may kill it
at any moment, so every request is independent. Protocol: one JSON object per line in each direction, the worker first
saying {"ready": true}. Run as `python -I -m shelf_app.worker`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, TextIO

from . import readers
from .model import Evidence
from .policy import Limits
from .readers import pack, project

# Switches that let the tests crash, hang or starve the worker on purpose. Off unless the parent sets the variable.
TEST_HOOKS = os.environ.get("SHELF_WORKER_TEST") == "1"


class _Garbage:
    """Test hook: a reply that is not a valid Evidence."""

    def to_wire(self) -> dict[str, Any]:
        return {"bad": 1}


def _test_hook(op: str, req: dict[str, Any]) -> Any:
    import time
    if op == "test_hang":
        time.sleep(3600)
    if op == "test_crash":
        os._exit(3)
    if op == "test_crash_once":  # crashes the first time it sees this marker file, then behaves
        marker = Path(req["path"])
        if not marker.exists():
            marker.write_text("seen")
            os._exit(3)
        return Evidence("test/1", "ok")
    if op == "test_alloc":
        try:
            held = bytearray(int(req["bytes"]))
        except MemoryError:
            return Evidence("test/1", "over_budget")
        return Evidence("test/1", "ok", facts={"allocated": len(held)})
    if op == "test_garbage":
        return _Garbage()
    raise ValueError(f"unknown op {op!r}")


def handle(req: dict[str, Any]) -> Any:
    """Answer one request. Also used directly by `jobs.LocalRunner`, so both paths run the same code."""
    op = req["op"]
    if op.startswith("test_") and TEST_HOOKS:
        return _test_hook(op, req)
    limits = Limits(**req["limits"])
    if op == "read":
        return readers.read(Path(req["path"]), req["kind"], limits)
    if op == "project":
        members = [(str(rel), int(size)) for rel, size in req["members"]]
        return readers.guarded(project.READER, lambda: project.read(Path(req["path"]), members, limits))
    if op == "pack":
        paths = [Path(p) for p in req["paths"]]
        return readers.guarded(pack.READER, lambda: pack.read(paths, limits))
    raise ValueError(f"unknown op {op!r}")


def serve(stdin: TextIO, stdout: TextIO) -> None:
    stdout.write(json.dumps({"ready": True}) + "\n")
    stdout.flush()
    for line in stdin:
        try:
            reply: dict[str, Any] = {"ok": True, "evidence": handle(json.loads(line)).to_wire()}
        except Exception as exc:  # noqa: BLE001 - report the kind of failure; never the file's content
            reply = {"ok": False, "error": type(exc).__name__}
        stdout.write(json.dumps(reply) + "\n")
        stdout.flush()


def main() -> None:
    # Keep a private copy of the pipe for the protocol and point fd 1 at nowhere, so neither a stray print nor a
    # native library writing to stdout can corrupt a reply.
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8")
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.close(devnull)
    sys.stdout = sys.stderr
    sys.stdin.reconfigure(encoding="utf-8")
    serve(sys.stdin, protocol)


if __name__ == "__main__":
    main()

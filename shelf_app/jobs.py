"""Run readers away from the UI: a worker process with a time limit, a memory limit and a kill switch (plan B1).

`WorkerRunner` is what the app uses. `LocalRunner` answers the same requests in this process, for tests and tools.
A file that hangs, crashes the reader or exhausts memory becomes an explicit Evidence outcome and the next file
still renders. A separate process is not a security sandbox: it has no catalog handle and is killed on a limit, but
network and file access are not restricted (see docs/handoff.md).
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from collections.abc import Sequence

from . import worker
from .model import Evidence
from .policy import READER_TIMEOUTS, WORKER_MEMORY_BYTES, WORKER_REPLY_BYTES, WORKER_START_SECONDS, Limits
from .readers import FALLBACK, pack, project

log = logging.getLogger(__name__)

# The child puts the package on its path itself, so it also works from a source checkout that is not installed.
_BOOT = "import sys; sys.path.append(sys.argv[1]); from shelf_app.worker import main; main()"
_PACKAGE_PARENT = str(Path(__file__).resolve().parent.parent)
_WINDOWS = sys.platform == "win32"
_NO_WORKER = "The isolated reader could not start, so this file was not read."


class WorkerUnavailable(Exception):
    """The worker process could not be started or confined."""


def _request(op: str, limits: Limits, **fields: Any) -> dict[str, Any]:
    return {"op": op, "limits": dataclasses.asdict(limits), **fields}


class Runner:
    """The three questions the scanner asks. `submit` decides where the answer is computed."""

    aborted = False

    def __init__(self, timeouts: dict[str, float] | None = None) -> None:
        self.timeouts = {**READER_TIMEOUTS, **(timeouts or {})}

    def submit(self, req: dict[str, Any], reader_id: str, timeout: float) -> Evidence | None:
        raise NotImplementedError

    def read(self, path: Path, kind: str, limits: Limits) -> Evidence | None:
        req = _request("read", limits, path=str(path), kind=kind)
        return self.submit(req, FALLBACK.get(kind, "unknown/1"), self.timeouts.get(kind, 5.0))

    def project(self, path: Path, members: Sequence[tuple[str, int]], limits: Limits) -> Evidence | None:
        req = _request("project", limits, path=str(path), members=[[rel, size] for rel, size in members])
        return self.submit(req, project.READER, self.timeouts["project"])

    def pack(self, paths: Sequence[Path], limits: Limits) -> Evidence | None:
        req = _request("pack", limits, paths=[str(p) for p in paths])
        return self.submit(req, pack.READER, self.timeouts["pack"])

    def abort(self) -> None:
        pass

    def close(self) -> None:
        pass


class LocalRunner(Runner):
    """Same requests, same code, this process. No time or memory limit: use it only on trusted files."""

    def submit(self, req: dict[str, Any], reader_id: str, timeout: float) -> Evidence | None:
        return worker.handle(req)


class WorkerRunner(Runner):
    """One long-lived worker process, restarted after any failure. Use from one thread; `abort` may come from another."""

    def __init__(self, *, memory_bytes: int = WORKER_MEMORY_BYTES, timeouts: dict[str, float] | None = None,
                 env: dict[str, str] | None = None) -> None:
        super().__init__(timeouts)
        self.memory_bytes = memory_bytes
        self._env = dict(env or {})
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._job: Any = None
        self._lines: queue.Queue | None = None
        self._broken = False
        self.aborted = False

    # ------------------------------------------------------------------ one request

    def submit(self, req: dict[str, Any], reader_id: str, timeout: float) -> Evidence | None:
        """Returns Evidence, or None if the scan was stopped meanwhile (the caller must not store anything)."""
        for _ in range(2):  # one crash earns a fresh worker; a second one quarantines the file
            if self.aborted:
                return None
            if self._broken:  # one failed start means the rest of this scan fails fast, not 30 s per file
                return Evidence(reader_id, "unreadable", warnings=(_NO_WORKER,))
            try:
                proc, lines = self._ensure()
            except WorkerUnavailable as exc:
                if self.aborted:
                    return None
                log.warning("worker unavailable: %s", exc)
                self._broken = True
                return Evidence(reader_id, "unreadable", warnings=(_NO_WORKER,))
            if self.aborted:
                return None
            state, payload = self._exchange(proc, lines, req, timeout)
            if self.aborted:
                return None
            if state == "ok":
                return payload
            if state == "error":
                return Evidence(reader_id, "unreadable", warnings=(f"Could not read this item ({payload}).",))
            self._kill()
            if state == "timeout":
                return Evidence(reader_id, "timeout", warnings=(
                    f"Reading took longer than {timeout:g} seconds and was stopped. Only basic facts are shown.",))
        return Evidence(reader_id, "quarantined", warnings=(
            "Reading this file stopped the reader twice. It will not be read again until the file changes.",))

    @staticmethod
    def _exchange(proc: subprocess.Popen, lines: queue.Queue, req: dict[str, Any], timeout: float) -> tuple[str, Any]:
        try:
            proc.stdin.write((json.dumps(req) + "\n").encode("ascii"))
            proc.stdin.flush()
        except (OSError, ValueError):
            return "crash", None
        try:
            line = lines.get(timeout=timeout)
        except queue.Empty:
            return "timeout", None
        if line is None:
            return "crash", None
        try:
            reply = json.loads(line)
            if not reply["ok"]:
                return "error", str(reply.get("error", "error"))[:60]
            return "ok", Evidence.from_wire(reply["evidence"])
        except Exception:  # noqa: BLE001 - whatever a hostile reply provokes (RecursionError, bad types) is a failed read
            return "crash", None

    # ------------------------------------------------------------------ the process

    def _ensure(self) -> tuple[subprocess.Popen, queue.Queue]:
        """A live worker and its reply queue, starting one if needed. Raises WorkerUnavailable."""
        with self._lock:
            proc, lines = self._proc, self._lines
        if proc is not None and lines is not None and proc.poll() is None:
            return proc, lines
        self._kill()
        flags = (subprocess.CREATE_NO_WINDOW | _CREATE_SUSPENDED) if _WINDOWS else 0
        proc = job = None
        try:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, our own interpreter and module
                [sys.executable, "-I", "-c", _BOOT, _PACKAGE_PARENT], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, cwd=tempfile.gettempdir(), env={**os.environ, **self._env},
                creationflags=flags)
            if _WINDOWS:
                job = _JobObject(self.memory_bytes)
                job.adopt(proc)
            lines = queue.Queue()
            threading.Thread(target=_pump, args=(proc.stdout, lines), daemon=True).start()
            hello = self._wait_for_hello(lines)
            if not isinstance(hello, dict) or hello.get("ready") is not True:
                raise WorkerUnavailable("the worker did not say it was ready")
            with self._lock:
                if self.aborted:
                    raise WorkerUnavailable("stopped while starting")
                self._proc, self._job, self._lines = proc, job, lines
            return proc, lines
        except Exception as exc:  # noqa: BLE001 - any start failure must release the process and job handle
            if proc is not None:
                _terminate(proc, job)
            elif job is not None:
                job.close()
            raise WorkerUnavailable(type(exc).__name__) from exc

    def _wait_for_hello(self, lines: queue.Queue) -> Any:
        """Wait in short slices so Stop is honoured while a worker is still starting."""
        deadline = time.monotonic() + WORKER_START_SECONDS
        while time.monotonic() < deadline and not self.aborted:
            try:
                line = lines.get(timeout=0.25)
            except queue.Empty:
                continue
            return None if line is None else json.loads(line)
        return None

    def _kill(self) -> None:
        with self._lock:
            proc, job = self._proc, self._job
            self._proc = self._job = self._lines = None
        if proc is not None:
            _terminate(proc, job)

    def abort(self) -> None:
        """Stop now, from any thread. The request in flight returns None."""
        with self._lock:
            self.aborted = True
        self._kill()

    def close(self) -> None:
        self._kill()


def _pump(stream: Any, lines: queue.Queue) -> None:
    """Move reply lines to a queue so the caller can wait with a timeout. A reply over the cap ends the stream."""
    try:
        while True:
            line = stream.readline(WORKER_REPLY_BYTES + 1)
            if not line or len(line) > WORKER_REPLY_BYTES:
                break
            lines.put(line)
            if lines.qsize() > 1:  # one reply per request: a worker that keeps talking is misbehaving
                break
    except (OSError, ValueError):
        pass
    finally:
        lines.put(None)


def _terminate(proc: subprocess.Popen, job: Any) -> None:
    if job is not None:
        job.terminate()  # the whole tree, including the launcher's child interpreter
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        log.warning("worker did not exit after it was killed")
    for stream in (proc.stdin, proc.stdout):
        try:
            stream.close()
        except (OSError, ValueError):
            pass
    if job is not None:
        job.close()


if _WINDOWS:
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x4
    _LIMIT_PROCESS_MEMORY = 0x100
    _LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMIT_INFORMATION = 9
    _ACCESS = 0x0100 | 0x0001 | 0x0800  # set quota, terminate, suspend/resume

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _Io(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _Extended(ctypes.Structure):
        _fields_ = [("Basic", _Basic), ("Io", _Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.restype = ctypes.c_long  # NTSTATUS: 0 is success

    class _JobObject:
        """A Windows Job Object: a per-process memory cap, and every process in it dies with the job."""

        def __init__(self, memory_bytes: int) -> None:
            self.handle = _k32.CreateJobObjectW(None, None)
            if not self.handle:
                raise WorkerUnavailable("CreateJobObject failed")
            info = _Extended()
            info.Basic.LimitFlags = _LIMIT_PROCESS_MEMORY | _LIMIT_KILL_ON_JOB_CLOSE
            info.ProcessMemoryLimit = memory_bytes
            if not _k32.SetInformationJobObject(self.handle, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info),
                                                ctypes.sizeof(info)):
                self.close()
                raise WorkerUnavailable("SetInformationJobObject failed")

        def adopt(self, proc: subprocess.Popen) -> None:
            """Put the suspended process in the job, then let it run, so nothing it starts can escape the limits."""
            process = _k32.OpenProcess(_ACCESS, False, proc.pid)
            if not process:
                raise WorkerUnavailable("OpenProcess failed")
            try:
                if not _k32.AssignProcessToJobObject(self.handle, process):
                    raise WorkerUnavailable("AssignProcessToJobObject failed")
                if _ntdll.NtResumeProcess(process) != 0:
                    raise WorkerUnavailable("NtResumeProcess failed")
            finally:
                _k32.CloseHandle(process)

        def terminate(self) -> None:
            _k32.TerminateJobObject(self.handle, 1)

        def close(self) -> None:
            if self.handle:
                _k32.CloseHandle(self.handle)
                self.handle = None
else:
    _CREATE_SUSPENDED = 0
    _JobObject = None  # no memory cap off Windows; the time limit and kill switch still apply

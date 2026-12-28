"""A1: the frozen reference stays reproducible and outside the import path."""
from __future__ import annotations

import hashlib
import importlib.util
import sqlite3
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
EXPECTED_SHA256 = "d97b1369880a4d93a9a4aa8efab5503a0f5b3ce9e522366be0b72ff294b2c8dd"


def test_reference_file_is_unmodified():
    data = (PROJECT / "reference" / "Shelf.py").read_bytes()
    assert hashlib.sha256(data).hexdigest() == EXPECTED_SHA256


def test_reference_cannot_shadow_the_new_package():
    assert importlib.util.find_spec("Shelf") is None
    assert importlib.util.find_spec("shelf_app") is not None


def test_the_nine_original_assertions_still_pass():
    done = subprocess.run([sys.executable, "-B", str(PROJECT / "checks" / "check_baseline.py")],
                          capture_output=True, text=True, cwd=PROJECT, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "Ran 9 tests" in done.stderr and "OK" in done.stderr


def test_environment_record_matches_this_interpreter():
    record = (PROJECT / "docs" / "environment.md").read_text(encoding="utf-8")
    assert sqlite3.sqlite_version in record
    assert f"{sys.version_info.major}.{sys.version_info.minor}" in record

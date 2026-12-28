"""Shared fixtures. Everything runs against synthetic files in pytest temp folders."""
from __future__ import annotations

import hashlib
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from shelf_app import demo, scan
from shelf_app.compose import compose
from shelf_app.store import Store


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def collection(tmp_path):
    return demo.build(tmp_path / "collection")


@pytest.fixture
def store(tmp_path):
    s = Store.open(tmp_path / "catalog" / "catalog.sqlite3")
    yield s
    s.close()


@pytest.fixture
def scanned(collection, store):
    root_id = store.add_root(collection)
    report = scan.ingest(store, root_id, collection)
    return store, root_id, collection, report


def view_of(store, rel):
    card = next(c for c in store.cards() if c.rel_path == rel)
    return compose(card)


def card_of(store, rel):
    return next(c for c in store.cards() if c.rel_path == rel)


def inventory(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}

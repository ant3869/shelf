"""The launcher keeps the demo catalog private and refuses anything that is not a folder."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from shelf_app.__main__ import default_catalog_dir, main


def test_default_catalog_is_the_demo_folder_never_the_legacy_one(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert default_catalog_dir() == tmp_path / "ShelfDemo"
    assert "ShelfVisual" not in str(default_catalog_dir())


def test_a_path_that_is_not_a_folder_is_refused_before_any_scan(tmp_path, qapp, capsys):
    code = main(["--catalog", str(tmp_path / "cat"), "--add", str(tmp_path / "missing")])
    assert code == 2
    assert "Not a folder" in capsys.readouterr().err
    assert not (tmp_path / "cat" / "demo-collection").exists()

"""The repository's own bookkeeping: one version, a changelog that knows it, and the files a repo needs."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import shelf_app

ROOT = Path(__file__).resolve().parents[1]


def test_the_changelog_records_the_current_version():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}$", changelog, re.M)
    assert released and released[0] == shelf_app.__version__  # newest release first


def test_the_version_lives_in_one_place():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in pyproject and 'attr = "shelf_app.__version__"' in pyproject
    assert not re.search(r'^version\s*=\s*"', pyproject, re.M)  # no second, hand-written copy


def test_the_command_line_reports_the_version():
    out = subprocess.run([sys.executable, "-m", "shelf_app", "--version"], capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout.strip() == f"shelf {shelf_app.__version__}"


def test_a_repo_has_its_standard_files():
    for name in ("README.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md", ".gitignore", ".gitattributes",
                 ".github/workflows/ci.yml", ".github/PULL_REQUEST_TEMPLATE.md", "docs/README.md"):
        assert (ROOT / name).is_file(), name


def test_no_catalog_or_cache_is_left_to_commit():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("*.sqlite3", ".venv/", "__pycache__/", ".pytest_cache/", ".coverage"):
        assert pattern in ignored

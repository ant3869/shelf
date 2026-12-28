"""Processing budgets and exclusion rules (plan section 9). Starting values, not throughput claims."""
from __future__ import annotations

from dataclasses import dataclass

KIB = 1024
MIB = 1024 * KIB
GIB = 1024 * MIB

POLICY_VERSION = 1


@dataclass(frozen=True)
class Limits:
    text_bytes: int = 512 * KIB
    image_bytes: int = 32 * MIB
    image_pixels: int = 40_000_000
    zip_container: int = 512 * MIB
    zip_entries: int = 30_000
    zip_member: int = 18 * MIB
    zip_total: int = 48 * MIB
    psd_bytes: int = GIB
    psd_pixels: int = 100_000_000
    composite_pixels: int = 16_000_000  # separate, smaller budget for layer compositing
    cover_edge: int = 640  # stored cover is fitted inside this square


DEFAULT_LIMITS = Limits()

# Seconds one job may run in the worker before it is stopped (plan section 9; archive, project and pack are our choice).
READER_TIMEOUTS = {"python": 2.0, "powershell": 2.0, "image": 5.0, "psd": 15.0, "archive": 10.0, "installer": 2.0,
                   "project": 10.0, "pack": 15.0}
WORKER_MEMORY_BYTES = GIB  # per worker process, enforced by a Windows Job Object
WORKER_START_SECONDS = 30.0

# Watching (B3). Events only say "look here"; the scan decides what is true.
MISSING_CONFIRM_SECONDS = 60  # a file is marked missing only after two complete walks at least this far apart
WATCH_COALESCE_SECONDS = 1.5  # wait for a burst of events to go quiet
WATCH_STABLE_GAP_SECONDS = 1.0  # two equal size/mtime samples this far apart mean the file is finished being written
WATCH_RETRY_SECONDS = (2, 5, 15, 60)  # when a file is locked or unreadable; then wait for the next full check
WATCH_QUEUE_MAX = 10_000  # raw events held between the OS thread and the app; overflow triggers a full check
WATCH_SAMPLE_FILES = 64  # files sampled for stability per changed folder
WATCH_FULL_CHECK_SECONDS = 24 * 3600
WATCH_SLEEP_GAP_SECONDS = 30.0  # the wall clock jumping this far past the monotonic clock means the PC slept
WORKER_REPLY_BYTES = 16 * MIB

# Directories that are dependencies, caches or credentials: never traversed, never read.
EXCLUDED_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env",
    ".idea", ".vscode", ".mypy_cache", ".pytest_cache", "site-packages", "dist", "build",
    ".ssh", ".gnupg", "$recycle.bin", "system volume information",
})

# Partial downloads and temp files are ignored until the final name appears.
TEMP_SUFFIXES = frozenset({".crdownload", ".part", ".tmp", ".partial"})

SECRET_NAMES = frozenset({"id_rsa", "id_ed25519", ".env", "credentials.json"})
SECRET_SUFFIXES = frozenset({".pem", ".key", ".pfx", ".kdbx"})

# Pillow sniffs content, so a ".png" could really be PostScript (EPS), which can invoke Ghostscript. Allow only these.
PILLOW_FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "TIFF", "BMP")

PYTHON_SUFFIXES = frozenset({".py", ".pyw"})
POWERSHELL_SUFFIXES = frozenset({".ps1", ".psm1"})
SCRIPT_SUFFIXES = PYTHON_SUFFIXES | POWERSHELL_SUFFIXES
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp"})
PSD_SUFFIXES = frozenset({".psd", ".psb"})
ARCHIVE_SUFFIXES = frozenset({".zip", ".cbz", ".jar", ".3mf"})
OPAQUE_SUFFIXES = frozenset({".exe", ".msi", ".7z", ".rar"})
PROJECT_MARKERS = frozenset({"pyproject.toml", "package.json", "cargo.toml", "go.mod", "platformio.ini", "setup.py"})
PROJECT_MARKER_SUFFIXES = frozenset({".sln", ".csproj", ".ino"})


def is_excluded_dir(name: str) -> bool:
    return name.lower() in EXCLUDED_DIRS


def is_excluded_file(name: str) -> bool:
    lower = name.lower()
    if lower.startswith("~$"):
        return True
    dot = lower.rfind(".")
    suffix = lower[dot:] if dot > 0 else ""
    return suffix in TEMP_SUFFIXES or lower in SECRET_NAMES or suffix in SECRET_SUFFIXES

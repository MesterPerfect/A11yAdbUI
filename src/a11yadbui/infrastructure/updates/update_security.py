"""Validation helpers that protect the in-app updater against tampered metadata.

These helpers are deliberately free of Qt so they can be unit tested in isolation.
"""

import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Hosts that may serve update payloads. GitHub release downloads redirect from
# github.com to one of the githubusercontent asset hosts.
ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._-]")


def is_allowed_download_url(url: str) -> bool:
    """Return True only for HTTPS URLs on an allowed GitHub release host."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    if parts.scheme != "https":
        return False
    host = (parts.hostname or "").lower()
    if host not in ALLOWED_DOWNLOAD_HOSTS:
        return False
    # Reject credentials or explicit non-default ports embedded in the URL.
    if parts.username or parts.password:
        return False
    try:
        port = parts.port
    except ValueError:
        return False
    return port in (None, 443)


def normalize_sha256(value: str) -> str | None:
    """Normalize a manifest hash ('sha256:<hex>' or '<hex>') or return None if invalid."""
    cleaned = value.strip().lower()
    if cleaned.startswith("sha256:"):
        cleaned = cleaned[len("sha256:") :].strip()
    return cleaned if _SHA256_PATTERN.fullmatch(cleaned) else None


def safe_download_filename(url: str, target_version: str) -> str:
    """Derive a filesystem-safe file name (no separators, no traversal) from a URL."""
    path = urlsplit(url).path
    candidate = path.rsplit("/", 1)[-1]
    candidate = _UNSAFE_FILENAME_CHARS.sub("_", candidate).lstrip(".")
    if not candidate:
        safe_version = _UNSAFE_FILENAME_CHARS.sub("_", target_version)
        candidate = f"A11yAdbUI_v{safe_version}.bin"
    return candidate[:120]


# Install location used by the Linux .deb package built in release.yml.
LINUX_PACKAGE_DIR = Path("/opt/A11yAdbUI")


def is_installed_build(executable: str | None = None, platform: str | None = None) -> bool:
    """Return True when running from an installer-managed copy (vs. portable/source).

    * Windows: Inno Setup always places its uninstaller (unins000.exe) next to the
      application.
    * Linux: the .deb package installs the application into /opt/A11yAdbUI.
    * macOS: the .dmg only carries a copy of the portable folder, so every macOS
      build is treated as portable.
    """
    if not getattr(sys, "frozen", False) and executable is None:
        return False
    current = platform if platform is not None else sys.platform
    exe_dir = Path(executable or sys.executable).resolve().parent
    if current == "win32":
        return any(exe_dir.glob("unins*.exe"))
    if current.startswith("linux"):
        return exe_dir == LINUX_PACKAGE_DIR
    return False


def select_download(os_downloads: dict[str, Any], prefer_installed: bool) -> tuple[str, str]:
    """Pick the download URL and hash matching how the application was deployed.

    The URL and hash are always taken from the same variant so an installer is never
    verified against a portable archive's hash (or vice versa).
    """
    order = ("installed", "portable") if prefer_installed else ("portable", "installed")
    for variant in order:
        url = str(os_downloads.get(variant, "") or "").strip()
        if url:
            return url, str(os_downloads.get(f"{variant}_hash", "") or "").strip()
    return "", ""

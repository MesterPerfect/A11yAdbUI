"""Tests for DefaultAdbResolver."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from a11yadbui.infrastructure.adb.adb_resolver import DefaultAdbResolver


def test_resolver_custom_path_preference(tmp_path: Path) -> None:
    """Verify user-configured custom path takes priority when valid."""
    custom_adb = tmp_path / "custom_adb.exe"
    custom_adb.write_text("dummy binary")

    resolver = DefaultAdbResolver(custom_adb_path=custom_adb)
    resolved = resolver.resolve_adb_path()

    assert resolved == custom_adb


def test_resolver_bundled_path_resolution(tmp_path: Path) -> None:
    """Verify bundled directory search resolves when custom path is not set."""
    bundled_dir = tmp_path / "bundled"
    bundled_dir.mkdir()
    platform_tools = bundled_dir / "platform-tools"
    platform_tools.mkdir()

    import sys

    binary_name = "adb.exe" if sys.platform == "win32" else "adb"
    bundled_binary = platform_tools / binary_name
    bundled_binary.write_text("dummy binary")

    resolver = DefaultAdbResolver(bundled_search_dirs=[bundled_dir])
    resolved = resolver.resolve_adb_path()

    assert resolved == bundled_binary


def test_resolver_system_path_fallback(tmp_path: Path) -> None:
    """Verify system PATH fallback via shutil.which when no bundled/custom binary exists."""
    resolver = DefaultAdbResolver(bundled_search_dirs=[])
    # A native absolute path, so the test behaves the same on Windows, Linux and macOS.
    system_adb = tmp_path / "system" / "platform-tools" / "adb"

    with patch("shutil.which", return_value=str(system_adb)):
        resolved = resolver.resolve_adb_path()
        assert resolved == system_adb


def test_resolver_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify returns None when no valid binary can be located."""
    monkeypatch.setenv("PATH", "")
    resolver = DefaultAdbResolver(
        custom_adb_path=Path("/invalid/custom/path"),
        bundled_search_dirs=[Path("/invalid/bundled")],
    )

    with patch("shutil.which", return_value=None):
        resolved = resolver.resolve_adb_path()
        assert resolved is None


def test_resolver_ignores_adb_in_current_directory_not_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stray adb in the working directory must not be picked up implicitly."""
    binary = "adb.exe" if sys.platform == "win32" else "adb"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / binary).write_bytes(b"")
    path_dir = tmp_path / "sdk"
    path_dir.mkdir()
    (path_dir / binary).write_bytes(b"")

    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PATH", str(path_dir))
    with patch("shutil.which", return_value=str(cwd / binary)):
        resolved = DefaultAdbResolver().resolve_adb_path()

    assert resolved == path_dir / binary

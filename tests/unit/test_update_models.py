"""Unit tests for UpdateInfo and version comparison logic."""

from a11yadbui.core.models.update_info import UpdateInfo
from a11yadbui.infrastructure.updates.update_checker import (
    DEFAULT_UPDATE_JSON_URL,
    is_version_newer,
)


def test_default_update_json_url_points_to_master_branch() -> None:
    assert DEFAULT_UPDATE_JSON_URL.endswith("/master/update.json")


def test_update_info_creation() -> None:
    info = UpdateInfo(
        version="1.1.0",
        release_notes="Fixed various bugs.",
        download_url="https://example.com/setup.exe",
        expected_hash="abcdef1234567890",
        release_date="2026-10-06",
    )
    assert info.version == "1.1.0"
    assert info.release_notes == "Fixed various bugs."
    assert info.download_url == "https://example.com/setup.exe"
    assert info.expected_hash == "abcdef1234567890"
    assert info.release_date == "2026-10-06"


def test_is_version_newer() -> None:
    assert is_version_newer("1.1.0", "1.0.0") is True
    assert is_version_newer("2.0.0", "1.9.9") is True
    assert is_version_newer("1.0.1", "1.0.0") is True
    assert is_version_newer("1.0.0", "1.0.0") is False
    assert is_version_newer("0.9.9", "1.0.0") is False
    assert is_version_newer("v1.2.0", "1.1.0") is True
    assert is_version_newer("1.0.0", "v1.0.0") is False

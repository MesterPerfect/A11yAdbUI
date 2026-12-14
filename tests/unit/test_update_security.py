"""Unit tests for the updater's security validation and dialog cancellation."""

from pathlib import Path

import pytest

from a11yadbui.core.models.update_info import UpdateInfo
from a11yadbui.infrastructure.updates.update_downloader import UpdateDownloader
from a11yadbui.infrastructure.updates.update_installer import (
    UpdateFileKind,
    build_installer_command,
    build_open_command,
    classify_update_file,
)
from a11yadbui.infrastructure.updates.update_security import (
    is_allowed_download_url,
    is_installed_build,
    normalize_sha256,
    safe_download_filename,
    select_download,
)

VALID_HASH = "a" * 64


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/MesterPerfect/A11yAdbUI/releases/download/v1.0.0/A11yAdbUI_Windows_Installer_v1.0.0.exe",
        "https://objects.githubusercontent.com/some/asset",
        "https://release-assets.githubusercontent.com/some/asset",
    ],
)
def test_allowed_download_urls(url: str) -> None:
    assert is_allowed_download_url(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/x/y/releases/download/v1/setup.exe",  # not HTTPS
        "file:///C:/Windows/System32/calc.exe",
        "ftp://github.com/setup.exe",
        "https://evil.example.com/setup.exe",
        "https://github.com.evil.example/setup.exe",
        "https://user:pass@github.com/setup.exe",
        "https://github.com:8443/setup.exe",
        "",
    ],
)
def test_rejected_download_urls(url: str) -> None:
    assert is_allowed_download_url(url) is False


def test_normalize_sha256() -> None:
    assert normalize_sha256("sha256:" + "A" * 64) == "a" * 64
    assert normalize_sha256(VALID_HASH) == VALID_HASH
    assert normalize_sha256("") is None
    assert normalize_sha256("sha256:abc") is None
    assert normalize_sha256("z" * 64) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/a/b/..%5C..%5Cevil.exe",
        "https://github.com/a/b/..\\..\\..\\evil.exe",
        "https://github.com/a/b/",
    ],
)
def test_safe_download_filename_has_no_path_separators(url: str) -> None:
    name = safe_download_filename(url, "1.2.3")
    assert name
    assert "/" not in name and "\\" not in name
    assert not name.startswith(".")


def test_select_download_uses_matching_variant() -> None:
    downloads = {
        "installed": "https://github.com/x/setup.exe",
        "installed_hash": "sha256:" + "1" * 64,
        "portable": "https://github.com/x/portable.zip",
        "portable_hash": "sha256:" + "2" * 64,
    }
    assert select_download(downloads, prefer_installed=True) == (
        "https://github.com/x/setup.exe",
        "sha256:" + "1" * 64,
    )
    assert select_download(downloads, prefer_installed=False) == (
        "https://github.com/x/portable.zip",
        "sha256:" + "2" * 64,
    )
    # Falls back to the other variant, still keeping URL and hash together.
    assert select_download({"portable": "u", "portable_hash": "h"}, prefer_installed=True) == (
        "u",
        "h",
    )


def test_is_installed_build_detects_inno_uninstaller(tmp_path: Path) -> None:
    exe = tmp_path / "A11yAdbUI.exe"
    exe.write_bytes(b"")
    assert is_installed_build(str(exe), platform="win32") is False
    (tmp_path / "unins000.exe").write_bytes(b"")
    assert is_installed_build(str(exe), platform="win32") is True


def test_is_installed_build_detects_linux_deb_location(tmp_path: Path) -> None:
    from a11yadbui.infrastructure.updates import update_security

    exe = tmp_path / "A11yAdbUI"
    exe.write_bytes(b"")
    assert is_installed_build(str(exe), platform="linux") is False
    original = update_security.LINUX_PACKAGE_DIR
    update_security.LINUX_PACKAGE_DIR = tmp_path.resolve()
    try:
        assert is_installed_build(str(exe), platform="linux") is True
    finally:
        update_security.LINUX_PACKAGE_DIR = original


def test_macos_builds_are_treated_as_portable(tmp_path: Path) -> None:
    exe = tmp_path / "A11yAdbUI"
    exe.write_bytes(b"")
    (tmp_path / "unins000.exe").write_bytes(b"")
    assert is_installed_build(str(exe), platform="darwin") is False


def test_update_files_are_classified_per_platform_package() -> None:
    assert classify_update_file("C:/t/Setup.EXE") == UpdateFileKind.WINDOWS_INSTALLER
    assert classify_update_file("/tmp/a11yadbui.deb") == UpdateFileKind.SYSTEM_PACKAGE
    assert classify_update_file("/tmp/A11yAdbUI.dmg") == UpdateFileKind.SYSTEM_PACKAGE
    assert classify_update_file("/tmp/A11yAdbUI.tar.gz") == UpdateFileKind.ARCHIVE
    assert classify_update_file("/tmp/A11yAdbUI.zip") == UpdateFileKind.ARCHIVE


def test_system_open_command_per_platform() -> None:
    assert build_open_command("/x/y.dmg", platform="darwin") == ["open", "/x/y.dmg"]
    assert build_open_command("/x/y.deb", platform="linux") == ["xdg-open", "/x/y.deb"]
    assert build_open_command("C:/x", platform="win32") is None


def test_installer_is_not_launched_silently() -> None:
    cmd = build_installer_command("C:/tmp/setup.exe")
    assert "/VERYSILENT" not in cmd
    assert "/SUPPRESSMSGBOXES" not in cmd


def test_downloader_refuses_untrusted_url(qapp: object) -> None:
    errors: list[str] = []
    downloader = UpdateDownloader("http://evil.example.com/x.exe", "9.9.9", VALID_HASH)
    downloader.error_occurred.connect(errors.append)
    downloader.run()  # synchronous call: validation happens before any network access
    assert errors
    assert downloader.download_path == ""


def test_downloader_refuses_missing_hash(qapp: object) -> None:
    errors: list[str] = []
    downloader = UpdateDownloader("https://github.com/x/y/setup.exe", "9.9.9", "")
    downloader.error_occurred.connect(errors.append)
    downloader.run()
    assert errors
    assert downloader.download_path == ""


def test_update_dialog_reject_cancels_download(qapp: object) -> None:
    from a11yadbui.presentation.dialogs.update_dialog import UpdateDialog

    info = UpdateInfo(
        version="9.9.9",
        release_notes="notes",
        download_url="https://github.com/x/y/setup.exe",
        expected_hash=VALID_HASH,
        release_date="<b>2026</b>",
    )
    dialog = UpdateDialog(info)
    assert "<b>2026</b>" not in dialog.title_label.text()

    downloader = UpdateDownloader(info.download_url, info.version, info.expected_hash)
    dialog.downloader = downloader
    dialog.reject()
    assert downloader.is_cancelled

    launched: list[str] = []
    import a11yadbui.presentation.dialogs.update_dialog as module

    original = module.launch_update_file

    def _fake_launch(path: object) -> bool:
        launched.append(str(path))
        return True

    module.launch_update_file = _fake_launch  # type: ignore[assignment]
    try:
        dialog._on_download_complete("C:/tmp/setup.exe")
    finally:
        module.launch_update_file = original  # type: ignore[assignment]
    assert launched == []

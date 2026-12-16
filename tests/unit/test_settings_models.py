"""Unit tests for settings domain models and enums."""

from pathlib import Path

import pytest

from a11yadbui.core.enums.settings_enums import (
    AdbProviderType,
    AdbShutdownMode,
    LoggingLevel,
    RebootMode,
    ThemeMode,
)
from a11yadbui.core.models.settings import AppSettings


def test_app_settings_defaults() -> None:
    """Verify default values of AppSettings."""
    settings = AppSettings()
    assert settings.adb_provider == AdbProviderType.BUNDLED
    assert settings.adb_provider == AdbProviderType.SYSTEM
    assert settings.custom_adb_path == ""
    assert settings.adb_shutdown_mode == AdbShutdownMode.AUTO
    assert settings.language == "en"
    assert settings.theme == ThemeMode.DARK
    assert settings.default_save_folder == ""
    assert settings.default_save_directory == ""
    assert settings.screenshot_save_folder == ""
    assert settings.screenshot_save_directory == ""
    assert settings.recording_save_folder == ""
    assert settings.recording_save_directory == ""
    assert settings.confirm_destructive_actions is True
    assert settings.enable_detailed_accessible_descriptions is False
    assert settings.logcat_buffer_size == 10000
    assert settings.logcat_buffer_capacity == 10000
    assert settings.logging_level == LoggingLevel.INFO


def test_app_settings_to_from_dict_round_trip() -> None:
    """Verify dictionary serialization and deserialization."""
    original = AppSettings(
        adb_provider=AdbProviderType.CUSTOM,
        custom_adb_path="C:\\Android\\platform-tools\\adb.exe",
        adb_shutdown_mode=AdbShutdownMode.ALWAYS,
        language="ar",
        theme=ThemeMode.DARK,
        default_save_folder="D:\\A11yCaptures",
        screenshot_save_folder="D:\\A11yCaptures\\Screenshots",
        recording_save_folder="D:\\A11yCaptures\\Recordings",
        confirm_destructive_actions=False,
        enable_detailed_accessible_descriptions=False,
        logcat_buffer_size=50000,
        logging_level=LoggingLevel.DEBUG,
    )
    raw = original.to_dict()
    assert raw["adb_provider"] == "custom"
    assert raw["custom_adb_path"] == "C:\\Android\\platform-tools\\adb.exe"
    assert raw["adb_shutdown_mode"] == "always"
    assert raw["language"] == "ar"
    assert raw["theme"] == "dark"
    assert raw["default_save_folder"] == "D:\\A11yCaptures"
    assert raw["default_save_directory"] == "D:\\A11yCaptures"
    assert raw["screenshot_save_folder"] == "D:\\A11yCaptures\\Screenshots"
    assert raw["screenshot_save_directory"] == "D:\\A11yCaptures\\Screenshots"
    assert raw["recording_save_folder"] == "D:\\A11yCaptures\\Recordings"
    assert raw["recording_save_directory"] == "D:\\A11yCaptures\\Recordings"
    assert raw["confirm_destructive_actions"] is False
    assert raw["enable_detailed_accessible_descriptions"] is False
    assert raw["logcat_buffer_size"] == 50000
    assert raw["logcat_buffer_capacity"] == 50000
    assert raw["logging_level"] == "debug"

    reconstructed = AppSettings.from_dict(raw)
    assert reconstructed == original


def test_app_settings_from_dict_with_invalid_values() -> None:
    """Verify fallback to defaults when dict contains corrupted/invalid enum values."""
    corrupted = {
        "adb_provider": "invalid_provider",
        "custom_adb_path": 12345,  # wrong type
        "adb_shutdown_mode": "unknown_mode",
        "language": 12345,  # invalid type
        "theme": "neon_blue",  # invalid theme
        "confirm_destructive_actions": "not_a_bool",
        "logcat_buffer_size": -500,  # below minimum
        "logging_level": "super_verbose_unknown",
    }
    settings = AppSettings.from_dict(corrupted)
    assert settings.adb_provider == AdbProviderType.BUNDLED
    assert settings.custom_adb_path == ""
    assert settings.adb_shutdown_mode == AdbShutdownMode.AUTO
    assert settings.language == "en"
    assert settings.theme == ThemeMode.DARK
    assert settings.screenshot_save_folder == ""
    assert settings.recording_save_folder == ""
    assert settings.confirm_destructive_actions is True
    assert settings.enable_detailed_accessible_descriptions is False
    assert settings.logcat_buffer_size == 10000
    assert settings.logging_level == LoggingLevel.INFO


def test_get_effective_save_directories(tmp_path: Path) -> None:
    """Verify effective save directory fallbacks for screenshot, recording, and general."""
    # When all empty, defaults to Pictures / Videos / Documents
    settings = AppSettings()
    assert settings.get_effective_save_directory() == Path.home() / "Documents" / "A11yAdbUI"
    assert settings.get_effective_screenshot_directory() in (
        Path.home() / "Pictures",
        Path.home(),
    )
    assert settings.get_effective_recording_directory() in (
        Path.home() / "Videos",
        Path.home() / "Movies",
        Path.home(),
    )

    # When general default is set, screenshot and recording fall back to it
    general_dir = str(tmp_path / "general_dir")
    settings_with_general = AppSettings(default_save_folder=general_dir)
    assert settings_with_general.get_effective_screenshot_directory() == Path(general_dir)
    assert settings_with_general.get_effective_recording_directory() == Path(general_dir)

    # When dedicated screenshot and recording directories are set
    sc_dir = str(tmp_path / "sc_dir")
    rec_dir = str(tmp_path / "rec_dir")
    settings_dedicated = AppSettings(
        default_save_folder=general_dir,
        screenshot_save_folder=sc_dir,
        recording_save_folder=rec_dir,
    )
    assert settings_dedicated.get_effective_screenshot_directory() == Path(sc_dir)
    assert settings_dedicated.get_effective_recording_directory() == Path(rec_dir)


def test_reboot_mode_enum() -> None:
    """Verify RebootMode enum labels and ADB arguments."""
    assert RebootMode.SYSTEM.label == "System"
    assert RebootMode.SYSTEM.adb_args == []

    assert RebootMode.RECOVERY.label == "Recovery"
    assert RebootMode.RECOVERY.adb_args == ["recovery"]

    assert RebootMode.BOOTLOADER.label == "Bootloader / Fastboot"
    assert RebootMode.BOOTLOADER.adb_args == ["bootloader"]


def test_theme_mode_enum() -> None:
    """Verify ThemeMode enum labels and values."""
    assert ThemeMode.SYSTEM.value == "system"
    assert ThemeMode.SYSTEM.label == "System Default"

    assert ThemeMode.LIGHT.value == "light"
    assert ThemeMode.LIGHT.label == "Light"

    assert ThemeMode.DARK.value == "dark"
    assert ThemeMode.DARK.label == "Dark"

    assert ThemeMode.HIGH_CONTRAST.value == "high_contrast"
    assert ThemeMode.HIGH_CONTRAST.label == "High Contrast"


def test_logging_level_enum() -> None:
    """Verify LoggingLevel enum values, labels, and python levels."""
    import logging

    assert LoggingLevel.ERROR.value == "error"
    assert LoggingLevel.ERROR.label == "Error"
    assert LoggingLevel.ERROR.python_level == logging.ERROR

    assert LoggingLevel.WARNING.value == "warning"
    assert LoggingLevel.WARNING.label == "Warning"
    assert LoggingLevel.WARNING.python_level == logging.WARNING

    assert LoggingLevel.INFO.value == "info"
    assert LoggingLevel.INFO.label == "Info"
    assert LoggingLevel.INFO.python_level == logging.INFO

    assert LoggingLevel.DEBUG.value == "debug"
    assert LoggingLevel.DEBUG.label == "Debug"
    assert LoggingLevel.DEBUG.python_level == logging.DEBUG


def test_has_restart_required_changes() -> None:
    """Verify has_restart_required_changes detects changes requiring restart."""
    base = AppSettings(
        language="en",
        enable_detailed_accessible_descriptions=True,
        logging_level=LoggingLevel.INFO,
    )

    # Identical settings
    assert base.has_restart_required_changes(base) is False

    # Runtime-only settings changed (theme, save folders, buffer size, logging_level)
    runtime_diff = AppSettings(
        language="en",
        theme=ThemeMode.DARK,
        default_save_folder="/some/path",
        screenshot_save_folder="/sc/path",
        recording_save_folder="/rec/path",
        logcat_buffer_size=50000,
        confirm_destructive_actions=False,
        enable_detailed_accessible_descriptions=True,
        logging_level=LoggingLevel.DEBUG,
    )
    assert base.has_restart_required_changes(runtime_diff) is False

    # Changing custom_adb_path while both remain BUNDLED does not require restart
    bundled_path_edit = AppSettings(
        adb_provider=AdbProviderType.BUNDLED,
        custom_adb_path="/unused/adb",
        enable_detailed_accessible_descriptions=True,
    )
    assert base.has_restart_required_changes(bundled_path_edit) is False

    # Language changed
    lang_diff = AppSettings(language="ar", enable_detailed_accessible_descriptions=True)
    assert base.has_restart_required_changes(lang_diff) is True

    # Detailed descriptions changed
    a11y_diff = AppSettings(language="en", enable_detailed_accessible_descriptions=False)
    assert base.has_restart_required_changes(a11y_diff) is True

    # ADB provider changed
    provider_diff = AppSettings(
        adb_provider=AdbProviderType.CUSTOM,
        custom_adb_path="/usr/local/bin/adb",
        enable_detailed_accessible_descriptions=True,
    )
    assert base.has_restart_required_changes(provider_diff) is True

    # Custom ADB path changed while CUSTOM is active
    other_custom = AppSettings(
        adb_provider=AdbProviderType.CUSTOM,
        custom_adb_path="/opt/platform-tools/adb",
        enable_detailed_accessible_descriptions=True,
    )
    assert provider_diff.has_restart_required_changes(other_custom) is True

    # Both language and descriptions changed
    both_diff = AppSettings(language="ar", enable_detailed_accessible_descriptions=False)
    assert base.has_restart_required_changes(both_diff) is True


def test_adb_shutdown_mode_enum() -> None:
    """Verify AdbShutdownMode enum values and labels."""
    assert AdbShutdownMode.AUTO.value == "auto"
    assert "Automatic" in AdbShutdownMode.AUTO.label
    assert AdbShutdownMode.ALWAYS.value == "always"
    assert "Always" in AdbShutdownMode.ALWAYS.label
    assert AdbShutdownMode.NEVER.value == "never"
    assert "Never" in AdbShutdownMode.NEVER.label


def test_recording_directory_falls_back_to_macos_movies_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """macOS names the videos folder "Movies"; it is used when "Videos" is absent."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    settings = AppSettings()
    assert settings.get_effective_recording_directory() == tmp_path

    (tmp_path / "Movies").mkdir()
    assert settings.get_effective_recording_directory() == tmp_path / "Movies"

    (tmp_path / "Videos").mkdir()
    assert settings.get_effective_recording_directory() == tmp_path / "Videos"

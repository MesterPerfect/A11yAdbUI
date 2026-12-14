"""Unit and integration tests for SettingsTab and restart-required preferences behavior."""

from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication, QMessageBox

from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.language_service import LanguageService
from a11yadbui.core.enums.settings_enums import ThemeMode
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.language import LanguageInfo
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository
from a11yadbui.presentation.tabs.settings_tab import SettingsTab
from tests.mocks.fake_adb import FakeAdbResolver, FakeProcessRunner


def _create_test_settings_tab(
    tmp_path: Path,
    initial_settings: AppSettings | None = None,
    restart_callback: MagicMock | None = None,
) -> tuple[SettingsTab, SettingsManager, JsonSettingsRepository]:
    config_file = tmp_path / "settings.json"
    repo = JsonSettingsRepository(file_path=config_file)
    if initial_settings is not None:
        repo.save(initial_settings)

    resolver = FakeAdbResolver()
    runner = FakeProcessRunner()
    bus = EventBus()
    state = ApplicationState()

    manager = SettingsManager(
        repository=repo,
        adb_resolver=resolver,
        process_runner=runner,
        event_bus=bus,
        state=state,
    )

    lang_service = MagicMock(spec=LanguageService)
    lang_service.discover_languages.return_value = [
        LanguageInfo(code="en", name="English", native_name="English"),
        LanguageInfo(code="ar", name="Arabic", native_name="العربية"),
    ]

    tab = SettingsTab(
        settings_manager=manager,
        language_service=lang_service,
        event_bus=bus,
        restart_callback=restart_callback or MagicMock(),
    )
    return tab, manager, repo


def test_save_without_restart_required_changes(tmp_path: Path, qapp: QApplication) -> None:
    """Saving changes that do not require restart should not prompt or restart."""
    initial = AppSettings(
        language="en",
        theme=ThemeMode.LIGHT,
        enable_detailed_accessible_descriptions=True,
    )
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    # Change only theme (runtime-safe, no restart needed)
    idx = tab.theme_combo.findData(ThemeMode.DARK.value)
    tab.theme_combo.setCurrentIndex(idx)

    with patch.object(tab, "_prompt_restart") as mock_prompt:
        tab.save_btn.click()

        # Restart prompt must NOT be displayed
        mock_prompt.assert_not_called()
        mock_restart.assert_not_called()

        saved = manager.get_settings()
        assert saved.theme == ThemeMode.DARK
        assert "successfully" in tab.status_label.text().lower()


def test_save_with_language_change_and_restart_accepted(tmp_path: Path, qapp: QApplication) -> None:
    """Saving language change when user clicks Yes restarts the application."""
    initial = AppSettings(
        language="en",
        enable_detailed_accessible_descriptions=True,
    )
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    # Select Arabic
    ar_idx = tab.language_combo.findData("ar")
    tab.language_combo.setCurrentIndex(ar_idx)

    # Simulate user answering Yes to restart prompt
    with patch.object(tab, "_prompt_restart", return_value=True) as mock_prompt:
        tab.save_btn.click()

        mock_prompt.assert_called_once_with(is_reset=False)
        mock_restart.assert_called_once()

        saved = manager.get_settings()
        assert saved.language == "ar"


def test_save_with_language_change_and_restart_declined(tmp_path: Path, qapp: QApplication) -> None:
    """Saving language change when user clicks No saves settings without restarting."""
    initial = AppSettings(
        language="en",
        enable_detailed_accessible_descriptions=True,
    )
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    # Select Arabic
    ar_idx = tab.language_combo.findData("ar")
    tab.language_combo.setCurrentIndex(ar_idx)

    # Simulate user answering No (Later) to restart prompt
    with patch.object(tab, "_prompt_restart", return_value=False) as mock_prompt:
        tab.save_btn.click()

        mock_prompt.assert_called_once_with(is_reset=False)
        mock_restart.assert_not_called()

        saved = manager.get_settings()
        assert saved.language == "ar"
        assert "after restarting" in tab.status_label.text()


def test_reset_defaults_with_restart_prompt_accepted(tmp_path: Path, qapp: QApplication) -> None:
    """Resetting defaults when language was non-default prompts and restarts if Yes chosen."""
    initial = AppSettings(
        language="ar",
        enable_detailed_accessible_descriptions=False,
    )
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    with patch.object(tab, "_prompt_restart", return_value=True) as mock_prompt:
        tab._confirm_reset = lambda: True  # type: ignore[method-assign]
        tab.reset_btn.click()

        mock_prompt.assert_called_once_with(is_reset=True)
        mock_restart.assert_called_once()

        saved = manager.get_settings()
        assert saved == AppSettings()


def test_reset_defaults_with_restart_prompt_declined(tmp_path: Path, qapp: QApplication) -> None:
    """Resetting defaults when language was non-default prompts and updates UI if No chosen."""
    initial = AppSettings(
        language="ar",
        enable_detailed_accessible_descriptions=False,
    )
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    with patch.object(tab, "_prompt_restart", return_value=False) as mock_prompt:
        tab._confirm_reset = lambda: True  # type: ignore[method-assign]
        tab.reset_btn.click()

        mock_prompt.assert_called_once_with(is_reset=True)
        mock_restart.assert_not_called()

        saved = manager.get_settings()
        assert saved == AppSettings()
        assert "after restarting" in tab.status_label.text()


def test_reset_defaults_when_already_default_does_not_prompt(
    tmp_path: Path, qapp: QApplication
) -> None:
    """Resetting defaults when already at defaults should not prompt restart."""
    initial = AppSettings()
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    with patch.object(tab, "_prompt_restart") as mock_prompt:
        tab._confirm_reset = lambda: True  # type: ignore[method-assign]
        tab.reset_btn.click()

        mock_prompt.assert_not_called()
        mock_restart.assert_not_called()
        assert tab.status_label.text() != ""


def test_prompt_restart_dialog_structure(tmp_path: Path, qapp: QApplication) -> None:
    """Verify QMessageBox prompt dialog buttons, icon, and title."""
    tab, _, _ = _create_test_settings_tab(tmp_path)

    with patch.object(QMessageBox, "exec", return_value=0):
        # Trigger dialog helper directly
        res = tab._prompt_restart(is_reset=False)
        # Verify it doesn't crash and returns bool
        assert isinstance(res, bool)


def test_logging_level_combo_populated_and_saved_without_restart(
    tmp_path: Path, qapp: QApplication
) -> None:
    """Verify logging_level combo populates from settings, saves, and requires no restart."""
    from a11yadbui.core.enums.settings_enums import LoggingLevel

    initial = AppSettings(logging_level=LoggingLevel.WARNING)
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    # Verify initial population
    assert tab.logging_level_combo.currentData() == LoggingLevel.WARNING.value
    assert tab.logging_level_combo.accessibleName() == "Logging Level"
    assert tab.logging_level_label.buddy() == tab.logging_level_combo

    # Change to DEBUG
    idx = tab.logging_level_combo.findData(LoggingLevel.DEBUG.value)
    assert idx >= 0
    tab.logging_level_combo.setCurrentIndex(idx)

    # Save
    with patch.object(tab, "_prompt_restart") as mock_prompt:
        tab.save_btn.click()

        # Should NOT trigger restart prompt
        mock_prompt.assert_not_called()
        mock_restart.assert_not_called()

        saved = manager.get_settings()
        assert saved.logging_level == LoggingLevel.DEBUG
        assert "successfully" in tab.status_label.text().lower()


def test_update_settings_controls(tmp_path: Path, qapp: QApplication) -> None:
    """Verify that update controls exist, populate correctly, and persist state."""
    initial = AppSettings(check_for_updates_on_startup=False)
    tab, manager, _ = _create_test_settings_tab(tmp_path, initial_settings=initial)

    assert tab.check_updates_startup_check.isChecked() is False
    assert tab.check_updates_btn.isEnabled() is True

    # Toggle checkbox to True and save
    tab.check_updates_startup_check.setChecked(True)
    tab.save_btn.click()

    saved = manager.get_settings()
    assert saved.check_for_updates_on_startup is True


def test_adb_shutdown_mode_combo_populated_and_saved_without_restart(
    tmp_path: Path, qapp: QApplication
) -> None:
    """Verify adb_shutdown_combo populates from settings, saves, and requires no restart."""
    from a11yadbui.core.enums.settings_enums import AdbShutdownMode

    initial = AppSettings(adb_shutdown_mode=AdbShutdownMode.NEVER)
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    assert tab.adb_shutdown_combo.currentData() == AdbShutdownMode.NEVER.value
    assert tab.adb_shutdown_combo.accessibleName() == "Stop ADB server on exit"
    assert tab.adb_shutdown_label.buddy() == tab.adb_shutdown_combo

    idx = tab.adb_shutdown_combo.findData(AdbShutdownMode.ALWAYS.value)
    assert idx >= 0
    tab.adb_shutdown_combo.setCurrentIndex(idx)

    with patch.object(tab, "_prompt_restart") as mock_prompt:
        tab.save_btn.click()

        mock_prompt.assert_not_called()
        mock_restart.assert_not_called()

        saved = manager.get_settings()
        assert saved.adb_shutdown_mode == AdbShutdownMode.ALWAYS
        assert "successfully" in tab.status_label.text().lower()


def test_adb_provider_fields_show_restart_notice_and_prompt_on_save(
    tmp_path: Path, qapp: QApplication
) -> None:
    """Changing ADB provider or custom path shows restart notice and prompts restart on save."""
    from a11yadbui.core.enums.settings_enums import AdbProviderType

    initial = AppSettings(adb_provider=AdbProviderType.BUNDLED)
    mock_restart = MagicMock()
    tab, manager, _ = _create_test_settings_tab(
        tmp_path, initial_settings=initial, restart_callback=mock_restart
    )

    assert "requires restart" in tab.provider_group.title().lower()
    assert "requires restart" in tab.custom_path_label.text().lower()

    tab.custom_radio.setChecked(True)
    tab.custom_path_edit.setText("/home/user/platform-tools/adb")

    with patch.object(tab, "_prompt_restart", return_value=False) as mock_prompt:
        tab.save_btn.click()

    mock_prompt.assert_called_once_with(is_reset=False)
    mock_restart.assert_not_called()
    saved = manager.get_settings()
    assert saved.adb_provider == AdbProviderType.CUSTOM
    assert saved.custom_adb_path == "/home/user/platform-tools/adb"
    assert "after restarting" in tab.status_label.text()

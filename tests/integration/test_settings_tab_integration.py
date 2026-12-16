"""Headless Qt integration tests for SettingsTab and SettingsManager integration."""

import os
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.bootstrap import create_app
from a11yadbui.core.enums.settings_enums import AdbProviderType, ThemeMode
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository
from a11yadbui.presentation.tabs.settings_tab import SettingsTab
from tests.mocks.fake_adb import FakeAdbClient, FakeAdbResolver, FakeProcessRunner


def _get_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        return QApplication(["--platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


def test_settings_tab_initial_fields_and_accessibility(tmp_path: Path) -> None:
    """SettingsTab accurately displays current AppSettings on load and has accessible semantics."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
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

    tab = SettingsTab(settings_manager=manager, event_bus=bus)

    assert tab.accessibleName() == "Settings Tab"
    assert tab.bundled_radio.isChecked() is True
    assert tab.custom_radio.isChecked() is False
    assert tab.custom_path_edit.isEnabled() is False
    assert tab.browse_adb_btn.isEnabled() is False
    assert tab.test_adb_btn.isEnabled() is False

    assert tab.language_combo.currentData() == "en"
    assert tab.theme_combo.currentData() == "dark"
    assert tab.screenshot_dir_edit.text() == ""
    assert tab.recording_dir_edit.text() == ""
    assert tab.save_dir_edit.text() == ""
    assert tab.confirm_destructive_check.isChecked() is True
    assert tab.detailed_descriptions_check.isChecked() is False
    assert tab.logcat_buffer_spin.value() == 10000
    assert tab.logging_level_combo.currentData() == "info"


def test_settings_tab_provider_toggle(tmp_path: Path) -> None:
    """Toggling between bundled and custom provider dynamically enables/disables path fields."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=FakeProcessRunner(),
        event_bus=EventBus(),
        state=ApplicationState(),
    )

    tab = SettingsTab(settings_manager=manager)

    # Switch to Custom
    tab.custom_radio.setChecked(True)
    assert tab.custom_path_edit.isEnabled() is True
    assert tab.browse_adb_btn.isEnabled() is True
    assert tab.test_adb_btn.isEnabled() is True

    # Switch back to Bundled
    tab.bundled_radio.setChecked(True)
    assert tab.custom_path_edit.isEnabled() is False
    assert tab.browse_adb_btn.isEnabled() is False
    assert tab.test_adb_btn.isEnabled() is False


def test_settings_tab_save_and_reset(tmp_path: Path) -> None:
    """User input changes are persisted via Save Settings, and restored via Reset to Defaults."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=FakeProcessRunner(),
        event_bus=EventBus(),
        state=ApplicationState(),
    )

    tab = SettingsTab(settings_manager=manager)

    # 1. Modify controls
    tab.custom_radio.setChecked(True)
    tab.custom_path_edit.setText("C:\\custom\\adb.exe")

    ar_idx = tab.language_combo.findData("ar")
    tab.language_combo.setCurrentIndex(ar_idx)

    light_idx = tab.theme_combo.findData("light")
    tab.theme_combo.setCurrentIndex(light_idx)

    tab.screenshot_dir_edit.setText("D:\\SavedScreenshots")
    tab.recording_dir_edit.setText("D:\\SavedRecordings")
    tab.save_dir_edit.setText("D:\\SavedCaptures")
    tab.confirm_destructive_check.setChecked(False)
    tab.detailed_descriptions_check.setChecked(True)
    tab.logcat_buffer_spin.setValue(35000)

    # 2. Click Save
    with patch.object(tab, "_prompt_restart", return_value=False):
        tab.save_btn.click()

    saved = manager.get_settings()
    assert saved.adb_provider == AdbProviderType.CUSTOM
    assert saved.custom_adb_path == "C:\\custom\\adb.exe"
    assert saved.language == "ar"
    assert saved.theme == ThemeMode.LIGHT
    assert saved.screenshot_save_folder == "D:\\SavedScreenshots"
    assert saved.recording_save_folder == "D:\\SavedRecordings"
    assert saved.default_save_folder == "D:\\SavedCaptures"
    assert saved.confirm_destructive_actions is False
    assert saved.enable_detailed_accessible_descriptions is True
    assert saved.logcat_buffer_size == 35000
    assert "Settings saved" in tab.status_label.text()

    # 3. Click Reset to Defaults
    with patch.object(tab, "_prompt_restart", return_value=False):
        tab._confirm_reset = lambda: True  # type: ignore[method-assign]
        tab.reset_btn.click()

    reset_settings = manager.get_settings()
    assert reset_settings == AppSettings()
    assert tab.bundled_radio.isChecked() is True
    assert tab.custom_path_edit.text() == ""
    assert tab.language_combo.currentData() == "en"
    assert tab.theme_combo.currentData() == "dark"
    assert tab.screenshot_dir_edit.text() == ""
    assert tab.recording_dir_edit.text() == ""
    assert tab.save_dir_edit.text() == ""
    assert tab.confirm_destructive_check.isChecked() is True
    assert tab.detailed_descriptions_check.isChecked() is False
    assert tab.logcat_buffer_spin.value() == 10000
    assert tab.logging_level_combo.currentData() == "info"
    assert "Settings reset to defaults" in tab.status_label.text()


def test_settings_tab_high_contrast_theme(tmp_path: Path) -> None:
    """Selecting High Contrast theme persists ThemeMode.HIGH_CONTRAST properly."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=FakeProcessRunner(),
        event_bus=EventBus(),
        state=ApplicationState(),
    )

    tab = SettingsTab(settings_manager=manager)
    hc_idx = tab.theme_combo.findData(ThemeMode.HIGH_CONTRAST.value)
    assert hc_idx >= 0
    tab.theme_combo.setCurrentIndex(hc_idx)
    tab.save_btn.click()

    assert manager.get_settings().theme == ThemeMode.HIGH_CONTRAST

    # Reload tab to verify UI restoration
    new_tab = SettingsTab(settings_manager=manager)
    assert new_tab.theme_combo.currentData() == ThemeMode.HIGH_CONTRAST.value


def test_settings_tab_browse_buttons(tmp_path: Path) -> None:
    """Browse buttons trigger file and folder dialogs and update line edit texts."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=FakeProcessRunner(),
        event_bus=EventBus(),
        state=ApplicationState(),
    )

    tab = SettingsTab(settings_manager=manager)
    tab.custom_radio.setChecked(True)

    with patch(
        "PySide6.QtWidgets.QFileDialog.getOpenFileName",
        return_value=("C:\\Selected\\adb.exe", "All Files (*)"),
    ):
        tab.browse_adb_btn.click()
        assert tab.custom_path_edit.text() == "C:\\Selected\\adb.exe"

    with patch(
        "PySide6.QtWidgets.QFileDialog.getExistingDirectory",
        return_value="D:\\ChosenScreenshots",
    ):
        tab.browse_screenshot_btn.click()
        assert tab.screenshot_dir_edit.text() == "D:\\ChosenScreenshots"

    with patch(
        "PySide6.QtWidgets.QFileDialog.getExistingDirectory",
        return_value="D:\\ChosenRecordings",
    ):
        tab.browse_recording_btn.click()
        assert tab.recording_dir_edit.text() == "D:\\ChosenRecordings"

    with patch(
        "PySide6.QtWidgets.QFileDialog.getExistingDirectory",
        return_value="D:\\ChosenFolder",
    ):
        tab.browse_save_dir_btn.click()
        assert tab.save_dir_edit.text() == "D:\\ChosenFolder"


def test_settings_tab_test_adb_flow(tmp_path: Path) -> None:
    """Testing an ADB path runs asynchronously and updates status label with result."""
    qapp = _get_qapp()
    dummy_adb = tmp_path / "test_adb.exe"
    dummy_adb.touch()

    runner = FakeProcessRunner(
        default_stdout="Android Debug Bridge version 1.0.41",
        default_exit_code=0,
    )
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=runner,
        event_bus=EventBus(),
        state=ApplicationState(),
    )

    tab = SettingsTab(settings_manager=manager)
    tab.custom_radio.setChecked(True)

    # Case 1: Empty path test
    tab.custom_path_edit.setText("")
    tab.test_adb_btn.click()
    assert "Error: Please specify an ADB executable path" in tab.status_label.text()

    # Case 2: Valid path test
    tab.custom_path_edit.setText(str(dummy_adb))
    tab.test_adb_btn.click()

    # Wait for thread to finish and Qt signal to be dispatched
    deadline = time.time() + 2.0
    while time.time() < deadline and "ADB Test Succeeded" not in tab.status_label.text():
        qapp.processEvents()
        time.sleep(0.02)

    assert "ADB Test Succeeded: Android Debug Bridge version 1.0.41" in tab.status_label.text()


def test_bootstrap_composition_root_with_settings(tmp_path: Path) -> None:
    """Bootstrap composition root wires SettingsManager and JsonSettingsRepository properly."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "bootstrap_settings.json")
    adb = FakeAdbClient()

    context = create_app(
        adb_client=adb,
        settings_repository=repo,
        command_history_file=tmp_path / "command_history.json",
    )
    try:
        assert context.settings_manager is not None
        assert context.main_window.settings_tab is not None
        assert context.main_window.settings_tab.settings_manager is context.settings_manager
        assert context.state.settings["language"] == "en"
    finally:
        context.main_window.close()
        context.shutdown()


def test_settings_tab_dynamic_languages_populating(tmp_path: Path) -> None:
    """SettingsTab language combo box dynamically discovers and lists all installed languages."""
    from a11yadbui.application.services.language_service import LanguageService

    lang_dir = tmp_path / "languages"
    lang_dir.mkdir()
    for code, name, native in [
        ("en", "English", "English"),
        ("ar", "Arabic", "العربية"),
        ("fr", "French", "Français"),
    ]:
        pkg = lang_dir / code
        pkg.mkdir()
        (pkg / "language.json").write_text(
            f'{{"code": "{code}", "name": "{name}", "native_name": "{native}"}}',
            encoding="utf-8",
        )

    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=FakeProcessRunner(),
        event_bus=EventBus(),
        state=ApplicationState(),
    )
    lang_service = LanguageService(languages_dir=lang_dir)
    tab = SettingsTab(settings_manager=manager, language_service=lang_service)

    # Verify all 3 discovered languages are in combo box
    combo_data = [tab.language_combo.itemData(i) for i in range(tab.language_combo.count())]
    assert "ar" in combo_data
    assert "en" in combo_data
    assert "fr" in combo_data

    # Select French and save
    fr_idx = tab.language_combo.findData("fr")
    assert fr_idx >= 0
    tab.language_combo.setCurrentIndex(fr_idx)
    with patch.object(tab, "_prompt_restart", return_value=False):
        tab.save_btn.click()

    assert manager.get_settings().language == "fr"


def test_bootstrap_reconciles_missing_language(tmp_path: Path) -> None:
    """If saved language no longer exists on disk, bootstrap reconciles and falls back to en."""
    _get_qapp()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    # Save nonexistent language "xyz"
    repo.save(AppSettings(language="xyz"))

    context = create_app(
        adb_client=FakeAdbClient(),
        settings_repository=repo,
        command_history_file=tmp_path / "command_history.json",
    )
    try:
        # Saved language "xyz" was reconciled to installed fallback "en"
        assert context.settings_manager.get_settings().language == "en"
        assert context.state.settings["language"] == "en"
    finally:
        context.main_window.close()
        context.shutdown()

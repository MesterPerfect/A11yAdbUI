"""Tests for the reset confirmation and restart failure handling in SettingsTab."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

from a11yadbui.core.models.settings import AppSettings
from a11yadbui.presentation.dialogs.confirmation_dialog import ConfirmationDialog
from a11yadbui.presentation.tabs import settings_tab
from a11yadbui.presentation.tabs.settings_tab import SettingsTab, restart_application


def _tab(settings: AppSettings) -> tuple[SettingsTab, MagicMock]:
    manager = MagicMock()
    manager.get_settings.return_value = settings
    manager.reset_to_defaults.return_value = AppSettings()
    return SettingsTab(settings_manager=manager, language_service=MagicMock()), manager


def test_reset_requires_confirmation(qapp: QApplication) -> None:
    tab, manager = _tab(AppSettings(theme=AppSettings().theme))
    with patch.object(ConfirmationDialog, "confirm_action", return_value=False) as dialog:
        tab.reset_btn.click()
    dialog.assert_called_once()
    manager.reset_to_defaults.assert_not_called()

    with patch.object(ConfirmationDialog, "confirm_action", return_value=True):
        tab.reset_btn.click()
    manager.reset_to_defaults.assert_called_once()


def test_restart_failure_keeps_application_running(qapp: QApplication) -> None:
    with (
        patch.object(settings_tab.subprocess, "Popen", side_effect=OSError("boom")),
        patch.object(settings_tab.QMessageBox, "critical") as critical,
        patch.object(settings_tab.QApplication, "instance") as instance,
    ):
        assert restart_application() is False
    critical.assert_called_once()
    instance.return_value.quit.assert_not_called()


def test_restart_success_quits(qapp: QApplication) -> None:
    with (
        patch.object(settings_tab.subprocess, "Popen") as popen,
        patch.object(settings_tab.QApplication, "instance") as instance,
    ):
        assert restart_application() is True
    popen.assert_called_once()
    instance.return_value.quit.assert_called_once()


def test_save_reports_manual_restart_when_restart_fails(qapp: QApplication) -> None:
    tab, manager = _tab(AppSettings(language="ar"))
    tab._restart_callback = lambda: False  # type: ignore[assignment]
    tab.language_combo.addItem("English", "en")
    tab.language_combo.setCurrentIndex(tab.language_combo.findData("en"))
    with patch.object(tab, "_prompt_restart", return_value=True):
        tab.save_btn.click()
    manager.save_settings.assert_called_once()
    assert "after restarting" in tab.status_label.text()


def test_restart_detaches_new_instance_per_platform() -> None:
    windows = settings_tab._detached_process_options("win32")
    assert set(windows) == {"creationflags"}
    for platform in ("linux", "darwin"):
        assert settings_tab._detached_process_options(platform) == {"start_new_session": True}

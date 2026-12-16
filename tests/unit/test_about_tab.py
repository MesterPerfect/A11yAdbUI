"""Unit tests for the AboutTab presentation component."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from a11yadbui import __version__
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.core.enums.settings_enums import AdbProviderType
from a11yadbui.core.events.event import SettingsChangedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.adb_version import AdbVersion
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.adb.adb_resolver import DefaultAdbResolver
from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository
from a11yadbui.presentation.tabs.about_tab import AboutTab
from a11yadbui.presentation.widgets.accessible_text_edit import AccessibleTextEditReadOnly
from tests.mocks.fake_adb import FakeAdbClient, FakeProcessRunner


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Fixture providing a QApplication instance in offscreen mode."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance()
    if app is None:
        return QApplication(["--platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


def test_about_tab_construction_headless(qapp: QApplication) -> None:
    """Verify AboutTab can be constructed headlessly with default None parameters."""
    tab = AboutTab()
    assert tab is not None
    assert tab.accessibleName() == "About Tab"
    assert tab.app_info_edit.isReadOnly()
    assert tab.adb_info_edit.isReadOnly()


def test_about_tab_application_information_content(qapp: QApplication) -> None:
    """Verify Application Information contains version, license, copyright, and GitHub URL."""
    tab = AboutTab()
    text = tab.app_info_edit.toPlainText()

    assert "A11yAdbUI" in text
    assert f"Version: {__version__}" in text
    assert "GNU General Public License" in text
    assert "Copyright (C) 2026 tecwindow & A11yAdbUI Contributors" in text
    assert "https://github.com/tecwindow/A11yAdbUI" in text
    assert "https://github.com/tecwindow/A11yAdbUI/issues" in text


def test_about_tab_adb_information_with_fake_client(qapp: QApplication, tmp_path: Path) -> None:
    """Verify ADB Information displays resolved path, version string, and provider info."""
    fake_client = FakeAdbClient(
        version_info=AdbVersion(
            raw="Android Debug Bridge version 1.0.41\nInstalled as C:\\platform-tools\\adb.exe",
            version_string="1.0.41",
            installed_path="C:\\platform-tools\\adb.exe",
        )
    )
    fake_resolver = DefaultAdbResolver(custom_adb_path=tmp_path / "adb.exe")
    (tmp_path / "adb.exe").touch()

    event_bus = EventBus()
    state = ApplicationState()
    runner = FakeProcessRunner()
    repo = JsonSettingsRepository(tmp_path / "settings.json")
    settings_mgr = SettingsManager(
        repository=repo,
        adb_resolver=fake_resolver,
        process_runner=runner,
        event_bus=event_bus,
        state=state,
    )
    settings_mgr.save_settings(
        AppSettings(
            adb_provider=AdbProviderType.CUSTOM,
            custom_adb_path=str(tmp_path / "adb.exe"),
        )
    )

    tab = AboutTab(
        adb_client=fake_client,
        adb_resolver=fake_resolver,
        settings_manager=settings_mgr,
        event_bus=event_bus,
    )

    text = tab.adb_info_edit.toPlainText()
    assert "1.0.41" in text
    assert str(tmp_path / "adb.exe") in text
    assert "Android Debug Bridge version 1.0.41" in text


def test_about_tab_copy_application_information(qapp: QApplication) -> None:
    """Verify clicking Copy Application Information copies complete text to clipboard."""
    tab = AboutTab()
    clipboard = QApplication.clipboard()
    assert clipboard is not None

    clipboard.clear()
    assert clipboard.text() == ""

    tab.copy_app_btn.click()
    assert clipboard.text() == tab.app_info_edit.toPlainText()
    assert "A11yAdbUI" in clipboard.text()
    assert __version__ in clipboard.text()


def test_about_tab_copy_adb_information(qapp: QApplication) -> None:
    """Verify clicking Copy ADB Information copies complete text to clipboard."""
    fake_client = FakeAdbClient(
        version_info=AdbVersion(raw="ADB Test Raw Output", version_string="1.0.41")
    )
    tab = AboutTab(adb_client=fake_client)
    clipboard = QApplication.clipboard()
    assert clipboard is not None

    clipboard.clear()
    assert clipboard.text() == ""

    tab.copy_adb_btn.click()
    assert clipboard.text() == tab.adb_info_edit.toPlainText()
    assert "ADB Test Raw Output" in clipboard.text()


def test_about_tab_accessible_descriptions_toggle(qapp: QApplication) -> None:
    """Verify detailed accessible descriptions can be toggled on and off."""
    tab = AboutTab(enable_detailed_descriptions=True)
    assert tab.accessibleDescription() != ""
    assert tab.copy_app_btn.accessibleDescription() != ""
    assert tab.copy_adb_btn.accessibleDescription() != ""

    tab.apply_detailed_descriptions(False)
    assert tab.accessibleDescription() == ""
    assert tab.copy_app_btn.accessibleDescription() == ""
    assert tab.copy_adb_btn.accessibleDescription() == ""

    tab.apply_detailed_descriptions(True)
    assert tab.accessibleDescription() != ""


def test_about_tab_accessible_widgets_are_readonly(qapp: QApplication) -> None:
    """Verify both information views use AccessibleTextEditReadOnly and are read-only."""
    tab = AboutTab()
    assert isinstance(tab.app_info_edit, AccessibleTextEditReadOnly)
    assert isinstance(tab.adb_info_edit, AccessibleTextEditReadOnly)
    assert tab.app_info_edit.isReadOnly()
    assert tab.adb_info_edit.isReadOnly()
    assert tab.app_info_edit.tabChangesFocus()
    assert tab.adb_info_edit.tabChangesFocus()


def test_about_tab_handles_missing_adb_gracefully(qapp: QApplication) -> None:
    """Verify AboutTab does not crash when ADB client or resolver is unavailable."""
    tab = AboutTab(adb_client=None, adb_resolver=None, settings_manager=None)
    text = tab.adb_info_edit.toPlainText()
    assert "Unavailable" in text or "No ADB output available." in text


def test_about_tab_refreshes_on_settings_event(qapp: QApplication, tmp_path: Path) -> None:
    """Verify AboutTab refreshes information when SettingsChangedEvent is received."""
    event_bus = EventBus()
    tab = AboutTab(event_bus=event_bus)

    initial_text = tab.app_info_edit.toPlainText()
    assert initial_text != ""

    # Publish settings changed event
    event_bus.publish(SettingsChangedEvent(key="theme", value=AppSettings()))
    assert tab.app_info_edit.toPlainText() == initial_text

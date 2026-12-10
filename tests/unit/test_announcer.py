"""Tests for the shared screen reader announcement helper and its use across the UI."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtGui
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication, QLabel, QStatusBar

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.core.enums.command_mode import CommandMode
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.command_models import CommandExecutionResult
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.presentation.accessibility import announce
from a11yadbui.presentation.tabs.about_tab import AboutTab
from a11yadbui.presentation.tabs.devices_tab import DevicesTab
from a11yadbui.presentation.tabs.shell_tab import ShellTab
from a11yadbui.presentation.windows.main_window import MainWindow
from tests.mocks.fake_adb import FakeAdbClient


@pytest.fixture
def alerts() -> Iterator[list[object]]:
    """Capture Alert accessibility events raised through the announcer."""
    raised: list[object] = []

    def _record(event: object) -> None:
        if event.type() == QAccessible.Event.Alert:  # type: ignore[attr-defined]
            raised.append(event.object())  # type: ignore[attr-defined]

    with (
        patch(
            "a11yadbui.presentation.accessibility.announcer.QAccessible.isActive", return_value=True
        ),
        patch(
            "a11yadbui.presentation.accessibility.announcer.QAccessible.updateAccessibility",
            side_effect=_record,
        ),
    ):
        yield raised


def test_announce_updates_label_and_raises_alert(qapp: QApplication, alerts: list[object]) -> None:
    label = QLabel()
    announce(label, "Done.")
    assert label.text() == "Done."
    assert label.accessibleName() == "Done."
    assert alerts == [label]


def test_announce_without_alert_only_updates_text(qapp: QApplication, alerts: list[object]) -> None:
    bar = QStatusBar()
    announce(bar, "Quiet", alert=False)
    assert bar.currentMessage() == "Quiet"
    assert alerts == []


def test_shell_command_finished_is_announced(qapp: QApplication, alerts: list[object]) -> None:
    tab = ShellTab()
    result = CommandExecutionResult(
        command="devices",
        mode=CommandMode.ADB_CONSOLE,
        exit_code=3,
        stdout="",
        stderr="",
    )
    tab._display_result(result)
    assert "exit code 3" in tab.status_label.text()
    assert tab.status_label in alerts


def test_about_copy_buttons_give_feedback(qapp: QApplication, alerts: list[object]) -> None:
    tab = AboutTab()
    tab.copy_app_btn.click()
    assert tab.copy_status_label.text() == "Application information copied to clipboard."
    tab.copy_adb_btn.click()
    assert tab.copy_status_label.text() == "ADB information copied to clipboard."
    assert alerts.count(tab.copy_status_label) == 2


def test_status_bar_announces_outcome_only_after_leaving_origin_tab(
    qapp: QApplication, alerts: list[object]
) -> None:
    bus = EventBus()
    op_mgr = OperationManager(event_bus=bus, state=ApplicationState())
    window = MainWindow(operation_manager=op_mgr, event_bus=bus)
    window.apps_tab.refresh_packages = MagicMock()  # type: ignore[method-assign]

    first = op_mgr.create_operation(type="install_apk", message="Installing a.apk")
    op_mgr.start_operation(first)
    op_mgr.complete_operation(first.id, OperationResult(success=True, data="Installed a."))
    qapp.processEvents()
    assert window.status_bar.currentMessage() == "Installed a."
    assert window.status_bar not in alerts

    second = op_mgr.create_operation(type="install_apk", message="Installing b.apk")
    op_mgr.start_operation(second)
    window.tabs.setCurrentWidget(window.logcat_tab)
    op_mgr.complete_operation(second.id, OperationResult(success=True, data="Installed b."))
    qapp.processEvents()
    assert window.status_bar.currentMessage() == "Installed b."
    assert window.status_bar in alerts


def test_announce_emits_uia_announcement_event_with_politeness(qapp: QApplication) -> None:
    announcement_cls = getattr(QtGui, "QAccessibleAnnouncementEvent", None)
    if announcement_cls is None:
        pytest.skip("Qt < 6.8 does not provide QAccessibleAnnouncementEvent")

    events: list[tuple[object, str, object]] = []

    def _record(event: object) -> None:
        if isinstance(event, announcement_cls):
            events.append((event.object(), event.message(), event.politeness()))

    with (
        patch(
            "a11yadbui.presentation.accessibility.announcer.QAccessible.isActive",
            return_value=True,
        ),
        patch(
            "a11yadbui.presentation.accessibility.announcer.QAccessible.updateAccessibility",
            side_effect=_record,
        ),
    ):
        label = QLabel()
        announce(label, "Error: host missing", assertive=True)
        announce(label, "Status updated", assertive=False)

    assert len(events) == 2
    assert events[0] == (
        label,
        "Error: host missing",
        QAccessible.AnnouncementPoliteness.Assertive,
    )
    assert events[1] == (
        label,
        "Status updated",
        QAccessible.AnnouncementPoliteness.Polite,
    )


def test_devices_tab_validation_and_disconnect_announce_assertively(qapp: QApplication) -> None:
    announcement_cls = getattr(QtGui, "QAccessibleAnnouncementEvent", None)
    if announcement_cls is None:
        pytest.skip("Qt < 6.8 does not provide QAccessibleAnnouncementEvent")

    announced: list[tuple[object, str]] = []

    def _record(event: object) -> None:
        if isinstance(event, announcement_cls):
            announced.append((event.object(), event.message()))

    bus = EventBus()
    state = ApplicationState()
    manager = DeviceManager(FakeAdbClient(devices=[]), bus, state)
    tab = DevicesTab(device_manager=manager, event_bus=bus)
    try:
        with (
            patch(
                "a11yadbui.presentation.accessibility.announcer.QAccessible.isActive",
                return_value=True,
            ),
            patch(
                "a11yadbui.presentation.accessibility.announcer.QAccessible.updateAccessibility",
                side_effect=_record,
            ),
        ):
            tab.wireless_ip_edit.clear()
            tab.connect_btn.click()

            tab.pair_ip_edit.clear()
            tab.pair_btn.click()

            tab.disconnect_btn.click()
            qapp.processEvents()

        messages = [msg for _, msg in announced]
        assert any("device IP address or host" in m for m in messages)
        assert any("pairing IP address or host" in m for m in messages)
        assert any("Disconnected" in m for m in messages)
    finally:
        tab.dispose()
        tab.deleteLater()

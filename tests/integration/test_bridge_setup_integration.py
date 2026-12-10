"""Tests for offering the companion app and showing what it reports."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.bridge_manager import BridgeManager
from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.bridge import BridgeState, BundledBridge
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.core.operations.operation_result import OperationError, OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository
from a11yadbui.presentation.dialogs.bridge_offer_dialog import BridgeOfferDialog
from a11yadbui.presentation.helpers import bridge_setup as bridge_setup_module
from a11yadbui.presentation.helpers.bridge_setup import BridgeSetup
from a11yadbui.presentation.windows.main_window import MainWindow
from tests.mocks.fake_adb import FakeAdbClient, FakeAdbResolver, FakeProcessRunner

PHONE = Device(serial="phone", state=DeviceState.CONNECTED, model="Pixel_7")
ICON_ID = "sha256:" + "a" * 64


class Harness:
    """A main window with a fake device and companion app."""

    def __init__(self, qapp: QApplication, tmp_path: Path) -> None:
        self.qapp = qapp
        self.adb = FakeAdbClient(devices=[])
        self.state = ApplicationState()
        self.bus = EventBus()
        self.devices = DeviceManager(self.adb, self.bus, self.state)
        self.operations = OperationManager(self.bus, self.state)
        self.bridge = MagicMock(spec=BridgeManager)
        self.bridge.bundled = BundledBridge(tmp_path / "bridge.apk", 1)
        self.bridge.get_state.return_value = BridgeState.NOT_INSTALLED
        self.packages = PackageManager(self.adb, self.operations, self.bus, self.state, self.bridge)
        self.packages.list_packages = MagicMock(return_value=[])  # type: ignore[method-assign]
        self.packages.install_bridge = MagicMock(  # type: ignore[method-assign]
            return_value=OperationResult(success=True, data="Connected")
        )
        self.settings = SettingsManager(
            JsonSettingsRepository(tmp_path / "settings.json"),
            FakeAdbResolver(),
            FakeProcessRunner(),
            self.bus,
            self.state,
        )
        self.window = MainWindow(
            device_manager=self.devices,
            operation_manager=self.operations,
            package_manager=self.packages,
            settings_manager=self.settings,
            event_bus=self.bus,
        )
        self.window._startup_update_timer.stop()
        self.window.show()
        assert self.window.bridge_setup is not None
        self.setup: BridgeSetup = self.window.bridge_setup
        self.ask = MagicMock(return_value=(False, False))
        self.setup._ask = self.ask  # type: ignore[method-assign]
        self.show_failure = MagicMock()
        self.setup._show_failure = self.show_failure  # type: ignore[method-assign]

    def connect(self, device: Device = PHONE) -> None:
        self.adb.devices = [device]
        self.devices.refresh_devices()

    def until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 5
        while not condition():
            assert time.monotonic() < deadline, "timed out"
            self.qapp.processEvents()
            time.sleep(0.01)

    def settle(self) -> None:
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.qapp.processEvents()
            time.sleep(0.01)


@pytest.fixture
def harness(qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    monkeypatch.setattr(bridge_setup_module, "RETRY_MS", 20)
    return Harness(qapp, tmp_path)


def test_offer_names_the_device_and_is_made_once(harness: Harness) -> None:
    harness.connect()
    harness.until(lambda: harness.ask.called)
    harness.devices.select_device(None)
    harness.devices.select_device("phone")
    harness.settle()

    harness.ask.assert_called_once_with("Pixel 7", False)
    harness.packages.install_bridge.assert_not_called()  # type: ignore[attr-defined]


def test_wireless_devices_get_the_offer_too(harness: Harness) -> None:
    harness.connect(Device(serial="192.168.1.5:5555", state=DeviceState.CONNECTED))
    harness.until(lambda: harness.ask.called)


def test_accepting_installs_and_reloads_apps(harness: Harness) -> None:
    harness.ask.return_value = (True, False)
    harness.connect()
    harness.until(lambda: harness.packages.install_bridge.called)  # type: ignore[attr-defined]
    list_packages = harness.packages.list_packages
    harness.until(lambda: list_packages.call_count >= 2)  # type: ignore[attr-defined]
    harness.show_failure.assert_not_called()


def test_install_waits_for_the_running_operation(harness: Harness) -> None:
    harness.ask.return_value = (True, False)
    blocker = harness.operations.create_operation(type="blocker")
    harness.operations.start_operation(blocker)
    harness.connect()
    harness.until(lambda: harness.ask.called)
    harness.settle()
    harness.packages.install_bridge.assert_not_called()  # type: ignore[attr-defined]

    harness.operations.complete_operation(blocker.id)
    harness.until(lambda: harness.packages.install_bridge.called)  # type: ignore[attr-defined]


def test_failed_install_is_shown(harness: Harness) -> None:
    harness.ask.return_value = (True, False)
    harness.packages.install_bridge.return_value = OperationResult(  # type: ignore[attr-defined]
        success=False, error=OperationError("No space", technical_details="INSTALL_FAILED")
    )
    harness.connect()
    harness.until(lambda: harness.show_failure.called)
    harness.show_failure.assert_called_once_with("No space", "INSTALL_FAILED")


def test_dont_ask_again_is_saved_and_shown_in_settings(harness: Harness) -> None:
    harness.ask.return_value = (False, True)
    harness.connect()
    harness.until(lambda: not harness.window.settings_tab.offer_bridge_check.isChecked())
    assert harness.settings.get_settings().offer_bridge_install is False

    # Saving the Settings tab must not turn the offer back on.
    harness.window.settings_tab._on_save_settings()
    assert harness.settings.get_settings().offer_bridge_install is False

    harness.connect(Device(serial="second", state=DeviceState.CONNECTED))
    harness.devices.select_device("second")
    harness.settle()
    harness.ask.assert_called_once()


def test_old_companion_app_gets_an_update_offer(harness: Harness) -> None:
    harness.bridge.get_state.return_value = BridgeState.OUTDATED
    harness.connect()
    harness.until(lambda: harness.ask.called)
    harness.ask.assert_called_once_with("Pixel 7", True)


@pytest.mark.parametrize(
    "state", [BridgeState.INSTALLED, BridgeState.UNSUPPORTED, BridgeState.UNKNOWN]
)
def test_no_offer_when_not_needed(harness: Harness, state: BridgeState) -> None:
    harness.bridge.get_state.return_value = state
    harness.connect()
    harness.until(lambda: harness.bridge.get_state.called)
    harness.settle()
    harness.ask.assert_not_called()


def test_no_offer_before_usb_debugging_is_authorized(harness: Harness) -> None:
    harness.connect(Device(serial="phone", state=DeviceState.UNAUTHORIZED))
    harness.settle()
    harness.ask.assert_not_called()

    harness.connect()
    harness.until(lambda: harness.ask.called)


def test_offer_waits_for_open_dialogs(harness: Harness) -> None:
    other = BridgeOfferDialog("x", update=False, parent=harness.window)
    other.show()
    harness.connect()
    harness.settle()
    harness.ask.assert_not_called()

    other.close()
    harness.until(lambda: harness.ask.called)


def test_dialog_tells_screen_readers_the_question(qapp: QApplication) -> None:
    dialog = BridgeOfferDialog("Pixel 7", update=False)
    assert "Pixel 7" in dialog.message_label.text()
    assert dialog.accessibleDescription() == dialog.message_label.text()
    assert dialog.install_button.isDefault()


def _png() -> bytes:
    pixmap = QPixmap(8, 8)
    pixmap.fill()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")  # type: ignore[call-overload]
    return bytes(buffer.data().data())


def test_apps_tab_shows_names_and_icons(harness: Harness) -> None:
    harness.bridge.get_state.return_value = BridgeState.INSTALLED
    harness.packages.list_packages.return_value = [  # type: ignore[attr-defined]
        PackageInfo("com.whatsapp", label="واتساب", icon_id=ICON_ID),
        PackageInfo("com.other"),
    ]
    png = _png()
    harness.bridge.load_icons.side_effect = lambda serial, packages, on_icons, is_stopped: on_icons(
        {ICON_ID: png}
    )
    table = harness.window.apps_tab.table

    harness.connect()

    def icon_shown() -> bool:
        item = table.item(0, 0)
        return item is not None and not item.icon().isNull()

    harness.until(icon_shown)
    assert table.item(0, 0).text() == "واتساب"
    assert table.item(0, 0).toolTip() == "com.whatsapp"
    assert table.item(1, 0).icon().isNull()

    # Icons survive filtering, and are not requested again.
    harness.window.apps_tab.search_input.setText("واتساب")
    assert icon_shown()
    harness.window.apps_tab.refresh_packages()
    harness.settle()
    harness.bridge.load_icons.assert_called_once()

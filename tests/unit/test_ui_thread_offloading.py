"""Verify synchronous ADB calls triggered from tabs run as background operations."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.logcat_manager import LogcatManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.presentation.dialogs.app_details_dialog import AppDetailsDialog
from a11yadbui.presentation.helpers.background import OP_WIRELESS_CONNECT, run_in_background
from a11yadbui.presentation.tabs.about_tab import AboutTab
from a11yadbui.presentation.tabs.apps_tab import AppsTab
from a11yadbui.presentation.tabs.devices_tab import DevicesTab
from a11yadbui.presentation.tabs.logcat_tab import LogcatTab
from tests.mocks.fake_adb import FakeAdbClient


@pytest.fixture(autouse=True)
def _finish_background_workers(qapp: QApplication) -> Iterator[None]:
    """Let every worker a test started finish before its widgets are destroyed.

    The tests return as soon as the UI shows a result, while the worker thread may
    still be delivering its last signals. The shared cleanup then deletes the
    widgets under that thread, which intermittently crashed the test process
    (segfault on Linux, heap corruption on Windows).
    """
    before = set(threading.enumerate())
    yield
    deadline = time.time() + 5.0
    while time.time() < deadline:
        qapp.processEvents()
        if not [t for t in threading.enumerate() if t not in before and t.is_alive()]:
            break
        time.sleep(0.01)
    qapp.processEvents()


def _wait_until(qapp: QApplication, predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _managers(devices: list[Device]) -> tuple[EventBus, ApplicationState, OperationManager]:
    bus = EventBus()
    state = ApplicationState(devices=devices, current_device=devices[0] if devices else None)
    return bus, state, OperationManager(event_bus=bus, state=state)


def test_run_in_background_rejects_duplicate_type(qapp: QApplication) -> None:
    bus, _state, op_mgr = _managers([])
    release = threading.Event()
    assert run_in_background(op_mgr, op_type="x", message="", task=lambda: release.wait(2))
    assert not run_in_background(op_mgr, op_type="x", message="", task=lambda: None)
    release.set()
    assert _wait_until(qapp, lambda: not op_mgr.has_active_operation(exclusive_only=False))


def test_devices_refresh_runs_off_ui_thread(qapp: QApplication) -> None:
    client = FakeAdbClient(devices=[])
    bus, state, op_mgr = _managers([])
    manager = DeviceManager(adb_client=client, event_bus=bus, state=state)
    tab = DevicesTab(device_manager=manager, event_bus=bus, operation_manager=op_mgr)

    threads: list[str] = []
    original = manager.refresh_devices

    def _spy() -> list[Device]:
        threads.append(threading.current_thread().name)
        return original()

    manager.refresh_devices = _spy  # type: ignore[method-assign]
    client.devices = [Device(serial="NEW1", state=DeviceState.CONNECTED)]
    tab.refresh_btn.click()

    assert _wait_until(qapp, lambda: tab.table.rowCount() == 1)
    assert threads and threads[0] != threading.main_thread().name


def test_wireless_connect_is_a_tracked_operation(qapp: QApplication) -> None:
    bus, state, op_mgr = _managers([])
    manager = DeviceManager(adb_client=FakeAdbClient(devices=[]), event_bus=bus, state=state)
    started: list[str] = []

    def _spy_start(op: Any) -> None:
        started.append(op.type)
        OperationManager.start_operation(op_mgr, op)

    op_mgr.start_operation = MagicMock(side_effect=_spy_start)  # type: ignore[method-assign]
    manager.connect_wireless = MagicMock(  # type: ignore[method-assign]
        return_value=OperationResult(success=True, data="connected to 10.0.0.2:5555")
    )
    tab = DevicesTab(device_manager=manager, event_bus=bus, operation_manager=op_mgr)
    tab.wireless_ip_edit.setText("10.0.0.2")
    tab.connect_btn.click()

    assert _wait_until(qapp, lambda: "connected to" in tab.wireless_status_label.text())
    assert started == [OP_WIRELESS_CONNECT]


def test_about_tab_queries_adb_version_off_ui_thread(qapp: QApplication) -> None:
    bus, _state, op_mgr = _managers([])
    client = FakeAdbClient()
    threads: list[str] = []
    original = client.get_version

    def _spy() -> Any:
        threads.append(threading.current_thread().name)
        return original()

    client.get_version = _spy  # type: ignore[method-assign]
    tab = AboutTab(adb_client=client, event_bus=bus, operation_manager=op_mgr)

    assert _wait_until(qapp, lambda: "ADB Version" in tab.adb_info_edit.toPlainText())
    assert threads and threading.main_thread().name not in threads


def test_app_details_loaded_off_ui_thread(qapp: QApplication) -> None:
    dev = Device(serial="D1", state=DeviceState.CONNECTED)
    client = FakeAdbClient(devices=[dev])
    bus, state, op_mgr = _managers([dev])
    dev_mgr = DeviceManager(adb_client=client, event_bus=bus, state=state)
    pkg_mgr = PackageManager(
        adb_client=client, operation_manager=op_mgr, event_bus=bus, state=state
    )
    pkg = PackageInfo(package_name="com.example.one", label="One")
    pkg_mgr.list_packages = MagicMock(return_value=[pkg])  # type: ignore[method-assign]
    threads: list[str] = []

    def _details(serial: str, package_name: str) -> PackageInfo:
        threads.append(threading.current_thread().name)
        return pkg

    pkg_mgr.get_package_details = _details  # type: ignore[method-assign]
    tab = AppsTab(
        package_manager=pkg_mgr, device_manager=dev_mgr, operation_manager=op_mgr, event_bus=bus
    )
    assert _wait_until(qapp, lambda: tab.table.rowCount() == 1)
    tab.table.selectRow(0)

    with patch.object(AppDetailsDialog, "exec", return_value=0) as mock_exec:
        tab.details_btn.click()
        assert _wait_until(qapp, lambda: mock_exec.called)
    assert threads and threads[0] != threading.main_thread().name


def test_logcat_stop_does_not_wait_for_worker(qapp: QApplication) -> None:
    dev = Device(serial="L1", state=DeviceState.CONNECTED)
    client = FakeAdbClient(devices=[dev])
    bus, state, op_mgr = _managers([dev])
    logcat_mgr = LogcatManager(
        adb_client=client, operation_manager=op_mgr, event_bus=bus, state=state
    )
    tab = LogcatTab(logcat_manager=logcat_mgr, event_bus=bus)
    logcat_mgr.stop_logcat = MagicMock(  # type: ignore[method-assign]
        return_value=OperationResult(success=True)
    )
    tab._on_stop_clicked()
    logcat_mgr.stop_logcat.assert_called_once_with(timeout=0)

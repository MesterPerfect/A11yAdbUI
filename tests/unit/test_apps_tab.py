"""Unit tests for the AppsTab presentation component."""

from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.core.operations.operation_result import OperationError, OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.presentation.tabs.apps_tab import AppsTab
from tests.mocks.fake_adb import FakeAdbClient


def _create_test_apps_tab(
    devices: list[Device] | None = None,
    packages: list[PackageInfo] | None = None,
) -> tuple[AppsTab, PackageManager, OperationManager, EventBus]:
    devs = devices or [Device(serial="device123", state=DeviceState.CONNECTED, model="Pixel 7")]
    client = FakeAdbClient(devices=devs)
    event_bus = EventBus()
    state = ApplicationState(devices=devs, current_device=devs[0])
    dev_mgr = DeviceManager(adb_client=client, event_bus=event_bus, state=state)
    op_mgr = OperationManager(event_bus=event_bus, state=state)
    pkg_mgr = PackageManager(
        adb_client=client,
        operation_manager=op_mgr,
        event_bus=event_bus,
        state=state,
    )
    if packages is not None:
        pkg_mgr.list_packages = MagicMock(return_value=packages)  # type: ignore[method-assign]

    tab = AppsTab(
        package_manager=pkg_mgr,
        device_manager=dev_mgr,
        operation_manager=op_mgr,
        event_bus=event_bus,
    )
    return tab, pkg_mgr, op_mgr, event_bus


def test_apps_tab_initial_ui(qapp: QApplication) -> None:
    """Verify AppsTab initializes with device ready status and controls."""
    tab, _, _, _ = _create_test_apps_tab()
    if tab._current_worker is not None:
        tab._current_worker.join(timeout=2.0)
    qapp.processEvents()

    assert tab.install_btn.isEnabled() is True
    assert tab.refresh_btn.isEnabled() is True


def test_apps_tab_operation_started_sets_status_and_busy(qapp: QApplication) -> None:
    """Verify operation start updates status label and disables interactive action buttons."""
    tab, _, op_mgr, _ = _create_test_apps_tab()
    op = op_mgr.create_operation(
        type="install_apk", cancellable=True, message="Installing test.apk..."
    )
    tab._active_op_ids.add(op.id)

    tab._on_operation_started_ui(op.id, op.message)

    assert "Installing test.apk..." in tab.status_label.text()
    assert tab.install_btn.isEnabled() is False
    assert tab.refresh_btn.isEnabled() is False


def test_apps_tab_operation_completed_success_and_silent_refresh(qapp: QApplication) -> None:
    """Verify operation success sets success message and preserves it across silent refresh."""
    sample_pkgs = [
        PackageInfo(package_name="com.example.app1", label="App 1", is_system_app=False),
        PackageInfo(package_name="com.example.app2", label="App 2", is_system_app=True),
    ]
    tab, pkg_mgr, op_mgr, _ = _create_test_apps_tab(packages=sample_pkgs)

    op = op_mgr.create_operation(
        type="install_apk", cancellable=True, message="Installing test.apk..."
    )
    tab._active_op_ids.add(op.id)

    result = OperationResult(success=True, data="Application installed successfully.")
    tab._on_operation_completed_ui(op.id, result)

    # Status must show success message, not scanning message
    assert tab.status_label.text() == "Application installed successfully."
    assert tab.install_btn.isEnabled() is True


def test_apps_tab_operation_completed_failure_shows_error(qapp: QApplication) -> None:
    """Verify failed operation displays error message clearly."""
    tab, _, op_mgr, _ = _create_test_apps_tab()

    op = op_mgr.create_operation(
        type="install_apk", cancellable=True, message="Installing test.apk..."
    )
    tab._active_op_ids.add(op.id)

    result = OperationResult(
        success=False,
        error=OperationError(message="INSTALL_FAILED_INSUFFICIENT_STORAGE"),
    )
    tab._on_operation_completed_ui(op.id, result)

    assert "INSTALL_FAILED_INSUFFICIENT_STORAGE" in tab.status_label.text()
    assert tab.install_btn.isEnabled() is True


def test_apps_tab_controls_busy_toggle(qapp: QApplication) -> None:
    """Verify _set_controls_busy disables and enables controls properly."""
    tab, _, _, _ = _create_test_apps_tab()

    tab._set_controls_busy(True)
    assert tab.install_btn.isEnabled() is False
    assert tab.refresh_btn.isEnabled() is False
    assert tab.uninstall_btn.isEnabled() is False

    tab._set_controls_busy(False)
    assert tab.install_btn.isEnabled() is True
    assert tab.refresh_btn.isEnabled() is True
    assert tab.force_system_uninstall_check.isEnabled() is True


def test_apps_tab_force_system_uninstall_checkbox(qapp: QApplication) -> None:
    """Verify stronger system removal checkbox state and forwarding to PackageManager."""
    from unittest.mock import patch

    from a11yadbui.presentation.dialogs.confirmation_dialog import ConfirmationDialog

    pkg = PackageInfo(package_name="com.miui.videoplayer", label="Mi Video", is_system_app=True)
    tab, pkg_mgr, _, _ = _create_test_apps_tab(packages=[pkg])
    if tab._current_worker is not None:
        tab._current_worker.join(timeout=2.0)
    qapp.processEvents()

    assert tab.force_system_uninstall_check.isChecked() is False
    assert tab.force_system_uninstall_check.isEnabled() is True
    assert "stronger" in tab.force_system_uninstall_check.accessibleName().lower()

    tab.table.selectRow(0)
    qapp.processEvents()

    pkg_mgr.uninstall_package = MagicMock(  # type: ignore[method-assign]
        return_value=OperationResult(success=True, data="Done")
    )
    tab.force_system_uninstall_check.setChecked(True)

    with patch.object(ConfirmationDialog, "confirm_action", return_value=True) as mock_confirm:
        tab.on_uninstall_clicked()
        assert "stronger removal commands" in mock_confirm.call_args.kwargs["message"].lower()

    if tab._current_worker is not None:
        tab._current_worker.join(timeout=2.0)
    qapp.processEvents()

    pkg_mgr.uninstall_package.assert_called_once_with(
        serial="device123",
        package_name="com.miui.videoplayer",
        force_system=True,
    )

"""Unit tests for the AppsTab presentation component."""

import sys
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


def test_confirmation_dialog_optional_checkbox_accessibility(qapp: QApplication) -> None:
    """ConfirmationDialog supports an optional accessible checkbox and description."""
    from unittest.mock import patch

    from PySide6.QtWidgets import QDialog

    from a11yadbui.presentation.dialogs.confirmation_dialog import ConfirmationDialog

    dlg = ConfirmationDialog(
        title="Uninstall - Mi Video",
        message="Confirm uninstall",
        confirm_button_text="Uninstall",
        checkbox_text="Try stronger removal co&mmands for system apps",
        checkbox_description="Tries user-0 removal and disable fallbacks.",
        enable_detailed_descriptions=True,
    )
    assert dlg.option_checkbox is not None
    assert dlg.option_checked is False
    assert dlg.option_checkbox.accessibleName() == "Try stronger removal commands for system apps"
    assert "user-0" in dlg.option_checkbox.accessibleDescription()

    dlg.apply_detailed_descriptions(False)
    assert dlg.option_checkbox.accessibleDescription() == ""

    dlg.option_checkbox.setChecked(True)
    assert dlg.option_checked is True

    results: list[bool] = []
    with patch.object(ConfirmationDialog, "exec", return_value=QDialog.DialogCode.Accepted):
        accepted = ConfirmationDialog.confirm_action(
            parent=None,
            title="t",
            message="m",
            checkbox_text="Try &option",
            checkbox_checked=True,
            on_checkbox_result=results.append,
        )
    assert accepted is True
    assert results == [True]


def _capture_msgboxes():  # type: ignore[no-untyped-def]
    from unittest.mock import patch

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    real_cls = QMessageBox
    captured: list[tuple[str, str, QMessageBox.Icon, Qt.TextFormat]] = []

    class RecordingMessageBox(real_cls):  # type: ignore[misc, valid-type]
        def exec(self) -> int:
            # macOS shows the heading as the text and the body as informative text.
            body = f"{self.text()}\n{self.informativeText()}".strip()
            captured.append((self.windowTitle(), body, self.icon(), self.textFormat()))
            return int(real_cls.StandardButton.Ok)

    return captured, patch("a11yadbui.presentation.tabs.apps_tab.QMessageBox", RecordingMessageBox)


def test_apps_tab_uninstall_dialog_checkbox_and_msgbox(qapp: QApplication) -> None:
    """Uninstall shows checkbox in dialog, forwards choice, and displays result in QMessageBox."""
    from unittest.mock import patch

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    from a11yadbui.presentation.dialogs.confirmation_dialog import ConfirmationDialog

    pkg = PackageInfo(package_name="com.miui.videoplayer", label="Mi Video", is_system_app=True)
    tab, pkg_mgr, _, _ = _create_test_apps_tab(packages=[pkg])
    if tab._current_worker is not None:
        tab._current_worker.join(timeout=2.0)
    qapp.processEvents()

    assert not hasattr(tab, "force_system_uninstall_check")

    tab.table.selectRow(0)
    qapp.processEvents()

    pkg_mgr.uninstall_package = MagicMock(  # type: ignore[method-assign]
        return_value=OperationResult(
            success=True,
            data="Package 'com.miui.videoplayer' uninstalled for the current user (user 0).",
        )
    )

    def _fake_confirm(*args: object, **kwargs: object) -> bool:
        assert "stronger removal" in str(kwargs.get("checkbox_text", "")).lower()
        cb = kwargs.get("on_checkbox_result")
        if callable(cb):
            cb(True)
        return True

    shown_boxes, msgbox_patch = _capture_msgboxes()

    with (
        patch.object(ConfirmationDialog, "confirm_action", side_effect=_fake_confirm),
        msgbox_patch,
    ):
        tab.on_uninstall_clicked()
        if tab._current_worker is not None:
            tab._current_worker.join(timeout=2.0)
        qapp.processEvents()

    pkg_mgr.uninstall_package.assert_called_once_with(
        serial="device123",
        package_name="com.miui.videoplayer",
        force_system=True,
    )
    assert len(shown_boxes) == 1
    title, body, icon, fmt = shown_boxes[0]
    # macOS has no title bar text for message boxes; the heading leads the text there.
    assert "Uninstall Complete" in (title, body.splitlines()[0])
    assert "user 0" in body
    assert icon == QMessageBox.Icon.Information
    assert fmt == Qt.TextFormat.PlainText


def test_apps_tab_uninstall_failure_shows_details_in_msgbox(qapp: QApplication) -> None:
    """Failed uninstall displays both summary error and technical details in QMessageBox."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    pkg = PackageInfo(package_name="com.miui.videoplayer", label="Mi Video", is_system_app=True)
    tab, _, op_mgr, _ = _create_test_apps_tab(packages=[pkg])
    if tab._current_worker is not None:
        tab._current_worker.join(timeout=2.0)
    qapp.processEvents()

    op = op_mgr.create_operation(
        type="uninstall_package", cancellable=False, message="Uninstalling"
    )
    tab._active_op_ids.add(op.id)

    shown_boxes, msgbox_patch = _capture_msgboxes()

    fail_result = OperationResult(
        success=False,
        error=OperationError(
            message="Could not remove or disable 'com.miui.videoplayer'.",
            technical_details="pm uninstall --user 0: Failure [-1000]",
        ),
    )

    with msgbox_patch:
        tab._on_operation_completed_ui(op.id, fail_result)

    assert len(shown_boxes) == 1
    title, body, icon, fmt = shown_boxes[0]
    # macOS has no title bar text for message boxes; the heading leads the text there.
    assert "Uninstall Failed" in (title, body.splitlines()[0])
    assert "Could not remove or disable 'com.miui.videoplayer'." in body
    assert "pm uninstall --user 0: Failure [-1000]" in body
    assert icon == QMessageBox.Icon.Warning
    assert fmt == Qt.TextFormat.PlainText


def test_message_box_heading_is_visible_on_macos(qapp: QApplication) -> None:
    """macOS ignores message box titles, so the heading must also be in the text."""
    from PySide6.QtWidgets import QMessageBox

    from a11yadbui.presentation.helpers.message_box import set_message_box_content

    mac_box = QMessageBox()
    set_message_box_content(mac_box, "Uninstall Failed", "details", platform="darwin")
    assert mac_box.text() == "Uninstall Failed"
    assert mac_box.informativeText() == "details"

    windows_box = QMessageBox()
    set_message_box_content(windows_box, "Uninstall Failed", "details", platform="win32")
    if sys.platform != "darwin":  # Qt on macOS does not keep message box titles at all.
        assert windows_box.windowTitle() == "Uninstall Failed"
    assert windows_box.text() == "details"
    assert windows_box.informativeText() == ""

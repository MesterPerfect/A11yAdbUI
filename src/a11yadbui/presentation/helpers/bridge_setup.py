"""Offers to install the companion app when a device connects, and installs it."""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.errors.adb_error import OperationAlreadyRunningError
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    OperationCompletedEvent,
    OperationFailedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.bridge import BridgeState
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.localization import _
from a11yadbui.presentation.dialogs.bridge_offer_dialog import BridgeOfferDialog
from a11yadbui.presentation.helpers.background import OP_BRIDGE_CHECK, run_in_background
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions

logger = logging.getLogger(__name__)

OP_INSTALL_BRIDGE = "install_bridge"
RETRY_MS = 1000


class BridgeSetup(QObject):
    """Asks once per device and session, and only while nothing else needs the user."""

    installed = Signal()

    # EventBus callbacks and workers run on background threads: marshal to the UI thread.
    _device_changed = Signal(object)
    _state_ready = Signal(str, object)
    _operation_ended = Signal(str, object, str)

    def __init__(
        self,
        window: QWidget,
        package_manager: PackageManager,
        device_manager: DeviceManager,
        operation_manager: OperationManager,
        settings_manager: SettingsManager,
        event_bus: EventBus,
    ) -> None:
        # No Qt parent: Qt would delete this with the window, while a worker may still emit from it.
        super().__init__()
        self._window = window
        self._package_manager = package_manager
        self._device_manager = device_manager
        self._operation_manager = operation_manager
        self._settings_manager = settings_manager
        self._asked: set[str] = set()
        self._install_op_id: str | None = None
        self._disposed = False

        self._device_changed.connect(self._on_device_changed)
        self._state_ready.connect(self._on_state_ready)
        self._operation_ended.connect(self._on_operation_ended)
        self._subscriptions = EventSubscriptions(event_bus)
        self._subscriptions.subscribe(
            CurrentDeviceChangedEvent, lambda e: self._device_changed.emit(e.device)
        )
        self._subscriptions.subscribe(
            OperationCompletedEvent,
            lambda e: self._operation_ended.emit(e.operation_id, e.result, ""),
        )
        self._subscriptions.subscribe(
            OperationFailedEvent,
            lambda e: self._operation_ended.emit(e.operation_id, None, e.error),
        )

    def dispose(self) -> None:
        """Stop reacting to devices."""
        self._disposed = True
        self._subscriptions.unsubscribe_all()

    def install_manually(self) -> None:
        """Install or reinstall the companion app on the active device on user request."""
        if self._disposed:
            return
        bridge = self._package_manager.bridge_manager
        if bridge is None or bridge.bundled is None:
            self._show_failure(_("This copy of A11yAdbUI has no companion app."), None)
            return
        device = self._device_manager.get_current_device()
        if device is None or device.state != DeviceState.CONNECTED:
            return
        if self._install_op_id is not None:
            return
        self._install(device.serial)

    def _retry(self, action: Callable[[], None]) -> None:
        """Run ``action`` again shortly."""
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(action)
        timer.timeout.connect(timer.deleteLater)
        timer.start(RETRY_MS)

    def _active_device(self, serial: str) -> Device | None:
        """Return the active device if it is still this one and connected."""
        device = self._device_manager.get_current_device()
        if device is None or device.serial != serial or device.state != DeviceState.CONNECTED:
            return None
        return device

    def _on_device_changed(self, device: Device | None) -> None:
        if device is not None and device.state == DeviceState.CONNECTED:
            self._check(device.serial)

    def _check(self, serial: str) -> None:
        """Look for the companion app on the device."""
        bridge = self._package_manager.bridge_manager
        if (
            self._disposed
            or bridge is None
            or bridge.bundled is None
            or serial in self._asked
            or self._active_device(serial) is None
            or not self._settings_manager.get_settings().offer_bridge_install
        ):
            return

        def _task() -> None:
            try:
                state = bridge.get_state(serial)
            except Exception as e:
                logger.warning("Could not look for the companion app on %s: %s", serial, e)
                state = BridgeState.UNKNOWN
            self._state_ready.emit(serial, state)

        if not run_in_background(
            self._operation_manager,
            op_type=OP_BRIDGE_CHECK,
            message=_("Looking for the companion app..."),
            task=_task,
        ):
            self._retry(lambda: self._check(serial))

    def _on_state_ready(self, serial: str, state: BridgeState) -> None:
        if state in (BridgeState.NOT_INSTALLED, BridgeState.OUTDATED):
            self._offer(serial, state)

    def _offer(self, serial: str, state: BridgeState) -> None:
        device = self._active_device(serial)
        if self._disposed or device is None or serial in self._asked:
            return
        if not self._window.isVisible() or QApplication.activeModalWidget() is not None:
            self._retry(lambda: self._offer(serial, state))
            return

        self._asked.add(serial)
        accepted, dont_ask = self._ask(
            (device.model or serial).replace("_", " "), state == BridgeState.OUTDATED
        )
        if dont_ask:
            settings = self._settings_manager.get_settings()
            self._settings_manager.save_settings(
                dataclasses.replace(settings, offer_bridge_install=False)
            )
        if accepted:
            self._install(serial)

    def _ask(self, device_name: str, update: bool) -> tuple[bool, bool]:
        """Show the offer. Returns whether it was accepted, and whether to stop asking."""
        dialog = BridgeOfferDialog(device_name, update=update, parent=self._window)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return accepted, dialog.dont_ask_check.isChecked()

    def _install(self, serial: str) -> None:
        if self._disposed:
            return
        operation = self._operation_manager.create_operation(
            type=OP_INSTALL_BRIDGE, message=_("Installing the companion app...")
        )

        def _task(context: OperationTaskContext) -> OperationResult:
            return self._package_manager.install_bridge(
                serial, report=lambda message: context.report_progress(None, message)
            )

        self._install_op_id = operation.id
        worker = OperationWorker(operation, _task, self._operation_manager)
        try:
            worker.run_async()
        except OperationAlreadyRunningError:
            # Connecting a device also lists its applications: wait for that to end.
            self._operation_manager.unregister_worker(operation.id)
            self._retry(lambda: self._install(serial))

    def _on_operation_ended(self, op_id: str, result: object, error: str) -> None:
        if op_id != self._install_op_id:
            return
        self._install_op_id = None
        if isinstance(result, OperationResult) and result.success:
            self.installed.emit()
            return
        details = None
        if isinstance(result, OperationResult) and result.error is not None:
            error, details = result.error.message, result.error.technical_details
        self._show_failure(error, details)

    def _show_failure(self, error: str, details: str | None) -> None:
        box = QMessageBox(self._window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(_("Companion app"))
        box.setText(error)
        if details:
            box.setInformativeText(details)
        box.exec()

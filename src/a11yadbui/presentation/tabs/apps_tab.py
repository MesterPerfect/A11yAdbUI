"""Apps tab displaying installed Android applications with accessible actions."""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.errors.adb_error import OperationAlreadyRunningError
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    OperationCancelledEvent,
    OperationCompletedEvent,
    OperationFailedEvent,
    OperationStartedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.localization import _, ngettext
from a11yadbui.presentation.accessibility import (
    FocusKeeper,
    announce,
    apply_accessible_descriptions,
)
from a11yadbui.presentation.dialogs.app_details_dialog import AppDetailsDialog
from a11yadbui.presentation.dialogs.confirmation_dialog import ConfirmationDialog
from a11yadbui.presentation.helpers.background import (
    OP_APP_ICONS,
    OP_PACKAGE_DETAILS,
    run_in_background,
)
from a11yadbui.presentation.helpers.message_box import set_message_box_content
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions
from a11yadbui.presentation.widgets.accessible_table import AccessibleTableWidget


class AppsSignalBridge(QObject):
    """Bridges background thread operations to Qt UI thread."""

    device_changed = Signal(object)
    operation_started = Signal(str, str)
    operation_completed = Signal(str, object)
    operation_failed = Signal(str, str)
    operation_cancelled = Signal(str)
    details_ready = Signal(object)
    details_failed = Signal(str)
    icons_ready = Signal(object)


class AppsTab(QWidget):
    """Tab displaying installed Android packages and management actions."""

    def __init__(
        self,
        package_manager: PackageManager | None = None,
        device_manager: DeviceManager | None = None,
        operation_manager: OperationManager | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
        settings_manager: SettingsManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_manager = settings_manager
        self.package_manager = package_manager
        self.device_manager = device_manager
        self.operation_manager = operation_manager
        self.event_bus = event_bus
        self._subscriptions = EventSubscriptions(event_bus)
        self._enable_detailed_descriptions = (
            enable_detailed_descriptions if enable_detailed_descriptions is not None else False
        )

        self.setAccessibleName(_("Applications Tab"))

        self._all_packages: list[PackageInfo] = []
        self._displayed_packages: list[PackageInfo] = []
        self._active_op_ids: set[str] = set()
        self._current_worker: OperationWorker | None = None
        self._silent_refresh: bool = False
        # Serial each in-flight list_packages operation was started for.
        self._list_op_serials: dict[str, str] = {}
        # Serial the currently displayed package list belongs to.
        self._packages_serial: str | None = None
        # A refresh requested while another exclusive operation was running.
        self._refresh_pending: bool = False
        self._pending_refresh_silent: bool = True
        # Running install_apk operation, if any (the only cancellable Apps operation).
        self._install_op_id: str | None = None

        # Icons received from the companion app, by icon ID.
        self._icons: dict[str, QIcon] = {}
        # Raised to stop icon loading that is no longer wanted.
        self._icons_generation: int = 0
        # Icons were needed while another loading task was still stopping.
        self._icons_pending: bool = False

        self._signal_bridge = AppsSignalBridge()
        self._signal_bridge.device_changed.connect(self._update_device_state)
        self._signal_bridge.operation_started.connect(self._on_operation_started_ui)
        self._signal_bridge.operation_completed.connect(self._on_operation_completed_ui)
        self._signal_bridge.operation_failed.connect(self._on_operation_failed_ui)
        self._signal_bridge.operation_cancelled.connect(self._on_operation_cancelled_ui)
        self._signal_bridge.details_ready.connect(self._show_details_dialog)
        self._signal_bridge.details_failed.connect(self._on_details_failed)
        self._signal_bridge.icons_ready.connect(self._on_icons_ready)

        self._init_ui()
        self._subscribe_events()
        self._update_device_state()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # Status summary label
        self.status_label = QLabel(_("Initializing applications view..."), self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Application list summary"))
        layout.addWidget(self.status_label)

        # Filter bar
        filter_layout = QHBoxLayout()
        filter_layout.setSpacing(8)

        search_label = QLabel(_("Search:"), self)
        filter_layout.addWidget(search_label)

        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText(_("Filter packages by name or package ID..."))
        self.search_input.setAccessibleName(_("Search applications"))
        self.search_input.textChanged.connect(self._apply_filter)
        filter_layout.addWidget(self.search_input)

        type_label = QLabel(_("Show:"), self)
        filter_layout.addWidget(type_label)

        self.type_combo = QComboBox(self)
        self.type_combo.addItems(
            [_("All Applications"), _("User Applications"), _("System Applications")]
        )
        self.type_combo.setAccessibleName(_("Filter application type"))
        self.type_combo.currentIndexChanged.connect(self._apply_filter)
        filter_layout.addWidget(self.type_combo)

        self.refresh_btn = QPushButton(_("&Refresh"), self)
        self.refresh_btn.setAccessibleName(_("Refresh applications list"))
        self.refresh_btn.clicked.connect(self.refresh_packages)
        filter_layout.addWidget(self.refresh_btn)

        layout.addLayout(filter_layout)

        # Applications Table
        self.table = AccessibleTableWidget(self)
        self.table.setColumnCount(4)
        self.table.setIconSize(QSize(24, 24))
        self.table.setHorizontalHeaderLabels(
            [_("Application / Package"), _("Type"), _("Status"), _("Version")]
        )
        self.table.set_accessible_name(_("Installed Android Applications"))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu_requested)
        layout.addWidget(self.table)
        # The table stays enabled while busy, so focus is parked there.
        self._focus_keeper = FocusKeeper(self.table)

        # Action Buttons Layout
        actions_layout = QHBoxLayout()
        actions_layout.setSpacing(6)

        self.install_btn = QPushButton(_("Install A&PK..."), self)
        self.install_btn.setAccessibleName(_("Install APK"))
        self.install_btn.clicked.connect(self.on_install_apk_clicked)
        actions_layout.addWidget(self.install_btn)

        # adb install can be cancelled by terminating the process.
        self.cancel_install_btn = QPushButton(_("Cancel Installati&on"), self)
        self.cancel_install_btn.setAccessibleName(_("Cancel APK installation"))
        self.cancel_install_btn.setEnabled(False)
        self.cancel_install_btn.clicked.connect(self.on_cancel_install_clicked)
        actions_layout.addWidget(self.cancel_install_btn)

        self.launch_btn = QPushButton(_("Launc&h"), self)
        self.launch_btn.setAccessibleName(_("Launch selected application"))
        self.launch_btn.clicked.connect(self.on_launch_clicked)
        actions_layout.addWidget(self.launch_btn)

        self.force_stop_btn = QPushButton(_("&Force Stop"), self)
        self.force_stop_btn.setAccessibleName(_("Force stop selected application"))
        self.force_stop_btn.clicked.connect(self.on_force_stop_clicked)
        actions_layout.addWidget(self.force_stop_btn)

        self.details_btn = QPushButton(_("&View Details"), self)
        self.details_btn.setAccessibleName(_("View application details"))
        self.details_btn.clicked.connect(self.on_details_clicked)
        actions_layout.addWidget(self.details_btn)

        self.clear_data_btn = QPushButton(_("Clear Da&ta"), self)
        self.clear_data_btn.setAccessibleName(_("Clear application data"))
        self.clear_data_btn.clicked.connect(self.on_clear_data_clicked)
        actions_layout.addWidget(self.clear_data_btn)

        self.toggle_enable_btn = QPushButton(_("D&isable"), self)
        self.toggle_enable_btn.setAccessibleName(_("Enable or disable application"))
        self.toggle_enable_btn.clicked.connect(self.on_toggle_enable_clicked)
        actions_layout.addWidget(self.toggle_enable_btn)

        self.uninstall_btn = QPushButton(_("&Uninstall"), self)
        self.uninstall_btn.setAccessibleName(_("Uninstall application"))
        self.uninstall_btn.clicked.connect(self.on_uninstall_clicked)
        actions_layout.addWidget(self.uninstall_btn)

        layout.addLayout(actions_layout)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)

    def dispose(self) -> None:
        """Unsubscribe every EventBus handler registered by this view."""
        self._icons_generation += 1
        self._subscriptions.unsubscribe_all()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for AppsTab controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _(
                "Manage installed Android applications, install APKs, uninstall, and view details."
            ),
            self.search_input: _("Type text to filter the applications table."),
            self.refresh_btn: _("Reload installed packages from active device."),
            self.table: _("List of installed applications. Navigate with Up and Down arrow keys."),
            self.install_btn: _("Select and install an APK file onto the device."),
            self.cancel_install_btn: _(
                "Stop the APK installation that is in progress. "
                "Available only while an installation is running."
            ),
            self.launch_btn: _("Launch selected application on the active device."),
            self.force_stop_btn: _("Force stop selected application processes."),
            self.details_btn: _("View application details dialog."),
            self.clear_data_btn: _("Destructive action. Deletes application data and cache."),
            self.toggle_enable_btn: _("Enable or disable selected application."),
            self.uninstall_btn: _("Destructive action. Removes the application from the device."),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _set_status_message(self, message: str, is_alert: bool = False) -> None:
        """Update status label and announce accessibility event for assistive tech."""
        announce(self.status_label, message, alert=is_alert)

    def _set_controls_busy(self, busy: bool) -> None:
        """Disable or re-enable controls while an asynchronous operation is running."""
        if busy:
            buttons = self._busy_controls()
            self._focus_keeper.park(buttons)
            for button in buttons:
                button.setEnabled(False)
        else:
            if self._install_op_id is None:
                self._focus_keeper.park([self.cancel_install_btn])
                self.cancel_install_btn.setEnabled(False)
            is_connected = bool(self._get_active_serial())
            self.refresh_btn.setEnabled(is_connected)
            self.install_btn.setEnabled(is_connected)
            self.search_input.setEnabled(is_connected)
            self.type_combo.setEnabled(is_connected)
            self._on_table_selection_changed()
            self._focus_keeper.restore(alternatives=[self.install_btn])

    def on_cancel_install_clicked(self) -> None:
        """Request cancellation of the running APK installation."""
        if self._install_op_id is None or self.operation_manager is None:
            return
        if self.operation_manager.request_cancellation(self._install_op_id):
            self._focus_keeper.park([self.cancel_install_btn])
            self.cancel_install_btn.setEnabled(False)
            self._set_status_message(_("Cancelling installation..."), is_alert=True)

    def _busy_controls(self) -> list[QWidget]:
        return [
            self.refresh_btn,
            self.install_btn,
            self.launch_btn,
            self.force_stop_btn,
            self.details_btn,
            self.clear_data_btn,
            self.toggle_enable_btn,
            self.uninstall_btn,
        ]

    def _subscribe_events(self) -> None:
        if self.event_bus is None:
            return

        def handle_current_device(event: CurrentDeviceChangedEvent) -> None:
            # EventBus callbacks may run on background threads: marshal to the UI thread.
            self._signal_bridge.device_changed.emit(event.device)

        def handle_op_started(event: OperationStartedEvent) -> None:
            self._signal_bridge.operation_started.emit(event.operation.id, event.operation.message)

        def handle_op_completed(event: OperationCompletedEvent) -> None:
            self._signal_bridge.operation_completed.emit(event.operation_id, event.result)

        def handle_op_failed(event: OperationFailedEvent) -> None:
            self._signal_bridge.operation_failed.emit(event.operation_id, event.error)

        def handle_op_cancelled(event: OperationCancelledEvent) -> None:
            self._signal_bridge.operation_cancelled.emit(event.operation_id)

        self._subscriptions.subscribe(CurrentDeviceChangedEvent, handle_current_device)
        self._subscriptions.subscribe(OperationStartedEvent, handle_op_started)
        self._subscriptions.subscribe(OperationCompletedEvent, handle_op_completed)
        self._subscriptions.subscribe(OperationFailedEvent, handle_op_failed)
        self._subscriptions.subscribe(OperationCancelledEvent, handle_op_cancelled)

    def _get_active_serial(self) -> str | None:
        if self.device_manager is None:
            return None
        current = self.device_manager.get_current_device()
        if current and current.state == DeviceState.CONNECTED:
            return current.serial
        return None

    def _update_device_state(self, device: Device | None = None) -> None:
        if device is None and self.device_manager:
            device = self.device_manager.get_current_device()

        is_connected = device is not None and device.state == DeviceState.CONNECTED
        if not is_connected:
            self._focus_keeper.park(
                [self.refresh_btn, self.install_btn, self.search_input, self.type_combo]
            )
        self.refresh_btn.setEnabled(is_connected)
        self.install_btn.setEnabled(is_connected)
        self.search_input.setEnabled(is_connected)
        self.type_combo.setEnabled(is_connected)

        if not is_connected or device is None:
            self._clear_packages()
            self._set_status_message(
                _(
                    "No connected Android device selected. "
                    "Select an active device in the Devices tab."
                )
            )
            self._update_action_buttons_state(None)
        else:
            if device.serial != self._packages_serial:
                # Never show another device's packages under this device's name.
                self._clear_packages()
            self._set_status_message(
                _("Active Device: {serial}. Ready.").format(serial=device.serial)
            )
            self.refresh_packages()

    def _clear_packages(self) -> None:
        self._icons.clear()
        self._icons_generation += 1
        self._icons_pending = False
        self.table.setRowCount(0)
        self._all_packages = []
        self._displayed_packages = []
        self._packages_serial = None

    def refresh_packages(self, silent: bool = False) -> None:
        """Fetch package list asynchronously via OperationManager and OperationWorker.

        If another exclusive operation is running, the refresh is deferred until it ends.
        """
        serial = self._get_active_serial()
        if not serial or not self.package_manager or not self.operation_manager:
            return

        if self.operation_manager.has_active_operation():
            self._pending_refresh_silent = (
                silent if not self._refresh_pending else self._pending_refresh_silent and silent
            )
            self._refresh_pending = True
            return

        self._refresh_pending = False
        self._silent_refresh = silent
        op = self.operation_manager.create_operation(
            type="list_packages",
            cancellable=False,
            message=_("Discovering installed packages..."),
        )
        self._active_op_ids.add(op.id)
        self._list_op_serials[op.id] = serial

        def worker_task(ctx: OperationTaskContext) -> list[PackageInfo]:
            assert self.package_manager is not None
            return self.package_manager.list_packages(serial=serial, filter_type="all")

        worker = OperationWorker(
            operation=op,
            task=worker_task,
            operation_manager=self.operation_manager,
        )
        self._current_worker = worker
        if not silent:
            self._set_status_message(_("Scanning packages from device..."), is_alert=False)
        worker.run_async()

    def _on_operation_started_ui(self, op_id: str, message: str) -> None:
        if op_id in self._active_op_ids:
            op = self.operation_manager.get_operation(op_id) if self.operation_manager else None
            if op and op.type == "list_packages" and self._silent_refresh:
                return
            self._set_status_message(message or _("Operation in progress..."), is_alert=True)
            self._set_controls_busy(True)

    def _run_pending_refresh(self) -> None:
        """Start a refresh that was deferred because another operation was running."""
        if self._refresh_pending and self.operation_manager is not None:
            if not self.operation_manager.has_active_operation():
                self.refresh_packages(silent=self._pending_refresh_silent)

    def _load_icons(self) -> None:
        """Load the icons of the listed applications in the background."""
        bridge = self.package_manager.bridge_manager if self.package_manager else None
        serial = self._packages_serial
        wanted = [p for p in self._all_packages if p.icon_id and p.icon_id not in self._icons]
        if bridge is None or serial is None or not wanted:
            return

        self._icons_generation += 1
        generation = self._icons_generation

        def _task() -> None:
            bridge.load_icons(
                serial,
                wanted,
                on_icons=self._signal_bridge.icons_ready.emit,
                is_stopped=lambda: self._icons_generation != generation,
            )

        self._icons_pending = not run_in_background(
            self.operation_manager,
            op_type=OP_APP_ICONS,
            message=_("Loading application icons..."),
            task=_task,
        )

    def _load_pending_icons(self) -> None:
        if self._icons_pending:
            self._icons_pending = False
            self._load_icons()

    def _on_icons_ready(self, icons: dict[str, bytes]) -> None:
        for icon_id, data in icons.items():
            pixmap = QPixmap()
            # A broken image gives an empty icon, so it is not requested again.
            pixmap.loadFromData(data)
            self._icons[icon_id] = QIcon(pixmap)
        for row, pkg in enumerate(self._displayed_packages):
            if pkg.icon_id in icons:
                item = self.table.item(row, 0)
                if item is not None:
                    item.setIcon(self._icons[pkg.icon_id])

    def _on_operation_completed_ui(self, op_id: str, result: Any) -> None:
        self._load_pending_icons()
        if op_id not in self._active_op_ids:
            self._run_pending_refresh()
            return
        self._active_op_ids.discard(op_id)
        list_serial = self._list_op_serials.pop(op_id, None)
        self._clear_install_op(op_id)
        self._set_controls_busy(False)

        op = self.operation_manager.get_operation(op_id) if self.operation_manager else None
        if not op:
            self._run_pending_refresh()
            return

        if op.type == "list_packages" and isinstance(result, list):
            active_serial = self._get_active_serial()
            if list_serial is not None and list_serial != active_serial:
                # The active device changed while listing: discard the stale result.
                self._silent_refresh = False
                self.refresh_packages()
                return
            self._all_packages = result
            self._packages_serial = list_serial or active_serial
            self._apply_filter()
            self._load_icons()
        elif isinstance(result, OperationResult):
            if not result.success:
                err_msg = result.error_message or _("Unknown error")
                self._set_status_message(
                    _("Operation failed: {error}").format(error=err_msg), is_alert=True
                )
                if op.type == "uninstall_package":
                    details = (
                        result.error.technical_details
                        if result.error and result.error.technical_details
                        else ""
                    )
                    self._show_uninstall_result(success=False, message=err_msg, details=details)
            else:
                success_msg = (
                    result.data
                    if (isinstance(result.data, str) and result.data)
                    else _("Operation completed successfully.")
                )
                self._set_status_message(success_msg, is_alert=True)
                if op.type in {
                    "install_apk",
                    "uninstall_package",
                    "enable_package",
                    "disable_package",
                    "clear_data",
                }:
                    self.refresh_packages(silent=True)
                if op.type == "uninstall_package":
                    self._show_uninstall_result(success=True, message=success_msg)
        else:
            self._set_status_message(_("Operation completed successfully."), is_alert=True)
        self._run_pending_refresh()

    def _on_operation_failed_ui(self, op_id: str, error: str) -> None:
        self._load_pending_icons()
        if op_id not in self._active_op_ids:
            self._run_pending_refresh()
            return
        self._active_op_ids.discard(op_id)
        self._list_op_serials.pop(op_id, None)
        self._clear_install_op(op_id)
        self._set_controls_busy(False)
        fail_msg = _("Operation failed: {error}").format(error=error)
        self._set_status_message(fail_msg, is_alert=True)
        op = self.operation_manager.get_operation(op_id) if self.operation_manager else None
        if op and op.type == "uninstall_package":
            self._show_uninstall_result(success=False, message=fail_msg)
        self._run_pending_refresh()

    def _show_uninstall_result(
        self,
        *,
        success: bool,
        message: str,
        details: str = "",
    ) -> None:
        """Display uninstall outcome and optional technical details in a message box."""
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if success:
            box.setIcon(QMessageBox.Icon.Information)
            set_message_box_content(box, _("Uninstall Complete"), message)
        else:
            box.setIcon(QMessageBox.Icon.Warning)
            body = f"{message}\n\n{_('Technical details:')}\n{details}" if details else message
            set_message_box_content(box, _("Uninstall Failed"), body)
        box.exec()

    def _clear_install_op(self, op_id: str) -> None:
        if op_id == self._install_op_id:
            self._install_op_id = None

    def _on_operation_cancelled_ui(self, op_id: str) -> None:
        if op_id in self._active_op_ids:
            self._active_op_ids.discard(op_id)
            self._list_op_serials.pop(op_id, None)
            self._clear_install_op(op_id)
            self._set_controls_busy(False)
            self._set_status_message(_("Operation cancelled."), is_alert=True)
        self._run_pending_refresh()

    def _apply_filter(self) -> None:
        search_query = self.search_input.text().strip().lower()
        filter_index = self.type_combo.currentIndex()  # 0: All, 1: User, 2: System

        filtered: list[PackageInfo] = []
        for pkg in self._all_packages:
            if filter_index == 1 and pkg.is_system_app:
                continue
            if filter_index == 2 and not pkg.is_system_app:
                continue

            if search_query:
                match_name = search_query in pkg.package_name.lower()
                match_label = pkg.label and search_query in pkg.label.lower()
                if not (match_name or match_label):
                    continue

            filtered.append(pkg)

        self._displayed_packages = filtered
        self._populate_table(filtered)

    def _populate_table(self, packages: list[PackageInfo]) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(len(packages))

        for row, pkg in enumerate(packages):
            item_name = QTableWidgetItem(pkg.display_name)
            item_name.setToolTip(pkg.package_name)
            if pkg.icon_id in self._icons:
                item_name.setIcon(self._icons[pkg.icon_id])
            item_type = QTableWidgetItem(pkg.app_type_label)
            item_status = QTableWidgetItem(pkg.state_label)
            item_version = QTableWidgetItem(pkg.version_name or "—")

            self.table.setItem(row, 0, item_name)
            self.table.setItem(row, 1, item_type)
            self.table.setItem(row, 2, item_status)
            self.table.setItem(row, 3, item_version)

        self.table.blockSignals(False)
        if self._silent_refresh:
            self._silent_refresh = False
        else:
            self._set_status_message(
                ngettext(
                    "Showing {shown} of {total} application.",
                    "Showing {shown} of {total} applications.",
                    len(self._all_packages),
                ).format(shown=len(packages), total=len(self._all_packages))
            )
        self._on_table_selection_changed()

    def _get_selected_package(self) -> PackageInfo | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        idx = rows[0].row()
        if 0 <= idx < len(self._displayed_packages):
            return self._displayed_packages[idx]
        return None

    def _on_table_selection_changed(self) -> None:
        selected = self._get_selected_package()
        self._update_action_buttons_state(selected)

    def _update_action_buttons_state(self, package: PackageInfo | None) -> None:
        serial = self._get_active_serial()
        has_device = serial is not None
        has_selection = package is not None and has_device

        if not has_selection:
            self._focus_keeper.park(
                [
                    self.launch_btn,
                    self.force_stop_btn,
                    self.details_btn,
                    self.clear_data_btn,
                    self.toggle_enable_btn,
                    self.uninstall_btn,
                ]
            )
        self.launch_btn.setEnabled(has_selection)
        self.force_stop_btn.setEnabled(has_selection)
        self.details_btn.setEnabled(has_selection)
        self.clear_data_btn.setEnabled(has_selection)
        self.uninstall_btn.setEnabled(has_selection)

        if has_selection and package:
            self.toggle_enable_btn.setEnabled(True)
            if package.is_enabled:
                self.toggle_enable_btn.setText(_("D&isable"))
                self.toggle_enable_btn.setAccessibleName(
                    _("Disable application {name}").format(name=package.display_name)
                )
            else:
                self.toggle_enable_btn.setText(_("E&nable"))
                self.toggle_enable_btn.setAccessibleName(
                    _("Enable application {name}").format(name=package.display_name)
                )
        else:
            self.toggle_enable_btn.setEnabled(False)
            self.toggle_enable_btn.setText(_("D&isable"))

    def create_context_menu(self) -> QMenu | None:
        """Create and configure the context menu for the currently selected application."""
        pkg = self._get_selected_package()
        if not pkg:
            return None

        menu = QMenu(self)
        menu.setAccessibleName(_("Application Actions"))
        if self._enable_detailed_descriptions:
            menu.setAccessibleDescription(_("Context menu for managing the selected application."))
        else:
            menu.setAccessibleDescription("")

        launch_act = menu.addAction(_("Launc&h"))
        launch_act.setEnabled(self.launch_btn.isEnabled())
        launch_act.triggered.connect(self.on_launch_clicked)

        force_stop_act = menu.addAction(_("&Force Stop"))
        force_stop_act.setEnabled(self.force_stop_btn.isEnabled())
        force_stop_act.triggered.connect(self.on_force_stop_clicked)

        details_act = menu.addAction(_("&View Details"))
        details_act.setEnabled(self.details_btn.isEnabled())
        details_act.triggered.connect(self.on_details_clicked)

        clear_data_act = menu.addAction(_("Clear Da&ta"))
        clear_data_act.setEnabled(self.clear_data_btn.isEnabled())
        clear_data_act.triggered.connect(self.on_clear_data_clicked)

        toggle_act = menu.addAction(self.toggle_enable_btn.text())
        toggle_act.setEnabled(self.toggle_enable_btn.isEnabled())
        toggle_act.triggered.connect(self.on_toggle_enable_clicked)

        uninstall_act = menu.addAction(_("&Uninstall"))
        uninstall_act.setEnabled(self.uninstall_btn.isEnabled())
        uninstall_act.triggered.connect(self.on_uninstall_clicked)

        return menu

    def _on_table_context_menu_requested(self, pos: QPoint) -> None:
        """Handle context menu invocation via right-click or keyboard."""
        item = self.table.itemAt(pos)
        if item is not None:
            self.table.selectRow(item.row())

        pkg = self._get_selected_package()
        if not pkg:
            return

        menu = self.create_context_menu()
        if not menu:
            return

        if item is not None:
            global_pos = self.table.viewport().mapToGlobal(pos)
        else:
            cur_row = self.table.currentRow()
            cur_item = self.table.item(cur_row, 0)
            if cur_item is not None:
                rect = self.table.visualItemRect(cur_item)
                global_pos = self.table.viewport().mapToGlobal(rect.center())
            else:
                global_pos = self.table.viewport().mapToGlobal(pos)

        self._show_context_menu(menu, global_pos)
        self.table.setFocus()

    def _show_context_menu(self, menu: QMenu, global_pos: QPoint) -> None:
        """Display the context menu at global screen position."""
        menu.exec(global_pos)

    def on_install_apk_clicked(self) -> None:
        """Open file dialog and execute APK installation asynchronously."""
        serial = self._get_active_serial()
        if not serial or not self.package_manager or not self.operation_manager:
            return

        file_path, _filter = QFileDialog.getOpenFileName(
            self,
            _("Select APK to Install"),
            "",
            _("Android Package (*.apk);;All Files (*)"),
        )
        if not file_path:
            return

        path = Path(file_path)
        op = self.operation_manager.create_operation(
            type="install_apk",
            cancellable=True,
            message=_("Installing {name}...").format(name=path.name),
        )

        def task(ctx: OperationTaskContext) -> OperationResult:
            assert self.package_manager is not None
            return self.package_manager.install_apk(
                serial=serial,
                apk_path=path,
                reinstall=True,
                cancellation_token=ctx.cancellation_token,
            )

        self._install_op_id = op.id
        self.cancel_install_btn.setEnabled(True)
        self._run_async_operation(op, task)

    def _confirm_destructive(
        self,
        *,
        title: str,
        message: str,
        confirm_text: str,
        checkbox_text: str | None = None,
        checkbox_checked: bool = False,
        checkbox_description: str | None = None,
        on_checkbox_result: Callable[[bool], None] | None = None,
    ) -> bool:
        """Ask for confirmation unless the user disabled confirmations in Settings."""
        if self.settings_manager is not None:
            if not self.settings_manager.get_settings().confirm_destructive_actions:
                return True
        if checkbox_text is None:
            return ConfirmationDialog.confirm_action(
                parent=self,
                title=title,
                message=message,
                confirm_text=confirm_text,
                enable_detailed_descriptions=self._enable_detailed_descriptions,
            )
        return ConfirmationDialog.confirm_action(
            parent=self,
            title=title,
            message=message,
            confirm_text=confirm_text,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            checkbox_text=checkbox_text,
            checkbox_checked=checkbox_checked,
            checkbox_description=checkbox_description,
            on_checkbox_result=on_checkbox_result,
        )

    def on_launch_clicked(self) -> None:
        """Launch the selected application."""
        pkg = self._get_selected_package()
        serial = self._get_active_serial()
        if not pkg or not serial or not self.package_manager or not self.operation_manager:
            return

        op = self.operation_manager.create_operation(
            type="launch_package",
            cancellable=False,
            message=_("Launching {name}...").format(name=pkg.display_name),
        )

        def task(ctx: OperationTaskContext) -> OperationResult:
            assert self.package_manager is not None
            return self.package_manager.launch_package(serial=serial, package_name=pkg.package_name)

        self._run_async_operation(op, task)

    def on_force_stop_clicked(self) -> None:
        """Force stop the selected application."""
        pkg = self._get_selected_package()
        serial = self._get_active_serial()
        if not pkg or not serial or not self.package_manager or not self.operation_manager:
            return

        op = self.operation_manager.create_operation(
            type="force_stop",
            cancellable=False,
            message=_("Force stopping {name}...").format(name=pkg.display_name),
        )

        def task(ctx: OperationTaskContext) -> OperationResult:
            assert self.package_manager is not None
            return self.package_manager.force_stop(serial=serial, package_name=pkg.package_name)

        self._run_async_operation(op, task)

    def on_details_clicked(self) -> None:
        """Display details dialog for selected package."""
        pkg = self._get_selected_package()
        serial = self._get_active_serial()
        if not pkg or not serial or not self.package_manager:
            return

        package_manager = self.package_manager
        package_name = pkg.package_name

        def _task() -> PackageInfo:
            try:
                details = package_manager.get_package_details(
                    serial=serial, package_name=package_name
                )
            except Exception as e:
                self._signal_bridge.details_failed.emit(str(e))
                raise
            details = dataclasses.replace(details, label=pkg.label)
            self._signal_bridge.details_ready.emit(details)
            return details

        self._set_status_message(_("Loading details for {name}...").format(name=pkg.display_name))
        if not run_in_background(
            self.operation_manager,
            op_type=OP_PACKAGE_DETAILS,
            message=_("Loading details for {name}...").format(name=pkg.display_name),
            task=_task,
        ):
            self._set_status_message(_("Application details are already loading."))

    def _show_details_dialog(self, details: PackageInfo) -> None:
        self._set_status_message(_("Details loaded for {name}.").format(name=details.display_name))
        dialog = AppDetailsDialog(
            package_info=details,
            parent=self,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
        )
        dialog.exec()

    def _on_details_failed(self, error: str) -> None:
        self._set_status_message(
            _("Could not load application details: {error}").format(error=error), is_alert=True
        )

    def on_clear_data_clicked(self) -> None:
        """Confirm and clear application data."""
        pkg = self._get_selected_package()
        serial = self._get_active_serial()
        if not pkg or not serial or not self.package_manager or not self.operation_manager:
            return

        msg = _(
            "Are you sure you want to clear all data for '{name}' ({package})?\n\n"
            "This will permanently delete all databases, cache, preferences, "
            "and account files for this app."
        ).format(name=pkg.display_name, package=pkg.package_name)
        confirmed = self._confirm_destructive(
            title=_("Clear Data - {name}").format(name=pkg.display_name),
            message=msg,
            confirm_text=_("Clear Data"),
        )
        if not confirmed:
            return

        op = self.operation_manager.create_operation(
            type="clear_data",
            cancellable=False,
            message=_("Clearing data for {name}...").format(name=pkg.display_name),
        )

        def task(ctx: OperationTaskContext) -> OperationResult:
            assert self.package_manager is not None
            return self.package_manager.clear_data(serial=serial, package_name=pkg.package_name)

        self._run_async_operation(op, task)

    def on_toggle_enable_clicked(self) -> None:
        """Enable or disable the selected application with confirmation if disabling."""
        pkg = self._get_selected_package()
        serial = self._get_active_serial()
        if not pkg or not serial or not self.package_manager or not self.operation_manager:
            return

        if pkg.is_enabled:
            msg = _(
                "Disabling '{name}' ({package}) may cause parts "
                "of the system or other applications that rely on it to behave unexpectedly.\n\n"
                "Are you sure you want to disable this application?"
            ).format(name=pkg.display_name, package=pkg.package_name)
            confirmed = self._confirm_destructive(
                title=_("Disable - {name}").format(name=pkg.display_name),
                message=msg,
                confirm_text=_("Disable"),
            )
            if not confirmed:
                return

            op = self.operation_manager.create_operation(
                type="disable_package",
                cancellable=False,
                message=_("Disabling {name}...").format(name=pkg.display_name),
            )

            def task(ctx: OperationTaskContext) -> OperationResult:
                assert self.package_manager is not None
                return self.package_manager.disable_package(
                    serial=serial, package_name=pkg.package_name
                )
        else:
            op = self.operation_manager.create_operation(
                type="enable_package",
                cancellable=False,
                message=_("Enabling {name}...").format(name=pkg.display_name),
            )

            def task(ctx: OperationTaskContext) -> OperationResult:
                assert self.package_manager is not None
                return self.package_manager.enable_package(
                    serial=serial, package_name=pkg.package_name
                )

        self._run_async_operation(op, task)

    def on_uninstall_clicked(self) -> None:
        """Confirm and uninstall the selected application."""
        pkg = self._get_selected_package()
        serial = self._get_active_serial()
        if not pkg or not serial or not self.package_manager or not self.operation_manager:
            return

        force_system = False

        def _record_force_system(checked: bool) -> None:
            nonlocal force_system
            force_system = checked

        app_desc = _("system application") if pkg.is_system_app else _("user application")
        msg = _(
            "Are you sure you want to uninstall {app_type} '{name}' ({package})?\n\n"
            "The application and its associated user data will be removed from this device."
        ).format(app_type=app_desc, name=pkg.display_name, package=pkg.package_name)
        confirmed = self._confirm_destructive(
            title=_("Uninstall - {name}").format(name=pkg.display_name),
            message=msg,
            confirm_text=_("Uninstall"),
            checkbox_text=_("Try stronger removal co&mmands for system apps"),
            checkbox_description=_(
                "When checked, uninstalling a protected system app also tries stronger "
                "non-root commands such as removing or disabling it for the current user."
            ),
            on_checkbox_result=_record_force_system,
        )
        if not confirmed:
            return

        op = self.operation_manager.create_operation(
            type="uninstall_package",
            cancellable=False,
            message=_("Uninstalling {name}...").format(name=pkg.display_name),
        )

        def task(ctx: OperationTaskContext) -> OperationResult:
            assert self.package_manager is not None
            return self.package_manager.uninstall_package(
                serial=serial,
                package_name=pkg.package_name,
                force_system=force_system,
            )

        self._run_async_operation(op, task)

    def _run_async_operation(
        self,
        operation: Any,
        task: Any,
    ) -> None:
        """Helper to run task in OperationWorker."""
        assert self.operation_manager is not None
        self._active_op_ids.add(operation.id)
        self._set_status_message(operation.message or _("Operation in progress..."), is_alert=True)
        self._set_controls_busy(True)

        worker = OperationWorker(
            operation=operation,
            task=task,
            operation_manager=self.operation_manager,
        )
        self._current_worker = worker
        try:
            worker.run_async()
        except OperationAlreadyRunningError:
            self.operation_manager.unregister_worker(operation.id)
            self._active_op_ids.discard(operation.id)
            self._clear_install_op(operation.id)
            self._set_controls_busy(False)
            self._set_status_message(
                _("Another operation is currently running. Please wait."), is_alert=True
            )

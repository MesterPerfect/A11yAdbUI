"""Devices tab displaying connected devices and managing USB, TCP/IP, and pairing connections."""

from collections.abc import Callable

from PySide6.QtCore import QLocale, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.core.enums.connection_type import ConnectionType
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    DeviceConnectedEvent,
    DeviceDisconnectedEvent,
    DeviceListChangedEvent,
    DeviceStateChangedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.localization import _, ngettext
from a11yadbui.presentation.accessibility import (
    FocusKeeper,
    announce,
    apply_accessible_descriptions,
)
from a11yadbui.presentation.dialogs.qr_pair_dialog import QrPairDialog
from a11yadbui.presentation.helpers.background import (
    OP_DEVICE_REFRESH,
    OP_WIRELESS_CONNECT,
    OP_WIRELESS_DISCONNECT,
    OP_WIRELESS_PAIR,
    run_in_background,
)
from a11yadbui.presentation.helpers.labels import device_state_label
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions
from a11yadbui.presentation.widgets.accessible_table import AccessibleTableWidget


class DeviceSignalBridge(QObject):
    """Bridges Core EventBus events and background threads to Qt Signals for UI updates."""

    devices_updated = Signal(list)
    current_device_updated = Signal(object)
    connect_completed = Signal(bool, str)
    disconnect_completed = Signal(bool, str)
    pair_completed = Signal(bool, str)


class DevicesTab(QWidget):
    """Tab displaying connected Android devices with selection, refresh, and wireless controls."""

    def __init__(
        self,
        device_manager: DeviceManager | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
        operation_manager: OperationManager | None = None,
        install_bridge_callback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.device_manager = device_manager
        self.event_bus = event_bus
        self._subscriptions = EventSubscriptions(event_bus)
        self.operation_manager = operation_manager
        self._install_bridge_callback = install_bridge_callback
        self._enable_detailed_descriptions = (
            enable_detailed_descriptions if enable_detailed_descriptions is not None else False
        )

        self.setAccessibleName(_("Devices Tab"))

        self._signal_bridge = DeviceSignalBridge()
        self._signal_bridge.devices_updated.connect(self._on_devices_updated_ui)
        self._signal_bridge.current_device_updated.connect(self._on_current_device_updated_ui)
        self._signal_bridge.connect_completed.connect(self._on_connect_completed)
        self._signal_bridge.disconnect_completed.connect(self._on_disconnect_completed)
        self._signal_bridge.pair_completed.connect(self._on_pair_completed)

        self._init_ui()
        self._subscribe_events()

        if self.device_manager is not None:
            self._update_table(self.device_manager.get_devices())
            self._update_status(self.device_manager.get_current_device())

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Scrollable container for accessibility with high scaling and smaller screens
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content_widget = QWidget(scroll)
        layout = QVBoxLayout(content_widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # --- Section 1: Connected Devices & USB Discovery ---
        self.devices_group = QGroupBox(_("Connected Devices & Discovery"), content_widget)
        self.devices_group.setAccessibleName(_("Connected Devices & Discovery"))
        devices_layout = QVBoxLayout(self.devices_group)
        devices_layout.setSpacing(8)

        # Header controls
        header_layout = QHBoxLayout()
        self.status_label = QLabel(_("No devices detected."), self.devices_group)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Device status summary"))
        header_layout.addWidget(self.status_label)

        header_layout.addStretch()

        self.refresh_btn = QPushButton(_("&Refresh Devices"), self.devices_group)
        self.refresh_btn.setAccessibleName(_("Refresh Devices"))
        self.refresh_btn.clicked.connect(self.on_refresh_clicked)
        header_layout.addWidget(self.refresh_btn)

        self.install_bridge_btn = QPushButton(_("Install Co&mpanion App"), self.devices_group)
        self.install_bridge_btn.setAccessibleName(_("Install Companion App"))
        self.install_bridge_btn.setEnabled(False)
        self.install_bridge_btn.clicked.connect(self._on_install_bridge_clicked)
        header_layout.addWidget(self.install_bridge_btn)

        devices_layout.addLayout(header_layout)

        # Devices table
        self.table = AccessibleTableWidget(self.devices_group)
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels([_("Serial"), _("State"), _("Model"), _("Connection")])
        self.table.set_accessible_name(_("Connected Android Devices"))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        devices_layout.addWidget(self.table)

        layout.addWidget(self.devices_group)

        # --- Connection Methods Sub-Tabs ---
        self.connection_tabs = QTabWidget(content_widget)
        self.connection_tabs.setAccessibleName(_("Connection Methods"))
        self.connection_tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Sub-tab 1: USB Connection
        self.usb_tab = QWidget(self.connection_tabs)
        usb_tab_layout = QVBoxLayout(self.usb_tab)
        usb_tab_layout.setContentsMargins(8, 8, 8, 8)
        self.usb_group = QGroupBox(_("USB Connection"), self.usb_tab)
        self.usb_group.setAccessibleName(_("USB Connection"))
        usb_group_layout = QVBoxLayout(self.usb_group)
        usb_group_layout.setSpacing(8)
        self.usb_info_label = QLabel(
            _(
                "Note: Devices connected via USB cable are discovered automatically "
                "when USB Debugging is enabled on the device."
            ),
            self.usb_group,
        )
        self.usb_info_label.setWordWrap(True)
        self.usb_info_label.setAccessibleName(_("USB Discovery information"))
        usb_group_layout.addWidget(self.usb_info_label)
        usb_tab_layout.addWidget(self.usb_group)
        usb_tab_layout.addStretch()
        self.connection_tabs.addTab(self.usb_tab, _("USB"))

        # Sub-tab 2: Wireless TCP/IP Connection
        self.wireless_tab = QWidget(self.connection_tabs)
        wireless_tab_layout = QVBoxLayout(self.wireless_tab)
        wireless_tab_layout.setContentsMargins(8, 8, 8, 8)
        self.wireless_group = QGroupBox(_("Wireless Connection (TCP/IP)"), self.wireless_tab)
        self.wireless_group.setAccessibleName(_("Wireless Connection (TCP/IP)"))
        wireless_layout = QVBoxLayout(self.wireless_group)
        wireless_layout.setSpacing(8)

        wireless_desc = QLabel(
            _("Connect to or disconnect from an Android device over your Wi-Fi network."),
            self.wireless_group,
        )
        wireless_desc.setWordWrap(True)
        wireless_layout.addWidget(wireless_desc)

        # IP and Port inputs
        wireless_inputs_layout = QHBoxLayout()
        self.wireless_ip_label = QLabel(_("Device IP / &Host:"), self.wireless_group)
        self.wireless_ip_edit = QLineEdit(self.wireless_group)
        self.wireless_ip_edit.setPlaceholderText(_("e.g. 192.168.1.100"))
        self.wireless_ip_edit.setAccessibleName(_("Device IP Address or Hostname"))
        self.wireless_ip_label.setBuddy(self.wireless_ip_edit)

        self.wireless_port_label = QLabel(_("P&ort:"), self.wireless_group)
        self.wireless_port_spin = QSpinBox(self.wireless_group)
        self.wireless_port_spin.setLocale(QLocale.c())
        self.wireless_port_spin.setRange(1, 65535)
        self.wireless_port_spin.setValue(5555)
        self.wireless_port_spin.setAccessibleName(_("Wireless Connection Port"))
        self.wireless_port_label.setBuddy(self.wireless_port_spin)

        wireless_inputs_layout.addWidget(self.wireless_ip_label)
        wireless_inputs_layout.addWidget(self.wireless_ip_edit)
        wireless_inputs_layout.addWidget(self.wireless_port_label)
        wireless_inputs_layout.addWidget(self.wireless_port_spin)
        wireless_layout.addLayout(wireless_inputs_layout)

        # Action buttons
        wireless_btn_layout = QHBoxLayout()
        self.connect_btn = QPushButton(_("Connect &Wirelessly"), self.wireless_group)
        self.connect_btn.setAccessibleName(_("Connect Wirelessly"))
        self.connect_btn.clicked.connect(self._on_connect_clicked)

        self.disconnect_btn = QPushButton(_("Disco&nnect Wireless"), self.wireless_group)
        self.disconnect_btn.setAccessibleName(_("Disconnect Wireless"))
        self.disconnect_btn.clicked.connect(self._on_disconnect_clicked)

        wireless_btn_layout.addWidget(self.connect_btn)
        wireless_btn_layout.addWidget(self.disconnect_btn)
        wireless_btn_layout.addStretch()
        wireless_layout.addLayout(wireless_btn_layout)

        # Wireless status label
        self.wireless_status_label = QLabel("", self.wireless_group)
        self.wireless_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.wireless_status_label.setWordWrap(True)
        self.wireless_status_label.setAccessibleName(_("Wireless connection status"))
        wireless_layout.addWidget(self.wireless_status_label)
        self._wireless_focus = FocusKeeper(self.wireless_status_label)

        wireless_tab_layout.addWidget(self.wireless_group)
        wireless_tab_layout.addStretch()
        self.connection_tabs.addTab(self.wireless_tab, _("Wireless (TCP/IP)"))

        # Sub-tab 3: Secure Wireless Pairing (Android 11+)
        self.pair_tab = QWidget(self.connection_tabs)
        pair_tab_layout = QVBoxLayout(self.pair_tab)
        pair_tab_layout.setContentsMargins(8, 8, 8, 8)
        self.pair_group = QGroupBox(_("Wireless Pairing (Android 11+)"), self.pair_tab)
        self.pair_group.setAccessibleName(_("Wireless Pairing (Android 11+)"))
        pair_layout = QVBoxLayout(self.pair_group)
        pair_layout.setSpacing(8)

        pair_desc = QLabel(
            _(
                "Pair with an Android 11+ device using the 6-digit Wi-Fi pairing code "
                "displayed under Developer Options > Wireless Debugging > "
                "Pair device with pairing code."
            ),
            self.pair_group,
        )
        pair_desc.setWordWrap(True)
        pair_layout.addWidget(pair_desc)

        # Pairing IP, Port, and Code inputs
        pair_inputs_layout = QHBoxLayout()
        self.pair_ip_label = QLabel(_("Pairing &IP / Host:"), self.pair_group)
        self.pair_ip_edit = QLineEdit(self.pair_group)
        self.pair_ip_edit.setPlaceholderText(_("e.g. 192.168.1.100"))
        self.pair_ip_edit.setAccessibleName(_("Pairing IP Address or Hostname"))
        self.pair_ip_label.setBuddy(self.pair_ip_edit)

        self.pair_port_label = QLabel(_("Pairing Por&t:"), self.pair_group)
        self.pair_port_spin = QSpinBox(self.pair_group)
        self.pair_port_spin.setLocale(QLocale.c())
        self.pair_port_spin.setRange(1, 65535)
        self.pair_port_spin.setValue(5555)
        self.pair_port_spin.setAccessibleName(_("Pairing Port"))
        self.pair_port_label.setBuddy(self.pair_port_spin)

        self.pair_code_label = QLabel(_("6-Digit Pairin&g Code:"), self.pair_group)
        self.pair_code_edit = QLineEdit(self.pair_group)
        self.pair_code_edit.setMaxLength(6)
        self.pair_code_edit.setPlaceholderText(_("6 digits"))
        self.pair_code_edit.setAccessibleName(_("6-Digit Wi-Fi Pairing Code"))
        self.pair_code_label.setBuddy(self.pair_code_edit)

        pair_inputs_layout.addWidget(self.pair_ip_label)
        pair_inputs_layout.addWidget(self.pair_ip_edit)
        pair_inputs_layout.addWidget(self.pair_port_label)
        pair_inputs_layout.addWidget(self.pair_port_spin)
        pair_inputs_layout.addWidget(self.pair_code_label)
        pair_inputs_layout.addWidget(self.pair_code_edit)
        pair_layout.addLayout(pair_inputs_layout)

        # Pairing action buttons
        pair_btn_layout = QHBoxLayout()
        self.pair_btn = QPushButton(_("&Pair Device"), self.pair_group)
        self.pair_btn.setAccessibleName(_("Pair Device"))
        self.pair_btn.clicked.connect(self._on_pair_clicked)

        self.qr_pair_btn = QPushButton(_("Pair with &QR Code..."), self.pair_group)
        self.qr_pair_btn.setAccessibleName(_("Pair with QR Code"))
        self.qr_pair_btn.clicked.connect(self._on_qr_pair_clicked)

        pair_btn_layout.addWidget(self.pair_btn)
        pair_btn_layout.addWidget(self.qr_pair_btn)
        pair_btn_layout.addStretch()
        pair_layout.addLayout(pair_btn_layout)

        # Pairing status label
        self.pair_status_label = QLabel("", self.pair_group)
        self.pair_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.pair_status_label.setWordWrap(True)
        self.pair_status_label.setAccessibleName(_("Wireless pairing status"))
        pair_layout.addWidget(self.pair_status_label)
        self._pair_focus = FocusKeeper(self.pair_status_label)

        pair_tab_layout.addWidget(self.pair_group)
        pair_tab_layout.addStretch()
        self.connection_tabs.addTab(self.pair_tab, _("Wireless Pairing (Android 11+)"))

        layout.addWidget(self.connection_tabs)

        scroll.setWidget(content_widget)
        main_layout.addWidget(scroll)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)

    def set_install_bridge_callback(self, callback: Callable[[], None] | None) -> None:
        """Set callback invoked when the user clicks the Install Companion App button."""
        self._install_bridge_callback = callback

    def dispose(self) -> None:
        """Unsubscribe every EventBus handler registered by this view."""
        self._subscriptions.unsubscribe_all()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for DevicesTab controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _(
                "View connected Android devices, refresh connections, "
                "and manage wireless connections."
            ),
            self.refresh_btn: _("Scan for connected Android devices. Keyboard shortcut: Alt+R."),
            self.install_bridge_btn: _(
                "Install or update the A11yAdbUI Android Bridge companion app "
                "on the selected device."
            ),
            self.table: _(
                "Table of detected Android devices. "
                "Use Up and Down arrow keys to navigate and select."
            ),
            self.devices_group: _(
                "Section displaying detected Android devices connected via USB or Wi-Fi."
            ),
            self.connection_tabs: _(
                "Use Left and Right arrow keys to switch between USB, Wireless TCP/IP, "
                "and Wireless Pairing connection methods."
            ),
            self.usb_group: _("Information about connecting Android devices via USB cable."),
            self.usb_info_label: _(
                "Information explaining automatic discovery of USB debugging devices."
            ),
            self.wireless_group: _(
                "Section to establish or terminate classic TCP/IP wireless ADB connections."
            ),
            self.wireless_ip_edit: _(
                "Enter the IPv4 address or hostname of the target Android device."
            ),
            self.wireless_port_spin: _("Port number for wireless ADB connection. Default is 5555."),
            self.connect_btn: _(
                "Connect to the Android device at the specified IP address and port."
            ),
            self.disconnect_btn: _(
                "Disconnect the specified wireless device or all wireless devices."
            ),
            self.wireless_status_label: _(
                "Status messages for wireless connection and disconnection."
            ),
            self.pair_group: _(
                "Section to securely pair with an Android 11+ device using Wi-Fi pairing code."
            ),
            self.pair_ip_edit: _(
                "Enter IP address displayed in Wireless Debugging pairing dialog on device."
            ),
            self.pair_port_spin: _(
                "Port number displayed in Wireless Debugging pairing dialog on device."
            ),
            self.pair_code_edit: _(
                "Enter the 6-digit numeric pairing code displayed on device screen."
            ),
            self.pair_btn: _("Execute secure wireless pairing with the Android 11+ device."),
            self.qr_pair_btn: _(
                "Open a QR code dialog to pair with an Android 11+ device by scanning it."
            ),
            self.pair_status_label: _("Status messages for Android 11+ wireless pairing."),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _subscribe_events(self) -> None:
        if self.event_bus is None:
            return

        def handle_device_list(event: DeviceListChangedEvent) -> None:
            self._signal_bridge.devices_updated.emit(event.devices)

        def handle_current_device(event: CurrentDeviceChangedEvent) -> None:
            self._signal_bridge.current_device_updated.emit(event.device)

        def handle_device_connected(event: DeviceConnectedEvent) -> None:
            if self.device_manager is not None:
                self._signal_bridge.devices_updated.emit(self.device_manager.get_devices())

        def handle_device_disconnected(event: DeviceDisconnectedEvent) -> None:
            if self.device_manager is not None:
                self._signal_bridge.devices_updated.emit(self.device_manager.get_devices())

        def handle_device_state(event: DeviceStateChangedEvent) -> None:
            if self.device_manager is not None:
                self._signal_bridge.devices_updated.emit(self.device_manager.get_devices())

        self._subscriptions.subscribe(DeviceListChangedEvent, handle_device_list)
        self._subscriptions.subscribe(CurrentDeviceChangedEvent, handle_current_device)
        self._subscriptions.subscribe(DeviceConnectedEvent, handle_device_connected)
        self._subscriptions.subscribe(DeviceDisconnectedEvent, handle_device_disconnected)
        self._subscriptions.subscribe(DeviceStateChangedEvent, handle_device_state)

    def on_refresh_clicked(self) -> None:
        """Trigger device discovery via DeviceManager without blocking the UI thread."""
        if self.device_manager is None:
            return
        device_manager = self.device_manager

        def _task() -> list[Device]:
            devices = device_manager.refresh_devices()
            self._signal_bridge.devices_updated.emit(devices)
            return devices

        run_in_background(
            self.operation_manager,
            op_type=OP_DEVICE_REFRESH,
            message=_("Refreshing devices..."),
            task=_task,
        )

    def _on_install_bridge_clicked(self) -> None:
        """Trigger manual companion app installation on the active connected device."""
        if self.device_manager is None:
            announce(self.status_label, _("Error: Device manager unavailable."), assertive=True)
            return
        device = self.device_manager.get_current_device()
        if device is None or device.state != DeviceState.CONNECTED:
            announce(
                self.status_label,
                _("Error: Please connect and select an Android device first."),
                assertive=True,
            )
            return
        if self._install_bridge_callback is None:
            announce(
                self.status_label,
                _("Error: Companion app installer is unavailable."),
                assertive=True,
            )
            return
        self._install_bridge_callback()

    @staticmethod
    def _result_message(res: OperationResult) -> str:
        if res.success:
            return res.data if isinstance(res.data, str) else ""
        return res.error.message if res.error else ""

    def _on_selection_changed(self) -> None:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows or self.device_manager is None:
            return
        row = selected_rows[0].row()
        serial_item = self.table.item(row, 0)
        serial = serial_item.data(Qt.ItemDataRole.UserRole) if serial_item else None
        if isinstance(serial, str) and serial:
            self.device_manager.select_device(serial)
            # If a classic wireless TCP/IP device is selected, populate wireless IP/port fields
            device = self.device_manager.get_current_device()
            if (
                device is not None
                and device.connection_type == ConnectionType.WIRELESS_TCPIP
                and ":" in serial
                and not serial.startswith("emulator-")
            ):
                parts = serial.rsplit(":", 1)
                self.wireless_ip_edit.setText(parts[0])
                try:
                    self.wireless_port_spin.setValue(int(parts[1]))
                except ValueError:
                    pass

    def _on_devices_updated_ui(self, devices: list[Device]) -> None:
        self._update_table(devices)
        if self.device_manager is not None:
            self._update_status(self.device_manager.get_current_device())

    def _on_current_device_updated_ui(self, device: Device | None) -> None:
        self._update_status(device)
        self._highlight_current_device(device)

    def _update_table(self, devices: list[Device]) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(len(devices))

        current_dev = self.device_manager.get_current_device() if self.device_manager else None
        current_serial = current_dev.serial if current_dev else None

        active_row = -1
        for row, dev in enumerate(devices):
            is_active = dev.serial == current_serial
            serial_text = (
                _("{serial} (Active)").format(serial=dev.serial) if is_active else dev.serial
            )

            state_text = self._format_state(dev.state)
            model_text = dev.model or _("Unknown Model")
            conn_text = self._format_connection_type(dev.connection_type)

            item_serial = QTableWidgetItem(serial_text)
            # The display text is localized; keep the raw serial as language-independent data.
            item_serial.setData(Qt.ItemDataRole.UserRole, dev.serial)
            item_state = QTableWidgetItem(state_text)
            item_model = QTableWidgetItem(model_text)
            item_conn = QTableWidgetItem(conn_text)

            self.table.setItem(row, 0, item_serial)
            self.table.setItem(row, 1, item_state)
            self.table.setItem(row, 2, item_model)
            self.table.setItem(row, 3, item_conn)

            if is_active:
                active_row = row

        self.table.blockSignals(False)

        if active_row >= 0:
            self.table.selectRow(active_row)

        has_devices = bool(devices)
        if not has_devices and QApplication.focusWidget() is self.install_bridge_btn:
            self.refresh_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self.install_bridge_btn.setEnabled(has_devices)

    def _highlight_current_device(self, device: Device | None) -> None:
        if self.device_manager is None:
            return
        devices = self.device_manager.get_devices()
        self._update_table(devices)

    def _update_status(self, current_device: Device | None) -> None:
        if self.device_manager is None:
            self.status_label.setText(_("Device manager unavailable."))
            return

        devices = self.device_manager.get_devices()
        count = len(devices)

        if count == 0:
            self.status_label.setText(_("No Android devices connected."))
        elif current_device is not None:
            state_desc = self._format_state(current_device.state)
            self.status_label.setText(
                ngettext(
                    "{count} device detected. Active: {serial} ({state})",
                    "{count} devices detected. Active: {serial} ({state})",
                    count,
                ).format(count=count, serial=current_device.serial, state=state_desc)
            )
        else:
            self.status_label.setText(
                ngettext(
                    "{count} device detected. No active device selected.",
                    "{count} devices detected. No active device selected.",
                    count,
                ).format(count=count)
            )

    @staticmethod
    def _format_state(state: DeviceState) -> str:
        return device_state_label(state)

    @staticmethod
    def _format_connection_type(conn_type: ConnectionType | str | None) -> str:
        if conn_type is None:
            return _("Unknown")
        if isinstance(conn_type, ConnectionType):
            val = conn_type.value
        else:
            val = str(conn_type).lower()

        if val == ConnectionType.USB.value:
            return _("USB")
        elif val in (ConnectionType.WIRELESS_TCPIP.value, "network"):
            return _("Wireless TCP/IP")
        elif val == ConnectionType.WIRELESS_MDNS_TLS.value:
            return _("Wireless (mDNS / TLS)")
        elif val == ConnectionType.WIRELESS_PAIRING.value:
            return _("Wireless (Pairing)")
        elif val == ConnectionType.EMULATOR.value:
            return _("Emulator")
        return _("Other ({connection_type})").format(connection_type=val)

    # --- Wireless TCP/IP Handlers ---

    def _on_connect_clicked(self) -> None:
        """Validate input and trigger wireless connection asynchronously."""
        if self.device_manager is None:
            self._show_wireless_status(_("Device manager unavailable."), is_error=True)
            return

        host = self.wireless_ip_edit.text().strip()
        port = self.wireless_port_spin.value()

        if not host:
            self._show_wireless_status(
                _("Please enter a device IP address or host."), is_error=True
            )
            return

        if not (1 <= port <= 65535):
            self._show_wireless_status(_("Port must be between 1 and 65535."), is_error=True)
            return

        target = f"{host}:{port}"
        self._wireless_focus.park([self.connect_btn, self.disconnect_btn])
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(False)
        self._show_wireless_status(
            _("Connecting to {target}...").format(target=target), is_error=False
        )

        device_manager = self.device_manager

        def _task() -> OperationResult:
            try:
                res = device_manager.connect_wireless(host, port)
            except Exception as e:
                self._signal_bridge.connect_completed.emit(False, str(e))
                raise
            self._signal_bridge.connect_completed.emit(res.success, self._result_message(res))
            return res

        if not run_in_background(
            self.operation_manager,
            op_type=OP_WIRELESS_CONNECT,
            message=_("Connecting to {target}...").format(target=target),
            task=_task,
        ):
            self._on_connect_completed(False, _("A wireless operation is already running."))

    def _on_connect_completed(self, success: bool, message: str) -> None:
        """Handle wireless connection completion on UI thread."""
        self.connect_btn.setEnabled(True)
        self.disconnect_btn.setEnabled(True)
        self._wireless_focus.restore()
        self._show_wireless_status(message, is_error=not success)
        if success and self.device_manager is not None:
            self._update_table(self.device_manager.get_devices())
            self._update_status(self.device_manager.get_current_device())

    def _on_disconnect_clicked(self) -> None:
        """Validate input and trigger wireless disconnection asynchronously."""
        if self.device_manager is None:
            self._show_wireless_status(_("Device manager unavailable."), is_error=True)
            return

        cur = self.device_manager.get_current_device()
        target: str | None = None

        if cur is not None and cur.connection_type == ConnectionType.WIRELESS_MDNS_TLS:
            target = cur.serial
        else:
            host = self.wireless_ip_edit.text().strip()
            port = self.wireless_port_spin.value()
            if host:
                target = f"{host}:{port}" if ":" not in host else host
            elif cur is not None and cur.is_wireless:
                target = cur.serial
            else:
                target = None

        self._wireless_focus.park([self.connect_btn, self.disconnect_btn])
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(False)
        self._show_wireless_status(_("Disconnecting wireless device..."), is_error=False)

        device_manager = self.device_manager

        def _task() -> OperationResult:
            try:
                res = device_manager.disconnect_wireless(target)
            except Exception as e:
                self._signal_bridge.disconnect_completed.emit(False, str(e))
                raise
            self._signal_bridge.disconnect_completed.emit(res.success, self._result_message(res))
            return res

        if not run_in_background(
            self.operation_manager,
            op_type=OP_WIRELESS_DISCONNECT,
            message=_("Disconnecting wireless device..."),
            task=_task,
        ):
            self._on_disconnect_completed(False, _("A wireless operation is already running."))

    def _on_disconnect_completed(self, success: bool, message: str) -> None:
        """Handle wireless disconnection completion on UI thread."""
        self.connect_btn.setEnabled(True)
        self.disconnect_btn.setEnabled(True)
        self._wireless_focus.restore()
        self._show_wireless_status(message, is_error=not success)
        if success and self.device_manager is not None:
            self._update_table(self.device_manager.get_devices())
            self._update_status(self.device_manager.get_current_device())

    def _show_wireless_status(self, message: str, is_error: bool = False) -> None:
        text = _("Error: {message}").format(message=message) if is_error else message
        announce(self.wireless_status_label, text, assertive=True)

    # --- Secure Wireless Pairing Handlers ---

    def _on_pair_clicked(self) -> None:
        """Validate input and trigger wireless pairing asynchronously."""
        if self.device_manager is None:
            self._show_pair_status(_("Device manager unavailable."), is_error=True)
            return

        host = self.pair_ip_edit.text().strip()
        port = self.pair_port_spin.value()
        code = self.pair_code_edit.text().strip()

        if not host:
            self._show_pair_status(_("Please enter pairing IP address or host."), is_error=True)
            return

        if not (1 <= port <= 65535):
            self._show_pair_status(_("Port must be between 1 and 65535."), is_error=True)
            return

        if not (code.isdigit() and len(code) == 6):
            self._show_pair_status(
                _("Pairing code must be exactly 6 numeric digits."), is_error=True
            )
            return

        target = f"{host}:{port}"
        self._pair_focus.park([self.pair_btn])
        self.pair_btn.setEnabled(False)
        self._show_pair_status(_("Pairing with {target}...").format(target=target), is_error=False)

        device_manager = self.device_manager

        def _task() -> OperationResult:
            try:
                res = device_manager.pair_wireless(host, port, code)
            except Exception as e:
                self._signal_bridge.pair_completed.emit(False, str(e))
                raise
            self._signal_bridge.pair_completed.emit(res.success, self._result_message(res))
            return res

        if not run_in_background(
            self.operation_manager,
            op_type=OP_WIRELESS_PAIR,
            message=_("Pairing with {target}...").format(target=target),
            task=_task,
        ):
            self._on_pair_completed(False, _("Pairing is already in progress."))

    def _on_pair_completed(self, success: bool, message: str) -> None:
        """Handle wireless pairing completion on UI thread."""
        self.pair_btn.setEnabled(True)
        self._pair_focus.restore()
        if success:
            self.pair_code_edit.clear()
            self._show_pair_status(
                message or _("Pairing successful! Secure pairing is established."),
                is_error=False,
            )
            if self.device_manager is not None:
                self._update_table(self.device_manager.get_devices())
                self._update_status(self.device_manager.get_current_device())
        else:
            self._show_pair_status(message, is_error=True)

    def _on_qr_pair_clicked(self) -> None:
        """Open the accessible QR code pairing dialog."""
        if self.device_manager is None:
            self._show_pair_status(_("Device manager unavailable."), is_error=True)
            return

        dialog = QrPairDialog(
            device_manager=self.device_manager,
            operation_manager=self.operation_manager,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        dialog.exec()
        if dialog.result_message:
            self._show_pair_status(
                dialog.result_message,
                is_error=not dialog.pairing_succeeded,
            )
            if dialog.pairing_succeeded:
                self._update_table(self.device_manager.get_devices())
                self._update_status(self.device_manager.get_current_device())

    def _show_pair_status(self, message: str, is_error: bool = False) -> None:
        text = _("Error: {message}").format(message=message) if is_error else message
        announce(self.pair_status_label, text, assertive=True)

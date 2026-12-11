"""Unit tests for the DevicesTab presentation component."""

import time
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.core.enums.connection_type import ConnectionType
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.operation_result import OperationError, OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.presentation.tabs.devices_tab import DevicesTab
from tests.mocks.fake_adb import FakeAdbClient


def _create_test_devices_tab(
    devices: list[Device] | None = None,
) -> tuple[DevicesTab, DeviceManager, FakeAdbClient]:
    client = FakeAdbClient(devices=devices or [])
    event_bus = EventBus()
    state = ApplicationState(devices=devices or [])
    manager = DeviceManager(adb_client=client, event_bus=event_bus, state=state)
    tab = DevicesTab(device_manager=manager, event_bus=event_bus)
    return tab, manager, client


def test_devices_tab_ui_initialization(qapp: QApplication) -> None:
    """Verify DevicesTab initializes with all three connection sections and table."""
    dev_usb = Device(
        serial="USB001",
        state=DeviceState.CONNECTED,
        model="Pixel 7",
        connection_type="usb",
    )
    dev_tls = Device(
        serial="adb-89c758f6-7k9A9_adb-tls-connect._tcp",
        state=DeviceState.CONNECTED,
        model="Pixel 6 Pro",
        connection_type="wireless_mdns_tls",
    )
    dev_tcp = Device(
        serial="192.168.1.50:5555",
        state=DeviceState.CONNECTED,
        model="Galaxy S22",
        connection_type="wireless_tcpip",
    )
    tab, manager, _ = _create_test_devices_tab([dev_usb, dev_tls, dev_tcp])

    assert tab.table.rowCount() == 3
    # Check connection column formatting
    item_usb_conn = tab.table.item(0, 3)
    item_tls_conn = tab.table.item(1, 3)
    item_tcp_conn = tab.table.item(2, 3)
    assert item_usb_conn is not None and item_usb_conn.text() == "USB"
    assert item_tls_conn is not None and item_tls_conn.text() == "Wireless (mDNS / TLS)"
    assert item_tcp_conn is not None and item_tcp_conn.text() == "Wireless TCP/IP"

    # Default port must be 5555 and not 0 or 0000
    assert tab.wireless_port_spin.value() == 5555
    assert tab.wireless_port_spin.text() == "5555"

    assert tab.devices_group is not None
    assert tab.connection_tabs is not None
    assert tab.connection_tabs.count() == 3
    assert tab.connection_tabs.tabText(0) == "USB"
    assert tab.connection_tabs.tabText(1) == "Wireless (TCP/IP)"
    assert tab.connection_tabs.tabText(2) == "Wireless Pairing (Android 11+)"
    assert tab.usb_group is not None
    assert tab.wireless_group is not None
    assert tab.pair_group is not None
    assert tab.usb_info_label is not None
    assert tab.refresh_btn is not None
    assert tab.connect_btn is not None
    assert tab.disconnect_btn is not None
    assert tab.pair_btn is not None


def test_devices_tab_refresh_clicked(qapp: QApplication) -> None:
    """Verify clicking Refresh Devices triggers discovery and updates table."""
    tab, manager, client = _create_test_devices_tab([])
    assert tab.table.rowCount() == 0

    client.devices = [
        Device(
            serial="DEV_NEW",
            state=DeviceState.CONNECTED,
            model="Galaxy S23",
            connection_type="usb",
        )
    ]
    tab.refresh_btn.click()

    assert tab.table.rowCount() == 1
    item_refreshed = tab.table.item(0, 0)
    assert item_refreshed is not None and "DEV_NEW" in item_refreshed.text()


def test_devices_tab_selection_prefills_wireless_fields(qapp: QApplication) -> None:
    """Selecting a network device in the table automatically pre-fills wireless IP/port."""
    dev_net = Device(
        serial="192.168.1.105:5555",
        state=DeviceState.CONNECTED,
        model="Android TV",
        connection_type="wireless_tcpip",
    )
    tab, manager, _ = _create_test_devices_tab([dev_net])

    tab.table.selectRow(0)

    assert tab.wireless_ip_edit.text() == "192.168.1.105"
    assert tab.wireless_port_spin.value() == 5555


def test_devices_tab_selection_does_not_prefill_mdns_tls_device(
    qapp: QApplication,
) -> None:
    """Selecting an mDNS TLS device in the table does NOT pre-fill the classic IP/host field."""
    dev_tls = Device(
        serial="adb-89c758f6-7k9A9_adb-tls-connect._tcp",
        state=DeviceState.CONNECTED,
        model="Pixel 6 Pro",
        connection_type=ConnectionType.WIRELESS_MDNS_TLS,
    )
    tab, manager, _ = _create_test_devices_tab([dev_tls])

    tab.wireless_ip_edit.setText("")
    tab.wireless_port_spin.setValue(5555)

    tab.table.selectRow(0)

    assert tab.wireless_ip_edit.text() == ""
    assert tab.wireless_port_spin.value() == 5555


def test_wireless_connect_validation_empty_host(qapp: QApplication) -> None:
    """Attempting wireless connect with empty host shows error without calling backend."""
    tab, manager, _ = _create_test_devices_tab([])
    manager.connect_wireless = MagicMock()  # type: ignore[assignment]

    tab.wireless_ip_edit.setText("   ")
    tab.connect_btn.click()

    manager.connect_wireless.assert_not_called()
    assert "error" in tab.wireless_status_label.text().lower()


def test_wireless_connect_flow(qapp: QApplication) -> None:
    """Verify asynchronous wireless connect invokes backend and updates status label."""
    tab, manager, _ = _create_test_devices_tab([])
    manager.connect_wireless = MagicMock(  # type: ignore[assignment]
        return_value=OperationResult(
            success=True, data="Successfully connected to 192.168.1.50:5555"
        )
    )

    tab.wireless_ip_edit.setText("192.168.1.50")
    tab.wireless_port_spin.setValue(5555)
    tab.connect_btn.click()

    # Allow worker thread to complete and signal to propagate
    for _ in range(50):
        qapp.processEvents()
        status_text = tab.wireless_status_label.text().lower()
        if tab.connect_btn.isEnabled() and "successfully connected" in status_text:
            break
        time.sleep(0.02)

    manager.connect_wireless.assert_called_once_with("192.168.1.50", 5555)
    assert "192.168.1.50:5555" in tab.wireless_status_label.text()


def test_wireless_disconnect_flow(qapp: QApplication) -> None:
    """Verify asynchronous wireless disconnect invokes backend and updates status."""
    tab, manager, _ = _create_test_devices_tab([])
    manager.disconnect_wireless = MagicMock(  # type: ignore[assignment]
        return_value=OperationResult(success=True, data="Disconnected from 192.168.1.50:5555")
    )

    tab.wireless_ip_edit.setText("192.168.1.50")
    tab.wireless_port_spin.setValue(5555)
    tab.disconnect_btn.click()

    for _ in range(50):
        qapp.processEvents()
        status_text = tab.wireless_status_label.text().lower()
        if tab.disconnect_btn.isEnabled() and "disconnected" in status_text:
            break
        time.sleep(0.02)

    manager.disconnect_wireless.assert_called_once_with("192.168.1.50:5555")
    assert "Disconnected" in tab.wireless_status_label.text()


def test_wireless_disconnect_mdns_tls_device_does_not_pass_port_or_fill_ip(
    qapp: QApplication,
) -> None:
    """Verify mDNS/TLS disconnect passes raw serial without modifying TCP/IP fields."""
    mdns_serial = "adb-89c758f6-7Kz9A9._adb-tls-connect._tcp"
    dev_mdns = Device(
        serial=mdns_serial,
        state=DeviceState.CONNECTED,
        model="Pixel 7 Pro",
        connection_type=ConnectionType.WIRELESS_MDNS_TLS,
    )
    tab, manager, client = _create_test_devices_tab([dev_mdns])
    manager.disconnect_wireless = MagicMock(  # type: ignore[assignment]
        return_value=OperationResult(success=True, data=f"Disconnected from {mdns_serial}")
    )

    # Ensure IP input is empty
    tab.wireless_ip_edit.setText("")
    tab.wireless_port_spin.setValue(5555)

    # Select the mDNS device row
    tab.table.selectRow(0)
    qapp.processEvents()

    # Selecting mDNS/TLS device must NEVER populate classic TCP/IP field
    assert tab.wireless_ip_edit.text() == ""
    assert tab.wireless_port_spin.value() == 5555

    # Click disconnect
    tab.disconnect_btn.click()

    for _ in range(50):
        qapp.processEvents()
        status_text = tab.wireless_status_label.text().lower()
        if tab.disconnect_btn.isEnabled() and "disconnected" in status_text:
            break
        time.sleep(0.02)

    # Backend must be called with exact mDNS serial, without :5555 appended
    manager.disconnect_wireless.assert_called_once_with(mdns_serial)
    assert tab.wireless_ip_edit.text() == ""
    assert mdns_serial in tab.wireless_status_label.text()


def test_table_selection_populates_only_tcpip_fields(qapp: QApplication) -> None:
    """Verify selection only populates wireless IP/port fields for classic TCP/IP devices."""
    dev_usb = Device(
        serial="USB_DEV_1",
        state=DeviceState.CONNECTED,
        model="Phone",
        connection_type=ConnectionType.USB,
    )
    dev_mdns = Device(
        serial="adb-89c758f6-7Kz9A9._adb-tls-connect._tcp",
        state=DeviceState.CONNECTED,
        model="Pixel",
        connection_type=ConnectionType.WIRELESS_MDNS_TLS,
    )
    dev_tcp = Device(
        serial="192.168.1.75:6666",
        state=DeviceState.CONNECTED,
        model="Tablet",
        connection_type=ConnectionType.WIRELESS_TCPIP,
    )

    tab, manager, client = _create_test_devices_tab([dev_usb, dev_mdns, dev_tcp])

    # 1. Select USB device -> does not modify fields
    tab.wireless_ip_edit.setText("")
    tab.table.selectRow(0)
    qapp.processEvents()
    assert tab.wireless_ip_edit.text() == ""

    # 2. Select mDNS device -> does not modify fields
    tab.table.selectRow(1)
    qapp.processEvents()
    assert tab.wireless_ip_edit.text() == ""

    # 3. Select TCP/IP device -> populates IP and Port
    tab.table.selectRow(2)
    qapp.processEvents()
    assert tab.wireless_ip_edit.text() == "192.168.1.75"
    assert tab.wireless_port_spin.value() == 6666


def test_wireless_pair_validation(qapp: QApplication) -> None:
    """Verify pairing validation for empty host and non-6-digit pairing code."""
    tab, manager, _ = _create_test_devices_tab([])
    manager.pair_wireless = MagicMock()  # type: ignore[assignment]

    # 1. Empty host
    tab.pair_ip_edit.setText("")
    tab.pair_code_edit.setText("123456")
    tab.pair_btn.click()
    manager.pair_wireless.assert_not_called()
    assert "error" in tab.pair_status_label.text().lower()

    # 2. Non-6-digit code
    tab.pair_ip_edit.setText("192.168.1.50")
    tab.pair_code_edit.setText("123")
    tab.pair_btn.click()
    manager.pair_wireless.assert_not_called()
    assert "6" in tab.pair_status_label.text()


def test_wireless_pair_success_is_independent_and_does_not_mutate_tcpip_fields(
    qapp: QApplication,
) -> None:
    """Successful pairing clears pairing code and updates status without mutating TCP/IP fields."""
    tab, manager, _ = _create_test_devices_tab([])
    manager.pair_wireless = MagicMock(  # type: ignore[assignment]
        return_value=OperationResult(success=True, data="Successfully paired to 192.168.1.50:37123")
    )
    manager.connect_wireless = MagicMock()  # type: ignore[assignment]

    tab.wireless_ip_edit.setText("")
    tab.wireless_port_spin.setValue(5555)

    tab.pair_ip_edit.setText("192.168.1.50")
    tab.pair_port_spin.setValue(37123)
    tab.pair_code_edit.setText("654321")
    tab.pair_btn.click()

    for _ in range(50):
        qapp.processEvents()
        if tab.pair_btn.isEnabled() and "successful" in tab.pair_status_label.text().lower():
            break
        time.sleep(0.02)

    manager.pair_wireless.assert_called_once_with("192.168.1.50", 37123, "654321")
    # Pairing must NOT invoke connect_wireless
    manager.connect_wireless.assert_not_called()
    # TCP/IP fields must remain untouched
    assert tab.wireless_ip_edit.text() == ""
    assert tab.wireless_port_spin.value() == 5555
    # Pairing code must be cleared
    assert tab.pair_code_edit.text() == ""
    assert "successful" in tab.pair_status_label.text().lower()


def test_independent_lifecycles_usb_and_mdns_discovery(qapp: QApplication) -> None:
    """Verify USB, TCP/IP, and mDNS/TLS devices appear and update independently."""
    tab, manager, client = _create_test_devices_tab([])
    assert tab.table.rowCount() == 0

    # 1. USB device discovered
    dev_usb = Device(
        serial="USB_DEV_1",
        state=DeviceState.CONNECTED,
        model="Pixel 6",
        connection_type="usb",
    )
    client.devices = [dev_usb]
    tab.refresh_btn.click()
    assert tab.table.rowCount() == 1
    assert tab.table.item(0, 3).text() == "USB"  # type: ignore[union-attr]

    # 2. mDNS / TLS device discovered independently (without running Connect button)
    dev_mdns = Device(
        serial="adb-89c758f6-7k9A9_adb-tls-connect._tcp",
        state=DeviceState.CONNECTED,
        model="Pixel 7 Pro",
        connection_type="wireless_mdns_tls",
    )
    client.devices = [dev_usb, dev_mdns]
    tab.refresh_btn.click()
    assert tab.table.rowCount() == 2
    assert tab.table.item(1, 3).text() == "Wireless (mDNS / TLS)"  # type: ignore[union-attr]

    # 3. Classic TCP/IP device added
    dev_tcp = Device(
        serial="192.168.1.100:5555",
        state=DeviceState.CONNECTED,
        model="Galaxy Tab",
        connection_type="wireless_tcpip",
    )
    client.devices = [dev_usb, dev_mdns, dev_tcp]
    tab.refresh_btn.click()
    assert tab.table.rowCount() == 3
    assert tab.table.item(2, 3).text() == "Wireless TCP/IP"  # type: ignore[union-attr]


def test_wireless_pair_failure_flow(qapp: QApplication) -> None:
    """Failed pairing shows clear error message."""
    tab, manager, _ = _create_test_devices_tab([])
    manager.pair_wireless = MagicMock(  # type: ignore[assignment]
        return_value=OperationResult(
            success=False,
            error=OperationError(message="Failed to pair with 192.168.1.50:37123"),
        )
    )

    tab.pair_ip_edit.setText("192.168.1.50")
    tab.pair_port_spin.setValue(37123)
    tab.pair_code_edit.setText("000000")
    tab.pair_btn.click()

    for _ in range(50):
        qapp.processEvents()
        if tab.pair_btn.isEnabled() and "failed" in tab.pair_status_label.text().lower():
            break
        time.sleep(0.02)

    manager.pair_wireless.assert_called_once_with("192.168.1.50", 37123, "000000")
    assert "failed" in tab.pair_status_label.text().lower()


def test_devices_tab_detailed_descriptions_toggle(qapp: QApplication) -> None:
    """Verify apply_detailed_descriptions updates accessible descriptions on all controls."""
    tab, _, _ = _create_test_devices_tab([])

    tab.apply_detailed_descriptions(True)
    assert tab.wireless_ip_edit.accessibleDescription() != ""
    assert tab.pair_code_edit.accessibleDescription() != ""
    assert tab.refresh_btn.accessibleDescription() != ""

    tab.apply_detailed_descriptions(False)
    assert tab.wireless_ip_edit.accessibleDescription() == ""
    assert tab.pair_code_edit.accessibleDescription() == ""
    assert tab.refresh_btn.accessibleDescription() == ""


def test_devices_tab_install_bridge_button(qapp: QApplication) -> None:
    """Install Companion App button is disabled when empty and invokes callback when connected."""
    called: list[str] = []
    tab_standalone = DevicesTab()
    assert tab_standalone.install_bridge_btn.isEnabled() is False

    tab_no_dev, _, client = _create_test_devices_tab([])
    tab_no_dev.set_install_bridge_callback(lambda: called.append("ran"))
    assert tab_no_dev.install_bridge_btn.accessibleName() == "Install Companion App"
    assert tab_no_dev.install_bridge_btn.isEnabled() is False

    tab_no_dev.install_bridge_btn.click()
    assert called == []

    # Unauthorized device enables the button (list is non-empty) and warns on click.
    unauth_dev = Device(serial="DEV_UNAUTH", state=DeviceState.UNAUTHORIZED, model="Pixel")
    client.devices = [unauth_dev]
    tab_no_dev.refresh_btn.click()
    assert tab_no_dev.install_bridge_btn.isEnabled() is True
    tab_no_dev.install_bridge_btn.click()
    assert called == []
    assert "connect and select" in tab_no_dev.status_label.text().lower()

    # Disconnecting all devices disables the button again.
    client.devices = []
    tab_no_dev.refresh_btn.click()
    assert tab_no_dev.install_bridge_btn.isEnabled() is False

    dev = Device(serial="DEV1", state=DeviceState.CONNECTED, model="Pixel")
    tab_with_dev, mgr_with_dev, _ = _create_test_devices_tab([dev])
    mgr_with_dev.select_device("DEV1")
    tab_with_dev.set_install_bridge_callback(lambda: called.append("ran"))
    assert tab_with_dev.install_bridge_btn.isEnabled() is True
    tab_with_dev.install_bridge_btn.click()
    assert called == ["ran"]

"""Unit tests for QR code wireless ADB pairing across Core, Application, and Presentation."""

from __future__ import annotations

import time
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.enums.connection_type import ConnectionType
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbResult
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.wireless_pairing import MdnsServiceEntry, QrPairingSession
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.presentation.dialogs.qr_pair_dialog import QrPairDialog, render_qr_pixmap
from a11yadbui.presentation.tabs.devices_tab import DevicesTab
from a11yadbui.presentation.widgets import AccessibleTextEditReadOnly
from tests.mocks.fake_adb import FakeAdbClient


def _wait_until(qapp: QApplication, predicate: object, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if callable(predicate) and predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(callable(predicate) and predicate())


class _SequenceMdnsAdbClient(FakeAdbClient):
    """FakeAdbClient supporting dynamic responses per command invocation."""

    def __init__(self, handler: object) -> None:
        super().__init__(devices=[])
        self._handler = handler

    def execute_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        self.executed_commands.append(command)
        if callable(self._handler):
            res = self._handler(command, self)
            if isinstance(res, AdbResult):
                return res
        return super().execute_command(
            command,
            target_device=target_device,
            timeout=timeout,
            cancellation_token=cancellation_token,
            binary=binary,
        )


def test_qr_pairing_session_payload_and_generation() -> None:
    session = DeviceManager.create_qr_pairing_session()
    assert session.service_name.startswith("adbqr-")
    assert len(session.password) == 12
    assert session.password.isalnum()
    assert session.payload == f"WIFI:T:ADB;S:{session.service_name};P:{session.password};;"


def test_parse_mdns_services_handles_tabs_spaces_and_ipv6() -> None:
    raw = (
        "List of discovered mdns services\n"
        "adbqr-1a2b3c4d\t_adb-tls-pairing._tcp\t192.168.1.50:37123\n"
        "adb-pixel-xyz   _adb-tls-connect._tcp.   192.168.1.50:40111\n"
        "adb-ipv6   _adb-tls-pairing._tcp   [fe80::1]:38000\n"
        "ignored_line_without_service\n"
        "bad_port\t_adb-tls-pairing._tcp\t192.168.1.50:notaport\n"
    )
    entries = DeviceManager.parse_mdns_services(raw)
    assert entries == [
        MdnsServiceEntry("adbqr-1a2b3c4d", "_adb-tls-pairing._tcp", "192.168.1.50", 37123),
        MdnsServiceEntry("adb-pixel-xyz", "_adb-tls-connect._tcp.", "192.168.1.50", 40111),
        MdnsServiceEntry("adb-ipv6", "_adb-tls-pairing._tcp", "[fe80::1]", 38000),
    ]


def test_check_mdns_available_variants() -> None:
    bus = EventBus()

    ok_client = FakeAdbClient(
        responses={
            "mdns check": AdbResult(exit_code=0, stdout="mdns daemon version [0.0.0]", stderr="")
        }
    )
    ok_mgr = DeviceManager(ok_client, bus, ApplicationState())
    assert ok_mgr.check_mdns_available() == (True, "")

    old_client = FakeAdbClient(
        responses={"mdns check": AdbResult(exit_code=1, stdout="", stderr="unknown command mdns")}
    )
    old_mgr = DeviceManager(old_client, bus, ApplicationState())
    ok, msg = old_mgr.check_mdns_available()
    assert ok is False
    assert "31" in msg


def test_pair_with_qr_succeeds_and_detects_autoconnected_device() -> None:
    session = QrPairingSession(service_name="adbqr-deadbeef", password="AbCd1234EfGh")

    def handler(cmd: AdbCommand, client: _SequenceMdnsAdbClient) -> AdbResult | None:
        if cmd.command == "mdns" and cmd.arguments == ["check"]:
            return AdbResult(
                exit_code=0, stdout="mdns daemon version [adb discovery 0.0.0]", stderr=""
            )
        if cmd.command == "mdns" and cmd.arguments == ["services"]:
            return AdbResult(
                exit_code=0,
                stdout="adbqr-deadbeef\t_adb-tls-pairing._tcp\t192.168.1.42:37777\n",
                stderr="",
            )
        if cmd.command == "pair":
            assert cmd.arguments == ["192.168.1.42:37777", "AbCd1234EfGh"]
            client.devices = [
                Device(
                    serial="adb-pixel-9._adb-tls-connect._tcp",
                    state=DeviceState.CONNECTED,
                    model="Pixel_9",
                    connection_type=ConnectionType.WIRELESS_MDNS_TLS,
                )
            ]
            return AdbResult(
                exit_code=0,
                stdout="Successfully paired to 192.168.1.42:37777 [guid=adb-pixel-9]",
                stderr="",
            )
        return None

    client = _SequenceMdnsAdbClient(handler)
    manager = DeviceManager(client, EventBus(), ApplicationState())
    statuses: list[str] = []

    res = manager.pair_with_qr(
        session,
        timeout_seconds=2.0,
        connect_timeout_seconds=1.0,
        poll_interval=0.01,
        on_status=statuses.append,
    )

    assert res.success is True
    assert "adb-pixel-9._adb-tls-connect._tcp" in (res.data or "")
    assert len(statuses) >= 3


def test_pair_with_qr_fallback_single_service_and_explicit_connect() -> None:
    session = QrPairingSession(service_name="adbqr-11223344", password="PassWord9876")
    paired = False

    def handler(cmd: AdbCommand, client: _SequenceMdnsAdbClient) -> AdbResult | None:
        nonlocal paired
        if cmd.command == "mdns" and cmd.arguments == ["check"]:
            return AdbResult(exit_code=0, stdout="mdns daemon version [0.0.0]", stderr="")
        if cmd.command == "mdns" and cmd.arguments == ["services"]:
            if not paired:
                # Instance name differs, but it is the lone pairing service
                return AdbResult(
                    exit_code=0,
                    stdout="adb-other-name\t_adb-tls-pairing._tcp\t10.0.0.15:39001\n",
                    stderr="",
                )
            return AdbResult(
                exit_code=0,
                stdout="adb-other-name\t_adb-tls-connect._tcp\t10.0.0.15:41234\n",
                stderr="",
            )
        if cmd.command == "pair":
            paired = True
            return AdbResult(
                exit_code=0, stdout="Successfully paired to 10.0.0.15:39001", stderr=""
            )
        if cmd.command == "connect":
            assert cmd.arguments == ["10.0.0.15:41234"]
            return AdbResult(exit_code=0, stdout="connected to 10.0.0.15:41234", stderr="")
        return None

    client = _SequenceMdnsAdbClient(handler)
    manager = DeviceManager(client, EventBus(), ApplicationState())
    res = manager.pair_with_qr(
        session,
        timeout_seconds=2.0,
        connect_timeout_seconds=1.0,
        poll_interval=0.01,
    )
    assert res.success is True
    assert "10.0.0.15:41234" in (res.data or "")


def test_pair_with_qr_timeout_and_cancellation() -> None:
    session = QrPairingSession(service_name="adbqr-0000", password="Password1234")
    client = FakeAdbClient(
        responses={
            "mdns check": AdbResult(exit_code=0, stdout="mdns daemon version [0.0.0]", stderr=""),
            "mdns services": AdbResult(
                exit_code=0, stdout="List of discovered mdns services\n", stderr=""
            ),
        }
    )
    manager = DeviceManager(client, EventBus(), ApplicationState())

    timeout_res = manager.pair_with_qr(
        session,
        timeout_seconds=0.05,
        poll_interval=0.01,
    )
    assert timeout_res.success is False
    assert timeout_res.error is not None
    assert timeout_res.error.is_timeout is True

    token = CancellationToken()
    token.cancel()
    cancel_res = manager.pair_with_qr(
        session,
        timeout_seconds=10.0,
        poll_interval=1.0,
        cancellation_token=token,
    )
    assert cancel_res.success is False
    assert cancel_res.error is not None
    assert cancel_res.error.is_cancelled is True


def test_render_qr_pixmap_produces_valid_image(qapp: QApplication) -> None:
    pixmap = render_qr_pixmap("WIFI:T:ADB;S:adbqr-test;P:AbCd1234EfGh;;", size=220)
    assert not pixmap.isNull()
    assert pixmap.width() == 220
    assert pixmap.height() == 220


def test_qr_pair_dialog_lifecycle_and_accessibility(qapp: QApplication) -> None:
    bus = EventBus()
    state = ApplicationState()
    op_mgr = OperationManager(bus, state)
    manager = DeviceManager(FakeAdbClient(devices=[]), bus, state)

    def fake_pair_with_qr(
        session: QrPairingSession,
        **kwargs: object,
    ) -> OperationResult:
        on_status = kwargs.get("on_status")
        if callable(on_status):
            on_status("Phone detected at 192.168.1.20:37000. Pairing...")
        return OperationResult(
            success=True,
            data="Successfully paired and connected to 192.168.1.20:41000",
        )

    with patch.object(manager, "pair_with_qr", side_effect=fake_pair_with_qr) as mock_pair:
        dialog = QrPairDialog(
            device_manager=manager,
            operation_manager=op_mgr,
            auto_start=True,
        )
        try:
            assert isinstance(dialog.instructions_edit, AccessibleTextEditReadOnly)
            assert dialog.instructions_edit.isReadOnly() is True
            assert dialog.instructions_edit.focusPolicy() != Qt.FocusPolicy.NoFocus
            assert "Wireless debugging" in dialog.instructions_edit.toPlainText()
            assert dialog.instructions_label.textFormat() == Qt.TextFormat.PlainText
            assert dialog.status_label.textFormat() == Qt.TextFormat.PlainText
            assert dialog.status_label.focusPolicy() == Qt.FocusPolicy.TabFocus
            assert dialog.qr_label.pixmap() is not None
            assert not dialog.qr_label.pixmap().isNull()
            assert dialog.qr_label.accessibleName() == "Wireless debugging QR code image"
            assert dialog.close_btn.accessibleName() == "Close"
            assert dialog.cancel_btn.accessibleName() == "Cancel QR pairing"

            assert _wait_until(qapp, lambda: dialog.pairing_succeeded)
            assert mock_pair.call_count == 1
            assert "192.168.1.20:41000" in dialog.status_label.text()
            assert dialog.cancel_btn.isEnabled() is False
            assert dialog.close_btn.isEnabled() is True

            # Regenerate starts a second session
            dialog.regenerate_btn.click()
            assert _wait_until(qapp, lambda: mock_pair.call_count == 2 and dialog.pairing_succeeded)

            # Cancel button stops waiting without closing dialog
            dialog._on_cancel_waiting_clicked()
            assert "cancelled" in dialog.status_label.text().lower()
            assert dialog.cancel_btn.isEnabled() is False
        finally:
            dialog.reject()
            dialog.deleteLater()
            op_mgr.shutdown(timeout=1.0)


def test_devices_tab_qr_pair_button_opens_dialog(qapp: QApplication) -> None:
    bus = EventBus()
    state = ApplicationState()
    manager = DeviceManager(FakeAdbClient(devices=[]), bus, state)
    tab = DevicesTab(device_manager=manager, event_bus=bus)
    try:
        assert tab.qr_pair_btn.accessibleName() == "Pair with QR Code"
        with patch("a11yadbui.presentation.tabs.devices_tab.QrPairDialog") as mock_dlg_cls:
            instance = mock_dlg_cls.return_value
            instance.result_message = "Successfully paired and connected to 192.168.1.20:41000"
            instance.pairing_succeeded = True
            tab.qr_pair_btn.click()
            mock_dlg_cls.assert_called_once()
            instance.exec.assert_called_once()
        assert "192.168.1.20:41000" in tab.pair_status_label.text()
    finally:
        tab.dispose()
        tab.deleteLater()

"""DeviceManager coordinating device discovery, tracking, and selection."""

import logging
import secrets
import string
import threading
import time
from collections.abc import Callable

from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.enums.connection_type import ConnectionType
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.enums.settings_enums import RebootMode
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    DeviceConnectedEvent,
    DeviceDisconnectedEvent,
    DeviceListChangedEvent,
    DeviceStateChangedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbClient
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.wireless_pairing import MdnsServiceEntry, QrPairingSession
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.operations.operation_result import OperationError, OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.localization import _

logger = logging.getLogger(__name__)

_PAIR_SERVICE_PREFIX = "_adb-tls-pairing"
_CONNECT_SERVICE_PREFIX = "_adb-tls-connect"
_QR_PASSWORD_ALPHABET = string.ascii_letters + string.digits


def _wait_cancellable(seconds: float, token: CancellationToken | None) -> bool:
    """Wait up to ``seconds`` or return False immediately when ``token`` is cancelled."""
    if token is None:
        time.sleep(seconds)
        return True
    if token.is_cancelled:
        return False

    wakeup = threading.Event()
    token.add_callback(wakeup.set)
    try:
        if token.is_cancelled:
            return False
        wakeup.wait(timeout=seconds)
    finally:
        token.remove_callback(wakeup.set)
    return not token.is_cancelled


class DeviceManager:
    """Manages connected Android devices, tracks current device selection, and emits events."""

    def __init__(
        self,
        adb_client: AdbClient,
        event_bus: EventBus,
        state: ApplicationState,
    ) -> None:
        self.adb_client = adb_client
        self.event_bus = event_bus
        self.state = state
        # Device discovery runs from the background DeviceMonitor as well as from
        # user-triggered operations; serialize all device-state mutations.
        self._lock = threading.RLock()

    def get_devices(self) -> list[Device]:
        """Return the current list of known devices."""
        return list(self.state.devices)

    def get_current_device(self) -> Device | None:
        """Return the currently selected active device."""
        return self.state.current_device

    def select_device(self, serial: str | None) -> None:
        """Set the active device by serial number, or deselect if None."""
        with self._lock:
            self._select_device_locked(serial)

    def _select_device_locked(self, serial: str | None) -> None:
        if serial is None:
            if self.state.current_device is not None:
                logger.info("Deselected active device (was: %s)", self.state.current_device.serial)
                self.state.current_device = None
                self.event_bus.publish(CurrentDeviceChangedEvent(device=None))
            return

        matching = next((d for d in self.state.devices if d.serial == serial), None)
        if matching != self.state.current_device:
            logger.info(
                "Selected active device: %s (%s)", serial, matching.model if matching else "unknown"
            )
            self.state.current_device = matching
            self.event_bus.publish(CurrentDeviceChangedEvent(device=matching))

    def refresh_devices(self) -> list[Device]:
        """Query ADB for connected devices, reconcile changes, and publish lifecycle events."""
        with self._lock:
            return self._refresh_devices_locked()

    def _refresh_devices_locked(self) -> list[Device]:
        discovered = self.adb_client.get_devices()

        prev_by_serial = {d.serial: d for d in self.state.devices}
        new_by_serial = {d.serial: d for d in discovered}

        # 1. Detect disconnected devices
        for serial in prev_by_serial:
            if serial not in new_by_serial:
                logger.info("Device disconnected: serial=%s", serial)
                self.event_bus.publish(DeviceDisconnectedEvent(serial=serial))

        # 2. Detect newly connected devices
        for serial, device in new_by_serial.items():
            if serial not in prev_by_serial:
                conn_label = (
                    device.connection_type.value
                    if isinstance(device.connection_type, ConnectionType)
                    else str(device.connection_type)
                )
                logger.info(
                    "Device connected: serial=%s state=%s conn_type=%s model=%s",
                    serial,
                    device.state.value,
                    conn_label,
                    device.model,
                )
                self.event_bus.publish(DeviceConnectedEvent(device=device))

        # 3. Detect state changes for existing devices
        for serial, device in new_by_serial.items():
            if serial in prev_by_serial:
                prev_device = prev_by_serial[serial]
                if prev_device.state != device.state:
                    logger.info(
                        "Device state transition: serial=%s %s -> %s",
                        serial,
                        prev_device.state.value,
                        device.state.value,
                    )
                    self.event_bus.publish(
                        DeviceStateChangedEvent(
                            device=device,
                            previous_state=prev_device.state,
                            new_state=device.state,
                        )
                    )

        # 4. Check if device list changed
        list_changed = prev_by_serial != new_by_serial
        self.state.devices = discovered
        if list_changed:
            logger.debug(
                "Device list changed: total=%d (connected=%d)",
                len(discovered),
                sum(1 for d in discovered if d.state == DeviceState.CONNECTED),
            )
            self.event_bus.publish(DeviceListChangedEvent(devices=discovered))

        # 5. Reconcile current device
        if self.state.current_device is not None:
            current_serial = self.state.current_device.serial
            if current_serial in new_by_serial:
                # Device is still present, update reference if attributes changed
                updated_current = new_by_serial[current_serial]
                if self.state.current_device != updated_current:
                    self.state.current_device = updated_current
                    self.event_bus.publish(CurrentDeviceChangedEvent(device=updated_current))
            else:
                # Current device disappeared!
                logger.info("Current active device disappeared: %s", current_serial)
                self.state.current_device = None
                self.event_bus.publish(CurrentDeviceChangedEvent(device=None))
        else:
            # Auto-select the first connected device if none selected
            first_connected = next(
                (d for d in discovered if d.state == DeviceState.CONNECTED), None
            )
            if first_connected is not None:
                logger.info("Auto-selected first connected device: %s", first_connected.serial)
                self.state.current_device = first_connected
                self.event_bus.publish(CurrentDeviceChangedEvent(device=first_connected))
            elif discovered:
                # Fallback to first device in list even if unauthorized/offline
                self.state.current_device = discovered[0]
                self.event_bus.publish(CurrentDeviceChangedEvent(device=discovered[0]))

        return discovered

    def reboot_device(self, serial: str, mode: RebootMode = RebootMode.SYSTEM) -> OperationResult:
        """Reboot an Android device into the specified mode."""
        logger.info("Reboot requested: serial=%s mode=%s", serial, mode.label)
        cmd = AdbCommand(
            command="reboot",
            arguments=list(mode.adb_args),
            target_device=serial,
        )
        result = self.adb_client.execute_command(cmd, target_device=serial)
        if result.success:
            logger.info("Device reboot succeeded: serial=%s mode=%s", serial, mode.label)
            return OperationResult(
                success=True,
                data=_("Device {serial} rebooted to {mode}").format(serial=serial, mode=mode.label),
            )
        logger.error(
            "Device reboot failed: serial=%s mode=%s (exit_code=%s, stderr=%s)",
            serial,
            mode.label,
            result.exit_code,
            result.stderr,
        )
        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Failed to reboot device {serial} to {mode}").format(
                    serial=serial, mode=mode.label
                ),
                technical_details=result.stderr,
                exit_code=result.exit_code,
                stderr=result.stderr,
            ),
        )

    def connect_wireless(self, host: str, port: int = 5555) -> OperationResult:
        """Connect to an Android device over TCP/IP wireless debugging."""
        host_clean = host.strip()
        logger.info("Wireless connect requested: host=%s port=%d", host_clean, port)
        if not host_clean:
            logger.warning("Wireless connect rejected: empty host/IP")
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("Host/IP address cannot be empty."),
                ),
            )

        if not (1 <= port <= 65535):
            logger.warning("Wireless connect rejected: invalid port %d", port)
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("Port must be between 1 and 65535."),
                ),
            )

        target = f"{host_clean}:{port}"
        cmd = AdbCommand(command="connect", arguments=[target])
        result = self.adb_client.execute_command(cmd)

        out = (result.stdout or "").strip()
        err = (result.stderr or "").strip()
        combined = f"{out}\n{err}".strip().lower()

        if (
            result.success
            and ("connected to" in combined or "already connected to" in combined)
            and "cannot connect" not in combined
            and "failed to connect" not in combined
        ):
            logger.info("Wireless connect succeeded: target=%s", target)
            self.refresh_devices()
            return OperationResult(
                success=True,
                data=_("Successfully connected to {target}").format(target=target),
            )

        error_detail = err or out or _("Unknown connection failure.")
        logger.error(
            "Wireless connect failed: target=%s (exit_code=%s, error=%s)",
            target,
            result.exit_code,
            error_detail,
        )
        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Failed to connect to {target}").format(target=target),
                technical_details=error_detail,
                exit_code=result.exit_code,
                stderr=err,
            ),
        )

    def disconnect_wireless(self, host_or_serial: str | None = None) -> OperationResult:
        """Disconnect from a wireless Android device or all wireless devices."""
        logger.info("Wireless disconnect requested: target=%s", host_or_serial or "all")
        args: list[str] = []
        if host_or_serial and host_or_serial.strip():
            args.append(host_or_serial.strip())

        cmd = AdbCommand(command="disconnect", arguments=args)
        result = self.adb_client.execute_command(cmd)

        out = (result.stdout or "").strip()
        err = (result.stderr or "").strip()
        combined = f"{out}\n{err}".strip().lower()

        has_error = (
            not result.success
            or "error:" in combined
            or "failed" in combined
            or "no such device" in combined
        )

        self.refresh_devices()

        if not has_error:
            if args:
                logger.info("Wireless disconnect succeeded: target=%s", args[0])
                msg = _("Disconnected from {target}").format(target=args[0])
            else:
                logger.info("Wireless disconnect all succeeded")
                msg = _("Disconnected all wireless devices.")
            return OperationResult(success=True, data=msg)

        error_detail = err or out or _("Disconnection failed.")
        logger.error(
            "Wireless disconnect failed: target=%s (exit_code=%s, error=%s)",
            host_or_serial,
            result.exit_code,
            error_detail,
        )
        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Failed to disconnect wireless device."),
                technical_details=error_detail,
                exit_code=result.exit_code,
                stderr=result.stderr,
            ),
        )

    def pair_wireless(self, host: str, port: int, pairing_code: str) -> OperationResult:
        """Pair with an Android 11+ device using Wi-Fi pairing code and port."""
        host_clean = host.strip()
        code_clean = pairing_code.strip()
        logger.info(
            "Wireless pairing requested: host=%s port=%d (code=[REDACTED])", host_clean, port
        )

        if not host_clean:
            logger.warning("Wireless pairing rejected: empty host/IP")
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("Host/IP address cannot be empty."),
                ),
            )

        if not (1 <= port <= 65535):
            logger.warning("Wireless pairing rejected: invalid port %d", port)
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("Port must be between 1 and 65535."),
                ),
            )

        if not (code_clean.isdigit() and len(code_clean) == 6):
            logger.warning("Wireless pairing rejected: invalid code format (not 6 digits)")
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("Pairing code must be exactly 6 numeric digits."),
                ),
            )

        return self._execute_pair(host_clean, port, code_clean)

    def _execute_pair(
        self,
        host: str,
        port: int,
        pairing_secret: str,
        cancellation_token: CancellationToken | None = None,
    ) -> OperationResult:
        """Execute `adb pair <host>:<port> <secret>` and refresh devices on success."""
        target = f"{host}:{port}"
        cmd = AdbCommand(command="pair", arguments=[target, pairing_secret])
        result = self.adb_client.execute_command(cmd, cancellation_token=cancellation_token)

        if cancellation_token and cancellation_token.is_cancelled:
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("QR code pairing was cancelled."),
                    is_cancelled=True,
                ),
            )

        out = (result.stdout or "").strip()
        err = (result.stderr or "").strip()
        combined = f"{out}\n{err}".strip().lower()

        if result.success and "successfully paired" in combined and "failed" not in combined:
            logger.info("Wireless pairing succeeded: target=%s", target)
            self.refresh_devices()
            return OperationResult(
                success=True,
                data=_("Successfully paired to {target}").format(target=target),
            )

        error_detail = err or out or _("Pairing failed.")
        logger.error(
            "Wireless pairing failed: target=%s (exit_code=%s, error=%s)",
            target,
            result.exit_code,
            error_detail,
        )
        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Failed to pair with {target}").format(target=target),
                technical_details=error_detail,
                exit_code=result.exit_code,
                stderr=err,
            ),
        )

    @staticmethod
    def create_qr_pairing_session() -> QrPairingSession:
        """Generate a fresh random QR pairing session (service name + password)."""
        service_name = f"adbqr-{secrets.token_hex(4)}"
        password = "".join(secrets.choice(_QR_PASSWORD_ALPHABET) for _ in range(12))
        return QrPairingSession(service_name=service_name, password=password)

    @staticmethod
    def parse_mdns_services(output: str) -> list[MdnsServiceEntry]:
        """Parse `adb mdns services` stdout into structured MdnsServiceEntry rows."""
        entries: list[MdnsServiceEntry] = []
        for raw_line in output.splitlines():
            line = raw_line.strip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t") if "\t" in line else line.split()
            if len(parts) < 3 or not parts[1].startswith("_adb-tls-"):
                continue
            instance, svc_type, endpoint = parts[0].strip(), parts[1].strip(), parts[2].strip()
            ip, sep, port_str = endpoint.rpartition(":")
            if not sep or not ip or not port_str.isdigit():
                continue
            port = int(port_str)
            if 1 <= port <= 65535:
                entries.append(
                    MdnsServiceEntry(
                        instance_name=instance,
                        service_type=svc_type,
                        ip=ip,
                        port=port,
                    )
                )
        return entries

    def check_mdns_available(
        self,
        cancellation_token: CancellationToken | None = None,
    ) -> tuple[bool, str]:
        """Verify that the ADB server supports mDNS wireless discovery."""
        result = self.adb_client.execute_command(
            AdbCommand(command="mdns", arguments=["check"]),
            cancellation_token=cancellation_token,
        )
        out = (result.stdout or "").strip()
        err = (result.stderr or "").strip()
        combined = f"{out}\n{err}".strip()
        lowered = combined.lower()

        if result.success and "daemon version" in lowered:
            logger.info("ADB mDNS discovery available: %s", out)
            return True, ""

        logger.warning(
            "ADB mDNS check failed (exit_code=%s, output=%s)",
            result.exit_code,
            combined or "empty",
        )

        if "unknown command" in lowered or "usage:" in lowered:
            return (
                False,
                _(
                    "This ADB version does not support mDNS discovery. "
                    "Please update Android platform-tools (31 or newer)."
                ),
            )

        return (
            False,
            _("ADB mDNS discovery is unavailable: {details}").format(
                details=combined or _("unknown error")
            ),
        )

    def list_mdns_services(
        self,
        cancellation_token: CancellationToken | None = None,
    ) -> list[MdnsServiceEntry]:
        """Query `adb mdns services` and return parsed service entries."""
        result = self.adb_client.execute_command(
            AdbCommand(command="mdns", arguments=["services"]),
            cancellation_token=cancellation_token,
        )
        if not result.success:
            return []
        return self.parse_mdns_services(result.stdout or "")

    def pair_with_qr(
        self,
        session: QrPairingSession,
        *,
        timeout_seconds: float = 120.0,
        connect_timeout_seconds: float = 20.0,
        poll_interval: float = 1.0,
        cancellation_token: CancellationToken | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> OperationResult:
        """Wait for a device to scan ``session`` QR code, pair over mDNS, and connect."""
        if cancellation_token and cancellation_token.is_cancelled:
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("QR code pairing was cancelled."), is_cancelled=True
                ),
            )

        if not session.service_name.strip() or not session.password.strip():
            return OperationResult(
                success=False,
                error=OperationError(message=_("Invalid QR pairing session.")),
            )

        logger.info("QR wireless pairing started: service=%s", session.service_name)
        mdns_ok, mdns_error = self.check_mdns_available(cancellation_token=cancellation_token)
        if cancellation_token and cancellation_token.is_cancelled:
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("QR code pairing was cancelled."), is_cancelled=True
                ),
            )
        if not mdns_ok:
            logger.warning("QR pairing aborted because mDNS is unavailable: %s", mdns_error)
            return OperationResult(
                success=False,
                error=OperationError(message=mdns_error),
            )

        initial_connected = {
            d.serial for d in self.state.devices if d.state == DeviceState.CONNECTED
        }

        if on_status is not None:
            on_status(_("Waiting for phone to scan the QR code..."))

        target_svc = self._wait_for_pairing_service(
            session.service_name,
            timeout_seconds=timeout_seconds,
            poll_interval=poll_interval,
            cancellation_token=cancellation_token,
        )
        if cancellation_token and cancellation_token.is_cancelled:
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("QR code pairing was cancelled."), is_cancelled=True
                ),
            )
        if target_svc is None:
            logger.warning("QR pairing timed out: service=%s", session.service_name)
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_(
                        "Timed out waiting for the phone to scan the QR code. "
                        "Make sure both devices are on the same Wi-Fi network."
                    ),
                    technical_details=_(
                        "No _adb-tls-pairing mDNS service appeared before timeout."
                    ),
                    is_timeout=True,
                ),
            )

        target = f"{target_svc.ip}:{target_svc.port}"
        if on_status is not None:
            on_status(_("Phone detected at {target}. Pairing...").format(target=target))

        pair_result = self._execute_pair(
            target_svc.ip,
            target_svc.port,
            session.password,
            cancellation_token=cancellation_token,
        )
        if not pair_result.success:
            return pair_result

        if on_status is not None:
            on_status(_("Paired with {target}. Waiting for connection...").format(target=target))

        connected_serial = self._ensure_connected_after_pair(
            target_svc.ip,
            initial_connected=initial_connected,
            timeout_seconds=connect_timeout_seconds,
            poll_interval=poll_interval,
            cancellation_token=cancellation_token,
        )
        if cancellation_token and cancellation_token.is_cancelled:
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("QR code pairing was cancelled."), is_cancelled=True
                ),
            )

        if connected_serial:
            return OperationResult(
                success=True,
                data=_("Successfully paired and connected to {target}").format(
                    target=connected_serial
                ),
            )

        return OperationResult(
            success=True,
            data=_(
                "Paired with {target}. If the device does not connect automatically, "
                "ensure Wireless Debugging stays enabled or connect manually."
            ).format(target=target),
        )

    def _wait_for_pairing_service(
        self,
        service_name: str,
        *,
        timeout_seconds: float,
        poll_interval: float,
        cancellation_token: CancellationToken | None,
    ) -> MdnsServiceEntry | None:
        """Poll `adb mdns services` until matching `_adb-tls-pairing` appears or timeout."""
        deadline = time.monotonic() + max(timeout_seconds, 0.0)
        last_seen_summary: list[tuple[str, str, str, int]] | None = None
        while True:
            if cancellation_token and cancellation_token.is_cancelled:
                return None

            services = self.list_mdns_services(cancellation_token=cancellation_token)
            summary = [(s.instance_name, s.service_type, s.ip, s.port) for s in services]
            if summary != last_seen_summary:
                logger.info("mDNS services discovered during QR pairing: %s", summary)
                last_seen_summary = summary

            pairing = [s for s in services if s.service_type.startswith(_PAIR_SERVICE_PREFIX)]
            exact = [s for s in pairing if s.instance_name == service_name]
            if exact:
                logger.info(
                    "Matched QR pairing service by instance name: %s -> %s:%d",
                    exact[0].instance_name,
                    exact[0].ip,
                    exact[0].port,
                )
                return exact[0]
            if len(pairing) == 1:
                # Some Android builds do not echo the QR service name in mDNS;
                # the random 12-char password still authenticates the right device.
                logger.info(
                    "Using lone pairing service fallback: %s -> %s:%d",
                    pairing[0].instance_name,
                    pairing[0].ip,
                    pairing[0].port,
                )
                return pairing[0]

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if not _wait_cancellable(min(poll_interval, remaining), cancellation_token):
                return None

    def _ensure_connected_after_pair(
        self,
        pair_ip: str,
        *,
        initial_connected: set[str],
        timeout_seconds: float,
        poll_interval: float,
        cancellation_token: CancellationToken | None,
    ) -> str | None:
        """Wait for ADB auto-connect or connect explicitly via `_adb-tls-connect`."""
        deadline = time.monotonic() + max(timeout_seconds, 0.0)
        while True:
            if cancellation_token and cancellation_token.is_cancelled:
                return None

            devices = self.refresh_devices()
            for dev in devices:
                if dev.state != DeviceState.CONNECTED:
                    continue
                if dev.serial not in initial_connected and dev.is_wireless:
                    return dev.serial
                if dev.serial.startswith(f"{pair_ip}:"):
                    return dev.serial

            services = self.list_mdns_services(cancellation_token=cancellation_token)
            for svc in services:
                if svc.service_type.startswith(_CONNECT_SERVICE_PREFIX) and svc.ip == pair_ip:
                    res = self.connect_wireless(svc.ip, svc.port)
                    if res.success:
                        return f"{svc.ip}:{svc.port}"

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if not _wait_cancellable(min(poll_interval, remaining), cancellation_token):
                return None

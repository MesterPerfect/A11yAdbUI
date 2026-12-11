"""Standard implementation of AdbClient using AdbTransport."""

import logging
import os
import re
import socket
from collections.abc import Iterator

from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.enums.connection_type import classify_connection_type
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.interfaces.adb import AdbClient, AdbResult, AdbTransport
from a11yadbui.core.models.adb_version import AdbVersion
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.cancellation import CancellationToken

logger = logging.getLogger(__name__)

_DEFAULT_ADB_SERVER_PORT = 5037


def resolve_adb_server_port() -> int:
    """Return the ADB server TCP port from ANDROID_ADB_SERVER_PORT or 5037."""
    raw = os.environ.get("ANDROID_ADB_SERVER_PORT", "").strip()
    if raw.isdigit():
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    return _DEFAULT_ADB_SERVER_PORT


def is_adb_server_running(
    host: str = "127.0.0.1",
    port: int | None = None,
    timeout: float = 0.15,
) -> bool:
    """Return True if an ADB server is currently accepting TCP connections."""
    target_port = port if port is not None else resolve_adb_server_port()
    try:
        with socket.create_connection((host, target_port), timeout=timeout):
            return True
    except OSError:
        return False


class StandardAdbClient(AdbClient):
    """Executes higher-level ADB queries and parses device and version outputs."""

    def __init__(self, transport: AdbTransport) -> None:
        self.transport = transport

    def execute_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        """Execute a raw ADB command through transport."""
        return self.transport.execute(
            command,
            target_device=target_device,
            timeout=timeout,
            cancellation_token=cancellation_token,
            binary=binary,
        )

    def stream_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        """Stream output lines of an ADB command through transport."""
        return self.transport.stream(
            command,
            target_device=target_device,
            cancellation_token=cancellation_token,
        )

    def get_version(self) -> AdbVersion:
        """Query and parse 'adb version' output."""
        result = self.transport.execute(AdbCommand(command="version"))
        if not result.success:
            logger.warning(
                "AdbClient failed to query adb version: %s",
                result.stderr or result.stdout,
            )
            return AdbVersion(
                raw=result.stderr or result.stdout,
                version_string="unknown",
            )

        raw = result.stdout.strip()
        version_match = re.search(r"Android Debug Bridge version\s+([\d.]+)", raw, re.IGNORECASE)
        version_string = version_match.group(1) if version_match else "unknown"

        installed_match = re.search(r"Installed as\s+(.+)", raw, re.IGNORECASE)
        installed_path = installed_match.group(1).strip() if installed_match else None

        logger.debug(
            "AdbClient version query succeeded: version=%s path=%s",
            version_string,
            installed_path,
        )

        return AdbVersion(
            raw=raw,
            version_string=version_string,
            installed_path=installed_path,
        )

    def get_devices(self) -> list[Device]:
        """Query 'adb devices -l' and parse into structured Device domain models."""
        logger.debug("AdbClient querying 'adb devices -l'")
        result = self.transport.execute(AdbCommand(command="devices", arguments=["-l"]))
        if not result.success:
            logger.warning(
                "AdbClient 'adb devices -l' query failed: %s",
                result.stderr or result.stdout,
            )
            return []

        devices: list[Device] = []
        raw_lines = result.stdout.splitlines()
        for line in raw_lines:
            device = self._parse_device_line(line)
            if device is not None:
                devices.append(device)

        logger.debug(
            "AdbClient parsed %d device(s) from %d raw line(s)",
            len(devices),
            len(raw_lines),
        )
        return devices

    def _parse_device_line(self, line: str) -> Device | None:
        """Parse a single line from 'adb devices -l'. Returns None for headers/noise."""
        cleaned = line.strip()
        if not cleaned:
            return None

        # Skip ADB daemon messages and header
        if cleaned.startswith("*") or cleaned.lower().startswith("list of devices attached"):
            return None

        parts = cleaned.split()
        if len(parts) < 2:
            return None

        serial = parts[0]
        raw_state = parts[1].lower()

        # Map state string to DeviceState enum
        state_mapping = {
            "device": DeviceState.CONNECTED,
            "unauthorized": DeviceState.UNAUTHORIZED,
            "offline": DeviceState.OFFLINE,
            "connecting": DeviceState.CONNECTING,
            "disconnected": DeviceState.DISCONNECTED,
        }
        if raw_state not in state_mapping:
            return None
        state = state_mapping[raw_state]

        # Parse metadata key:value pairs from remainder of parts
        metadata: dict[str, str] = {}
        for part in parts[2:]:
            if ":" in part:
                k, v = part.split(":", 1)
                metadata[k.lower()] = v

        model = metadata.get("model")
        connection_type = classify_connection_type(serial, metadata)

        device = Device(
            serial=serial,
            state=state,
            model=model,
            connection_type=connection_type,
        )
        logger.debug(
            "Parsed device entry: serial=%s state=%s conn_type=%s model=%s",
            serial,
            state.value,
            connection_type.value if hasattr(connection_type, "value") else connection_type,
            model,
        )
        return device

    def kill_server(self, timeout: float | None = 2.0) -> bool:
        """Stop the background ADB server daemon cleanly via 'adb kill-server'."""
        logger.debug("AdbClient executing 'adb kill-server' (timeout=%s)", timeout)
        result = self.transport.execute(AdbCommand(command="kill-server"), timeout=timeout)
        if result.success:
            logger.info("ADB server stopped cleanly")
            return True
        logger.warning(
            "AdbClient 'adb kill-server' returned exit_code=%s: %s",
            result.exit_code,
            (result.stderr or result.stdout).strip(),
        )
        return False

    def close(self) -> None:
        """Close ADB client and underlying transport/processes."""
        if hasattr(self.transport, "close"):
            self.transport.close()

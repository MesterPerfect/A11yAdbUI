"""Fake implementations of ADB protocols for testing without hardware."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.interfaces.adb import (
    AdbClient,
    AdbResult,
    AdbTransport,
    ProcessResult,
    ProcessRunner,
)
from a11yadbui.core.interfaces.adb_resolver import AdbResolver
from a11yadbui.core.models.adb_version import AdbVersion
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.cancellation import CancellationToken


class FakeProcessRunner(ProcessRunner):
    """Fake process runner returning pre-configured or default results."""

    def __init__(
        self,
        default_stdout: str = "",
        default_exit_code: int = 0,
        default_stdout_bytes: bytes = b"",
        stream_lines: list[str] | None = None,
    ) -> None:
        self.default_stdout = default_stdout
        self.default_exit_code = default_exit_code
        self.default_stdout_bytes = default_stdout_bytes
        self.stream_lines = stream_lines or []
        self.recorded_calls: list[dict[str, Any]] = []

    def run(
        self,
        executable: str | Path,
        args: list[str],
        cwd: Path | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> ProcessResult:
        self.recorded_calls.append(
            {
                "executable": str(executable),
                "args": list(args),
                "cwd": cwd,
                "timeout": timeout,
                "cancellation_token": cancellation_token,
                "binary": binary,
            }
        )
        return ProcessResult(
            exit_code=self.default_exit_code,
            stdout="" if binary else self.default_stdout,
            stderr="",
            stdout_bytes=self.default_stdout_bytes if binary else b"",
        )

    def stream(
        self,
        executable: str | Path,
        args: list[str],
        cwd: Path | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        self.recorded_calls.append(
            {
                "executable": str(executable),
                "args": list(args),
                "cwd": cwd,
                "cancellation_token": cancellation_token,
                "stream": True,
            }
        )
        for line in self.stream_lines:
            if cancellation_token and cancellation_token.is_cancelled:
                break
            yield line

    def close(self) -> None:
        self.recorded_calls.append({"close": True})


class FakeAdbTransport(AdbTransport):
    """Fake ADB transport recording commands and returning stubbed results."""

    def __init__(
        self,
        default_result: AdbResult | None = None,
        stream_lines: list[str] | None = None,
    ) -> None:
        self.default_result = default_result or AdbResult(
            exit_code=0, stdout="fake output", stderr=""
        )
        self.stream_lines = stream_lines or []
        self.executed_commands: list[tuple[AdbCommand, str | None]] = []

    def execute(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        self.executed_commands.append((command, target_device))
        return self.default_result

    def stream(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        self.executed_commands.append((command, target_device))
        for line in self.stream_lines:
            if cancellation_token and cancellation_token.is_cancelled:
                break
            yield line

    def close(self) -> None:
        pass


class FakeAdbClient(AdbClient):
    """Fake ADB client providing simulated device list and command execution."""

    def __init__(
        self,
        devices: list[Device] | None = None,
        responses: dict[str, AdbResult] | None = None,
        stream_lines: list[str] | None = None,
        version_info: AdbVersion | None = None,
    ) -> None:
        self.devices: list[Device] = (
            devices
            if devices is not None
            else [
                Device(
                    serial="emulator-5554",
                    state=DeviceState.CONNECTED,
                    model="sdk_gphone64_arm64",
                    manufacturer="Google",
                    android_version="14",
                    sdk_version="34",
                    connection_type="emulator",
                )
            ]
        )
        self.responses = responses or {}
        self.stream_lines = stream_lines or []
        self.version_info = version_info or AdbVersion(
            raw="Android Debug Bridge version 1.0.41",
            version_string="1.0.41",
            installed_path="/fake/path/adb",
        )
        self.executed_commands: list[AdbCommand] = []
        self.kill_server_calls: int = 0

    def get_version(self) -> AdbVersion:
        return self.version_info

    def get_devices(self) -> list[Device]:
        return list(self.devices)

    def execute_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        self.executed_commands.append(command)
        # Check custom response mappings by command string or argument substring
        cmd_str = f"{command.command} {' '.join(command.arguments)}"
        for key, res in self.responses.items():
            if key in cmd_str:
                return res
        return AdbResult(exit_code=0, stdout="success", stderr="")

    def stream_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        self.executed_commands.append(command)
        for line in self.stream_lines:
            if cancellation_token and cancellation_token.is_cancelled:
                break
            yield line

    def kill_server(self) -> bool:
        self.kill_server_calls += 1
        self.executed_commands.append(AdbCommand(command="kill-server"))
        return True

    def close(self) -> None:
        pass


class FakeAdbResolver(AdbResolver):
    """Fake resolver providing a predetermined or mock ADB executable path."""

    def __init__(self, fake_path: Path | None = None) -> None:
        self.fake_path = fake_path or Path("/fake/bin/adb")
        self.custom_path: Path | None = None

    def set_custom_path(self, path: Path | str | None) -> None:
        self.custom_path = Path(path) if path else None

    def resolve_adb_path(self) -> Path | None:
        if self.custom_path:
            return self.custom_path
        return self.fake_path

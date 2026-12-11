"""Core interfaces and protocols for process execution and ADB operations."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.models.adb_version import AdbVersion
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.cancellation import CancellationToken


@dataclass(frozen=True)
class ProcessResult:
    """Result of an external process execution."""

    exit_code: int
    stdout: str
    stderr: str
    stdout_bytes: bytes = b""

    @property
    def success(self) -> bool:
        """Check if process exited with code 0."""
        return self.exit_code == 0


@dataclass(frozen=True)
class AdbResult:
    """Result of an ADB operation."""

    exit_code: int
    stdout: str
    stderr: str
    stdout_bytes: bytes = b""

    @property
    def success(self) -> bool:
        """Check if ADB returned 0."""
        return self.exit_code == 0


class ProcessRunner(Protocol):
    """Protocol for executing external system processes."""

    def run(
        self,
        executable: str | Path,
        args: list[str],
        cwd: Path | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> ProcessResult:
        """Execute a process and return its result."""
        ...

    def stream(
        self,
        executable: str | Path,
        args: list[str],
        cwd: Path | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        """Execute a process and stream stdout lines incrementally."""
        ...

    def close(self) -> None:
        """Terminate all active processes and release runner resources."""
        ...


class AdbTransport(Protocol):
    """Protocol for low-level ADB command execution transport."""

    def execute(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        """Execute a structured ADB command across the transport."""
        ...

    def stream(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        """Stream output lines of an ADB command across the transport."""
        ...

    def close(self) -> None:
        """Close transport and terminate underlying process resources."""
        ...


class AdbClient(Protocol):
    """High-level client interface for ADB interactions."""

    def get_version(self) -> AdbVersion:
        """Fetch and parse ADB version information."""
        ...

    def get_devices(self) -> list[Device]:
        """Fetch the list of connected Android devices."""
        ...

    def execute_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        """Execute an ADB command against the target device."""
        ...

    def stream_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        """Stream an ADB command's output lines against the target device."""
        ...

    def kill_server(self) -> bool:
        """Stop the background ADB server daemon cleanly."""
        ...

    def close(self) -> None:
        """Close ADB client and associated transport/processes."""
        ...

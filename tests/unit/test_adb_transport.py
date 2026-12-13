"""Tests for SubprocessAdbTransport."""

from pathlib import Path

from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.infrastructure.adb.subprocess_transport import SubprocessAdbTransport
from tests.mocks.fake_adb import FakeAdbResolver, FakeProcessRunner


def test_adb_transport_command_without_device() -> None:
    """Verify executing global ADB command constructs arguments correctly."""
    runner = FakeProcessRunner(default_stdout="Android Debug Bridge version 1.0.41")
    resolver = FakeAdbResolver(fake_path=Path("C:/bin/adb.exe"))
    transport = SubprocessAdbTransport(process_runner=runner, adb_resolver=resolver)

    cmd = AdbCommand(command="version")
    result = transport.execute(cmd)

    assert result.success is True
    assert len(runner.recorded_calls) == 1
    call = runner.recorded_calls[0]
    assert call["executable"] == str(Path("C:/bin/adb.exe"))
    assert call["args"] == ["version"]


def test_adb_transport_command_with_device() -> None:
    """Verify executing targeted ADB command injects -s <serial> prefix."""
    runner = FakeProcessRunner(default_stdout="success")
    resolver = FakeAdbResolver(fake_path=Path("C:/bin/adb.exe"))
    transport = SubprocessAdbTransport(process_runner=runner, adb_resolver=resolver)

    cmd = AdbCommand(command="shell", arguments=["getprop", "ro.product.model"])
    result = transport.execute(cmd, target_device="emulator-5554")

    assert result.success is True
    assert len(runner.recorded_calls) == 1
    call = runner.recorded_calls[0]
    assert call["args"] == ["-s", "emulator-5554", "shell", "getprop", "ro.product.model"]


def test_adb_transport_unresolved_adb() -> None:
    """Verify transport returns error result when ADB executable is not found."""
    runner = FakeProcessRunner()
    resolver = FakeAdbResolver()
    resolver.fake_path = None  # type: ignore[assignment]
    transport = SubprocessAdbTransport(process_runner=runner, adb_resolver=resolver)

    cmd = AdbCommand(command="devices")
    result = transport.execute(cmd)

    assert result.success is False
    assert result.exit_code == -1
    assert "could not be found" in result.stderr
    assert len(runner.recorded_calls) == 0

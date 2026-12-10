"""Unit tests for the centralized diagnostic logging system."""

import logging
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.events.event import DeviceConnectedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbClient, AdbResult, AdbVersion
from a11yadbui.core.models.device import Device
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.logging.logger_config import (
    get_default_log_dir,
    get_default_log_file,
    sanitize_adb_args,
    sanitize_log_message,
    setup_logging,
    shutdown_logging,
    truncate_for_log,
)
from a11yadbui.infrastructure.processes.subprocess_runner import SubprocessProcessRunner


class DummyAdbClient(AdbClient):
    """Stub ADB client for logging tests."""

    def __init__(self) -> None:
        self.commands: list[AdbCommand] = []

    def get_version(self) -> AdbVersion:
        return AdbVersion(raw="Android Debug Bridge version 1.0.41", version_string="1.0.41")

    def get_devices(self) -> list[Device]:
        return []

    def execute_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> AdbResult:
        self.commands.append(command)
        if command.command == "connect":
            return AdbResult(exit_code=0, stdout="connected to 192.168.1.50:5555", stderr="")
        if command.command == "disconnect":
            return AdbResult(exit_code=0, stdout="disconnected 192.168.1.50:5555", stderr="")
        if command.command == "pair":
            return AdbResult(
                exit_code=0, stdout="Successfully paired to 192.168.1.50:37000", stderr=""
            )
        return AdbResult(exit_code=0, stdout="Success", stderr="")

    def stream_command(
        self,
        command: AdbCommand,
        target_device: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        yield ""

    def start_server(self) -> bool:
        return True

    def kill_server(self) -> bool:
        return True

    def close(self) -> None:
        pass


def test_default_log_paths() -> None:
    """Default log directory and log file paths should point to standard application data folder."""
    log_dir = get_default_log_dir()
    log_file = get_default_log_file()
    assert log_file == log_dir / "a11yadbui.log"

    if sys.platform == "win32" and os.environ.get("APPDATA"):
        assert "tecwindow" in str(log_dir).lower()
        assert "a11yadbui" in str(log_dir).lower()


def test_setup_logging_and_file_writing(tmp_path: Path) -> None:
    """setup_logging should configure a working RotatingFileHandler and write formatted logs."""
    log_file = tmp_path / "test_a11y.log"
    setup_logging(log_file=log_file, level=logging.DEBUG)

    test_logger = logging.getLogger("a11yadbui.test_module")
    test_logger.debug("Debug diagnostic message")
    test_logger.info("Info diagnostic message")
    test_logger.warning("Warning diagnostic message")
    test_logger.error("Error diagnostic message")

    shutdown_logging()

    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "DEBUG" in content and "Debug diagnostic message" in content
    assert "INFO" in content and "Info diagnostic message" in content
    assert "WARNING" in content and "Warning diagnostic message" in content
    assert "ERROR" in content and "Error diagnostic message" in content
    assert "[a11yadbui.test_module]" in content


def test_log_rotation(tmp_path: Path) -> None:
    """RotatingFileHandler should rotate files when max_bytes threshold is exceeded."""
    log_file = tmp_path / "rotate_test.log"
    # Set small max_bytes to trigger rotation quickly
    setup_logging(log_file=log_file, max_bytes=200, backup_count=3, level=logging.INFO)

    test_logger = logging.getLogger("a11yadbui.rotator")
    for i in range(25):
        test_logger.info("Log message line %03d: %s", i, "X" * 50)

    shutdown_logging()

    assert log_file.exists()
    backup_1 = tmp_path / "rotate_test.log.1"
    assert backup_1.exists()


def test_sanitize_adb_args_pairing_code() -> None:
    """Pairing codes must be strictly redacted from arguments."""
    args = ["adb.exe", "pair", "192.168.1.50:37123", "456789"]
    sanitized = sanitize_adb_args(args)
    assert sanitized == ["adb.exe", "pair", "192.168.1.50:37123", "[REDACTED_PAIRING_CODE]"]
    assert "456789" not in sanitized

    qr_args = ["adb.exe", "pair", "192.168.1.50:37123", "AbCd1234EfGh"]
    sanitized_qr = sanitize_adb_args(qr_args)
    assert sanitized_qr == ["adb.exe", "pair", "192.168.1.50:37123", "[REDACTED_PAIRING_CODE]"]
    assert "AbCd1234EfGh" not in sanitized_qr

    # Non-pairing arguments should remain unaltered
    normal_args = ["adb.exe", "install", "-r", "C:\\path\\app.apk"]
    assert sanitize_adb_args(normal_args) == normal_args


def test_sanitize_log_message() -> None:
    """Pairing codes within log strings must be sanitized."""
    raw_msg = "Executing: pair 192.168.1.50:37123 654321 with timeout 15"
    sanitized = sanitize_log_message(raw_msg)
    assert "[REDACTED_PAIRING_CODE]" in sanitized
    assert "654321" not in sanitized

    raw_qr_msg = "Executing: pair 192.168.1.50:37123 AbCd1234EfGh with timeout 15"
    sanitized_qr = sanitize_log_message(raw_qr_msg)
    assert "[REDACTED_PAIRING_CODE]" in sanitized_qr
    assert "AbCd1234EfGh" not in sanitized_qr

    raw_payload = "Payload: WIFI:T:ADB;S:adbqr-deadbeef;P:SecretPass99;;"
    sanitized_payload = sanitize_log_message(raw_payload)
    assert "[REDACTED_PAIRING_CODE]" in sanitized_payload
    assert "SecretPass99" not in sanitized_payload

    raw_kv = "Pairing failed: pairing_code=987654 error=timed out"
    sanitized_kv = sanitize_log_message(raw_kv)
    assert "[REDACTED_PAIRING_CODE]" in sanitized_kv
    assert "987654" not in sanitized_kv


def test_truncate_for_log() -> None:
    """truncate_for_log should limit excessively large outputs."""
    assert truncate_for_log(None) == ""
    assert truncate_for_log("") == ""
    assert truncate_for_log("Short line", max_length=50) == "Short line"

    long_line = "A" * 1000
    truncated = truncate_for_log(long_line, max_length=100)
    assert len(truncated) < 200
    assert "truncated 900 chars" in truncated


def test_subprocess_runner_diagnostic_logging(tmp_path: Path) -> None:
    """SubprocessProcessRunner should log execution diagnostics (PID, exit code, duration)."""
    log_file = tmp_path / "process_test.log"
    setup_logging(log_file=log_file, level=logging.DEBUG)

    runner = SubprocessProcessRunner()
    result = runner.run(
        sys.executable, ["-c", "import sys; sys.stdout.write('hello from subprocess\\n')"]
    )

    shutdown_logging()

    assert result.exit_code == 0
    assert "hello from subprocess" in result.stdout

    content = log_file.read_text(encoding="utf-8")
    assert "Starting process:" in content
    assert "Process completed" in content
    assert "exit_code=0" in content
    assert "duration_ms=" in content


def test_event_bus_logging_and_resilience(tmp_path: Path) -> None:
    """EventBus should log published events and handler exceptions without crashing."""
    log_file = tmp_path / "eventbus_test.log"
    setup_logging(log_file=log_file, level=logging.DEBUG)

    bus = EventBus()

    def broken_handler(event: DeviceConnectedEvent) -> None:
        raise ValueError("Simulated subscriber crash")

    bus.subscribe(DeviceConnectedEvent, broken_handler)

    # Should not raise exception out of publish
    device = Device(serial="test_serial_123")
    bus.publish(DeviceConnectedEvent(device=device))

    shutdown_logging()

    content = log_file.read_text(encoding="utf-8")
    assert "EventBus publishing: DeviceConnectedEvent" in content
    assert "Unhandled exception in EventBus handler" in content
    assert "Simulated subscriber crash" in content


def test_device_manager_logging_redacts_pairing_code(tmp_path: Path) -> None:
    """DeviceManager wireless pairing must log without leaking pairing code."""
    log_file = tmp_path / "device_manager_test.log"
    setup_logging(log_file=log_file, level=logging.DEBUG)

    client = DummyAdbClient()
    bus = EventBus()
    state = ApplicationState()
    manager = DeviceManager(adb_client=client, event_bus=bus, state=state)

    res = manager.pair_wireless("192.168.1.50", 37000, "888999")
    assert res.success

    shutdown_logging()

    content = log_file.read_text(encoding="utf-8")
    assert "Wireless pairing requested: host=192.168.1.50 port=37000" in content
    assert "Wireless pairing succeeded: target=192.168.1.50:37000" in content
    assert "888999" not in content


def test_logging_level_filtering(tmp_path: Path) -> None:
    """Verify setup_logging filters records lower than the configured level."""
    from a11yadbui.core.enums.settings_enums import LoggingLevel

    log_file = tmp_path / "filter_test.log"
    # Default is INFO
    setup_logging(log_file=log_file, level=LoggingLevel.INFO)

    logger = logging.getLogger("a11yadbui.filter_module")
    logger.debug("Debug message that should be suppressed")
    logger.info("Info message that should appear")
    logger.warning("Warning message that should appear")
    logger.error("Error message that should appear")

    shutdown_logging()

    content = log_file.read_text(encoding="utf-8")
    assert "Debug message that should be suppressed" not in content
    assert "Info message that should appear" in content
    assert "Warning message that should appear" in content
    assert "Error message that should appear" in content


def test_set_logging_level_runtime_switch(tmp_path: Path) -> None:
    """Verify set_logging_level dynamically switches active level and logs audit entries."""
    from a11yadbui.core.enums.settings_enums import LoggingLevel
    from a11yadbui.infrastructure.logging import set_logging_level

    log_file = tmp_path / "dynamic_test.log"
    setup_logging(log_file=log_file, level=LoggingLevel.INFO)

    logger = logging.getLogger("a11yadbui.dynamic_module")
    logger.debug("Initial debug message (ignored)")
    logger.info("Initial info message (logged)")

    # Switch to DEBUG at runtime
    set_logging_level(LoggingLevel.DEBUG)
    logger.debug("Dynamic debug message (now logged)")

    # Switch to WARNING at runtime
    set_logging_level("warning")
    logger.info("Dynamic info message (now suppressed)")
    logger.warning("Dynamic warning message (logged)")

    shutdown_logging()

    content = log_file.read_text(encoding="utf-8")
    assert "Initial debug message (ignored)" not in content
    assert "Initial info message (logged)" in content
    assert "Logging level changed from INFO to DEBUG" in content
    assert "Dynamic debug message (now logged)" in content
    assert "Logging level changed from DEBUG to WARNING" in content
    assert "Dynamic info message (now suppressed)" not in content
    assert "Dynamic warning message (logged)" in content


def test_setup_logging_idempotent_no_duplicate_handlers(tmp_path: Path) -> None:
    """setup_logging called multiple times should not add duplicate handlers or log lines."""
    log_file = tmp_path / "idempotent_test.log"

    setup_logging(log_file=log_file, level=logging.INFO)
    setup_logging(log_file=log_file, level=logging.INFO)
    setup_logging(log_file=log_file, level=logging.INFO)

    logger = logging.getLogger("a11yadbui.idempotent_module")
    logger.info("Unique test line 12345")

    shutdown_logging()

    content = log_file.read_text(encoding="utf-8")
    assert content.count("Unique test line 12345") == 1


def test_transport_debug_log_redacts_pairing_code(caplog: pytest.LogCaptureFixture) -> None:
    """The ADB transport must not log Wi-Fi pairing codes in clear text."""
    from a11yadbui.core.commands.adb_command import AdbCommand
    from a11yadbui.core.interfaces.adb import ProcessResult
    from a11yadbui.infrastructure.adb.subprocess_transport import SubprocessAdbTransport

    class _Runner:
        def run(self, **_kwargs: object) -> ProcessResult:
            return ProcessResult(exit_code=0, stdout="", stderr="")

    class _Resolver:
        def resolve_adb_path(self) -> Path:
            return Path("adb")

    transport = SubprocessAdbTransport(_Runner(), _Resolver())  # type: ignore[arg-type]
    with caplog.at_level(logging.DEBUG, logger="a11yadbui"):
        transport.execute(AdbCommand(command="pair", arguments=["192.168.1.5:37000", "482913"]))

    assert "482913" not in caplog.text
    assert "[REDACTED_PAIRING_CODE]" in caplog.text


def test_sanitize_log_message_handles_list_representation() -> None:
    """Pairing codes inside list reprs of argument vectors are redacted."""
    raw = "args=['adb', 'pair', '192.168.1.5:37000', '482913']"
    assert "482913" not in sanitize_log_message(raw)


def test_sensitive_data_filter_redacts_formatted_records() -> None:
    """The handler filter redacts secrets that arrive via %-style arguments."""
    from a11yadbui.infrastructure.logging.logger_config import SensitiveDataFilter

    record = logging.LogRecord(
        "a11yadbui.test",
        logging.DEBUG,
        __file__,
        1,
        "Executing: %s",
        ("pair 10.0.0.2:37000 123456",),
        None,
    )
    assert SensitiveDataFilter().filter(record) is True
    assert "123456" not in record.getMessage()

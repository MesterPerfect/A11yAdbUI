"""Unit and integration tests for ADB process lifecycle and graceful application shutdown."""

import sys
import threading
import time
from pathlib import Path, PureWindowsPath
from unittest.mock import MagicMock, patch

from PySide6.QtGui import QCloseEvent

from a11yadbui.application.managers.command_manager import CommandManager
from a11yadbui.application.managers.logcat_manager import LogcatManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.bootstrap import create_app
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.enums.operation_status import OperationStatus
from a11yadbui.core.events.event import DeviceDisconnectedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.processes.subprocess_runner import SubprocessProcessRunner
from a11yadbui.presentation.windows.main_window import MainWindow
from tests.mocks.fake_adb import FakeAdbClient, FakeAdbResolver, FakeProcessRunner


def test_idle_shutdown_releases_resources() -> None:
    """Verify shutting down an idle application context cleanly stops all components."""
    fake_runner = FakeProcessRunner()
    fake_client = FakeAdbClient()
    context = create_app(
        adb_client=fake_client,
        process_runner=fake_runner,
        adb_resolver=FakeAdbResolver(),
    )

    context.device_monitor.start()
    assert context.device_monitor.is_running is True

    context.shutdown()

    assert context._is_shutdown is True
    assert context.device_monitor.is_running is False
    # Runner close should have been called
    assert any("close" in call for call in fake_runner.recorded_calls)


def test_repeated_shutdown_is_idempotent() -> None:
    """Verify calling shutdown multiple times does not raise or duplicate teardown."""
    fake_runner = FakeProcessRunner()
    fake_client = FakeAdbClient()
    context = create_app(
        adb_client=fake_client,
        process_runner=fake_runner,
        adb_resolver=FakeAdbResolver(),
    )

    context.shutdown()
    first_call_count = len(fake_runner.recorded_calls)

    # Second shutdown call should be a no-op
    context.shutdown()
    assert len(fake_runner.recorded_calls) == first_call_count


def test_subprocess_runner_process_tracking_and_terminate_all() -> None:
    """Verify SubprocessProcessRunner tracks active subprocesses and terminates them all."""
    runner = SubprocessProcessRunner()
    assert runner.active_process_count == 0

    # Start a long-running streaming command in a background thread
    lines_yielded: list[str] = []

    def _stream_consumer() -> None:
        cmd = [
            "-c",
            "import time, sys; "
            "[print(f'line {i}', flush=True) or time.sleep(0.1) for i in range(100)]",
        ]
        for line in runner.stream(sys.executable, cmd):
            lines_yielded.append(line)

    thread = threading.Thread(target=_stream_consumer, daemon=True)
    thread.start()

    # Wait for process to spawn and be registered
    for _ in range(50):
        if runner.active_process_count > 0 and len(lines_yielded) > 0:
            break
        time.sleep(0.05)

    assert runner.active_process_count == 1
    assert len(lines_yielded) > 0

    # Terminate all running processes
    runner.terminate_all(timeout=1.0)
    thread.join(timeout=2.0)

    assert runner.active_process_count == 0
    assert not thread.is_alive()


def test_operation_manager_shutdown_cancels_and_joins_workers() -> None:
    """Verify OperationManager.shutdown cancels active operations and joins running workers."""
    event_bus = EventBus()
    state = ApplicationState()
    manager = OperationManager(event_bus=event_bus, state=state)

    op = manager.create_operation(type="long_task", cancellable=True)

    def _task(context: OperationTaskContext) -> None:
        while not context.is_cancelled:
            time.sleep(0.05)

    worker = OperationWorker(operation=op, task=_task, operation_manager=manager)
    worker.run_async()

    assert worker.is_alive is True
    assert manager.has_active_operation() is True

    # Shutdown operation manager
    manager.shutdown(timeout=2.0)

    assert worker.is_alive is False
    assert op.status == OperationStatus.CANCELLED
    assert manager.has_active_operation() is False


def test_logcat_manager_shutdown_terminates_stream() -> None:
    """Verify LogcatManager.shutdown terminates the active logcat stream and joins worker."""
    event_bus = EventBus()
    state = ApplicationState()
    device = Device(serial="test-device", state=DeviceState.CONNECTED)
    state.devices = [device]
    state.current_device = device

    op_mgr = OperationManager(event_bus=event_bus, state=state)

    # Fake stream that streams lines continuously until cancelled
    def _infinite_stream(*args: object, **kwargs: object) -> object:
        token = kwargs.get("cancellation_token")
        i = 0
        while token is None or not getattr(token, "is_cancelled", False):
            yield f"05-10 12:00:00.{i:03d} 1000 1000 I TestTag: Log message {i}\n"
            i += 1
            time.sleep(0.05)

    fake_client = FakeAdbClient(devices=[device])
    fake_client.stream_command = _infinite_stream  # type: ignore[assignment]

    logcat_mgr = LogcatManager(
        adb_client=fake_client,
        operation_manager=op_mgr,
        event_bus=event_bus,
        state=state,
    )

    res = logcat_mgr.start_logcat("test-device")
    assert res.success is True
    assert logcat_mgr.is_streaming is True

    # Allow some lines to be read
    time.sleep(0.2)
    assert len(logcat_mgr.buffer) > 0

    # Shutdown logcat manager
    logcat_mgr.shutdown(timeout=2.0)

    assert logcat_mgr.is_streaming is False
    assert logcat_mgr.current_serial is None


def test_device_disconnected_terminates_logcat_stream() -> None:
    """Verify device disconnection event stops active logcat streaming."""
    event_bus = EventBus()
    state = ApplicationState()
    device = Device(serial="disconnect-dev", state=DeviceState.CONNECTED)
    state.devices = [device]
    state.current_device = device

    op_mgr = OperationManager(event_bus=event_bus, state=state)

    def _stream(*args: object, **kwargs: object) -> object:
        token = kwargs.get("cancellation_token")
        while token is None or not getattr(token, "is_cancelled", False):
            yield "05-10 12:00:00.001 100 100 I Tag: Message\n"
            time.sleep(0.05)

    fake_client = FakeAdbClient(devices=[device])
    fake_client.stream_command = _stream  # type: ignore[assignment]

    logcat_mgr = LogcatManager(
        adb_client=fake_client,
        operation_manager=op_mgr,
        event_bus=event_bus,
        state=state,
    )

    logcat_mgr.start_logcat("disconnect-dev")
    assert logcat_mgr.is_streaming is True

    # Publish device disconnect event
    event_bus.publish(DeviceDisconnectedEvent(serial="disconnect-dev"))

    # Verify stream stopped
    assert logcat_mgr.is_streaming is False


def test_main_window_close_event_invokes_shutdown_callback() -> None:
    """Verify closing MainWindow triggers the registered shutdown callback."""
    shutdown_called = False

    def _on_shutdown() -> None:
        nonlocal shutdown_called
        shutdown_called = True

    window = MainWindow(shutdown_callback=_on_shutdown)
    event = QCloseEvent()

    window.closeEvent(event)

    assert shutdown_called is True
    assert event.isAccepted() is True


def test_windows_process_tree_termination_fallback() -> None:
    """Verify _terminate_process uses taskkill with exact PID when process does not exit."""
    mock_proc = MagicMock()
    mock_proc.pid = 99999
    # Simulate process that hasn't exited (poll returns None)
    mock_proc.poll.side_effect = [None, None, None]
    mock_proc.wait.side_effect = [Exception("timeout"), None]

    with patch("sys.platform", "win32"), patch("subprocess.run") as mock_subproc_run:
        SubprocessProcessRunner._terminate_process(mock_proc, timeout=1.0)

        # Verify taskkill was invoked with exact PID
        mock_subproc_run.assert_called_once()
        cmd_called = mock_subproc_run.call_args[0][0]
        # Windows path rules apply even when this test runs on Linux or macOS.
        assert PureWindowsPath(cmd_called[0]).name.lower() == "taskkill.exe"
        assert PureWindowsPath(cmd_called[0]).is_absolute()
        assert cmd_called[1:] == ["/F", "/T", "/PID", "99999"]


def test_shell_command_operation_shutdown_cancels_and_terminates() -> None:
    """Verify application shutdown during active command execution cancels and terminates worker."""
    event_bus = EventBus()
    state = ApplicationState()
    device = Device(serial="shell-device", state=DeviceState.CONNECTED)
    state.devices = [device]
    state.current_device = device

    op_mgr = OperationManager(event_bus=event_bus, state=state)

    def _slow_exec(command: object, **kwargs: object) -> object:
        token = kwargs.get("cancellation_token")
        for _ in range(100):
            if token is not None and getattr(token, "is_cancelled", False):
                break
            time.sleep(0.05)
        return MagicMock(exit_code=0, stdout="done", stderr="")

    fake_client = FakeAdbClient(devices=[device])
    fake_client.execute_command = _slow_exec  # type: ignore[assignment]

    cmd_mgr = CommandManager(
        adb_client=fake_client,
        operation_manager=op_mgr,
        event_bus=event_bus,
        state=state,
    )

    op = op_mgr.create_operation(type="shell_cmd", cancellable=True)

    def _task(context: OperationTaskContext) -> object:
        return cmd_mgr.execute_shell_command(
            command_line="long_running_script.sh",
            serial="shell-device",
            cancellation_token=context.cancellation_token,
        )

    worker = OperationWorker(operation=op, task=_task, operation_manager=op_mgr)
    worker.run_async()

    assert worker.is_alive is True
    assert op_mgr.has_active_operation() is True

    # Trigger shutdown
    op_mgr.shutdown(timeout=2.0)

    assert worker.is_alive is False
    assert op.status == OperationStatus.CANCELLED
    assert op_mgr.has_active_operation() is False


def test_shutdown_safe_when_no_process_running() -> None:
    """Verify shutdown does not fail when no processes or operations are active."""
    runner = SubprocessProcessRunner()
    assert runner.active_process_count == 0
    # Must be completely safe and non-blocking
    runner.terminate_all(timeout=0.5)
    runner.close()
    assert runner.active_process_count == 0


def test_process_already_exited_handled_correctly() -> None:
    """Verify runner handles a process that terminates on its own before shutdown."""
    runner = SubprocessProcessRunner()
    # Run a short process that completes immediately
    res = runner.run(sys.executable, ["-c", "print('quick')"])
    assert res.exit_code == 0
    assert runner.active_process_count == 0

    # Mock an exited process still in active set to test _terminate_process on dead process
    mock_proc = MagicMock()
    mock_proc.poll.return_value = 0
    runner._active_processes.add(mock_proc)

    runner.terminate_all(timeout=0.5)
    # mock_proc.kill should not have been called because it was already dead
    mock_proc.kill.assert_not_called()
    assert runner.active_process_count == 0


def test_unrelated_process_not_terminated_by_runner() -> None:
    """Verify A11yAdbUI SubprocessProcessRunner does NOT terminate untracked external processes."""
    runner = SubprocessProcessRunner()

    external_mock = MagicMock()
    external_mock.pid = 88888
    external_mock.poll.return_value = None

    # Track only an internal process
    internal_mock = MagicMock()
    internal_mock.pid = 77777
    internal_mock.poll.return_value = None
    runner._active_processes.add(internal_mock)

    assert runner.is_tracked(77777) is True
    assert runner.is_tracked(88888) is False

    with patch("subprocess.run") as mock_subproc_run:
        runner.terminate_all(timeout=0.5)

        # Ensure taskkill or kill was NEVER called for external PID 88888
        for call_args in mock_subproc_run.call_args_list:
            cmd = call_args[0][0]
            assert "88888" not in cmd

    external_mock.kill.assert_not_called()
    assert runner.active_process_count == 0


def test_tracked_pids_and_selective_termination() -> None:
    """Verify get_active_pids and terminate_process_by_pid selectively manage owned processes."""
    runner = SubprocessProcessRunner()

    proc1 = MagicMock()
    proc1.pid = 1001
    proc1.poll.return_value = None

    proc2 = MagicMock()
    proc2.pid = 1002
    proc2.poll.return_value = None

    runner._active_processes.add(proc1)
    runner._active_processes.add(proc2)

    assert sorted(runner.get_active_pids()) == [1001, 1002]

    # Terminate only proc1
    assert runner.terminate_process_by_pid(1001, timeout=0.5) is True
    assert runner.is_tracked(1001) is False
    assert runner.is_tracked(1002) is True
    assert runner.get_active_pids() == [1002]

    # Attempting to terminate an untracked PID returns False
    assert runner.terminate_process_by_pid(9999, timeout=0.5) is False

    runner.terminate_all()
    assert runner.active_process_count == 0


def test_timeout_handling_without_hang() -> None:
    """Verify _terminate_process completes within the given timeout even if process hangs."""
    hanging_proc = MagicMock()
    hanging_proc.pid = 54321
    hanging_proc.poll.return_value = None
    hanging_proc.wait.side_effect = Exception("Simulated hang")

    start_time = time.time()
    with patch("sys.platform", "linux"):
        SubprocessProcessRunner._terminate_process(hanging_proc, timeout=0.2)
    elapsed = time.time() - start_time

    # Must return without hanging
    assert elapsed < 1.0


def test_standard_adb_client_kill_server_executes_command() -> None:
    """StandardAdbClient.kill_server sends 'kill-server' through transport with timeout."""
    from a11yadbui.core.interfaces.adb import AdbResult
    from a11yadbui.infrastructure.adb.adb_client import StandardAdbClient
    from tests.mocks.fake_adb import FakeAdbTransport

    transport = FakeAdbTransport(default_result=AdbResult(exit_code=0, stdout="", stderr=""))
    client = StandardAdbClient(transport)
    assert client.kill_server(timeout=1.5) is True
    assert len(transport.executed_commands) == 1
    assert transport.executed_commands[0][0].command == "kill-server"

    failing_transport = FakeAdbTransport(
        default_result=AdbResult(exit_code=1, stdout="", stderr="cannot connect")
    )
    failing_client = StandardAdbClient(failing_transport)
    assert failing_client.kill_server() is False


def test_adb_server_tcp_probe_and_port_resolution(monkeypatch: object) -> None:
    """is_adb_server_running detects a listening loopback socket and respects port env."""
    import socket

    import pytest

    from a11yadbui.infrastructure.adb.adb_client import (
        is_adb_server_running,
        resolve_adb_server_port,
    )

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.delenv("ANDROID_ADB_SERVER_PORT", raising=False)
    assert resolve_adb_server_port() == 5037

    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", "5042")
    assert resolve_adb_server_port() == 5042

    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", "invalid")
    assert resolve_adb_server_port() == 5037

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        assert is_adb_server_running(port=port) is True

    assert is_adb_server_running(port=port) is False


def test_shutdown_auto_kills_adb_server_only_when_started_by_app(tmp_path: Path) -> None:
    """AUTO stops ADB server only if it wasn't running at startup and is running at exit."""
    from a11yadbui.core.enums.settings_enums import AdbShutdownMode
    from a11yadbui.core.models.settings import AppSettings
    from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository

    # 1. Server did NOT exist on startup, exists on shutdown -> kill_server before close()
    repo = JsonSettingsRepository(file_path=tmp_path / "settings1.json")
    repo.save(AppSettings(adb_shutdown_mode=AdbShutdownMode.AUTO))

    events: list[str] = []

    class TrackingFakeClient(FakeAdbClient):
        def kill_server(self) -> bool:
            events.append("kill_server")
            return super().kill_server()

        def close(self) -> None:
            events.append("client_close")

    class TrackingFakeRunner(FakeProcessRunner):
        def close(self) -> None:
            events.append("runner_close")
            super().close()

    probe_states = iter([False, True])
    ctx = create_app(
        adb_client=TrackingFakeClient(),
        process_runner=TrackingFakeRunner(),
        adb_resolver=FakeAdbResolver(),
        settings_repository=repo,
        adb_server_probe=lambda: next(probe_states),
    )
    ctx.shutdown()
    assert events == ["kill_server", "client_close", "runner_close"]

    # 2. Server ALREADY existed on startup -> AUTO leaves it running
    repo2 = JsonSettingsRepository(file_path=tmp_path / "settings2.json")
    repo2.save(AppSettings(adb_shutdown_mode=AdbShutdownMode.AUTO))
    client2 = FakeAdbClient()
    ctx2 = create_app(
        adb_client=client2,
        process_runner=FakeProcessRunner(),
        adb_resolver=FakeAdbResolver(),
        settings_repository=repo2,
        adb_server_probe=lambda: True,
    )
    ctx2.shutdown()
    assert client2.kill_server_calls == 0

    # 3. Server never started (not running at shutdown) -> skips kill_server
    repo3 = JsonSettingsRepository(file_path=tmp_path / "settings3.json")
    repo3.save(AppSettings(adb_shutdown_mode=AdbShutdownMode.AUTO))
    client3 = FakeAdbClient()
    ctx3 = create_app(
        adb_client=client3,
        process_runner=FakeProcessRunner(),
        adb_resolver=FakeAdbResolver(),
        settings_repository=repo3,
        adb_server_probe=lambda: False,
    )
    ctx3.shutdown()
    assert client3.kill_server_calls == 0


def test_shutdown_always_and_never_adb_server_modes(tmp_path: Path) -> None:
    """ALWAYS kills even pre-existing ADB server; NEVER skips kill_server."""
    from a11yadbui.core.enums.settings_enums import AdbShutdownMode
    from a11yadbui.core.models.settings import AppSettings
    from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository

    # ALWAYS stops pre-existing server
    repo_always = JsonSettingsRepository(file_path=tmp_path / "always.json")
    repo_always.save(AppSettings(adb_shutdown_mode=AdbShutdownMode.ALWAYS))
    client_always = FakeAdbClient()
    ctx_always = create_app(
        adb_client=client_always,
        process_runner=FakeProcessRunner(),
        adb_resolver=FakeAdbResolver(),
        settings_repository=repo_always,
        adb_server_probe=lambda: True,
    )
    ctx_always.shutdown()
    assert client_always.kill_server_calls == 1

    # NEVER leaves server running even if app started it
    repo_never = JsonSettingsRepository(file_path=tmp_path / "never.json")
    repo_never.save(AppSettings(adb_shutdown_mode=AdbShutdownMode.NEVER))
    client_never = FakeAdbClient()
    probe_states = iter([False, True])
    ctx_never = create_app(
        adb_client=client_never,
        process_runner=FakeProcessRunner(),
        adb_resolver=FakeAdbResolver(),
        settings_repository=repo_never,
        adb_server_probe=lambda: next(probe_states),
    )
    ctx_never.shutdown()
    assert client_never.kill_server_calls == 0

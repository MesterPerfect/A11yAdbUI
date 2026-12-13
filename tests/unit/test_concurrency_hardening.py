"""Tests for thread-safety and resource-bounding fixes in core/application services."""

import sys
import threading
from pathlib import PureWindowsPath

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import (
    MAX_FINISHED_OPERATIONS,
    OperationManager,
)
from a11yadbui.core.events.event import DeviceListChangedEvent, Event
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.processes.subprocess_runner import SubprocessProcessRunner
from tests.mocks.fake_adb import FakeAdbClient


def test_operation_manager_prunes_finished_operations() -> None:
    manager = OperationManager(EventBus(), ApplicationState())
    first_id = ""
    for i in range(MAX_FINISHED_OPERATIONS + 25):
        op = manager.create_operation(type=f"op{i}", cancellable=True)
        first_id = first_id or op.id
        manager.start_operation(op)
        manager.complete_operation(op.id, result=b"x" * 1024)

    assert manager.tracked_operation_count == MAX_FINISHED_OPERATIONS
    assert manager.get_operation(first_id) is None
    # Tokens of finished operations are released immediately.
    assert manager.get_cancellation_token(op.id) is None


def test_operation_manager_keeps_recent_finished_operation_lookup() -> None:
    manager = OperationManager(EventBus(), ApplicationState())
    op = manager.create_operation(type="t")
    manager.start_operation(op)
    manager.fail_operation(op.id, error="boom")
    assert manager.get_operation(op.id) is op


def test_cancellation_token_remove_callback() -> None:
    token = CancellationToken()
    calls: list[int] = []

    def cb() -> None:
        calls.append(1)

    token.add_callback(cb)
    token.remove_callback(cb)
    token.remove_callback(cb)  # removing twice is harmless
    token.cancel()
    assert calls == []


def test_process_runner_releases_cancellation_callbacks() -> None:
    runner = SubprocessProcessRunner()
    token = CancellationToken()
    for _ in range(3):
        result = runner.run(sys.executable, ["-c", "print('ok')"], cancellation_token=token)
        assert result.exit_code == 0
    assert token._callbacks == []


def test_stream_does_not_stall_when_child_writes_lots_of_stderr() -> None:
    runner = SubprocessProcessRunner()
    script = (
        "import sys\n"
        "sys.stderr.write('e' * 200000)\n"
        "sys.stderr.flush()\n"
        "print('line1')\n"
        "print('line2')\n"
    )
    lines: list[str] = []
    worker = threading.Thread(
        target=lambda: lines.extend(runner.stream(sys.executable, ["-c", script]))
    )
    worker.start()
    worker.join(timeout=20)
    assert not worker.is_alive(), "stream() deadlocked on a full stderr pipe"
    assert [line.strip() for line in lines] == ["line1", "line2"]


def test_event_bus_allows_unsubscribe_during_publish() -> None:
    bus = EventBus()
    received: list[str] = []

    def first(_event: Event) -> None:
        received.append("first")
        bus.unsubscribe(Event, second)

    def second(_event: Event) -> None:
        received.append("second")

    bus.subscribe(Event, first)
    bus.subscribe(Event, second)
    bus.publish(DeviceListChangedEvent(devices=[]))
    bus.publish(DeviceListChangedEvent(devices=[]))
    assert received == ["first", "second", "first"]


def test_concurrent_device_refreshes_publish_consistent_events() -> None:
    state = ApplicationState()
    bus = EventBus()
    connected: list[str] = []
    from a11yadbui.core.events.event import DeviceConnectedEvent

    bus.subscribe(DeviceConnectedEvent, lambda e: connected.append(e.device.serial))
    manager = DeviceManager(FakeAdbClient(), bus, state)

    threads = [threading.Thread(target=manager.refresh_devices) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Without serialization several threads could each see the device as "new".
    assert connected == ["emulator-5554"]


def test_taskkill_path_is_absolute() -> None:
    from a11yadbui.infrastructure.processes.subprocess_runner import _taskkill_path

    # taskkill is a Windows path, so check it with Windows path rules on every OS.
    assert PureWindowsPath(_taskkill_path()).is_absolute()

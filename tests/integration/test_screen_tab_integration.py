"""Headless Qt integration tests for ScreenTab."""

import threading
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.screen_manager import PNG_HEADER, ScreenManager
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.enums.recording_state import RecordingState
from a11yadbui.core.events.event import CurrentDeviceChangedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbResult
from a11yadbui.core.models.device import Device
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.presentation.tabs.screen_tab import ScreenTab
from tests.mocks.fake_adb import FakeAdbClient


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_screen_tab_initial_no_device_state() -> None:
    _get_qapp()
    state = ApplicationState()
    event_bus = EventBus()
    adb = FakeAdbClient()
    op_manager = OperationManager(event_bus=event_bus, state=state)
    screen_manager = ScreenManager(
        adb_client=adb,
        operation_manager=op_manager,
        event_bus=event_bus,
        state=state,
    )
    tab = ScreenTab(
        screen_manager=screen_manager,
        device_manager=None,
        operation_manager=op_manager,
        event_bus=event_bus,
    )

    assert not tab.btn_take_screenshot.isEnabled()
    assert not tab.btn_save_screenshot.isEnabled()
    assert not tab.btn_start_recording.isEnabled()
    assert not tab.btn_stop_recording.isEnabled()
    assert "No device connected" in tab.device_info_label.text()
    assert tab.accessibleName() == "Screen Tab"


def test_screen_tab_device_connected_enables_controls() -> None:
    _get_qapp()
    state = ApplicationState()
    event_bus = EventBus()
    adb = FakeAdbClient()
    op_manager = OperationManager(event_bus=event_bus, state=state)
    dev_manager = DeviceManager(adb_client=adb, event_bus=event_bus, state=state)
    screen_manager = ScreenManager(
        adb_client=adb,
        operation_manager=op_manager,
        event_bus=event_bus,
        state=state,
    )

    tab = ScreenTab(
        screen_manager=screen_manager,
        device_manager=dev_manager,
        operation_manager=op_manager,
        event_bus=event_bus,
    )

    device = Device(serial="test-phone-1", state=DeviceState.CONNECTED, model="Pixel 7")
    state.devices = [device]
    event_bus.publish(CurrentDeviceChangedEvent(device=device))
    _get_qapp().processEvents()

    assert tab.btn_take_screenshot.isEnabled()
    assert tab.btn_start_recording.isEnabled()
    assert not tab.btn_stop_recording.isEnabled()
    assert not tab.btn_save_screenshot.isEnabled()
    assert "test-phone-1" in tab.device_info_label.text()


def test_screen_tab_take_and_save_screenshot(tmp_path: Path) -> None:
    _get_qapp()
    fake_png = PNG_HEADER + b"test_screenshot_data_bytes"

    responses = {
        "exec-out screencap -p": AdbResult(
            exit_code=0, stdout="", stderr="", stdout_bytes=fake_png
        ),
    }

    state = ApplicationState()
    event_bus = EventBus()
    device = Device(serial="test-phone-1", state=DeviceState.CONNECTED, model="Pixel 7")
    state.devices = [device]
    state.current_device = device

    adb = FakeAdbClient(devices=[device], responses=responses)
    op_manager = OperationManager(event_bus=event_bus, state=state)
    screen_manager = ScreenManager(
        adb_client=adb,
        operation_manager=op_manager,
        event_bus=event_bus,
        state=state,
    )

    tab = ScreenTab(
        screen_manager=screen_manager,
        device_manager=None,
        operation_manager=op_manager,
        event_bus=event_bus,
    )
    tab._set_current_device(device)
    _get_qapp().processEvents()

    assert tab.btn_take_screenshot.isEnabled()

    # Trigger take screenshot
    tab.on_take_screenshot_clicked()

    # Wait for operation worker thread
    import time

    start_time = time.time()
    while (
        op_manager.has_active_operation() or bool(tab._active_op_ids)
    ) and time.time() - start_time < 3.0:
        _get_qapp().processEvents()
        time.sleep(0.05)

    _get_qapp().processEvents()

    assert tab.btn_save_screenshot.isEnabled()
    assert "Screenshot captured" in tab.screenshot_info_label.text()
    assert tab._last_screenshot is not None
    assert tab._last_screenshot.data == fake_png

    # Test saving screenshot
    save_dest = tmp_path / "saved_screen.png"
    with patch(
        "PySide6.QtWidgets.QFileDialog.getSaveFileName",
        return_value=(str(save_dest), "PNG Images (*.png)"),
    ):
        tab.on_save_screenshot_clicked()

    _get_qapp().processEvents()
    assert save_dest.exists()
    assert save_dest.read_bytes() == fake_png
    assert "saved successfully" in tab.status_label.text().lower()


def test_screen_tab_recording_lifecycle_and_timer(tmp_path: Path) -> None:
    _get_qapp()
    save_dest = tmp_path / "video_record.mp4"
    # A real screenrecord runs until it is stopped. Without this the fake returned
    # at once and, on fast machines, the worker moved on to transferring before the
    # test could observe the recording state.
    stop_requested = threading.Event()

    def fake_execute(
        command: object,
        target_device: str | None = None,
        timeout: float | None = None,
        cancellation_token: object = None,
        binary: bool = False,
    ) -> AdbResult:
        cmd_str = f"{getattr(command, 'command', '')} {' '.join(getattr(command, 'arguments', []))}"
        if "pkill" in cmd_str or "kill" in cmd_str.split():
            stop_requested.set()
        if "screenrecord" in cmd_str and "pkill" not in cmd_str:
            stop_requested.wait(timeout=5.0)
            return AdbResult(exit_code=0, stdout="", stderr="")
        if "pull" in cmd_str:
            save_dest.write_bytes(b"dummy_video_payload")
            return AdbResult(exit_code=0, stdout="pulled", stderr="")
        if "rm -f" in cmd_str:
            return AdbResult(exit_code=0, stdout="", stderr="")
        if "pkill" in cmd_str:
            return AdbResult(exit_code=0, stdout="", stderr="")
        return AdbResult(exit_code=0, stdout="", stderr="")

    state = ApplicationState()
    event_bus = EventBus()
    device = Device(serial="test-phone-1", state=DeviceState.CONNECTED, model="Pixel 7")
    state.devices = [device]
    state.current_device = device

    adb = FakeAdbClient(devices=[device])
    adb.execute_command = fake_execute  # type: ignore

    op_manager = OperationManager(event_bus=event_bus, state=state)
    screen_manager = ScreenManager(
        adb_client=adb,
        operation_manager=op_manager,
        event_bus=event_bus,
        state=state,
    )

    tab = ScreenTab(
        screen_manager=screen_manager,
        device_manager=None,
        operation_manager=op_manager,
        event_bus=event_bus,
    )
    tab._set_current_device(device)
    _get_qapp().processEvents()

    # Click start recording
    with patch(
        "PySide6.QtWidgets.QFileDialog.getSaveFileName",
        return_value=(str(save_dest), "MP4 Video (*.mp4)"),
    ):
        tab.on_start_recording_clicked()

    _get_qapp().processEvents()

    # Controls during recording
    assert tab._recording_state == RecordingState.RECORDING
    assert tab.btn_stop_recording.isEnabled()
    assert not tab.btn_start_recording.isEnabled()
    assert not tab.btn_take_screenshot.isEnabled()

    # Test timer increment
    tab._on_timer_tick()
    assert tab.timer_label.text() == "Elapsed Time: 00:01"

    # Click stop recording
    tab.on_stop_recording_clicked()
    _get_qapp().processEvents()

    # Wait for completion
    import time

    start_time = time.time()
    while op_manager.has_active_operation() and time.time() - start_time < 3.0:
        _get_qapp().processEvents()
        time.sleep(0.05)

    _get_qapp().processEvents()

    assert tab._recording_state == RecordingState.COMPLETED
    assert not tab.btn_stop_recording.isEnabled()
    assert tab.btn_start_recording.isEnabled()
    assert tab.btn_take_screenshot.isEnabled()


def test_screen_tab_device_disconnect_during_recording() -> None:
    _get_qapp()
    state = ApplicationState()
    event_bus = EventBus()
    device = Device(serial="test-phone-1", state=DeviceState.CONNECTED, model="Pixel 7")
    state.devices = [device]
    state.current_device = device

    adb = FakeAdbClient(devices=[device])
    op_manager = OperationManager(event_bus=event_bus, state=state)
    screen_manager = ScreenManager(
        adb_client=adb,
        operation_manager=op_manager,
        event_bus=event_bus,
        state=state,
    )

    tab = ScreenTab(
        screen_manager=screen_manager,
        device_manager=None,
        operation_manager=op_manager,
        event_bus=event_bus,
    )
    tab._set_current_device(device)
    _get_qapp().processEvents()

    # Set state as recording
    tab._set_recording_state(RecordingState.RECORDING)
    tab._timer.start()

    # Device disconnects
    event_bus.publish(CurrentDeviceChangedEvent(device=None))
    _get_qapp().processEvents()

    assert not tab._timer.isActive()
    assert tab._recording_state == RecordingState.FAILED
    assert not tab.btn_stop_recording.isEnabled()
    assert not tab.btn_start_recording.isEnabled()
    assert not tab.btn_take_screenshot.isEnabled()
    assert "aborted" in tab.status_label.text().lower()


def test_screen_tab_uses_settings_effective_save_directories(tmp_path: Path) -> None:
    """Verify ScreenTab uses effective screenshot and recording directories."""
    from a11yadbui.application.managers.settings_manager import SettingsManager
    from a11yadbui.core.models.screen_models import ScreenshotResult
    from a11yadbui.core.models.settings import AppSettings
    from a11yadbui.infrastructure.settings.json_settings_repository import JsonSettingsRepository
    from tests.mocks.fake_adb import FakeAdbResolver, FakeProcessRunner

    _get_qapp()
    custom_sc_dir = tmp_path / "CustomScreenshots"
    custom_sc_dir.mkdir()
    custom_rec_dir = tmp_path / "CustomRecordings"
    custom_rec_dir.mkdir()

    repo = JsonSettingsRepository(file_path=tmp_path / "settings.json")
    repo.save(
        AppSettings(
            screenshot_save_folder=str(custom_sc_dir),
            recording_save_folder=str(custom_rec_dir),
        )
    )
    event_bus = EventBus()
    state = ApplicationState()
    device = Device(serial="test-phone-1", state=DeviceState.CONNECTED, model="Pixel 7")
    state.devices = [device]
    state.current_device = device

    settings_manager = SettingsManager(
        repository=repo,
        adb_resolver=FakeAdbResolver(),
        process_runner=FakeProcessRunner(),
        event_bus=event_bus,
        state=state,
    )
    adb = FakeAdbClient(devices=[device])
    op_manager = OperationManager(event_bus=event_bus, state=state)
    screen_manager = ScreenManager(
        adb_client=adb,
        operation_manager=op_manager,
        event_bus=event_bus,
        state=state,
    )

    tab = ScreenTab(
        screen_manager=screen_manager,
        device_manager=None,
        operation_manager=op_manager,
        settings_manager=settings_manager,
        event_bus=event_bus,
    )
    tab._set_current_device(device)
    tab._last_screenshot = ScreenshotResult(data=b"\x89PNGfake", width=100, height=200)

    # 1. Verify Screenshot file dialog initial path starts in custom_sc_dir
    captured_sc_dir = ""

    def mock_get_save_filename_sc(
        parent: object, caption: str, dir_path: str, filter_str: str
    ) -> tuple[str, str]:
        nonlocal captured_sc_dir
        captured_sc_dir = dir_path
        return "", ""

    with patch(
        "PySide6.QtWidgets.QFileDialog.getSaveFileName",
        side_effect=mock_get_save_filename_sc,
    ):
        tab.on_save_screenshot_clicked()

    assert str(custom_sc_dir) in captured_sc_dir

    # 2. Verify Recording file dialog initial path starts in custom_rec_dir
    captured_rec_dir = ""

    def mock_get_save_filename_rec(
        parent: object, caption: str, dir_path: str, filter_str: str
    ) -> tuple[str, str]:
        nonlocal captured_rec_dir
        captured_rec_dir = dir_path
        return "", ""

    with patch(
        "PySide6.QtWidgets.QFileDialog.getSaveFileName",
        side_effect=mock_get_save_filename_rec,
    ):
        tab.on_start_recording_clicked()

    assert str(custom_rec_dir) in captured_rec_dir

"""Screen tab providing screenshot capture and screen recording controls."""

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.screen_manager import PHASE_TRANSFERRING, ScreenManager
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.enums.recording_state import RecordingState
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    OperationCompletedEvent,
    OperationFailedEvent,
    OperationProgressEvent,
    OperationStartedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.screen_models import ScreenshotResult
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import (
    FocusKeeper,
    announce,
    apply_accessible_descriptions,
)
from a11yadbui.presentation.helpers.background import OP_STOP_SCREEN_RECORDING, run_in_background
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions


class ScreenSignalBridge(QObject):
    """Bridges asynchronous EventBus callbacks safely to Qt main thread."""

    device_changed = Signal(object)
    operation_started = Signal(str, str)
    operation_progress = Signal(str, object, str, str)
    operation_completed = Signal(str, object)
    operation_failed = Signal(str, str)


class ScreenTab(QWidget):
    """Accessible tab providing Screenshot and Screen Recording tools."""

    def __init__(
        self,
        screen_manager: ScreenManager | None = None,
        device_manager: DeviceManager | None = None,
        operation_manager: OperationManager | None = None,
        settings_manager: Any | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.screen_manager = screen_manager
        self.device_manager = device_manager
        self.operation_manager = operation_manager
        self.settings_manager = settings_manager
        self.event_bus = event_bus
        self._subscriptions = EventSubscriptions(event_bus)

        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif self.settings_manager is not None and hasattr(self.settings_manager, "get_settings"):
            self._enable_detailed_descriptions = (
                self.settings_manager.get_settings().enable_detailed_accessible_descriptions
            )
        else:
            self._enable_detailed_descriptions = False

        self.setAccessibleName(_("Screen Tab"))

        self._current_device: Device | None = None
        self._last_screenshot: ScreenshotResult | None = None
        self._recording_state: RecordingState = RecordingState.NOT_RECORDING
        self._elapsed_seconds: int = 0
        self._active_op_ids: set[str] = set()
        self._recording_op_id: str | None = None

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_timer_tick)

        self._bridge = ScreenSignalBridge()
        self._bridge.device_changed.connect(self._on_device_changed_slot)
        self._bridge.operation_started.connect(self._on_operation_started_slot)
        self._bridge.operation_progress.connect(self._on_operation_progress_slot)
        self._bridge.operation_completed.connect(self._on_operation_completed_slot)
        self._bridge.operation_failed.connect(self._on_operation_failed_slot)

        self._init_ui()

        if self.event_bus:
            self._subscriptions.subscribe(CurrentDeviceChangedEvent, self._on_device_changed_event)
            self._subscriptions.subscribe(OperationStartedEvent, self._on_op_started_event)
            self._subscriptions.subscribe(OperationProgressEvent, self._on_op_progress_event)
            self._subscriptions.subscribe(OperationCompletedEvent, self._on_op_completed_event)
            self._subscriptions.subscribe(OperationFailedEvent, self._on_op_failed_event)

        if self.device_manager:
            current = self.device_manager.get_current_device()
            self._set_current_device(current)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # 1. Device Info Banner
        self.device_info_label = QLabel(
            _("No device connected. Screen tools require an active Android device."), self
        )
        self.device_info_label.setTextFormat(Qt.TextFormat.PlainText)
        self.device_info_label.setAccessibleName(_("Connected device status"))
        layout.addWidget(self.device_info_label)

        # 2. Screenshot Section
        screenshot_group = QGroupBox(_("Screenshot"), self)
        screenshot_group.setAccessibleName(_("Screenshot Controls"))
        group_layout = QVBoxLayout(screenshot_group)

        btn_row = QHBoxLayout()
        self.btn_take_screenshot = QPushButton(_("&Take Screenshot"), screenshot_group)
        self.btn_take_screenshot.setAccessibleName(_("Take Screenshot"))
        self.btn_take_screenshot.clicked.connect(self.on_take_screenshot_clicked)
        btn_row.addWidget(self.btn_take_screenshot)

        self.btn_save_screenshot = QPushButton(_("Sa&ve Screenshot..."), screenshot_group)
        self.btn_save_screenshot.setAccessibleName(_("Save Screenshot"))
        self.btn_save_screenshot.setEnabled(False)
        self.btn_save_screenshot.clicked.connect(self.on_save_screenshot_clicked)
        btn_row.addWidget(self.btn_save_screenshot)
        btn_row.addStretch()

        group_layout.addLayout(btn_row)

        self.screenshot_info_label = QLabel(_("No screenshot captured yet."), screenshot_group)
        self.screenshot_info_label.setTextFormat(Qt.TextFormat.PlainText)
        self.screenshot_info_label.setAccessibleName(_("Screenshot status"))
        group_layout.addWidget(self.screenshot_info_label)

        layout.addWidget(screenshot_group)

        # 3. Screen Recording Section
        recording_group = QGroupBox(_("Screen Recording"), self)
        recording_group.setAccessibleName(_("Screen Recording Controls"))
        rec_layout = QVBoxLayout(recording_group)

        rec_btn_row = QHBoxLayout()
        self.btn_start_recording = QPushButton(_("Start &Recording..."), recording_group)
        self.btn_start_recording.setAccessibleName(_("Start Screen Recording"))
        self.btn_start_recording.clicked.connect(self.on_start_recording_clicked)
        rec_btn_row.addWidget(self.btn_start_recording)

        self.btn_stop_recording = QPushButton(_("St&op Recording"), recording_group)
        self.btn_stop_recording.setAccessibleName(_("Stop Screen Recording"))
        self.btn_stop_recording.setEnabled(False)
        self.btn_stop_recording.clicked.connect(self.on_stop_recording_clicked)
        rec_btn_row.addWidget(self.btn_stop_recording)
        rec_btn_row.addStretch()

        rec_layout.addLayout(rec_btn_row)

        # Recording State and Timer
        rec_status_row = QHBoxLayout()
        self.recording_state_label = QLabel(
            _("Recording State: {state}").format(state=RecordingState.NOT_RECORDING.label),
            recording_group,
        )
        self.recording_state_label.setAccessibleName(_("Recording State"))
        rec_status_row.addWidget(self.recording_state_label)

        self.timer_label = QLabel(_("Elapsed Time: 00:00"), recording_group)
        self.timer_label.setAccessibleName(_("Recording Elapsed Time"))
        rec_status_row.addWidget(self.timer_label)
        rec_status_row.addStretch()

        rec_layout.addLayout(rec_status_row)
        layout.addWidget(recording_group)

        layout.addStretch()

        # 4. Status Bar
        self.status_label = QLabel(_("Ready."), self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Screen tools status"))
        layout.addWidget(self.status_label)
        self._focus_keeper = FocusKeeper(self.status_label)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)
        self._update_control_states()

    def dispose(self) -> None:
        """Unsubscribe every EventBus handler registered by this view."""
        self._subscriptions.unsubscribe_all()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for ScreenTab controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _("Capture screenshots and record device screen."),
            self.btn_take_screenshot: _("Capture a screenshot from the active Android device"),
            self.btn_save_screenshot: _(
                "Save the captured screenshot to a PNG file on your computer"
            ),
            self.btn_start_recording: _(
                "Select destination and begin recording the Android device screen"
            ),
            self.btn_stop_recording: _(
                "Stop recording and transfer the recorded video to your computer"
            ),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _set_current_device(self, device: Device | None) -> None:
        """Update current device and adjust UI state."""
        self._current_device = device
        if device is None or device.state != DeviceState.CONNECTED:
            self.device_info_label.setText(
                _("No device connected. Screen tools require an active Android device.")
            )
            # If recording was running and device disconnected, reset recording safely
            if self._recording_state in {
                RecordingState.RECORDING,
                RecordingState.STOPPING,
                RecordingState.TRANSFERRING,
            }:
                self._timer.stop()
                self._set_recording_state(RecordingState.FAILED)
                # Actually stop the recording operation, not just the UI state.
                if self._recording_op_id is not None and self.operation_manager is not None:
                    self.operation_manager.request_cancellation(self._recording_op_id)
                self._set_status(_("Device disconnected during recording. Recording was aborted."))
        else:
            model = device.model or _("Android")
            self.device_info_label.setText(
                _("Active Device: {model} ({serial})").format(model=model, serial=device.serial)
            )

        self._update_control_states()

    def _update_control_states(self) -> None:
        """Update enabled/disabled state of controls based on device and operations."""
        device_ready = (
            self._current_device is not None and self._current_device.state == DeviceState.CONNECTED
        )
        is_recording = self._recording_state in {
            RecordingState.RECORDING,
            RecordingState.STOPPING,
            RecordingState.TRANSFERRING,
        }

        states = {
            self.btn_take_screenshot: device_ready and not is_recording,
            self.btn_save_screenshot: self._last_screenshot is not None and not is_recording,
            self.btn_start_recording: device_ready and not is_recording,
            self.btn_stop_recording: device_ready
            and self._recording_state == RecordingState.RECORDING,
        }
        self._focus_keeper.park([button for button, enabled in states.items() if not enabled])
        for button, enabled in states.items():
            button.setEnabled(enabled)
        # When recording starts, Stop Recording is the natural next control.
        self._focus_keeper.restore(alternatives=[self.btn_stop_recording])

    def _set_status(self, message: str, *, alert: bool = True) -> None:
        """Show a status message and announce it to screen readers."""
        announce(self.status_label, message, alert=alert)

    def _set_recording_state(self, state: RecordingState) -> None:
        """Update recording state and accessibility label."""
        self._recording_state = state
        self.recording_state_label.setText(_("Recording State: {state}").format(state=state.label))
        self._update_control_states()

    def _on_timer_tick(self) -> None:
        """Increment elapsed timer every second during active recording."""
        self._elapsed_seconds += 1
        minutes = self._elapsed_seconds // 60
        seconds = self._elapsed_seconds % 60
        self.timer_label.setText(
            _("Elapsed Time: {minutes:02d}:{seconds:02d}").format(minutes=minutes, seconds=seconds)
        )

    # EventBus Callbacks
    def _on_device_changed_event(self, event: CurrentDeviceChangedEvent) -> None:
        self._bridge.device_changed.emit(event.device)

    def _on_op_started_event(self, event: OperationStartedEvent) -> None:
        self._bridge.operation_started.emit(event.operation.id, event.operation.message)

    def _on_op_progress_event(self, event: OperationProgressEvent) -> None:
        self._bridge.operation_progress.emit(
            event.operation_id, event.progress, event.message, event.phase
        )

    def _on_op_completed_event(self, event: OperationCompletedEvent) -> None:
        self._bridge.operation_completed.emit(event.operation_id, event.result)

    def _on_op_failed_event(self, event: OperationFailedEvent) -> None:
        self._bridge.operation_failed.emit(event.operation_id, event.error)

    # Qt Slots
    def _on_device_changed_slot(self, device: Any) -> None:
        self._set_current_device(device if isinstance(device, Device) else None)

    def _on_operation_started_slot(self, op_id: str, message: str) -> None:
        if op_id in self._active_op_ids:
            self._set_status(message or _("Operation started..."))

    def _on_operation_progress_slot(
        self, op_id: str, progress: Any, message: str, phase: str = ""
    ) -> None:
        if op_id in self._active_op_ids:
            # Use the language-independent phase id, never the translated message text.
            if phase == PHASE_TRANSFERRING:
                self._set_recording_state(RecordingState.TRANSFERRING)
            self._set_status(message or _("Operation in progress..."))

    def _on_operation_completed_slot(self, op_id: str, result: Any) -> None:
        if op_id not in self._active_op_ids:
            return
        self._active_op_ids.remove(op_id)
        if op_id == self._recording_op_id:
            self._recording_op_id = None

        if isinstance(result, OperationResult):
            if result.success and isinstance(result.data, ScreenshotResult):
                self._last_screenshot = result.data
                kb = len(result.data.data) // 1024
                self.screenshot_info_label.setText(
                    _("Screenshot captured ({size} KB). Click Save Screenshot to save.").format(
                        size=kb
                    )
                )
                self._set_status(
                    _("Screenshot captured successfully. Click 'Save Screenshot' to save.")
                )
            elif result.success and hasattr(result.data, "local_path"):
                self._timer.stop()
                self._set_recording_state(RecordingState.COMPLETED)
                msg = result.data.message or _("Recording completed successfully.")
                self._set_status(msg)

            elif not result.success:
                if self._recording_state in {
                    RecordingState.RECORDING,
                    RecordingState.STOPPING,
                    RecordingState.TRANSFERRING,
                }:
                    self._timer.stop()
                    self._set_recording_state(RecordingState.FAILED)
                self._set_status(_("Operation failed: {error}").format(error=result.error_message))
        else:
            self._set_status(_("Operation completed."))

        self._update_control_states()

    def _on_operation_failed_slot(self, op_id: str, error: str) -> None:
        if op_id not in self._active_op_ids:
            return
        self._active_op_ids.remove(op_id)
        if op_id == self._recording_op_id:
            self._recording_op_id = None
        if self._recording_state in {
            RecordingState.RECORDING,
            RecordingState.STOPPING,
            RecordingState.TRANSFERRING,
        }:
            self._timer.stop()
            self._set_recording_state(RecordingState.FAILED)

        self._set_status(_("Operation failed: {error}").format(error=error))
        self._update_control_states()

    # User Actions
    def on_take_screenshot_clicked(self) -> None:
        """Initiate asynchronous screenshot capture."""
        if not self._current_device or not self.screen_manager or not self.operation_manager:
            return

        if self.operation_manager.has_active_operation():
            self._set_status(_("Another operation is currently running. Please wait."))
            return

        self._set_status(_("Capturing screenshot..."))
        op = self.operation_manager.create_operation(
            type="screenshot",
            cancellable=False,
            message=_("Capturing screenshot..."),
        )
        self._active_op_ids.add(op.id)
        self._focus_keeper.park([self.btn_take_screenshot])
        self.btn_take_screenshot.setEnabled(False)

        serial = self._current_device.serial

        def _task(context: OperationTaskContext) -> OperationResult:
            assert self.screen_manager is not None
            return self.screen_manager.take_screenshot(serial, context.cancellation_token)

        worker = OperationWorker(
            operation=op,
            task=_task,
            operation_manager=self.operation_manager,
        )
        worker.run_async()

    def on_save_screenshot_clicked(self) -> None:
        """Open file dialog and save the captured screenshot to chosen PNG path."""
        if not self._last_screenshot or not self.screen_manager:
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"screenshot_{timestamp}.png"
        if self.settings_manager is not None:
            default_dir = self.settings_manager.get_settings().get_effective_screenshot_directory()
        else:
            pictures = Path.home() / "Pictures"
            default_dir = pictures if pictures.exists() else Path.home()
        if not default_dir.exists():
            default_dir = Path.home()
        default_path = default_dir / default_name

        file_path, _filter = QFileDialog.getSaveFileName(
            self,
            _("Save Screenshot"),
            str(default_path),
            _("PNG Images (*.png);;All Files (*.*)"),
        )

        if not file_path:
            return

        res = self.screen_manager.save_screenshot(self._last_screenshot.data, file_path)
        if res.success:
            self._set_status(
                _("Screenshot saved successfully to '{filename}'.").format(
                    filename=Path(file_path).name
                )
            )
        else:
            self._set_status(
                _("Failed to save screenshot: {error}").format(error=res.error_message)
            )

    def on_start_recording_clicked(self) -> None:
        """Prompt user for target file and start screen recording asynchronously."""
        if not self._current_device or not self.screen_manager or not self.operation_manager:
            return

        if self.operation_manager.has_active_operation():
            self._set_status(_("Another operation is currently running. Please wait."))
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"recording_{timestamp}.mp4"
        if self.settings_manager is not None:
            default_dir = self.settings_manager.get_settings().get_effective_recording_directory()
        else:
            default_dir = AppSettings().get_effective_recording_directory()
        if not default_dir.exists():
            default_dir = Path.home()
        default_path = default_dir / default_name

        file_path, _filter = QFileDialog.getSaveFileName(
            self,
            _("Save Screen Recording"),
            str(default_path),
            _("MP4 Video (*.mp4);;All Files (*.*)"),
        )

        if not file_path:
            return

        serial = self._current_device.serial
        target_path = Path(file_path)

        op = self.operation_manager.create_operation(
            type="screen_recording",
            cancellable=True,
            message=_("Recording screen..."),
        )
        self._active_op_ids.add(op.id)
        self._recording_op_id = op.id

        self._set_recording_state(RecordingState.RECORDING)
        self._elapsed_seconds = 0
        self.timer_label.setText(_("Elapsed Time: 00:00"))
        self._timer.start()
        self._set_status(_("Recording screen... Click 'Stop Recording' when finished."))

        def _task(context: OperationTaskContext) -> OperationResult:
            assert self.screen_manager is not None
            return self.screen_manager.start_screen_recording(
                serial=serial,
                local_path=target_path,
                task_context=context,
            )

        worker = OperationWorker(
            operation=op,
            task=_task,
            operation_manager=self.operation_manager,
        )
        worker.run_async()

    def on_stop_recording_clicked(self) -> None:
        """Request the device to stop recording and finalize the video file."""
        if not self._current_device or not self.screen_manager:
            return

        self._timer.stop()
        self._set_recording_state(RecordingState.STOPPING)
        self._focus_keeper.park([self.btn_stop_recording])
        self.btn_stop_recording.setEnabled(False)
        self._set_status(_("Stopping screen recording on device..."))

        serial = self._current_device.serial
        screen_manager = self.screen_manager

        # Run stop command as a background operation so the UI does not block
        def _stop_task() -> None:
            screen_manager.stop_screen_recording(serial)

        run_in_background(
            self.operation_manager,
            op_type=OP_STOP_SCREEN_RECORDING,
            message=_("Stopping screen recording on device..."),
            task=_stop_task,
        )

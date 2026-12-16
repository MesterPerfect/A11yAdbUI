"""Logcat tab providing real-time accessible Android system logs viewing and filtering."""

from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.logcat_manager import LogcatManager
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.enums.log_level import LogLevel
from a11yadbui.core.errors.adb_error import OperationAlreadyRunningError
from a11yadbui.core.events.event import CurrentDeviceChangedEvent, DeviceDisconnectedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.log_entry import LogEntry
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import announce, apply_accessible_descriptions
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions
from a11yadbui.presentation.widgets import AccessibleTextEditReadOnly


class LogcatSignalBridge(QObject):
    """Bridges asynchronous LogcatManager callbacks safely to the Qt main thread."""

    entries_received = Signal(list)
    device_changed = Signal(object)
    device_disconnected = Signal(str)


class LogcatTab(QWidget):
    """Accessible Logcat viewer providing streaming, bounded buffering, and filtering."""

    def __init__(
        self,
        logcat_manager: LogcatManager | None = None,
        device_manager: DeviceManager | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.logcat_manager = logcat_manager
        self.device_manager = device_manager
        self.event_bus = event_bus
        self._subscriptions = EventSubscriptions(event_bus)
        self._enable_detailed_descriptions = (
            enable_detailed_descriptions if enable_detailed_descriptions is not None else False
        )

        self.setAccessibleName(_("Logcat Tab"))

        self._incoming_queue: deque[LogEntry] = deque()
        self._is_repopulating = False
        # Incremented for every started stream so late batches from a stopped stream are dropped.
        self._stream_generation = 0
        # Serial of the device this tab is currently streaming from, if any.
        self._streaming_serial: str | None = None

        self._signal_bridge = LogcatSignalBridge()
        self._signal_bridge.entries_received.connect(self._on_entries_received)
        self._signal_bridge.device_changed.connect(self._on_device_changed)
        self._signal_bridge.device_disconnected.connect(self._on_device_disconnected)

        # Batch UI flush timer (250ms) to ensure high-performance rendering under log flood
        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(250)
        self._flush_timer.timeout.connect(self._flush_incoming_queue)

        self._build_ui()
        if self.event_bus is not None:
            self._subscribe_events()
        if self.logcat_manager is not None:
            self._update_device_banner(self.logcat_manager.state.current_device)
        else:
            self._update_device_banner(None)

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(8)

        # 1. Device Info Banner
        self.device_banner = QLabel(_("Device: None"), self)
        self.device_banner.setTextFormat(Qt.TextFormat.PlainText)
        self.device_banner.setAccessibleName(_("Current target device"))
        main_layout.addWidget(self.device_banner)

        # 2. Controls & Actions Group
        controls_group = QGroupBox(_("Logcat Controls"), self)
        controls_layout = QHBoxLayout(controls_group)
        controls_layout.setSpacing(8)

        self.start_btn = QPushButton(_("Sta&rt Logcat"), self)
        self.start_btn.setAccessibleName(_("Start Logcat streaming"))
        self.start_btn.clicked.connect(self._on_start_clicked)
        controls_layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton(_("S&top Logcat"), self)
        self.stop_btn.setAccessibleName(_("Stop Logcat streaming"))
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop_clicked)
        controls_layout.addWidget(self.stop_btn)

        self.clear_btn = QPushButton(_("Clear L&ogs"), self)
        self.clear_btn.setAccessibleName(_("Clear log output"))
        self.clear_btn.clicked.connect(self._on_clear_clicked)
        controls_layout.addWidget(self.clear_btn)

        self.export_btn = QPushButton(_("E&xport Logs..."), self)
        self.export_btn.setAccessibleName(_("Export log entries to file"))
        self.export_btn.clicked.connect(self._on_export_clicked)
        controls_layout.addWidget(self.export_btn)

        self.autoscroll_cb = QCheckBox(_("A&uto-scroll"), self)
        self.autoscroll_cb.setAccessibleName(_("Auto-scroll output"))
        self.autoscroll_cb.setChecked(True)
        controls_layout.addWidget(self.autoscroll_cb)

        controls_layout.addStretch()
        main_layout.addWidget(controls_group)

        # 3. Filtering Group
        filter_group = QGroupBox(_("Filter Logs"), self)
        filter_layout = QHBoxLayout(filter_group)
        filter_layout.setSpacing(8)

        # Minimum Log Level
        level_label = QLabel(_("Le&vel:"), self)
        self.level_combo = QComboBox(self)
        level_label.setBuddy(self.level_combo)
        self.level_combo.setAccessibleName(_("Minimum log level filter"))
        self.level_combo.addItem(_("All (Verbose)"), LogLevel.VERBOSE)
        self.level_combo.addItem(_("Debug"), LogLevel.DEBUG)
        self.level_combo.addItem(_("Info"), LogLevel.INFO)
        self.level_combo.addItem(_("Warning"), LogLevel.WARNING)
        self.level_combo.addItem(_("Error"), LogLevel.ERROR)
        self.level_combo.addItem(_("Fatal"), LogLevel.FATAL)
        self.level_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(level_label)
        filter_layout.addWidget(self.level_combo)

        # Tag Filter
        tag_label = QLabel(_("Ta&g:"), self)
        self.tag_edit = QLineEdit(self)
        tag_label.setBuddy(self.tag_edit)
        self.tag_edit.setAccessibleName(_("Tag filter"))
        self.tag_edit.setPlaceholderText(_("Filter tag..."))
        self.tag_edit.textChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(tag_label)
        filter_layout.addWidget(self.tag_edit)

        # PID Filter
        pid_label = QLabel(_("P&ID:"), self)
        self.pid_edit = QLineEdit(self)
        pid_label.setBuddy(self.pid_edit)
        self.pid_edit.setAccessibleName(_("Process ID filter"))
        self.pid_edit.setPlaceholderText(_("Filter PID..."))
        self.pid_edit.textChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(pid_label)
        filter_layout.addWidget(self.pid_edit)

        # Text Search
        search_label = QLabel(_("Searc&h:"), self)
        self.search_edit = QLineEdit(self)
        search_label.setBuddy(self.search_edit)
        self.search_edit.setAccessibleName(_("Message search filter"))
        self.search_edit.setPlaceholderText(_("Search messages..."))
        self.search_edit.textChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(search_label)
        filter_layout.addWidget(self.search_edit)

        main_layout.addWidget(filter_group)

        # 4. Log Display Console
        log_label = QLabel(_("Log Out&put:"), self)
        self.log_edit = AccessibleTextEditReadOnly(self)
        log_label.setBuddy(self.log_edit)
        self.log_edit.set_accessible_name(_("Logcat output console"))
        # Bound visible console lines to 1000 to maintain high screen reader responsiveness,
        # while the backend LogcatManager buffer retains the full user-configured history.
        self.log_edit.setMaximumBlockCount(1000)
        main_layout.addWidget(log_label)
        main_layout.addWidget(self.log_edit, stretch=1)

        # 5. Status Announcement Line
        self.status_label = QLabel(_("Status: Idle."), self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Logcat status"))
        main_layout.addWidget(self.status_label)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)

    def dispose(self) -> None:
        """Unsubscribe every EventBus handler registered by this view."""
        self._subscriptions.unsubscribe_all()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for LogcatTab controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _("View, stream, filter, and export real-time Android device logs."),
            self.start_btn: _("Begin streaming logcat output from the active device."),
            self.stop_btn: _("Stop the active logcat streaming operation."),
            self.clear_btn: _("Clear displayed logs and reset the in-memory buffer."),
            self.export_btn: _("Save currently filtered logs to a text file."),
            self.autoscroll_cb: _("When checked, automatically scroll to the latest log line."),
            self.level_combo: _("Show only log messages at or above this severity level."),
            self.tag_edit: _("Filter logs matching component tag substring."),
            self.pid_edit: _("Filter logs by exact process ID number."),
            self.search_edit: _("Search log message body for text substring."),
            self.log_edit: _(
                "Displays incoming device logcat entries. Use arrow keys to review lines."
            ),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _subscribe_events(self) -> None:
        if self.event_bus is None:
            return
        self._subscriptions.subscribe(CurrentDeviceChangedEvent, self._on_current_device_event)
        self._subscriptions.subscribe(DeviceDisconnectedEvent, self._on_device_disconnected_event)

    # EventBus callbacks (may run on background threads): only emit queued signals.
    def _on_current_device_event(self, event: CurrentDeviceChangedEvent) -> None:
        self._signal_bridge.device_changed.emit(event.device)

    def _on_device_disconnected_event(self, event: DeviceDisconnectedEvent) -> None:
        self._signal_bridge.device_disconnected.emit(event.serial)

    def _on_device_disconnected(self, serial: str) -> None:
        """Report a stopped stream only if this tab was streaming from that device."""
        if serial != self._streaming_serial:
            return
        self._on_stop_clicked()
        self._set_status(_("Device {serial} disconnected. Logcat stopped.").format(serial=serial))

    def _update_device_banner(self, device: Device | None) -> None:
        if device is None or device.state != DeviceState.CONNECTED:
            self.device_banner.setText(_("Device: No connected device selected."))
            self.start_btn.setEnabled(False)
            manager_streaming = self.logcat_manager is not None and self.logcat_manager.is_streaming
            if self._streaming_serial is not None or manager_streaming:
                self._on_stop_clicked()
        else:
            model = device.model or _("Android")
            self.device_banner.setText(
                _("Device: {serial} ({model})").format(serial=device.serial, model=model)
            )
            if self.logcat_manager is None:
                return
            streaming_serial = self.logcat_manager.current_serial
            if self.logcat_manager.is_streaming and streaming_serial != device.serial:
                # Never keep streaming the previous device under the new device's banner.
                self._on_stop_clicked()
                self._set_status(
                    _(
                        "Logcat stopped because the active device changed to {serial}. "
                        "Press Start Logcat to stream from this device."
                    ).format(serial=device.serial)
                )
            elif not self.logcat_manager.is_streaming:
                self.start_btn.setEnabled(True)

    def _on_device_changed(self, device: Device | None) -> None:
        self._update_device_banner(device)

    def _set_status(self, message: str) -> None:
        announce(self.status_label, _("Status: {message}").format(message=message))

    def _on_start_clicked(self) -> None:
        if self.logcat_manager is None:
            self._set_status(_("Cannot start logcat: manager not initialized."))
            return

        device = self.logcat_manager.state.current_device
        if device is None or device.state != DeviceState.CONNECTED:
            self._set_status(_("Cannot start logcat: no device connected."))
            return

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._set_status(_("Starting logcat on {serial}...").format(serial=device.serial))
        self._flush_timer.start()

        self._stream_generation += 1
        generation = self._stream_generation

        def _on_batch(batch: list[LogEntry]) -> None:
            if generation == self._stream_generation:
                self._signal_bridge.entries_received.emit(batch)

        try:
            res = self.logcat_manager.start_logcat(
                serial=device.serial,
                on_batch_callback=_on_batch,
            )
        except OperationAlreadyRunningError:
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            self._flush_timer.stop()
            self._set_status(
                _("The previous logcat stream is still stopping. Please try again in a moment.")
            )
            return
        if res.success:
            self._streaming_serial = device.serial
            self._set_status(_("Streaming logcat from {serial}.").format(serial=device.serial))
        else:
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            self._flush_timer.stop()
            err_msg = res.error.message if res.error else _("Unknown error")
            self._set_status(_("Failed to start logcat: {error}").format(error=err_msg))

    def _on_stop_clicked(self) -> None:
        # Invalidate the running stream so batches still in flight are ignored.
        self._stream_generation += 1
        self._streaming_serial = None
        if self.logcat_manager:
            # Request cancellation without waiting for the worker thread on the UI thread.
            self.logcat_manager.stop_logcat(timeout=0)
        self._flush_timer.stop()
        self._flush_incoming_queue()
        self.stop_btn.setEnabled(False)
        current = self.logcat_manager.state.current_device if self.logcat_manager else None
        if current and current.state == DeviceState.CONNECTED:
            self.start_btn.setEnabled(True)
        self._set_status(_("Logcat streaming stopped."))

    def _on_clear_clicked(self) -> None:
        if self.logcat_manager:
            self.logcat_manager.clear_local_buffer()
        self._incoming_queue.clear()
        self.log_edit.clear()
        self._set_status(_("Local log output cleared."))

    def _on_export_clicked(self) -> None:
        if not self.logcat_manager:
            self._set_status(_("Cannot export logs: manager not initialized."))
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"logcat_{timestamp}.txt"
        file_path, _filter = QFileDialog.getSaveFileName(
            self,
            _("Export Logcat Logs"),
            default_name,
            _("Text Files (*.txt);;All Files (*)"),
        )
        if not file_path:
            return

        filtered = self._get_current_filtered_entries()
        res = self.logcat_manager.export_logs(file_path, entries=filtered)
        if res.success:
            self._set_status(
                _("Exported {count} log entries to {filename}.").format(
                    count=len(filtered), filename=Path(file_path).name
                )
            )
        else:
            err_msg = res.error.message if res.error else _("Export failed.")
            self._set_status(_("Export error: {error}").format(error=err_msg))

    def _on_filter_changed(self) -> None:
        """Filter settings modified: refresh the displayed entries from the buffer."""
        self._repopulate_view()

    def _get_current_filtered_entries(self) -> list[LogEntry]:
        if not self.logcat_manager:
            return []

        selected_level: LogLevel = self.level_combo.currentData()
        tag = self.tag_edit.text().strip() or None
        pid_text = self.pid_edit.text().strip()
        pid = int(pid_text) if pid_text.isdigit() else None
        search_text = self.search_edit.text().strip() or None

        return self.logcat_manager.filter_entries(
            min_level=selected_level,
            tag=tag,
            pid=pid,
            search_text=search_text,
        )

    def _scroll_to_bottom(self) -> None:
        """Scroll log view to bottom without moving text caret, avoiding AT event floods."""
        scrollbar = self.log_edit.verticalScrollBar()
        if scrollbar is not None:
            scrollbar.setValue(scrollbar.maximum())

    def _repopulate_view(self) -> None:
        self._is_repopulating = True
        entries = self._get_current_filtered_entries()
        lines = [entry.formatted() for entry in entries]
        self.log_edit.setPlainText("\n".join(lines))
        if self.autoscroll_cb.isChecked():
            self._scroll_to_bottom()
        self._is_repopulating = False

    def _on_entries_received(self, batch: list[LogEntry]) -> None:
        """Enqueue newly streamed entries thread-safely with bounded queue size."""
        self._incoming_queue.extend(batch)
        while len(self._incoming_queue) > 2000:
            self._incoming_queue.popleft()

    def _matches_active_filter(self, entry: LogEntry) -> bool:
        selected_level: LogLevel = self.level_combo.currentData()
        if selected_level.priority > 0 and entry.level.priority < selected_level.priority:
            return False

        tag_query = self.tag_edit.text().strip().lower()
        if tag_query and tag_query not in entry.tag.lower():
            return False

        pid_text = self.pid_edit.text().strip()
        if pid_text.isdigit() and entry.pid != int(pid_text):
            return False

        search_query = self.search_edit.text().strip().lower()
        if search_query:
            if (
                search_query not in entry.message.lower()
                and search_query not in entry.tag.lower()
                and search_query not in entry.raw_line.lower()
            ):
                return False

        return True

    def _flush_incoming_queue(self) -> None:
        """Batch append queued entries to QPlainTextEdit without freezing UI or accessibility."""
        if not self._incoming_queue or self._is_repopulating:
            return

        to_append: list[str] = []
        while self._incoming_queue:
            entry = self._incoming_queue.popleft()
            if self._matches_active_filter(entry):
                to_append.append(entry.formatted())

        if to_append:
            self.log_edit.setUpdatesEnabled(False)
            try:
                self.log_edit.appendPlainText("\n".join(to_append))
            finally:
                self.log_edit.setUpdatesEnabled(True)

            if self.autoscroll_cb.isChecked():
                self._scroll_to_bottom()

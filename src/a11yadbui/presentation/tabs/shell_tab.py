"""Shell tab providing ADB Command Console and Android Shell interfaces."""

from datetime import datetime
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.application.managers.command_manager import CommandManager
from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.command_history import CommandHistory
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.core.enums.command_mode import CommandMode
from a11yadbui.core.enums.device_state import DeviceState
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    OperationCancelledEvent,
    OperationCompletedEvent,
    OperationFailedEvent,
    OperationStartedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.command_models import CommandExecutionResult
from a11yadbui.core.models.device import Device
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import announce, apply_accessible_descriptions
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions
from a11yadbui.presentation.widgets import AccessibleTextEdit, AccessibleTextEditReadOnly


class ShellSignalBridge(QObject):
    """Bridges background thread events safely to the Qt main thread."""

    device_changed = Signal(object)
    operation_started = Signal(str, str)
    operation_completed = Signal(str, object)
    operation_failed = Signal(str, str)
    operation_cancelled = Signal(str)


class CommandInputEdit(AccessibleTextEdit):
    """Accessible multi-line command input with history navigation and Ctrl+Enter execution."""

    execute_requested = Signal()

    def __init__(
        self,
        history: CommandHistory,
        parent: QWidget | None = None,
        *,
        enable_detailed_descriptions: bool = True,
    ) -> None:
        super().__init__(parent=parent, read_only=False, tab_changes_focus=True)
        self.history = history
        self.setMaximumHeight(80)
        self.setPlaceholderText(_("Enter command here... (Press Enter to execute)"))
        self.set_accessible_name(_("Command input"))
        if enable_detailed_descriptions:
            self.set_accessible_description(
                _(
                    "Enter command. Press Enter or Ctrl+Enter to execute, "
                    "Up/Down arrow keys to navigate history."
                )
            )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle keyboard shortcuts for history navigation, focus movement, and execution."""
        # Enter or Return (with or without Ctrl) executes command
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            modifiers = event.modifiers()
            if not bool(modifiers & Qt.KeyboardModifier.AltModifier):
                event.accept()
                self.execute_requested.emit()
                return

        # Up arrow on first line: navigate to previous command in history
        if event.key() == Qt.Key.Key_Up:
            cursor = self.textCursor()
            if cursor.blockNumber() == 0:
                prev_cmd = self.history.previous(self.toPlainText())
                if prev_cmd is not None:
                    self.setPlainText(prev_cmd)
                    # Move cursor to end
                    cursor = self.textCursor()
                    cursor.movePosition(cursor.MoveOperation.End)
                    self.setTextCursor(cursor)
                    event.accept()
                    return

        # Down arrow on last line: navigate to next command in history
        if event.key() == Qt.Key.Key_Down:
            cursor = self.textCursor()
            if cursor.blockNumber() == self.document().blockCount() - 1:
                next_cmd = self.history.next()
                if next_cmd is not None:
                    self.setPlainText(next_cmd)
                    cursor = self.textCursor()
                    cursor.movePosition(cursor.MoveOperation.End)
                    self.setTextCursor(cursor)
                    event.accept()
                    return

        super().keyPressEvent(event)


class ShellTab(QWidget):
    """Accessible tab providing ADB Command Console and Android Shell interfaces."""

    def __init__(
        self,
        command_manager: CommandManager | None = None,
        device_manager: DeviceManager | None = None,
        operation_manager: OperationManager | None = None,
        settings_manager: SettingsManager | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
        command_history: CommandHistory | None = None,
    ) -> None:
        super().__init__(parent)
        self.command_manager = command_manager
        self.device_manager = device_manager
        self.operation_manager = operation_manager
        self.settings_manager = settings_manager
        self.event_bus = event_bus
        self._subscriptions = EventSubscriptions(event_bus)

        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif self.settings_manager is not None:
            self._enable_detailed_descriptions = (
                self.settings_manager.get_settings().enable_detailed_accessible_descriptions
            )
        else:
            self._enable_detailed_descriptions = False

        self.setAccessibleName(_("Shell Tab"))

        self._current_device: Device | None = None
        self._current_op_id: str | None = None
        self._mode: CommandMode = CommandMode.ADB_CONSOLE

        # History is injected by the composition root; default to in-memory only so the
        # tab never writes to the user's home directory implicitly (e.g. in tests).
        self.history = (
            command_history
            if command_history is not None
            else CommandHistory(persistence_file=None)
        )

        self._bridge = ShellSignalBridge()
        self._bridge.device_changed.connect(self._on_device_changed_slot)
        self._bridge.operation_started.connect(self._on_operation_started_slot)
        self._bridge.operation_completed.connect(self._on_operation_completed_slot)
        self._bridge.operation_failed.connect(self._on_operation_failed_slot)
        self._bridge.operation_cancelled.connect(self._on_operation_cancelled_slot)

        self._init_ui()
        self._setup_shortcuts()

        if self.event_bus:
            self._subscriptions.subscribe(CurrentDeviceChangedEvent, self._on_device_changed_event)
            self._subscriptions.subscribe(OperationStartedEvent, self._on_op_started_event)
            self._subscriptions.subscribe(OperationCompletedEvent, self._on_op_completed_event)
            self._subscriptions.subscribe(OperationFailedEvent, self._on_op_failed_event)
            self._subscriptions.subscribe(OperationCancelledEvent, self._on_op_cancelled_event)

        if self.device_manager:
            current = self.device_manager.get_current_device()
            self._set_current_device(current)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # 1. Mode Selection & Device Banner Row
        header_row = QHBoxLayout()

        self.mode_group = QButtonGroup(self)
        self.radio_adb = QRadioButton(_("ADB Co&mmand Console"), self)
        self.radio_adb.setAccessibleName(_("ADB Command Console mode"))
        self.radio_adb.setChecked(True)
        self.mode_group.addButton(self.radio_adb, 0)
        header_row.addWidget(self.radio_adb)

        self.radio_shell = QRadioButton(_("Android S&hell"), self)
        self.radio_shell.setAccessibleName(_("Android Shell mode"))
        self.mode_group.addButton(self.radio_shell, 1)
        header_row.addWidget(self.radio_shell)

        self.radio_adb.toggled.connect(self._on_mode_toggled)
        self.radio_shell.toggled.connect(self._on_mode_toggled)

        header_row.addSpacing(20)

        # Advanced Mode Checkbox
        self.chk_advanced = QCheckBox(_("Ad&vanced Mode (Allow compound shell commands)"), self)
        self.chk_advanced.setAccessibleName(_("Advanced Mode"))
        header_row.addWidget(self.chk_advanced)
        header_row.addStretch()

        layout.addLayout(header_row)

        # Device info label
        self.device_info_label = QLabel(_("No device connected."), self)
        self.device_info_label.setTextFormat(Qt.TextFormat.PlainText)
        self.device_info_label.setAccessibleName(_("Device status banner"))
        layout.addWidget(self.device_info_label)

        # 2. Output Area
        output_label = QLabel(_("Output:"), self)
        output_label.setAccessibleName(_("Output section header"))
        layout.addWidget(output_label)

        self.output_edit = AccessibleTextEditReadOnly(self)
        self.output_edit.set_accessible_name(_("Command Output Console"))
        layout.addWidget(self.output_edit, stretch=1)

        # 3. Command Input Area
        input_label = QLabel(_("Command:"), self)
        input_label.setAccessibleName(_("Command input label"))
        layout.addWidget(input_label)

        self.input_edit = CommandInputEdit(
            history=self.history,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.input_edit.execute_requested.connect(self.on_execute_clicked)
        input_label.setBuddy(self.input_edit)
        layout.addWidget(self.input_edit)

        # 4. Action Buttons Row
        btn_row = QHBoxLayout()

        self.btn_execute = QPushButton(_("E&xecute"), self)
        self.btn_execute.setAccessibleName(_("Execute command"))
        self.btn_execute.clicked.connect(self.on_execute_clicked)
        btn_row.addWidget(self.btn_execute)

        self.btn_cancel = QPushButton(_("Ca&ncel"), self)
        self.btn_cancel.setAccessibleName(_("Cancel running command"))
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.on_cancel_clicked)
        btn_row.addWidget(self.btn_cancel)

        self.btn_clear_input = QPushButton(_("Clear &Input"), self)
        self.btn_clear_input.setAccessibleName(_("Clear command input"))
        self.btn_clear_input.clicked.connect(self.on_clear_input_clicked)
        btn_row.addWidget(self.btn_clear_input)

        self.btn_clear_output = QPushButton(_("Clear &Output"), self)
        self.btn_clear_output.setAccessibleName(_("Clear console output"))
        self.btn_clear_output.clicked.connect(self.on_clear_output_clicked)
        btn_row.addWidget(self.btn_clear_output)

        btn_row.addStretch()
        layout.addLayout(btn_row)

        # 5. Live Accessible Status Line
        self.status_label = QLabel(_("Ready."), self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Shell status"))
        layout.addWidget(self.status_label)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)
        self._update_ui_state()

    def dispose(self) -> None:
        """Unsubscribe every EventBus handler registered by this view."""
        self._subscriptions.unsubscribe_all()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for ShellTab controls."""
        self._enable_detailed_descriptions = enabled

        descriptions: dict[QWidget, str] = {
            self: _("Execute ADB commands and access Android device shell."),
            self.radio_adb: _("Execute ADB commands against the host or device"),
            self.radio_shell: _("Execute shell commands directly on the connected Android device"),
            self.chk_advanced: _("Enable compound commands, pipes, and redirection. Use caution."),
            self.output_edit: _(
                "Displays execution output, standard output, errors, and exit codes."
            ),
            self.input_edit: _(
                "Enter command. Press Enter or Ctrl+Enter to execute, "
                "Up/Down arrow keys to navigate history."
            ),
            self.btn_execute: _("Execute the current command. Shortcut: Enter or Ctrl+Enter."),
            self.btn_cancel: _("Cancel the currently executing command."),
            self.btn_clear_input: _("Clear text in the command input box. Shortcut: Ctrl+K."),
            self.btn_clear_output: _("Clear all text in the output console. Shortcut: Ctrl+L."),
        }

        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _setup_shortcuts(self) -> None:
        """Register keyboard shortcuts."""
        # Ctrl+L: Clear output
        self.shortcut_clear_out = QShortcut(QKeySequence("Ctrl+L"), self)
        self.shortcut_clear_out.activated.connect(self.on_clear_output_clicked)

        # Ctrl+K: Clear input
        self.shortcut_clear_in = QShortcut(QKeySequence("Ctrl+K"), self)
        self.shortcut_clear_in.activated.connect(self.on_clear_input_clicked)

    def _set_current_device(self, device: Device | None) -> None:
        """Update active device reference and adjust UI."""
        self._current_device = device
        self._update_ui_state()

    def _update_ui_state(self) -> None:
        """Update labels and button enabled states based on mode and device."""
        device_connected = (
            self._current_device is not None and self._current_device.state == DeviceState.CONNECTED
        )
        is_shell_mode = self.radio_shell.isChecked()
        self._mode = CommandMode.ANDROID_SHELL if is_shell_mode else CommandMode.ADB_CONSOLE

        if self._current_device and device_connected:
            model = self._current_device.model or _("Android")
            self.device_info_label.setText(
                _("Active Device: {model} ({serial})").format(
                    model=model, serial=self._current_device.serial
                )
            )
        else:
            if is_shell_mode:
                self.device_info_label.setText(
                    _("No device connected. Android Shell requires an active connected device.")
                )
            else:
                self.device_info_label.setText(
                    _(
                        "No device connected. Only host ADB commands "
                        "(devices, version, help, etc.) can be run."
                    )
                )

        is_running = self._current_op_id is not None
        can_execute = not is_running
        if is_shell_mode and not device_connected:
            can_execute = False

        self.btn_execute.setEnabled(can_execute)
        self.btn_cancel.setEnabled(is_running)

    def _on_mode_toggled(self, *args: Any) -> None:
        """Handle switching between ADB Console and Android Shell modes."""
        if self.radio_adb.isChecked():
            self._mode = CommandMode.ADB_CONSOLE
        else:
            self._mode = CommandMode.ANDROID_SHELL
        self._update_ui_state()
        mode_name = (
            _("ADB Command Console")
            if self._mode == CommandMode.ADB_CONSOLE
            else _("Android Shell")
        )
        self._set_status(_("Switched to {mode} mode.").format(mode=mode_name), alert=False)

    def _set_status(self, message: str, *, alert: bool = True) -> None:
        """Show a status message and announce it to screen readers."""
        announce(self.status_label, message, alert=alert)

    # EventBus Callbacks
    def _on_device_changed_event(self, event: CurrentDeviceChangedEvent) -> None:
        self._bridge.device_changed.emit(event.device)

    def _on_op_started_event(self, event: OperationStartedEvent) -> None:
        self._bridge.operation_started.emit(event.operation.id, event.operation.message)

    def _on_op_completed_event(self, event: OperationCompletedEvent) -> None:
        self._bridge.operation_completed.emit(event.operation_id, event.result)

    def _on_op_failed_event(self, event: OperationFailedEvent) -> None:
        self._bridge.operation_failed.emit(event.operation_id, event.error)

    def _on_op_cancelled_event(self, event: OperationCancelledEvent) -> None:
        self._bridge.operation_cancelled.emit(event.operation_id)

    # Qt Slots
    def _on_device_changed_slot(self, device: Any) -> None:
        dev = device if isinstance(device, Device) else None
        # If device disconnected while a command targeting it was running:
        if self._current_op_id and dev is None:
            self._append_output(_("[ERROR: Device disconnected during command execution.]\n"))
            self._set_status(_("Device disconnected during command execution. Operation aborted."))
            if self.operation_manager:
                self.operation_manager.request_cancellation(self._current_op_id)
            self._current_op_id = None
        self._set_current_device(dev)

    def _on_operation_started_slot(self, op_id: str, message: str) -> None:
        if op_id == self._current_op_id:
            self._set_status(message or _("Command executing..."))
            self._update_ui_state()

    def _on_operation_completed_slot(self, op_id: str, result: Any) -> None:
        if op_id == self._current_op_id:
            self._current_op_id = None
            self._update_ui_state()
            if isinstance(result, CommandExecutionResult):
                self._display_result(result)
            else:
                self._set_status(_("Command completed."))

    def _on_operation_failed_slot(self, op_id: str, error: str) -> None:
        if op_id == self._current_op_id:
            self._current_op_id = None
            self._update_ui_state()
            self._append_output(_("[EXECUTION FAILED: {error}]\n").format(error=error))
            self._set_status(_("Command execution failed: {error}").format(error=error))

    def _on_operation_cancelled_slot(self, op_id: str) -> None:
        # A cancelled worker reports no result, so the tab must leave its busy state here.
        if op_id == self._current_op_id:
            self._current_op_id = None
            self._update_ui_state()
            self._append_output(_("[Command cancelled.]\n"))
            self._set_status(_("Command execution was cancelled."))

    def _append_output(self, text: str) -> None:
        """Append text to output console and move cursor to end."""
        self.output_edit.appendPlainText(text)

    def _display_result(self, result: CommandExecutionResult) -> None:
        """Format and display command execution outcome in the console."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        mode_str = (
            _("Android Shell") if result.mode == CommandMode.ANDROID_SHELL else _("ADB Console")
        )
        status_str = (
            _("Cancelled")
            if result.is_cancelled
            else (_("Success") if result.success else _("Failed"))
        )

        meta = _("[Exit Code: {code} | Status: {status} | Time: {time:.2f}s]").format(
            code=result.exit_code,
            status=status_str,
            time=result.execution_time_seconds,
        )
        header = f"[{timestamp}] [{mode_str}] {result.command}\n{meta}"

        blocks = [header]

        if result.stdout.strip():
            blocks.append(result.stdout.rstrip())

        if result.stderr.strip():
            blocks.append(f"[STDERR]\n{result.stderr.rstrip()}")

        separator = "-" * 60
        full_block = "\n".join(blocks) + f"\n{separator}\n"
        self._append_output(full_block)

        self._set_status(
            _("Command finished with exit code {code} ({status}).").format(
                code=result.exit_code, status=status_str
            )
        )

    # User Actions
    def on_execute_clicked(self) -> None:
        """Execute command asynchronously through OperationManager and CommandManager."""
        cmd_text = self.input_edit.toPlainText().strip()
        if not cmd_text:
            self._set_status(_("Please enter a command to execute."))
            return

        if not self.command_manager or not self.operation_manager:
            return

        if self.operation_manager.has_active_operation():
            self._set_status(_("Another operation is currently running. Please wait."))
            return

        is_shell = (self._mode == CommandMode.ANDROID_SHELL) or (
            self.radio_shell.isChecked() and not self.radio_adb.isChecked()
        )
        mode = CommandMode.ANDROID_SHELL if is_shell else CommandMode.ADB_CONSOLE
        self._mode = mode
        serial = self._current_device.serial if self._current_device else None

        if is_shell and not serial:
            self._set_status(_("Cannot execute Android Shell command: No device is connected."))
            return

        # Add to history and clear input
        self.history.add(cmd_text)
        self.input_edit.clear()

        advanced = self.chk_advanced.isChecked()

        op = self.operation_manager.create_operation(
            type="shell_command" if is_shell else "adb_command",
            cancellable=True,
            message=_("Executing: {command}...").format(command=cmd_text[:40]),
        )
        self._current_op_id = op.id
        self._update_ui_state()

        def _task(context: OperationTaskContext) -> CommandExecutionResult:
            assert self.command_manager is not None
            if mode == CommandMode.ANDROID_SHELL:
                return self.command_manager.execute_shell_command(
                    command_line=cmd_text,
                    serial=serial,
                    advanced_mode=advanced,
                    cancellation_token=context.cancellation_token,
                )
            return self.command_manager.execute_adb_command(
                command_line=cmd_text,
                serial=serial,
                cancellation_token=context.cancellation_token,
            )

        worker = OperationWorker(
            operation=op,
            task=_task,
            operation_manager=self.operation_manager,
        )
        worker.run_async()

    def on_cancel_clicked(self) -> None:
        """Cancel active running command."""
        if not self._current_op_id or not self.operation_manager:
            return

        self._set_status(_("Requesting command cancellation..."))
        self.operation_manager.request_cancellation(self._current_op_id)

    def on_clear_input_clicked(self) -> None:
        """Clear command input edit."""
        self.input_edit.clear()
        self.input_edit.setFocus()
        self._set_status(_("Command input cleared."))

    def on_clear_output_clicked(self) -> None:
        """Clear output console."""
        self.output_edit.clear()
        self._set_status(_("Output console cleared."))

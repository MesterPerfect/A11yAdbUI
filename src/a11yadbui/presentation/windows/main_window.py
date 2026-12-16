import logging
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QMainWindow, QMessageBox, QStatusBar, QTabWidget, QWidget

from a11yadbui import __version__
from a11yadbui.application.managers.command_manager import CommandManager
from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.logcat_manager import LogcatManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.application.managers.screen_manager import ScreenManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.command_history import CommandHistory
from a11yadbui.application.services.language_service import LanguageService
from a11yadbui.core.events.event import (
    CurrentDeviceChangedEvent,
    OperationCancelledEvent,
    OperationCompletedEvent,
    OperationFailedEvent,
    OperationProgressEvent,
    OperationStartedEvent,
    SettingsChangedEvent,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbClient
from a11yadbui.core.interfaces.adb_resolver import AdbResolver
from a11yadbui.core.models.device import Device
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.models.update_info import UpdateInfo
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.infrastructure.updates.update_checker import UpdateChecker
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import announce, apply_accessible_descriptions
from a11yadbui.presentation.dialogs.update_dialog import UpdateDialog
from a11yadbui.presentation.helpers.background import QUIET_OPERATION_TYPES
from a11yadbui.presentation.helpers.bridge_setup import OP_INSTALL_BRIDGE, BridgeSetup
from a11yadbui.presentation.helpers.doc_viewer import open_documentation
from a11yadbui.presentation.helpers.labels import device_state_label
from a11yadbui.presentation.helpers.layout_direction import apply_layout_direction
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions
from a11yadbui.presentation.tabs.about_tab import AboutTab
from a11yadbui.presentation.tabs.apps_tab import AppsTab
from a11yadbui.presentation.tabs.devices_tab import DevicesTab
from a11yadbui.presentation.tabs.logcat_tab import LogcatTab
from a11yadbui.presentation.tabs.screen_tab import ScreenTab
from a11yadbui.presentation.tabs.settings_tab import SettingsTab
from a11yadbui.presentation.tabs.shell_tab import ShellTab
from a11yadbui.presentation.theme import apply_theme

logger = logging.getLogger(__name__)


class MainWindowSignalBridge(QObject):
    """Bridge for cross-thread events targeted at MainWindow."""

    current_device_changed = Signal(object)
    operation_started = Signal(str, str, str)
    operation_progress = Signal(str, object, str)
    operation_completed = Signal(str, object)
    operation_failed = Signal(str, str)
    operation_cancelled = Signal(str)
    settings_changed = Signal(object)


class MainWindow(QMainWindow):
    """Main desktop window for A11yAdbUI with accessible tab navigation."""

    def __init__(
        self,
        device_manager: DeviceManager | None = None,
        operation_manager: OperationManager | None = None,
        package_manager: PackageManager | None = None,
        screen_manager: ScreenManager | None = None,
        command_manager: CommandManager | None = None,
        logcat_manager: LogcatManager | None = None,
        settings_manager: SettingsManager | None = None,
        language_service: LanguageService | None = None,
        adb_client: AdbClient | None = None,
        adb_resolver: AdbResolver | None = None,
        event_bus: EventBus | None = None,
        shutdown_callback: Callable[[], None] | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
        command_history: CommandHistory | None = None,
    ) -> None:
        super().__init__(parent)
        self.device_manager = device_manager
        self.operation_manager = operation_manager
        self.package_manager = package_manager
        self.screen_manager = screen_manager
        self.command_manager = command_manager
        self.logcat_manager = logcat_manager
        self.settings_manager = settings_manager
        self.language_service = language_service
        self.adb_client = adb_client
        self.adb_resolver = adb_resolver
        self.event_bus = event_bus
        self._subscriptions = EventSubscriptions(event_bus)
        self._shutdown_callback = shutdown_callback

        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif self.settings_manager is not None:
            self._enable_detailed_descriptions = (
                self.settings_manager.get_settings().enable_detailed_accessible_descriptions
            )
        else:
            self._enable_detailed_descriptions = False

        if self.settings_manager is not None:
            apply_theme(self.settings_manager.get_settings().theme)

        # Right-to-left languages such as Arabic mirror the whole UI. Language changes
        # take effect after restart, so applying it once at window creation is sufficient.
        apply_layout_direction()

        self.setWindowTitle("A11yAdbUI")
        self.resize(900, 600)
        self.setAccessibleName(_("A11yAdbUI Main Window"))

        self._signal_bridge = MainWindowSignalBridge()
        self._signal_bridge.current_device_changed.connect(self._on_current_device_changed)
        self._signal_bridge.operation_started.connect(self._on_operation_started)
        self._signal_bridge.operation_progress.connect(self._on_operation_progress)
        self._signal_bridge.operation_completed.connect(self._on_operation_completed)
        self._signal_bridge.operation_failed.connect(self._on_operation_failed)
        self._signal_bridge.operation_cancelled.connect(self._on_operation_cancelled)
        self._signal_bridge.settings_changed.connect(self._on_settings_changed)

        # Tab navigation container
        self.tabs = QTabWidget(self)
        self.tabs.setAccessibleName(_("Application Sections"))
        self.tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Initialize tabs
        self.devices_tab = DevicesTab(
            device_manager=self.device_manager,
            operation_manager=self.operation_manager,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.apps_tab = AppsTab(
            package_manager=self.package_manager,
            settings_manager=self.settings_manager,
            device_manager=self.device_manager,
            operation_manager=self.operation_manager,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.shell_tab = ShellTab(
            command_history=command_history,
            command_manager=self.command_manager,
            device_manager=self.device_manager,
            operation_manager=self.operation_manager,
            settings_manager=self.settings_manager,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.logcat_tab = LogcatTab(
            logcat_manager=self.logcat_manager,
            device_manager=self.device_manager,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.screen_tab = ScreenTab(
            screen_manager=self.screen_manager,
            device_manager=self.device_manager,
            operation_manager=self.operation_manager,
            settings_manager=self.settings_manager,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.settings_tab = SettingsTab(
            settings_manager=self.settings_manager,
            operation_manager=self.operation_manager,
            language_service=self.language_service,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )
        self.about_tab = AboutTab(
            operation_manager=self.operation_manager,
            adb_client=self.adb_client,
            adb_resolver=self.adb_resolver,
            settings_manager=self.settings_manager,
            event_bus=self.event_bus,
            enable_detailed_descriptions=self._enable_detailed_descriptions,
            parent=self,
        )

        self.tabs.addTab(self.devices_tab, _("&Devices"))
        self.tabs.addTab(self.apps_tab, _("&Apps"))
        self.tabs.addTab(self.shell_tab, _("&Shell"))
        self.tabs.addTab(self.logcat_tab, _("&Logcat"))
        self.tabs.addTab(self.screen_tab, _("S&creen"))
        self.tabs.addTab(self.settings_tab, _("S&ettings"))
        self.tabs.addTab(self.about_tab, _("A&bout"))

        self.setCentralWidget(self.tabs)

        # Status bar
        self.status_bar = QStatusBar(self)
        self.status_bar.setAccessibleName(_("Status bar"))
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage(_("Ready"))

        self._update_checker: UpdateChecker | None = None
        # Tab that was visible when each operation started; outcomes are announced from the
        # status bar only if the user has since moved to another tab (otherwise the
        # originating tab announces them itself).
        self._operation_origin_tabs: dict[str, QWidget | None] = {}

        # Global keyboard shortcuts
        self.f1_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F1), self)
        self.f1_shortcut.activated.connect(self._open_user_guide)

        self.f2_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F2), self)
        self.f2_shortcut.activated.connect(self._open_whats_new)

        self.f3_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F3), self)
        self.f3_shortcut.activated.connect(lambda: self.check_for_updates(silent=False))

        # Check for updates on startup if enabled in settings
        self._startup_update_timer = QTimer(self)
        self._startup_update_timer.setSingleShot(True)
        self._startup_update_timer.timeout.connect(lambda: self.check_for_updates(silent=True))
        if self.settings_manager is not None:
            saved_settings = self.settings_manager.get_settings()
            if saved_settings.check_for_updates_on_startup:
                self._startup_update_timer.start(2500)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)
        self._subscribe_events()

        self.bridge_setup: BridgeSetup | None = None
        if (
            self.package_manager is not None
            and self.device_manager is not None
            and self.operation_manager is not None
            and self.settings_manager is not None
            and self.event_bus is not None
        ):
            self.bridge_setup = BridgeSetup(
                window=self,
                package_manager=self.package_manager,
                device_manager=self.device_manager,
                operation_manager=self.operation_manager,
                settings_manager=self.settings_manager,
                event_bus=self.event_bus,
            )
            self.bridge_setup.installed.connect(lambda: self.apps_tab.refresh_packages(silent=True))
            self.devices_tab.set_install_bridge_callback(self.bridge_setup.install_manually)

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for MainWindow and tabs."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _("Main application window containing navigation tabs and device status."),
            self.tabs: _(
                "Use Left and Right arrow keys or Control Tab to "
                "switch between application sections."
            ),
            self.status_bar: _("Displays current application and device status messages."),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)
        for tab in (
            getattr(self, "devices_tab", None),
            getattr(self, "apps_tab", None),
            getattr(self, "shell_tab", None),
            getattr(self, "logcat_tab", None),
            getattr(self, "screen_tab", None),
            getattr(self, "settings_tab", None),
            getattr(self, "about_tab", None),
        ):
            if tab is not None and hasattr(tab, "apply_detailed_descriptions"):
                tab.apply_detailed_descriptions(enabled)

    def _subscribe_events(self) -> None:
        if self.event_bus is None:
            return

        def handle_current_device(event: CurrentDeviceChangedEvent) -> None:
            self._signal_bridge.current_device_changed.emit(event.device)

        def handle_op_started(event: OperationStartedEvent) -> None:
            self._signal_bridge.operation_started.emit(
                event.operation.id, event.operation.type, event.operation.message
            )

        def handle_op_progress(event: OperationProgressEvent) -> None:
            self._signal_bridge.operation_progress.emit(
                event.operation_id, event.progress, event.message
            )

        def handle_op_completed(event: OperationCompletedEvent) -> None:
            self._signal_bridge.operation_completed.emit(event.operation_id, event.result)

        def handle_op_failed(event: OperationFailedEvent) -> None:
            self._signal_bridge.operation_failed.emit(event.operation_id, event.error)

        def handle_op_cancelled(event: OperationCancelledEvent) -> None:
            self._signal_bridge.operation_cancelled.emit(event.operation_id)

        def handle_settings_changed(event: SettingsChangedEvent) -> None:
            self._signal_bridge.settings_changed.emit(event.value)

        self._subscriptions.subscribe(CurrentDeviceChangedEvent, handle_current_device)
        self._subscriptions.subscribe(OperationStartedEvent, handle_op_started)
        self._subscriptions.subscribe(OperationProgressEvent, handle_op_progress)
        self._subscriptions.subscribe(OperationCompletedEvent, handle_op_completed)
        self._subscriptions.subscribe(OperationFailedEvent, handle_op_failed)
        self._subscriptions.subscribe(OperationCancelledEvent, handle_op_cancelled)
        self._subscriptions.subscribe(SettingsChangedEvent, handle_settings_changed)

    def _on_current_device_changed(self, device: Device | None) -> None:
        if device is None:
            self.status_bar.showMessage(_("Ready - No active device"))
        else:
            self.status_bar.showMessage(
                _("Active Device: {serial} [{state}]").format(
                    serial=device.serial, state=device_state_label(device.state)
                )
            )

    def _is_quiet_operation(self, op_id: str) -> bool:
        if self.operation_manager is None:
            return False
        operation = self.operation_manager.get_operation(op_id)
        return operation is not None and operation.type in QUIET_OPERATION_TYPES

    def _is_bridge_install(self, op_id: str) -> bool:
        """No tab shows the companion app installation, so the status bar announces it."""
        operation = self.operation_manager.get_operation(op_id) if self.operation_manager else None
        return operation is not None and operation.type == OP_INSTALL_BRIDGE

    def _report_outcome(self, op_id: str, message: str) -> None:
        """Show an operation outcome; announce it if the user left the originating tab."""
        origin = self._operation_origin_tabs.pop(op_id, None)
        moved_away = origin is not None and origin is not self.tabs.currentWidget()
        is_bridge = self._is_bridge_install(op_id)
        announce(self.status_bar, message, alert=moved_away or is_bridge, assertive=is_bridge)

    def _on_operation_started(self, op_id: str, op_type: str, message: str) -> None:
        if op_type in QUIET_OPERATION_TYPES:
            return
        self._operation_origin_tabs[op_id] = self.tabs.currentWidget()
        self.status_bar.showMessage(
            message or _("Operation in progress: {op_type}...").format(op_type=op_type)
        )

    def _on_operation_progress(
        self,
        op_id: str,
        progress: int | None,
        message: str,
    ) -> None:
        if self._is_quiet_operation(op_id):
            return
        if progress is not None:
            msg = (
                _("{message} {progress}%").format(message=message, progress=progress)
                if message
                else _("Progress: {progress}%").format(progress=progress)
            )
            self.status_bar.showMessage(msg)
        elif message:
            announce(self.status_bar, message, alert=self._is_bridge_install(op_id))

    def _on_operation_completed(self, op_id: str, result: object = None) -> None:
        if self._is_quiet_operation(op_id):
            return
        if isinstance(result, OperationResult):
            if not result.success:
                err = result.error_message or _("Unknown error")
                self._report_outcome(op_id, _("Operation failed: {error}").format(error=err))
                return
            if isinstance(result.data, str) and result.data:
                self._report_outcome(op_id, result.data)
                return
        self._report_outcome(op_id, _("Operation completed successfully."))

    def _on_operation_failed(self, op_id: str, error: str) -> None:
        self._report_outcome(op_id, _("Operation failed: {error}").format(error=error))

    def _on_operation_cancelled(self, op_id: str) -> None:
        self._report_outcome(op_id, _("Operation cancelled."))

    def _on_settings_changed(self, value: object) -> None:
        if isinstance(value, AppSettings):
            self.apply_detailed_descriptions(value.enable_detailed_accessible_descriptions)
            apply_theme(value.theme)
            # The companion app dialog can change this setting too.
            self.settings_tab.offer_bridge_check.setChecked(value.offer_bridge_install)

    def _get_current_language(self) -> str:
        """Resolve current application language code."""
        if self.settings_manager is not None:
            return self.settings_manager.get_settings().language or "en"
        return "en"

    def _open_user_guide(self) -> None:
        """Open localized User Guide HTML in default web browser (F1)."""
        logger.info("F1 shortcut pressed: opening User Guide")
        open_documentation("user_guide", language=self._get_current_language(), parent=self)

    def _open_whats_new(self) -> None:
        """Open localized What's New HTML in default web browser (F2)."""
        logger.info("F2 shortcut pressed: opening What's New")
        open_documentation("whats_new", language=self._get_current_language(), parent=self)

    def check_for_updates(self, silent: bool = False) -> None:
        """Check for updates asynchronously (F3 / Startup).

        Args:
            silent: If True, only prompts when an update is available;
                    stays silent on errors or when already up-to-date.
        """
        if self._update_checker is not None and self._update_checker.isRunning():
            if not silent:
                self.status_bar.showMessage(_("Update check already in progress..."))
            return

        if not silent:
            self.status_bar.showMessage(_("Checking for updates..."))

        self._update_checker = UpdateChecker(
            current_version=__version__,
            current_language=self._get_current_language(),
        )

        def on_update_available(info: UpdateInfo) -> None:
            msg = _("A new version is available: v{version}").format(version=info.version)
            self.status_bar.showMessage(msg)
            dialog = UpdateDialog(info, parent=self)
            dialog.exec()

        def on_no_update() -> None:
            msg = _("A11yAdbUI is up to date (version {version}).").format(version=__version__)
            if not silent:
                self.status_bar.showMessage(msg)
                QMessageBox.information(self, _("Check for Updates"), msg)

        def on_error(err: str) -> None:
            if not silent:
                self.status_bar.showMessage(err)
                QMessageBox.warning(self, _("Update Check Failed"), err)

        self._update_checker.update_available.connect(on_update_available)
        self._update_checker.no_update.connect(on_no_update)
        self._update_checker.error_occurred.connect(on_error)
        self._update_checker.start()

    def dispose(self) -> None:
        """Unsubscribe the window's and every tab's EventBus handlers."""
        self._startup_update_timer.stop()
        if self.bridge_setup is not None:
            self.bridge_setup.dispose()
        if self._update_checker is not None and self._update_checker.isRunning():
            self._update_checker.wait(1000)
        for tab in (
            self.devices_tab,
            self.apps_tab,
            self.shell_tab,
            self.logcat_tab,
            self.screen_tab,
            self.about_tab,
        ):
            tab.dispose()
        self._subscriptions.unsubscribe_all()

    def set_shutdown_callback(self, callback: Callable[[], None] | None) -> None:
        """Set or update the shutdown callback invoked on window closure."""
        self._shutdown_callback = callback

    def closeEvent(self, event: QCloseEvent) -> None:
        """Handle window close event by invoking graceful application shutdown."""
        logger.info("MainWindow closeEvent received")
        if self._shutdown_callback is not None:
            try:
                self._shutdown_callback()
            except Exception as e:
                logger.warning("Exception during shutdown callback: %s", e)
        self.dispose()
        super().closeEvent(event)

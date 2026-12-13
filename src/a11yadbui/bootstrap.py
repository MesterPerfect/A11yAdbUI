"""Application bootstrap and composition root."""

import dataclasses
import logging
import os
import platform
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtWidgets import QApplication

from a11yadbui.application.managers.bridge_manager import BridgeManager
from a11yadbui.application.managers.command_manager import CommandManager
from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.logcat_manager import LogcatManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.application.managers.screen_manager import ScreenManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.command_history import CommandHistory
from a11yadbui.application.services.device_monitor import DeviceMonitor
from a11yadbui.application.services.language_service import LanguageService
from a11yadbui.core.enums.settings_enums import AdbShutdownMode
from a11yadbui.core.events.event import SettingsChangedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbClient, ProcessRunner
from a11yadbui.core.interfaces.adb_resolver import AdbResolver
from a11yadbui.core.interfaces.settings_repository import SettingsRepository
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.adb.adb_client import StandardAdbClient, is_adb_server_running
from a11yadbui.infrastructure.adb.adb_resolver import DefaultAdbResolver
from a11yadbui.infrastructure.adb.subprocess_transport import SubprocessAdbTransport
from a11yadbui.infrastructure.bridge import (
    DiskIconCache,
    SocketBridgeConnector,
    find_bundled_bridge,
)
from a11yadbui.infrastructure.logging.logger_config import (
    get_default_log_file,
    set_logging_level,
    setup_logging,
    shutdown_logging,
)
from a11yadbui.infrastructure.processes.subprocess_runner import SubprocessProcessRunner
from a11yadbui.infrastructure.settings.json_settings_repository import (
    JsonSettingsRepository,
    get_default_settings_path,
)
from a11yadbui.presentation.accessibility.mnemonics import enable_keyboard_mnemonics
from a11yadbui.presentation.theme import apply_theme
from a11yadbui.presentation.windows.main_window import MainWindow

logger = logging.getLogger(__name__)


@dataclass
class AppContext:
    """Holds references to the application core infrastructure and UI."""

    state: ApplicationState
    event_bus: EventBus
    device_manager: DeviceManager
    device_monitor: DeviceMonitor
    operation_manager: OperationManager
    package_manager: PackageManager
    screen_manager: ScreenManager
    command_manager: CommandManager
    logcat_manager: LogcatManager
    settings_manager: SettingsManager
    language_service: LanguageService
    adb_client: AdbClient
    process_runner: ProcessRunner
    main_window: MainWindow
    qapp: QApplication
    adb_server_probe: Callable[[], bool] = is_adb_server_running
    _adb_server_existed_on_startup: bool = False
    _is_shutdown: bool = False
    _shutdown_lock: threading.Lock = field(default_factory=threading.Lock)

    def _maybe_kill_adb_server(self) -> None:
        """Stop the background ADB server if policy and server ownership warrant it."""
        mode = self.settings_manager.get_settings().adb_shutdown_mode
        if mode == AdbShutdownMode.NEVER:
            logger.debug("Skipping ADB server shutdown (mode=never)")
            return
        if mode == AdbShutdownMode.AUTO and self._adb_server_existed_on_startup:
            logger.debug(
                "Skipping ADB server shutdown (mode=auto, server was running before startup)"
            )
            return
        if not self.adb_server_probe():
            logger.debug("Skipping ADB server shutdown (no ADB server listening)")
            return
        if hasattr(self.adb_client, "kill_server"):
            logger.info("Stopping ADB server daemon (mode=%s)", mode.value)
            self.adb_client.kill_server()

    def shutdown(self, timeout: float = 3.0) -> None:
        """Gracefully shut down all application services, active operations, and processes."""
        with self._shutdown_lock:
            if self._is_shutdown:
                return
            self._is_shutdown = True

        logger.info("Application shutdown initiated")

        # 1. Stop background device monitoring
        try:
            logger.debug("Stopping device monitor")
            self.device_monitor.stop(timeout=1.0)
        except Exception as e:
            logger.warning("Error stopping device monitor: %s", e)

        # 2. Stop streaming logcat operations and join worker
        try:
            logger.debug("Shutting down logcat manager")
            self.logcat_manager.shutdown(timeout=1.0)
        except Exception as e:
            logger.warning("Error shutting down logcat manager: %s", e)

        # 3. Cancel all active operations and join running workers
        try:
            logger.debug("Shutting down operation manager")
            self.operation_manager.shutdown(timeout=1.0)
        except Exception as e:
            logger.warning("Error shutting down operation manager: %s", e)

        # 4. Stop any active screen recordings
        try:
            logger.debug("Shutting down screen manager")
            self.screen_manager.shutdown()
        except Exception as e:
            logger.warning("Error shutting down screen manager: %s", e)

        # 5. Stop ADB server daemon when appropriate (before closing transport/runner)
        try:
            self._maybe_kill_adb_server()
        except Exception as e:
            logger.warning("Error stopping ADB server: %s", e)

        # 6. Close ADB client and transport
        try:
            if hasattr(self.adb_client, "close"):
                logger.debug("Closing ADB client")
                self.adb_client.close()
        except Exception as e:
            logger.warning("Error closing ADB client: %s", e)

        # 7. Terminate any remaining child processes owned by ProcessRunner
        try:
            if hasattr(self.process_runner, "close"):
                logger.debug("Closing ProcessRunner")
                self.process_runner.close()
        except Exception as e:
            logger.warning("Error closing ProcessRunner: %s", e)

        logger.info("Application shutdown complete")
        shutdown_logging()


def create_app(
    args: Sequence[str] | None = None,
    adb_client: AdbClient | None = None,
    process_runner: ProcessRunner | None = None,
    adb_resolver: AdbResolver | None = None,
    settings_repository: SettingsRepository | None = None,
    command_history_file: Path | None = None,
    adb_server_probe: Callable[[], bool] | None = None,
) -> AppContext:
    """Create and assemble the application components (Composition Root)."""
    # 0. Initialize Settings Repository & Diagnostic Logging
    if settings_repository is None:
        settings_repository = JsonSettingsRepository()
    initial_settings = settings_repository.load()

    setup_logging(level=initial_settings.logging_level)
    logger.info("=" * 60)
    logger.info("A11yAdbUI starting up")
    logger.info("Python: %s (%s)", sys.version.replace("\n", " "), platform.architecture()[0])
    logger.info("Platform: %s %s (%s)", platform.system(), platform.release(), platform.version())
    logger.info("Log file: %s", get_default_log_file())
    logger.info("Logging level: %s", initial_settings.logging_level.value.upper())
    logger.info("=" * 60)

    # 1. Initialize Core
    state = ApplicationState()
    event_bus = EventBus()

    probe = adb_server_probe or is_adb_server_running
    try:
        adb_server_existed = bool(probe())
    except Exception:
        adb_server_existed = False
    logger.debug("Pre-existing ADB server detected on startup: %s", adb_server_existed)

    # Subscribe for dynamic runtime logging level updates
    def _on_settings_changed_for_logging(event: SettingsChangedEvent) -> None:
        if isinstance(event.value, AppSettings):
            set_logging_level(event.value.logging_level)

    event_bus.subscribe(SettingsChangedEvent, _on_settings_changed_for_logging)

    # 2. Initialize Infrastructure
    if process_runner is None:
        process_runner = SubprocessProcessRunner()
    bundled_dirs = [Path(sys.executable).parent]
    repo_root = Path(__file__).resolve().parent.parent.parent
    if repo_root not in bundled_dirs and repo_root.is_dir():
        bundled_dirs.append(repo_root)
    if adb_resolver is None:
        adb_resolver = DefaultAdbResolver(bundled_search_dirs=bundled_dirs)

    if adb_client is None:
        transport = SubprocessAdbTransport(process_runner, adb_resolver)
        adb_client = StandardAdbClient(transport)

    # 3. Initialize Application Managers & Services
    language_service = LanguageService()
    settings_manager = SettingsManager(
        repository=settings_repository,
        adb_resolver=adb_resolver,
        process_runner=process_runner,
        event_bus=event_bus,
        state=state,
    )

    # Reconcile saved language setting against discovered installed languages
    available_languages = language_service.discover_languages()
    current_settings = settings_manager.get_settings()
    effective_lang = language_service.resolve_effective_language(
        current_settings.language, available_languages
    )
    language_service.load_language(effective_lang.code)
    if effective_lang.code != current_settings.language:
        # dataclasses.replace keeps every other field, including ones added later.
        reconciled = dataclasses.replace(current_settings, language=effective_lang.code)
        settings_manager.save_settings(reconciled)

    device_manager = DeviceManager(
        adb_client=adb_client,
        event_bus=event_bus,
        state=state,
    )
    device_monitor = DeviceMonitor(device_manager=device_manager)
    operation_manager = OperationManager(
        event_bus=event_bus,
        state=state,
    )
    icon_cache = DiskIconCache(get_default_settings_path().parent / "icon_cache")
    icon_cache.prune()
    bridge_manager = BridgeManager(
        adb_client=adb_client,
        connector=SocketBridgeConnector(),
        icon_cache=icon_cache,
        bundled=find_bundled_bridge(bundled_dirs),
    )
    package_manager = PackageManager(
        adb_client=adb_client,
        operation_manager=operation_manager,
        event_bus=event_bus,
        state=state,
        bridge_manager=bridge_manager,
    )
    screen_manager = ScreenManager(
        adb_client=adb_client,
        operation_manager=operation_manager,
        event_bus=event_bus,
        state=state,
    )
    command_manager = CommandManager(
        adb_client=adb_client,
        operation_manager=operation_manager,
        event_bus=event_bus,
        state=state,
    )
    logcat_manager = LogcatManager(
        adb_client=adb_client,
        operation_manager=operation_manager,
        event_bus=event_bus,
        state=state,
    )

    # 4. Initialize Qt Application
    # Alt+letter shortcuts must be enabled before any widget is created (macOS).
    enable_keyboard_mnemonics()
    app = QApplication.instance()
    if app is None:
        qapp = QApplication(list(args) if args is not None else sys.argv)
    elif isinstance(app, QApplication):
        qapp = app
    else:
        raise RuntimeError("Incompatible QCoreApplication instance is already running.")
    qapp.setApplicationName("A11yAdbUI")
    apply_theme(settings_manager.get_settings().theme, qapp)

    # Shell command history lives next to the settings file (removed together with
    # the settings by the uninstaller's "remove user data" option).
    if command_history_file is None:
        command_history_file = get_default_settings_path().parent / "command_history.json"
    command_history = CommandHistory(persistence_file=command_history_file)

    # 5. Initialize Presentation
    main_window = MainWindow(
        device_manager=device_manager,
        operation_manager=operation_manager,
        package_manager=package_manager,
        screen_manager=screen_manager,
        command_manager=command_manager,
        logcat_manager=logcat_manager,
        settings_manager=settings_manager,
        language_service=language_service,
        adb_client=adb_client,
        adb_resolver=adb_resolver,
        event_bus=event_bus,
        command_history=command_history,
    )

    context = AppContext(
        state=state,
        event_bus=event_bus,
        device_manager=device_manager,
        device_monitor=device_monitor,
        operation_manager=operation_manager,
        package_manager=package_manager,
        screen_manager=screen_manager,
        command_manager=command_manager,
        logcat_manager=logcat_manager,
        settings_manager=settings_manager,
        language_service=language_service,
        adb_client=adb_client,
        process_runner=process_runner,
        main_window=main_window,
        qapp=qapp,
        adb_server_probe=probe,
        _adb_server_existed_on_startup=adb_server_existed,
    )

    # Wire graceful shutdown callback to main window
    main_window.set_shutdown_callback(context.shutdown)

    return context


def bootstrap(args: Sequence[str] | None = None) -> int:
    """Bootstrap and start the graphical application."""
    context = create_app(args)
    context.device_monitor.start()
    context.qapp.aboutToQuit.connect(context.shutdown)
    context.main_window.show()

    # Support non-interactive smoke testing and controlled lifecycle validation
    exit_after = os.environ.get("A11YADBUI_EXIT_AFTER_MS")
    if exit_after is not None:
        try:
            delay_ms = int(exit_after)
            from PySide6.QtCore import QTimer

            QTimer.singleShot(delay_ms, context.qapp.quit)
        except ValueError:
            pass

    try:
        return int(context.qapp.exec())
    finally:
        context.shutdown()

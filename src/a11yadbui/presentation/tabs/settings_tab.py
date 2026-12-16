"""Settings tab providing accessible application preferences and ADB provider configuration."""

import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from a11yadbui import __version__
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.application.services.language_service import LanguageService
from a11yadbui.core.enums.settings_enums import (
    AdbProviderType,
    AdbShutdownMode,
    LoggingLevel,
    ThemeMode,
)
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.models.settings import AppSettings
from a11yadbui.core.models.update_info import UpdateInfo
from a11yadbui.core.operations.operation_result import OperationError, OperationResult
from a11yadbui.infrastructure.updates.update_checker import UpdateChecker
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import (
    FocusKeeper,
    announce,
    apply_accessible_descriptions,
)
from a11yadbui.presentation.dialogs.confirmation_dialog import ConfirmationDialog
from a11yadbui.presentation.dialogs.update_dialog import UpdateDialog
from a11yadbui.presentation.helpers.background import OP_ADB_PATH_TEST, run_in_background

logger = logging.getLogger(__name__)


def _detached_process_options(platform: str | None = None) -> dict[str, Any]:
    """Return Popen options that detach the restarted instance from this process.

    On Windows the new instance gets its own process group without a console. On
    Linux and macOS it starts a new session, so closing the terminal that launched
    the old instance (or a Ctrl+C sent to it) does not also kill the new one.
    """
    current = platform if platform is not None else sys.platform
    if current == "win32":
        # getattr keeps type checking happy when it runs for Linux or macOS.
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": detached | new_group}
    return {"start_new_session": True}


def restart_application() -> bool:
    """Spawn a new instance of the application and terminate the current one.

    Returns False (and keeps the current instance running) if the new instance could not
    be started.
    """
    if getattr(sys, "frozen", False):
        args = [sys.executable, *sys.argv[1:]]
    else:
        args = [sys.executable, *sys.argv]

    try:
        subprocess.Popen(args, close_fds=True, **_detached_process_options())
    except Exception:
        logger.exception("Failed to start a new A11yAdbUI instance for restart")
        QMessageBox.critical(
            QApplication.activeWindow(),
            _("Restart Failed"),
            _(
                "A11yAdbUI could not be restarted automatically. "
                "Please close and reopen the application to apply the changes."
            ),
        )
        return False

    qapp = QApplication.instance()
    if qapp is not None:
        qapp.quit()
    return True


class SettingsTabSignalBridge(QObject):
    """Bridge for cross-thread signals in SettingsTab."""

    adb_test_completed = Signal(bool, str)


class SettingsTab(QWidget):
    """Tab providing application preferences and ADB path configuration."""

    def __init__(
        self,
        settings_manager: SettingsManager | None = None,
        language_service: LanguageService | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        restart_callback: Callable[[], bool | None] | None = None,
        parent: QWidget | None = None,
        operation_manager: OperationManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_manager = settings_manager
        self.operation_manager = operation_manager
        self.language_service = (
            language_service if language_service is not None else LanguageService()
        )
        self.event_bus = event_bus
        self._restart_callback = restart_callback or restart_application

        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif self.settings_manager is not None:
            self._enable_detailed_descriptions = (
                self.settings_manager.get_settings().enable_detailed_accessible_descriptions
            )
        else:
            self._enable_detailed_descriptions = False

        self.setAccessibleName(_("Settings Tab"))
        self._update_checker: UpdateChecker | None = None

        self._signal_bridge = SettingsTabSignalBridge()
        self._signal_bridge.adb_test_completed.connect(self._on_adb_test_completed)

        self._init_ui()
        self.load_settings()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Scrollable container for smaller screens / large font scaling
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content_widget = QWidget(scroll)
        layout = QVBoxLayout(content_widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # --- ADB Provider Group ---
        self.provider_group = QGroupBox(_("ADB Provider (requires restart)"), content_widget)
        self.provider_group.setAccessibleName(_("ADB Provider configuration, requires restart"))
        provider_layout = QVBoxLayout(self.provider_group)
        provider_layout.setSpacing(8)

        self.provider_btn_group = QButtonGroup(self)
        self.bundled_radio = QRadioButton(_("Bundled / S&ystem PATH"), self.provider_group)
        self.bundled_radio.setChecked(True)
        self.bundled_radio.toggled.connect(self._on_provider_changed)
        self.provider_btn_group.addButton(self.bundled_radio)
        provider_layout.addWidget(self.bundled_radio)

        self.custom_radio = QRadioButton(_("Custom E&xecutable"), self.provider_group)
        self.provider_btn_group.addButton(self.custom_radio)
        provider_layout.addWidget(self.custom_radio)

        # Custom path row
        path_layout = QHBoxLayout()
        self.custom_path_label = QLabel(
            _("ADB Executable &Path (requires restart):"), self.provider_group
        )
        self.custom_path_edit = QLineEdit(self.provider_group)
        self.custom_path_edit.setAccessibleName(_("Custom ADB Executable Path, requires restart"))
        self.custom_path_label.setBuddy(self.custom_path_edit)

        self.browse_adb_btn = QPushButton(_("Browse ADB..."), self.provider_group)
        self.browse_adb_btn.setAccessibleName(_("Browse for ADB executable"))
        self.browse_adb_btn.clicked.connect(self._on_browse_adb)

        self.test_adb_btn = QPushButton(_("&Test ADB"), self.provider_group)
        self.test_adb_btn.setAccessibleName(_("Test ADB Executable"))
        self.test_adb_btn.clicked.connect(self._on_test_adb)

        path_layout.addWidget(self.custom_path_label)
        path_layout.addWidget(self.custom_path_edit)
        path_layout.addWidget(self.browse_adb_btn)
        path_layout.addWidget(self.test_adb_btn)
        provider_layout.addLayout(path_layout)

        # ADB server shutdown behavior row
        adb_shutdown_layout = QHBoxLayout()
        self.adb_shutdown_label = QLabel(_("Stop ADB server on exit:"), self.provider_group)
        self.adb_shutdown_combo = QComboBox(self.provider_group)
        self.adb_shutdown_combo.setAccessibleName(_("Stop ADB server on exit"))
        self.adb_shutdown_combo.addItem(
            _("Automatic (only if started by A11yAdbUI)"), AdbShutdownMode.AUTO.value
        )
        self.adb_shutdown_combo.addItem(
            _("Always stop ADB server on exit"), AdbShutdownMode.ALWAYS.value
        )
        self.adb_shutdown_combo.addItem(
            _("Never stop ADB server on exit"), AdbShutdownMode.NEVER.value
        )
        self.adb_shutdown_label.setBuddy(self.adb_shutdown_combo)
        adb_shutdown_layout.addWidget(self.adb_shutdown_label)
        adb_shutdown_layout.addWidget(self.adb_shutdown_combo)
        adb_shutdown_layout.addStretch()
        provider_layout.addLayout(adb_shutdown_layout)

        layout.addWidget(self.provider_group)

        # --- General Preferences Group ---
        prefs_group = QGroupBox(_("General Preferences"), content_widget)
        prefs_group.setAccessibleName(_("General Application Preferences"))
        prefs_layout = QVBoxLayout(prefs_group)
        prefs_layout.setSpacing(8)

        # Language row
        lang_layout = QHBoxLayout()
        self.lang_label = QLabel(_("Lang&uage (requires restart):"), prefs_group)
        self.language_combo = QComboBox(prefs_group)
        self.language_combo.setAccessibleName(_("Application Language, requires restart"))
        self._populate_language_combo()
        self.lang_label.setBuddy(self.language_combo)
        lang_layout.addWidget(self.lang_label)
        lang_layout.addWidget(self.language_combo)
        lang_layout.addStretch()
        prefs_layout.addLayout(lang_layout)

        # Theme row
        theme_layout = QHBoxLayout()
        self.theme_label = QLabel(_("T&heme:"), prefs_group)
        self.theme_combo = QComboBox(prefs_group)
        self.theme_combo.setAccessibleName(_("Application Theme"))
        self.theme_combo.addItem(_("System Default"), ThemeMode.SYSTEM.value)
        self.theme_combo.addItem(_("Light"), ThemeMode.LIGHT.value)
        self.theme_combo.addItem(_("Dark"), ThemeMode.DARK.value)
        self.theme_combo.addItem(_("High Contrast"), ThemeMode.HIGH_CONTRAST.value)
        dark_idx = self.theme_combo.findData(ThemeMode.DARK.value)
        if dark_idx >= 0:
            self.theme_combo.setCurrentIndex(dark_idx)
        self.theme_label.setBuddy(self.theme_combo)
        theme_layout.addWidget(self.theme_label)
        theme_layout.addWidget(self.theme_combo)
        theme_layout.addStretch()
        prefs_layout.addLayout(theme_layout)

        # Screenshot save directory row
        screenshot_dir_layout = QHBoxLayout()
        self.screenshot_dir_label = QLabel(_("Screenshot &Folder:"), prefs_group)
        self.screenshot_dir_edit = QLineEdit(prefs_group)
        self.screenshot_dir_edit.setAccessibleName(_("Screenshot Save Folder"))
        self.screenshot_dir_edit.setPlaceholderText(_("Default: Pictures"))
        self.screenshot_dir_label.setBuddy(self.screenshot_dir_edit)

        self.browse_screenshot_btn = QPushButton(_("Browse Screensh&ots..."), prefs_group)
        self.browse_screenshot_btn.setAccessibleName(_("Browse Screenshot Save Folder"))
        self.browse_screenshot_btn.setAccessibleDescription(
            _("Select folder for saved screenshots.")
        )
        self.browse_screenshot_btn.clicked.connect(self._on_browse_screenshot_dir)

        screenshot_dir_layout.addWidget(self.screenshot_dir_label)
        screenshot_dir_layout.addWidget(self.screenshot_dir_edit)
        screenshot_dir_layout.addWidget(self.browse_screenshot_btn)
        prefs_layout.addLayout(screenshot_dir_layout)

        # Recording save directory row
        recording_dir_layout = QHBoxLayout()
        self.recording_dir_label = QLabel(_("Recordin&g Folder:"), prefs_group)
        self.recording_dir_edit = QLineEdit(prefs_group)
        self.recording_dir_edit.setAccessibleName(_("Recording Save Folder"))
        self.recording_dir_edit.setPlaceholderText(_("Default: Videos"))
        self.recording_dir_label.setBuddy(self.recording_dir_edit)

        self.browse_recording_btn = QPushButton(_("Browse Recordings..."), prefs_group)
        self.browse_recording_btn.setAccessibleName(_("Browse Recording Save Folder"))
        self.browse_recording_btn.clicked.connect(self._on_browse_recording_dir)

        recording_dir_layout.addWidget(self.recording_dir_label)
        recording_dir_layout.addWidget(self.recording_dir_edit)
        recording_dir_layout.addWidget(self.browse_recording_btn)
        prefs_layout.addLayout(recording_dir_layout)

        # Default save directory row (General fallback)
        save_dir_layout = QHBoxLayout()
        self.save_dir_label = QLabel(_("General Save D&irectory:"), prefs_group)
        self.save_dir_edit = QLineEdit(prefs_group)
        self.save_dir_edit.setAccessibleName(_("General Save Directory"))
        self.save_dir_edit.setPlaceholderText(_("Default: Documents/A11yAdbUI"))
        self.save_dir_label.setBuddy(self.save_dir_edit)

        self.browse_save_dir_btn = QPushButton(_("Browse Folder..."), prefs_group)
        self.browse_save_dir_btn.setAccessibleName(_("Browse General Save Directory"))
        self.browse_save_dir_btn.clicked.connect(self._on_browse_save_dir)

        save_dir_layout.addWidget(self.save_dir_label)
        save_dir_layout.addWidget(self.save_dir_edit)
        save_dir_layout.addWidget(self.browse_save_dir_btn)
        prefs_layout.addLayout(save_dir_layout)

        # Confirm destructive actions checkbox
        self.confirm_destructive_check = QCheckBox(
            _("Confir&m destructive actions (e.g. app uninstall, device reboot)"), prefs_group
        )
        self.confirm_destructive_check.setChecked(True)
        prefs_layout.addWidget(self.confirm_destructive_check)

        # Enable detailed accessible descriptions checkbox
        self.detailed_descriptions_check = QCheckBox(
            _("Enable detailed accessible descriptions (re&quires restart)"), prefs_group
        )
        self.detailed_descriptions_check.setAccessibleName(
            _("Enable detailed accessible descriptions, requires restart")
        )
        self.detailed_descriptions_check.setChecked(False)
        prefs_layout.addWidget(self.detailed_descriptions_check)

        # Offer to install the companion app on connected devices
        self.offer_bridge_check = QCheckBox(
            _("Offer to install the companion app on connected devices"), prefs_group
        )
        self.offer_bridge_check.setChecked(True)
        prefs_layout.addWidget(self.offer_bridge_check)

        # Logcat buffer size row
        logcat_layout = QHBoxLayout()
        self.logcat_buffer_label = QLabel(_("Buffer Si&ze (lines):"), prefs_group)
        self.logcat_buffer_spin = QSpinBox(prefs_group)
        self.logcat_buffer_spin.setAccessibleName(_("Logcat Buffer Capacity"))
        self.logcat_buffer_spin.setRange(1000, 200000)
        self.logcat_buffer_spin.setSingleStep(1000)
        self.logcat_buffer_spin.setValue(10000)
        self.logcat_buffer_label.setBuddy(self.logcat_buffer_spin)

        logcat_layout.addWidget(self.logcat_buffer_label)
        logcat_layout.addWidget(self.logcat_buffer_spin)
        logcat_layout.addStretch()
        prefs_layout.addLayout(logcat_layout)

        # Logging Level row
        logging_layout = QHBoxLayout()
        self.logging_level_label = QLabel(_("Loggi&ng Level:"), prefs_group)
        self.logging_level_combo = QComboBox(prefs_group)
        self.logging_level_combo.setAccessibleName(_("Logging Level"))
        self.logging_level_combo.addItem(_("Error"), LoggingLevel.ERROR.value)
        self.logging_level_combo.addItem(_("Warning"), LoggingLevel.WARNING.value)
        self.logging_level_combo.addItem(_("Info"), LoggingLevel.INFO.value)
        self.logging_level_combo.addItem(_("Debug"), LoggingLevel.DEBUG.value)
        info_idx = self.logging_level_combo.findData(LoggingLevel.INFO.value)
        if info_idx >= 0:
            self.logging_level_combo.setCurrentIndex(info_idx)
        self.logging_level_label.setBuddy(self.logging_level_combo)

        logging_layout.addWidget(self.logging_level_label)
        logging_layout.addWidget(self.logging_level_combo)
        logging_layout.addStretch()
        prefs_layout.addLayout(logging_layout)

        layout.addWidget(prefs_group)

        # --- Updates Group ---
        self.updates_group = QGroupBox(_("Software Updates"), content_widget)
        self.updates_group.setAccessibleName(_("Software Updates"))
        updates_layout = QVBoxLayout(self.updates_group)
        updates_layout.setSpacing(8)

        self.check_updates_startup_check = QCheckBox(
            _("Chec&k for updates automatically on startup"), self.updates_group
        )
        self.check_updates_startup_check.setChecked(True)
        updates_layout.addWidget(self.check_updates_startup_check)

        update_btn_layout = QHBoxLayout()
        self.check_updates_btn = QPushButton(_("Check for Updates No&w (F3)"), self.updates_group)
        self.check_updates_btn.setAccessibleName(_("Check for Updates Now"))
        self.check_updates_btn.clicked.connect(self._on_check_updates_clicked)
        update_btn_layout.addWidget(self.check_updates_btn)
        update_btn_layout.addStretch()
        updates_layout.addLayout(update_btn_layout)

        self.updates_status_label = QLabel("", self.updates_group)
        self.updates_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.updates_status_label.setAccessibleName(_("Update Status"))
        self.updates_status_label.setWordWrap(True)
        updates_layout.addWidget(self.updates_status_label)

        layout.addWidget(self.updates_group)

        # --- Action Buttons Row ---
        actions_layout = QHBoxLayout()
        self.save_btn = QPushButton(_("Sa&ve Settings"), content_widget)
        self.save_btn.setAccessibleName(_("Save Settings"))
        self.save_btn.clicked.connect(self._on_save_settings)

        self.reset_btn = QPushButton(_("&Reset to Defaults"), content_widget)
        self.reset_btn.setAccessibleName(_("Reset to Defaults"))
        self.reset_btn.clicked.connect(self._on_reset_defaults)

        actions_layout.addWidget(self.save_btn)
        actions_layout.addWidget(self.reset_btn)
        actions_layout.addStretch()
        layout.addLayout(actions_layout)

        # --- Status Label ---
        self.status_label = QLabel("", content_widget)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Settings Status"))
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self._focus_keeper = FocusKeeper(self.status_label)

        layout.addStretch()

        scroll.setWidget(content_widget)
        main_layout.addWidget(scroll)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)
        self._update_provider_fields_state()

    def _populate_language_combo(self) -> None:
        """Populate language combo box dynamically from discovered language packages."""
        self.language_combo.clear()
        languages = self.language_service.discover_languages()
        for lang in languages:
            self.language_combo.addItem(lang.display_name, lang.code)

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for SettingsTab controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _("Configure application preferences, theme, language, and ADB provider."),
            self.provider_group: _(
                "Select whether to use the bundled ADB executable or a custom ADB binary. "
                "Changing the ADB provider requires application restart to take effect."
            ),
            self.bundled_radio: _(
                "Use bundled Android platform tools or adb found in system PATH."
            ),
            self.custom_radio: _("Use a custom user-specified ADB binary on disk."),
            self.custom_path_edit: _(
                "Full path to the custom adb.exe or adb binary on disk. "
                "Changing the ADB path requires application restart to take effect."
            ),
            self.browse_adb_btn: _("Open file dialog to locate custom ADB binary."),
            self.test_adb_btn: _("Verify the selected ADB executable by checking its version."),
            self.adb_shutdown_combo: _(
                "Choose whether A11yAdbUI stops the background ADB server when closing."
            ),
            self.language_combo: _(
                "Select application user interface language. "
                "Changing language requires application restart to take effect."
            ),
            self.browse_screenshot_btn: _("Select folder for saved screenshots."),
            self.browse_recording_btn: _("Select folder for saved screen recordings."),
            self.browse_save_dir_btn: _("Select default general folder for application files."),
            self.confirm_destructive_check: _(
                "Prompt for confirmation before performing irreversible operations."
            ),
            self.detailed_descriptions_check: _(
                "When enabled, buttons and inputs provide extended guidance "
                "descriptions for screen readers. Requires application restart."
            ),
            self.offer_bridge_check: _(
                "The companion app lets A11yAdbUI show real application names and icons."
            ),
            self.logcat_buffer_spin: _("Maximum number of Logcat entries kept in memory."),
            self.logging_level_combo: _(
                "Select diagnostic logging verbosity level. "
                "Info is recommended for daily use; Debug provides full diagnostic traces."
            ),
            self.save_btn: _("Persist and apply the updated settings."),
            self.reset_btn: _("Restore all settings to their default values."),
            self.status_label: _("Status messages for settings actions."),
            self.updates_group: _("Configure automatic update checks and check for new releases."),
            self.check_updates_startup_check: _(
                "When enabled, the application checks for new releases on startup."
            ),
            self.check_updates_btn: _("Check GitHub for newer versions of A11yAdbUI."),
            self.updates_status_label: _("Displays the status of the update check."),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _update_provider_fields_state(self) -> None:
        """Enable or disable custom ADB path fields based on selected provider."""
        is_custom = self.custom_radio.isChecked()
        self.custom_path_label.setEnabled(is_custom)
        self.custom_path_edit.setEnabled(is_custom)
        self.browse_adb_btn.setEnabled(is_custom)
        self.test_adb_btn.setEnabled(is_custom)

    def _on_provider_changed(self) -> None:
        self._update_provider_fields_state()

    def load_settings(self) -> None:
        """Load settings from SettingsManager and populate UI controls."""
        if self.settings_manager is None:
            return

        settings = self.settings_manager.get_settings()
        self._populate_fields(settings)

    def _populate_fields(self, settings: AppSettings) -> None:
        """Populate UI widgets with values from an AppSettings instance."""
        if settings.adb_provider == AdbProviderType.CUSTOM:
            self.custom_radio.setChecked(True)
        else:
            self.bundled_radio.setChecked(True)

        self.custom_path_edit.setText(settings.custom_adb_path or "")

        shutdown_idx = self.adb_shutdown_combo.findData(settings.adb_shutdown_mode.value)
        if shutdown_idx >= 0:
            self.adb_shutdown_combo.setCurrentIndex(shutdown_idx)

        # Language
        idx = self.language_combo.findData(settings.language)
        if idx >= 0:
            self.language_combo.setCurrentIndex(idx)
        elif self.language_combo.count() > 0:
            self.language_combo.setCurrentIndex(0)

        # Theme
        theme_idx = self.theme_combo.findData(settings.theme.value)
        if theme_idx >= 0:
            self.theme_combo.setCurrentIndex(theme_idx)

        # Save directories
        self.screenshot_dir_edit.setText(settings.screenshot_save_folder or "")
        self.recording_dir_edit.setText(settings.recording_save_folder or "")
        self.save_dir_edit.setText(settings.default_save_folder or "")

        # Checkboxes and spinboxes
        self.confirm_destructive_check.setChecked(settings.confirm_destructive_actions)
        self.detailed_descriptions_check.setChecked(
            settings.enable_detailed_accessible_descriptions
        )
        self.check_updates_startup_check.setChecked(settings.check_for_updates_on_startup)
        self.offer_bridge_check.setChecked(settings.offer_bridge_install)
        self.logcat_buffer_spin.setValue(settings.logcat_buffer_size)

        # Logging level
        log_idx = self.logging_level_combo.findData(settings.logging_level.value)
        if log_idx >= 0:
            self.logging_level_combo.setCurrentIndex(log_idx)

        self._update_provider_fields_state()

    def _on_browse_adb(self) -> None:
        """Open file dialog to pick an ADB executable."""
        file_filter = (
            _("Executable Files (*.exe);;All Files (*)")
            if sys.platform == "win32"
            else _("All Files (*)")
        )
        current = self.custom_path_edit.text().strip()
        start_dir = str(Path(current).parent) if current and Path(current).parent.exists() else ""
        chosen, _filter = QFileDialog.getOpenFileName(
            self,
            _("Select ADB Executable"),
            dir=start_dir,
            filter=file_filter,
        )
        if chosen:
            self.custom_path_edit.setText(chosen)

    def _on_browse_screenshot_dir(self) -> None:
        """Open directory dialog to pick screenshot save folder."""
        current = self.screenshot_dir_edit.text().strip()
        start_dir = current if current and Path(current).exists() else ""
        chosen = QFileDialog.getExistingDirectory(
            self,
            _("Select Screenshot Save Folder"),
            dir=start_dir,
        )
        if chosen:
            self.screenshot_dir_edit.setText(chosen)

    def _on_browse_recording_dir(self) -> None:
        """Open directory dialog to pick screen recording save folder."""
        current = self.recording_dir_edit.text().strip()
        start_dir = current if current and Path(current).exists() else ""
        chosen = QFileDialog.getExistingDirectory(
            self,
            _("Select Recording Save Folder"),
            dir=start_dir,
        )
        if chosen:
            self.recording_dir_edit.setText(chosen)

    def _on_browse_save_dir(self) -> None:
        """Open directory dialog to pick default save folder."""
        current = self.save_dir_edit.text().strip()
        start_dir = current if current and Path(current).exists() else ""
        chosen = QFileDialog.getExistingDirectory(
            self,
            _("Select Default Save Directory"),
            dir=start_dir,
        )
        if chosen:
            self.save_dir_edit.setText(chosen)

    def _on_test_adb(self) -> None:
        """Validate the custom ADB path asynchronously."""
        path = self.custom_path_edit.text().strip()
        if not path:
            self._show_status(_("Please specify an ADB executable path to test."), is_error=True)
            return

        if self.settings_manager is None:
            self._show_status(_("Settings manager unavailable."), is_error=True)
            return

        self._focus_keeper.park([self.test_adb_btn])
        self.test_adb_btn.setEnabled(False)
        self._show_status(_("Testing ADB executable..."), is_error=False)

        settings_manager = self.settings_manager

        def _task() -> OperationResult:
            try:
                success, message = settings_manager.test_adb_path(path)
            except Exception as e:
                self._signal_bridge.adb_test_completed.emit(False, str(e))
                raise
            self._signal_bridge.adb_test_completed.emit(success, message)
            if success:
                return OperationResult(success=True, data=message)
            return OperationResult(success=False, error=OperationError(message=message))

        if not run_in_background(
            self.operation_manager,
            op_type=OP_ADB_PATH_TEST,
            message=_("Testing ADB executable..."),
            task=_task,
        ):
            self._on_adb_test_completed(False, _("An ADB test is already running."))

    def _on_adb_test_completed(self, success: bool, message: str) -> None:
        """Handle completion of ADB executable test."""
        self.test_adb_btn.setEnabled(True)
        self._focus_keeper.restore()
        if success:
            self._show_status(
                _("ADB Test Succeeded: {message}").format(message=message), is_error=False
            )
        else:
            self._show_status(
                _("ADB Test Failed: {message}").format(message=message), is_error=True
            )

    def _prompt_restart(self, is_reset: bool = False) -> bool:
        """Prompt user whether to restart now. Returns True if Yes was chosen."""
        if is_reset:
            msg = _(
                "Resetting settings restored values that require restarting "
                "A11yAdbUI to take effect.\n\n"
                "Would you like to restart the application now?"
            )
        else:
            msg = _(
                "One or more settings you changed require restarting "
                "A11yAdbUI to take effect.\n\n"
                "Would you like to restart the application now?"
            )
        box = QMessageBox(self)
        box.setWindowTitle(_("Restart Required"))
        box.setText(msg)
        box.setIcon(QMessageBox.Icon.Question)
        yes_btn = box.addButton(_("&Restart Now"), QMessageBox.ButtonRole.YesRole)
        no_btn = box.addButton(_("&Later"), QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(yes_btn)
        box.setEscapeButton(no_btn)
        box.exec()
        return box.clickedButton() == yes_btn

    def _on_save_settings(self) -> None:
        """Collect form values, update settings, and persist."""
        if self.settings_manager is None:
            self._show_status(_("Settings manager unavailable."), is_error=True)
            return

        current_saved = self.settings_manager.get_settings()

        provider = (
            AdbProviderType.CUSTOM if self.custom_radio.isChecked() else AdbProviderType.BUNDLED
        )
        custom_path = self.custom_path_edit.text().strip()
        shutdown_data = self.adb_shutdown_combo.currentData()
        shutdown_val = str(shutdown_data) if shutdown_data else AdbShutdownMode.AUTO.value
        try:
            adb_shutdown_mode = AdbShutdownMode(shutdown_val)
        except ValueError:
            adb_shutdown_mode = AdbShutdownMode.AUTO
        lang_data = self.language_combo.currentData()
        lang = str(lang_data) if lang_data else "en"

        theme_data = self.theme_combo.currentData()
        theme_val = str(theme_data) if theme_data else ThemeMode.DARK.value
        try:
            theme = ThemeMode(theme_val)
        except ValueError:
            theme = ThemeMode.DARK

        screenshot_folder = self.screenshot_dir_edit.text().strip()
        recording_folder = self.recording_dir_edit.text().strip()
        save_folder = self.save_dir_edit.text().strip()
        confirm_destructive = self.confirm_destructive_check.isChecked()
        detailed_descriptions = self.detailed_descriptions_check.isChecked()
        check_updates_startup = self.check_updates_startup_check.isChecked()
        buffer_size = self.logcat_buffer_spin.value()

        log_data = self.logging_level_combo.currentData()
        log_val = str(log_data) if log_data else "info"
        try:
            logging_level = LoggingLevel(log_val)
        except ValueError:
            logging_level = LoggingLevel.INFO

        new_settings = AppSettings(
            adb_provider=provider,
            custom_adb_path=custom_path,
            adb_shutdown_mode=adb_shutdown_mode,
            language=lang,
            theme=theme,
            default_save_directory=save_folder,
            screenshot_save_directory=screenshot_folder,
            recording_save_directory=recording_folder,
            confirm_destructive_actions=confirm_destructive,
            enable_detailed_accessible_descriptions=detailed_descriptions,
            check_for_updates_on_startup=check_updates_startup,
            offer_bridge_install=self.offer_bridge_check.isChecked(),
            logcat_buffer_capacity=buffer_size,
            logging_level=logging_level,
        )

        needs_restart = current_saved.has_restart_required_changes(new_settings)

        if needs_restart:
            restart_now = self._prompt_restart(is_reset=False)
            self.settings_manager.save_settings(new_settings)
            if not restart_now or self._restart_callback() is False:
                self._show_status(
                    _(
                        "Settings saved. Some changes will take effect after "
                        "restarting the application."
                    ),
                    is_error=False,
                )
        else:
            self.settings_manager.save_settings(new_settings)
            self._show_status(_("Settings saved successfully."), is_error=False)

    def _confirm_reset(self) -> bool:
        """Ask the user to confirm resetting all settings (Cancel is the default)."""
        return ConfirmationDialog.confirm_action(
            parent=self,
            title=_("Reset to Defaults"),
            message=_(
                "Restore all settings to their default values? "
                "Your current preferences will be replaced."
            ),
            confirm_text=_("Reset"),
            enable_detailed_descriptions=self._enable_detailed_descriptions,
        )

    def _on_reset_defaults(self) -> None:
        """Reset settings to default values and update UI."""
        if self.settings_manager is None:
            self._show_status(_("Settings manager unavailable."), is_error=True)
            return

        if not self._confirm_reset():
            return

        current_saved = self.settings_manager.get_settings()
        default_settings = AppSettings()
        needs_restart = current_saved.has_restart_required_changes(default_settings)

        if needs_restart:
            restart_now = self._prompt_restart(is_reset=True)
            defaults = self.settings_manager.reset_to_defaults()
            self._populate_fields(defaults)
            if not restart_now or self._restart_callback() is False:
                self._show_status(
                    _(
                        "Settings reset to defaults. Some changes will take effect after "
                        "restarting the application."
                    ),
                    is_error=False,
                )
        else:
            defaults = self.settings_manager.reset_to_defaults()
            self._populate_fields(defaults)
            self._show_status(_("Settings reset to defaults."), is_error=False)

    def _show_status(self, message: str, is_error: bool = False) -> None:
        """Update status label and announce to screen reader."""
        if is_error:
            full_text = _("Error: {message}").format(message=message)
        else:
            full_text = message
        announce(self.status_label, full_text)

    def _on_check_updates_clicked(self) -> None:
        """Trigger an asynchronous check for updates from the Settings tab."""
        self.check_updates_btn.setEnabled(False)
        self.updates_status_label.setText(_("Checking for updates..."))
        lang_data = self.language_combo.currentData()
        lang = str(lang_data) if lang_data else "en"

        self._update_checker = UpdateChecker(
            current_version=__version__,
            current_language=lang,
        )
        self._update_checker.update_available.connect(self._on_update_available)
        self._update_checker.no_update.connect(self._on_no_update_found)
        self._update_checker.error_occurred.connect(self._on_update_check_error)
        self._update_checker.finished.connect(lambda: self.check_updates_btn.setEnabled(True))
        self._update_checker.start()

    def _on_update_available(self, info: UpdateInfo) -> None:
        """Handle available update by displaying status and launching UpdateDialog."""
        msg = _("A new version is available: v{version}").format(version=info.version)
        self.updates_status_label.setText(msg)
        dialog = UpdateDialog(info, parent=self)
        dialog.exec()

    def _on_no_update_found(self) -> None:
        """Handle scenario when application is already up to date."""
        msg = _("A11yAdbUI is up to date (version {version}).").format(version=__version__)
        self.updates_status_label.setText(msg)
        QMessageBox.information(self, _("Check for Updates"), msg)

    def _on_update_check_error(self, error: str) -> None:
        """Handle update check failure."""
        self.updates_status_label.setText(error)
        QMessageBox.warning(self, _("Update Check Failed"), error)

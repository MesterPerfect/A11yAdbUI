"""About tab displaying application metadata, license, repository info, and ADB environment."""

from __future__ import annotations

import platform
import sys

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from a11yadbui import __version__
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.settings_manager import SettingsManager
from a11yadbui.core.enums.settings_enums import AdbProviderType
from a11yadbui.core.events.event import SettingsChangedEvent
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbClient
from a11yadbui.core.interfaces.adb_resolver import AdbResolver
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import announce, apply_accessible_descriptions
from a11yadbui.presentation.helpers.background import OP_ADB_VERSION_QUERY, run_in_background
from a11yadbui.presentation.helpers.doc_viewer import open_documentation
from a11yadbui.presentation.helpers.subscriptions import EventSubscriptions
from a11yadbui.presentation.widgets.accessible_text_edit import AccessibleTextEditReadOnly


class AboutSignalBridge(QObject):
    """Marshals EventBus callbacks onto the Qt UI thread."""

    settings_changed = Signal()
    adb_info_ready = Signal(str)


class AboutTab(QWidget):
    """Tab presenting application metadata and ADB environment diagnostics."""

    def __init__(
        self,
        adb_client: AdbClient | None = None,
        adb_resolver: AdbResolver | None = None,
        settings_manager: SettingsManager | None = None,
        event_bus: EventBus | None = None,
        enable_detailed_descriptions: bool | None = None,
        parent: QWidget | None = None,
        operation_manager: OperationManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.operation_manager = operation_manager
        self.adb_client = adb_client
        self.adb_resolver = adb_resolver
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

        self.setAccessibleName(_("About Tab"))

        self._signal_bridge = AboutSignalBridge()
        self._signal_bridge.settings_changed.connect(self.refresh_information)
        self._signal_bridge.adb_info_ready.connect(self._on_adb_info_ready)

        self._init_ui()
        self.refresh_information()
        self._subscribe_events()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content_widget = QWidget(scroll)
        layout = QVBoxLayout(content_widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # === Section A: Application Information ===
        self.app_group = QGroupBox(_("Application Information"), content_widget)
        self.app_group.setAccessibleName(_("Application Information"))
        app_layout = QVBoxLayout(self.app_group)
        app_layout.setSpacing(8)

        self.app_info_label = QLabel(_("Application &Metadata:"), self.app_group)
        self.app_info_edit = AccessibleTextEditReadOnly(self.app_group)
        self.app_info_edit.set_accessible_name(_("Application Information Details"))
        self.app_info_label.setBuddy(self.app_info_edit)
        self.app_info_edit.setMinimumHeight(140)
        app_layout.addWidget(self.app_info_label)
        app_layout.addWidget(self.app_info_edit)

        app_btn_layout = QHBoxLayout()
        app_btn_layout.addStretch()
        self.user_guide_btn = QPushButton(_("&User Guide (F1)"), self.app_group)
        self.user_guide_btn.setAccessibleName(_("Open User Guide in browser"))
        self.user_guide_btn.clicked.connect(self._on_open_user_guide)
        app_btn_layout.addWidget(self.user_guide_btn)

        self.whats_new_btn = QPushButton(_("&What's New (F2)"), self.app_group)
        self.whats_new_btn.setAccessibleName(_("Open What's New notes in browser"))
        self.whats_new_btn.clicked.connect(self._on_open_whats_new)
        app_btn_layout.addWidget(self.whats_new_btn)

        self.copy_app_btn = QPushButton(_("Co&py Application Information"), self.app_group)
        self.copy_app_btn.setAccessibleName(_("Copy Application Information"))
        self.copy_app_btn.clicked.connect(self._on_copy_app_info)
        app_btn_layout.addWidget(self.copy_app_btn)
        app_layout.addLayout(app_btn_layout)

        layout.addWidget(self.app_group)

        # === Section B: ADB Environment Information ===
        self.adb_group = QGroupBox(_("ADB Information"), content_widget)
        self.adb_group.setAccessibleName(_("ADB Information"))
        adb_layout = QVBoxLayout(self.adb_group)
        adb_layout.setSpacing(8)

        self.adb_info_label = QLabel(_("ADB En&vironment Details:"), self.adb_group)
        self.adb_info_edit = AccessibleTextEditReadOnly(self.adb_group)
        self.adb_info_edit.set_accessible_name(_("ADB Environment Information Details"))
        self.adb_info_label.setBuddy(self.adb_info_edit)
        self.adb_info_edit.setMinimumHeight(140)
        adb_layout.addWidget(self.adb_info_label)
        adb_layout.addWidget(self.adb_info_edit)

        adb_btn_layout = QHBoxLayout()
        adb_btn_layout.addStretch()
        self.copy_adb_btn = QPushButton(_("Cop&y ADB Information"), self.adb_group)
        self.copy_adb_btn.setAccessibleName(_("Copy ADB Information"))
        self.copy_adb_btn.clicked.connect(self._on_copy_adb_info)
        adb_btn_layout.addWidget(self.copy_adb_btn)
        adb_layout.addLayout(adb_btn_layout)

        layout.addWidget(self.adb_group)

        # Feedback for clipboard actions, announced to screen readers.
        self.copy_status_label = QLabel("", content_widget)
        self.copy_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.copy_status_label.setWordWrap(True)
        layout.addWidget(self.copy_status_label)
        layout.addStretch()

        scroll.setWidget(content_widget)
        main_layout.addWidget(scroll)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)

    def refresh_information(self) -> None:
        """Populate both sections; ADB details are queried off the UI thread."""
        self.app_info_edit.set_text(self._build_app_info_text())
        if not self.adb_info_edit.toPlainText():
            self.adb_info_edit.set_text(_("Querying ADB information..."))
        self._refresh_adb_information()

    def _refresh_adb_information(self) -> None:
        def _task() -> str:
            text = self._build_adb_info_text()
            self._signal_bridge.adb_info_ready.emit(text)
            return text

        started = run_in_background(
            self.operation_manager,
            op_type=OP_ADB_VERSION_QUERY,
            message=_("Querying ADB information..."),
            task=_task,
        )
        if not started:
            # A query is still running with possibly outdated settings: retry shortly.
            QTimer.singleShot(200, self._refresh_adb_information)

    def _on_adb_info_ready(self, text: str) -> None:
        self.adb_info_edit.set_text(text)

    def _build_app_info_text(self) -> str:
        """Format complete application metadata."""
        app_desc = _("Accessible Graphical User Interface for Android Debug Bridge (ADB)")
        publisher = "tecwindow & A11yAdbUI Contributors"
        repository = "https://github.com/MesterPerfect/A11yAdbUI"
        platform_desc = f"{platform.system()} {platform.release()} ({platform.machine()})"
        lines = [
            _("Application: {name}").format(name="A11yAdbUI"),
            _("Version: {version}").format(version=__version__),
            _("Description: {description}").format(description=app_desc),
            _("License: {license}").format(
                license="GNU General Public License v3.0 (GPL-3.0-or-later)"
            ),
            _("Copyright: {copyright}").format(copyright=f"Copyright (C) 2026 {publisher}"),
            _("Publisher: {publisher}").format(publisher=publisher),
            _("GitHub Repository: {url}").format(url=repository),
            _("Issue Tracker: {url}").format(url=f"{repository}/issues"),
            _("Python Version: {version}").format(version=sys.version.split()[0]),
            _("Platform: {platform}").format(platform=platform_desc),
        ]
        return "\n".join(lines)

    def _provider_label(self) -> str:
        provider = AdbProviderType.BUNDLED
        if self.settings_manager is not None:
            try:
                provider = self.settings_manager.get_settings().adb_provider
            except Exception:
                pass
        if provider == AdbProviderType.CUSTOM:
            return _("Custom Executable")
        return _("Bundled / System PATH")

    def _build_adb_info_text(self) -> str:
        """Format ADB runtime diagnostics and path resolution."""
        resolved_path: str | None = None
        if self.adb_resolver is not None:
            try:
                path = self.adb_resolver.resolve_adb_path()
                if path:
                    resolved_path = str(path)
            except Exception:
                pass

        adb_version_str = _("Unavailable")
        adb_raw_output = _("No ADB output available.")
        if self.adb_client is not None:
            try:
                version_info = self.adb_client.get_version()
                adb_version_str = version_info.version_string or _("Unavailable")
                adb_raw_output = version_info.raw or _("No ADB output available.")
                if version_info.installed_path and resolved_path is None:
                    resolved_path = version_info.installed_path
            except Exception as e:
                adb_raw_output = _("Error querying ADB version: {error}").format(error=e)

        architecture = f"{platform.machine()} ({platform.architecture()[0]})"
        lines = [
            _("ADB Version: {version}").format(version=adb_version_str),
            _("ADB Executable Path: {path}").format(path=resolved_path or _("Unavailable")),
            _("ADB Provider: {provider}").format(provider=self._provider_label()),
            _("Host Architecture: {architecture}").format(architecture=architecture),
            _("Operating System: {system}").format(
                system=f"{platform.system()} {platform.release()}"
            ),
            "",
            _("--- ADB Version Output ---"),
            adb_raw_output,
        ]
        return "\n".join(lines)

    def _on_copy_app_info(self) -> None:
        """Copy the full application information text to clipboard."""
        text = self.app_info_edit.toPlainText()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
            announce(self.copy_status_label, _("Application information copied to clipboard."))

    def _on_copy_adb_info(self) -> None:
        """Copy the full ADB information text to clipboard."""
        text = self.adb_info_edit.toPlainText()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
            announce(self.copy_status_label, _("ADB information copied to clipboard."))

    def _get_current_language(self) -> str:
        if self.settings_manager is not None:
            return self.settings_manager.get_settings().language or "en"
        return "en"

    def _on_open_user_guide(self) -> None:
        """Open User Guide in default browser."""
        open_documentation("user_guide", language=self._get_current_language(), parent=self)

    def _on_open_whats_new(self) -> None:
        """Open What's New notes in default browser."""
        open_documentation("whats_new", language=self._get_current_language(), parent=self)

    def dispose(self) -> None:
        """Unsubscribe every EventBus handler registered by this view."""
        self._subscriptions.unsubscribe_all()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for AboutTab controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _(
                "View application version, license, repository details, "
                "and ADB environment information."
            ),
            self.app_info_edit: _(
                "Read-only text displaying application metadata, license, and repository URL."
            ),
            self.user_guide_btn: _(
                "Open comprehensive user guide in your default web browser. Shortcut: F1."
            ),
            self.whats_new_btn: _(
                "Open What's New release notes in your default web browser. Shortcut: F2."
            ),
            self.copy_app_btn: _(
                "Copy complete application metadata to clipboard. Keyboard shortcut: Alt+P."
            ),
            self.adb_info_edit: _(
                "Read-only text displaying ADB version, resolved path, and host environment."
            ),
            self.copy_adb_btn: _(
                "Copy complete ADB environment details to clipboard. Keyboard shortcut: Alt+Y."
            ),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def _subscribe_events(self) -> None:
        if self.event_bus is None:
            return

        def handle_settings_changed(event: SettingsChangedEvent) -> None:
            # EventBus callbacks may run on background threads: marshal to the UI thread.
            self._signal_bridge.settings_changed.emit()

        self._subscriptions.subscribe(SettingsChangedEvent, handle_settings_changed)

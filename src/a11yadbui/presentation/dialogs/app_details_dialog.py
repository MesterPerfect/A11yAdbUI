"""Accessible details dialog displaying comprehensive package metadata."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import announce, apply_accessible_descriptions
from a11yadbui.presentation.widgets import AccessibleTextEditReadOnly


class AppDetailsDialog(QDialog):
    """Accessible dialog presenting detailed information about an installed application.

    Presents package metadata in a single continuous read-only text view.
    """

    def __init__(
        self,
        package_info: PackageInfo,
        parent: QWidget | None = None,
        *,
        enable_detailed_descriptions: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self.package_info = package_info
        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif parent is not None and hasattr(parent, "_enable_detailed_descriptions"):
            self._enable_detailed_descriptions = bool(parent._enable_detailed_descriptions)
        else:
            self._enable_detailed_descriptions = False

        title = _("Details - {name}").format(name=package_info.display_name)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setAccessibleName(
            _("Application details for {name}").format(name=package_info.display_name)
        )
        self.resize(520, 380)

        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(10)

        # Label buddy for details view
        self.details_label = QLabel(_("&Application Details:"), self)
        main_layout.addWidget(self.details_label)

        # Continuous read-only text edit
        self.details_edit = AccessibleTextEditReadOnly(self)
        self.details_edit.set_accessible_name(
            _("Application details for {name}").format(name=package_info.display_name)
        )
        self.details_label.setBuddy(self.details_edit)
        self.details_edit.setPlainText(self.format_details_text())
        main_layout.addWidget(self.details_edit)

        # Live status announcement label
        self.status_label = QLabel(self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Status announcement"))
        main_layout.addWidget(self.status_label)

        # Action buttons
        button_layout = QHBoxLayout()
        button_layout.setSpacing(10)

        self.copy_button = QPushButton(_("&Copy Information"), self)
        self.copy_button.setAccessibleName(_("Copy Information"))
        self.copy_button.clicked.connect(self.copy_information)
        button_layout.addWidget(self.copy_button)

        button_layout.addStretch()

        self.close_button = QPushButton(_("&Close"), self)
        self.close_button.setAccessibleName(_("Close"))
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        button_layout.addWidget(self.close_button)

        main_layout.addLayout(button_layout)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)
        self.close_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for AppDetailsDialog controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _(
                "Dialog displaying package details. Read continuous details or copy information."
            ),
            self.details_edit: _(
                "Continuous read-only details of the application. "
                "Use arrow keys to navigate, Tab to move to action buttons."
            ),
            self.copy_button: _("Copy all displayed application details to the clipboard"),
            self.close_button: _("Close details dialog"),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def format_details_text(self) -> str:
        """Format all displayed properties into structured text."""
        p = self.package_info
        not_avail = _("Not available")
        lines = [
            _("Application Name: {name}").format(name=p.display_name),
            _("Package ID: {package}").format(package=p.package_name),
            _("Version: {version}").format(version=p.version_name or not_avail),
            _("Version Code: {code}").format(
                code=p.version_code if p.version_code is not None else not_avail
            ),
            _("Installer: {installer}").format(installer=p.installer or not_avail),
            _("APK Path: {path}").format(path=p.code_path or not_avail),
            _("Type: {type}").format(type=p.app_type_label),
            _("Status: {status}").format(status=p.state_label),
        ]
        return "\n".join(lines)

    def copy_information(self) -> None:
        """Copy formatted details to the clipboard and announce accessible feedback."""
        text = self.format_details_text()
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)

        feedback_msg = _("Application information copied to clipboard.")
        announce(self.status_label, feedback_msg)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle Escape key to dismiss the dialog immediately."""
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

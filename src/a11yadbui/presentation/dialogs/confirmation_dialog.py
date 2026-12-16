"""Accessible confirmation dialog for destructive package operations."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import apply_accessible_descriptions


class ConfirmationDialog(QDialog):
    """Accessible modal confirmation dialog for destructive actions."""

    def __init__(
        self,
        title: str,
        message: str,
        confirm_button_text: str | None = None,
        parent: QWidget | None = None,
        *,
        enable_detailed_descriptions: bool | None = None,
        checkbox_text: str | None = None,
        checkbox_checked: bool = False,
        checkbox_description: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setAccessibleName(title)
        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif parent is not None and hasattr(parent, "_enable_detailed_descriptions"):
            self._enable_detailed_descriptions = bool(parent._enable_detailed_descriptions)
        else:
            self._enable_detailed_descriptions = False
        self._checkbox_description = checkbox_description or ""
        self.resize(460, 220 if checkbox_text else 200)

        confirm_text = confirm_button_text if confirm_button_text is not None else _("Confirm")

        layout = QVBoxLayout(self)
        layout.setSpacing(16)

        # Message label
        self.message_label = QLabel(message, self)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setWordWrap(True)
        self.message_label.setAccessibleName(_("Confirmation description"))
        layout.addWidget(self.message_label)

        self.option_checkbox: QCheckBox | None = None
        if checkbox_text is not None:
            self.option_checkbox = QCheckBox(checkbox_text, self)
            self.option_checkbox.setAccessibleName(checkbox_text.replace("&", ""))
            self.option_checkbox.setChecked(checkbox_checked)
            layout.addWidget(self.option_checkbox)

        layout.addStretch()

        # Action buttons
        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.cancel_button = QPushButton(_("&Cancel"), self)
        self.cancel_button.setAccessibleName(_("Cancel action"))
        self.cancel_button.clicked.connect(self.reject)
        button_layout.addWidget(self.cancel_button)

        self.confirm_button = QPushButton(confirm_text, self)
        self.confirm_button.setAccessibleName(_("{action} action").format(action=confirm_text))
        self.confirm_button.clicked.connect(self.accept)
        button_layout.addWidget(self.confirm_button)

        layout.addLayout(button_layout)

        self.apply_detailed_descriptions(self._enable_detailed_descriptions)

        # Default keyboard focus on Cancel for destructive safety
        self.cancel_button.setDefault(True)
        self.cancel_button.setFocus(Qt.FocusReason.OtherFocusReason)

    @property
    def option_checked(self) -> bool:
        """Return whether the optional checkbox is present and checked."""
        return self.option_checkbox is not None and self.option_checkbox.isChecked()

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for ConfirmationDialog controls."""
        self._enable_detailed_descriptions = enabled
        descriptions: dict[QWidget, str] = {
            self: self.message_label.text(),
            self.cancel_button: _("Cancel this action and close the dialog."),
            self.confirm_button: _("Confirm and proceed with {action}.").format(
                action=self.windowTitle()
            ),
        }
        if self.option_checkbox is not None and self._checkbox_description:
            descriptions[self.option_checkbox] = self._checkbox_description
        apply_accessible_descriptions(descriptions, enabled=enabled)

    @classmethod
    def confirm_action(
        cls,
        parent: QWidget | None,
        title: str,
        message: str,
        confirm_text: str | None = None,
        enable_detailed_descriptions: bool | None = None,
        *,
        checkbox_text: str | None = None,
        checkbox_checked: bool = False,
        checkbox_description: str | None = None,
        on_checkbox_result: Callable[[bool], None] | None = None,
    ) -> bool:
        """Helper to display confirmation dialog and return whether user confirmed."""
        if enable_detailed_descriptions is None:
            if parent is not None and hasattr(parent, "_enable_detailed_descriptions"):
                effective_descriptions = bool(parent._enable_detailed_descriptions)
            else:
                effective_descriptions = False
        else:
            effective_descriptions = enable_detailed_descriptions

        dialog = cls(
            title=title,
            message=message,
            confirm_button_text=confirm_text,
            parent=parent,
            enable_detailed_descriptions=effective_descriptions,
            checkbox_text=checkbox_text,
            checkbox_checked=checkbox_checked,
            checkbox_description=checkbox_description,
        )
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if on_checkbox_result is not None:
            on_checkbox_result(dialog.option_checked)
        return accepted

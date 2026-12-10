"""Dialog offering to install the companion app on a connected device."""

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


class BridgeOfferDialog(QDialog):
    """Explains what the companion app adds and asks whether to install or update it."""

    def __init__(self, device_name: str, *, update: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setModal(True)
        self.resize(460, 220)
        if update:
            title = _("Update the companion app")
            message = _(
                "A newer version of the A11yAdbUI Android Bridge app is available for {device}.\n\n"
                "Do you want to update it now?"
            )
            install_text = _("&Update")
        else:
            title = _("Install the companion app")
            message = _(
                "To use extra features, such as real application names and icons, install the "
                "A11yAdbUI Android Bridge app on {device}.\n\n"
                "Do you want to install it now?"
            )
            install_text = _("&Install")
        message = message.format(device=device_name)
        self.setWindowTitle(title)
        # Screen readers read the question when the dialog opens.
        self.setAccessibleDescription(message)

        layout = QVBoxLayout(self)
        self.message_label = QLabel(message, self)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)

        self.dont_ask_check = QCheckBox(_("&Don't ask again"), self)
        self.dont_ask_check.setAccessibleDescription(
            _("You can turn this message back on in Settings.")
        )
        layout.addWidget(self.dont_ask_check)
        layout.addStretch()

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.install_button = QPushButton(install_text, self)
        self.install_button.clicked.connect(self.accept)
        self.later_button = QPushButton(_("&Not Now"), self)
        self.later_button.clicked.connect(self.reject)
        buttons.addWidget(self.install_button)
        buttons.addWidget(self.later_button)
        layout.addLayout(buttons)

        self.install_button.setDefault(True)
        self.install_button.setFocus(Qt.FocusReason.OtherFocusReason)

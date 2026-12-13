"""Accessible dialog displaying update details, release notes, and download progress."""

import html
import logging
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.core.models.update_info import UpdateInfo
from a11yadbui.infrastructure.updates.update_downloader import (
    PROGRESS_UNKNOWN,
    UpdateDownloader,
)
from a11yadbui.infrastructure.updates.update_installer import (
    UpdateFileKind,
    classify_update_file,
    launch_update_file,
)
from a11yadbui.localization import _
from a11yadbui.presentation.widgets.accessible_text_edit import AccessibleTextEditReadOnly

logger = logging.getLogger(__name__)

# Downloads that were cancelled while their thread was still running are kept
# referenced here until the thread finishes, so the QThread is never destroyed
# while running (which would abort the process) and the dialog never blocks.
_DETACHED_DOWNLOADERS: set[UpdateDownloader] = set()


class UpdateDialog(QDialog):
    """Accessible dialog showing new version, release notes, and progress bar for updates."""

    def __init__(self, update_info: UpdateInfo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.update_info = update_info
        self.downloader: UpdateDownloader | None = None

        self.setWindowTitle(_("New Update Available"))
        self.setMinimumWidth(560)
        self.setMinimumHeight(400)
        self.setModal(True)
        self.setAccessibleName(_("New Update Available Dialog"))

        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # Header Title
        title_text = _("A new version is available: v{version}").format(
            version=self.update_info.version
        )
        if self.update_info.release_date:
            title_text += f" ({self.update_info.release_date})"
        # Manifest data is untrusted: escape it before using it in rich text.
        self.title_label = QLabel(f"<h3>{html.escape(title_text)}</h3>", self)
        self.title_label.setTextFormat(Qt.TextFormat.RichText)
        self.title_label.setAccessibleName(title_text)
        layout.addWidget(self.title_label)

        # Release Notes Label & Text Area
        self.notes_label = QLabel(_("Release Notes & What's New:"), self)
        layout.addWidget(self.notes_label)

        self.notes_edit = AccessibleTextEditReadOnly(self)
        self.notes_edit.set_accessible_name(_("Release Notes and Changelog"))
        self.notes_label.setBuddy(self.notes_edit)
        self.notes_edit.setPlainText(
            self.update_info.release_notes or _("No release notes provided.")
        )
        layout.addWidget(self.notes_edit)

        # Download Progress Bar (initially hidden)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setAccessibleName(_("Update download progress"))
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        # Status / Feedback label
        self.status_label = QLabel("", self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAccessibleName(_("Update Status"))
        layout.addWidget(self.status_label)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self.copy_btn = QPushButton(_("&Copy Notes"), self)
        self.copy_btn.setAccessibleName(_("Copy Release Notes to Clipboard"))
        self.copy_btn.clicked.connect(self._on_copy_notes)
        btn_layout.addWidget(self.copy_btn)

        btn_layout.addStretch()

        self.update_btn = QPushButton(_("&Update Now"), self)
        self.update_btn.setAccessibleName(_("Download and install update now"))
        self.update_btn.setDefault(True)
        self.update_btn.clicked.connect(self._on_start_download)
        btn_layout.addWidget(self.update_btn)

        self.later_btn = QPushButton(_("&Later"), self)
        self.later_btn.setAccessibleName(_("Dismiss update for now"))
        self.later_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.later_btn)

        layout.addLayout(btn_layout)

    def _on_copy_notes(self) -> None:
        clipboard = QApplication.clipboard()
        clipboard.setText(self.update_info.release_notes)
        self.status_label.setText(_("Release notes copied to clipboard."))

    def _on_start_download(self) -> None:
        self.update_btn.setEnabled(False)
        self.update_btn.hide()
        self.copy_btn.setEnabled(False)

        self.later_btn.setText(_("&Cancel"))
        self.later_btn.setAccessibleName(_("Cancel update download"))
        self.later_btn.clicked.disconnect()
        self.later_btn.clicked.connect(self._on_cancel_download)

        # Indeterminate until the server reports the download size.
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.status_label.setText(_("Downloading update... Please wait."))
        # The focused "Update Now" button is hidden; keep focus on a usable control.
        self.later_btn.setFocus()

        self.downloader = UpdateDownloader(
            download_url=self.update_info.download_url,
            target_version=self.update_info.version,
            expected_hash=self.update_info.expected_hash,
        )
        self.downloader.progress_updated.connect(self._on_progress_updated)
        self.downloader.download_complete.connect(self._on_download_complete)
        self.downloader.error_occurred.connect(self._on_download_error)
        self.downloader.start()

    def _on_progress_updated(self, progress: int) -> None:
        if progress == PROGRESS_UNKNOWN:
            self.progress_bar.setRange(0, 0)
            return
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(progress)
        self.status_label.setText(_("Downloading update: {percent}%").format(percent=progress))

    def _on_download_complete(self, file_path: str) -> None:
        if self.downloader is None or self.downloader.is_cancelled:
            # The user dismissed the dialog: never launch anything behind their back.
            logger.info("Ignoring completed update download after cancellation.")
            return

        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)

        kind = classify_update_file(file_path)
        if kind == UpdateFileKind.WINDOWS_INSTALLER:
            message = _(
                "The update was downloaded and verified successfully.\n"
                "The installer will now start and the application will close."
            )
        elif kind == UpdateFileKind.SYSTEM_PACKAGE:
            message = _(
                "The update was downloaded and verified successfully.\n"
                "The installer will now open. Restart A11yAdbUI after the "
                "installation finishes."
            )
        else:
            message = _(
                "The update was downloaded and verified successfully.\n"
                "The folder containing it will now open. Extract it to replace "
                "your current copy."
            )
        self.status_label.setText(message)
        QMessageBox.information(self, _("Update Downloaded"), message)

        self.accept()
        if not launch_update_file(file_path):
            QMessageBox.critical(
                self.parentWidget(),
                _("Update Error"),
                _("The downloaded update could not be started: {path}").format(path=file_path),
            )

    def _on_download_error(self, error: str) -> None:
        QMessageBox.critical(self, _("Update Error"), error)
        self.progress_bar.hide()
        self.status_label.setText(error)

        self.update_btn.setEnabled(True)
        self.update_btn.show()
        self.copy_btn.setEnabled(True)

        self.later_btn.setText(_("&Later"))
        self.later_btn.setAccessibleName(_("Dismiss update for now"))
        self.later_btn.clicked.disconnect()
        self.later_btn.clicked.connect(self.reject)
        self.update_btn.setFocus()

    def _on_cancel_download(self) -> None:
        self.reject()

    def _stop_download(self) -> None:
        """Cancel a running download without blocking the UI thread."""
        downloader = self.downloader
        if downloader is None:
            return
        downloader.cancel()
        if downloader.isRunning():
            _DETACHED_DOWNLOADERS.add(downloader)
            downloader.finished.connect(lambda: _DETACHED_DOWNLOADERS.discard(downloader))

    def reject(self) -> None:
        # Escape, the Cancel/Later button and the window close button all end here.
        self._stop_download()
        super().reject()

    def closeEvent(self, event: Any) -> None:
        self._stop_download()
        super().closeEvent(event)

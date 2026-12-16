"""Accessible modal dialog for pairing an Android 11+ device via QR code."""

from __future__ import annotations

import threading

import qrcode
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCloseEvent, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from a11yadbui.application.managers.device_manager import DeviceManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.core.errors.adb_error import OperationAlreadyRunningError
from a11yadbui.core.models.wireless_pairing import QrPairingSession
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.operations.operation_result import OperationResult
from a11yadbui.localization import _
from a11yadbui.presentation.accessibility import announce, apply_accessible_descriptions
from a11yadbui.presentation.helpers.background import OP_WIRELESS_QR_PAIR
from a11yadbui.presentation.widgets import AccessibleTextEditReadOnly


def render_qr_pixmap(payload: str, size: int = 280) -> QPixmap:
    """Render ``payload`` as a crisp black-on-white QR code QPixmap with integer module scale."""
    qr = qrcode.QRCode(border=4)
    qr.add_data(payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()

    modules = len(matrix)
    if modules == 0:
        empty = QPixmap(size, size)
        empty.fill(Qt.GlobalColor.white)
        return empty

    cell = max(1, size // modules)
    img_size = modules * cell
    image = QImage(img_size, img_size, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)

    painter = QPainter(image)
    try:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.GlobalColor.black)
        for row_idx, row in enumerate(matrix):
            for col_idx, active in enumerate(row):
                if active:
                    painter.drawRect(col_idx * cell, row_idx * cell, cell, cell)
    finally:
        painter.end()

    return QPixmap.fromImage(image)


class _QrPairSignalBridge(QObject):
    """Bridges background QR pairing worker updates to the Qt UI thread."""

    status_updated = Signal(int, str)
    pairing_finished = Signal(int, bool, str, bool)


class QrPairDialog(QDialog):
    """Accessible modal dialog that displays a wireless debugging QR code and pairs."""

    def __init__(
        self,
        device_manager: DeviceManager,
        operation_manager: OperationManager | None = None,
        *,
        enable_detailed_descriptions: bool | None = None,
        timeout_seconds: float = 120.0,
        poll_interval: float = 1.0,
        auto_start: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.device_manager = device_manager
        self.operation_manager = operation_manager
        self._timeout_seconds = timeout_seconds
        self._poll_interval = poll_interval

        if enable_detailed_descriptions is not None:
            self._enable_detailed_descriptions = enable_detailed_descriptions
        elif parent is not None and hasattr(parent, "_enable_detailed_descriptions"):
            self._enable_detailed_descriptions = bool(parent._enable_detailed_descriptions)
        else:
            self._enable_detailed_descriptions = False

        self._session_generation = 0
        self._active_token: CancellationToken | None = None
        self._active_operation_id: str | None = None
        self._active_worker: OperationWorker | None = None
        self._current_session: QrPairingSession | None = None
        self.pairing_succeeded = False
        self.result_message = ""

        self._signal_bridge = _QrPairSignalBridge(self)
        self._signal_bridge.status_updated.connect(self._on_status_updated)
        self._signal_bridge.pairing_finished.connect(self._on_pairing_finished)

        title = _("Pair Device with QR Code")
        self.setWindowTitle(title)
        self.setModal(True)
        self.setAccessibleName(title)
        self.resize(480, 560)

        self._init_ui()
        self.apply_detailed_descriptions(self._enable_detailed_descriptions)

        if auto_start:
            self.start_qr_session()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        self.instructions_label = QLabel(_("QR Pairing &Instructions:"), self)
        self.instructions_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.instructions_label)

        self.instructions_edit = AccessibleTextEditReadOnly(self)
        self.instructions_edit.set_accessible_name(_("QR pairing instructions"))
        self.instructions_label.setBuddy(self.instructions_edit)
        self.instructions_edit.setPlainText(
            _(
                "On your Android 11+ phone, open Developer options > Wireless debugging > "
                "Pair device with QR code, then scan the code below. "
                "Ensure both devices are on the same Wi-Fi network."
            )
        )
        self.instructions_edit.setFixedHeight(84)
        layout.addWidget(self.instructions_edit)

        self.qr_label = QLabel(self)
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setMinimumSize(300, 300)
        self.qr_label.setStyleSheet(
            "background-color: #ffffff; padding: 8px; border: 1px solid #cccccc;"
        )
        self.qr_label.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.qr_label.setAccessibleName(_("Wireless debugging QR code image"))
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self.qr_label)
        qr_row.addStretch()
        layout.addLayout(qr_row)

        self.status_label = QLabel(_("Preparing QR code..."), self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.status_label.setAccessibleName(_("QR pairing status"))
        layout.addWidget(self.status_label)

        button_layout = QHBoxLayout()
        self.regenerate_btn = QPushButton(_("&Regenerate QR Code"), self)
        self.regenerate_btn.setAccessibleName(_("Regenerate QR Code"))
        self.regenerate_btn.clicked.connect(self.start_qr_session)
        button_layout.addWidget(self.regenerate_btn)

        button_layout.addStretch()

        self.cancel_btn = QPushButton(_("&Cancel"), self)
        self.cancel_btn.setAccessibleName(_("Cancel QR pairing"))
        self.cancel_btn.clicked.connect(self._on_cancel_waiting_clicked)
        button_layout.addWidget(self.cancel_btn)

        self.close_btn = QPushButton(_("C&lose"), self)
        self.close_btn.setAccessibleName(_("Close"))
        self.close_btn.clicked.connect(self._on_close_clicked)
        button_layout.addWidget(self.close_btn)

        layout.addLayout(button_layout)
        self.instructions_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def apply_detailed_descriptions(self, enabled: bool) -> None:
        """Apply or clear detailed accessible descriptions for QrPairDialog controls."""
        self._enable_detailed_descriptions = enabled
        descriptions = {
            self: _("Dialog displaying a QR code for Android 11+ wireless debugging pairing."),
            self.instructions_edit: _(
                "Step-by-step instructions for pairing your Android device with this QR code."
            ),
            self.qr_label: _(
                "QR code for Android wireless debugging. "
                "If you use a screen reader and cannot scan visually, "
                "close this dialog and use the 6-digit pairing code option in the Devices tab."
            ),
            self.status_label: _("Live status updates for QR code pairing."),
            self.regenerate_btn: _(
                "Generate a new QR code and restart waiting for the phone to scan."
            ),
            self.cancel_btn: _("Stop waiting for QR code pairing without closing this dialog."),
            self.close_btn: _("Close this dialog."),
        }
        apply_accessible_descriptions(descriptions, enabled=enabled)

    def start_qr_session(self) -> None:
        """Generate a new QR code session and start waiting for mDNS pairing."""
        self._cancel_active_worker()
        self._session_generation += 1
        generation = self._session_generation

        self.pairing_succeeded = False
        self.result_message = ""
        self.cancel_btn.setEnabled(True)

        session = self.device_manager.create_qr_pairing_session()
        self._current_session = session
        self.qr_label.setPixmap(render_qr_pixmap(session.payload))
        announce(self.status_label, _("Waiting for phone to scan the QR code..."))

        self._launch_worker(generation, session)

    def _on_cancel_waiting_clicked(self) -> None:
        """Stop waiting for the current QR scan without closing the dialog."""
        self._session_generation += 1
        self._cancel_active_worker()
        self.cancel_btn.setEnabled(False)
        announce(self.status_label, _("QR code pairing was cancelled."), assertive=True)

    def _on_close_clicked(self) -> None:
        """Close the dialog, cancelling any active QR pairing if still waiting."""
        if self.pairing_succeeded:
            self.accept()
        else:
            self.reject()

    def _launch_worker(self, generation: int, session: QrPairingSession) -> None:
        device_manager = self.device_manager
        timeout_seconds = self._timeout_seconds
        poll_interval = self._poll_interval

        def _execute(token: CancellationToken) -> OperationResult:
            def _on_status(msg: str) -> None:
                self._signal_bridge.status_updated.emit(generation, msg)

            try:
                res = device_manager.pair_with_qr(
                    session,
                    timeout_seconds=timeout_seconds,
                    poll_interval=poll_interval,
                    cancellation_token=token,
                    on_status=_on_status,
                )
            except Exception as exc:
                self._signal_bridge.pairing_finished.emit(generation, False, str(exc), False)
                raise

            is_cancelled = bool(token.is_cancelled or (res.error and res.error.is_cancelled))
            msg = res.data if (res.success and isinstance(res.data, str)) else res.error_message
            self._signal_bridge.pairing_finished.emit(generation, res.success, msg, is_cancelled)
            return res

        if self.operation_manager is not None:
            operation = self.operation_manager.create_operation(
                type=OP_WIRELESS_QR_PAIR,
                cancellable=True,
                message=_("Waiting for phone to scan QR code..."),
                exclusive=False,
            )
            token = (
                self.operation_manager.get_cancellation_token(operation.id) or CancellationToken()
            )
            self._active_token = token
            self._active_operation_id = operation.id

            def _op_task(context: OperationTaskContext) -> OperationResult:
                return _execute(context.cancellation_token)

            worker = OperationWorker(
                operation=operation,
                task=_op_task,
                operation_manager=self.operation_manager,
            )
            self._active_worker = worker
            try:
                worker.run_async()
                return
            except OperationAlreadyRunningError:
                self.operation_manager.unregister_worker(operation.id)
                self._active_operation_id = None
                self._active_token = None
                self._active_worker = None
                self._on_pairing_finished(
                    generation,
                    False,
                    _("QR code pairing is already in progress."),
                    False,
                )
                return

        token = CancellationToken()
        self._active_token = token
        self._active_operation_id = None
        self._active_worker = None
        thread = threading.Thread(
            target=_execute,
            args=(token,),
            daemon=True,
            name=f"QrPairWorker-{generation}",
        )
        thread.start()

    def _cancel_active_worker(self) -> None:
        if self._active_operation_id and self.operation_manager is not None:
            self.operation_manager.request_cancellation(self._active_operation_id)
        if self._active_token is not None:
            self._active_token.cancel()
        if self._active_worker is not None and self._active_worker.is_alive:
            self._active_worker.join(timeout=1.0)
        self._active_operation_id = None
        self._active_token = None
        self._active_worker = None

    def _on_status_updated(self, generation: int, message: str) -> None:
        if generation != self._session_generation:
            return
        announce(self.status_label, message)

    def _on_pairing_finished(
        self,
        generation: int,
        success: bool,
        message: str,
        is_cancelled: bool,
    ) -> None:
        if generation != self._session_generation:
            return

        self._active_operation_id = None
        self._active_token = None
        self._active_worker = None
        self.cancel_btn.setEnabled(False)

        if is_cancelled:
            return

        self.pairing_succeeded = success
        self.result_message = message
        if success:
            display = message or _("Pairing successful! Secure pairing is established.")
            announce(self.status_label, display, assertive=True)
            self.close_btn.setDefault(True)
            self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            announce(
                self.status_label, _("Error: {message}").format(message=message), assertive=True
            )

    def reject(self) -> None:
        """Cancel active QR pairing before closing the dialog."""
        self._cancel_active_worker()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Ensure background QR pairing is cancelled when the window closes."""
        self._cancel_active_worker()
        super().closeEvent(event)

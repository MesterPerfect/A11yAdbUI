"""Run short ADB-backed tasks off the UI thread as non-exclusive operations."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.services.operation_worker import OperationTaskContext, OperationWorker
from a11yadbui.core.errors.adb_error import OperationAlreadyRunningError

logger = logging.getLogger(__name__)

# Operation types started by the presentation layer for background work.
OP_DEVICE_REFRESH = "device_refresh"
OP_WIRELESS_CONNECT = "wireless_connect"
OP_WIRELESS_DISCONNECT = "wireless_disconnect"
OP_WIRELESS_PAIR = "wireless_pair"
OP_WIRELESS_QR_PAIR = "wireless_qr_pair"
OP_PACKAGE_DETAILS = "package_details"
OP_ADB_VERSION_QUERY = "adb_version_query"
OP_ADB_PATH_TEST = "adb_path_test"
OP_STOP_SCREEN_RECORDING = "stop_screen_recording"
OP_BRIDGE_CHECK = "bridge_check"
OP_APP_ICONS = "app_icons"

QUIET_OPERATION_TYPES: frozenset[str] = frozenset(
    {
        OP_DEVICE_REFRESH,
        OP_PACKAGE_DETAILS,
        OP_ADB_VERSION_QUERY,
        OP_STOP_SCREEN_RECORDING,
        OP_BRIDGE_CHECK,
        OP_APP_ICONS,
        "list_packages",
    }
)
"""Informational background operations that should not produce global status messages."""


def run_in_background(
    operation_manager: OperationManager | None,
    *,
    op_type: str,
    message: str,
    task: Callable[[], Any],
) -> bool:
    """Run ``task`` in an OperationWorker as a non-exclusive, non-cancellable operation.

    The task runs on a worker thread and must hand results to the UI through queued Qt
    signals. Its return value becomes the operation result.

    Without an injected OperationManager (e.g. minimal compositions in tests) the task runs
    synchronously. Returns False when an operation of the same type is already running.
    """
    if operation_manager is None:
        task()
        return True

    operation = operation_manager.create_operation(
        type=op_type, cancellable=False, message=message, exclusive=False
    )

    def _run(_context: OperationTaskContext) -> Any:
        return task()

    worker = OperationWorker(operation=operation, task=_run, operation_manager=operation_manager)
    try:
        worker.run_async()
    except OperationAlreadyRunningError:
        operation_manager.unregister_worker(operation.id)
        logger.debug("Background operation %s skipped: already running", op_type)
        return False
    return True

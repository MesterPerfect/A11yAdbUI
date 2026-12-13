"""Global pytest fixtures and configuration."""

import gc
import os
import threading
import time
from collections.abc import Generator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from a11yadbui.localization import set_language

# How long teardown waits for background threads a test left running.
_THREAD_FINISH_TIMEOUT = 3.0


def _wait_for_new_threads(threads_before: set[threading.Thread]) -> None:
    """Wait (processing Qt events) until threads started by the test have finished.

    Tests often return as soon as the UI shows a result, while the worker thread is
    still delivering its last signals. Deleting the widgets under such a thread
    intermittently crashed the whole run (segfault on Linux, heap corruption
    0xc0000374 on Windows).
    """
    app = QApplication.instance()
    deadline = time.monotonic() + _THREAD_FINISH_TIMEOUT
    while time.monotonic() < deadline:
        if isinstance(app, QApplication):
            app.processEvents()
        running = [t for t in threading.enumerate() if t not in threads_before and t.is_alive()]
        if not running:
            return
        time.sleep(0.01)


def _cleanup_qt_state() -> None:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        for widget in list(app.topLevelWidgets()):
            try:
                if hasattr(widget, "dispose"):
                    widget.dispose()
                widget.close()
                widget.deleteLater()
            except RuntimeError:
                pass
        app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        app.processEvents()
        gc.collect()
        app.processEvents()


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Fixture providing a QApplication instance in offscreen mode."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance()
    if app is None:
        return QApplication(["--platform", "offscreen"])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture(autouse=True)
def reset_global_language() -> Generator[None, None, None]:
    """Ensure every test starts with English as the active language and clean state."""
    set_language("en")
    app = QApplication.instance()
    if isinstance(app, QApplication):
        app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    threads_before = set(threading.enumerate())
    yield
    set_language("en")
    _wait_for_new_threads(threads_before)
    _cleanup_qt_state()

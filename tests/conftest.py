"""Global pytest fixtures and configuration."""

import gc
import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication

from a11yadbui.localization import set_language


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
        # deleteLater() hands each widget over to Qt, but Qt only deletes it from a running
        # event loop, and tests never start one. Left pending, the widgets pile up for the whole
        # session and are destroyed at some unrelated later moment, after their Python objects
        # may already be gone. Delete them now, on this thread, while everything is still valid.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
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
    yield
    set_language("en")
    _cleanup_qt_state()

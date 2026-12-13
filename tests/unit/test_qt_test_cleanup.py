"""The shared test teardown must really delete the windows a test leaves open."""

import shiboken6
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

from tests.conftest import _cleanup_qt_state


class _Notifier(QObject):
    changed = Signal()


class _Window(QWidget):
    """Holds itself in a reference cycle, as tabs do through their signal handlers."""

    def __init__(self) -> None:
        super().__init__()
        self.notifier = _Notifier()
        self.notifier.changed.connect(self.on_changed)
        self.disposed = False

    def on_changed(self) -> None:
        pass

    def dispose(self) -> None:
        self.disposed = True


def test_cleanup_deletes_open_windows(qapp: QApplication) -> None:
    window = _Window()
    window.show()
    child = QWidget(window)

    _cleanup_qt_state()

    assert window.disposed
    assert not shiboken6.isValid(window)
    assert not shiboken6.isValid(child)


def test_cleanup_leaves_no_window_behind(qapp: QApplication) -> None:
    for _ in range(5):
        _Window().show()

    _cleanup_qt_state()

    assert qapp.topLevelWidgets() == []

"""Keyboard mnemonic (Alt+letter) support across platforms."""

from __future__ import annotations

import sys

from PySide6.QtGui import qt_set_sequence_auto_mnemonic


def enable_keyboard_mnemonics(platform: str | None = None) -> bool:
    """Turn on Alt+letter mnemonics where Qt disables them by default.

    Qt enables ``&`` mnemonics on Windows and Linux but not on macOS, where every
    Alt shortcut documented in the user guide (tabs, buttons, labels) would
    otherwise do nothing. Must run before any widget is created, because widgets
    register their mnemonic shortcuts when their text is set.

    Returns:
        True if mnemonics were switched on for this platform.
    """
    current = platform if platform is not None else sys.platform
    if current != "darwin":
        return False
    qt_set_sequence_auto_mnemonic(True)
    return True

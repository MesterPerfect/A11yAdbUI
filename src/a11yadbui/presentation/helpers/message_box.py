"""Cross-platform helpers for QMessageBox content."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QMessageBox


def set_message_box_content(
    box: QMessageBox,
    title: str,
    text: str,
    platform: str | None = None,
) -> None:
    """Set a message box's heading and body so they are shown on every platform.

    macOS ignores the window title of message boxes, so there the heading becomes
    the main text and the body moves to the informative text, as Apple's guidelines
    and the Qt documentation recommend. Elsewhere the title stays in the title bar.
    """
    current = platform if platform is not None else sys.platform
    box.setWindowTitle(title)
    if current == "darwin":
        box.setText(title)
        box.setInformativeText(text)
    else:
        box.setText(text)

"""Shared helper for presenting status text to sighted and screen reader users alike."""

from __future__ import annotations

from PySide6 import QtGui
from PySide6.QtGui import QAccessible, QAccessibleEvent
from PySide6.QtWidgets import QLabel, QStatusBar, QWidget


def announce(
    widget: QWidget,
    text: str,
    *,
    alert: bool = True,
    assertive: bool = False,
) -> None:
    """Show ``text`` in a status widget and notify assistive technologies.

    The widget's accessible name mirrors the text so screen readers read the current
    status when they query or focus it. When ``alert`` is True, Qt dispatches a
    ``QAccessibleAnnouncementEvent`` (Qt 6.8+, mapped to Windows UIA Notification)
    together with ``QAccessible.Event.Alert`` so NVDA, JAWS and Narrator speak the
    message reliably without moving focus.
    """
    if isinstance(widget, QLabel):
        widget.setText(text)
    elif isinstance(widget, QStatusBar):
        widget.showMessage(text)
    widget.setAccessibleName(text)
    if alert and text and QAccessible.isActive():
        announcement_cls = getattr(QtGui, "QAccessibleAnnouncementEvent", None)
        politeness_enum = getattr(QAccessible, "AnnouncementPoliteness", None)
        if announcement_cls is not None:
            announcement = announcement_cls(widget, text)
            if politeness_enum is not None:
                politeness = politeness_enum.Assertive if assertive else politeness_enum.Polite
                announcement.setPoliteness(politeness)
            QAccessible.updateAccessibility(announcement)
        QAccessible.updateAccessibility(QAccessibleEvent(widget, QAccessible.Event.Alert))

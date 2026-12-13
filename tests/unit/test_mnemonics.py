"""Ensure Alt+letter mnemonics are unique per page and do not clash with the tab bar."""

from __future__ import annotations

import re

from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget

from a11yadbui.presentation.windows.main_window import MainWindow

_MNEMONIC = re.compile(r"&([^&\s])")


def _mnemonic(text: str) -> str | None:
    match = _MNEMONIC.search(text.replace("&&", ""))
    return match.group(1).lower() if match else None


def _page_mnemonics(page: QWidget) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for button in page.findChildren(QAbstractButton):
        key = _mnemonic(button.text())
        if key:
            found.append((key, button.text()))
    for label in page.findChildren(QLabel):
        key = _mnemonic(label.text())
        if key and label.buddy() is not None:
            found.append((key, label.text()))
    return found


def test_tab_bar_mnemonics_are_unique(qapp: QApplication) -> None:
    window = MainWindow()
    try:
        keys = [_mnemonic(window.tabs.tabText(i)) for i in range(window.tabs.count())]
        assert None not in keys
        assert len(keys) == len(set(keys)), keys
    finally:
        window.close()
        window.dispose()


def test_page_mnemonics_unique_and_do_not_clash_with_tabs(qapp: QApplication) -> None:
    window = MainWindow()
    try:
        tab_keys = {_mnemonic(window.tabs.tabText(i)) for i in range(window.tabs.count())}
        for index in range(window.tabs.count()):
            page = window.tabs.widget(index)
            assert page is not None
            entries = _page_mnemonics(page)
            keys = [key for key, _text in entries]
            duplicates = {key for key in keys if keys.count(key) > 1}
            assert not duplicates, (window.tabs.tabText(index), entries)
            clashes = [entry for entry in entries if entry[0] in tab_keys]
            assert not clashes, (window.tabs.tabText(index), clashes)
    finally:
        window.close()
        window.dispose()

"""Tests for cross-platform keyboard mnemonic enablement."""

from unittest.mock import patch

import pytest

from a11yadbui.presentation.accessibility import mnemonics


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_mnemonics_left_to_qt_default_on_windows_and_linux(platform: str) -> None:
    with patch.object(mnemonics, "qt_set_sequence_auto_mnemonic") as setter:
        assert mnemonics.enable_keyboard_mnemonics(platform) is False
    setter.assert_not_called()


def test_mnemonics_enabled_on_macos() -> None:
    with patch.object(mnemonics, "qt_set_sequence_auto_mnemonic") as setter:
        assert mnemonics.enable_keyboard_mnemonics("darwin") is True
    setter.assert_called_once_with(True)


def test_bootstrap_enables_mnemonics_before_creating_widgets() -> None:
    import inspect

    from a11yadbui import bootstrap

    source = inspect.getsource(bootstrap.create_app)
    assert source.index("enable_keyboard_mnemonics()") < source.index("MainWindow(")

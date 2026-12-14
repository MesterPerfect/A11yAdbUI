"""Automated screenshot capture for A11yAdbUI documentation."""

import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QLocale, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

# Ensure src and project root are on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))


from a11yadbui.bootstrap import create_app  # noqa: E402
from a11yadbui.core.enums.device_state import DeviceState  # noqa: E402
from a11yadbui.core.enums.settings_enums import AdbShutdownMode, ThemeMode  # noqa: E402
from a11yadbui.core.interfaces.settings_repository import SettingsRepository  # noqa: E402
from a11yadbui.core.models.adb_version import AdbVersion  # noqa: E402
from a11yadbui.core.models.device import Device  # noqa: E402
from a11yadbui.core.models.package_info import PackageInfo  # noqa: E402
from a11yadbui.core.models.settings import AppSettings  # noqa: E402
from tests.mocks.fake_adb import FakeAdbClient, FakeAdbResolver  # noqa: E402


class _ScreenshotSettingsRepository(SettingsRepository):
    """In-memory settings repository ensuring consistent English Dark screenshots."""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    def load(self) -> AppSettings:
        return self._settings

    def save(self, settings: AppSettings) -> None:
        self._settings = settings


def _make_app_icon(color_hex: str, glyph: str) -> QIcon:
    """Create a clean 48x48 rounded-square icon for sample app entries."""
    size = 48
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color_hex))
    painter.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), 10, 10)

    painter.setPen(QColor("#ffffff"))
    font = QFont("Segoe UI", 18, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()

    return QIcon(pixmap)


def capture_all() -> None:
    output_dir = REPO_ROOT / "docs" / "screenshots"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Ensure standard Western digits and English formatting regardless of host OS locale.
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))

    fake_adb_path = "C:\\Android\\platform-tools\\adb.exe"
    fake_device = Device(
        serial="emulator-5554",
        state=DeviceState.CONNECTED,
        model="Pixel 8 Pro",
        manufacturer="Google",
        android_version="14",
        sdk_version="34",
        connection_type="usb",
    )

    fake_client = FakeAdbClient(
        devices=[fake_device],
        version_info=AdbVersion(
            raw="Android Debug Bridge version 1.0.41\nVersion 34.0.5-12013333",
            version_string="1.0.41",
            installed_path=fake_adb_path,
        ),
    )
    fake_resolver = FakeAdbResolver(Path(fake_adb_path))
    settings_repo = _ScreenshotSettingsRepository(
        AppSettings(
            language="en",
            theme=ThemeMode.DARK,
            adb_shutdown_mode=AdbShutdownMode.AUTO,
            check_for_updates_on_startup=True,
            offer_bridge_install=True,
        )
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        context = create_app(
            args=["--test"],
            adb_client=fake_client,
            adb_resolver=fake_resolver,
            settings_repository=settings_repo,
            command_history_file=Path(tmp_dir) / "command_history.json",
        )
        qapp = context.qapp
        window = context.main_window
        window._startup_update_timer.stop()
        if window.bridge_setup is not None:
            window.bridge_setup._asked.add("emulator-5554")

        window.resize(1024, 680)
        window.show()
        qapp.processEvents()

        # Discover and select device in state & manager
        context.device_manager.refresh_devices()
        context.device_manager.select_device("emulator-5554")
        qapp.processEvents()

        # Pre-populate realistic packages with display names and icons (companion bridge look)
        sample_specs = [
            (
                "com.android.chrome",
                "Google Chrome",
                True,
                "128.0.6613.88",
                661308833,
                "#1A73E8",
                "C",
            ),
            ("com.android.settings", "Settings", True, "14", 34, "#546E7A", "S"),
            ("org.telegram.messenger", "Telegram", False, "10.14.5", 50429, "#229ED9", "T"),
            ("org.videolan.vlc", "VLC", False, "3.5.4", 3050400, "#E65100", "V"),
            ("com.whatsapp", "WhatsApp", False, "2.24.18.77", 241877000, "#25D366", "W"),
            ("com.google.android.youtube", "YouTube", True, "19.34.42", 1545625440, "#D32F2F", "Y"),
        ]
        sample_packages: list[PackageInfo] = []
        sample_icons: dict[str, QIcon] = {}
        for pkg_name, label, is_system, ver_name, ver_code, color_hex, glyph in sample_specs:
            icon_id = f"icon:{pkg_name}"
            sample_icons[icon_id] = _make_app_icon(color_hex, glyph)
            sample_packages.append(
                PackageInfo(
                    package_name=pkg_name,
                    label=label,
                    installer=None,
                    is_system_app=is_system,
                    version_name=ver_name,
                    version_code=ver_code,
                    icon_id=icon_id,
                )
            )

        apps_tab = window.apps_tab
        apps_tab._icons = sample_icons
        apps_tab._all_packages = sample_packages
        apps_tab._displayed_packages = sample_packages
        apps_tab._packages_serial = "emulator-5554"
        apps_tab._populate_table(sample_packages)
        apps_tab.table.selectRow(4)  # Select WhatsApp so action buttons appear active

        # Pre-populate realistic logcat output
        logcat_sample = "\n".join(
            [
                (
                    "10-06 18:42:01.120  1000  1234 I ActivityManager: "
                    "Displayed com.whatsapp/.Main: +320ms"
                ),
                (
                    "10-06 18:42:02.450  1000  1234 D WindowManager: "
                    "Relayout Window{com.whatsapp}: viewVisibility=0"
                ),
                (
                    "10-06 18:42:03.001  5001  5001 I A11yAdbUI: "
                    "Device connected: Pixel 8 Pro [emulator-5554]"
                ),
                (
                    "10-06 18:42:04.105  1000  1450 W PowerManagerService: "
                    "Screen dim timed out; dimming screen"
                ),
                (
                    "10-06 18:42:05.900  1000  1234 I AudioService: "
                    "Volume stream STREAM_MUSIC changed to 12"
                ),
                "",
            ]
        )
        if hasattr(window.logcat_tab, "log_edit"):
            window.logcat_tab.log_edit.setPlainText(logcat_sample)

        # Pre-populate realistic shell commands & output
        if hasattr(window.shell_tab, "output_edit"):
            window.shell_tab.output_edit.setPlainText(
                "$ adb shell getprop ro.build.version.release\n14\n"
                "$ adb shell getprop ro.product.model\nPixel 8 Pro\n"
                "$ adb shell wm size\nPhysical size: 1344x2992\n"
                "$ adb shell dumpsys battery | grep level\n  level: 87\n"
            )
        if hasattr(window.shell_tab, "input_edit"):
            window.shell_tab.input_edit.setPlainText("adb shell pm list packages -3")

        # Show Wireless Pairing (Android 11+) sub-tab on Devices tab to highlight QR & code pairing
        if hasattr(window.devices_tab, "connection_tabs"):
            window.devices_tab.connection_tabs.setCurrentIndex(2)

        tabs = [
            (0, "01_devices_tab.png"),
            (1, "02_apps_tab.png"),
            (2, "03_shell_tab.png"),
            (3, "04_logcat_tab.png"),
            (4, "05_screen_tab.png"),
            (5, "06_settings_tab.png"),
            (6, "07_about_tab.png"),
        ]

        for index, filename in tabs:
            window.tabs.setCurrentIndex(index)
            qapp.processEvents()
            pixmap = window.grab()
            file_path = output_dir / filename
            pixmap.save(str(file_path), "PNG")
            print(f"Captured {filename} ({pixmap.width()}x{pixmap.height()})")

        context.shutdown()
    print("All screenshots successfully captured!")


if __name__ == "__main__":
    capture_all()

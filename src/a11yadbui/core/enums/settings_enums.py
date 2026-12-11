"""Settings and device control enumerations."""

from enum import Enum

from a11yadbui.localization import _


class AdbProviderType(str, Enum):
    """Source provider for ADB executable binary."""

    BUNDLED = "bundled"
    CUSTOM = "custom"
    SYSTEM = "bundled"

    @property
    def label(self) -> str:
        if self == AdbProviderType.CUSTOM:
            return _("Custom Executable")
        return _("Bundled / System PATH")


class ThemeMode(str, Enum):
    """UI theme appearance mode."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"
    HIGH_CONTRAST = "high_contrast"

    @property
    def label(self) -> str:
        if self == ThemeMode.LIGHT:
            return _("Light")
        if self == ThemeMode.DARK:
            return _("Dark")
        if self == ThemeMode.HIGH_CONTRAST:
            return _("High Contrast")
        return _("System Default")


class RebootMode(str, Enum):
    """Target destination mode for Android device reboot."""

    SYSTEM = "system"
    RECOVERY = "recovery"
    BOOTLOADER = "bootloader"

    @property
    def label(self) -> str:
        if self == RebootMode.RECOVERY:
            return _("Recovery")
        if self == RebootMode.BOOTLOADER:
            return _("Bootloader / Fastboot")
        return _("System")

    @property
    def adb_args(self) -> list[str]:
        if self == RebootMode.RECOVERY:
            return ["recovery"]
        if self == RebootMode.BOOTLOADER:
            return ["bootloader"]
        return []


class LoggingLevel(str, Enum):
    """Diagnostic logging detail level."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    DEBUG = "debug"

    @property
    def label(self) -> str:
        if self == LoggingLevel.ERROR:
            return _("Error")
        if self == LoggingLevel.WARNING:
            return _("Warning")
        if self == LoggingLevel.DEBUG:
            return _("Debug")
        return _("Info")

    @property
    def python_level(self) -> int:
        if self == LoggingLevel.ERROR:
            return 40  # logging.ERROR
        if self == LoggingLevel.WARNING:
            return 30  # logging.WARNING
        if self == LoggingLevel.DEBUG:
            return 10  # logging.DEBUG
        return 20  # logging.INFO


class AdbShutdownMode(str, Enum):
    """Behavior for stopping the background ADB server when A11yAdbUI exits."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"

    @property
    def label(self) -> str:
        if self == AdbShutdownMode.ALWAYS:
            return _("Always stop ADB server on exit")
        if self == AdbShutdownMode.NEVER:
            return _("Never stop ADB server on exit")
        return _("Automatic (only if started by A11yAdbUI)")

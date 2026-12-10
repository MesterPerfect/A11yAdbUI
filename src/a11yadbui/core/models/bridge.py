"""Domain models for the A11yAdbUI Android Bridge companion app."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

BRIDGE_PACKAGE = "net.tecwindow.a11yadbui.bridge"
BRIDGE_MIN_SDK = 29


class BridgeState(Enum):
    """Whether the companion app is available on a device."""

    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    NOT_INSTALLED = "not_installed"
    OUTDATED = "outdated"
    INSTALLED = "installed"


@dataclass(frozen=True)
class BundledBridge:
    """The companion APK shipped with A11yAdbUI."""

    apk_path: Path
    version_code: int


@dataclass(frozen=True)
class BridgeApp:
    """What the companion app reports about one installed application."""

    package_name: str
    label: str
    version_name: str | None = None
    version_code: int | None = None
    icon_id: str | None = None

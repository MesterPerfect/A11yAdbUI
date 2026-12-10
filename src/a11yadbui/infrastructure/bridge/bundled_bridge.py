"""Locates the companion APK shipped with A11yAdbUI."""

import json
import logging
from pathlib import Path

from a11yadbui.core.models.bridge import BundledBridge

logger = logging.getLogger(__name__)

APK_NAME = "a11yadbui-bridge.apk"


def find_bundled_bridge(search_dirs: list[Path]) -> BundledBridge | None:
    """Return the bundled companion APK, or None if this build has none."""
    for base in search_dirs:
        directory = base / "resources" / "android-bridge"
        apk_path = directory / APK_NAME
        if not apk_path.is_file():
            continue
        try:
            info = json.loads((directory / "bridge.json").read_text(encoding="utf-8"))
            return BundledBridge(apk_path=apk_path, version_code=int(info["version_code"]))
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning("Ignoring bundled companion APK in %s: %s", directory, e)
    return None

"""Asynchronous update checker fetching remote release metadata."""

import json
import logging
import platform
import time
import urllib.request
from typing import Any

from PySide6.QtCore import QThread, Signal

from a11yadbui.core.models.update_info import UpdateInfo
from a11yadbui.infrastructure.updates.update_security import (
    is_allowed_download_url,
    is_installed_build,
    normalize_sha256,
    select_download,
)
from a11yadbui.localization import _

logger = logging.getLogger(__name__)

DEFAULT_UPDATE_JSON_URL = (
    "https://raw.githubusercontent.com/MesterPerfect/A11yAdbUI/master/update.json"
)


def _parse_version_tuple(v: str) -> tuple[int, ...]:
    """Parse version string into an integer tuple for reliable comparison."""
    clean = v.strip().lstrip("vV")
    parts: list[int] = []
    for segment in clean.split("."):
        digits = "".join(filter(str.isdigit, segment))
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_version_newer(latest: str, current: str) -> bool:
    """Compare two version strings, returning True if latest > current."""
    try:
        from packaging.version import parse as pkg_parse

        return pkg_parse(latest) > pkg_parse(current)
    except Exception:
        return _parse_version_tuple(latest) > _parse_version_tuple(current)


class UpdateChecker(QThread):
    """Asynchronously checks remote JSON manifest for newer application versions."""

    update_available = Signal(object)  # UpdateInfo
    no_update = Signal()
    error_occurred = Signal(str)

    def __init__(
        self,
        current_version: str,
        current_language: str = "ar",
        channel: str = "stable",
        manifest_url: str = DEFAULT_UPDATE_JSON_URL,
    ) -> None:
        super().__init__()
        self.current_version = current_version
        self.current_language = current_language
        self.channel = channel
        self.manifest_url = manifest_url

    def run(self) -> None:
        try:
            logger.info(
                "Checking for updates from: %s (channel: %s)", self.manifest_url, self.channel
            )
            url_nocache = f"{self.manifest_url}?t={int(time.time())}"
            req = urllib.request.Request(
                url_nocache,
                headers={"User-Agent": "A11yAdbUI-Desktop"},
            )

            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            channel_data: dict[str, Any] = data.get(self.channel, {})
            if not channel_data:
                logger.warning("Channel '%s' not present in update manifest.", self.channel)
                self.error_occurred.emit(
                    _("Update channel '{channel}' was not found.").format(channel=self.channel)
                )
                return

            latest_version = str(channel_data.get("version", "")).strip()
            if not latest_version:
                self.no_update.emit()
                return

            if is_version_newer(latest_version, self.current_version):
                notes_dict = channel_data.get("release_notes", {})
                release_date = str(channel_data.get("release_date", ""))

                # Fallback between preferred language and English
                notes = notes_dict.get(self.current_language, notes_dict.get("en", ""))
                if not notes and notes_dict:
                    notes = next(iter(notes_dict.values()), "")

                current_os = platform.system().lower()  # 'windows', 'darwin', or 'linux'
                os_downloads = channel_data.get("downloads", {}).get(current_os, {})

                # Installed (Inno Setup) builds get the installer; portable and source
                # runs get the portable archive. URL and hash come from the same variant.
                download_url, raw_hash = select_download(
                    os_downloads, prefer_installed=is_installed_build()
                )

                if not download_url:
                    self.error_occurred.emit(
                        _("No compatible download found for your operating system.")
                    )
                    return

                expected_hash = normalize_sha256(raw_hash)
                if not is_allowed_download_url(download_url) or expected_hash is None:
                    logger.error(
                        "Rejected update metadata: untrusted URL or missing/invalid SHA-256 "
                        "(url=%s)",
                        download_url,
                    )
                    self.error_occurred.emit(
                        _(
                            "The update information failed a security check and was ignored. "
                            "Please download updates manually from the official releases page."
                        )
                    )
                    return

                info = UpdateInfo(
                    version=latest_version,
                    release_notes=notes,
                    download_url=download_url,
                    expected_hash=expected_hash,
                    release_date=release_date,
                )
                logger.info("Update available: v%s (%s)", latest_version, download_url)
                self.update_available.emit(info)
            else:
                logger.info(
                    "Application is up to date (current: %s, latest: %s)",
                    self.current_version,
                    latest_version,
                )
                self.no_update.emit()

        except Exception as e:
            logger.warning("Update check failed: %s", e)
            self.error_occurred.emit(
                _("Failed to check for updates. Please check your internet connection.")
            )

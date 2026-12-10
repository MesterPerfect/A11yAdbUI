"""Disk cache for application icons received from the companion app."""

import logging
import re
from pathlib import Path

from a11yadbui.core.interfaces.bridge import IconCache

logger = logging.getLogger(__name__)

# The device chooses icon IDs, so only this form may become a file name.
_ICON_ID = re.compile(r"sha256:([0-9a-f]{64})")
MAX_ICONS = 3000


class DiskIconCache(IconCache):
    """Keeps one PNG file per icon ID. An app update gives its icon a new ID."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, icon_id: str) -> Path | None:
        match = _ICON_ID.fullmatch(icon_id)
        return self.directory / f"{match.group(1)}.png" if match else None

    def get(self, icon_id: str) -> bytes | None:
        """Return the stored icon, or None."""
        path = self._path(icon_id)
        try:
            return path.read_bytes() if path is not None else None
        except OSError:
            return None

    def put(self, icon_id: str, data: bytes) -> None:
        """Store an icon. Failing to store it only costs a download next time."""
        path = self._path(icon_id)
        if path is None:
            return
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(data)
            temporary.replace(path)
        except OSError as e:
            logger.debug("Could not store icon %s: %s", icon_id, e)

    def prune(self) -> None:
        """Remove the oldest icons once there are too many."""
        try:
            files = sorted(self.directory.glob("*.png"), key=lambda p: p.stat().st_mtime)
            for path in files[:-MAX_ICONS]:
                path.unlink()
        except OSError as e:
            logger.debug("Could not prune icon cache: %s", e)

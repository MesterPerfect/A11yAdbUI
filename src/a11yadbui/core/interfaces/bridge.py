"""Core interfaces for talking to the A11yAdbUI Android Bridge companion app."""

from typing import Protocol

from a11yadbui.core.models.bridge import BridgeApp


class BridgeConnection(Protocol):
    """An open connection to the companion app. Methods raise BridgeError on failure."""

    def ping(self) -> None:
        """Check that the companion app answers."""
        ...

    def get_apps(self) -> list[BridgeApp]:
        """Fetch every installed application."""
        ...

    def get_icon(self, package_name: str, size: int) -> bytes:
        """Fetch an application's icon as PNG data."""
        ...

    def close(self) -> None:
        """Close the connection."""
        ...


class BridgeConnector(Protocol):
    """Opens connections to the companion app through a forwarded local port."""

    def connect(self, port: int) -> BridgeConnection:
        """Connect to the port on this computer. Raises BridgeError on failure."""
        ...


class IconCache(Protocol):
    """Stores application icons between sessions."""

    def get(self, icon_id: str) -> bytes | None:
        """Return the stored icon, or None."""
        ...

    def put(self, icon_id: str, data: bytes) -> None:
        """Store an icon."""
        ...

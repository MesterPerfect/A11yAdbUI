"""Socket client for the companion app (see docs/android-bridge-protocol-v1.md)."""

import json
import socket
import struct
import uuid
from typing import Any

from a11yadbui.core.errors.adb_error import BridgeError, BridgeResponseError
from a11yadbui.core.interfaces.bridge import BridgeConnection, BridgeConnector
from a11yadbui.core.models.bridge import BridgeApp

FRAME_JSON = 0x01
FRAME_BINARY = 0x02
MAX_FRAME_SIZE = 10 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class SocketBridgeConnection(BridgeConnection):
    """Sends one request at a time over an ADB-forwarded socket."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock

    def ping(self) -> None:
        """Check that the companion app answers."""
        self._request_json("ping", {})

    def get_apps(self) -> list[BridgeApp]:
        """Fetch every installed application."""
        payload = self._request_json("get_apps", {"include_system": True, "launchable_only": False})
        apps = payload.get("apps")
        if not isinstance(apps, list):
            raise BridgeError("The companion app sent no application list")
        return [app for app in map(_parse_app, apps) if app is not None]

    def get_icon(self, package_name: str, size: int) -> bytes:
        """Fetch an application's icon as PNG data."""
        frame_type, response = self._request(
            "get_icon",
            {"package_name": package_name, "requested_size": size, "preferred_format": "png"},
        )
        if frame_type != FRAME_BINARY or not response.startswith(PNG_SIGNATURE):
            raise BridgeResponseError(f"The companion app sent no icon for {package_name}")
        return bytes(response)

    def close(self) -> None:
        """Close the connection."""
        self._sock.close()

    def _request_json(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        frame_type, response = self._request(action, payload)
        result = response.get("payload") if frame_type == FRAME_JSON else None
        if not isinstance(result, dict):
            raise BridgeError(f"The companion app sent an unexpected reply to {action}")
        return result

    def _request(self, action: str, payload: dict[str, Any]) -> tuple[int, Any]:
        """Send a request; return the frame type with the JSON object or the image data."""
        request_id = str(uuid.uuid4())
        body = json.dumps(
            {
                "version": 1,
                "request_id": request_id,
                "type": "request",
                "action": action,
                "payload": payload,
            }
        ).encode()
        try:
            self._sock.sendall(struct.pack(">IB", len(body), FRAME_JSON) + body)
            length, frame_type = struct.unpack(">IB", self._read(5))
            if length > MAX_FRAME_SIZE:
                raise BridgeError(f"The companion app sent a frame of {length} bytes")
            data = self._read(length)
        except OSError as e:
            raise BridgeError(f"Lost the connection to the companion app: {e}") from e

        if frame_type == FRAME_BINARY:
            reply_id: Any
            response: Any
            reply_id, response = _parse_binary(data)
        elif frame_type == FRAME_JSON:
            try:
                response = json.loads(data)
            except ValueError as e:
                raise BridgeError("The companion app sent invalid JSON") from e
            if not isinstance(response, dict):
                raise BridgeError("The companion app sent invalid JSON")
            reply_id = response.get("request_id")
        else:
            raise BridgeError(f"The companion app sent an unknown frame type {frame_type}")

        if reply_id != request_id:
            raise BridgeError("The companion app answered a different request")
        if frame_type == FRAME_JSON and response.get("success") is not True:
            raise BridgeResponseError(f"{action}: {response.get('error')}")
        return frame_type, response

    def _read(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            chunk = self._sock.recv(count - len(data))
            if not chunk:
                raise BridgeError("The companion app closed the connection")
            data += chunk
        return bytes(data)


class SocketBridgeConnector(BridgeConnector):
    """Connects to the companion app through a port opened by ``adb forward``."""

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def connect(self, port: int) -> SocketBridgeConnection:
        """Connect to the port on this computer. Raises BridgeError on failure."""
        try:
            return SocketBridgeConnection(
                socket.create_connection(("127.0.0.1", port), timeout=self.timeout)
            )
        except OSError as e:
            raise BridgeError(f"Could not connect to the companion app: {e}") from e


def _parse_app(raw: Any) -> BridgeApp | None:
    if not isinstance(raw, dict):
        return None
    package_name, label = raw.get("package_name"), raw.get("label")
    if not isinstance(package_name, str) or not isinstance(label, str):
        return None
    version_name, version_code = raw.get("version_name"), raw.get("version_code")
    icon_id = raw.get("icon_id")
    return BridgeApp(
        package_name=package_name,
        # A label must stay on one line in tables and messages.
        label=" ".join(label.split()),
        version_name=version_name if isinstance(version_name, str) and version_name else None,
        version_code=version_code if isinstance(version_code, int) else None,
        icon_id=icon_id if isinstance(icon_id, str) else None,
    )


def _parse_binary(data: bytes) -> tuple[str, bytes]:
    """Split an icon frame into its request ID and image data."""
    try:
        position = 1 + data[0]
        request_id = data[1:position].decode("ascii")
        position += 1 + data[position]  # MIME type
        position += 4  # width and height
        position += 1 + data[position]  # icon ID
    except (IndexError, UnicodeDecodeError) as e:
        raise BridgeError("The companion app sent an invalid icon") from e
    return request_id, data[position:]

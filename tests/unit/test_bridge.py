"""Tests for talking to the Android Bridge companion app."""

from __future__ import annotations

import hashlib
import json
import socket
import struct
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from a11yadbui.application.managers.bridge_manager import BridgeManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.core.errors.adb_error import BridgeError, BridgeResponseError
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbResult
from a11yadbui.core.models.bridge import BRIDGE_PACKAGE, BridgeApp, BridgeState, BundledBridge
from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.infrastructure.bridge import (
    DiskIconCache,
    SocketBridgeConnector,
    find_bundled_bridge,
)
from tests.mocks.fake_adb import FakeAdbClient

REPO_ROOT = Path(__file__).resolve().parents[2]
PNG = b"\x89PNG\r\n\x1a\n" + b"image"
ICON_A = "sha256:" + "a" * 64
ICON_B = "sha256:" + "b" * 64


def _ok(stdout: str = "") -> AdbResult:
    return AdbResult(exit_code=0, stdout=stdout, stderr="")


class FakeConnection:
    def __init__(self, connector: FakeConnector) -> None:
        self._connector = connector

    def ping(self) -> None:
        pass

    def get_apps(self) -> list[BridgeApp]:
        return self._connector.apps

    def get_icon(self, package_name: str, size: int) -> bytes:
        self._connector.icon_requests.append(package_name)
        error = self._connector.icon_errors.pop(package_name, None)
        if error is not None:
            raise error
        return PNG

    def close(self) -> None:
        self._connector.closed += 1


class FakeConnector:
    """Refuses the first ``refusals`` connections."""

    def __init__(self, apps: list[BridgeApp] | None = None, refusals: int = 0) -> None:
        self.apps = apps or []
        self.refusals = refusals
        self.icon_requests: list[str] = []
        self.icon_errors: dict[str, BridgeError] = {}
        self.opened = 0
        self.closed = 0

    def connect(self, port: int) -> FakeConnection:
        if self.refusals > 0:
            self.refusals -= 1
            raise BridgeError("refused")
        self.opened += 1
        return FakeConnection(self)


def _manager(
    tmp_path: Path,
    connector: FakeConnector | None = None,
    **responses: str,
) -> tuple[BridgeManager, FakeAdbClient]:
    adb = FakeAdbClient(responses={"forward tcp:0": _ok("40123\n"), "am start": _ok("Starting")})
    adb.responses.update({key.replace("__", " "): _ok(value) for key, value in responses.items()})
    manager = BridgeManager(
        adb_client=adb,
        connector=connector or FakeConnector(),
        icon_cache=DiskIconCache(tmp_path / "icons"),
        bundled=BundledBridge(tmp_path / "bridge.apk", version_code=2),
    )
    return manager, adb


# --- Detecting the companion app ---


@pytest.mark.parametrize(
    ("sdk", "packages", "expected"),
    [
        ("34\n", f"package:{BRIDGE_PACKAGE} versionCode:2\n", BridgeState.INSTALLED),
        ("34\n", f"package:{BRIDGE_PACKAGE} versionCode:1\n", BridgeState.OUTDATED),
        ("34\n", "", BridgeState.NOT_INSTALLED),
        ("34\n", f"package:{BRIDGE_PACKAGE}.other versionCode:9\n", BridgeState.NOT_INSTALLED),
        ("28\n", "", BridgeState.UNSUPPORTED),
        ("", "", BridgeState.UNKNOWN),
    ],
)
def test_state(tmp_path: Path, sdk: str, packages: str, expected: BridgeState) -> None:
    manager, _adb = _manager(tmp_path, getprop=sdk, pm__list=packages)
    assert manager.get_state("dev") is expected


def test_state_is_unknown_when_device_cannot_be_queried(tmp_path: Path) -> None:
    manager, adb = _manager(tmp_path, getprop="34")
    adb.responses["pm list"] = AdbResult(exit_code=1, stdout="", stderr="device offline")
    assert manager.get_state("dev") is BridgeState.UNKNOWN


# --- Connecting ---


def test_running_app_is_not_started_again(tmp_path: Path) -> None:
    app = BridgeApp("com.a", "A")
    connector = FakeConnector([app])
    manager, adb = _manager(tmp_path, connector)

    assert manager.get_apps("dev") == [app]
    commands = [" ".join([c.command, *c.arguments]) for c in adb.executed_commands]
    assert commands == [
        "forward tcp:0 localabstract:a11yadbui_bridge",
        "forward --remove tcp:40123",
    ]
    assert connector.opened == connector.closed == 1


def test_stopped_app_is_started(tmp_path: Path) -> None:
    app = BridgeApp("com.a", "A")
    manager, adb = _manager(tmp_path, FakeConnector([app], refusals=1))

    assert manager.get_apps("dev") == [app]
    assert any("start-foreground-service" in c.arguments for c in adb.executed_commands)


def test_forward_is_removed_when_connecting_fails(tmp_path: Path) -> None:
    manager, adb = _manager(tmp_path, FakeConnector(refusals=99), am__start="Error: Not found")

    assert manager.get_apps("dev") == []
    assert adb.executed_commands[1].arguments == ["--remove", "tcp:40123"]


def test_wait_until_ready_gives_up(tmp_path: Path) -> None:
    manager, _adb = _manager(tmp_path, FakeConnector(refusals=99))
    assert manager.wait_until_ready("dev", timeout=0) is False


# --- Icons ---


def _load(manager: BridgeManager, packages: list[PackageInfo]) -> dict[str, bytes]:
    icons: dict[str, bytes] = {}
    manager.load_icons("dev", packages, icons.update, lambda: False)
    return icons


def test_icons_are_downloaded_once(tmp_path: Path) -> None:
    connector = FakeConnector()
    manager, _adb = _manager(tmp_path, connector)
    packages = [PackageInfo("com.a", icon_id=ICON_A), PackageInfo("com.none")]

    assert _load(manager, packages) == {ICON_A: PNG}
    assert _load(manager, packages) == {ICON_A: PNG}
    assert connector.icon_requests == ["com.a"]


def test_app_without_icon_does_not_stop_the_others(tmp_path: Path) -> None:
    connector = FakeConnector()
    connector.icon_errors["com.a"] = BridgeResponseError("ICON_NOT_FOUND")
    manager, _adb = _manager(tmp_path, connector)
    packages = [PackageInfo("com.a", icon_id=ICON_A), PackageInfo("com.b", icon_id=ICON_B)]

    assert _load(manager, packages) == {ICON_B: PNG}
    assert connector.opened == 1


def test_icons_continue_after_the_connection_breaks(tmp_path: Path) -> None:
    connector = FakeConnector()
    connector.icon_errors["com.b"] = BridgeError("closed")
    manager, _adb = _manager(tmp_path, connector)
    packages = [PackageInfo("com.a", icon_id=ICON_A), PackageInfo("com.b", icon_id=ICON_B)]

    assert _load(manager, packages) == {ICON_A: PNG, ICON_B: PNG}
    assert connector.icon_requests == ["com.a", "com.b", "com.b"]


def test_icon_loading_can_be_stopped(tmp_path: Path) -> None:
    connector = FakeConnector()
    manager, _adb = _manager(tmp_path, connector)
    manager.load_icons(
        "dev", [PackageInfo("com.a", icon_id=ICON_A)], lambda icons: None, lambda: True
    )
    assert connector.icon_requests == []


def test_icon_cache_rejects_ids_that_are_not_hashes(tmp_path: Path) -> None:
    cache = DiskIconCache(tmp_path / "icons")
    for icon_id in ("sha256:../../evil", "../evil", "", ICON_A + "\n"):
        cache.put(icon_id, b"x")
        assert cache.get(icon_id) is None
    assert list(tmp_path.iterdir()) == []


# --- Application list and installation ---


def _package_manager(bridge: BridgeManager, adb: FakeAdbClient) -> PackageManager:
    state = ApplicationState()
    bus = EventBus()
    return PackageManager(adb, OperationManager(bus, state), bus, state, bridge)


def test_list_packages_uses_real_names(tmp_path: Path) -> None:
    connector = FakeConnector(
        [BridgeApp("com.a", "Zebra", "1.5", 15, ICON_A), BridgeApp("com.b", "apple", "2", 2)]
    )
    manager, adb = _manager(tmp_path, connector)
    adb.responses["-d"] = _ok()
    adb.responses["-f"] = _ok(
        f"package:/data/a.apk=com.a\npackage:/data/b.apk=com.b\npackage:/x.apk={BRIDGE_PACKAGE}\n"
    )

    packages = _package_manager(manager, adb).list_packages("dev")

    assert [p.display_name for p in packages] == ["apple", BRIDGE_PACKAGE, "Zebra"]
    zebra = packages[-1]
    assert (zebra.version_name, zebra.version_code, zebra.icon_id) == ("1.5", 15, ICON_A)


def test_list_packages_does_not_contact_a_missing_companion_app(tmp_path: Path) -> None:
    connector = FakeConnector()
    manager, adb = _manager(tmp_path, connector)
    adb.responses["-f"] = _ok("package:/data/a.apk=com.a\n")

    packages = _package_manager(manager, adb).list_packages("dev")

    assert [p.display_name for p in packages] == ["com.a"]
    assert not any(c.command == "forward" for c in adb.executed_commands)


def test_install_opens_the_app_and_connects(tmp_path: Path) -> None:
    manager, adb = _manager(tmp_path, install="Success")
    (tmp_path / "bridge.apk").write_bytes(b"apk")
    messages: list[str] = []

    result = _package_manager(manager, adb).install_bridge("dev", messages.append)

    assert result.success is True
    assert adb.executed_commands[0].arguments == ["-r", str(tmp_path / "bridge.apk")]
    assert adb.executed_commands[1].arguments[-1] == f"{BRIDGE_PACKAGE}/.MainActivity"
    assert "notifications" in messages[0]


def test_failed_install_is_reported(tmp_path: Path) -> None:
    manager, adb = _manager(tmp_path, install="Failure [INSTALL_FAILED_USER_RESTRICTED]")
    (tmp_path / "bridge.apk").write_bytes(b"apk")

    result = _package_manager(manager, adb).install_bridge("dev", lambda message: None)

    assert result.success is False
    assert len(adb.executed_commands) == 1


# --- The bundled APK ---


def test_bundled_apk_matches_its_description() -> None:
    bundled = find_bundled_bridge([REPO_ROOT])
    assert bundled is not None
    info = json.loads(bundled.apk_path.with_name("bridge.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(bundled.apk_path.read_bytes()).hexdigest() == info["sha256"]
    assert bundled.version_code == info["version_code"]


def test_broken_bundle_is_ignored(tmp_path: Path) -> None:
    folder = tmp_path / "resources" / "android-bridge"
    folder.mkdir(parents=True)
    (folder / "a11yadbui-bridge.apk").write_bytes(b"apk")
    (folder / "bridge.json").write_text("{}", encoding="utf-8")
    assert find_bundled_bridge([tmp_path]) is None


# --- Wire protocol ---


def _frame(frame_type: int, payload: bytes) -> bytes:
    return struct.pack(">IB", len(payload), frame_type) + payload


def _json_reply(request: dict[str, Any], **fields: Any) -> bytes:
    body = {"request_id": request["request_id"], "success": True, "payload": {}, **fields}
    return _frame(1, json.dumps(body).encode())


def _icon_reply(request: dict[str, Any], image: bytes) -> bytes:
    request_id, mime, icon_id = request["request_id"].encode(), b"image/png", ICON_A.encode()
    return _frame(
        2,
        bytes([len(request_id)])
        + request_id
        + bytes([len(mime)])
        + mime
        + struct.pack(">HH", 96, 96)
        + bytes([len(icon_id)])
        + icon_id
        + image,
    )


@pytest.fixture
def serve() -> Any:
    """Start a fake companion app that answers one request with ``reply(request)``."""
    server = socket.create_server(("127.0.0.1", 0))

    def start(reply: Callable[[dict[str, Any]], bytes]) -> int:
        def run() -> None:
            client, _address = server.accept()
            with client, client.makefile("rb") as stream:
                length, _type = struct.unpack(">IB", stream.read(5))
                client.sendall(reply(json.loads(stream.read(length))))

        threading.Thread(target=run, daemon=True).start()
        return int(server.getsockname()[1])

    yield start
    server.close()


def test_get_apps_over_socket(serve: Any) -> None:
    requests: list[dict[str, Any]] = []

    def reply(request: dict[str, Any]) -> bytes:
        requests.append(request)
        apps = [
            {"package_name": "com.a", "label": "واتساب\n", "version_code": 3, "icon_id": ICON_A},
            {"package_name": "com.broken"},
            "junk",
        ]
        return _json_reply(request, payload={"apps": apps})

    connection = SocketBridgeConnector(timeout=5).connect(serve(reply))
    assert connection.get_apps() == [BridgeApp("com.a", "واتساب", None, 3, ICON_A)]
    assert requests[0]["action"] == "get_apps"
    assert requests[0]["payload"] == {"include_system": True, "launchable_only": False}
    connection.close()


def test_get_icon_over_socket(serve: Any) -> None:
    connection = SocketBridgeConnector(timeout=5).connect(serve(lambda r: _icon_reply(r, PNG)))
    assert connection.get_icon("com.a", 96) == PNG
    connection.close()


def test_error_reply_keeps_the_connection_usable(serve: Any) -> None:
    port = serve(lambda r: _json_reply(r, success=False, error={"code": "ICON_NOT_FOUND"}))
    connection = SocketBridgeConnector(timeout=5).connect(port)
    with pytest.raises(BridgeResponseError, match="ICON_NOT_FOUND"):
        connection.get_icon("com.a", 96)
    connection.close()


@pytest.mark.parametrize(
    "reply",
    [
        lambda r: b"",
        lambda r: _json_reply(r)[:-1],
        lambda r: _json_reply({"request_id": "other"}),
        lambda r: _frame(1, b"not json"),
        lambda r: _frame(1, b"[]"),
        lambda r: _frame(7, b"{}"),
        lambda r: struct.pack(">IB", 0xFFFFFFFF, 1),
        lambda r: _frame(2, b"\xff"),
    ],
    ids=["closed", "cut off", "wrong id", "bad json", "not object", "type", "too big", "bad icon"],
)
def test_broken_replies_raise_bridge_error(
    serve: Any, reply: Callable[[dict[str, Any]], bytes]
) -> None:
    connection = SocketBridgeConnector(timeout=5).connect(serve(reply))
    with pytest.raises(BridgeError):
        connection.ping()
    connection.close()

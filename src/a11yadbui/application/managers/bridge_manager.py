"""BridgeManager coordinating the Android Bridge companion app on connected devices."""

import logging
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.errors.adb_error import BridgeError, BridgeResponseError
from a11yadbui.core.interfaces.adb import AdbClient, AdbResult
from a11yadbui.core.interfaces.bridge import BridgeConnection, BridgeConnector, IconCache
from a11yadbui.core.models.bridge import (
    BRIDGE_MIN_SDK,
    BRIDGE_PACKAGE,
    BridgeApp,
    BridgeState,
    BundledBridge,
)
from a11yadbui.core.models.package_info import PackageInfo

logger = logging.getLogger(__name__)

SOCKET_NAME = "localabstract:a11yadbui_bridge"
ICON_SIZE = 96
ICON_BATCH = 25
START_TIMEOUT = 8.0
POLL_INTERVAL = 0.5


class BridgeManager:
    """Detects and starts the companion app, and fetches app names and icons from it.

    Every method blocks on ADB or the network and must run outside the UI thread.
    """

    def __init__(
        self,
        adb_client: AdbClient,
        connector: BridgeConnector,
        icon_cache: IconCache,
        bundled: BundledBridge | None = None,
    ) -> None:
        self.adb_client = adb_client
        self.connector = connector
        self.icon_cache = icon_cache
        self.bundled = bundled

    def get_state(self, serial: str) -> BridgeState:
        """Report whether the companion app is installed and up to date."""
        sdk = self._shell(serial, "getprop", "ro.build.version.sdk").stdout.strip()
        if not sdk.isdigit():
            return BridgeState.UNKNOWN
        if int(sdk) < BRIDGE_MIN_SDK:
            return BridgeState.UNSUPPORTED

        result = self._shell(serial, "pm", "list", "packages", "--show-versioncode", BRIDGE_PACKAGE)
        if not result.success:
            return BridgeState.UNKNOWN
        match = re.search(
            rf"^package:{re.escape(BRIDGE_PACKAGE)}\s+versionCode:(\d+)", result.stdout, re.M
        )
        if match is None:
            return BridgeState.NOT_INSTALLED
        if self.bundled is not None and int(match.group(1)) < self.bundled.version_code:
            return BridgeState.OUTDATED
        return BridgeState.INSTALLED

    def open_app(self, serial: str) -> None:
        """Open the companion app on the device. It asks for its permissions and starts."""
        self._shell(serial, "am", "start", "-n", f"{BRIDGE_PACKAGE}/.MainActivity")

    def wait_until_ready(self, serial: str, timeout: float) -> bool:
        """Wait until the companion app answers."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                with self._connection(serial) as connection:
                    connection.ping()
                return True
            except BridgeError as e:
                logger.debug("Companion app on %s is not ready: %s", serial, e)
            if time.monotonic() >= deadline:
                return False
            time.sleep(POLL_INTERVAL)

    def get_apps(self, serial: str) -> list[BridgeApp]:
        """Fetch app names, starting the companion app if needed. Returns [] on failure."""
        try:
            return self._fetch_apps(serial)
        except BridgeError as e:
            logger.info("Companion app on %s is not answering: %s", serial, e)
        if not self._start_service(serial) or not self.wait_until_ready(serial, START_TIMEOUT):
            return []
        try:
            return self._fetch_apps(serial)
        except BridgeError as e:
            logger.warning("Could not read apps from the companion app on %s: %s", serial, e)
            return []

    def load_icons(
        self,
        serial: str,
        packages: list[PackageInfo],
        on_icons: Callable[[dict[str, bytes]], None],
        is_stopped: Callable[[], bool],
    ) -> None:
        """Pass the packages' icons to ``on_icons`` in batches, as {icon ID: PNG data}."""
        cached: dict[str, bytes] = {}
        missing: list[tuple[str, str]] = []
        for package in packages:
            if package.icon_id is None:
                continue
            data = self.icon_cache.get(package.icon_id)
            if data is not None:
                cached[package.icon_id] = data
            else:
                missing.append((package.package_name, package.icon_id))
        if cached and not is_stopped():
            on_icons(cached)
        if not missing:
            return

        # Once more with whatever is left if the connection breaks.
        for _attempt in range(2):
            try:
                with self._connection(serial) as connection:
                    self._download_icons(connection, missing, on_icons, is_stopped)
                return
            except BridgeError as e:
                logger.warning("Loading icons from %s was interrupted: %s", serial, e)
            if is_stopped():
                return

    def _download_icons(
        self,
        connection: BridgeConnection,
        missing: list[tuple[str, str]],
        on_icons: Callable[[dict[str, bytes]], None],
        is_stopped: Callable[[], bool],
    ) -> None:
        """Download icons, removing from ``missing`` those that are done."""
        batch: dict[str, bytes] = {}
        try:
            while missing and not is_stopped():
                package_name, icon_id = missing[0]
                try:
                    data = connection.get_icon(package_name, ICON_SIZE)
                except BridgeResponseError as e:
                    logger.debug("No icon: %s", e)
                else:
                    self.icon_cache.put(icon_id, data)
                    batch[icon_id] = data
                del missing[0]
                if len(batch) >= ICON_BATCH:
                    on_icons(batch)
                    batch = {}
        finally:
            if batch and not is_stopped():
                on_icons(batch)

    def _fetch_apps(self, serial: str) -> list[BridgeApp]:
        with self._connection(serial) as connection:
            return connection.get_apps()

    def _start_service(self, serial: str) -> bool:
        """Start the companion app without showing it on the device's screen."""
        result = self._shell(
            serial,
            "am",
            "start-foreground-service",
            "-n",
            f"{BRIDGE_PACKAGE}/.service.BridgeService",
        )
        output = result.stdout + result.stderr
        if result.success and "Error" not in output and "Exception" not in output:
            return True
        logger.warning("Could not start the companion app on %s: %s", serial, output.strip())
        return False

    @contextmanager
    def _connection(self, serial: str) -> Iterator[BridgeConnection]:
        """Open a connection over a temporary forwarded port. Raises BridgeError."""
        result = self._adb(serial, "forward", "tcp:0", SOCKET_NAME)
        port = result.stdout.strip()
        if not result.success or not port.isdigit():
            raise BridgeError(f"adb forward failed: {(result.stderr or port).strip()}")
        try:
            connection = self.connector.connect(int(port))
            try:
                yield connection
            finally:
                connection.close()
        finally:
            self._adb(serial, "forward", "--remove", f"tcp:{port}")

    def _shell(self, serial: str, *arguments: str) -> AdbResult:
        return self._adb(serial, "shell", *arguments)

    def _adb(self, serial: str, command: str, *arguments: str) -> AdbResult:
        return self.adb_client.execute_command(
            AdbCommand(command=command, arguments=list(arguments), target_device=serial),
            target_device=serial,
            timeout=15.0,
        )

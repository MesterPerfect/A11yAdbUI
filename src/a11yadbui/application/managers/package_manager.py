"""PackageManager application manager coordinating package operations."""

import dataclasses
import logging
from collections.abc import Callable
from pathlib import Path

from a11yadbui.application.managers.bridge_manager import BridgeManager
from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.core.commands.adb_command import AdbCommand
from a11yadbui.core.errors.adb_error import explain_adb_install_error
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbClient
from a11yadbui.core.models.bridge import BRIDGE_PACKAGE
from a11yadbui.core.models.package_info import PackageInfo
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.operations.operation_result import OperationError, OperationResult
from a11yadbui.core.state.application_state import ApplicationState
from a11yadbui.localization import _

logger = logging.getLogger(__name__)

SYSTEM_PATH_PREFIXES = (
    "/system",
    "/vendor",
    "/product",
    "/apex",
    "/system_ext",
    "/odm",
    "/oem",
)

BRIDGE_FIRST_START_TIMEOUT = 30.0


class PackageManager:
    """Coordinates Android package querying, installation, and lifecycle management."""

    def __init__(
        self,
        adb_client: AdbClient,
        operation_manager: OperationManager,
        event_bus: EventBus,
        state: ApplicationState,
        bridge_manager: BridgeManager | None = None,
    ) -> None:
        self.adb_client = adb_client
        self.bridge_manager = bridge_manager
        self.operation_manager = operation_manager
        self.event_bus = event_bus
        self.state = state

    def list_packages(self, serial: str, filter_type: str = "all") -> list[PackageInfo]:
        """Fetch installed packages efficiently using structured ADB queries.

        Args:
            serial: Serial of target Android device.
            filter_type: "all", "user", or "system".

        Returns:
            List of PackageInfo domain objects.
        """
        logger.debug("Listing packages for device %s (filter: %s)", serial, filter_type)
        # 1. Query full package list with APK paths: "pm list packages -f -u"
        cmd_f = AdbCommand(
            command="shell",
            arguments=["pm", "list", "packages", "-f", "-u"],
            target_device=serial,
        )
        res_f = self.adb_client.execute_command(cmd_f, target_device=serial)
        if not res_f.success and not res_f.stdout:
            logger.warning(
                "Failed to query package list for device %s (exit: %d)", serial, res_f.exit_code
            )
            return []

        # 2. Query disabled packages: "pm list packages -d"
        cmd_d = AdbCommand(
            command="shell",
            arguments=["pm", "list", "packages", "-d"],
            target_device=serial,
        )
        res_d = self.adb_client.execute_command(cmd_d, target_device=serial)
        disabled_packages: set[str] = set()
        if res_d.success and res_d.stdout:
            for line in res_d.stdout.splitlines():
                line = line.strip()
                if line.startswith("package:"):
                    disabled_packages.add(line[len("package:") :].strip())

        packages: list[PackageInfo] = []
        for line in res_f.stdout.splitlines():
            line = line.strip()
            if not line.startswith("package:"):
                continue

            entry = line[len("package:") :].strip()
            # Format is "/path/to/apk=com.example.package"
            if "=" in entry:
                code_path, package_name = entry.rsplit("=", 1)
                code_path = code_path.strip()
                package_name = package_name.strip()
            else:
                code_path = None
                package_name = entry

            if not package_name:
                continue

            is_system = False
            if code_path:
                is_system = any(code_path.startswith(prefix) for prefix in SYSTEM_PATH_PREFIXES)

            is_enabled = package_name not in disabled_packages

            # Apply filter
            if filter_type == "user" and is_system:
                continue
            if filter_type == "system" and not is_system:
                continue

            packages.append(
                PackageInfo(
                    package_name=package_name,
                    code_path=code_path,
                    is_system_app=is_system,
                    is_enabled=is_enabled,
                )
            )

        packages = self._add_bridge_metadata(serial, packages)
        packages.sort(key=lambda p: (p.display_name.casefold(), p.package_name))
        logger.info(
            "Found %d packages on device %s (filter: %s)", len(packages), serial, filter_type
        )
        return packages

    def _add_bridge_metadata(self, serial: str, packages: list[PackageInfo]) -> list[PackageInfo]:
        """Add real names, versions and icon IDs if the device has the companion app."""
        if self.bridge_manager is None or not any(
            p.package_name == BRIDGE_PACKAGE and p.is_enabled for p in packages
        ):
            return packages
        apps = {app.package_name: app for app in self.bridge_manager.get_apps(serial)}
        return [
            dataclasses.replace(
                package,
                label=app.label,
                version_name=app.version_name,
                version_code=app.version_code,
                icon_id=app.icon_id,
            )
            if (app := apps.get(package.package_name)) is not None
            else package
            for package in packages
        ]

    def install_bridge(self, serial: str, report: Callable[[str], None]) -> OperationResult:
        """Install the bundled companion app, open it, and wait until it answers."""
        bridge = self.bridge_manager
        if bridge is None or bridge.bundled is None:
            return OperationResult(
                success=False,
                error=OperationError(message=_("This copy of A11yAdbUI has no companion app.")),
            )
        result = self.install_apk(serial, bridge.bundled.apk_path)
        if not result.success:
            return result

        bridge.open_app(serial)
        report(
            _(
                "The companion app is installed. "
                "If your device asks to allow notifications, accept the request."
            )
        )
        if bridge.wait_until_ready(serial, BRIDGE_FIRST_START_TIMEOUT):
            return OperationResult(
                success=True,
                data=_("Connected to the companion app. Loading app names and icons."),
            )
        return OperationResult(
            success=False,
            error=OperationError(
                message=_(
                    "The companion app was installed but is not answering. Unlock the device, "
                    "open A11yAdbUI Android Bridge, then refresh the applications list."
                )
            ),
        )

    def get_package_details(self, serial: str, package_name: str) -> PackageInfo:
        """Fetch detailed metadata for a specific package via dumpsys."""
        cmd = AdbCommand(
            command="shell",
            arguments=["dumpsys", "package", package_name],
            target_device=serial,
        )
        res = self.adb_client.execute_command(cmd, target_device=serial)
        version_name: str | None = None
        version_code: int | None = None
        installer: str | None = None
        code_path: str | None = None
        is_system = False
        is_enabled = True

        if res.success and res.stdout:
            for raw_line in res.stdout.splitlines():
                line = raw_line.strip()
                if line.startswith("versionName="):
                    version_name = line.split("=", 1)[1].strip()
                elif line.startswith("versionCode="):
                    parts = line.split("=", 1)[1].strip().split()
                    try:
                        version_code = int(parts[0])
                    except (ValueError, IndexError):
                        pass
                elif line.startswith("installerPackageName="):
                    installer = line.split("=", 1)[1].strip() or None
                elif line.startswith("codePath="):
                    code_path = line.split("=", 1)[1].strip()
                    if code_path:
                        is_system = any(
                            code_path.startswith(prefix) for prefix in SYSTEM_PATH_PREFIXES
                        )
                elif "enabled=2" in line or "enabled=3" in line or "enabled=4" in line:
                    is_enabled = False

        return PackageInfo(
            package_name=package_name,
            version_name=version_name,
            version_code=version_code,
            is_system_app=is_system,
            is_enabled=is_enabled,
            installer=installer,
            code_path=code_path,
        )

    def install_apk(
        self,
        serial: str,
        apk_path: Path | str,
        reinstall: bool = True,
        cancellation_token: CancellationToken | None = None,
    ) -> OperationResult:
        """Install an APK file onto the target device."""
        path = Path(apk_path)
        logger.info("Installing APK %s onto device %s (reinstall=%s)", path.name, serial, reinstall)
        if not path.exists():
            logger.warning("APK file not found: %s", path)
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("The selected APK file could not be found."),
                    technical_details=f"File does not exist: {path}",
                ),
            )
        if not path.is_file():
            logger.warning("APK path is not a file: %s", path)
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("The selected path is not a valid file."),
                    technical_details=f"Path is not a regular file: {path}",
                ),
            )

        args = ["-r", str(path)] if reinstall else [str(path)]
        cmd = AdbCommand(command="install", arguments=args, target_device=serial)

        res = self.adb_client.execute_command(
            cmd,
            target_device=serial,
            cancellation_token=cancellation_token,
        )

        output = (res.stdout + " " + res.stderr).strip()
        if cancellation_token and cancellation_token.is_cancelled:
            logger.info("APK installation cancelled by user for %s on device %s", path.name, serial)
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("APK installation was cancelled."),
                    technical_details="Cancelled by user.",
                    is_cancelled=True,
                ),
            )

        if "Success" in res.stdout:
            logger.info("Successfully installed APK %s on device %s", path.name, serial)
            return OperationResult(
                success=True,
                data=_("Application installed successfully."),
            )

        explanation = explain_adb_install_error(output)
        logger.error(
            "Failed to install APK %s on device %s: %s (exit: %d)",
            path.name,
            serial,
            explanation,
            res.exit_code,
        )
        return OperationResult(
            success=False,
            error=OperationError(
                message=explanation,
                technical_details=output or f"Exit code {res.exit_code}",
                exit_code=res.exit_code,
            ),
        )

    def uninstall_package(
        self,
        serial: str,
        package_name: str,
        keep_data: bool = False,
        force_system: bool = False,
    ) -> OperationResult:
        """Uninstall an application, optionally trying stronger system-app fallbacks."""
        logger.info(
            "Uninstalling package %s from device %s (keep_data=%s, force_system=%s)",
            package_name,
            serial,
            keep_data,
            force_system,
        )
        args = ["-k", package_name] if keep_data else [package_name]
        cmd = AdbCommand(command="uninstall", arguments=args, target_device=serial)
        res = self.adb_client.execute_command(cmd, target_device=serial)

        output = (res.stdout + " " + res.stderr).strip()
        if "Success" in res.stdout:
            logger.info("Successfully uninstalled package %s from device %s", package_name, serial)
            return OperationResult(
                success=True,
                data=_("Package '{package_name}' uninstalled successfully.").format(
                    package_name=package_name
                ),
            )

        if not force_system:
            logger.error(
                "Failed to uninstall package %s from device %s: %s", package_name, serial, output
            )
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_("Could not uninstall '{package_name}'.").format(
                        package_name=package_name
                    ),
                    technical_details=output,
                ),
            )

        return self._uninstall_system_fallbacks(
            serial=serial,
            package_name=package_name,
            keep_data=keep_data,
            initial_output=output,
        )

    def _uninstall_system_fallbacks(
        self,
        *,
        serial: str,
        package_name: str,
        keep_data: bool,
        initial_output: str,
    ) -> OperationResult:
        """Try stronger non-root ADB removal/disable commands for stubborn system apps."""
        attempts: list[str] = [f"adb uninstall: {initial_output or 'failed'}"]

        # 1 & 2: User-0 package removal via `pm uninstall` then `cmd package uninstall`
        user0_base = (
            ["uninstall", "-k", "--user", "0", package_name]
            if keep_data
            else [
                "uninstall",
                "--user",
                "0",
                package_name,
            ]
        )
        user0_commands: list[tuple[str, list[str]]] = [
            ("pm uninstall --user 0", ["pm", *user0_base]),
            ("cmd package uninstall --user 0", ["cmd", "package", *user0_base]),
        ]
        for label, shell_args in user0_commands:
            res = self.adb_client.execute_command(
                AdbCommand(command="shell", arguments=shell_args, target_device=serial),
                target_device=serial,
            )
            out = (res.stdout + " " + res.stderr).strip()
            if "Success" in res.stdout:
                logger.info(
                    "Successfully uninstalled system package %s on %s via '%s'",
                    package_name,
                    serial,
                    label,
                )
                return OperationResult(
                    success=True,
                    data=_(
                        "Package '{package_name}' uninstalled for the current user (user 0)."
                    ).format(package_name=package_name),
                )
            attempts.append(f"{label}: {out or f'exit {res.exit_code}'}")

        # 3: Disable for user 0 when OEM firmware blocks uninstall (e.g. MIUI protected apps)
        disable_res = self.adb_client.execute_command(
            AdbCommand(
                command="shell",
                arguments=["pm", "disable-user", "--user", "0", package_name],
                target_device=serial,
            ),
            target_device=serial,
        )
        disable_out = (disable_res.stdout + " " + disable_res.stderr).strip()
        if disable_res.success and (
            "disabled" in disable_out.lower() or "new state" in disable_out.lower()
        ):
            logger.info(
                "Disabled protected system package %s for user 0 on %s", package_name, serial
            )
            return OperationResult(
                success=True,
                data=_(
                    "Could not uninstall '{package_name}' due to system restrictions, "
                    "so it was disabled for the current user instead."
                ).format(package_name=package_name),
            )
        attempts.append(
            f"pm disable-user --user 0: {disable_out or f'exit {disable_res.exit_code}'}"
        )

        # 4: Hide package as final non-root fallback
        hide_res = self.adb_client.execute_command(
            AdbCommand(
                command="shell",
                arguments=["pm", "hide", "--user", "0", package_name],
                target_device=serial,
            ),
            target_device=serial,
        )
        hide_out = (hide_res.stdout + " " + hide_res.stderr).strip()
        if hide_res.success and "hidden state: true" in hide_out.lower():
            logger.info("Hid protected system package %s for user 0 on %s", package_name, serial)
            return OperationResult(
                success=True,
                data=_(
                    "Could not uninstall '{package_name}' due to system restrictions, "
                    "so it was hidden for the current user instead."
                ).format(package_name=package_name),
            )
        attempts.append(f"pm hide --user 0: {hide_out or f'exit {hide_res.exit_code}'}")

        details = "\n".join(attempts)
        logger.error(
            "All system removal attempts failed for %s on %s:\n%s",
            package_name,
            serial,
            details,
        )
        return OperationResult(
            success=False,
            error=OperationError(
                message=_(
                    "Could not remove or disable '{package_name}'. This system package is "
                    "protected by the device firmware and cannot be removed without root access."
                ).format(package_name=package_name),
                technical_details=details,
            ),
        )

    def clear_data(self, serial: str, package_name: str) -> OperationResult:
        """Clear application data and cache."""
        cmd = AdbCommand(
            command="shell",
            arguments=["pm", "clear", package_name],
            target_device=serial,
        )
        res = self.adb_client.execute_command(cmd, target_device=serial)

        output = (res.stdout + " " + res.stderr).strip()
        if "Success" in res.stdout:
            return OperationResult(
                success=True,
                data=_("Application data cleared for '{package_name}'.").format(
                    package_name=package_name
                ),
            )

        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Could not clear data for '{package_name}'.").format(
                    package_name=package_name
                ),
                technical_details=output,
            ),
        )

    def force_stop(self, serial: str, package_name: str) -> OperationResult:
        """Force stop a running application."""
        cmd = AdbCommand(
            command="shell",
            arguments=["am", "force-stop", package_name],
            target_device=serial,
        )
        res = self.adb_client.execute_command(cmd, target_device=serial)

        if res.success:
            return OperationResult(
                success=True,
                data=_("Force stopped '{package_name}'.").format(package_name=package_name),
            )

        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Could not force stop '{package_name}'.").format(
                    package_name=package_name
                ),
                technical_details=res.stderr or res.stdout,
            ),
        )

    def enable_package(self, serial: str, package_name: str) -> OperationResult:
        """Enable a disabled package."""
        cmd = AdbCommand(
            command="shell",
            arguments=["pm", "enable", package_name],
            target_device=serial,
        )
        res = self.adb_client.execute_command(cmd, target_device=serial)

        output = (res.stdout + " " + res.stderr).strip()
        if res.success and ("enabled" in output.lower() or "new state" in output.lower()):
            return OperationResult(
                success=True,
                data=_("Package '{package_name}' enabled successfully.").format(
                    package_name=package_name
                ),
            )

        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Could not enable '{package_name}'.").format(package_name=package_name),
                technical_details=output,
            ),
        )

    def disable_package(self, serial: str, package_name: str) -> OperationResult:
        """Disable an application package for user 0."""
        cmd = AdbCommand(
            command="shell",
            arguments=["pm", "disable-user", "--user", "0", package_name],
            target_device=serial,
        )
        res = self.adb_client.execute_command(cmd, target_device=serial)

        output = (res.stdout + " " + res.stderr).strip()
        if res.success and ("disabled" in output.lower() or "new state" in output.lower()):
            return OperationResult(
                success=True,
                data=_("Package '{package_name}' disabled successfully.").format(
                    package_name=package_name
                ),
            )

        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Could not disable '{package_name}'.").format(package_name=package_name),
                technical_details=output,
            ),
        )

    def launch_package(self, serial: str, package_name: str) -> OperationResult:
        """Launch the default launcher activity of an application using monkey."""
        cmd = AdbCommand(
            command="shell",
            arguments=["monkey", "-p", package_name, "-c", "android.intent.category.LAUNCHER", "1"],
            target_device=serial,
        )
        res = self.adb_client.execute_command(cmd, target_device=serial)

        output = (res.stdout + " " + res.stderr).strip()
        if "No activities found to run" in output:
            return OperationResult(
                success=False,
                error=OperationError(
                    message=_(
                        "Cannot launch '{package_name}': This package does not provide "
                        "a launchable home-screen activity."
                    ).format(package_name=package_name),
                    technical_details=output,
                ),
            )

        if res.success or "Events injected: 1" in output:
            return OperationResult(
                success=True,
                data=_("Launched '{package_name}' successfully.").format(package_name=package_name),
            )

        return OperationResult(
            success=False,
            error=OperationError(
                message=_("Could not launch '{package_name}'.").format(package_name=package_name),
                technical_details=output,
            ),
        )

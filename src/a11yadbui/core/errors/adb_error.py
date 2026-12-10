"""Core domain exceptions."""

from a11yadbui.localization import _


class A11yAdbError(Exception):
    """Base exception for all A11yAdbUI errors."""


class AdbExecutionError(A11yAdbError):
    """Raised when an ADB command fails to execute or returns non-zero."""

    def __init__(
        self,
        message: str,
        command: str | None = None,
        exit_code: int | None = None,
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.command = command
        self.exit_code = exit_code
        self.stderr = stderr


class InvalidOperationStateError(A11yAdbError):
    """Raised when an operation attempts an invalid lifecycle state transition."""


class OperationAlreadyRunningError(A11yAdbError):
    """Raised when an operation is started while another operation is already running."""


class PackageError(A11yAdbError):
    """Base error for package and application management operations."""


class PackageInstallError(PackageError):
    """Raised when APK installation fails."""


class PackageNotFoundError(PackageError):
    """Raised when a specified package is not installed on the device."""


class BridgeError(A11yAdbError):
    """Raised when the Android Bridge companion app cannot be reached or misbehaves."""


class BridgeResponseError(BridgeError):
    """Raised when the companion app refuses one request; the connection stays usable."""


def explain_adb_install_error(raw_output: str) -> str:
    """Parse raw ADB install error output and provide beginner-friendly explanation."""
    upper = raw_output.upper()
    if "INSTALL_FAILED_ALREADY_EXISTS" in upper:
        return _(
            "The application is already installed on the device. Reinstallation was not specified."
        )
    if "INSTALL_FAILED_INSUFFICIENT_STORAGE" in upper:
        return _("The device does not have enough storage space to install this application.")
    if "INSTALL_FAILED_INVALID_APK" in upper or "INSTALL_PARSE_FAILED_NOT_APK" in upper:
        return _("The selected file is corrupt, incomplete, or not a valid Android APK package.")
    if "INSTALL_FAILED_OLDER_SDK" in upper:
        return _(
            "This application requires a newer version of Android "
            "than what is installed on this device."
        )
    if "INSTALL_FAILED_VERSION_DOWNGRADE" in upper:
        return _(
            "A newer version of this application is already installed. "
            "Android does not permit installing older versions without uninstalling first."
        )
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in upper:
        return _(
            "The signature of the new APK does not match the signature of the installed version. "
            "Uninstall the existing version first or use a matching build."
        )
    if "INSTALL_FAILED_CPU_ABI_INCOMPATIBLE" in upper:
        return _(
            "The APK is compiled for a processor architecture (CPU ABI) "
            "not supported by this device."
        )
    if "INSTALL_FAILED_TEST_ONLY" in upper:
        return _(
            "This application was built as a test-only package and cannot be installed normally."
        )
    if "INSTALL_FAILED_USER_RESTRICTED" in upper:
        return _("Installation was blocked by device user restrictions or device policy.")
    if "INSTALL_PARSE_FAILED" in upper:
        return _("Android failed to parse the APK manifest or package structure.")
    if "DEVICE_UNAUTHORIZED" in upper or "UNAUTHORIZED" in upper:
        return _(
            "The device has not authorized this computer for USB debugging. Check device screen."
        )
    if "NO DEVICES/EMULATORS FOUND" in upper or "DEVICE NOT FOUND" in upper:
        return _("The device is disconnected or no longer recognized by ADB.")
    if "FAILURE" in upper:
        return _("The application could not be installed because Android rejected the package.")
    return _("Installation failed. Please review the technical error details below.")

"""Launches update installer and terminates current application instance."""

import logging
import os
import subprocess
import sys
from enum import Enum

from PySide6.QtWidgets import QApplication

logger = logging.getLogger(__name__)

# The installer wizard stays visible so the user sees exactly what is being
# installed (and Windows shows the publisher/UAC prompt). Only the options that
# close and restart the running application are passed.
INSTALLER_ARGUMENTS = ("/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS")

# Linux and macOS packages are handed to the system's package installer / disk
# image mounter; the application keeps running until the user restarts it.
SYSTEM_PACKAGE_EXTENSIONS = (".deb", ".dmg")


class UpdateFileKind(str, Enum):
    """How a downloaded update file is applied."""

    WINDOWS_INSTALLER = "windows_installer"
    SYSTEM_PACKAGE = "system_package"
    ARCHIVE = "archive"


def classify_update_file(file_path: str) -> UpdateFileKind:
    """Return how ``file_path`` is applied, based on its extension."""
    lowered = file_path.lower()
    if lowered.endswith(".exe"):
        return UpdateFileKind.WINDOWS_INSTALLER
    if lowered.endswith(SYSTEM_PACKAGE_EXTENSIONS):
        return UpdateFileKind.SYSTEM_PACKAGE
    return UpdateFileKind.ARCHIVE


def build_installer_command(file_path: str) -> list[str]:
    """Return the argument list used to start a downloaded Windows installer."""
    return [file_path, *INSTALLER_ARGUMENTS]


def build_open_command(path: str, platform: str | None = None) -> list[str] | None:
    """Return the command that opens ``path`` with the system's default handler.

    Returns None on Windows, where ``os.startfile`` is used instead.
    """
    current = platform if platform is not None else sys.platform
    if current == "win32":
        return None
    if current == "darwin":
        return ["open", path]
    return ["xdg-open", path]


def _open_with_system(path: str) -> None:
    command = build_open_command(path)
    if command is None:
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(command)


def launch_update_file(file_path: str) -> bool:
    """Launch the downloaded update.

    * Windows installers (.exe) replace the running application, so the application
      quits after a successful launch.
    * Linux .deb and macOS .dmg packages are opened with the system handler (software
      installer / disk image mounter); the application keeps running.
    * For archives the containing folder is revealed and the application keeps
      running, because the user still has to extract them.

    Returns:
        True if the installer/file manager was started, False otherwise. On failure
        the application keeps running so the user is not left without it.
    """
    logger.info("Executing update package: %s", file_path)
    kind = classify_update_file(file_path)

    try:
        if kind == UpdateFileKind.WINDOWS_INSTALLER:
            subprocess.Popen(build_installer_command(file_path))
            logger.info("Installer launched.")
        elif kind == UpdateFileKind.SYSTEM_PACKAGE:
            _open_with_system(file_path)
            logger.info("Update package opened with the system handler.")
        else:
            # Archives (ZIP / TAR.GZ) - reveal in file manager
            _open_with_system(os.path.dirname(file_path))
    except Exception as e:
        logger.error("Failed to execute update installer: %s", e, exc_info=True)
        return False

    if kind == UpdateFileKind.WINDOWS_INSTALLER:
        qapp = QApplication.instance()
        if qapp is not None:
            qapp.quit()
    return True

"""AppSettings domain model representing persistent user preferences."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from a11yadbui.core.enums.settings_enums import (
    AdbProviderType,
    AdbShutdownMode,
    LoggingLevel,
    ThemeMode,
)


@dataclass(frozen=True)
class AppSettings:
    """Immutable domain model holding application preferences and configurations."""

    adb_provider: AdbProviderType = AdbProviderType.BUNDLED
    custom_adb_path: str = ""
    adb_shutdown_mode: AdbShutdownMode = AdbShutdownMode.AUTO
    language: str = "en"
    theme: ThemeMode = ThemeMode.SYSTEM
    default_save_directory: str = ""
    confirm_destructive_actions: bool = True
    logcat_buffer_capacity: int = 10000
    screenshot_save_directory: str = ""
    recording_save_directory: str = ""
    enable_detailed_accessible_descriptions: bool = True
    logging_level: LoggingLevel = LoggingLevel.INFO
    check_for_updates_on_startup: bool = True
    offer_bridge_install: bool = True

    def __init__(
        self,
        adb_provider: AdbProviderType = AdbProviderType.BUNDLED,
        custom_adb_path: str | None = "",
        language: str = "en",
        theme: ThemeMode = ThemeMode.SYSTEM,
        default_save_directory: str | None = None,
        confirm_destructive_actions: bool = True,
        logcat_buffer_capacity: int | None = None,
        screenshot_save_directory: str | None = None,
        recording_save_directory: str | None = None,
        enable_detailed_accessible_descriptions: bool = True,
        logging_level: LoggingLevel | str = LoggingLevel.INFO,
        check_for_updates_on_startup: bool = True,
        offer_bridge_install: bool = True,
        adb_shutdown_mode: AdbShutdownMode | str = AdbShutdownMode.AUTO,
        *,
        default_save_folder: str | None = None,
        logcat_buffer_size: int | None = None,
        screenshot_save_folder: str | None = None,
        recording_save_folder: str | None = None,
    ) -> None:
        save_dir = (
            default_save_folder
            if default_save_folder is not None
            else (default_save_directory or "")
        )
        screenshot_dir = (
            screenshot_save_folder
            if screenshot_save_folder is not None
            else (screenshot_save_directory or "")
        )
        recording_dir = (
            recording_save_folder
            if recording_save_folder is not None
            else (recording_save_directory or "")
        )
        capacity = (
            logcat_buffer_size
            if logcat_buffer_size is not None
            else (logcat_buffer_capacity if logcat_buffer_capacity is not None else 10000)
        )
        resolved_logging_level: LoggingLevel
        if isinstance(logging_level, LoggingLevel):
            resolved_logging_level = logging_level
        elif isinstance(logging_level, str):
            try:
                resolved_logging_level = LoggingLevel(logging_level.strip().lower())
            except ValueError:
                resolved_logging_level = LoggingLevel.INFO
        else:
            resolved_logging_level = LoggingLevel.INFO

        resolved_shutdown_mode: AdbShutdownMode
        if isinstance(adb_shutdown_mode, AdbShutdownMode):
            resolved_shutdown_mode = adb_shutdown_mode
        elif isinstance(adb_shutdown_mode, str):
            try:
                resolved_shutdown_mode = AdbShutdownMode(adb_shutdown_mode.strip().lower())
            except ValueError:
                resolved_shutdown_mode = AdbShutdownMode.AUTO
        else:
            resolved_shutdown_mode = AdbShutdownMode.AUTO

        object.__setattr__(self, "adb_provider", adb_provider)
        object.__setattr__(self, "custom_adb_path", custom_adb_path or "")
        object.__setattr__(self, "adb_shutdown_mode", resolved_shutdown_mode)
        object.__setattr__(self, "language", language)
        object.__setattr__(self, "theme", theme)
        object.__setattr__(self, "default_save_directory", save_dir)
        object.__setattr__(self, "screenshot_save_directory", screenshot_dir)
        object.__setattr__(self, "recording_save_directory", recording_dir)
        object.__setattr__(self, "confirm_destructive_actions", confirm_destructive_actions)
        object.__setattr__(self, "logcat_buffer_capacity", capacity)
        object.__setattr__(
            self,
            "enable_detailed_accessible_descriptions",
            enable_detailed_accessible_descriptions,
        )
        object.__setattr__(self, "logging_level", resolved_logging_level)
        object.__setattr__(self, "check_for_updates_on_startup", check_for_updates_on_startup)
        object.__setattr__(self, "offer_bridge_install", offer_bridge_install)

    @property
    def default_save_folder(self) -> str:
        """Alias for default_save_directory."""
        return self.default_save_directory

    @property
    def screenshot_save_folder(self) -> str:
        """Alias for screenshot_save_directory."""
        return self.screenshot_save_directory

    @property
    def recording_save_folder(self) -> str:
        """Alias for recording_save_directory."""
        return self.recording_save_directory

    @property
    def logcat_buffer_size(self) -> int:
        """Alias for logcat_buffer_capacity."""
        return self.logcat_buffer_capacity

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings to dictionary for JSON persistence."""
        return {
            "adb_provider": self.adb_provider.value,
            "custom_adb_path": self.custom_adb_path,
            "adb_shutdown_mode": self.adb_shutdown_mode.value,
            "language": self.language,
            "theme": self.theme.value,
            "default_save_directory": self.default_save_directory,
            "default_save_folder": self.default_save_directory,
            "screenshot_save_directory": self.screenshot_save_directory,
            "screenshot_save_folder": self.screenshot_save_directory,
            "recording_save_directory": self.recording_save_directory,
            "recording_save_folder": self.recording_save_directory,
            "confirm_destructive_actions": self.confirm_destructive_actions,
            "logcat_buffer_capacity": self.logcat_buffer_capacity,
            "logcat_buffer_size": self.logcat_buffer_capacity,
            "enable_detailed_accessible_descriptions": (
                self.enable_detailed_accessible_descriptions
            ),
            "logging_level": self.logging_level.value,
            "check_for_updates_on_startup": self.check_for_updates_on_startup,
            "offer_bridge_install": self.offer_bridge_install,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppSettings":
        """Deserialize settings from dictionary with resilient fallback to defaults."""
        provider_raw = str(data.get("adb_provider", "bundled")).lower()
        if provider_raw in ("bundled", "system"):
            adb_provider = AdbProviderType.BUNDLED
        elif provider_raw == "custom":
            adb_provider = AdbProviderType.CUSTOM
        else:
            adb_provider = AdbProviderType.BUNDLED

        theme_raw = str(data.get("theme", "system")).lower()
        try:
            theme = ThemeMode(theme_raw)
        except ValueError:
            theme = ThemeMode.SYSTEM

        raw_capacity = data.get("logcat_buffer_size")
        if raw_capacity is None:
            raw_capacity = data.get("logcat_buffer_capacity", 10000)

        try:
            capacity = int(raw_capacity)
            if capacity < 100 or capacity > 200000:
                capacity = 10000
        except (ValueError, TypeError):
            capacity = 10000

        raw_lang = data.get("language")
        language = str(raw_lang).strip().lower() if isinstance(raw_lang, str) else "en"
        if not language:
            language = "en"

        raw_save_dir = (
            data.get("default_save_folder")
            if data.get("default_save_folder") is not None
            else data.get("default_save_directory", "")
        )
        save_dir = raw_save_dir.strip() if isinstance(raw_save_dir, str) else ""

        raw_screenshot_dir = (
            data.get("screenshot_save_folder")
            if data.get("screenshot_save_folder") is not None
            else data.get("screenshot_save_directory", "")
        )
        screenshot_dir = raw_screenshot_dir.strip() if isinstance(raw_screenshot_dir, str) else ""

        raw_recording_dir = (
            data.get("recording_save_folder")
            if data.get("recording_save_folder") is not None
            else data.get("recording_save_directory", "")
        )
        recording_dir = raw_recording_dir.strip() if isinstance(raw_recording_dir, str) else ""

        raw_custom_path = data.get("custom_adb_path", "")
        custom_path = raw_custom_path.strip() if isinstance(raw_custom_path, str) else ""

        raw_logging_level = str(data.get("logging_level", "info")).lower()
        try:
            logging_level = LoggingLevel(raw_logging_level)
        except ValueError:
            logging_level = LoggingLevel.INFO

        raw_shutdown_mode = str(data.get("adb_shutdown_mode", "auto")).strip().lower()
        try:
            adb_shutdown_mode = AdbShutdownMode(raw_shutdown_mode)
        except ValueError:
            adb_shutdown_mode = AdbShutdownMode.AUTO

        return cls(
            adb_provider=adb_provider,
            custom_adb_path=custom_path,
            adb_shutdown_mode=adb_shutdown_mode,
            language=language,
            theme=theme,
            default_save_directory=save_dir,
            screenshot_save_directory=screenshot_dir,
            recording_save_directory=recording_dir,
            confirm_destructive_actions=bool(data.get("confirm_destructive_actions", True)),
            logcat_buffer_capacity=capacity,
            enable_detailed_accessible_descriptions=bool(
                data.get("enable_detailed_accessible_descriptions", True)
            ),
            logging_level=logging_level,
            check_for_updates_on_startup=bool(data.get("check_for_updates_on_startup", True)),
            offer_bridge_install=bool(data.get("offer_bridge_install", True)),
        )

    def get_effective_save_directory(self) -> Path:
        """Return the effective save directory, falling back to Documents/A11yAdbUI if not set."""
        if self.default_save_directory:
            candidate = Path(self.default_save_directory)
            return candidate
        return Path.home() / "Documents" / "A11yAdbUI"

    def get_effective_screenshot_directory(self) -> Path:
        """Return the effective screenshot save directory."""
        if self.screenshot_save_directory:
            candidate = Path(self.screenshot_save_directory)
            return candidate
        if self.default_save_directory:
            return Path(self.default_save_directory)
        pictures = Path.home() / "Pictures"
        if pictures.exists():
            return pictures
        return Path.home()

    def get_effective_recording_directory(self) -> Path:
        """Return the effective screen recording save directory."""
        if self.recording_save_directory:
            candidate = Path(self.recording_save_directory)
            return candidate
        if self.default_save_directory:
            return Path(self.default_save_directory)
        # Windows and Linux name the folder "Videos"; macOS names it "Movies".
        for folder_name in ("Videos", "Movies"):
            videos = Path.home() / folder_name
            if videos.exists():
                return videos
        return Path.home()

    def has_restart_required_changes(self, other: "AppSettings") -> bool:
        """Return True if any preference that requires application restart differs."""
        return (
            self.language != other.language
            or self.enable_detailed_accessible_descriptions
            != other.enable_detailed_accessible_descriptions
            or self.adb_provider != other.adb_provider
            or (
                self.adb_provider == AdbProviderType.CUSTOM
                and self.custom_adb_path != other.custom_adb_path
            )
        )

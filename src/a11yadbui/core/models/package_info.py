"""PackageInfo domain model representing an installed Android application."""

from dataclasses import dataclass

from a11yadbui.localization import _


@dataclass(frozen=True)
class PackageInfo:
    """Domain model representing an installed Android package."""

    package_name: str
    label: str | None = None
    version_name: str | None = None
    version_code: int | None = None
    is_system_app: bool = False
    is_enabled: bool = True
    installer: str | None = None
    code_path: str | None = None
    icon_id: str | None = None

    @property
    def display_name(self) -> str:
        """User-friendly display name, falling back to package name."""
        return self.label.strip() if self.label and self.label.strip() else self.package_name

    @property
    def app_type_label(self) -> str:
        """Readable label for application type."""
        return _("System") if self.is_system_app else _("User")

    @property
    def state_label(self) -> str:
        """Readable label for application enabled state."""
        return _("Enabled") if self.is_enabled else _("Disabled")

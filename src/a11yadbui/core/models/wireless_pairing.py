"""Domain models for wireless ADB QR code pairing and mDNS discovery."""

from dataclasses import dataclass


@dataclass(frozen=True)
class MdnsServiceEntry:
    """Represents a discovered mDNS service returned by `adb mdns services`."""

    instance_name: str
    service_type: str
    ip: str
    port: int


@dataclass(frozen=True)
class QrPairingSession:
    """Represents a generated Wi-Fi ADB QR pairing session."""

    service_name: str
    password: str

    @property
    def payload(self) -> str:
        """Return the Android Wireless Debugging QR code payload string."""
        return f"WIFI:T:ADB;S:{self.service_name};P:{self.password};;"

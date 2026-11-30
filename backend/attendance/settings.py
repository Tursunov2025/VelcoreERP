"""Runtime switches. Defaults keep both devices and the production database untouched."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from attendance.devices import (
    ENTRY_DEVICE_ID,
    ENTRY_HOST,
    EXIT_DEVICE_ID,
    EXIT_HOST,
    DeviceConfig,
)


def _flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _env(*names: str) -> str:
    for name in names:
        value = os.getenv(name)
        if value:
            return value.strip()
    return ""


def default_devices(
    *,
    entry_username: str = "",
    entry_password: str = "",
    exit_username: str = "",
    exit_password: str = "",
) -> tuple[DeviceConfig, DeviceConfig]:
    return (
        DeviceConfig(
            device_id=ENTRY_DEVICE_ID,
            host=_env("HIKVISION_ENTRY_HOST") or ENTRY_HOST,
            role="entry",
            username=entry_username,
            password=entry_password,
            auth_state="unverified_get_only",
        ),
        DeviceConfig(
            device_id=EXIT_DEVICE_ID,
            host=_env("HIKVISION_EXIT_HOST", "HIKVISION_HOST") or EXIT_HOST,
            role="exit",
            username=exit_username,
            password=exit_password,
            auth_state="existing_integration",
        ),
    )


@dataclass(frozen=True)
class AttendanceSettings:
    host: str = EXIT_HOST
    username: str = ""
    password: str = ""
    sync_enabled: bool = False
    photo_persist_enabled: bool = False
    device_model: str = "DS-K1T341AMF"
    firmware: str = "V3.2.30"
    agent_token: str = ""
    devices: tuple[DeviceConfig, ...] = field(default_factory=tuple)

    def resolved_devices(self) -> tuple[DeviceConfig, ...]:
        if self.devices:
            return tuple(self.devices)
        return default_devices(
            exit_username=self.username,
            exit_password=self.password,
        )

    @classmethod
    def from_env(cls) -> "AttendanceSettings":
        exit_username = _env("HIKVISION_EXIT_USER", "HIKVISION_USER")
        exit_password = os.getenv("HIKVISION_EXIT_PASSWORD") or os.getenv("HIKVISION_PASSWORD") or ""
        entry_username = _env("HIKVISION_ENTRY_USER")
        entry_password = os.getenv("HIKVISION_ENTRY_PASSWORD") or ""
        devices = default_devices(
            entry_username=entry_username,
            entry_password=entry_password,
            exit_username=exit_username,
            exit_password=exit_password,
        )
        exit_device = devices[1]
        return cls(
            host=exit_device.host,
            username=exit_username,
            password=exit_password,
            sync_enabled=_flag("HIKVISION_SYNC_ENABLED", "false"),
            photo_persist_enabled=_flag("ATTENDANCE_PHOTO_PERSIST_ENABLED", "false"),
            agent_token=os.getenv("ATTENDANCE_AGENT_TOKEN") or "",
            devices=devices,
        )

    def public_view(self) -> dict:
        return {
            "host": self.host,
            "username_configured": bool(self.username),
            "password_configured": bool(self.password),
            "sync_enabled": self.sync_enabled,
            "photo_persist_enabled": self.photo_persist_enabled,
            "device_model": self.device_model,
            "firmware": self.firmware,
            "agent_token_configured": bool(self.agent_token),
            "devices": [device.public_view() for device in self.resolved_devices()],
            "entry_probe": "GET /ISAPI/System/deviceInfo",
            "entry_probe_executed": False,
        }

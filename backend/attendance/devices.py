"""The two terminals this module is allowed to read. Neither is contacted here."""

from __future__ import annotations

from dataclasses import dataclass


ENTRY_DEVICE_ID = "entry-201"
EXIT_DEVICE_ID = "exit-202"
ENTRY_HOST = "192.168.1.201"
EXIT_HOST = "192.168.1.202"


@dataclass(frozen=True)
class DeviceConfig:
    device_id: str
    host: str
    role: str
    username: str = ""
    password: str = ""
    model: str = "DS-K1T341AMF"
    firmware: str = "V3.2.30"
    auth_state: str = "unverified"
    name: str = ""
    port: int = 80
    protocol: str = "http"
    enabled: bool = True
    sync_interval_seconds: int = 60
    probe_path: str = "/ISAPI/System/deviceInfo"

    def public_view(self) -> dict:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "host": self.host,
            "port": self.port,
            "protocol": self.protocol,
            "role": self.role,
            "enabled": self.enabled,
            "sync_interval_seconds": self.sync_interval_seconds,
            "probe_path": self.probe_path,
            "model": self.model,
            "firmware": self.firmware,
            "auth_state": self.auth_state,
            "username_configured": bool(self.username),
            "password_configured": bool(self.password),
        }

"""Local Hikvision reader for the entry and exit terminals.

Automatic device polling stays off until HIKVISION_SYNC_ENABLED=true.
That switch is intentionally false: parallel ISAPI reads beside 1C are not confirmed.
192.168.1.201 is not probed. Its first allowed check is GET /ISAPI/System/deviceInfo.
"""

from __future__ import annotations

import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from attendance.local_queue import LocalQueue  # noqa: E402
from attendance.settings import AttendanceSettings  # noqa: E402
from attendance.sync_service import sync_all  # noqa: E402


def setup_logging(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "agent.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger("attendance.agent")
    log.setLevel(logging.INFO)
    log.handlers = [handler]
    log.propagate = False


def build_reader(settings, device):
    import httpx

    from attendance.isapi_client import HikvisionReader

    if not device.username or not device.password:
        raise RuntimeError(f"credentials missing for {device.device_id}")
    http = httpx.Client(
        auth=httpx.DigestAuth(device.username, device.password),
        timeout=20.0,
    )
    return HikvisionReader(settings, http, device), http


def main() -> None:
    settings = AttendanceSettings.from_env()
    data = Path(__file__).resolve().parent / "data"
    queue = LocalQueue(data)
    setup_logging(data / "logs")
    log = logging.getLogger("attendance.agent")
    if not settings.sync_enabled:
        result = sync_all(settings, {}, queue)
        log.info("sync disabled devices=%s", [item["device_id"] for item in result["devices"]])
        print("Hikvision sync is off. Neither device was contacted.")
        return

    readers = {}
    clients = []
    try:
        for device in settings.resolved_devices():
            try:
                reader, http = build_reader(settings, device)
            except RuntimeError as exc:
                queue.heartbeat_device(device.device_id, device.host, device.role, "error", type(exc).__name__)
                queue.log_error(f"credentials:{device.device_id}", type(exc).__name__, 1)
                log.info("credentials missing device=%s", device.device_id)
                continue
            readers[device.device_id] = reader
            clients.append(http)
        while True:
            result = sync_all(settings, readers, queue)
            log.info("sync status=%s", result.get("status"))
            print(f"status={result.get('status')} errors={result.get('errors')}")
            time.sleep(60)
    finally:
        for http in clients:
            http.close()


if __name__ == "__main__":
    main()

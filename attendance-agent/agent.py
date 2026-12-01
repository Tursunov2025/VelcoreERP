"""Velcore attendance agent.

HIKVISION_SYNC_ENABLED stays false until an administrator turns it on.
While it is false the process stays running, but it does not contact either device.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(HERE))

from attendance.local_queue import LocalQueue  # noqa: E402
from attendance.settings import AttendanceSettings  # noqa: E402
from attendance.sync_service import recent_sync_window, sync_all  # noqa: E402
from credentials import load_credentials, save_credentials  # noqa: E402

SERVICE_NAME = "VelcoreAttendanceAgent"
MUTEX_NAME = "Global\\VelcoreAttendanceAgent"
ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183


def setup_logging(folder: Path) -> logging.Logger:
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "agent.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger("attendance.agent")
    log.setLevel(logging.INFO)
    log.handlers = [handler]
    log.propagate = False
    return log


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _assign_secret(payload: dict, mapping: dict[str, str]) -> None:
    for source, target in mapping.items():
        value = payload.get(source)
        if value:
            os.environ[target] = str(value)


def apply_secrets(data: Path) -> None:
    secret_dir = data / "secrets"
    files = {
        secret_dir / "entry-201.bin": {
            "username": "HIKVISION_ENTRY_USER",
            "password": "HIKVISION_ENTRY_PASSWORD",
        },
        secret_dir / "exit-202.bin": {
            "username": "HIKVISION_EXIT_USER",
            "password": "HIKVISION_EXIT_PASSWORD",
        },
        secret_dir / "agent-token.bin": {"token": "ATTENDANCE_AGENT_TOKEN"},
    }
    for path, mapping in files.items():
        if path.exists():
            _assign_secret(load_credentials(path), mapping)
    legacy = data / "secrets.bin"
    if legacy.exists():
        _assign_secret(
            load_credentials(legacy),
            {
                "entry_username": "HIKVISION_ENTRY_USER",
                "entry_password": "HIKVISION_ENTRY_PASSWORD",
                "exit_username": "HIKVISION_EXIT_USER",
                "exit_password": "HIKVISION_EXIT_PASSWORD",
                "agent_token": "ATTENDANCE_AGENT_TOKEN",
            },
        )


def network_ready() -> bool:
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None)
    except OSError:
        return False
    return any(item[4][0] not in {"127.0.0.1", "::1"} for item in infos)


def erp_endpoint(url: str) -> str:
    """Return only the URL path. Query, userinfo, and headers stay out of the log."""
    return urllib.parse.urlsplit(url).path or "/"


def log_erp_failure(log: logging.Logger, operation: str, url: str, exc: BaseException) -> None:
    """Log an ERP call failure without the token, password, header, or response body."""
    endpoint = erp_endpoint(url)
    if isinstance(exc, urllib.error.HTTPError):
        log.info("%s failed http_status=%s endpoint=%s", operation, exc.code, endpoint)
        return
    log.info("%s deferred reason=%s endpoint=%s", operation, type(exc).__name__, endpoint)


def _post_json(url: str, token: str, body: dict) -> None:
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "X-Attendance-Agent-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        response.read()


def publish_status(settings: AttendanceSettings, status: dict, log: logging.Logger) -> None:
    base = (os.getenv("ATTENDANCE_API_URL") or "").rstrip("/")
    token = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if not base or not token:
        return
    reports = [
        {
            "device_key": "windows-service",
            "host": "local",
            "role": "service",
            "status": "online" if status["state"] == "running" else status["state"],
            "last_error": "",
            "details": {
                "service": SERVICE_NAME,
                "started_at": status["started_at"],
                "queue_events": status["queue_events"],
                "sync_enabled": settings.sync_enabled,
            },
        }
    ]
    for device in status["devices"]:
        reports.append(
            {
                "device_key": device["device_id"],
                "host": device.get("host") or "",
                "role": device.get("role") or "",
                "status": device.get("status") or "unknown",
                "last_error": device.get("last_error") or "",
                "details": {
                    "queue_events": status["queue_events"],
                    "last_serial": device.get("last_serial"),
                    "service": SERVICE_NAME,
                    "started_at": status["started_at"],
                },
            }
        )
    for report in reports:
        heartbeat_url = f"{base}/attendance/agent/heartbeat"
        try:
            _post_json(heartbeat_url, token, report)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log_erp_failure(log, "heartbeat", heartbeat_url, exc)
            log.info("heartbeat deferred device=%s", report["device_key"])


def export_pending(settings: AttendanceSettings, queue: LocalQueue, log: logging.Logger) -> None:
    """Send queued events once. The device is not contacted here."""
    export_enabled = os.getenv(
        "ATTENDANCE_EXPORT_PENDING_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}

    # Export-only mode never opens or contacts Hikvision devices.
    if not settings.sync_enabled and not export_enabled:
        return
    base = (os.getenv("ATTENDANCE_API_URL") or "").rstrip("/")
    token = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if not base or not token:
        return
    pending = queue.pending_events()
    grouped: dict[str, list[dict]] = {}
    for item in pending:
        payload = item["payload"]
        device_id = str(payload.get("source_device_id") or "")
        grouped.setdefault(device_id, []).append(item)
    for device_id, items in grouped.items():
        sample = items[0]["payload"]
        events = []
        for item in items:
            payload = item["payload"]
            events.append(
                {
                    "employeeNoString": payload.get("employeeNoString") or payload.get("employeeNo"),
                    "name": payload.get("name") or "",
                    "time": payload.get("time"),
                    "source_device_id": payload.get("source_device_id"),
                    "device_ip": payload.get("device_ip"),
                    "device_role": payload.get("device_role"),
                    "serialNo": payload.get("serialNo"),
                    "currentVerifyMode": payload.get("verification_raw") or payload.get("currentVerifyMode"),
                    "attendanceStatus": payload.get("attendance_status_raw") or payload.get("attendanceStatus"),
                    "major": payload.get("major"),
                    "minor": payload.get("minor"),
                }
            )
        body = {
            "device_key": device_id,
            "host": sample.get("device_ip") or "",
            "role": sample.get("device_role") or "",
            "events": events,
        }
        ingest_url = f"{base}/attendance/agent/ingest"
        try:
            _post_json(ingest_url, token, body)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log_erp_failure(log, "ingest", ingest_url, exc)
            log.info("ingest deferred device=%s", device_id)
            continue
        queue.mark_pushed([item["fingerprint"] for item in items])
        for event in events:
            serial = event.get("serialNo")
            if isinstance(serial, int):
                queue.note_serial(device_id, serial)


def _nonempty(value) -> str:
    return str(value or "").strip()


def _keep_secret(incoming, stored, previous: str) -> str:
    """An empty ERP field must not wipe a secret that is already stored."""
    incoming_text = _nonempty(incoming)
    if incoming_text:
        return str(incoming)
    stored_text = _nonempty(stored)
    if stored_text:
        return str(stored)
    return previous or ""


def _read_stored_secret(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        payload = load_credentials(path)
    except OSError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _secret_write_needed(row: dict, stored: dict, path: Path) -> bool:
    """Skip the write when ERP sent blank credentials and a secret file already exists."""
    if _nonempty(row.get("username")) or _nonempty(row.get("password")):
        return True
    return not path.exists() and not (_nonempty(stored.get("username")) or _nonempty(stored.get("password")))


def refresh_from_erp(settings: AttendanceSettings, log: logging.Logger) -> AttendanceSettings:
    """Pull both device records from ERP. A bad record does not replace the other."""
    from dataclasses import replace

    from attendance.device_admin import DeviceSettingsError, validate_endpoint
    from attendance.devices import DeviceConfig

    base = (os.getenv("ATTENDANCE_API_URL") or "").rstrip("/")
    token = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if not base or not token:
        return settings
    if not base.lower().startswith("https://"):
        log.info("erp device config skipped reason=api_url_not_https")
        return settings
    config_url = f"{base}/attendance/agent/device-config"
    request = urllib.request.Request(
        config_url,
        headers={"X-Attendance-Agent-Token": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        log_erp_failure(log, "device-config", config_url, exc)
        return settings
    current = {device.device_id: device for device in settings.resolved_devices()}
    secret_dir = HERE / "data" / "secrets"
    for row in payload.get("devices") or []:
        device_key = str(row.get("device_key") or "")
        if not device_key:
            continue
        try:
            validate_endpoint(
                str(row.get("ip") or ""),
                int(row.get("port") or 80),
                str(row.get("protocol") or "http"),
                str(row.get("probe_path") or "/ISAPI/System/deviceInfo"),
            )
        except (DeviceSettingsError, TypeError, ValueError):
            log.info("erp device rejected device=%s", device_key)
            continue
        previous = current.get(device_key)
        secret_path = secret_dir / f"{device_key}.bin"
        stored = _read_stored_secret(secret_path)
        username = _keep_secret(row.get("username"), stored.get("username"), previous.username if previous else "")
        password = _keep_secret(row.get("password"), stored.get("password"), previous.password if previous else "")
        material = {
            "username": username,
            "password": password,
            "host": row.get("ip") or "",
            "port": int(row.get("port") or 80),
            "protocol": row.get("protocol") or "http",
            "role": row.get("role") or "",
            "sync_interval_seconds": int(row.get("sync_interval_seconds") or 60),
        }
        if _secret_write_needed(row, stored, secret_path):
            try:
                save_credentials(secret_path, material, machine=True)
            except OSError as exc:
                log.info("erp device secret deferred device=%s reason=%s", device_key, type(exc).__name__)
        current[device_key] = DeviceConfig(
            device_id=device_key,
            host=str(row.get("ip") or ""),
            role=str(row.get("role") or (previous.role if previous else "")),
            username=username,
            password=password,
            name=str(row.get("name") or ""),
            port=int(row.get("port") or 80),
            protocol=str(row.get("protocol") or "http"),
            enabled=bool(row.get("enabled", True)),
            sync_interval_seconds=int(row.get("sync_interval_seconds") or 60),
            probe_path=str(row.get("probe_path") or "/ISAPI/System/deviceInfo"),
            model=str(row.get("model") or (previous.model if previous else "")),
            firmware=str(row.get("firmware") or (previous.firmware if previous else "")),
        )
    return replace(settings, devices=tuple(current[key] for key in sorted(current)))


def one_cycle(settings: AttendanceSettings, queue: LocalQueue, log: logging.Logger, started_at: str) -> tuple[AttendanceSettings, dict]:
    settings = refresh_from_erp(settings, log)
    ready = network_ready()
    result = sync_all(settings, {}, queue) if not settings.sync_enabled else None
    if settings.sync_enabled and ready and not settings.device_allowlist:
        log.info("sync skipped reason=device_allowlist_missing")
        result = {
            "status": "allowlist_missing",
            "device_contacted": False,
            "devices": [
                {
                    "device_id": device.device_id,
                    "host": device.host,
                    "role": device.role,
                    "status": "allowlist_missing",
                    "device_contacted": False,
                }
                for device in settings.resolved_devices()
            ],
        }
    elif settings.sync_enabled and ready:
        readers = {}
        clients = []
        start, end = recent_sync_window()
        try:
            for device in settings.sync_candidates():
                try:
                    reader, http = build_reader(settings, device)
                except RuntimeError as exc:
                    queue.heartbeat_device(device.device_id, device.host, device.role, "error", type(exc).__name__)
                    queue.log_error(f"credentials:{device.device_id}", type(exc).__name__, 1)
                    log.info("credentials missing device=%s", device.device_id)
                    continue
                readers[device.device_id] = reader
                clients.append(http)
            result = sync_all(
                settings,
                readers,
                queue,
                start=start,
                end=end,
                events_only=True,
                pic_enable=False,
                max_events=100,
            )
        finally:
            for http in clients:
                http.close()
    elif settings.sync_enabled:
        for device in settings.resolved_devices():
            queue.heartbeat_device(device.device_id, device.host, device.role, "network_down", "")
        result = {"status": "network_down", "devices": queue.device_statuses()}
    export_pending(settings, queue, log)
    devices = []
    for device in result.get("devices") or queue.device_statuses():
        device_id = device.get("device_id") or device.get("device_key")
        devices.append(
            {
                "device_id": device_id,
                "host": device.get("host"),
                "role": device.get("role"),
                "status": device.get("status"),
                "last_error": device.get("last_error") or device.get("error") or "",
                "last_serial": queue.last_serial(device_id),
                "device_contacted": bool(device.get("device_contacted")),
            }
        )
    status = {
        "service": SERVICE_NAME,
        "state": "running",
        "sync_enabled": settings.sync_enabled,
        "photo_persist_enabled": settings.photo_persist_enabled,
        "started_at": started_at,
        "last_cycle_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "network_ready": ready,
        "queue_events": queue.counts()["events"],
        "devices": devices,
    }
    (queue.root / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    publish_status(settings, status, log)
    for item in devices:
        error = item.get("last_error") or ""
        if error:
            log.info("device sync failed device=%s error=%s", item.get("device_id"), error)
    log.info(
        "cycle sync_enabled=%s network=%s devices=%s",
        settings.sync_enabled,
        ready,
        [item["device_id"] for item in devices],
    )
    return settings, status


def build_reader(settings, device):
    import httpx

    from attendance.isapi_client import HikvisionReader

    if not device.username or not device.password:
        raise RuntimeError(f"credentials missing for {device.device_id}")
    http = httpx.Client(auth=httpx.DigestAuth(device.username, device.password), timeout=20.0)
    return HikvisionReader(settings, http, device), http


def mutex_error_label(code: int) -> str:
    names = {
        ERROR_ACCESS_DENIED: "ERROR_ACCESS_DENIED",
        ERROR_ALREADY_EXISTS: "ERROR_ALREADY_EXISTS",
    }
    return names.get(int(code), f"ERROR_{int(code)}")


def kernel32():
    import ctypes
    from ctypes import wintypes

    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    library.CreateMutexW.restype = wintypes.HANDLE
    library.CloseHandle.argtypes = [wintypes.HANDLE]
    library.CloseHandle.restype = wintypes.BOOL
    return library


def classify_mutex_result(handle, error: int) -> str:
    """Return 'ok' or 'exists'. A null handle is a Windows failure, not a second instance."""
    if int(error) == ERROR_ALREADY_EXISTS:
        return "exists"
    if not handle:
        label = mutex_error_label(error)
        raise OSError(int(error), f"CreateMutexW failed: {label} (code {int(error)})")
    return "ok"


def close_mutex_handle(handle) -> None:
    if not handle:
        return
    kernel32().CloseHandle(handle)


def acquire_single_instance(log: logging.Logger | None = None, name: str = MUTEX_NAME):
    if os.name != "nt":
        return None
    import ctypes

    library = kernel32()
    handle = library.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    try:
        outcome = classify_mutex_result(handle, error)
    except OSError:
        label = mutex_error_label(error)
        if log is not None:
            log.error("mutex create failed error=%s code=%s", label, int(error))
        raise
    if outcome == "exists":
        close_mutex_handle(handle)
        if log is not None:
            log.info("mutex denied error=ERROR_ALREADY_EXISTS code=%s", ERROR_ALREADY_EXISTS)
        return False
    return handle


def serve(wait_stop=None, *, once: bool = False) -> dict | None:
    load_env_file(HERE / ".env")
    os.environ["HIKVISION_SYNC_ENABLED"] = os.getenv("HIKVISION_SYNC_ENABLED", "false")
    os.environ["ATTENDANCE_PHOTO_PERSIST_ENABLED"] = "false"
    apply_secrets(HERE / "data")
    data = HERE / "data"
    queue = LocalQueue(data)
    log = setup_logging(data / "logs")
    holder = None
    try:
        holder = acquire_single_instance(log)
        if holder is False:
            log.info("another agent instance is already running")
            print("Velcore Attendance Agent is already running.")
            return None
        settings = AttendanceSettings.from_env()
        started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        status = None
        while True:
            settings, status = one_cycle(settings, queue, log, started_at)
            intervals = [int(getattr(device, "sync_interval_seconds", 60) or 60) for device in settings.resolved_devices()]
            wait_seconds = max(15, min(intervals or [60]))
            if not settings.sync_enabled and once:
                print("Hikvision sync is off. Neither device was contacted.")
                return status
            if once:
                print(f"status={status['devices']}")
                return status
            stopped = wait_stop(wait_seconds * 1000) if wait_stop else False
            if wait_stop is None:
                time.sleep(wait_seconds)
            elif stopped:
                log.info("service stop requested")
                return status
    finally:
        if holder not in (None, False):
            close_mutex_handle(holder)
            holder = None


def main() -> None:
    once = "--once" in sys.argv
    serve(once=once)


if __name__ == "__main__":
    main()

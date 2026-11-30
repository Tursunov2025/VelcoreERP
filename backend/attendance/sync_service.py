"""One sync pass. The agent calls this only when HIKVISION_SYNC_ENABLED is true."""

from __future__ import annotations

from typing import Any

from attendance.classify import classify_direction, verification_kind
from attendance.dedup import event_fingerprint, photo_fingerprint
from attendance.devices import DeviceConfig
from attendance.isapi_client import HikvisionReader, strip_sensitive
from attendance.isapi_contract import PAGE_SIZE
from attendance.local_queue import LocalQueue
from attendance.photo_store import store_production_photo
from attendance.settings import AttendanceSettings

PROFILE_FIELDS = (
    "employeeNo",
    "name",
    "userType",
    "Valid",
    "gender",
    "roomNumber",
    "floorNumber",
    "belongGroup",
    "doorRight",
    "numOfCard",
    "numOfFace",
    "userVerifyMode",
)


def _pages(reader: HikvisionReader, path: str, cond_key: str, cond: dict) -> list[dict]:
    rows: list[dict] = []
    position = 0
    while True:
        body = {cond_key: {**cond, "searchID": "velcore-read", "searchResultPosition": position, "maxResults": PAGE_SIZE}}
        payload = reader.request_json("POST", path, body)
        found = _first_list(payload)
        rows.extend(found)
        if len(found) < PAGE_SIZE or payload.get("responseStatusStrg") == "OK":
            break
        position += PAGE_SIZE
        if position > 10000:
            break
    return rows


def _first_list(payload: dict) -> list[dict]:
    for key in ("UserInfo", "CardInfo", "MatchList", "InfoList"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            return [value]
    search = payload.get("UserInfoSearch") or payload.get("CardInfoSearch") or payload.get("AcsEvent")
    if isinstance(search, dict):
        return _first_list(search)
    return []


def collect_profiles(reader: HikvisionReader) -> list[dict]:
    users = _pages(reader, "/ISAPI/AccessControl/UserInfo/Search", "UserInfoSearchCond", {})
    cards = _pages(reader, "/ISAPI/AccessControl/CardInfo/Search", "CardInfoSearchCond", {})
    cards_by_employee: dict[str, list[dict]] = {}
    for card in cards:
        employee = str(card.get("employeeNo") or "")
        cards_by_employee.setdefault(employee, []).append(
            {
                "cardNo": card.get("cardNo"),
                "cardType": card.get("cardType"),
                "cardStatus": card.get("cardStatus") or card.get("status") or "",
                "leaderCard": card.get("leaderCard"),
            }
        )
    profiles = []
    for user in users:
        employee = str(user.get("employeeNo") or "")
        profile = {field: user.get(field) for field in PROFILE_FIELDS if field in user}
        profile["cards"] = cards_by_employee.get(employee, [])
        face = reader.request_json(
            "POST",
            "/ISAPI/Intelligent/FDLib/FDSearch",
            {
                "searchResultPosition": 0,
                "maxResults": 1,
                "faceLibType": "blackFD",
                "FDID": "1",
                "FPID": employee,
            },
        )
        match = _first_list(face)
        picture = ""
        if match:
            picture = str(match[0].get("faceURL") or match[0].get("picURL") or "")
        profile["profile_picture_url"] = picture
        profiles.append(strip_sensitive(profile))
    return profiles


def _device_for(settings: AttendanceSettings, reader: HikvisionReader) -> DeviceConfig:
    device = getattr(reader, "device", None)
    if isinstance(device, DeviceConfig):
        return device
    host = reader._host()
    for candidate in settings.resolved_devices():
        if candidate.host == host:
            return candidate
    return DeviceConfig(device_id=f"host-{host}", host=host, role="unknown", auth_state="unverified")


def _stamp(event: dict, device: DeviceConfig) -> dict:
    stamped = dict(event)
    stamped["source_device_id"] = device.device_id
    stamped["device_ip"] = device.host
    stamped["device_role"] = device.role
    direction = classify_direction(device.role, event.get("attendanceStatus"))
    stamped.update(direction)
    verify = event.get("currentVerifyMode") or event.get("verifyMode") or event.get("attendanceCheckMethod")
    stamped["verification_raw"] = "" if verify is None else str(verify)
    stamped["verification_kind"] = verification_kind(verify)
    return strip_sensitive(stamped)


def ingest_events(
    reader: HikvisionReader,
    queue: LocalQueue,
    settings: AttendanceSettings,
    start: str,
    end: str,
    device: DeviceConfig | None = None,
) -> dict:
    events = _pages(
        reader,
        "/ISAPI/AccessControl/AcsEvent",
        "AcsEventCond",
        {"major": 5, "minor": 0, "startTime": start, "endTime": end, "picEnable": True},
    )
    device = device or _device_for(settings, reader)
    new_events = 0
    new_photos = 0
    linked_duplicates = 0
    flagged = 0
    for event in events:
        stamped = _stamp(event, device)
        fingerprint = event_fingerprint(stamped)
        employee = str(stamped.get("employeeNoString") or stamped.get("employeeNo") or "")
        serial = stamped.get("serialNo")
        if stamped.get("review_flag"):
            flagged += 1
        saved = queue.remember_event(
            fingerprint,
            int(serial) if isinstance(serial, int) else None,
            employee,
            stamped,
        )
        if saved:
            new_events += 1
        picture_url = str(event.get("pictureURL") or "")
        if not picture_url:
            continue
        try:
            content, content_type = reader.request_bytes(picture_url)
        except Exception as exc:
            queue.log_error("event_photo", f"{type(exc).__name__}: picture download failed", 1)
            continue
        digest = photo_fingerprint(content)
        production = store_production_photo(settings, content, content_type)
        created = queue.remember_photo(
            digest,
            fingerprint,
            picture_url,
            content,
            content_type,
            production["reason"],
        )
        if created:
            new_photos += 1
        else:
            linked_duplicates += 1
    return {
        "fetched": len(events),
        "new_events": new_events,
        "new_photos": new_photos,
        "duplicate_photos": linked_duplicates,
        "flagged": flagged,
        "photo_persist_enabled": settings.photo_persist_enabled,
        "source_device_id": device.device_id,
    }


def sync_once(
    settings: AttendanceSettings,
    reader: HikvisionReader | None,
    queue: LocalQueue,
    *,
    start: str = "",
    end: str = "",
) -> dict:
    if not settings.sync_enabled:
        for device in settings.resolved_devices():
            queue.heartbeat_device(device.device_id, device.host, device.role, "sync_disabled", "")
        queue.heartbeat("sync_disabled")
        return {
            "status": "sync_disabled",
            "device_contacted": False,
            "devices": queue.device_statuses(),
            **queue.counts(),
        }
    if reader is None:
        queue.heartbeat("reader_missing")
        queue.log_error("sync", "reader missing", 1)
        return {"status": "reader_missing", "device_contacted": False, **queue.counts()}
    try:
        profiles = collect_profiles(reader)
        queue.replace_profiles(profiles)
        result = ingest_events(reader, queue, settings, start, end)
        queue.heartbeat("ok")
        return {"status": "ok", "device_contacted": True, "profiles": len(profiles), **result, **queue.counts()}
    except Exception as exc:
        queue.heartbeat("error")
        queue.log_error("sync", type(exc).__name__, 1)
        return {"status": "error", "device_contacted": True, "error": type(exc).__name__, **queue.counts()}


def sync_all(
    settings: AttendanceSettings,
    readers: dict[str, HikvisionReader],
    queue: LocalQueue,
    *,
    start: str = "",
    end: str = "",
) -> dict:
    """Each terminal is isolated. A failure on one does not stop the other."""
    reports: list[dict] = []
    if not settings.sync_enabled:
        for device in settings.resolved_devices():
            queue.heartbeat_device(device.device_id, device.host, device.role, "sync_disabled", "")
            reports.append(
                {
                    "device_id": device.device_id,
                    "host": device.host,
                    "role": device.role,
                    "status": "sync_disabled",
                    "device_contacted": False,
                }
            )
        queue.heartbeat("sync_disabled")
        return {"status": "sync_disabled", "device_contacted": False, "devices": reports, **queue.counts()}

    any_error = False
    any_ok = False
    for device in settings.resolved_devices():
        if not getattr(device, "enabled", True):
            queue.heartbeat_device(device.device_id, device.host, device.role, "disabled", "")
            reports.append(
                {
                    "device_id": device.device_id,
                    "host": device.host,
                    "role": device.role,
                    "status": "disabled",
                    "device_contacted": False,
                }
            )
            continue
        reader = readers.get(device.device_id)
        error_name = ""
        result = None
        for attempt in (1, 2):
            try:
                if reader is None:
                    raise RuntimeError("reader_missing")
                reader.device = device
                profiles = collect_profiles(reader)
                for profile in profiles:
                    queue.remember_profile(device.device_id, profile)
                result = ingest_events(reader, queue, settings, start, end, device=device)
                error_name = ""
                break
            except Exception as exc:
                error_name = type(exc).__name__
                queue.log_error(f"sync:{device.device_id}", error_name, attempt)
        if result is not None and not error_name:
            queue.heartbeat_device(device.device_id, device.host, device.role, "ok", "")
            reports.append(
                {
                    "device_id": device.device_id,
                    "host": device.host,
                    "role": device.role,
                    "status": "ok",
                    "device_contacted": True,
                    **result,
                }
            )
            any_ok = True
        else:
            any_error = True
            queue.heartbeat_device(device.device_id, device.host, device.role, "error", error_name)
            reports.append(
                {
                    "device_id": device.device_id,
                    "host": device.host,
                    "role": device.role,
                    "status": "error",
                    "device_contacted": reader is not None,
                    "error": error_name,
                }
            )
    if any_error and any_ok:
        overall = "partial"
    elif any_error:
        overall = "error"
    else:
        overall = "ok"
    queue.heartbeat(overall)
    return {"status": overall, "device_contacted": any_ok or any_error, "devices": reports, **queue.counts()}

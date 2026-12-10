"""Pure helpers for fleet distance merge and live-position freshness."""
from __future__ import annotations

from datetime import datetime, timezone

# Bump when distance window/merge/filter semantics change so process-local
# fleet distance cache cannot reuse stale payloads across algorithm revisions.
DISTANCE_ALGORITHM_VERSION = 3


def fleet_distance_cache_key(vehicle_ids, start_utc, week_start_utc, algorithm_version=None):
    """Stable cache identity for fleet daily/weekly distance payloads."""
    version = DISTANCE_ALGORITHM_VERSION if algorithm_version is None else int(algorithm_version)
    ids = tuple(sorted(int(vid) for vid in (vehicle_ids or [])))
    start = naive_utc(start_utc)
    week_start = naive_utc(week_start_utc)
    return (
        version,
        ids,
        start.isoformat(sep=" ", timespec="seconds") if start else None,
        week_start.isoformat(sep=" ", timespec="seconds") if week_start else None,
    )


def naive_utc(value):
    if value is None:
        return None
    if getattr(value, "tzinfo", None) is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def utc_iso(value):
    if value is None:
        return None
    value = naive_utc(value)
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat()


def normalize_plate(value):
    return "".join(str(value or "").strip().upper().split())


def _clone_point(row, **overrides):
    data = {
        "vehicle_id": getattr(row, "vehicle_id", None),
        "latitude": getattr(row, "latitude", None),
        "longitude": getattr(row, "longitude", None),
        "speed": getattr(row, "speed", None),
        "recorded_at": naive_utc(getattr(row, "recorded_at", None)),
        "id": getattr(row, "id", None),
        "source": getattr(row, "source", None),
    }
    data.update(overrides)
    if "recorded_at" in overrides:
        data["recorded_at"] = naive_utc(overrides["recorded_at"])
    return type("DistancePoint", (), data)()


def remap_legacy_gps_rows(gps_rows, legacy_to_mes):
    """Rewrite GpsLocation.vehicle_id to MesVehicle.id when plate mapping exists.

    Unmapped legacy rows are dropped so numeric ID collisions cannot mix two
    physical vehicles into one distance series.
    """
    remapped = []
    for row in gps_rows or []:
        mes_id = legacy_to_mes.get(int(row.vehicle_id))
        if mes_id is None:
            continue
        remapped.append(_clone_point(row, vehicle_id=int(mes_id), source="gps_location_mapped"))
    return remapped


def merge_distance_rows(mes_trip_rows, remapped_gps_rows):
    """Merge canonical MES trip points with plate-mapped legacy GPS rows.

    Both inputs must already use MesVehicle.id. Near-identical samples with the
    same vehicle, rounded coords, and equal UTC timestamp are de-duplicated.
    Same coords with different timestamps are kept (distinct samples).
    """
    merged = {}
    for row in list(mes_trip_rows or []) + list(remapped_gps_rows or []):
        recorded = naive_utc(getattr(row, "recorded_at", None))
        key = (
            int(row.vehicle_id),
            round(float(row.latitude or 0), 5),
            round(float(row.longitude or 0), 5),
            recorded.isoformat() if recorded else "",
        )
        if key in merged:
            continue
        merged[key] = _clone_point(
            row,
            vehicle_id=int(row.vehicle_id),
            recorded_at=recorded,
            source=getattr(row, "source", None) or "merged",
        )
    return list(merged.values())


def distance_by_vehicle(rows, haversine_meters, *, window_start=None):
    """Haversine distance per vehicle with optional Asia/Tashkent window.

    Contract:
    - ``None`` — fewer than two usable points (cannot compute distance)
    - ``0.0`` — enough points, but no accepted travel segments
    - ``> 0`` — summed accepted segment length in km

    When ``window_start`` is set, points before the window act only as a seed for
    the first in-window segment; only segments whose end timestamp is inside the
    window contribute meters.
    """
    grouped = {}
    for row in rows or []:
        grouped.setdefault(int(row.vehicle_id), []).append(row)

    window_start = naive_utc(window_start) if window_start is not None else None
    result = {}
    for vid, points in grouped.items():
        points = sorted(
            points,
            key=lambda item: (
                naive_utc(item.recorded_at) or datetime.min,
                getattr(item, "id", 0) or 0,
            ),
        )
        if window_start is not None:
            before = [p for p in points if naive_utc(p.recorded_at) and naive_utc(p.recorded_at) < window_start]
            inside = [p for p in points if naive_utc(p.recorded_at) and naive_utc(p.recorded_at) >= window_start]
            seed = before[-1:] if before else []
            points = seed + inside

        usable = [
            p
            for p in points
            if p.latitude is not None
            and p.longitude is not None
            and naive_utc(p.recorded_at) is not None
        ]
        if len(usable) < 2:
            result[vid] = None
            continue

        meters = 0.0
        samples = 0
        for prev, cur in zip(usable, usable[1:]):
            prev_at = naive_utc(prev.recorded_at)
            cur_at = naive_utc(cur.recorded_at)
            if window_start is not None and cur_at < window_start:
                continue
            dt_seconds = (cur_at - prev_at).total_seconds()
            if dt_seconds <= 0 or dt_seconds > 300.0:
                continue
            segment_m = haversine_meters(
                prev.latitude, prev.longitude, cur.latitude, cur.longitude
            )
            if segment_m < 12.0:
                continue
            prev_speed = float(prev.speed) if prev.speed is not None else 0.0
            cur_speed = float(cur.speed) if cur.speed is not None else 0.0
            if prev_speed <= 1.5 and cur_speed <= 1.5 and segment_m < 50.0:
                continue
            if (segment_m / dt_seconds) * 3.6 > 160.0:
                continue
            meters += segment_m
            samples += 1
        result[vid] = round(meters / 1000.0, 2) if samples else 0.0
    return result


def fleet_device_point(device):
    """Build a live map point from MesGpsDevice cache.

    Heartbeat (``last_seen_at``) is contact only. Position freshness comes from
    ``last_captured_at`` alone. Missing capture time never borrows heartbeat age.
    """
    if (
        not device
        or device.status != "active"
        or device.last_latitude is None
        or device.last_longitude is None
    ):
        return None

    captured = naive_utc(device.last_captured_at)
    received = naive_utc(device.last_seen_at)
    return {
        "latitude": device.last_latitude,
        "longitude": device.last_longitude,
        "accuracy_m": None,
        "speed_kmh": device.last_speed_kmh,
        "heading_deg": device.last_heading_deg,
        "battery_level": None,
        "captured_at": utc_iso(captured),
        "received_at": utc_iso(received or captured),
        "_signal_at": captured,
        "_contact_at": received,
        "_source": "device" if captured is not None else "device_missing_capture_time",
    }


def choose_fleet_latest(trip_latest, device_point):
    """Prefer the fresher of trip-latest vs device cache by capture time only."""
    trip_time = None
    if trip_latest is not None:
        trip_time = naive_utc(trip_latest.captured_at)
    device_time = device_point.get("_signal_at") if device_point else None

    if trip_latest is not None and device_point is not None:
        if device_time is not None and (trip_time is None or device_time > trip_time):
            return None, device_point, "device_fresher_than_trip"
        if trip_time is not None:
            return trip_latest, None, "trip_latest"
        if device_time is not None:
            return None, device_point, "device_cache"
        # Both lack capture time — keep trip packet (still a position write).
        return trip_latest, None, "trip_latest_missing_capture"
    if trip_latest is not None:
        return trip_latest, None, "trip_latest"
    if device_point is not None:
        return None, device_point, device_point.get("_source") or "device_cache"
    return None, None, "none"


def resolve_fleet_motion_status(current_speed, moving_speed_kmh=1.0):
    """Map speed to motion status without inventing stopped from null speed."""
    if current_speed is None:
        return "speed_unknown", "speed_unknown"
    if float(current_speed) > float(moving_speed_kmh):
        return "moving", "speed_above_threshold"
    return "stopped", "speed_at_or_below_threshold"

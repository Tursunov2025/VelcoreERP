"""Pure helpers for fleet distance merge and live-position freshness."""
from __future__ import annotations

from datetime import datetime, timezone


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
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat()


def distance_by_vehicle(rows, haversine_meters):
    grouped = {}
    for row in rows:
        grouped.setdefault(row.vehicle_id, []).append(row)

    result = {}
    for vid, points in grouped.items():
        points = sorted(
            points,
            key=lambda item: (
                item.recorded_at or datetime.min,
                getattr(item, "id", 0) or 0,
            ),
        )
        meters = 0.0
        samples = 0
        for prev, cur in zip(points, points[1:]):
            if (
                prev.latitude is None
                or prev.longitude is None
                or cur.latitude is None
                or cur.longitude is None
                or prev.recorded_at is None
                or cur.recorded_at is None
            ):
                continue
            dt_seconds = (cur.recorded_at - prev.recorded_at).total_seconds()
            if dt_seconds <= 0 or dt_seconds > 300.0:
                continue
            segment_m = haversine_meters(
                prev.latitude, prev.longitude, cur.latitude, cur.longitude
            )
            if segment_m < 12.0:
                continue
            prev_speed = float(prev.speed or 0.0)
            cur_speed = float(cur.speed or 0.0)
            if prev_speed <= 1.5 and cur_speed <= 1.5 and segment_m < 50.0:
                continue
            if (segment_m / dt_seconds) * 3.6 > 160.0:
                continue
            meters += segment_m
            samples += 1
        if samples or points:
            result[vid] = round(meters / 1000.0, 2)
    return result


def merge_distance_rows(gps_rows, trip_rows):
    """Combine GpsLocation + MesTripLocation, de-duping near-identical samples."""
    merged = {}
    for row in list(gps_rows) + list(trip_rows):
        key = (
            int(row.vehicle_id),
            round(float(row.latitude or 0), 5),
            round(float(row.longitude or 0), 5),
            (row.recorded_at.isoformat() if row.recorded_at else ""),
        )
        if key in merged:
            continue
        merged[key] = row
    return list(merged.values())


def fleet_device_point(device):
    if (
        not device
        or device.status != "active"
        or device.last_latitude is None
        or device.last_longitude is None
    ):
        return None
    captured = naive_utc(device.last_captured_at) or naive_utc(device.last_seen_at)
    return {
        "latitude": device.last_latitude,
        "longitude": device.last_longitude,
        "accuracy_m": None,
        "speed_kmh": device.last_speed_kmh,
        "heading_deg": device.last_heading_deg,
        "battery_level": None,
        "captured_at": utc_iso(captured),
        "received_at": utc_iso(naive_utc(device.last_seen_at) or captured),
        "_signal_at": captured,
        "_source": "device",
    }


def choose_fleet_latest(trip_latest, device_point):
    """Prefer the fresher of trip-latest vs live device cache by capture time."""
    trip_time = None
    if trip_latest is not None:
        trip_time = naive_utc(trip_latest.captured_at) or naive_utc(trip_latest.received_at)
    device_time = device_point.get("_signal_at") if device_point else None

    if trip_latest is not None and device_point is not None:
        if device_time and (trip_time is None or device_time > trip_time):
            return None, device_point, "device_fresher_than_trip"
        return trip_latest, None, "trip_latest"
    if trip_latest is not None:
        return trip_latest, None, "trip_latest"
    if device_point is not None:
        return None, device_point, "device_cache"
    return None, None, "none"

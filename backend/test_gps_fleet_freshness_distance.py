"""Regression tests for fleet freshness + distance merge (no FastAPI import)."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from math import asin, cos, radians, sin, sqrt

from services.gps_fleet_metrics import (
    choose_fleet_latest,
    distance_by_vehicle,
    fleet_device_point,
    merge_distance_rows,
)


def haversine_meters(lat1, lon1, lat2, lon2):
    """Local stub so tests do not require httpx/gps_geocode deps."""
    r = 6371000.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * r * asin(sqrt(a))


def test_choose_fleet_prefers_fresher_device_over_stale_trip_latest():
    trip_latest = SimpleNamespace(
        captured_at=datetime.utcnow() - timedelta(hours=2),
        received_at=datetime.utcnow() - timedelta(hours=2),
        latitude=41.0,
        longitude=69.0,
        speed_kmh=0,
    )
    device = SimpleNamespace(
        status="active",
        last_latitude=41.3,
        last_longitude=69.2,
        last_speed_kmh=42.0,
        last_heading_deg=90.0,
        last_captured_at=datetime.utcnow() - timedelta(seconds=20),
        last_seen_at=datetime.utcnow() - timedelta(seconds=5),
    )
    device_point = fleet_device_point(device)
    latest, physical, source = choose_fleet_latest(trip_latest, device_point)
    assert latest is None
    assert physical is not None
    assert physical["latitude"] == 41.3
    assert source == "device_fresher_than_trip"


def test_choose_fleet_keeps_trip_when_fresher_than_device():
    now = datetime.utcnow()
    trip_latest = SimpleNamespace(
        captured_at=now - timedelta(seconds=10),
        received_at=now - timedelta(seconds=5),
        latitude=41.1,
        longitude=69.1,
        speed_kmh=30,
    )
    device = SimpleNamespace(
        status="active",
        last_latitude=41.0,
        last_longitude=69.0,
        last_speed_kmh=0,
        last_heading_deg=0,
        last_captured_at=now - timedelta(minutes=5),
        last_seen_at=now - timedelta(seconds=1),
    )
    latest, physical, source = choose_fleet_latest(trip_latest, fleet_device_point(device))
    assert latest is trip_latest
    assert physical is None
    assert source == "trip_latest"


def test_heartbeat_seen_without_capture_does_not_invent_fresh_coords():
    device = SimpleNamespace(
        status="active",
        last_latitude=None,
        last_longitude=None,
        last_speed_kmh=None,
        last_heading_deg=None,
        last_captured_at=None,
        last_seen_at=datetime.utcnow(),
    )
    assert fleet_device_point(device) is None


def test_inactive_device_is_not_used_as_live_point():
    device = SimpleNamespace(
        status="inactive",
        last_latitude=41.3,
        last_longitude=69.2,
        last_speed_kmh=10,
        last_heading_deg=1,
        last_captured_at=datetime.utcnow(),
        last_seen_at=datetime.utcnow(),
    )
    assert fleet_device_point(device) is None


def test_distance_merge_dedupes_identical_samples():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    gps = [
        SimpleNamespace(vehicle_id=1, latitude=41.0, longitude=69.0, speed=30, recorded_at=t0, id=1),
        SimpleNamespace(vehicle_id=1, latitude=41.01, longitude=69.01, speed=30, recorded_at=t1, id=2),
    ]
    trip = [
        SimpleNamespace(vehicle_id=1, latitude=41.0, longitude=69.0, speed=30, recorded_at=t0, id=10),
        SimpleNamespace(vehicle_id=1, latitude=41.01, longitude=69.01, speed=30, recorded_at=t1, id=11),
    ]
    merged = merge_distance_rows(gps, trip)
    assert len(merged) == 2
    dist = distance_by_vehicle(merged, haversine_meters)
    assert 1 in dist
    assert dist[1] > 0


def test_duplicate_packet_does_not_double_distance():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    rows = [
        SimpleNamespace(vehicle_id=2, latitude=41.0, longitude=69.0, speed=40, recorded_at=t0, id=1),
        SimpleNamespace(vehicle_id=2, latitude=41.02, longitude=69.02, speed=40, recorded_at=t1, id=2),
    ]
    once = distance_by_vehicle(rows, haversine_meters)[2]
    twice = distance_by_vehicle(merge_distance_rows(rows, rows), haversine_meters)[2]
    assert once == twice


def test_stationary_jitter_does_not_inflate_km():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    rows = [
        SimpleNamespace(vehicle_id=3, latitude=41.0, longitude=69.0, speed=0.2, recorded_at=t0, id=1),
        SimpleNamespace(vehicle_id=3, latitude=41.0001, longitude=69.0001, speed=0.1, recorded_at=t1, id=2),
    ]
    dist = distance_by_vehicle(rows, haversine_meters)
    assert dist[3] == 0.0


def test_outdated_timestamp_gap_skips_jump():
    t0 = datetime.utcnow() - timedelta(hours=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    rows = [
        SimpleNamespace(vehicle_id=4, latitude=41.0, longitude=69.0, speed=50, recorded_at=t0, id=1),
        SimpleNamespace(vehicle_id=4, latitude=42.0, longitude=70.0, speed=50, recorded_at=t1, id=2),
    ]
    dist = distance_by_vehicle(rows, haversine_meters)
    assert dist[4] == 0.0


def test_distance_by_vehicle_returns_zero_for_single_point_presence():
    rows = [
        SimpleNamespace(
            vehicle_id=7,
            latitude=41.0,
            longitude=69.0,
            speed=0,
            recorded_at=datetime.utcnow(),
            id=1,
        )
    ]
    dist = distance_by_vehicle(rows, haversine_meters)
    assert dist[7] == 0.0

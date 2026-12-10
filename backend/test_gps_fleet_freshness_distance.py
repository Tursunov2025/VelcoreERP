"""Regression tests for fleet freshness, distance windows, and identity merge."""
from datetime import datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from services.gps_fleet_metrics import (
    choose_fleet_latest,
    distance_by_vehicle,
    fleet_device_point,
    merge_distance_rows,
    naive_utc,
    normalize_plate,
    remap_legacy_gps_rows,
    resolve_fleet_motion_status,
)


def haversine_meters(lat1, lon1, lat2, lon2):
    r = 6371000.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * r * asin(sqrt(a))


def _point(vid, lat, lon, speed, when, pid=1, source=None):
    return SimpleNamespace(
        vehicle_id=vid,
        latitude=lat,
        longitude=lon,
        speed=speed,
        recorded_at=when,
        id=pid,
        source=source,
    )


def test_speed_null_fresh_fix_is_speed_unknown_not_stopped():
    status, reason = resolve_fleet_motion_status(None, moving_speed_kmh=1.0)
    assert status == "speed_unknown"
    assert reason == "speed_unknown"
    assert resolve_fleet_motion_status(0.0)[0] == "stopped"
    assert resolve_fleet_motion_status(12.0)[0] == "moving"


def test_heartbeat_without_capture_does_not_invent_fresh_coords_age():
    device = SimpleNamespace(
        status="active",
        last_latitude=41.3,
        last_longitude=69.2,
        last_speed_kmh=10,
        last_heading_deg=1,
        last_captured_at=None,
        last_seen_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    point = fleet_device_point(device)
    assert point is not None
    assert point["_signal_at"] is None
    assert point["_contact_at"] is not None
    assert point["_source"] == "device_missing_capture_time"


def test_heartbeat_only_device_without_coords_is_none():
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
    latest, physical, source = choose_fleet_latest(trip_latest, fleet_device_point(device))
    assert latest is None
    assert physical["latitude"] == 41.3
    assert source == "device_fresher_than_trip"


def test_device_heartbeat_does_not_beat_trip_capture():
    now = datetime.utcnow()
    trip_latest = SimpleNamespace(
        captured_at=now - timedelta(minutes=1),
        received_at=now - timedelta(minutes=1),
        latitude=41.1,
        longitude=69.1,
        speed_kmh=20,
    )
    device = SimpleNamespace(
        status="active",
        last_latitude=41.0,
        last_longitude=69.0,
        last_speed_kmh=None,
        last_heading_deg=None,
        last_captured_at=now - timedelta(hours=3),
        last_seen_at=now,  # fresh heartbeat only
    )
    latest, physical, source = choose_fleet_latest(trip_latest, fleet_device_point(device))
    assert latest is trip_latest
    assert physical is None
    assert source == "trip_latest"


def test_day_boundary_seed_point_counts_first_segment_only_in_window():
    tz = ZoneInfo("Asia/Tashkent")
    local_midnight = datetime(2026, 3, 15, 0, 0, 0, tzinfo=tz)
    start_utc = local_midnight.astimezone(timezone.utc).replace(tzinfo=None)
    before = start_utc - timedelta(minutes=2)
    after = start_utc + timedelta(minutes=1)
    rows = [
        _point(1, 41.0, 69.0, 40, before, 1),
        _point(1, 41.02, 69.02, 40, after, 2),
    ]
    daily = distance_by_vehicle(rows, haversine_meters, window_start=start_utc)
    assert daily[1] is not None and daily[1] > 0

    # Points entirely before the day leave only a seed → insufficient data (null).
    only_before = [
        _point(1, 41.0, 69.0, 40, before - timedelta(minutes=3), 1),
        _point(1, 41.02, 69.02, 40, before, 2),
    ]
    assert distance_by_vehicle(only_before, haversine_meters, window_start=start_utc)[1] is None


def test_asia_tashkent_midnight_conversion_is_stable():
    tz = ZoneInfo("Asia/Tashkent")
    local = datetime(2026, 6, 10, 0, 0, 0, tzinfo=tz)
    utc_naive = local.astimezone(timezone.utc).replace(tzinfo=None)
    # Uzbekistan is UTC+5 year-round.
    assert utc_naive.hour == 19
    assert utc_naive.day == 9
    assert naive_utc(local) == utc_naive


def test_merge_keeps_same_coords_with_different_timestamps():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    trip = [_point(5, 41.0, 69.0, 10, t0, 1, "trip")]
    gps = [_point(5, 41.0, 69.0, 10, t1, 2, "gps")]
    merged = merge_distance_rows(trip, gps)
    assert len(merged) == 2


def test_legacy_and_mes_same_numeric_id_do_not_mix_without_mapping():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    # Legacy vehicle_id=7 and MES vehicle_id=7 are different namespaces.
    legacy_rows = [_point(7, 40.0, 68.0, 30, t0, 1)]
    mes_rows = [_point(7, 41.0, 69.0, 30, t1, 2)]
    remapped = remap_legacy_gps_rows(legacy_rows, legacy_to_mes={})  # no plate map
    assert remapped == []
    merged = merge_distance_rows(mes_rows, remapped)
    assert len(merged) == 1
    assert merged[0].latitude == 41.0


def test_plate_mapped_legacy_rows_merge_into_mes_vehicle():
    t0 = datetime.utcnow() - timedelta(minutes=3)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    legacy_rows = [_point(99, 41.0, 69.0, 35, t0, 1)]
    remapped = remap_legacy_gps_rows(legacy_rows, legacy_to_mes={99: 3})
    assert remapped[0].vehicle_id == 3
    trip = [_point(3, 41.008, 69.008, 35, t1, 2)]
    merged = merge_distance_rows(trip, remapped)
    dist = distance_by_vehicle(merged, haversine_meters)
    assert dist[3] > 0


def test_single_gps_point_returns_null_not_zero():
    rows = [_point(7, 41.0, 69.0, 0, datetime.utcnow(), 1)]
    dist = distance_by_vehicle(rows, haversine_meters)
    assert dist[7] is None


def test_two_stationary_points_return_zero_not_null():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    rows = [
        _point(8, 41.0, 69.0, 0.2, t0, 1),
        _point(8, 41.0001, 69.0001, 0.1, t1, 2),
    ]
    dist = distance_by_vehicle(rows, haversine_meters)
    assert dist[8] == 0.0


def test_mixed_old_and_new_sources_dedupe_identical_timestamp():
    t0 = datetime.utcnow() - timedelta(minutes=2)
    t1 = datetime.utcnow() - timedelta(minutes=1)
    trip = [
        _point(1, 41.0, 69.0, 30, t0, 10),
        _point(1, 41.01, 69.01, 30, t1, 11),
    ]
    gps = [
        _point(1, 41.0, 69.0, 30, t0, 1),
        _point(1, 41.01, 69.01, 30, t1, 2),
    ]
    merged = merge_distance_rows(trip, gps)
    assert len(merged) == 2
    once = distance_by_vehicle(merged, haversine_meters)[1]
    twice = distance_by_vehicle(merge_distance_rows(merged, merged), haversine_meters)[1]
    assert once == twice
    assert once > 0


def test_normalize_plate_collapses_whitespace_and_case():
    assert normalize_plate(" 01 a 777 aa ") == "01A777AA"


def test_unique_plate_maps_both_sides():
    from services.gps_vehicle_identity import build_unique_plate_maps

    mes = [(10, "01 A 111 AA"), (11, "02B222BB")]
    legacy = [(100, "01a111aa"), (200, "02 B 222 BB")]
    mes_to_legacy, legacy_to_mes, diag = build_unique_plate_maps(mes, legacy)
    assert mes_to_legacy == {10: 100, 11: 200}
    assert legacy_to_mes == {100: 10, 200: 11}
    assert diag["mapped"] == 2
    assert diag["rejected_plates"] == []


def test_duplicate_mes_plate_rejects_mapping():
    from services.gps_vehicle_identity import build_unique_plate_maps

    mes = [(10, "01A111AA"), (12, "01 A 111 AA")]
    legacy = [(100, "01A111AA")]
    mes_to_legacy, legacy_to_mes, diag = build_unique_plate_maps(mes, legacy)
    assert mes_to_legacy == {}
    assert legacy_to_mes == {}
    assert diag["rejected_duplicate_mes"] == 1
    assert diag["rejected_plates"][0]["reason"] == "duplicate_plate_mes"


def test_duplicate_legacy_plate_rejects_mapping():
    from services.gps_vehicle_identity import build_unique_plate_maps

    mes = [(10, "01A111AA")]
    legacy = [(100, "01A111AA"), (101, "01a111aa")]
    mes_to_legacy, legacy_to_mes, diag = build_unique_plate_maps(mes, legacy)
    assert mes_to_legacy == {}
    assert legacy_to_mes == {}
    assert diag["rejected_duplicate_legacy"] == 1


def test_empty_plate_is_skipped():
    from services.gps_vehicle_identity import build_unique_plate_maps

    mes = [(10, "   "), (11, None), (12, "01A111AA")]
    legacy = [(100, ""), (200, "01A111AA")]
    mes_to_legacy, legacy_to_mes, diag = build_unique_plate_maps(mes, legacy)
    assert mes_to_legacy == {12: 200}
    assert legacy_to_mes == {200: 12}
    assert diag["skipped_empty_plate"] >= 3


def test_same_integer_id_different_plates_do_not_map():
    from services.gps_vehicle_identity import build_unique_plate_maps

    mes = [(7, "MES-ONLY-1")]
    legacy = [(7, "LEGACY-ONLY-9")]
    mes_to_legacy, legacy_to_mes, diag = build_unique_plate_maps(mes, legacy)
    assert mes_to_legacy == {}
    assert legacy_to_mes == {}
    assert diag["mapped"] == 0


def test_distance_cache_key_changes_with_fleet_day_and_version():
    from services.gps_fleet_metrics import DISTANCE_ALGORITHM_VERSION, fleet_distance_cache_key

    start = datetime(2026, 3, 15, 19, 0, 0)
    week = datetime(2026, 3, 9, 19, 0, 0)
    key_a = fleet_distance_cache_key([3, 1, 2], start, week)
    key_b = fleet_distance_cache_key([1, 2, 3], start, week)
    assert key_a == key_b
    assert key_a[0] == DISTANCE_ALGORITHM_VERSION
    assert key_a[1] == (1, 2, 3)

    other_fleet = fleet_distance_cache_key([1, 2], start, week)
    other_day = fleet_distance_cache_key([1, 2, 3], start + timedelta(days=1), week)
    other_week = fleet_distance_cache_key([1, 2, 3], start, week + timedelta(days=7))
    other_version = fleet_distance_cache_key([1, 2, 3], start, week, algorithm_version=999)
    assert key_a != other_fleet
    assert key_a != other_day
    assert key_a != other_week
    assert key_a != other_version

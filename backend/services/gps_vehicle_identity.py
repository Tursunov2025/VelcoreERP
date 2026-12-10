"""Plate-based identity bridge between legacy vehicles and MES vehicles.

GpsLocation.vehicle_id / GpsAlertState.vehicle_id → vehicles.id
MesTripLocation.vehicle_id / MesGpsDevice.vehicle_id → mes_vehicles.id

Equal integer IDs are never treated as the same physical vehicle. A mapping is
valid only when the normalized plate is unique on BOTH sides (exactly one MES
row and exactly one legacy row).
"""
from __future__ import annotations

import logging
from collections import defaultdict

from services.gps_fleet_metrics import normalize_plate

_log = logging.getLogger("velcore.gps_vehicle_identity")


def group_ids_by_normalized_plate(rows):
    """Group entity ids by normalize_plate(plate). Empty plates are skipped."""
    groups = defaultdict(list)
    for entity_id, plate_raw in rows or []:
        plate = normalize_plate(plate_raw)
        if not plate:
            continue
        groups[plate].append(int(entity_id))
    return dict(groups)


def build_unique_plate_maps(mes_rows, legacy_rows, *, logger=None):
    """Build bidirectional maps from plate groups.

    Parameters
    ----------
    mes_rows, legacy_rows:
        Iterable of ``(id, plate_raw)``.
    logger:
        Optional logger; defaults to module logger.

    Returns
    -------
    (mes_to_legacy, legacy_to_mes, diagnostics)
    """
    log = logger or _log
    mes_groups = group_ids_by_normalized_plate(mes_rows)
    legacy_groups = group_ids_by_normalized_plate(legacy_rows)

    mes_to_legacy = {}
    legacy_to_mes = {}
    diagnostics = {
        "mapped": 0,
        "rejected_duplicate_mes": 0,
        "rejected_duplicate_legacy": 0,
        "rejected_duplicate_both": 0,
        "skipped_empty_plate": 0,
        "rejected_plates": [],
    }

    # Count empty-plate inputs for diagnostics (not mapped).
    for _, plate_raw in list(mes_rows or []) + list(legacy_rows or []):
        if not normalize_plate(plate_raw):
            diagnostics["skipped_empty_plate"] += 1

    shared_plates = set(mes_groups) & set(legacy_groups)
    for plate in sorted(shared_plates):
        mes_ids = sorted(set(mes_groups[plate]))
        legacy_ids = sorted(set(legacy_groups[plate]))
        mes_dup = len(mes_ids) != 1
        legacy_dup = len(legacy_ids) != 1
        if mes_dup or legacy_dup:
            if mes_dup and legacy_dup:
                diagnostics["rejected_duplicate_both"] += 1
                reason = "duplicate_plate_both_sides"
            elif mes_dup:
                diagnostics["rejected_duplicate_mes"] += 1
                reason = "duplicate_plate_mes"
            else:
                diagnostics["rejected_duplicate_legacy"] += 1
                reason = "duplicate_plate_legacy"
            diagnostics["rejected_plates"].append(
                {
                    "plate": plate,
                    "reason": reason,
                    "mes_ids": mes_ids,
                    "legacy_ids": legacy_ids,
                }
            )
            log.warning(
                "GPS plate mapping rejected plate=%s reason=%s mes_ids=%s legacy_ids=%s",
                plate,
                reason,
                mes_ids,
                legacy_ids,
            )
            continue

        mes_id = mes_ids[0]
        legacy_id = legacy_ids[0]
        mes_to_legacy[mes_id] = legacy_id
        legacy_to_mes[legacy_id] = mes_id
        diagnostics["mapped"] += 1

    if diagnostics["rejected_plates"]:
        log.warning(
            "GPS plate mapping summary mapped=%s rejected_mes=%s rejected_legacy=%s rejected_both=%s",
            diagnostics["mapped"],
            diagnostics["rejected_duplicate_mes"],
            diagnostics["rejected_duplicate_legacy"],
            diagnostics["rejected_duplicate_both"],
        )
    return mes_to_legacy, legacy_to_mes, diagnostics


def build_mes_legacy_vehicle_maps(db, mes_vehicles):
    """Return (mes_to_legacy, legacy_to_mes) for the provided MesVehicle rows."""
    from models import MesVehicle, Vehicle

    mes_rows = [
        (vehicle.id, getattr(vehicle, "registration_number", None))
        for vehicle in (mes_vehicles or [])
    ]
    # Uniqueness must consider the full MES table for shared plates, not only
    # the fleet subset — otherwise a duplicate outside the subset could slip in.
    all_mes_rows = db.query(MesVehicle.id, MesVehicle.registration_number).all()
    legacy_rows = db.query(Vehicle.id, Vehicle.plate_number).all()

    # Restrict candidate MES plates to the requested fleet, but evaluate
    # uniqueness against all MES rows that share those plates.
    fleet_plates = {
        normalize_plate(plate)
        for _, plate in mes_rows
        if normalize_plate(plate)
    }
    scoped_mes = [
        (entity_id, plate)
        for entity_id, plate in all_mes_rows
        if normalize_plate(plate) in fleet_plates
    ]
    mes_to_legacy, legacy_to_mes, _diagnostics = build_unique_plate_maps(
        scoped_mes, legacy_rows
    )
    # Only expose maps for vehicles in the requested set.
    fleet_ids = {int(vehicle.id) for vehicle in (mes_vehicles or [])}
    mes_to_legacy = {
        mes_id: legacy_id
        for mes_id, legacy_id in mes_to_legacy.items()
        if mes_id in fleet_ids
    }
    legacy_to_mes = {
        legacy_id: mes_id
        for legacy_id, mes_id in legacy_to_mes.items()
        if mes_id in fleet_ids
    }
    return mes_to_legacy, legacy_to_mes


def resolve_legacy_vehicle_id(db, mes_vehicle_id):
    """Lookup a single MES → legacy vehicle id via unique plate match."""
    from models import MesVehicle, Vehicle

    if mes_vehicle_id is None:
        return None
    mes = db.get(MesVehicle, int(mes_vehicle_id))
    if not mes:
        return None
    plate = normalize_plate(mes.registration_number)
    if not plate:
        return None

    mes_rows = db.query(MesVehicle.id, MesVehicle.registration_number).all()
    legacy_rows = db.query(Vehicle.id, Vehicle.plate_number).all()
    mes_to_legacy, _legacy_to_mes, _diagnostics = build_unique_plate_maps(
        mes_rows, legacy_rows
    )
    return mes_to_legacy.get(int(mes_vehicle_id))

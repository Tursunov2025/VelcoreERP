"""Plate-based identity bridge between legacy vehicles and MES vehicles.

GpsLocation.vehicle_id references vehicles.id.
MesTripLocation.vehicle_id references mes_vehicles.id.

Never treat equal integer IDs as the same physical vehicle. Mapping is only
valid when registration/plate numbers match after normalization.
"""
from __future__ import annotations

from models import MesVehicle, Vehicle
from services.gps_fleet_metrics import normalize_plate


def build_mes_legacy_vehicle_maps(db, mes_vehicles):
    """Return (mes_to_legacy, legacy_to_mes) for the provided MesVehicle rows."""
    plate_to_mes = {}
    for vehicle in mes_vehicles or []:
        plate = normalize_plate(getattr(vehicle, "registration_number", None))
        if plate:
            plate_to_mes[plate] = int(vehicle.id)

    mes_to_legacy = {}
    legacy_to_mes = {}
    if not plate_to_mes:
        return mes_to_legacy, legacy_to_mes

    legacy_rows = db.query(Vehicle.id, Vehicle.plate_number).all()
    for legacy_id, plate_number in legacy_rows:
        plate = normalize_plate(plate_number)
        mes_id = plate_to_mes.get(plate)
        if mes_id is None:
            continue
        # First match wins; duplicates stay unmapped on purpose.
        if mes_id in mes_to_legacy or int(legacy_id) in legacy_to_mes:
            continue
        mes_to_legacy[mes_id] = int(legacy_id)
        legacy_to_mes[int(legacy_id)] = mes_id
    return mes_to_legacy, legacy_to_mes


def resolve_legacy_vehicle_id(db, mes_vehicle_id):
    """Lookup a single MES → legacy vehicle id via plate match. None if unknown."""
    if mes_vehicle_id is None:
        return None
    mes = db.get(MesVehicle, int(mes_vehicle_id))
    if not mes:
        return None
    plate = normalize_plate(mes.registration_number)
    if not plate:
        return None
    for legacy_id, plate_number in db.query(Vehicle.id, Vehicle.plate_number).all():
        if normalize_plate(plate_number) == plate:
            return int(legacy_id)
    return None

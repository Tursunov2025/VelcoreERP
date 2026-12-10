export const GPS_TV_STATUS_COLORS = Object.freeze({
  moving: "#22c55e",
  stopped: "#eab308",
  speed_unknown: "#0ea5e9",
  stale: "#f97316",
  no_signal: "#94a3b8",
  unbound: "#64748b",
  offline: "#ef4444",
});

export const GPS_TV_STATUS_ORDER = Object.freeze([
  "moving",
  "stopped",
  "speed_unknown",
  "stale",
  "no_signal",
  "unbound",
]);

export function normalizeVehicleStatus(status) {
  const value = String(status || "").toLowerCase();
  if (value === "waiting") return "stopped";
  if (value === "offline") return "stale";
  if (GPS_TV_STATUS_COLORS[value]) return value;
  return "no_signal";
}

export function vehiclePlate(vehicle) {
  return (
    vehicle?.registration_number ||
    vehicle?.vehicle_internal_code ||
    (vehicle?.vehicle_id != null ? `#${vehicle.vehicle_id}` : "—")
  );
}

export function hasValidCoords(vehicle) {
  const rawLat = vehicle?.latest?.latitude;
  const rawLng = vehicle?.latest?.longitude;
  if (rawLat == null || rawLng == null || rawLat === "" || rawLng === "") {
    return false;
  }
  const lat = Number(rawLat);
  const lng = Number(rawLng);
  return Number.isFinite(lat) && Number.isFinite(lng);
}

export function computeFleetStats(fleet = []) {
  const stats = {
    total: fleet.length,
    moving: 0,
    stopped: 0,
    speed_unknown: 0,
    stale: 0,
    no_signal: 0,
    unbound: 0,
    withCoords: 0,
  };

  for (const vehicle of fleet) {
    const status = normalizeVehicleStatus(vehicle?.status);
    if (stats[status] != null) stats[status] += 1;
    if (hasValidCoords(vehicle)) stats.withCoords += 1;
  }

  return stats;
}

export function diffFleetEvents(previous = [], next = [], now = Date.now()) {
  const prevMap = new Map(
    (previous || []).map((item) => [String(item.vehicle_id), item])
  );
  const events = [];

  for (const vehicle of next || []) {
    const id = String(vehicle.vehicle_id);
    const prev = prevMap.get(id);
    const nextStatus = normalizeVehicleStatus(vehicle.status);
    const plate = vehiclePlate(vehicle);

    if (!prev) {
      events.push({
        id: `${id}:appear:${now}`,
        at: now,
        type: "appear",
        priority: 1,
        vehicleId: vehicle.vehicle_id,
        plate,
        status: nextStatus,
        messageKey: "appear",
      });
      continue;
    }

    const prevStatus = normalizeVehicleStatus(prev.status);
    if (prevStatus !== nextStatus) {
      events.push({
        id: `${id}:${prevStatus}->${nextStatus}:${now}`,
        at: now,
        type: "status",
        priority: nextStatus === "stale" || nextStatus === "no_signal" || nextStatus === "unbound" ? 3 : 2,
        vehicleId: vehicle.vehicle_id,
        plate,
        status: nextStatus,
        fromStatus: prevStatus,
        messageKey: nextStatus,
      });
    }
  }

  return events;
}

export function computeBackoffMs(failures, baseMs = 5000) {
  const n = Math.max(0, Number(failures) || 0);
  const base = clampBase(baseMs);
  const delay = base * Math.min(8, 2 ** Math.min(n, 4));
  return Math.min(60000, delay);
}

function clampBase(ms) {
  const value = Number(ms);
  if (!Number.isFinite(value) || value < 1000) return 5000;
  return value;
}

export function formatClock(date = new Date(), lang = "uz") {
  return date.toLocaleTimeString(lang === "ru" ? "ru-RU" : "uz-UZ", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatAgeLabel(seconds, lang = "uz") {
  if (seconds == null || Number.isNaN(Number(seconds))) {
    return lang === "ru" ? "н/д" : "noma’lum";
  }
  const value = Math.max(0, Math.floor(Number(seconds)));
  if (value < 60) return `${value}s`;
  if (value < 3600) return `${Math.floor(value / 60)}m`;
  return `${Math.floor(value / 3600)}h`;
}

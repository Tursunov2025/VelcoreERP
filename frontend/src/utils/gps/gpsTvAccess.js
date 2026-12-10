/** GPS fleet/history API access mirrors backend trip_tracking_router._view(). */
export const GPS_TRACKING_VIEW_PERMISSIONS = Object.freeze([
  "gps_trip_view",
  "mes_terminal_dispatch",
]);

export function hasAnyPermission(permissions, keys = [], { isAdmin = false } = {}) {
  if (isAdmin) return true;
  return (keys || []).some((key) => Boolean(permissions?.[key]));
}

export function canAccessGpsTracking(permissions, { isAdmin = false } = {}) {
  return hasAnyPermission(permissions, GPS_TRACKING_VIEW_PERMISSIONS, { isAdmin });
}

export function canSeeGpsTvMonitorNav(permissions, { isAdmin = false } = {}) {
  return canAccessGpsTracking(permissions, { isAdmin });
}

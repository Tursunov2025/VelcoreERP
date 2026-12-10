const STORAGE_KEY = "velcore.gps.tv.monitor.settings";

export const GPS_TV_DEFAULT_SETTINGS = Object.freeze({
  pollIntervalMs: 5000,
  voiceEnabled: true,
  voiceLang: "uz",
  preferSpeechSynthesis: true,
  autoFollow: true,
  showHistoryTrail: true,
  announceMoving: true,
  announceStopped: true,
  announceStale: true,
  announceOffline: true,
  announceReconnect: true,
});

export function clampPollInterval(ms) {
  const value = Number(ms);
  if (!Number.isFinite(value)) return GPS_TV_DEFAULT_SETTINGS.pollIntervalMs;
  return Math.min(60000, Math.max(3000, Math.round(value)));
}

export function normalizeGpsTvSettings(raw = {}) {
  const merged = { ...GPS_TV_DEFAULT_SETTINGS, ...(raw || {}) };
  merged.pollIntervalMs = clampPollInterval(merged.pollIntervalMs);
  merged.voiceLang = merged.voiceLang === "ru" ? "ru" : "uz";
  merged.voiceEnabled = Boolean(merged.voiceEnabled);
  merged.preferSpeechSynthesis = Boolean(merged.preferSpeechSynthesis);
  merged.autoFollow = Boolean(merged.autoFollow);
  merged.showHistoryTrail = Boolean(merged.showHistoryTrail);
  merged.announceMoving = Boolean(merged.announceMoving);
  merged.announceStopped = Boolean(merged.announceStopped);
  merged.announceStale = Boolean(merged.announceStale);
  merged.announceOffline = Boolean(merged.announceOffline);
  merged.announceReconnect = Boolean(merged.announceReconnect);
  return merged;
}

export function loadGpsTvSettings() {
  if (typeof localStorage === "undefined") {
    return normalizeGpsTvSettings();
  }
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return normalizeGpsTvSettings();
    return normalizeGpsTvSettings(JSON.parse(raw));
  } catch {
    return normalizeGpsTvSettings();
  }
}

export function saveGpsTvSettings(next) {
  const normalized = normalizeGpsTvSettings(next);
  if (typeof localStorage !== "undefined") {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(normalized));
    } catch {
      // Ignore quota / private-mode failures; in-memory settings still apply.
    }
  }
  return normalized;
}

export { STORAGE_KEY as GPS_TV_SETTINGS_KEY };

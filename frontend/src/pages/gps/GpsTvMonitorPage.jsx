import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Navigate } from "react-router-dom";
import { api } from "../../api/client";
import FleetMap from "../../components/gps/FleetMap";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import { useAuth } from "../../context/AuthContext";
import {
  loadGpsTvSettings,
  saveGpsTvSettings,
  clampPollInterval,
} from "../../utils/gps/gpsTvSettings";
import {
  GPS_TV_STATUS_COLORS,
  computeBackoffMs,
  computeFleetStats,
  diffFleetEvents,
  formatAgeLabel,
  formatClock,
  hasValidCoords,
  normalizeVehicleStatus,
  vehiclePlate,
} from "../../utils/gps/gpsTvStatus";
import { canAccessGpsTracking } from "../../utils/gps/gpsTvAccess";
import {
  GPS_TV_BUNDLED_AUDIO,
  GPS_TV_EXPECTED_AUDIO_KEYS,
  GPS_TV_UNLOCK_STATE,
  GPS_TV_VOICE_PRIORITY,
  createVoiceQueue,
  audioAssetPath,
  hasBundledAudioPack,
} from "../../utils/gps/gpsTvVoice";
import "./gpsTvMonitor.css";

const UI = {
  uz: {
    title: "VELCORE GPS TV",
    subtitle: "Smart TV monitoring",
    total: "Jami",
    moving: "Harakatda",
    stopped: "To‘xtagan",
    speedUnknown: "Tezlik noma’lum",
    stale: "Sust",
    noSignal: "Signal yo‘q",
    unbound: "Ulanmagan",
    events: "Hodisalar",
    unlockVoice: "Ovozni ochish",
    voiceUnlocking: "Ovoz sinovdan o‘tmoqda…",
    voiceReady: "Ovoz tasdiqlandi",
    voiceFailed: "Ovoz ishlamadi",
    voiceCapabilitySpeech: "Speech API bor",
    voiceCapabilityNoSpeech: "Speech API yo‘q",
    voiceCapabilityAudio: "Audio pack bor",
    voiceCapabilityNoAudio: "Audio pack yo‘q",
    voiceCapabilityNone: "Ovoz API yo‘q",
    voiceOn: "E’lonlar ON",
    voiceOff: "E’lonlar OFF",
    followOn: "Kuzatish ON",
    followOff: "Kuzatish OFF",
    fitAll: "Hammasi",
    fullscreen: "To‘liq ekran",
    settings: "Sozlamalar",
    refresh: "Yangilash",
    online: "Online",
    offline: "Offline",
    staleData: "Ma’lumot eskirgan",
    apiError: "API xato",
    noVehicles: "Transport yo‘q",
    noCoords: "Koordinata yo‘q",
    noAccess: "GPS kuzatuv ruxsati yo‘q",
    poll: "So‘rov oralig‘i (ms)",
    lang: "Ovoz tili",
    trail: "Tarix izi",
    announce: "E’lonlar",
    close: "Yopish",
    help: "Pult: ↑↓ tanlash, Enter tanlash/ovoz, Esc sozlama/tozalash, F hammasi, A kuzatish, S sozlama. To‘liq ekran — foydalanuvchi gesti kerak.",
    audioPackReady:
      "HTML5 Audio pack mavjud (espeak-ng GPL). Real TV ijrosi hali tasdiqlanmagan.",
    audioMissing:
      "HTML5 Audio kliplar yo‘q — faqat speechSynthesis uriniladi.",
    untestedAudio:
      "Smart TV ovozi real qurilmada tekshirilmagan; silent unlock va ‘ovoz ishlayapti’ da’vo qilinmaydi.",
    status: {
      moving: "Harakatda",
      stopped: "To‘xtagan",
      speed_unknown: "Tezlik noma’lum",
      stale: "Aloqa sust",
      no_signal: "Signal yo‘q",
      unbound: "Qurilma ulanmagan",
    },
  },
  ru: {
    title: "VELCORE GPS TV",
    subtitle: "Мониторинг Smart TV",
    total: "Всего",
    moving: "В движении",
    stopped: "Стоит",
    speedUnknown: "Скорость неизвестна",
    stale: "Устарел",
    noSignal: "Нет сигнала",
    unbound: "Не привязан",
    events: "События",
    unlockVoice: "Включить голос",
    voiceUnlocking: "Проверка голоса…",
    voiceReady: "Голос подтверждён",
    voiceFailed: "Голос не сработал",
    voiceCapabilitySpeech: "Speech API есть",
    voiceCapabilityNoSpeech: "Speech API нет",
    voiceCapabilityAudio: "Audio pack есть",
    voiceCapabilityNoAudio: "Audio pack нет",
    voiceCapabilityNone: "Нет голосового API",
    voiceOn: "Оповещения ON",
    voiceOff: "Оповещения OFF",
    followOn: "Слежение ON",
    followOff: "Слежение OFF",
    fitAll: "Все",
    fullscreen: "Полный экран",
    settings: "Настройки",
    refresh: "Обновить",
    online: "Online",
    offline: "Offline",
    staleData: "Данные устарели",
    apiError: "Ошибка API",
    noVehicles: "Нет транспорта",
    noCoords: "Нет координат",
    noAccess: "Нет права GPS-мониторинга",
    poll: "Интервал опроса (ms)",
    lang: "Язык голоса",
    trail: "След истории",
    announce: "Оповещения",
    close: "Закрыть",
    help: "Пульт: ↑↓ выбор, Enter выбор/голос, Esc настройки/сброс, F все, A слежение, S настройки. Полный экран — нужен жест пользователя.",
    audioPackReady:
      "Есть HTML5 Audio pack (espeak-ng GPL). Воспроизведение на TV не подтверждено.",
    audioMissing:
      "Клипы HTML5 Audio отсутствуют — только speechSynthesis.",
    untestedAudio:
      "Голос на Smart TV не проверен; silent unlock и «голос работает» не заявляются.",
    status: {
      moving: "В движении",
      stopped: "Стоит",
      speed_unknown: "Скорость неизвестна",
      stale: "Связь устарела",
      no_signal: "Нет сигнала",
      unbound: "Устройство не привязано",
    },
  },
};

function resolveVehicleId(value) {
  if (value == null) return null;
  if (typeof value === "object") return value.vehicle_id ?? null;
  return value;
}

function eventLabel(event, lang) {
  const t = UI[lang] || UI.uz;
  if (event.type === "network_offline") return t.offline;
  if (event.type === "network_online") return t.online;
  if (event.type === "api_error") return `${t.apiError}: ${event.detail || ""}`;
  const statusText = t.status[event.status] || event.status || "";
  return `${event.plate || ""} — ${statusText}`.trim();
}

export default function GpsTvMonitorPage() {
  const { permissions, isAdmin, loading: authLoading, isLoggedIn } = useAuth();
  const allowed = canAccessGpsTracking(permissions, { isAdmin });

  const [settings, setSettings] = useState(() => loadGpsTvSettings());
  const [fleet, setFleet] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [focusIndex, setFocusIndex] = useState(0);
  const [route, setRoute] = useState([]);
  const [events, setEvents] = useState([]);
  const [fitAllToken, setFitAllToken] = useState(0);
  const [followPaused, setFollowPaused] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState(() => ({
    unlock: GPS_TV_UNLOCK_STATE.locked,
    playbackConfirmed: false,
    speechAvailable: false,
    audioAvailable: false,
    capability: "none",
    method: null,
    lastError: null,
  }));
  const [online, setOnline] = useState(
    typeof navigator === "undefined" ? true : navigator.onLine
  );
  const [error, setError] = useState("");
  const [lastOkAt, setLastOkAt] = useState(null);
  const [clock, setClock] = useState(() => formatClock(new Date(), "uz"));
  const [loading, setLoading] = useState(true);

  const rootRef = useRef(null);
  const fleetRef = useRef([]);
  const selectedIdRef = useRef(null);
  const settingsRef = useRef(settings);
  const inFlightRef = useRef(false);
  const abortRef = useRef(null);
  const pollTimerRef = useRef(null);
  const failuresRef = useRef(0);
  const voiceRef = useRef(null);
  const historyAbortRef = useRef(null);

  const lang = settings.voiceLang === "ru" ? "ru" : "uz";
  const t = UI[lang];
  const voiceReady =
    voiceStatus.unlock === GPS_TV_UNLOCK_STATE.ready &&
    voiceStatus.playbackConfirmed;

  useEffect(() => {
    settingsRef.current = settings;
  }, [settings]);

  useEffect(() => {
    selectedIdRef.current = selectedId;
  }, [selectedId]);

  useEffect(() => {
    fleetRef.current = fleet;
  }, [fleet]);

  useEffect(() => {
    if (!allowed) return undefined;
    voiceRef.current = createVoiceQueue({
      getSettings: () => settingsRef.current,
      onStatusChange: setVoiceStatus,
      bundledAudio: hasBundledAudioPack(),
    });
    setVoiceStatus(voiceRef.current.getStatus());
    return () => {
      voiceRef.current?.dispose();
      voiceRef.current = null;
    };
  }, [allowed]);

  useEffect(() => {
    const tick = () => setClock(formatClock(new Date(), lang));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [lang]);

  const stats = useMemo(() => computeFleetStats(fleet), [fleet]);

  const sortedFleet = useMemo(() => {
    return [...fleet].sort((a, b) =>
      String(vehiclePlate(a)).localeCompare(String(vehiclePlate(b)), "ru")
    );
  }, [fleet]);

  const autoFollow =
    settings.autoFollow && !followPaused && selectedId != null;

  const dataIsStale = useMemo(() => {
    if (!lastOkAt) return false;
    return Date.now() - lastOkAt > Math.max(settings.pollIntervalMs * 2.5, 15000);
  }, [lastOkAt, settings.pollIntervalMs, clock]);

  const pushEvent = useCallback((event) => {
    setEvents((prev) => [event, ...prev].slice(0, 40));
  }, []);

  const announceStatus = useCallback((event) => {
    const voice = voiceRef.current;
    if (!voice) return;
    const key = event.messageKey || event.status;
    if (!key) return;
    voice.enqueue({
      key,
      plate: event.plate,
      priority:
        key === "stale" || key === "no_signal" || key === "unbound"
          ? GPS_TV_VOICE_PRIORITY.high
          : GPS_TV_VOICE_PRIORITY.normal,
      dedupeKey: `${key}:${event.vehicleId || event.plate || ""}`,
    });
  }, []);

  const loadHistory = useCallback(async (vehicleId) => {
    if (!vehicleId || !settingsRef.current.showHistoryTrail) {
      setRoute([]);
      return;
    }
    if (historyAbortRef.current) historyAbortRef.current.abort();
    const controller = new AbortController();
    historyAbortRef.current = controller;
    try {
      const now = new Date();
      const from = new Date(now.getTime() - 8 * 60 * 60 * 1000);
      const result = await api.gpsTrackingHistory(
        vehicleId,
        from.toISOString(),
        now.toISOString(),
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      if (selectedIdRef.current !== vehicleId) return;
      setRoute(result?.route || result?.route_points || []);
    } catch (err) {
      if (controller.signal.aborted || err?.name === "AbortError") return;
      if (selectedIdRef.current === vehicleId) setRoute([]);
    }
  }, []);

  const loadFleet = useCallback(async ({ manual = false } = {}) => {
    if (inFlightRef.current && !manual) return;
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    inFlightRef.current = true;

    try {
      const result = await api.gpsTrackingFleet(null, { signal: controller.signal });
      if (controller.signal.aborted) return;

      const items = Array.isArray(result) ? result : result?.items || [];
      const previous = fleetRef.current;
      const changed = diffFleetEvents(previous, items);

      setFleet(items);
      setError("");
      setLastOkAt(Date.now());
      failuresRef.current = 0;
      setLoading(false);

      if (changed.length) {
        setEvents((prev) => [...changed, ...prev].slice(0, 40));
        changed.forEach((event) => announceStatus(event));
      }

      if (selectedIdRef.current == null && items.length > 0) {
        const first = items[0].vehicle_id;
        selectedIdRef.current = first;
        setSelectedId(first);
      }
    } catch (err) {
      if (controller.signal.aborted || err?.name === "AbortError") return;
      failuresRef.current += 1;
      const message = err?.message || "GPS API error";
      setError(message);
      setLoading(false);
      pushEvent({
        id: `api:${Date.now()}`,
        at: Date.now(),
        type: "api_error",
        detail: message,
        priority: 4,
      });
      voiceRef.current?.enqueue({
        key: "api_error",
        priority: GPS_TV_VOICE_PRIORITY.critical,
        dedupeKey: `api_error:${Math.floor(Date.now() / 20000)}`,
      });
    } finally {
      inFlightRef.current = false;
    }
  }, [announceStatus, pushEvent]);

  useEffect(() => {
    let cancelled = false;

    const schedule = () => {
      if (cancelled) return;
      const delay = computeBackoffMs(
        failuresRef.current,
        settingsRef.current.pollIntervalMs
      );
      pollTimerRef.current = setTimeout(run, delay);
    };

    const run = async () => {
      await loadFleet();
      schedule();
    };

    run();

    return () => {
      cancelled = true;
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
      if (abortRef.current) abortRef.current.abort();
      if (historyAbortRef.current) historyAbortRef.current.abort();
    };
  }, [loadFleet, settings.pollIntervalMs]);

  useEffect(() => {
    if (!selectedId) {
      setRoute([]);
      return;
    }
    loadHistory(selectedId);
  }, [selectedId, settings.showHistoryTrail, loadHistory]);

  useEffect(() => {
    const onOnline = () => {
      setOnline(true);
      pushEvent({
        id: `net-on:${Date.now()}`,
        at: Date.now(),
        type: "network_online",
        priority: 4,
      });
      voiceRef.current?.enqueue({
        key: "online",
        priority: GPS_TV_VOICE_PRIORITY.critical,
        dedupeKey: `online:${Math.floor(Date.now() / 15000)}`,
      });
      loadFleet({ manual: true });
    };
    const onOffline = () => {
      setOnline(false);
      pushEvent({
        id: `net-off:${Date.now()}`,
        at: Date.now(),
        type: "network_offline",
        priority: 4,
      });
      voiceRef.current?.enqueue({
        key: "offline",
        priority: GPS_TV_VOICE_PRIORITY.critical,
        dedupeKey: `offline:${Math.floor(Date.now() / 15000)}`,
      });
    };
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [loadFleet, pushEvent]);

  useEffect(() => {
    if (!sortedFleet.length) {
      setFocusIndex(0);
      return;
    }
    setFocusIndex((idx) => Math.min(idx, sortedFleet.length - 1));
  }, [sortedFleet.length]);

  const selectVehicle = useCallback(
    (value, { manual = false } = {}) => {
      const id = resolveVehicleId(value);
      if (id == null) return;
      selectedIdRef.current = id;
      setSelectedId(id);
      setRoute([]);
      if (manual) setFollowPaused(true);
      const idx = sortedFleet.findIndex(
        (item) => Number(item.vehicle_id) === Number(id)
      );
      if (idx >= 0) setFocusIndex(idx);
    },
    [sortedFleet]
  );

  const unlockVoice = useCallback(async () => {
    if (!voiceRef.current) return;
    const next = await voiceRef.current.unlock();
    setVoiceStatus(next || voiceRef.current.getStatus());
  }, []);

  const updateSettings = useCallback((patch) => {
    setSettings((prev) => saveGpsTvSettings({ ...prev, ...patch }));
  }, []);

  const requestFullscreen = useCallback(() => {
    const node = rootRef.current || document.documentElement;
    if (!document.fullscreenElement) {
      node.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  }, []);

  const fitAll = useCallback(() => {
    setFollowPaused(true);
    setFitAllToken((n) => n + 1);
  }, []);

  const toggleFollow = useCallback(() => {
    if (!settingsRef.current.autoFollow) {
      updateSettings({ autoFollow: true });
      setFollowPaused(false);
      return;
    }
    setFollowPaused((paused) => !paused);
  }, [updateSettings]);

  useEffect(() => {
    const onKeyDown = (event) => {
      const tag = String(event.target?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "select" || tag === "textarea") return;

      if (event.key === "ArrowDown") {
        event.preventDefault();
        setFocusIndex((idx) =>
          Math.min((sortedFleet.length || 1) - 1, idx + 1)
        );
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setFocusIndex((idx) => Math.max(0, idx - 1));
      } else if (event.key === "Enter") {
        event.preventDefault();
        if (!voiceReady) {
          unlockVoice();
          return;
        }
        const vehicle = sortedFleet[focusIndex];
        if (vehicle) selectVehicle(vehicle.vehicle_id, { manual: true });
      } else if (event.key === "Escape") {
        event.preventDefault();
        if (settingsOpen) {
          setSettingsOpen(false);
          return;
        }
        setSelectedId(null);
        selectedIdRef.current = null;
        setRoute([]);
        setFollowPaused(false);
      } else if (event.key === "f" || event.key === "F") {
        event.preventDefault();
        fitAll();
      } else if (event.key === "a" || event.key === "A") {
        event.preventDefault();
        toggleFollow();
      } else if (event.key === "s" || event.key === "S") {
        event.preventDefault();
        setSettingsOpen((open) => !open);
      } else if (event.key === "v" || event.key === "V") {
        event.preventDefault();
        unlockVoice();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    sortedFleet,
    focusIndex,
    voiceReady,
    unlockVoice,
    selectVehicle,
    settingsOpen,
    fitAll,
    toggleFollow,
  ]);

  useEffect(() => {
    rootRef.current?.focus?.();
  }, []);

  const voiceButtonLabel = useMemo(() => {
    if (voiceStatus.unlock === GPS_TV_UNLOCK_STATE.unlocking) {
      return t.voiceUnlocking;
    }
    if (voiceReady) return t.voiceReady;
    if (voiceStatus.unlock === GPS_TV_UNLOCK_STATE.failed) {
      return t.voiceFailed;
    }
    return t.unlockVoice;
  }, [voiceStatus.unlock, voiceReady, t]);

  const markerLabels = useMemo(
    () => ({
      driver: lang === "ru" ? "Водитель" : "Haydovchi",
      speed: lang === "ru" ? "Скорость" : "Tezlik",
      moving: t.status.moving,
      stopped: t.status.stopped,
      speedUnknown: t.status.speed_unknown,
      stale: t.status.stale,
      noSignal: t.status.no_signal,
      unbound: t.status.unbound,
    }),
    [lang, t]
  );

  const audioPackNote = useMemo(() => {
    if (hasBundledAudioPack()) {
      return `${t.audioPackReady} (${GPS_TV_BUNDLED_AUDIO.source}, ${GPS_TV_BUNDLED_AUDIO.license})`;
    }
    const sample = audioAssetPath(lang, GPS_TV_EXPECTED_AUDIO_KEYS[0]);
    return `${t.audioMissing} (${sample} …)`;
  }, [lang, t]);

  if (authLoading) {
    return (
      <div className="grid h-screen place-items-center bg-[#070b14] text-white">
        <LoadingSpinner />
      </div>
    );
  }

  if (!isLoggedIn) return <Navigate to="/login" replace />;

  if (!allowed) {
    return (
      <div className="grid h-screen place-items-center bg-[#070b14] px-6 text-center text-white">
        <div>
          <h1 className="text-2xl font-black">{t.noAccess}</h1>
          <p className="mt-3 text-sm text-slate-400">
            gps_trip_view / mes_terminal_dispatch
          </p>
        </div>
      </div>
    );
  }

  return (
    <div
      ref={rootRef}
      className="gps-tv-monitor"
      tabIndex={-1}
      role="application"
      aria-label={t.title}
    >
      <header className="gps-tv-top">
        <div className="gps-tv-brand">
          <h1>{t.title}</h1>
          <span>
            {t.subtitle} · {clock}
          </span>
        </div>
        <div className="gps-tv-status-pills">
          <span className="gps-tv-pill">
            <i
              className="dot"
              style={{ background: online ? GPS_TV_STATUS_COLORS.moving : GPS_TV_STATUS_COLORS.offline }}
            />
            {online ? t.online : t.offline}
          </span>
          <span className="gps-tv-pill">
            {loading ? "…" : `${stats.total} ${t.total.toLowerCase()}`}
          </span>
          <span className="gps-tv-pill">
            <i className="dot" style={{ background: GPS_TV_STATUS_COLORS.moving }} />
            {stats.moving} {t.moving}
          </span>
          <span className="gps-tv-pill">
            <i className="dot" style={{ background: GPS_TV_STATUS_COLORS.stopped }} />
            {stats.stopped} {t.stopped}
          </span>
          <span className="gps-tv-pill">
            <i className="dot" style={{ background: GPS_TV_STATUS_COLORS.stale }} />
            {stats.stale + stats.no_signal + stats.unbound} {t.stale}
          </span>
        </div>
      </header>

      <div className="gps-tv-body">
        <section className="gps-tv-map-wrap">
          <div className="gps-tv-banner">
            {!online ? (
              <div className="gps-tv-banner-item error">{t.offline}</div>
            ) : null}
            {error ? (
              <div className="gps-tv-banner-item error">
                {t.apiError}: {error}
              </div>
            ) : null}
            {dataIsStale ? (
              <div className="gps-tv-banner-item warn">{t.staleData}</div>
            ) : null}
            {voiceStatus.unlock === GPS_TV_UNLOCK_STATE.locked ? (
              <div className="gps-tv-banner-item warn">{t.unlockVoice}</div>
            ) : null}
            {voiceStatus.unlock === GPS_TV_UNLOCK_STATE.unlocking ? (
              <div className="gps-tv-banner-item warn">{t.voiceUnlocking}</div>
            ) : null}
            {voiceStatus.unlock === GPS_TV_UNLOCK_STATE.failed ? (
              <div className="gps-tv-banner-item error">
                {t.voiceFailed}
                {voiceStatus.lastError ? `: ${voiceStatus.lastError}` : ""}
              </div>
            ) : null}
            <div className="gps-tv-banner-item ok">
              {voiceStatus.speechAvailable
                ? t.voiceCapabilitySpeech
                : t.voiceCapabilityNoSpeech}
              {" · "}
              {voiceStatus.audioAvailable
                ? t.voiceCapabilityAudio
                : t.voiceCapabilityNoAudio}
            </div>
          </div>

          <FleetMap
            markers={fleet}
            route={settings.showHistoryTrail ? route : []}
            selectedVehicleId={selectedId}
            onSelect={(item) => selectVehicle(item, { manual: true })}
            labels={markerLabels}
            height="100%"
            minHeight="0"
            dark
            followSelected={autoFollow}
            fitAllToken={fitAllToken}
            openPopupOnSelect={false}
            onMapInteract={() => setFollowPaused(true)}
            className="gps-tv-map"
            style={{ height: "100%", minHeight: 0, borderRadius: 0 }}
          />
        </section>

        <aside className="gps-tv-side">
          <div className="gps-tv-stats">
            <div className="gps-tv-stat">
              <div className="label">{t.total}</div>
              <div className="value">{stats.total}</div>
            </div>
            <div className="gps-tv-stat">
              <div className="label">{t.moving}</div>
              <div className="value" style={{ color: GPS_TV_STATUS_COLORS.moving }}>
                {stats.moving}
              </div>
            </div>
            <div className="gps-tv-stat">
              <div className="label">{t.stopped}</div>
              <div className="value" style={{ color: GPS_TV_STATUS_COLORS.stopped }}>
                {stats.stopped}
              </div>
            </div>
            <div className="gps-tv-stat">
              <div className="label">{t.speedUnknown}</div>
              <div className="value" style={{ color: GPS_TV_STATUS_COLORS.speed_unknown }}>
                {stats.speed_unknown}
              </div>
            </div>
            <div className="gps-tv-stat">
              <div className="label">{t.noSignal}</div>
              <div className="value" style={{ color: GPS_TV_STATUS_COLORS.no_signal }}>
                {stats.no_signal + stats.unbound}
              </div>
            </div>
          </div>

          <div className="gps-tv-list">
            {sortedFleet.length ? (
              sortedFleet.map((vehicle, index) => {
                const status = normalizeVehicleStatus(vehicle.status);
                const selected =
                  Number(selectedId) === Number(vehicle.vehicle_id);
                const focused = index === focusIndex;
                const color = GPS_TV_STATUS_COLORS[status] || GPS_TV_STATUS_COLORS.no_signal;
                return (
                  <button
                    key={vehicle.vehicle_id}
                    type="button"
                    className={`gps-tv-row${selected ? " is-selected" : ""}${
                      focused ? " is-focused" : ""
                    }`}
                    onClick={() => selectVehicle(vehicle.vehicle_id, { manual: true })}
                    onFocus={() => setFocusIndex(index)}
                  >
                    <div className="plate" style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                      <span>{vehiclePlate(vehicle)}</span>
                      <i className="dot" style={{ background: color, width: 10, height: 10, borderRadius: 99, display: "inline-block", marginTop: 4 }} />
                    </div>
                    <div className="meta">
                      <span>{t.status[status] || status}</span>
                      <span>
                        {hasValidCoords(vehicle)
                          ? `${Number(vehicle.latest?.speed_kmh || 0).toFixed(0)} km/h · ${formatAgeLabel(
                              vehicle.age_seconds ?? vehicle.signal_age_seconds,
                              lang
                            )}`
                          : t.noCoords}
                      </span>
                    </div>
                  </button>
                );
              })
            ) : (
              <div className="gps-tv-empty">{t.noVehicles}</div>
            )}
          </div>
        </aside>
      </div>

      <footer className="gps-tv-bottom">
        <div className="gps-tv-events">
          <h2>{t.events}</h2>
          <div className="gps-tv-event-strip">
            {events.length ? (
              events.slice(0, 12).map((event) => (
                <div key={event.id} className="gps-tv-event">
                  {formatClock(new Date(event.at || Date.now()), lang)} ·{" "}
                  {eventLabel(event, lang)}
                </div>
              ))
            ) : (
              <div className="gps-tv-event">—</div>
            )}
          </div>
        </div>

        <div className="gps-tv-controls">
          <button
            type="button"
            className={`gps-tv-btn${
              voiceReady
                ? " is-active"
                : voiceStatus.unlock === GPS_TV_UNLOCK_STATE.failed
                  ? " is-danger"
                  : " is-warn"
            }`}
            onClick={unlockVoice}
          >
            {voiceButtonLabel}
          </button>
          <button
            type="button"
            className={`gps-tv-btn${settings.voiceEnabled ? " is-active" : ""}`}
            onClick={() => updateSettings({ voiceEnabled: !settings.voiceEnabled })}
          >
            {settings.voiceEnabled ? t.voiceOn : t.voiceOff}
          </button>
          <button
            type="button"
            className={`gps-tv-btn${autoFollow ? " is-active" : ""}`}
            onClick={toggleFollow}
          >
            {autoFollow ? t.followOn : t.followOff}
          </button>
          <button type="button" className="gps-tv-btn" onClick={fitAll}>
            {t.fitAll}
          </button>
          <button type="button" className="gps-tv-btn" onClick={requestFullscreen}>
            {t.fullscreen}
          </button>
          <button
            type="button"
            className={`gps-tv-btn${settingsOpen ? " is-active" : ""}`}
            onClick={() => setSettingsOpen((open) => !open)}
          >
            {t.settings}
          </button>
          <button
            type="button"
            className="gps-tv-btn"
            onClick={() => loadFleet({ manual: true })}
          >
            {t.refresh}
          </button>
        </div>
      </footer>

      {settingsOpen ? (
        <div className="gps-tv-settings" role="dialog" aria-label={t.settings}>
          <h3>{t.settings}</h3>
          <div className="row">
            <span>{t.poll}</span>
            <input
              type="number"
              min={3000}
              max={60000}
              step={1000}
              value={settings.pollIntervalMs}
              onChange={(e) =>
                updateSettings({
                  pollIntervalMs: clampPollInterval(e.target.value),
                })
              }
            />
          </div>
          <div className="row">
            <span>{t.lang}</span>
            <select
              value={settings.voiceLang}
              onChange={(e) => updateSettings({ voiceLang: e.target.value })}
            >
              <option value="uz">UZ</option>
              <option value="ru">RU</option>
            </select>
          </div>
          <div className="row">
            <span>{t.trail}</span>
            <input
              type="checkbox"
              checked={settings.showHistoryTrail}
              onChange={(e) =>
                updateSettings({ showHistoryTrail: e.target.checked })
              }
            />
          </div>
          <div className="row">
            <span>{t.announce}: {t.moving}</span>
            <input
              type="checkbox"
              checked={settings.announceMoving}
              onChange={(e) =>
                updateSettings({ announceMoving: e.target.checked })
              }
            />
          </div>
          <div className="row">
            <span>{t.announce}: {t.stopped}</span>
            <input
              type="checkbox"
              checked={settings.announceStopped}
              onChange={(e) =>
                updateSettings({ announceStopped: e.target.checked })
              }
            />
          </div>
          <div className="row">
            <span>{t.announce}: {t.stale}/{t.noSignal}</span>
            <input
              type="checkbox"
              checked={settings.announceStale && settings.announceOffline}
              onChange={(e) =>
                updateSettings({
                  announceStale: e.target.checked,
                  announceOffline: e.target.checked,
                })
              }
            />
          </div>
          <p className="gps-tv-help">{t.help}</p>
          <p className="gps-tv-help">{audioPackNote}</p>
          <p className="gps-tv-help">{t.untestedAudio}</p>
          {voiceStatus.selectedVoiceLang ? (
            <p className="gps-tv-help">
              Voice: {voiceStatus.selectedVoiceLang}
              {voiceStatus.method ? ` · ${voiceStatus.method}` : ""}
            </p>
          ) : null}
          <button
            type="button"
            className="gps-tv-btn"
            onClick={() => setSettingsOpen(false)}
          >
            {t.close}
          </button>
        </div>
      ) : null}
    </div>
  );
}

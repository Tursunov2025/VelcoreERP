/**
 * Smart TV GPS voice helper.
 *
 * Preferred path: window.speechSynthesis (no asset pack required).
 * Fallback: HTML5 Audio from /audio/gps-tv/{lang}/{key}.mp3 when present.
 *
 * Smart TV browsers often block audio until a user gesture unlocks it.
 * Never claim silent/background unlock works without real-device testing.
 */

export const GPS_TV_AUDIO_BASE = "/audio/gps-tv";

export const GPS_TV_VOICE_PRIORITY = Object.freeze({
  critical: 100,
  high: 70,
  normal: 40,
  low: 10,
});

const ANNOUNCEMENT_TEXT = {
  uz: {
    moving: (plate) => `${plate} harakatga tushdi`,
    stopped: (plate) => `${plate} to‘xtadi`,
    stale: (plate) => `${plate} aloqasi sustlashdi`,
    no_signal: (plate) => `${plate} signali yo‘q`,
    unbound: (plate) => `${plate} qurilma ulanmagan`,
    offline: () => "Tarmoq uzildi",
    online: () => "Tarmoq tiklandi",
    api_error: () => "GPS server xatosi",
    unlocked: () => "Ovoz yoqildi",
  },
  ru: {
    moving: (plate) => `${plate} начал движение`,
    stopped: (plate) => `${plate} остановился`,
    stale: (plate) => `${plate}: связь устарела`,
    no_signal: (plate) => `${plate}: нет сигнала`,
    unbound: (plate) => `${plate}: устройство не привязано`,
    offline: () => "Сеть отключена",
    online: () => "Сеть восстановлена",
    api_error: () => "Ошибка GPS сервера",
    unlocked: () => "Голос включён",
  },
};

export function announcementText(lang, key, plate = "") {
  const pack = ANNOUNCEMENT_TEXT[lang] || ANNOUNCEMENT_TEXT.uz;
  const builder = pack[key];
  if (!builder) return "";
  return builder(plate || "");
}

export function audioAssetPath(lang, key) {
  const safeLang = lang === "ru" ? "ru" : "uz";
  return `${GPS_TV_AUDIO_BASE}/${safeLang}/${key}.mp3`;
}

/** Documented clip keys — files are optional and currently absent. */
export const GPS_TV_EXPECTED_AUDIO_KEYS = Object.freeze([
  "moving",
  "stopped",
  "stale",
  "no_signal",
  "unbound",
  "offline",
  "online",
  "api_error",
  "unlocked",
]);

export function createVoiceQueue({
  getSettings,
  speechSynthesis: speech = typeof window !== "undefined" ? window.speechSynthesis : null,
  AudioCtor = typeof window !== "undefined" ? window.Audio : null,
  now = () => Date.now(),
  dedupeWindowMs = 12000,
} = {}) {
  const queue = [];
  const recent = new Map();
  let unlocked = false;
  let speaking = false;
  let currentUtterance = null;
  let currentAudio = null;
  const missingAssets = new Set();

  function settings() {
    return typeof getSettings === "function" ? getSettings() : getSettings || {};
  }

  function clearRecent(key) {
    const stamp = recent.get(key);
    if (stamp != null && now() - stamp > dedupeWindowMs) {
      recent.delete(key);
    }
  }

  function shouldAnnounce(item) {
    const cfg = settings();
    if (!cfg.voiceEnabled) return false;
    if (item.key === "moving" && !cfg.announceMoving) return false;
    if (item.key === "stopped" && !cfg.announceStopped) return false;
    if (item.key === "stale" && !cfg.announceStale) return false;
    if (
      (item.key === "no_signal" || item.key === "unbound" || item.key === "offline") &&
      !cfg.announceOffline
    ) {
      return false;
    }
    if (item.key === "online" && !cfg.announceReconnect) return false;
    return true;
  }

  function enqueue(raw) {
    if (!raw || !raw.key) return false;
    const cfg = settings();
    const item = {
      id: raw.id || `${raw.key}:${raw.plate || ""}:${now()}`,
      key: raw.key,
      plate: raw.plate || "",
      priority: Number(raw.priority) || GPS_TV_VOICE_PRIORITY.normal,
      lang: raw.lang || cfg.voiceLang || "uz",
      dedupeKey: raw.dedupeKey || `${raw.key}:${raw.plate || ""}`,
    };

    if (!shouldAnnounce(item) && item.key !== "unlocked") return false;

    clearRecent(item.dedupeKey);
    if (recent.has(item.dedupeKey)) return false;
    recent.set(item.dedupeKey, now());

    queue.push(item);
    queue.sort((a, b) => b.priority - a.priority || a.id.localeCompare(b.id));
    pump();
    return true;
  }

  function unlock() {
    unlocked = true;
    // Touch speechSynthesis / Audio inside the gesture when possible.
    try {
      if (speech?.resume) speech.resume();
    } catch {
      // ignore
    }
    if (AudioCtor) {
      try {
        const probe = new AudioCtor();
        probe.src =
          "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAESsAACJWAAACABAAZGF0YQAAAAA=";
        const play = probe.play?.();
        if (play?.catch) play.catch(() => {});
      } catch {
        // ignore
      }
    }
    enqueue({
      key: "unlocked",
      priority: GPS_TV_VOICE_PRIORITY.low,
      dedupeKey: `unlocked:${Math.floor(now() / 5000)}`,
    });
    return unlocked;
  }

  function isUnlocked() {
    return unlocked;
  }

  function stopCurrent() {
    try {
      if (speech?.cancel) speech.cancel();
    } catch {
      // ignore
    }
    if (currentAudio) {
      try {
        currentAudio.pause();
        currentAudio.src = "";
      } catch {
        // ignore
      }
    }
    currentUtterance = null;
    currentAudio = null;
    speaking = false;
  }

  function finishAndContinue() {
    speaking = false;
    currentUtterance = null;
    currentAudio = null;
    pump();
  }

  function speakWithSynthesis(item) {
    if (!speech || typeof speech.speak !== "function") {
      return false;
    }
    const text = announcementText(item.lang, item.key, item.plate);
    if (!text) return false;
    const UtteranceCtor =
      (typeof window !== "undefined" && window.SpeechSynthesisUtterance) ||
      class SimpleUtterance {
        constructor(value) {
          this.text = value;
        }
      };
    const utterance = new UtteranceCtor(text);
    utterance.lang = item.lang === "ru" ? "ru-RU" : "uz-UZ";
    utterance.rate = 1;
    utterance.onend = finishAndContinue;
    utterance.onerror = finishAndContinue;
    currentUtterance = utterance;
    speaking = true;
    speech.speak(utterance);
    return true;
  }

  function speakWithAudio(item) {
    if (!AudioCtor) return false;
    const src = audioAssetPath(item.lang, item.key);
    const audio = new AudioCtor(src);
    currentAudio = audio;
    speaking = true;
    audio.onended = finishAndContinue;
    audio.onerror = () => {
      missingAssets.add(src);
      // Fall back to synthesis if the clip is missing.
      speaking = false;
      currentAudio = null;
      if (!speakWithSynthesis(item)) finishAndContinue();
    };
    const playResult = audio.play();
    if (playResult?.catch) {
      playResult.catch(() => {
        missingAssets.add(src);
        speaking = false;
        currentAudio = null;
        if (!speakWithSynthesis(item)) finishAndContinue();
      });
    }
    return true;
  }

  function pump() {
    if (speaking) return;
    if (!unlocked) return;
    const cfg = settings();
    if (!cfg.voiceEnabled && queue[0]?.key !== "unlocked") {
      queue.length = 0;
      return;
    }
    const item = queue.shift();
    if (!item) return;

    const preferSynth = cfg.preferSpeechSynthesis !== false;
    let started = false;
    if (preferSynth) {
      started = speakWithSynthesis(item);
      if (!started) started = speakWithAudio(item);
    } else {
      started = speakWithAudio(item);
      if (!started) started = speakWithSynthesis(item);
    }
    if (!started) finishAndContinue();
  }

  function dispose() {
    queue.length = 0;
    stopCurrent();
  }

  function getMissingAssets() {
    return [...missingAssets];
  }

  return {
    enqueue,
    unlock,
    isUnlocked,
    dispose,
    stopCurrent,
    getMissingAssets,
    getQueueSnapshot: () => queue.map((item) => ({ ...item })),
  };
}

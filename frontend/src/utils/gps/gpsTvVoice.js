/**
 * Smart TV GPS voice helper.
 *
 * Preferred path: window.speechSynthesis after a verified unlock gesture.
 * Fallback: HTML5 Audio clips under /audio/gps-tv/{lang}/{key}.mp3 when present.
 *
 * Status model:
 * - capability: what the browser can do (speech / audio / none)
 * - unlock: locked | unlocking | ready | failed
 * - playback: idle | playing | error
 *
 * Never mark unlock "ready" until onstart / audio play actually begins.
 * Real Smart TV autoplay is not claimed without device testing.
 */

export const GPS_TV_AUDIO_BASE = "/audio/gps-tv";

export const GPS_TV_VOICE_PRIORITY = Object.freeze({
  critical: 100,
  high: 70,
  normal: 40,
  low: 10,
});

export const GPS_TV_VOICE_CAPABILITY = Object.freeze({
  none: "none",
  speech: "speech",
  audio: "audio",
  both: "both",
});

export const GPS_TV_UNLOCK_STATE = Object.freeze({
  locked: "locked",
  unlocking: "unlocking",
  ready: "ready",
  failed: "failed",
});

const ANNOUNCEMENT_TEXT = {
  uz: {
    moving: (plate) => `${plate} harakatga tushdi`,
    stopped: (plate) => `${plate} to‘xtadi`,
    speed_unknown: (plate) => `${plate} tezligi noma’lum`,
    stale: (plate) => `${plate} aloqasi sustlashdi`,
    no_signal: (plate) => `${plate} signali yo‘q`,
    unbound: (plate) => `${plate} qurilma ulanmagan`,
    offline: () => "Tarmoq uzildi",
    online: () => "Tarmoq tiklandi",
    api_error: () => "GPS server xatosi",
    unlocked: () => "Ovoz sinovi muvaffaqiyatli",
  },
  ru: {
    moving: (plate) => `${plate} начал движение`,
    stopped: (plate) => `${plate} остановился`,
    speed_unknown: (plate) => `${plate}: скорость неизвестна`,
    stale: (plate) => `${plate}: связь устарела`,
    no_signal: (plate) => `${plate}: нет сигнала`,
    unbound: (plate) => `${plate}: устройство не привязано`,
    offline: () => "Сеть отключена",
    online: () => "Сеть восстановлена",
    api_error: () => "Ошибка GPS сервера",
    unlocked: () => "Проверка голоса успешна",
  },
};

/** Bundled clip phrases (no plate). Source: espeak-ng, see public/audio/gps-tv/README.md */
export const GPS_TV_AUDIO_PHRASES = Object.freeze({
  uz: {
    moving: "Transport harakatga tushdi",
    stopped: "Transport toxtadi",
    stale: "Aloqa sustlashdi",
    no_signal: "Signal yoq",
    unbound: "Qurilma ulanmagan",
    offline: "Tarmoq uzildi",
    online: "Tarmoq tiklandi",
    api_error: "GPS server xatosi",
    unlocked: "Ovoz sinovi muvaffaqiyatli",
  },
  ru: {
    moving: "Транспорт начал движение",
    stopped: "Транспорт остановился",
    stale: "Связь устарела",
    no_signal: "Нет сигнала",
    unbound: "Устройство не привязано",
    offline: "Сеть отключена",
    online: "Сеть восстановлена",
    api_error: "Ошибка GPS сервера",
    unlocked: "Проверка голоса успешна",
  },
});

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

/**
 * Bundled MP3 inventory. Updated when clips are generated via
 * scripts/generate-gps-tv-audio.sh (espeak-ng, GPL).
 * Runtime still verifies play(); do not treat this as proof of TV audio.
 */
export const GPS_TV_BUNDLED_AUDIO = Object.freeze({
  source: "espeak-ng",
  license: "GPL-3.0-or-later (espeak-ng); generated clips for Velcore ERP internal use",
  generated: true,
  langs: Object.freeze(["uz", "ru"]),
  keys: GPS_TV_EXPECTED_AUDIO_KEYS,
});

export function hasBundledAudioPack() {
  return Boolean(GPS_TV_BUNDLED_AUDIO.generated);
}

export function detectSpeechSupport({
  speechSynthesis: speech = typeof window !== "undefined" ? window.speechSynthesis : null,
  SpeechSynthesisUtterance:
    Utterance =
      typeof window !== "undefined" ? window.SpeechSynthesisUtterance : null,
} = {}) {
  return Boolean(speech && typeof speech.speak === "function" && Utterance);
}

export function detectAudioSupport(AudioCtor = typeof window !== "undefined" ? window.Audio : null) {
  return Boolean(AudioCtor);
}

export function detectVoiceCapability(deps = {}) {
  const speech = detectSpeechSupport(deps);
  const audio = detectAudioSupport(deps.AudioCtor) && hasBundledAudioPack();
  if (speech && audio) return GPS_TV_VOICE_CAPABILITY.both;
  if (speech) return GPS_TV_VOICE_CAPABILITY.speech;
  if (audio) return GPS_TV_VOICE_CAPABILITY.audio;
  return GPS_TV_VOICE_CAPABILITY.none;
}

export function normalizeLangCode(value) {
  return String(value || "")
    .toLowerCase()
    .replace("_", "-");
}

export function pickVoiceForLang(voices = [], lang = "uz") {
  const list = Array.isArray(voices) ? voices : [];
  const want = lang === "ru" ? ["ru-ru", "ru"] : ["uz-uz", "uz"];
  const exact = list.find((voice) => {
    const code = normalizeLangCode(voice?.lang);
    return want.some((prefix) => code === prefix || code.startsWith(`${prefix}-`));
  });
  if (exact) return exact;

  const fuzzy = list.find((voice) => {
    const hay = `${normalizeLangCode(voice?.lang)} ${String(voice?.name || "").toLowerCase()}`;
    return want.some((prefix) => hay.includes(prefix));
  });
  return fuzzy || null;
}

export function waitForVoices(speech, { timeoutMs = 1500, now = () => Date.now() } = {}) {
  return new Promise((resolve) => {
    if (!speech || typeof speech.getVoices !== "function") {
      resolve([]);
      return;
    }

    const immediate = speech.getVoices() || [];
    if (immediate.length) {
      resolve(immediate);
      return;
    }

    let settled = false;
    const finish = (voices) => {
      if (settled) return;
      settled = true;
      try {
        speech.removeEventListener?.("voiceschanged", onChange);
      } catch {
        // ignore
      }
      resolve(voices || []);
    };

    const onChange = () => finish(speech.getVoices() || []);
    try {
      speech.addEventListener?.("voiceschanged", onChange);
    } catch {
      // ignore
    }

    const started = now();
    const poll = () => {
      const voices = speech.getVoices() || [];
      if (voices.length) {
        finish(voices);
        return;
      }
      if (now() - started >= timeoutMs) {
        finish([]);
        return;
      }
      setTimeout(poll, 50);
    };
    poll();
  });
}

function defaultStatus() {
  return {
    capability: GPS_TV_VOICE_CAPABILITY.none,
    unlock: GPS_TV_UNLOCK_STATE.locked,
    playback: "idle",
    method: null,
    speechAvailable: false,
    audioAvailable: false,
    voicesLoaded: false,
    selectedVoiceURI: null,
    selectedVoiceLang: null,
    lastError: null,
    playbackConfirmed: false,
    missingAssets: [],
  };
}

export function createVoiceQueue({
  getSettings,
  speechSynthesis: speech = typeof window !== "undefined" ? window.speechSynthesis : null,
  SpeechSynthesisUtterance:
    UtteranceCtor =
      typeof window !== "undefined" ? window.SpeechSynthesisUtterance : null,
  AudioCtor = typeof window !== "undefined" ? window.Audio : null,
  now = () => Date.now(),
  dedupeWindowMs = 12000,
  voicesTimeoutMs = 1500,
  unlockTimeoutMs = 3500,
  onStatusChange = null,
  bundledAudio = hasBundledAudioPack(),
} = {}) {
  const queue = [];
  const recent = new Map();
  let speaking = false;
  let currentUtterance = null;
  let currentAudio = null;
  let voicesCache = [];
  let unlockPromise = null;
  const missingAssets = new Set();

  const status = defaultStatus();
  status.speechAvailable = detectSpeechSupport({
    speechSynthesis: speech,
    SpeechSynthesisUtterance: UtteranceCtor,
  });
  status.audioAvailable = detectAudioSupport(AudioCtor) && bundledAudio;
  status.capability = detectVoiceCapability({
    speechSynthesis: speech,
    SpeechSynthesisUtterance: UtteranceCtor,
    AudioCtor,
  });
  if (!bundledAudio) {
    // Capability must not advertise HTML5 audio when pack is absent.
    if (status.capability === GPS_TV_VOICE_CAPABILITY.both) {
      status.capability = GPS_TV_VOICE_CAPABILITY.speech;
    } else if (status.capability === GPS_TV_VOICE_CAPABILITY.audio) {
      status.capability = GPS_TV_VOICE_CAPABILITY.none;
    }
    status.audioAvailable = false;
  }

  function emitStatus(patch = {}) {
    Object.assign(status, patch, {
      missingAssets: [...missingAssets],
    });
    if (typeof onStatusChange === "function") {
      onStatusChange(getStatus());
    }
  }

  function getStatus() {
    return {
      ...status,
      missingAssets: [...missingAssets],
      queueLength: queue.length,
    };
  }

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
    if (!cfg.voiceEnabled && item.key !== "unlocked") return false;
    if (item.key === "moving" && !cfg.announceMoving) return false;
    if (item.key === "stopped" && !cfg.announceStopped) return false;
    if (item.key === "speed_unknown" && !cfg.announceStopped) return false;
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

  function stopCurrent() {
    try {
      if (speech?.cancel) speech.cancel();
    } catch {
      // ignore
    }
    if (currentAudio) {
      try {
        currentAudio.onended = null;
        currentAudio.onerror = null;
        currentAudio.pause();
        currentAudio.src = "";
      } catch {
        // ignore
      }
    }
    currentUtterance = null;
    currentAudio = null;
    speaking = false;
    emitStatus({ playback: "idle" });
  }

  function finishAndContinue(errorMessage = null) {
    speaking = false;
    currentUtterance = null;
    currentAudio = null;
    emitStatus({
      playback: errorMessage ? "error" : "idle",
      lastError: errorMessage || status.lastError,
    });
    pump();
  }

  function applyVoice(utterance, lang) {
    const voice = pickVoiceForLang(voicesCache, lang);
    if (voice) {
      try {
        utterance.voice = voice;
      } catch {
        // ignore assignment failures
      }
      emitStatus({
        selectedVoiceURI: voice.voiceURI || voice.name || null,
        selectedVoiceLang: voice.lang || null,
      });
    } else {
      emitStatus({
        selectedVoiceURI: null,
        selectedVoiceLang: lang === "ru" ? "ru-RU" : "uz-UZ",
      });
    }
    utterance.lang = lang === "ru" ? "ru-RU" : "uz-UZ";
  }

  function speakWithSynthesis(item, { requireStart = false, timeoutMs = unlockTimeoutMs } = {}) {
    if (!status.speechAvailable || !speech || !UtteranceCtor) {
      return Promise.resolve({ ok: false, reason: "speech_unavailable" });
    }
    const text = announcementText(item.lang, item.key, item.plate);
    if (!text) return Promise.resolve({ ok: false, reason: "empty_text" });

    return new Promise((resolve) => {
      let settled = false;
      let started = false;
      const done = (result) => {
        if (settled) return;
        settled = true;
        resolve(result);
      };

      let utterance;
      try {
        utterance = new UtteranceCtor(text);
      } catch (err) {
        done({ ok: false, reason: "utterance_create_failed", error: String(err?.message || err) });
        return;
      }

      applyVoice(utterance, item.lang);
      utterance.rate = 1;

      utterance.onstart = () => {
        started = true;
        emitStatus({
          playback: "playing",
          method: "speech",
          playbackConfirmed: true,
          lastError: null,
        });
        if (requireStart) done({ ok: true, method: "speech" });
      };

      utterance.onend = () => {
        if (requireStart && !started) {
          done({ ok: false, reason: "ended_without_start" });
        }
        finishAndContinue();
      };

      utterance.onerror = (event) => {
        const message = event?.error || "speech_error";
        emitStatus({ lastError: message, playback: "error" });
        if (requireStart) done({ ok: false, reason: message });
        finishAndContinue(message);
      };

      currentUtterance = utterance;
      speaking = true;
      emitStatus({ playback: "playing", method: "speech" });

      try {
        speech.resume?.();
        speech.speak(utterance);
      } catch (err) {
        speaking = false;
        currentUtterance = null;
        const message = String(err?.message || err || "speak_threw");
        emitStatus({ lastError: message, playback: "error" });
        done({ ok: false, reason: message });
        finishAndContinue(message);
        return;
      }

      if (requireStart) {
        setTimeout(() => {
          if (!started) {
            try {
              speech.cancel?.();
            } catch {
              // ignore
            }
            speaking = false;
            currentUtterance = null;
            done({ ok: false, reason: "speech_start_timeout" });
            finishAndContinue("speech_start_timeout");
          }
        }, timeoutMs);
      } else {
        done({ ok: true, method: "speech", deferred: true });
      }
    });
  }

  function speakWithAudio(item, { requireStart = false, timeoutMs = unlockTimeoutMs } = {}) {
    if (!AudioCtor) {
      return Promise.resolve({ ok: false, reason: "audio_unavailable" });
    }
    if (!bundledAudio && !item.allowMissingPack) {
      return Promise.resolve({ ok: false, reason: "audio_pack_missing" });
    }

    const src = audioAssetPath(item.lang, item.key);
    return new Promise((resolve) => {
      let settled = false;
      let started = false;
      const done = (result) => {
        if (settled) return;
        settled = true;
        resolve(result);
      };

      let audio;
      try {
        audio = new AudioCtor(src);
      } catch (err) {
        missingAssets.add(src);
        done({ ok: false, reason: "audio_create_failed", error: String(err?.message || err) });
        return;
      }

      currentAudio = audio;
      speaking = true;
      emitStatus({ playback: "playing", method: "audio" });

      const markMissing = (reason) => {
        missingAssets.add(src);
        emitStatus({ lastError: reason, playback: "error" });
      };

      audio.onplaying = () => {
        started = true;
        emitStatus({
          playback: "playing",
          method: "audio",
          playbackConfirmed: true,
          lastError: null,
        });
        if (requireStart) done({ ok: true, method: "audio" });
      };

      audio.onended = () => {
        if (requireStart && !started) done({ ok: false, reason: "ended_without_start" });
        finishAndContinue();
      };

      audio.onerror = () => {
        markMissing("audio_not_found_or_decode_error");
        speaking = false;
        currentAudio = null;
        if (requireStart) done({ ok: false, reason: "audio_not_found_or_decode_error" });
        // Prefer synthesis if available when a clip fails mid-queue.
        if (!requireStart && status.speechAvailable) {
          speakWithSynthesis(item).then((result) => {
            if (!result.ok) finishAndContinue(result.reason);
          });
          return;
        }
        finishAndContinue("audio_not_found_or_decode_error");
      };

      let playResult;
      try {
        playResult = audio.play();
      } catch (err) {
        markMissing(String(err?.message || err || "audio_play_threw"));
        speaking = false;
        currentAudio = null;
        done({ ok: false, reason: "audio_play_blocked", error: String(err?.message || err) });
        finishAndContinue("audio_play_blocked");
        return;
      }

      if (playResult && typeof playResult.then === "function") {
        playResult
          .then(() => {
            // play() fulfillment is not enough for unlock confirmation.
            // Wait for onplaying (or timeout) when requireStart is set.
            if (!requireStart && !started) {
              started = true;
              emitStatus({
                playback: "playing",
                method: "audio",
                playbackConfirmed: true,
                lastError: null,
              });
              done({ ok: true, method: "audio", deferred: true });
            }
          })
          .catch((err) => {
            markMissing(String(err?.message || err || "audio_play_rejected"));
            speaking = false;
            currentAudio = null;
            done({
              ok: false,
              reason: "audio_play_blocked",
              error: String(err?.message || err),
            });
            finishAndContinue("audio_play_blocked");
          });
      } else if (!requireStart) {
        done({ ok: true, method: "audio", deferred: true });
      }

      if (requireStart) {
        setTimeout(() => {
          if (!started) {
            try {
              audio.pause();
            } catch {
              // ignore
            }
            speaking = false;
            currentAudio = null;
            done({ ok: false, reason: "audio_start_timeout" });
            finishAndContinue("audio_start_timeout");
          }
        }, timeoutMs);
      }
    });
  }

  async function playItem(item, options = {}) {
    const cfg = settings();
    const preferSynth = cfg.preferSpeechSynthesis !== false;
    if (preferSynth) {
      const speechResult = await speakWithSynthesis(item, options);
      if (speechResult.ok) return speechResult;
      const audioResult = await speakWithAudio(item, options);
      if (audioResult.ok) return audioResult;
      return {
        ok: false,
        reason: speechResult.reason || audioResult.reason || "play_failed",
        attempts: [speechResult, audioResult],
      };
    }
    const audioResult = await speakWithAudio(item, options);
    if (audioResult.ok) return audioResult;
    const speechResult = await speakWithSynthesis(item, options);
    if (speechResult.ok) return speechResult;
    return {
      ok: false,
      reason: audioResult.reason || speechResult.reason || "play_failed",
      attempts: [audioResult, speechResult],
    };
  }

  function pump() {
    if (speaking) return;
    if (status.unlock !== GPS_TV_UNLOCK_STATE.ready) return;
    const cfg = settings();
    if (!cfg.voiceEnabled && queue[0]?.key !== "unlocked") {
      queue.length = 0;
      return;
    }
    const item = queue.shift();
    if (!item) return;

    playItem(item, { requireStart: false }).then((result) => {
      if (!result.ok && !speaking) {
        // Ensure queue continues after hard failures.
        finishAndContinue(result.reason || "play_failed");
      }
    });
  }

  async function unlock() {
    if (unlockPromise) return unlockPromise;

    unlockPromise = (async () => {
      emitStatus({
        unlock: GPS_TV_UNLOCK_STATE.unlocking,
        lastError: null,
      });

      try {
        speech?.resume?.();
      } catch {
        // ignore
      }

      voicesCache = await waitForVoices(speech, { timeoutMs: voicesTimeoutMs, now });
      emitStatus({ voicesLoaded: true });

      const cfg = settings();
      const probe = {
        key: "unlocked",
        plate: "",
        lang: cfg.voiceLang || "uz",
        allowMissingPack: true,
      };

      const result = await playItem(probe, {
        requireStart: true,
        timeoutMs: unlockTimeoutMs,
      });

      if (result.ok) {
        emitStatus({
          unlock: GPS_TV_UNLOCK_STATE.ready,
          playbackConfirmed: true,
          method: result.method,
          lastError: null,
        });
        return getStatus();
      }

      emitStatus({
        unlock: GPS_TV_UNLOCK_STATE.failed,
        playbackConfirmed: false,
        lastError: result.reason || "unlock_failed",
        playback: "error",
      });
      return getStatus();
    })().finally(() => {
      unlockPromise = null;
    });

    return unlockPromise;
  }

  function isUnlocked() {
    return status.unlock === GPS_TV_UNLOCK_STATE.ready && status.playbackConfirmed;
  }

  function dispose() {
    queue.length = 0;
    stopCurrent();
    emitStatus({ unlock: GPS_TV_UNLOCK_STATE.locked, playbackConfirmed: false });
  }

  emitStatus();

  return {
    enqueue,
    unlock,
    isUnlocked,
    dispose,
    stopCurrent,
    getStatus,
    getMissingAssets: () => [...missingAssets],
    getQueueSnapshot: () => queue.map((item) => ({ ...item })),
    // test helpers
    _setVoicesForTest: (voices) => {
      voicesCache = voices || [];
      emitStatus({ voicesLoaded: true });
    },
  };
}

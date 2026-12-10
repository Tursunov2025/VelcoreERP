import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { navItemAllowed, NAV_SECTIONS } from "../src/constants/workflow.js";
import {
  canAccessGpsTracking,
  canSeeGpsTvMonitorNav,
  GPS_TRACKING_VIEW_PERMISSIONS,
} from "../src/utils/gps/gpsTvAccess.js";
import {
  clampPollInterval,
  normalizeGpsTvSettings,
  GPS_TV_DEFAULT_SETTINGS,
} from "../src/utils/gps/gpsTvSettings.js";
import {
  computeBackoffMs,
  computeFleetStats,
  diffFleetEvents,
  hasValidCoords,
  normalizeVehicleStatus,
  vehiclePlate,
} from "../src/utils/gps/gpsTvStatus.js";
import {
  announcementText,
  audioAssetPath,
  createVoiceQueue,
  detectSpeechSupport,
  detectVoiceCapability,
  GPS_TV_BUNDLED_AUDIO,
  GPS_TV_EXPECTED_AUDIO_KEYS,
  GPS_TV_UNLOCK_STATE,
  GPS_TV_VOICE_CAPABILITY,
  GPS_TV_VOICE_PRIORITY,
  hasBundledAudioPack,
  pickVoiceForLang,
  waitForVoices,
} from "../src/utils/gps/gpsTvVoice.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const REQUIRED_AUDIO_KEYS = [
  "moving",
  "stopped",
  "stale",
  "no_signal",
  "unbound",
  "offline",
  "online",
  "api_error",
  "unlocked",
];

// --- shipped MP3 inventory (uz + ru, 9 each) ---
for (const lang of ["uz", "ru"]) {
  for (const key of REQUIRED_AUDIO_KEYS) {
    const path = join(ROOT, "public", "audio", "gps-tv", lang, `${key}.mp3`);
    assert.equal(existsSync(path), true, `missing audio asset: ${path}`);
  }
}
assert.deepEqual([...GPS_TV_EXPECTED_AUDIO_KEYS], REQUIRED_AUDIO_KEYS);

function makeUtteranceCtor() {
  return class FakeUtterance {
    constructor(text) {
      this.text = text;
      this.lang = "";
      this.voice = null;
      this.rate = 1;
      this.onstart = null;
      this.onend = null;
      this.onerror = null;
    }
  };
}

function makeSpeech({
  voices = [],
  speakImpl,
  failOnSpeak = false,
} = {}) {
  return {
    getVoices: () => voices,
    addEventListener() {},
    removeEventListener() {},
    resume() {},
    cancel() {},
    speak(utterance) {
      if (failOnSpeak) throw new Error("speak_threw");
      if (speakImpl) return speakImpl(utterance);
      queueMicrotask(() => {
        utterance.onstart?.();
        queueMicrotask(() => utterance.onend?.());
      });
    },
  };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// --- status / settings ---
assert.equal(normalizeVehicleStatus("waiting"), "stopped");
assert.equal(normalizeVehicleStatus("offline"), "stale");
assert.equal(normalizeVehicleStatus("speed_unknown"), "speed_unknown");
assert.equal(
  computeFleetStats([{ status: "speed_unknown" }]).speed_unknown,
  1
);
assert.equal(hasValidCoords({ latest: { latitude: null, longitude: 71.2 } }), false);
assert.equal(vehiclePlate({ vehicle_id: 7 }), "#7");
assert.equal(clampPollInterval(500), 3000);
assert.equal(GPS_TV_DEFAULT_SETTINGS.preferSpeechSynthesis, true);
assert.ok(computeBackoffMs(3, 5000) > computeBackoffMs(1, 5000));
assert.equal(diffFleetEvents(
  [{ vehicle_id: 1, status: "stopped", registration_number: "A" }],
  [{ vehicle_id: 1, status: "moving", registration_number: "A" }],
  1000
)[0].messageKey, "moving");
assert.equal(computeFleetStats([{ status: "moving" }, { status: "stopped" }]).total, 2);

// --- capability / voices ---
assert.equal(detectSpeechSupport({ speechSynthesis: null, SpeechSynthesisUtterance: null }), false);
assert.equal(
  detectSpeechSupport({
    speechSynthesis: { speak() {} },
    SpeechSynthesisUtterance: makeUtteranceCtor(),
  }),
  true
);
assert.equal(
  detectVoiceCapability({
    speechSynthesis: null,
    SpeechSynthesisUtterance: null,
    AudioCtor: null,
  }),
  GPS_TV_VOICE_CAPABILITY.none
);

const ruVoice = { lang: "ru-RU", name: "Russian", voiceURI: "ru" };
const uzVoice = { lang: "uz-UZ", name: "Uzbek", voiceURI: "uz" };
assert.equal(pickVoiceForLang([ruVoice, uzVoice], "ru")?.lang, "ru-RU");
assert.equal(pickVoiceForLang([ruVoice], "uz"), null, "UZ voice missing");
assert.equal(pickVoiceForLang([ruVoice], "ru")?.name, "Russian");

const lateSpeech = {
  _voices: [],
  getVoices() {
    return this._voices;
  },
  addEventListener(type, fn) {
    this._fn = fn;
  },
  removeEventListener() {},
};
const voicesPromise = waitForVoices(lateSpeech, { timeoutMs: 200 });
setTimeout(() => {
  lateSpeech._voices = [ruVoice];
  lateSpeech._fn?.();
}, 20);
assert.equal((await voicesPromise).length, 1);

// --- voice unlock requires real start ---
{
  const spoken = [];
  const speech = makeSpeech({
    voices: [uzVoice],
    speakImpl(utterance) {
      spoken.push(utterance.text);
      queueMicrotask(() => {
        utterance.onstart?.();
        queueMicrotask(() => utterance.onend?.());
      });
    },
  });
  const queue = createVoiceQueue({
    getSettings: () => ({ ...GPS_TV_DEFAULT_SETTINGS, voiceEnabled: true }),
    speechSynthesis: speech,
    SpeechSynthesisUtterance: makeUtteranceCtor(),
    AudioCtor: null,
    bundledAudio: false,
    voicesTimeoutMs: 50,
    unlockTimeoutMs: 500,
    now: () => 1_000_000,
  });
  assert.equal(queue.isUnlocked(), false);
  assert.equal(queue.getStatus().unlock, GPS_TV_UNLOCK_STATE.locked);
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.ready);
  assert.equal(status.playbackConfirmed, true);
  assert.equal(queue.isUnlocked(), true);
  assert.ok(spoken.length >= 1);
  assert.match(spoken[0], /sinovi|успешна|Ovoz|Проверка/i);

  assert.equal(
    queue.enqueue({ key: "moving", plate: "A", priority: GPS_TV_VOICE_PRIORITY.normal }),
    true
  );
  await sleep(20);
  assert.equal(
    queue.enqueue({ key: "moving", plate: "A", priority: GPS_TV_VOICE_PRIORITY.normal }),
    false,
    "dedupe"
  );
  queue.dispose();
}

// Speech API missing entirely
{
  const queue = createVoiceQueue({
    getSettings: () => ({ ...GPS_TV_DEFAULT_SETTINGS }),
    speechSynthesis: null,
    SpeechSynthesisUtterance: null,
    AudioCtor: null,
    bundledAudio: false,
    unlockTimeoutMs: 200,
  });
  assert.equal(queue.getStatus().capability, GPS_TV_VOICE_CAPABILITY.none);
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.failed);
  assert.equal(queue.isUnlocked(), false);
  queue.dispose();
}

// speechSynthesis present but never fires onstart → must NOT become ready
{
  const speech = makeSpeech({
    voices: [uzVoice],
    speakImpl() {
      // intentionally no onstart / onend
    },
  });
  const queue = createVoiceQueue({
    getSettings: () => ({ ...GPS_TV_DEFAULT_SETTINGS }),
    speechSynthesis: speech,
    SpeechSynthesisUtterance: makeUtteranceCtor(),
    AudioCtor: null,
    bundledAudio: false,
    voicesTimeoutMs: 50,
    unlockTimeoutMs: 150,
  });
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.failed);
  assert.equal(status.playbackConfirmed, false);
  assert.equal(queue.isUnlocked(), false);
  queue.dispose();
}

// Speech unavailable → HTML5 Audio fallback succeeds only after onplaying
{
  class WorkingAudio {
    constructor(src) {
      this.src = src;
      this.onplaying = null;
      this.onended = null;
      this.onerror = null;
    }
    play() {
      queueMicrotask(() => {
        this.onplaying?.();
        queueMicrotask(() => this.onended?.());
      });
      return Promise.resolve();
    }
    pause() {}
  }
  const queue = createVoiceQueue({
    getSettings: () => ({
      ...GPS_TV_DEFAULT_SETTINGS,
      preferSpeechSynthesis: true,
    }),
    speechSynthesis: null,
    SpeechSynthesisUtterance: null,
    AudioCtor: WorkingAudio,
    bundledAudio: true,
    unlockTimeoutMs: 400,
  });
  assert.equal(queue.getStatus().speechAvailable, false);
  assert.equal(queue.getStatus().audioAvailable, true);
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.ready);
  assert.equal(status.method, "audio");
  assert.equal(status.playbackConfirmed, true);
  queue.dispose();
}

// play() resolves but onplaying never fires → unlock stays failed
{
  class PlayResolveOnlyAudio {
    constructor() {
      this.onplaying = null;
      this.onended = null;
      this.onerror = null;
    }
    play() {
      return Promise.resolve();
    }
    pause() {}
  }
  const queue = createVoiceQueue({
    getSettings: () => ({
      ...GPS_TV_DEFAULT_SETTINGS,
      preferSpeechSynthesis: false,
    }),
    speechSynthesis: null,
    SpeechSynthesisUtterance: null,
    AudioCtor: PlayResolveOnlyAudio,
    bundledAudio: true,
    unlockTimeoutMs: 150,
  });
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.failed);
  assert.equal(queue.isUnlocked(), false);
  queue.dispose();
}

// Speech available, UZ voice missing, RU voice present — still can speak with lang fallback
{
  const speech = makeSpeech({ voices: [ruVoice] });
  const queue = createVoiceQueue({
    getSettings: () => ({ ...GPS_TV_DEFAULT_SETTINGS, voiceLang: "uz" }),
    speechSynthesis: speech,
    SpeechSynthesisUtterance: makeUtteranceCtor(),
    AudioCtor: null,
    bundledAudio: false,
    voicesTimeoutMs: 50,
    unlockTimeoutMs: 500,
  });
  queue._setVoicesForTest([ruVoice]);
  assert.equal(pickVoiceForLang(queue.getStatus() && [ruVoice], "uz"), null);
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.ready);
  queue.dispose();
}

// speak() throws
{
  const speech = makeSpeech({ voices: [uzVoice], failOnSpeak: true });
  const queue = createVoiceQueue({
    getSettings: () => ({ ...GPS_TV_DEFAULT_SETTINGS }),
    speechSynthesis: speech,
    SpeechSynthesisUtterance: makeUtteranceCtor(),
    AudioCtor: null,
    bundledAudio: false,
    voicesTimeoutMs: 50,
    unlockTimeoutMs: 300,
  });
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.failed);
  assert.equal(queue.isUnlocked(), false);
  // Speech throw then audio unavailable (no AudioCtor) → failed unlock.
  assert.ok(status.lastError, "expected unlock failure reason");
  queue.dispose();
}

// Audio file missing / play blocked
{
  class BrokenAudio {
    constructor() {
      this.onplaying = null;
      this.onended = null;
      this.onerror = null;
    }
    play() {
      return Promise.reject(new Error("NotAllowedError"));
    }
    pause() {}
  }
  const queue = createVoiceQueue({
    getSettings: () => ({
      ...GPS_TV_DEFAULT_SETTINGS,
      preferSpeechSynthesis: false,
    }),
    speechSynthesis: null,
    SpeechSynthesisUtterance: null,
    AudioCtor: BrokenAudio,
    bundledAudio: true,
    unlockTimeoutMs: 300,
  });
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.failed);
  assert.match(String(status.lastError || ""), /audio_play_blocked|NotAllowed/i);
  queue.dispose();
}

// Audio not found (onerror)
{
  class MissingAudio {
    constructor(src) {
      this.src = src;
      this.onplaying = null;
      this.onended = null;
      this.onerror = null;
      queueMicrotask(() => this.onerror?.());
    }
    play() {
      return Promise.resolve();
    }
    pause() {}
  }
  const queue = createVoiceQueue({
    getSettings: () => ({
      ...GPS_TV_DEFAULT_SETTINGS,
      preferSpeechSynthesis: false,
    }),
    speechSynthesis: null,
    SpeechSynthesisUtterance: null,
    AudioCtor: MissingAudio,
    bundledAudio: true,
    unlockTimeoutMs: 400,
  });
  const status = await queue.unlock();
  assert.equal(status.unlock, GPS_TV_UNLOCK_STATE.failed);
  assert.ok(queue.getMissingAssets().length >= 1);
  queue.dispose();
}

// Queue continues after error
{
  let calls = 0;
  const speech = makeSpeech({
    voices: [uzVoice],
    speakImpl(utterance) {
      calls += 1;
      if (calls === 1) {
        queueMicrotask(() => {
          utterance.onstart?.();
          queueMicrotask(() => utterance.onend?.());
        });
        return;
      }
      if (calls === 2) {
        queueMicrotask(() => utterance.onerror?.({ error: "network" }));
        return;
      }
      queueMicrotask(() => {
        utterance.onstart?.();
        queueMicrotask(() => utterance.onend?.());
      });
    },
  });
  const queue = createVoiceQueue({
    getSettings: () => ({ ...GPS_TV_DEFAULT_SETTINGS }),
    speechSynthesis: speech,
    SpeechSynthesisUtterance: makeUtteranceCtor(),
    AudioCtor: null,
    bundledAudio: false,
    voicesTimeoutMs: 50,
    unlockTimeoutMs: 500,
    now: () => Date.now(),
    dedupeWindowMs: 1,
  });
  await queue.unlock();
  assert.equal(queue.enqueue({ key: "moving", plate: "A1", dedupeKey: "m1" }), true);
  await sleep(30);
  assert.equal(queue.enqueue({ key: "stopped", plate: "A1", dedupeKey: "s1" }), true);
  await sleep(80);
  assert.ok(calls >= 3, `queue should continue after error, calls=${calls}`);
  queue.dispose();
}

// --- permissions ---
assert.deepEqual(GPS_TRACKING_VIEW_PERMISSIONS, [
  "gps_trip_view",
  "mes_terminal_dispatch",
]);
assert.equal(canAccessGpsTracking({ export_view: true }, { isAdmin: false }), false);
assert.equal(canAccessGpsTracking({ gps_trip_view: true }, { isAdmin: false }), true);
assert.equal(
  canAccessGpsTracking({ mes_terminal_dispatch: true }, { isAdmin: false }),
  true
);
assert.equal(canAccessGpsTracking({}, { isAdmin: true }), true);
assert.equal(canSeeGpsTvMonitorNav({ export_view: true }, { isAdmin: false }), false);

const monitorItem = NAV_SECTIONS.flatMap((s) => s.children || []).find(
  (item) => item.path === "/logistics/gps/monitor"
);
assert.ok(monitorItem);
assert.deepEqual(monitorItem.anyPermissions, [
  "gps_trip_view",
  "mes_terminal_dispatch",
]);
assert.equal(navItemAllowed(monitorItem, { export_view: true }, false), false);
assert.equal(navItemAllowed(monitorItem, { gps_trip_view: true }, false), true);
assert.equal(
  navItemAllowed(monitorItem, { mes_terminal_dispatch: true }, false),
  true
);
assert.equal(navItemAllowed(monitorItem, {}, true), true);

// hub still export_view (unchanged); TV monitor must not inherit that alone
const hubItem = NAV_SECTIONS.flatMap((s) => s.children || []).find(
  (item) => item.path === "/logistics/gps"
);
assert.equal(hubItem.permission, "export_view");

assert.equal(hasBundledAudioPack(), true);
assert.equal(GPS_TV_BUNDLED_AUDIO.generated, true);
assert.equal(audioAssetPath("uz", "moving"), "/audio/gps-tv/uz/moving.mp3");
assert.ok(GPS_TV_EXPECTED_AUDIO_KEYS.includes("unlocked"));
assert.match(announcementText("uz", "unlocked"), /sinovi/i);

console.log("gps-tv-monitor tests passed");

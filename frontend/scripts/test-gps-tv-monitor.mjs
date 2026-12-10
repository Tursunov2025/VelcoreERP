import assert from "node:assert/strict";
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
  GPS_TV_EXPECTED_AUDIO_KEYS,
  GPS_TV_VOICE_PRIORITY,
} from "../src/utils/gps/gpsTvVoice.js";

assert.equal(normalizeVehicleStatus("waiting"), "stopped");
assert.equal(normalizeVehicleStatus("offline"), "stale");
assert.equal(normalizeVehicleStatus("moving"), "moving");
assert.equal(normalizeVehicleStatus("weird"), "no_signal");

assert.equal(vehiclePlate({ registration_number: "01 A 123 AA" }), "01 A 123 AA");
assert.equal(vehiclePlate({ vehicle_id: 7 }), "#7");
assert.equal(hasValidCoords({ latest: { latitude: 40.1, longitude: 71.2 } }), true);
assert.equal(hasValidCoords({ latest: { latitude: null, longitude: 71.2 } }), false);

const stats = computeFleetStats([
  { status: "moving", latest: { latitude: 1, longitude: 2 } },
  { status: "stopped" },
  { status: "stale" },
  { status: "no_signal" },
  { status: "unbound" },
]);
assert.equal(stats.total, 5);
assert.equal(stats.moving, 1);
assert.equal(stats.stopped, 1);
assert.equal(stats.withCoords, 1);

const events = diffFleetEvents(
  [{ vehicle_id: 1, status: "stopped", registration_number: "A" }],
  [{ vehicle_id: 1, status: "moving", registration_number: "A" }],
  1000
);
assert.equal(events.length, 1);
assert.equal(events[0].messageKey, "moving");
assert.equal(events[0].fromStatus, "stopped");

assert.equal(clampPollInterval(500), 3000);
assert.equal(clampPollInterval(120000), 60000);
assert.equal(clampPollInterval("8000"), 8000);

const settings = normalizeGpsTvSettings({ voiceLang: "ru", pollIntervalMs: 1000 });
assert.equal(settings.voiceLang, "ru");
assert.equal(settings.pollIntervalMs, 3000);
assert.equal(GPS_TV_DEFAULT_SETTINGS.preferSpeechSynthesis, true);

assert.ok(computeBackoffMs(0, 5000) >= 5000);
assert.ok(computeBackoffMs(3, 5000) > computeBackoffMs(1, 5000));
assert.equal(computeBackoffMs(99, 5000), 40000);
assert.equal(computeBackoffMs(99, 20000), 60000);

assert.match(announcementText("uz", "moving", "01A"), /01A/);
assert.match(announcementText("ru", "stopped", "01A"), /01A/);
assert.equal(audioAssetPath("uz", "moving"), "/audio/gps-tv/uz/moving.mp3");
assert.ok(GPS_TV_EXPECTED_AUDIO_KEYS.includes("unlocked"));

const spoken = [];
const fakeSpeech = {
  speak(utterance) {
    spoken.push(utterance.text);
    utterance.onend?.();
  },
  cancel() {},
  resume() {},
};

const queue = createVoiceQueue({
  getSettings: () => ({
    ...GPS_TV_DEFAULT_SETTINGS,
    voiceEnabled: true,
    preferSpeechSynthesis: true,
  }),
  speechSynthesis: fakeSpeech,
  AudioCtor: null,
  now: () => 1_000_000,
});

assert.equal(queue.isUnlocked(), false);
assert.equal(
  queue.enqueue({
    key: "moving",
    plate: "A",
    priority: GPS_TV_VOICE_PRIORITY.normal,
  }),
  true
);
assert.equal(spoken.length, 0, "must not speak before unlock");
queue.unlock();
assert.equal(queue.isUnlocked(), true);
assert.ok(spoken.length >= 1);

// Dedupe same key/plate inside window.
assert.equal(
  queue.enqueue({
    key: "moving",
    plate: "A",
    priority: GPS_TV_VOICE_PRIORITY.normal,
  }),
  false
);

queue.dispose();

console.log("gps-tv-monitor tests passed");

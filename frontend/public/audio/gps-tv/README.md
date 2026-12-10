# GPS Smart TV audio fallback pack

## Preferred path

The monitor prefers `window.speechSynthesis` after a user unlock gesture that
must fire a real `onstart` / audio `playing` event. UI must not show “voice
working” until that confirmation.

## HTML5 Audio fallback — current inventory

**Shipped in this repository:** `9` clips under `uz/` and `9` clips under `ru/`
(18 MP3 files total).

```
/audio/gps-tv/uz/*.mp3
/audio/gps-tv/ru/*.mp3
```

### Required keys (present in both languages)

- `moving.mp3`
- `stopped.mp3`
- `stale.mp3`
- `no_signal.mp3`
- `unbound.mp3`
- `offline.mp3`
- `online.mp3`
- `api_error.mp3`
- `unlocked.mp3`

### Source and license

| Field | Value |
| --- | --- |
| Generator | `espeak-ng` 1.51 (via `frontend/scripts/generate-gps-tv-audio.sh`) |
| Voices | `uz`, `ru` |
| Encoder | `ffmpeg` + `libmp3lame` |
| Engine license | **GPL-3.0-or-later** (espeak-ng) |
| Clip use | Internal Velcore ERP Smart TV announcements only |
| Regenerated | Run `bash frontend/scripts/generate-gps-tv-audio.sh` |

These are synthetic TTS clips, not commercial studio voiceovers. Quality on a
real TV depends on the device speaker and browser autoplay policy.

### Status policy

- Clips are **present** in-repo as of the Smart TV GPS monitor branch.
- If clips are later removed, the UI must report audio fallback as **unavailable**.
- Presence of files does **not** prove Smart TV playback works on a real device.
- Real-device verification is still required before claiming TV audio works.

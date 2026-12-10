# GPS Smart TV audio fallback pack

The TV monitor prefers `window.speechSynthesis`.

Optional HTML5 Audio fallback clips are expected here:

```
/audio/gps-tv/uz/*.mp3
/audio/gps-tv/ru/*.mp3
```

## Required keys (currently missing)

- `moving.mp3`
- `stopped.mp3`
- `stale.mp3`
- `no_signal.mp3`
- `unbound.mp3`
- `offline.mp3`
- `online.mp3`
- `api_error.mp3`
- `unlocked.mp3`

No binary clips are shipped in this repository yet. Until files are added, the
monitor falls back to speechSynthesis after a user unlock gesture.

Smart TV silent/autoplay unlock is **not** claimed to work without real-device testing.

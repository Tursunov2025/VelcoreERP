#!/usr/bin/env bash
# Generate Smart TV GPS fallback MP3 clips with espeak-ng.
# License: espeak-ng is GPL-3.0-or-later. Clips are for Velcore ERP internal TV use.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/public/audio/gps-tv"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

need() { command -v "$1" >/dev/null || { echo "missing $1"; exit 1; }; }
need espeak-ng
need ffmpeg

gen() {
  local lang="$1" key="$2" text="$3" voice="$4"
  local wav="$TMP/${lang}_${key}.wav"
  local mp3="$OUT/$lang/$key.mp3"
  mkdir -p "$OUT/$lang"
  espeak-ng -v "$voice" -s 140 -w "$wav" "$text"
  ffmpeg -y -loglevel error -i "$wav" -codec:a libmp3lame -qscale:a 5 "$mp3"
  echo "wrote $mp3"
}

# Uzbek
gen uz moving "Transport harakatga tushdi" uz
gen uz stopped "Transport toxtadi" uz
gen uz stale "Aloqa sustlashdi" uz
gen uz no_signal "Signal yoq" uz
gen uz unbound "Qurilma ulanmagan" uz
gen uz offline "Tarmoq uzildi" uz
gen uz online "Tarmoq tiklandi" uz
gen uz api_error "GPS server xatosi" uz
gen uz unlocked "Ovoz sinovi muvaffaqiyatli" uz

# Russian
gen ru moving "Транспорт начал движение" ru
gen ru stopped "Транспорт остановился" ru
gen ru stale "Связь устарела" ru
gen ru no_signal "Нет сигнала" ru
gen ru unbound "Устройство не привязано" ru
gen ru offline "Сеть отключена" ru
gen ru online "Сеть восстановлена" ru
gen ru api_error "Ошибка GPS сервера" ru
gen ru unlocked "Проверка голоса успешна" ru

echo "done"

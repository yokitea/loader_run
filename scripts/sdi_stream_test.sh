#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# sdi_stream_test.sh — End-to-end DeckLink SDI stream test, run INSIDE the
# Flatpak sandbox (flatpak run --command=sh com.loaderflow.studio -c 'sh <this>').
#
# Verifies the full chain: FastAPI backend -> decklink engine (SDI READY) ->
# ffmpeg raw-BGRA pipe -> unix socket -> engine -> SDI hardware output.
# Mirrors exactly what the GUI "SDI ON" toggle drives (/api/decklink/start).
# ─────────────────────────────────────────────────────────────────────────────
set -u
CLIP="${1:-/run/media/bond/krupuk/loader_run/A010C003_260525AL_proxy_web.mp4}"
DEV="${2:-0}"
MODE="${3:-1080p25}"
PORT="${4:-7655}"

cd /app/share/loaderflow || { echo "FATAL: /app/share/loaderflow not found"; exit 1; }

echo "== [1/6] Backend: uvicorn api.main:app on 127.0.0.1:${PORT} =="
"${LOADERFLOW_PYTHON:-python3}" -m uvicorn api.main:app --host 127.0.0.1 --port "${PORT}" >/tmp/sdi_api.log 2>&1 &
API_PID=$!
trap 'curl -s -X POST "http://127.0.0.1:${PORT}/api/decklink/stop" >/dev/null 2>&1 || true; kill ${API_PID} 2>/dev/null || true' EXIT

for _ in $(seq 1 20); do
  if curl -s -o /dev/null "http://127.0.0.1:${PORT}/api/decklink/devices" 2>/dev/null; then break; fi
  sleep 1
done
sleep 1

echo "== [2/6] Edition check =="
curl -s "http://127.0.0.1:${PORT}/api/system/edition"; echo

echo "== [3/6] Devices =="
curl -s "http://127.0.0.1:${PORT}/api/decklink/devices"; echo

echo "== [4/6] START SDI stream (dev ${DEV}, ${MODE}, clip=${CLIP}) =="
curl -s -X POST "http://127.0.0.1:${PORT}/api/decklink/start" \
  -H "Content-Type: application/json" \
  -d "{\"device_index\":${DEV},\"display_mode\":\"${MODE}\",\"video_path\":\"${CLIP}\",\"loop\":true,\"is_paused\":false,\"start_time\":0}"
echo

echo "== [5/6] Status after ~6s of live playback =="
sleep 6
curl -s "http://127.0.0.1:${PORT}/api/decklink/status"; echo

echo "== [6/6] Engine / ffmpeg processes alive =="
ps -eo pid,cmd | grep -E "decklink_output_engine|ffmpeg" | grep -v grep || echo "(none found)"
echo "-- engine stderr tail --"
tail -5 /tmp/sdi_api.log 2>/dev/null || echo "(api log empty)"
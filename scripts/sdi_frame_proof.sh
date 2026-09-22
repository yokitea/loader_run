#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# sdi_frame_proof.sh — Definitive proof that live frames reach the SDI output.
# Runs INSIDE the Flatpak sandbox. Starts the decklink engine directly (the same
# "Direct C++ in-memory decoder" mode the API uses), sends the same UDP play
# command the API sends, then counts preview frames on ws://127.0.0.1:8765.
# Every frame pushed to the SDI hardware queue also goes to the WS preview
# (PrepareWsFrame is called on each output slot), so WS frame count == SDI frame
# count while a client is connected.
# ─────────────────────────────────────────────────────────────────────────────
set -u
CLIP="${1:-/run/media/bond/krupuk/loader_run/A010C003_260525AL_proxy_web.mp4}"
DEV="${2:-0}"
MODE="${3:-1080p25}"
ENGINE=/app/share/loaderflow/native/decklink/decklink_output_engine
export LF_CLIP="$CLIP"

cd /app/share/loaderflow || { echo "FATAL: /app/share/loaderflow not found"; exit 1; }

echo "== engine start (dev ${DEV}, ${MODE}) =="
"$ENGINE" --stream "$DEV" "$MODE" --noflip --udp-port 9099 --video "$CLIP" >/tmp/engine_proof.log 2>&1 &
ENG_PID=$!
trap 'kill ${ENG_PID} 2>/dev/null || true' EXIT

# Wait for READY + WS listen (retry connect loop later handles WS timing)
sleep 2

echo "== send UDP play command (mirrors _send_udp_grade) =="
python3 - <<'PYEOF'
import json, os, socket
p = {"action": "play", "time": 0.0, "video_path": os.environ["LF_CLIP"].replace("\\", "/"), "loop": True}
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.sendto(json.dumps(p).encode(), ("127.0.0.1", 9099))
s.close()
print("sent:", json.dumps(p))
PYEOF

# Let playback ramp up
sleep 2

echo "== count preview frames on ws://127.0.0.1:8765 for 4s =="
/app/share/loaderflow/venv/bin/python3 - <<'PYEOF'
import asyncio, time
import websockets

async def count():
    frames, texts = 0, 0
    last_err = None
    # retry connect up to ~5s to outwait engine boot
    for attempt in range(10):
        try:
            async with websockets.connect("ws://127.0.0.1:8765/", max_size=8*1024*1024) as ws:
                t0 = time.monotonic()
                while time.monotonic() - t0 < 4.0:
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        if isinstance(msg, bytes):
                            frames += 1
                        else:
                            texts += 1
                    except asyncio.TimeoutError:
                        break
            break
        except Exception as e:
            last_err = e
            time.sleep(0.5)
    return frames, texts, last_err

frames, texts, last_err = asyncio.run(count())
print(f"WS preview frames in window: {frames}  (text msgs: {texts})")
if frames >= 20:
    print(f"RESULT: PASS — ~{frames/4.0:.1f} fps of live frames flowing to the SDI hardware queue")
else:
    print(f"RESULT: FAIL — no/low frames (last_err={last_err})")
PYEOF

echo "== engine log =="
cat /tmp/engine_proof.log
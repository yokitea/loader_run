#!/usr/bin/env bash
# H4: Rebuild the DeckLink engine as part of Tauri beforeDev/beforeBuild hooks.
# C++ engine is an externalBin blob — cargo/tauri never recompiles it, so
# without this step `tauri build` ships a stale engine after .cpp/.mm edits.
set -euo pipefail

# The base 2.0.0 build ships no DeckLink engine. Pro builds opt in explicitly.
if [[ "${LOADERFLOW_PRO_BUILD:-0}" != "1" ]]; then
  echo "[rebuild_engine] base build — skipping DeckLink engine" >&2
  exit 0
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENGINE_DIR="$ROOT/native/decklink"

if [[ ! -f "$ENGINE_DIR/Makefile" ]]; then
  echo "[rebuild_engine] No Makefile at $ENGINE_DIR — skip" >&2
  exit 0
fi

if [[ "$(uname -s)" == "Darwin" || "$(uname -s)" == "Linux" ]]; then
  JOBS="$(sysctl -n hw.ncpu 2>/dev/null || nproc 2>/dev/null || echo 4)"
  echo "[rebuild_engine] make -C native/decklink -j$JOBS"
  make -C "$ENGINE_DIR" -j"$JOBS"
else
  # Windows: compile_win.bat is a separate flow (documented in HANDOFF)
  echo "[rebuild_engine] Non-unix host — skip make (use compile_win.bat on Windows)" >&2
  exit 0
fi

BIN="$ENGINE_DIR/decklink_output_engine"
if [[ -f "$BIN" ]]; then
  echo "[rebuild_engine] OK: $(lipo -archs "$BIN" 2>/dev/null || file -b "$BIN")"
fi

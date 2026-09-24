#!/usr/bin/env bash
# Fetch Homebrew arm64 FFmpeg bottle into deps/ffmpeg-arm64 for universal mac engine builds.
# Run on an Intel (or any) Mac when cross-building the arm64 slice.
set -euo pipefail
cd "$(dirname "$0")"
DEST="deps/ffmpeg-arm64"
if [ -f "$DEST/include/libavformat/avformat.h" ]; then
  echo "Already present: $DEST"
  exit 0
fi
SHA="${FFMPEG_ARM64_BOTTLE_SHA:-c8006779a2919e921e66bbdbf2aa5c989acc5f3626884ec725e58e161f5e843f}"
TOKEN=$(curl -s "https://ghcr.io/token?service=ghcr.io&scope=repository:homebrew/core/ffmpeg:pull" | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
echo "Downloading arm64 FFmpeg bottle..."
curl -sL -H "Authorization: Bearer $TOKEN" \
  "https://ghcr.io/v2/homebrew/core/ffmpeg/blobs/sha256:$SHA" \
  -o "$TMP/bottle.tar.gz"
mkdir -p "$TMP/root" "$DEST"
tar -xzf "$TMP/bottle.tar.gz" -C "$TMP/root"
# Bottle root is ffmpeg/<version>/
SRC=$(find "$TMP/root" -maxdepth 2 -type d -name lib -printf '%h\n' | head -1)
if [ -z "$SRC" ]; then echo "Unexpected bottle layout" >&2; exit 1; fi
rm -rf "$DEST"
cp -a "$SRC" "$DEST"
# Rewrite install names: Homebrew placeholders -> Apple Silicon standard prefix
cd "$DEST/lib"
for f in *.dylib; do
  [ -L "$f" ] && continue
  [ -f "$f" ] || continue
  install_name_tool -id "/opt/homebrew/opt/ffmpeg/lib/$f" "$f" 2>/dev/null || true
  otool -L "$f" 2>/dev/null | awk 'NR>1 {print $1}' | while read -r dep; do
    case "$dep" in
      *@@HOMEBREW_PREFIX@@*)
        install_name_tool -change "$dep" "$(echo "$dep" | sed 's|@@HOMEBREW_PREFIX@@|/opt/homebrew|g')" "$f" 2>/dev/null || true ;;
      *@@HOMEBREW_CELLAR@@*)
        install_name_tool -change "$dep" "$(echo "$dep" | sed 's|@@HOMEBREW_CELLAR@@|/opt/homebrew/Cellar|g')" "$f" 2>/dev/null || true ;;
    esac
  done
  codesign --force -s - "$f" 2>/dev/null || true
done
echo "Ready: $DEST"

#!/usr/bin/env bash
# H5: verify FFmpeg prefix exists and matches the -arch slice being linked.
set -euo pipefail
ARCH="${1:?arch required}"
PREFIX="${2:?ffmpeg prefix required}"
HDR="$PREFIX/include/libavformat/avformat.h"
if [[ ! -f "$HDR" ]]; then
  echo "ERROR: missing $HDR (FFmpeg prefix for $ARCH: $PREFIX)" >&2
  exit 1
fi
LIB="$(ls "$PREFIX"/lib/libavformat*.dylib 2>/dev/null | head -1 || true)"
if [[ -n "$LIB" ]] && command -v lipo >/dev/null 2>&1; then
  ARCHS_OUT="$(lipo -archs "$LIB" 2>/dev/null || true)"
  case " $ARCHS_OUT " in
    *" $ARCH "*) ;;
    *)
      echo "ERROR: $LIB archs[$ARCHS_OUT] missing $ARCH — wrong FFmpeg prefix for this slice" >&2
      exit 1
      ;;
  esac
fi

#!/usr/bin/env bash
# ==============================================================================
# LoaderFlow Studio — install the prebuilt Flatpak bundle on a target machine
# (designed for Rocky Linux 9 / RHEL 9 / AlmaLinux 9, where the native Tauri
# build cannot run: webkit2gtk-4.0 + glibc 2.34).
#
# The bundle contains the app only. The GNOME runtime is pulled from Flathub and
# Blackmagic Desktop Video (kernel module + userspace API) must be installed on
# the host, because the DeckLink API is loaded from the host OS, not bundled.
#
# Usage:
#   ./install_rocky9.sh [path/to/LoaderFlow-Studio-x86_64.flatpak]
# ==============================================================================
set -euo pipefail

RUNTIME_REF="org.gnome.Platform//50"
APP_ID="com.loaderflow.studio"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE="${1:-$SCRIPT_DIR/LoaderFlow-Studio-x86_64.flatpak}"

GREEN="\033[0;32m"; YELLOW="\033[1;33m"; RED="\033[0;31m"; NC="\033[0m"
info() { echo -e "${GREEN}==>${NC} $*"; }
warn() { echo -e "${YELLOW}!!${NC} $*"; }
fail() { echo -e "${RED}xx${NC} $*" >&2; exit 1; }

[[ -f "$BUNDLE" ]] || fail "Bundle not found: $BUNDLE"

# 1. Flatpak -------------------------------------------------------------------
command -v flatpak >/dev/null 2>&1 || {
    info "Installing flatpak via dnf..."
    sudo dnf install -y flatpak
}

# 2. Flathub -------------------------------------------------------------------
if ! flatpak remotes --columns=name 2>/dev/null | grep -qx flathub; then
    info "Adding the Flathub remote..."
    flatpak remote-add --if-not-exists flathub \
        https://flathub.org/repo/flathub.flatpakrepo
fi

# 3. Runtime (not contained in the bundle) -------------------------------------
if flatpak info --user "$RUNTIME_REF" >/dev/null 2>&1 \
   || flatpak info "$RUNTIME_REF" >/dev/null 2>&1; then
    info "Runtime $RUNTIME_REF already present."
else
    info "Installing runtime $RUNTIME_REF from Flathub..."
    flatpak install -y flathub "$RUNTIME_REF"
fi

# 4. Blackmagic Desktop Video (host prerequisite) ------------------------------
info "Checking Blackmagic Desktop Video..."
missing=0
for p in /usr/lib64/libDeckLinkAPI.so \
         /usr/lib64/libDeckLinkPreviewAPI.so \
         /usr/lib64/blackmagic/DesktopVideo/libc++.so.1 \
         /usr/lib64/blackmagic/DesktopVideo/libc++abi.so.1; do
    if [[ ! -e "$p" ]]; then warn "missing: $p"; missing=1; fi
done
if (( missing )); then
    warn "Desktop Video not fully installed (or installed under /usr/lib instead of"
    warn "/usr/lib64). SDI output will not work until this is fixed. The app itself"
    warn "still installs and runs; only the DeckLink engine needs these paths."
    warn "Install Desktop Video first, then update the symlink targets in the"
    warn "com.loaderflow.studio.yml manifest if the paths differ, and rebuild."
    read -r -p "Continue the app install anyway? [y/N] " ans
    [[ "$ans" =~ ^[Yy]$ ]] || exit 1
fi

# 5. Install the app bundle ----------------------------------------------------
info "Installing $APP_ID from $(basename "$BUNDLE")..."
flatpak install --user -y "$BUNDLE"

# 6. Smoke checks --------------------------------------------------------------
ENG="/app/share/loaderflow/native/decklink/decklink_output_engine"
info "Backend interpreter:"
flatpak run --command=/app/share/loaderflow/venv/bin/python3 "$APP_ID" \
    -c "import sys; print('   python', sys.version.split()[0])"

info "ffmpeg/ffprobe resolution (bundled in /app, or user-configured):"
flatpak run --command=/app/share/loaderflow/venv/bin/python3 "$APP_ID" -c \
    "import sys; sys.path.insert(0,'/app/share/loaderflow'); from api.config_manager import get_ffmpeg_path, get_ffprobe_path; print('   ', get_ffmpeg_path()); print('   ', get_ffprobe_path())"

info "DeckLink devices visible inside the sandbox:"
flatpak run --command="$ENG" "$APP_ID" --list || \
    warn "Engine could not enumerate devices (check Desktop Video / card)."

echo
info "Done. Launch with:  flatpak run $APP_ID"
info "Optional SDI output check (2s color bars, self-terminating):"
echo "    flatpak run --command=$ENG $APP_ID --test 0 1080p25"

#!/usr/bin/env bash
# ==============================================================================
# LoaderFlow Studio — install & verify Blackmagic Desktop Video (DeckLink driver)
# on Rocky Linux 9 / RHEL 9 / AlmaLinux 9.
#
# WHY THE DRIVER LIVES ON THE HOST:
#   The .flatpak sandbox does NOT bundle libDeckLinkAPI.so (proprietary, non-
#   redistributable). The Flatpak manifest reaches the host install read-only via
#   --filesystem=host-os (host /usr appears at /run/host) and a symlink shim in
#   /app/lib/decklink. So: host must have Desktop Video installed, and the four
#   paths below must exist on the host. This script also needs the kernel module
#   + a physical DeckLink card for /dev/blackmagic/* to appear.
#
# PREREQUISITE:
#   1. Download "Desktop Video Linux" from blackmagicdesign.com/support
#      (login required) and extract the tarball. Point this script at the
#      extracted directory (it contains rpm/desktopvideo-*.rpm).
#   2. The host must be a physical/VFIO machine with a DeckLink card for SDI
#      output; on a cardless VM only the enumeration error is expected.
#
# Usage:
#   ./setup_decklink_rocky9.sh [path/to/extracted-desktop-video-linux]
# ==============================================================================
set -euo pipefail

GREEN="\033[0;32m"; YELLOW="\033[1;33m"; RED="\033[0;31m"; NC="\033[0m"
info() { echo -e "${GREEN}==>${NC} $*"; }
warn() { echo -e "${YELLOW}!!${NC} $*"; }
fail() { echo -e "${RED}xx${NC} $*" >&2; exit 1; }

APP_ID="com.loaderflow.studio"
ENG="/app/share/loaderflow/native/decklink/decklink_output_engine"

# The four host paths the Flatpak symlink shim expects (manifest §decklink-engine).
HOST_PATHS=(
    "/usr/lib64/libDeckLinkAPI.so"
    "/usr/lib64/libDeckLinkPreviewAPI.so"
    "/usr/lib64/blackmagic/DesktopVideo/libc++.so.1"
    "/usr/lib64/blackmagic/DesktopVideo/libc++abi.so.1"
)

# 1. Platform check -------------------------------------------------------------
[[ -f /etc/os-release ]] && . /etc/os-release
if [[ "${ID_LIKE:-}" != *rhel* && "${ID:-}" != "rocky" && "${ID:-}" != "rhel" && "${ID:-}" != "almalinux" ]]; then
    warn "This script targets RHEL 9 compatible systems (Rocky/Alma/CentOS)."
    warn "Detected: ${NAME:-unknown} ${VERSION_ID:-}"
fi

if ! rpm -q epel-release >/dev/null 2>&1; then
    warn "EPEL is recommended for kernel build deps (DKMS). Install with:"
    warn "    sudo dnf install -y epel-release"
    warn "    sudo dnf config-manager --set-enabled crb"
fi

# 2. Already installed? ---------------------------------------------------------
found=0
for p in "${HOST_PATHS[@]}"; do
    [[ -e "$p" ]] && found=$((found + 1))
done
if (( found == ${#HOST_PATHS[@]} )); then
    info "Desktop Video already installed (all $found/$found expected paths present)."
    SKIP_INSTALL=1
else
    warn "Found $found/${#HOST_PATHS[@]} expected Desktop Video library paths."
    if (( found > 0 )); then
        warn "Partial install detected — installing RPMs will refresh the missing files."
    fi
    SKIP_INSTALL=0
fi

# 3. Install from the tarball / extracted directory -----------------------------
DRIVER_INPUT="${1:-$HOME/Downloads/Blackmagic_Desktop_Video_Linux_15.2.tar}"
TMP_EXTRACT=""
trap '[[ -n "$TMP_EXTRACT" ]] && rm -rf "$TMP_EXTRACT"' EXIT
if (( ! SKIP_INSTALL )); then
    if [[ -z "${1:-}" ]]; then
        warn "No driver path given; defaulting to: $DRIVER_INPUT"
    fi

    if [[ -d "$DRIVER_INPUT" ]]; then
        DRIVER_DIR="$DRIVER_INPUT"
    elif [[ -f "$DRIVER_INPUT" ]]; then
        # Accept .tar / .tar.gz / .tgz; extract to a temp dir we clean up after.
        case "$DRIVER_INPUT" in
            *.tar.gz|*.tgz) tar_opts=(-xzf) ;;
            *.tar)         tar_opts=(-xf) ;;
            *) fail "Unsupported archive: $DRIVER_INPUT (use .tar / .tar.gz / .tgz)" ;;
        esac
        TMP_EXTRACT="$(mktemp -d /tmp/decklink-driver.XXXXXX)"
        info "Extracting $(basename "$DRIVER_INPUT") (this may take a moment)..."
        tar -C "$TMP_EXTRACT" "${tar_opts[@]}" "$DRIVER_INPUT"
        # Re-locate to whichever top-level folder (and path) the archive creates:
        DRIVER_DIR=$(find "$TMP_EXTRACT" -type d -name rpm -print -quit)
        DRIVER_DIR="${DRIVER_DIR%/rpm}"
        [[ -n "$DRIVER_DIR" ]] || DRIVER_DIR="$TMP_EXTRACT"
    else
        fail "Driver input not found: $DRIVER_INPUT
        Download 'Desktop Video Linux' from blackmagicdesign.com/support (login
        required) and pass the .tar (or extracted folder) as an argument."
    fi

    # The rpm/ subfolder holds desktopvideo-*.rpm (+ desktopvideo-gui-*.rpm).
    mapfile -t RPMS < <(find "$DRIVER_DIR" -type f -name 'desktopvideo*.rpm' 2>/dev/null | sort)
    [[ ${#RPMS[@]} -gt 0 ]] || fail "No desktopvideo*.rpm found under $DRIVER_DIR"

    info "Installing:"
    printf '    %s\n' "${RPMS[@]}"

    # DKMS builds the kernel module against the RUNNING kernel. Ensure matching
    # kernel-devel + build tools so the rpm's %post DKMS step succeeds (the host
    # may have newer kernels/headers installed than the one currently running).
    info "Ensuring DKMS build deps for kernel $(uname -r)..."
    sudo dnf install -y "kernel-devel-$(uname -r)" kernel-headers gcc make dkms \
        || warn "kernel-devel-$(uname -r) not available; DKMS build may fail."

    sudo dnf install -y "${RPMS[@]}"

    # Kernel module: Desktop Video ships a DKMS build, which needs kernel-devel
    # matching the running kernel. If modprobe fails, guide the user.
    if modprobe blackmagic_io 2>/dev/null; then
        info "Kernel module 'blackmagic_io' loaded."
    elif command -v dkms >/dev/null 2>&1; then
        warn "Kernel module not yet available. If DKMS failed during rpm install, ensure the"
        warn "matching build deps for kernel $(uname -r) are present:"
        warn "    sudo dnf install -y kernel-devel-$(uname -r) kernel-headers gcc make dkms"
        warn "then: sudo dkms autoinstall && sudo modprobe blackmagic_io"
    fi

    info "Enabling the Desktop Video helper service..."
    if systemctl list-unit-files 2>/dev/null | grep -q 'DesktopVideoHelper'; then
        sudo systemctl enable --now DesktopVideoHelper || warn "service start failed — check 'systemctl status DesktopVideoHelper'"
    else
        warn "No DesktopVideoHelper unit found; continuing."
    fi
fi

# 4. Verify ---------------------------------------------------------------------
info "Verifying host paths (required by the Flatpak symlink shim):"
allok=1
for p in "${HOST_PATHS[@]}"; do
    if [[ -e "$p" ]]; then info "  ok  $p"; else warn "  MISSING  $p"; allok=0; fi
done

if (( ! allok )); then
    warn "Some paths are missing. If Desktop Video installed under /usr/lib (not /usr/lib64):"
    warn "    sudo ln -sf /usr/lib/libDeckLinkAPI.so /usr/lib64/libDeckLinkAPI.so"
    warn "    sudo ln -sf /usr/lib/libDeckLinkPreviewAPI.so /usr/lib64/libDeckLinkPreviewAPI.so"
    warn "If the paths differ in any other way, edit the four 'ln -sf' lines in"
    warn "flatpak/com.loaderflow.studio.yml and rebuild the bundle."
fi

if [[ -e /usr/lib64/libDeckLinkAPI.so ]]; then
    info "Flatpak installs the shim automatically at build time; bundle updates:"
    echo "    ./flatpak/install_rocky9.sh"
fi

# 5. Card / device --------------------------------------------------------------
cards=$(ls /dev/blackmagic 2>/dev/null | wc -l)
if (( cards > 0 )); then
    info "DeckLink devices: $((cards)) node(s) under /dev/blackmagic."
else
    warn "No /dev/blackmagic nodes. This is normal on a cardless VM; on real"
    warn "hardware check the driver/kernel support and reboot."
fi

# 6. Enumeration inside the sandbox ---------------------------------------------
if command -v flatpak >/dev/null 2>&1 && flatpak info "$APP_ID" >/dev/null 2>&1; then
    info "Enumerating DeckLink devices from inside the Flatpak sandbox:"
    set +e
    flatpak run --command="$ENG" "$APP_ID" --list
    rc=$?
    set -e
    if (( rc != 0 )); then
        warn "Engine --list failed (rc=$rc). Expected on cardless hosts; on real hardware"
        warn "re-run after confirming the four host paths above and a reboot."
    else
        info "DeckLink enumeration OK — SDI output should work."
    fi
else
    warn "Flatpak app not installed yet; run ./flatpak/install_rocky9.sh first."
fi

echo
info "Done. Quick SDI self-test (2s color bars on output 0, 1080p25):"
echo "    flatpak run --command=$ENG $APP_ID --test 0 1080p25"
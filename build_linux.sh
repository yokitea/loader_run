#!/usr/bin/env bash
# ==============================================================================
# LoaderFlow — Universal Linux Build & Packaging Pipeline (Tauri 2 + Rust Core)
# Supports (native): Nobara 4.4, Fedora 39/40/41, Ubuntu Studio, Debian, Arch
#   (requires webkit2gtk-4.1 and glibc >= 2.35)
# Rocky Linux 9 / RHEL 9 / AlmaLinux 9: use the Flatpak build instead of this script —
#   they ship webkit2gtk-4.0 and glibc 2.34, so the native build/AppImage cannot run there.
#   See: flatpak/com.loaderflow.studio.yml and implementation_plan_flatpak_rocky9.md
# Editions: LoaderFlow Studio (Default) & LoaderFlow Pro
# Output Formats: AppImage, .deb, .rpm
# ==============================================================================

set -e

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

# Text styles
BOLD="\033[1m"
GREEN="\033[0;32m"
BLUE="\033[0;34m"
YELLOW="\033[1;33m"
RED="\033[0;31m"
NC="\033[0m"

EDITION="STUDIO"
TARGET_BUNDLES="all"
MODE="build"

# Parse CLI arguments
for arg in "$@"; do
    case "$arg" in
        --studio)
            EDITION="STUDIO"
            ;;
        --pro)
            EDITION="PRO"
            ;;
        --appimage)
            TARGET_BUNDLES="appimage"
            ;;
        --deb)
            TARGET_BUNDLES="deb"
            ;;
        --rpm)
            TARGET_BUNDLES="rpm"
            ;;
        --flatpak)
            TARGET_BUNDLES="flatpak"
            ;;
        --all)
            TARGET_BUNDLES="all"
            ;;
        --dev)
            MODE="dev"
            ;;
        -h|--help)
            echo -e "${BOLD}LoaderFlow Linux Build Pipeline${NC}"
            echo "Usage: ./build_linux.sh [options]"
            echo ""
            echo "Options:"
            echo "  --studio          Build LoaderFlow Studio (Default - Flagship DIT & Live Grade Suite)"
            echo "  --pro             Build LoaderFlow Pro (Field Ingest & Checksum Offloader)"
            echo "  --appimage        Generate standalone Linux AppImage only"
            echo "  --deb             Generate Debian/Ubuntu .deb package only"
            echo "  --rpm             Generate .rpm package only (native hosts with webkit2gtk-4.1: Fedora 39+, NOT Rocky 9)"
            echo "  --flatpak         Build the Flatpak bundle for enterprise Linux (Rocky/RHEL/Alma 9)"
            echo "  --all             Generate all supported packages (AppImage, deb, rpm) [Default]"
            echo "  --dev             Start development mode (live reload)"
            echo "  -h, --help        Show this help message"
            exit 0
            ;;
        *)
            echo -e "${YELLOW}Unknown option: $arg (ignoring)${NC}"
            ;;
    esac
done

export LOADERFLOW_EDITION="$EDITION"
export WEBKIT_FORCE_COMPOSITING_MODE=1
export WEBKIT_GST_DMABUF_SINK_DISABLED=1
export __NV_DISABLE_EXPLICIT_SYNC=1

echo -e "${BLUE}================================================================${NC}"
echo -e "${BOLD} LoaderFlow Linux Build Pipeline (Tauri 2 + Rust + DeckLink SDI) ${NC}"
echo -e " Edition: ${GREEN}${EDITION}${NC} | Target: ${YELLOW}${TARGET_BUNDLES}${NC} | Mode: ${BLUE}${MODE}${NC}"
echo -e "${BLUE}================================================================${NC}"
echo ""

# ------------------------------------------------------------------------------
# 1. Distro Detection & Dependency Check
# ------------------------------------------------------------------------------
echo -e "${BOLD}[1/7] Detecting Linux Distribution & Environment...${NC}"

DISTRO="unknown"
if [ -f /etc/os-release ]; then
    . /etc/os-release
    DISTRO="$ID"
fi

echo "  -> Detected OS: $DISTRO ($NAME $VERSION_ID)"

check_cmd() {
    command -v "$1" >/dev/null 2>&1
}

MISSING_DEPS=()

if ! check_cmd "python3"; then MISSING_DEPS+=("python3"); fi
if ! check_cmd "node"; then MISSING_DEPS+=("nodejs"); fi
if ! check_cmd "npm"; then MISSING_DEPS+=("npm"); fi
if ! check_cmd "cargo"; then MISSING_DEPS+=("rust/cargo"); fi
if ! check_cmd "g++" && ! check_cmd "clang++"; then MISSING_DEPS+=("g++"); fi
if ! check_cmd "make"; then MISSING_DEPS+=("make"); fi

if [ ${#MISSING_DEPS[@]} -gt 0 ]; then
    echo -e "\n${YELLOW}Missing required tools:${NC} ${MISSING_DEPS[*]}"
    echo -e "${BOLD}Please install the prerequisites for your distribution:${NC}\n"

    case "$DISTRO" in
        nobara|fedora)
            echo -e "  ${GREEN}sudo dnf install -y gcc gcc-c++ make pkgconf-pkg-config \\"
            echo -e "      webkit2gtk4.1-devel gtk3-devel alsa-lib-devel openssl-devel \\"
            echo -e "      libappindicator-gtk3-devel python3-devel python3-pip nodejs npm${NC}"
            ;;
        rocky|rhel|centos|almalinux)
            echo -e "  ${YELLOW}Rocky/RHEL/AlmaLinux 9 only provide webkit2gtk-4.0 and glibc 2.34,"
            echo -e "  so the native Tauri build cannot run there. Use the Flatpak instead:${NC}"
            echo -e "  ${GREEN}flatpak-builder --user --install --force-clean build-dir flatpak/com.loaderflow.studio.yml${NC}"
            ;;
        ubuntu|debian|pop|linuxmint)
            echo -e "  ${GREEN}sudo apt update && sudo apt install -y build-essential pkg-config \\"
            echo -e "      libwebkit2gtk-4.1-dev libgtk-3-dev libasound2-dev libssl-dev \\"
            echo -e "      libayatana-appindicator3-dev python3-venv python3-pip python3-dev nodejs npm${NC}"
            ;;
        arch|manjaro|endeavouros)
            echo -e "  ${GREEN}sudo pacman -S --needed base-devel webkit2gtk-4.1 gtk3 alsa-lib \\"
            echo -e "      openssl libappindicator-gtk3 python python-pip nodejs npm${NC}"
            ;;
        *)
            echo -e "  Please install C++ compiler, WebKit2GTK 4.1 dev, GTK 3 dev, ALSA dev, Python 3, and Node.js."
            ;;
    esac

    if ! check_cmd "cargo"; then
        echo -e "\n${YELLOW}Rust is required for Tauri 2.${NC} Install via:"
        echo -e "  ${GREEN}curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh${NC}"
        echo -e "  ${GREEN}source \$HOME/.cargo/env${NC}"
    fi

    echo ""
    read -p "Press [Enter] to try proceeding anyway, or Ctrl+C to exit and install prerequisites..." _
fi

# Ensure Rust environment is loaded if installed in ~/.cargo
if [ -f "$HOME/.cargo/env" ]; then
    # shellcheck disable=SC1091
    source "$HOME/.cargo/env"
fi

# ------------------------------------------------------------------------------
# 2. Compile Native DeckLink Output Engine (Linux SDI Bridge)
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[2/7] Compiling Native Linux DeckLink Playout Engine...${NC}"
mkdir -p src-tauri/bin

if [ -f native/decklink/Makefile ]; then
    echo "  -> Running make in native/decklink..."
    make -C native/decklink clean || true
    make -C native/decklink all
    
    # Ensure binary target triple is present for Tauri 2 externalBin bundler
    if [ -f native/decklink/decklink_output_engine ]; then
        cp -f native/decklink/decklink_output_engine src-tauri/bin/decklink_output_engine
        cp -f native/decklink/decklink_output_engine src-tauri/bin/decklink_output_engine_linux
        cp -f native/decklink/decklink_output_engine src-tauri/bin/decklink_output_engine-x86_64-unknown-linux-gnu
        chmod +x src-tauri/bin/decklink_output_engine*
        echo -e "  ${GREEN}✓ DeckLink Linux Engine built successfully.${NC}"
    else
        echo -e "  ${RED}Warning: native/decklink/decklink_output_engine binary was not produced.${NC}"
    fi
else
    echo "  -> Checking existing precompiled DeckLink Linux binary..."
    if [ -f src-tauri/bin/decklink_output_engine_linux ]; then
        cp -f src-tauri/bin/decklink_output_engine_linux src-tauri/bin/decklink_output_engine-x86_64-unknown-linux-gnu
        cp -f src-tauri/bin/decklink_output_engine_linux src-tauri/bin/decklink_output_engine
        chmod +x src-tauri/bin/decklink_output_engine*
        echo -e "  ${GREEN}✓ Using precompiled DeckLink Linux engine.${NC}"
    fi
fi

# ------------------------------------------------------------------------------
# 3. Setup Linux Static FFmpeg & ffprobe
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[3/7] Verifying FFmpeg Binaries for Linux...${NC}"
mkdir -p bin

FFMPEG_OK=false
if [ -x "bin/ffmpeg" ]; then
    if bin/ffmpeg -version >/dev/null 2>&1; then
        FFMPEG_OK=true
        echo -e "  ${GREEN}✓ Valid local bin/ffmpeg found.${NC}"
    fi
fi

if [ "$FFMPEG_OK" = false ] && [ -x "ffmpeg/bin/ffmpeg" ]; then
    if ffmpeg/bin/ffmpeg -version >/dev/null 2>&1; then
        cp -f ffmpeg/bin/ffmpeg bin/ffmpeg
        if [ -x "ffmpeg/bin/ffprobe" ]; then
            cp -f ffmpeg/bin/ffprobe bin/ffprobe
        fi
        chmod +x bin/ffmpeg*
        FFMPEG_OK=true
        echo -e "  ${GREEN}✓ Copied valid ffmpeg from ffmpeg/bin/.${NC}"
    fi
fi

if [ "$FFMPEG_OK" = false ]; then
    echo "  -> Downloading static FFmpeg binary for Linux x86_64..."
    FFMPEG_URL="https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-linux-x64.gz"
    curl -fsSL -o /tmp/ffmpeg-linux-x64.gz "$FFMPEG_URL"
    gzip -d -c /tmp/ffmpeg-linux-x64.gz > bin/ffmpeg
    chmod +x bin/ffmpeg
    rm -f /tmp/ffmpeg-linux-x64.gz
    echo -e "  ${GREEN}✓ Downloaded and installed bin/ffmpeg.${NC}"
fi

# Verify ffprobe
if [ ! -x "bin/ffprobe" ]; then
    if command -v ffprobe >/dev/null 2>&1; then
        cp "$(command -v ffprobe)" bin/ffprobe
        chmod +x bin/ffprobe
    else
        # Symlink or fallback to ffmpeg if not separate
        ln -sf ffmpeg bin/ffprobe || true
    fi
fi

# ------------------------------------------------------------------------------
# 4. Setup Python Virtual Environment (.venv_linux)
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[4/7] Setting up Python Environment (.venv_linux)...${NC}"

VENV_PATH=".venv_linux"
if [ ! -d "$VENV_PATH" ]; then
    if python3 -m venv .venv_linux 2>/dev/null; then
        VENV_PATH=".venv_linux"
    else
        VENV_PATH="$HOME/.local/share/loaderflow/venv_linux"
        mkdir -p "$HOME/.local/share/loaderflow"
        if [ ! -d "$VENV_PATH" ]; then
            echo "  -> Creating virtual environment at $VENV_PATH..."
            python3 -m venv "$VENV_PATH"
        fi
    fi
fi

# Activate environment
# shellcheck disable=SC1091
source "$VENV_PATH/bin/activate"
pip install --upgrade pip --quiet

if [ -f requirements.txt ]; then
    echo "  -> Installing Python backend dependencies from requirements.txt..."
    pip install -r requirements.txt --quiet
    echo -e "  ${GREEN}✓ Python dependencies ready.${NC}"
fi

# ------------------------------------------------------------------------------
# 5. Build Frontend (React + Vite + WebGL Viewport)
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[5/7] Building Frontend Assets (Vite)...${NC}"

if [ ! -d "node_modules" ]; then
    echo "  -> Installing root npm dependencies..."
    npm install --quiet
fi

if [ ! -d "frontend/node_modules" ]; then
    echo "  -> Installing frontend npm dependencies..."
    npm --prefix frontend install --quiet
fi

echo "  -> Compiling Vite production bundle..."
npm --prefix frontend run build
echo -e "  ${GREEN}✓ Frontend assets compiled to frontend/dist.${NC}"

# ------------------------------------------------------------------------------
# 6. Build or Launch via Tauri
# ------------------------------------------------------------------------------
if [ "$MODE" = "dev" ]; then
    echo -e "\n${BOLD}[6/7] Launching LoaderFlow in Development Mode...${NC}"
    if [ "$EDITION" = "PRO" ]; then
        npm run dev:pro
    else
        npm run dev:studio
    fi
    exit 0
fi

# Flatpak: the enterprise-Linux bundle. Rocky/RHEL/Alma 9 ship webkit2gtk-4.0 +
# glibc 2.34, which the native Tauri build and any AppImage cannot satisfy. The
# Flatpak runtime supplies webkit2gtk-4.1, glib, GTK 3 and GStreamer instead.
# See flatpak/com.loaderflow.studio.yml for the manifest.
if [ "$TARGET_BUNDLES" = "flatpak" ]; then
    echo -e "\n${BOLD}[6/7] Building Flatpak bundle (enterprise Linux: Rocky/RHEL/Alma 9)...${NC}"
    if ! check_cmd "flatpak-builder"; then
        echo -e "${RED}flatpak-builder is required.${NC}"
        echo "  Fedora/Rocky: sudo dnf install -y flatpak-builder"
        echo "  Ubuntu/Debian: sudo apt install -y flatpak-builder"
        echo "  Arch: sudo pacman -S --needed flatpak-builder"
        exit 1
    fi
    flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
    echo -e "  ${BLUE}(first build downloads the GNOME runtime + SDK, be patient)${NC}"
    flatpak install -y flathub \
        org.gnome.Platform//50 \
        org.gnome.Sdk//50 \
        org.freedesktop.Sdk.Extension.rust-stable//25.08 \
        org.freedesktop.Sdk.Extension.node20//25.08

    echo -e "  ${BLUE}-> flatpak-builder building com.loaderflow.studio...${NC}"
    flatpak-builder --user --force-clean build-dir flatpak/com.loaderflow.studio.yml

    mkdir -p dist
    echo -e "  ${BLUE}-> creating dist/LoaderFlow-Studio-x86_64.flatpak...${NC}"
    flatpak build-bundle --arch=x86_64 ~/.local/share/flatpak/repo \
        dist/LoaderFlow-Studio-x86_64.flatpak com.loaderflow.studio master

    echo ""
    echo -e "${GREEN}================================================================${NC}"
    echo -e "${BOLD}${GREEN} ✓ FLATPAK BUILD COMPLETE!${NC}"
    echo -e "${GREEN}================================================================${NC}"
    echo -e "  Bundle: ${BLUE}dist/LoaderFlow-Studio-x86_64.flatpak${NC}"
    echo -e "  Install on Rocky 9 / RHEL 9 / Alma 9:"
    echo -e "      ${BLUE}./flatpak/install_rocky9.sh${NC}"
    echo ""
    exit 0
fi

echo -e "\n${BOLD}[6/7] Compiling & Packaging Tauri Application (${EDITION})...${NC}"

# Ensure multi-size icons exist for Linux bundler
if [ ! -f "src-tauri/icons/128x128.png" ] || [ ! -f "src-tauri/icons/32x32.png" ]; then
    echo "  -> Generating multi-resolution Linux application icons..."
    npx tauri icon src-tauri/icons/icon.png || true
fi

# Execute Tauri bundle build
if [ "$TARGET_BUNDLES" = "all" ]; then
    if [ "$EDITION" = "PRO" ]; then
        npm run build:pro
    else
        npm run build:studio
    fi
else
    if [ "$EDITION" = "PRO" ]; then
        cross-env LOADERFLOW_EDITION=PRO LOADERFLOW_PRO_BUILD=1 npx tauri build --bundles "$TARGET_BUNDLES" --features pro --config '{"productName":"LoaderFlow Pro","identifier":"com.loaderflow.pro"}'
    else
        cross-env LOADERFLOW_EDITION=STUDIO npx tauri build --bundles "$TARGET_BUNDLES"
    fi
fi

# ------------------------------------------------------------------------------
# 7. Collect & Stage Artifacts in dist/
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[7/7] Staging Distribution Packages in dist/...${NC}"
mkdir -p dist

BUNDLE_DIR="src-tauri/target/release/bundle"

if [ -d "$BUNDLE_DIR" ]; then
    # AppImage
    if [ -d "$BUNDLE_DIR/appimage" ]; then
        find "$BUNDLE_DIR/appimage" -name "*.AppImage" -exec cp -f {} dist/ \;
    fi
    # Debian (.deb)
    if [ -d "$BUNDLE_DIR/deb" ]; then
        find "$BUNDLE_DIR/deb" -name "*.deb" -exec cp -f {} dist/ \;
    fi
    # RPM (.rpm)
    if [ -d "$BUNDLE_DIR/rpm" ]; then
        find "$BUNDLE_DIR/rpm" -name "*.rpm" -exec cp -f {} dist/ \;
    fi
fi

# Ensure AppImages are executable
find dist/ -type f -name "*.AppImage" -exec chmod 755 {} \; 2>/dev/null || true

echo ""
echo -e "${GREEN}================================================================${NC}"
echo -e "${BOLD}${GREEN} ✓ BUILD COMPLETE! Artifacts available in 'dist/':${NC}"
echo -e "${GREEN}================================================================${NC}"

ls -lh dist/ | grep -E '\.(AppImage|deb|rpm)$' || echo "  (Check src-tauri/target/release/ for binaries)"

echo ""
echo -e "${BOLD}Quick Run:${NC}"
if [ "$DISTRO" = "rocky" ] || [ "$DISTRO" = "rhel" ] || [ "$DISTRO" = "centos" ] || [ "$DISTRO" = "almalinux" ]; then
    echo -e "  ${YELLOW}On Rocky/RHEL/Alma 9 the native AppImage/rpm cannot run${NC}"
    echo -e "  ${YELLOW}(webkit2gtk-4.0 + glibc 2.34). Use the Flatpak bundle instead:${NC}"
    echo -e "      ${BLUE}./flatpak/install_rocky9.sh${NC}"
    echo -e "  or build it with: ${BLUE}./build_linux.sh --flatpak${NC}"
else
    APPIMAGE_BIN=$(find dist/ -maxdepth 1 -name "*.AppImage" | head -n 1)
    if [ -n "$APPIMAGE_BIN" ]; then
        echo -e "  ${BLUE}./$APPIMAGE_BIN${NC}"
    fi
fi
echo ""

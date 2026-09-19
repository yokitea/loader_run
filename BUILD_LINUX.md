# LoaderFlow — Linux Build & Deployment Guide (Tauri 2 + Rust)

> Panduan komprehensif untuk menjalankan dan mem-package **LoaderFlow Studio** & **LoaderFlow Pro** di lingkungan Linux.  
> Telah diuji dan dioptimalkan khusus untuk:  
> - **Nobara Linux 4.4** (Fedora-based creative & gaming distro)  
> - **Fedora 39 / 40 / 41** (Workstation & Silverblue)  
> - **Rocky Linux 9 / RHEL 9 / AlmaLinux 9**  
> - **Ubuntu Studio 22.04 / 24.04 LTS & Debian 12**  
> - **Arch Linux & Manjaro**

---

## 1. Prasyarat Sistem & Dependensi

Buka terminal dan jalankan perintah instalasi dependensi sesuai distribusi Linux yang Anda gunakan:

### A. Nobara 4.4 / Fedora 39 / 40 / 41
```bash
sudo dnf install -y \
    gcc gcc-c++ make pkgconf-pkg-config \
    webkit2gtk4.1-devel gtk3-devel alsa-lib-devel \
    openssl-devel libappindicator-gtk3-devel \
    python3-devel python3-pip \
    nodejs npm
```

### B. Rocky Linux 9 / RHEL 9 / AlmaLinux 9
```bash
sudo dnf install -y epel-release
sudo dnf config-manager --set-enabled crb
sudo dnf install -y \
    gcc gcc-c++ make pkgconf-pkg-config \
    webkit2gtk4.1-devel gtk3-devel alsa-lib-devel \
    openssl-devel libappindicator-gtk3-devel \
    python3-devel python3-pip \
    nodejs npm
```

### C. Ubuntu Studio 22.04 / 24.04 / Ubuntu / Debian 12
```bash
sudo apt update && sudo apt install -y \
    build-essential pkg-config \
    libwebkit2gtk-4.1-dev libgtk-3-dev libasound2-dev \
    libssl-dev libayatana-appindicator3-dev \
    python3-venv python3-pip python3-dev \
    nodejs npm
```

### D. Arch Linux / Manjaro
```bash
sudo pacman -S --needed \
    base-devel webkit2gtk-4.1 gtk3 alsa-lib \
    openssl libappindicator-gtk3 \
    python python-pip nodejs npm
```

---

## 2. Instalasi Rust (Tauri 2 Engine)

Jika sistem belum memiliki Rust / Cargo:
```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
source $HOME/.cargo/env
```

---

## 3. Blackmagic DeckLink Driver (Linux Desktop Video SDK)

Untuk mengaktifkan SDI playout via kartu Blackmagic DeckLink (DeckLink Mini Monitor 4K, 8K Pro, Duo 2, Quad 2, Studio 4K):
1. Download dan pasang **Desktop Video Linux** dari situs resmi Blackmagic Design (versi 12.8+ atau 14.x).
2. Install driver kernel & service:
   - Fedora/Nobara/Rocky: `sudo dnf install desktopvideo-*.rpm desktopvideo-gui-*.rpm`
   - Ubuntu/Debian: `sudo dpkg -i desktopvideo_*.deb desktopvideo-gui_*.deb`
3. Pastikan service DeckLink berjalan:
   ```bash
   sudo systemctl status DesktopVideoHelper
   ```
4. Cek perangkat yang terhubung:
   ```bash
   BlackmagicDesktopVideoCheck
   ```

---

## 4. Build Otomatis 1-Klik (`build_linux.sh`)

LoaderFlow menyertakan script build terpadu yang secara otomatis mengurus:
- Kompilasi native C++ DeckLink output engine (`native/decklink`)
- Download static Linux FFmpeg 6.1+ ke `bin/`
- Isolasi virtual environment Python (`.venv_linux`) & install `requirements.txt`
- Kompilasi frontend Vite (React + WebGL Viewport)
- Packaging ke format **AppImage**, **.deb**, dan **.rpm**

### A. Build LoaderFlow Studio (Default — Flagship NLE & DIT Suite)
```bash
chmod +x build_linux.sh
./build_linux.sh
```

### B. Build LoaderFlow Pro (Field Ingest & Checksum Suite)
```bash
./build_linux.sh --pro
```

### C. Build Format Tertentu Saja
```bash
# Hanya AppImage (universal untuk semua distro)
./build_linux.sh --appimage

# Hanya paket Debian (.deb)
./build_linux.sh --deb

# Hanya paket RPM (.rpm untuk Fedora / Nobara / Rocky)
./build_linux.sh --rpm
```

### D. Menjalankan dalam Development Mode (Live Reload)
```bash
./build_linux.sh --dev
```

Hasil build tersimpan rapi di direktori `dist/`:
- `dist/LoaderFlow-Studio-x86_64.AppImage` (atau `LoaderFlow-Pro-x86_64.AppImage`)
- `dist/loaderflow-studio_1.2.0_amd64.deb`
- `dist/loaderflow-studio-1.2.0-1.x86_64.rpm`

---

## 5. Menjalankan AppImage

File AppImage bersifat portabel tanpa perlu instalasi sistem:
```bash
chmod +x dist/LoaderFlow-Studio-x86_64.AppImage
./dist/LoaderFlow-Studio-x86_64.AppImage
```

> **Tip Integrasi Desktop (Opsional):**  
> Gunakan [Geary/AppImageLauncher](https://github.com/TheAssassin/AppImageLauncher) jika ingin AppImage otomatis terdaftar di menu aplikasi / launcher GNOME / KDE Anda dengan ikon LoaderFlow.

# LoaderFlow — Build & Run Guide for Rocky Linux 9

> Panduan ini berlaku untuk **Rocky Linux 9** (RHEL 9 compatible).  
> Semua perintah dijalankan sebagai user biasa (non-root), kecuali bagian instalasi dependensi sistem yang butuh `sudo`.

---

## Prasyarat Sistem

### 1. Update sistem dan aktifkan repo EPEL + CRB

```bash
sudo dnf update -y
sudo dnf install -y epel-release
sudo dnf config-manager --set-enabled crb
```

### 2. Install dependensi sistem

```bash
sudo dnf install -y \
    python3 python3-pip python3-devel python3-tkinter \
    nodejs npm \
    cairo-devel pkg-config pkgconf-pkg-config \
    gobject-introspection-devel \
    gtk3-devel \
    webkit2gtk3-devel \
    glib2-devel \
    libffi-devel \
    git \
    gcc gcc-c++ make \
    xorg-x11-server-Xvfb \
    bzip2 tar
```

> **Catatan:** `webkit2gtk3-devel` dibutuhkan oleh `pywebview` untuk menampilkan UI berbasis webview di Linux.  
> `xorg-x11-server-Xvfb` dibutuhkan kalau mau run *headless* (tanpa display fisik, misalnya di server).

---

## Build LoaderFlow

### Langkah 1: Clone repository

```bash
git clone https://github.com/yokitea/loader_run.git
cd loader_run
```

### Langkah 2: Buat virtual environment Python

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Langkah 3: Jalankan build script

```bash
chmod +x build_linux.sh
./build_linux.sh
```

Script ini akan otomatis:
1. Download **FFmpeg** static binary untuk Linux x86_64
2. Build **frontend** Vite (Node.js)
3. Install semua **Python dependencies** dari `requirements.txt`
4. Install **PyInstaller** dan package app menjadi satu binary
5. (Opsional) Buat **AppImage** jika `appimagetool` tersedia

Hasil build ada di folder `dist/`:
- `dist/LoaderFlow-Linux-x86_64.AppImage` — jika AppImage berhasil dibuat
- `dist/LoaderFlow` — binary langsung (fallback)

---

## Menjalankan LoaderFlow

### Opsi A: Langsung dari source (Development / Testing)

```bash
source .venv/bin/activate
python3 start_app.py
```

### Opsi B: Dari binary hasil build

```bash
./dist/LoaderFlow
```

### Opsi C: Headless (Server tanpa display, pakai Xvfb)

Kalau Rocky Linux dipakai di server tanpa monitor (misalnya VMware/Docker), perlu *virtual display*:

```bash
# Install Xvfb kalau belum ada
sudo dnf install -y xorg-x11-server-Xvfb

# Jalankan LoaderFlow dengan virtual display
Xvfb :99 -screen 0 1280x800x24 &
export DISPLAY=:99
./dist/LoaderFlow
```

Atau bisa pakai wrapper script:

```bash
DISPLAY=:99 xvfb-run -a ./dist/LoaderFlow
```

---

## Akses UI LoaderFlow

LoaderFlow berjalan sebagai **web app lokal** via FastAPI + pywebview.  
Kalau webview tidak bisa muncul (server headless), akses langsung dari browser:

```
http://localhost:7654
```

> Port default adalah **7654**. Pastikan firewall mengizinkannya jika akses dari mesin lain:
> ```bash
> sudo firewall-cmd --add-port=7654/tcp --permanent
> sudo firewall-cmd --reload
> ```

---

## Troubleshooting

### Error: `No module named '_tkinter'`

```bash
sudo dnf install -y python3-tkinter
```

### Error: `webkit2gtk` not found / webview gagal loading

```bash
sudo dnf install -y webkit2gtk3 webkit2gtk3-devel
```

Kalau repo tidak punya `webkit2gtk3`, coba:
```bash
sudo dnf install -y webkitgtk4 webkitgtk4-devel
```

### Error: `npm: command not found`

```bash
sudo dnf install -y nodejs npm
```

Kalau versi Node terlalu lama, install via NodeSource:
```bash
curl -fsSL https://rpm.nodesource.com/setup_20.x | sudo bash -
sudo dnf install -y nodejs
```

### Error: `Failed to build AppImage` / `FUSE not available`

AppImage butuh FUSE. Di Rocky Linux 9 yang dijalankan di container/VM:

```bash
sudo dnf install -y fuse
sudo modprobe fuse
```

Atau gunakan flag `APPIMAGE_EXTRACT_AND_RUN=1` (sudah di-set otomatis di `build.py`).

### Error: `GLib-GIO-ERROR: No GSettings schemas` saat pywebview launch

```bash
sudo dnf install -y glib2 gsettings-desktop-schemas
```

### Error: Playback Video Proxy (ProRes/DNxHR) Blank/Hitam di Linux

Berbeda dengan Mac (AVFoundation), browser engine bawaan Linux (WebKitGTK) tidak bisa membaca ProRes secara native secara default. Agar proxy ProRes bisa di-play mulus tanpa perlu file ganda (_web.mp4), install GStreamer LibAV:

```bash
sudo dnf install -y gstreamer1-plugin-libav
```
---

## Catatan Penting untuk Rocky Linux

| Item | Keterangan |
|---|---|
| **PyWebView backend** | Gunakan GTK + WebKit2GTK. Di Rocky 9, pastikan `webkit2gtk3` versi >= 2.36 |
| **GPU Acceleration** | Tersedia jika ada GPU + driver. Untuk VM/server, FFmpeg fallback ke software encoding (`libx264`) otomatis |
| **exFAT drive** | Install `fuse-exfat` atau `exfatprogs` jika project folder ada di drive exFAT |
| **SELinux** | Kalau ada permission error aneh, cek dengan `sudo getenforce`. Bisa sementara set ke Permissive: `sudo setenforce 0` |

---

*Dokumen ini dibuat untuk LoaderFlow versi terbaru (main branch).*

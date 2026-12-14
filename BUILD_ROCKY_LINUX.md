# LoaderFlow — Build & Run Guide for Rocky Linux 9

> **Naming note (Dec 2026):** Linux is paused and this guide still uses pre-2.0 "Studio/Pro"
> names. The current products are **LoaderFlow (CORE)** and **LoaderFlow Pro**. The 2.0.0
> release targets macOS & Windows.

> **Status: Flatpak is the ONLY supported distribution path for Rocky Linux 9 / RHEL 9 / AlmaLinux 9.**
>
> Rocky 9 ships `webkit2gtk-4.0` + `glibc 2.34`, while the current LoaderFlow stack
> (Tauri v2 + Rust) requires `webkit2gtk-4.1` + newer glib. That means:
> - a **native build on Rocky** cannot work (no `webkit2gtk4.1-devel` package), and
> - an **AppImage built elsewhere cannot run** (AppImage does not bundle glibc,
>   and the host lacks webkit2gtk-4.1).
>
> The Flatpak runtime (`org.gnome.Platform//50`) supplies glibc, webkit2gtk-4.1, GTK 3
> and GStreamer, so the bundle runs on Rocky 9 **without touching the host libraries**.
>
> Background & design decisions: `implementation_plan_flatpak_rocky9.md`.
> Manifes: `flatpak/com.loaderflow.studio.yml`. Installer: `flatpak/install_rocky9.sh`.

> ✅ **Terverifikasi di hardware nyata (Rocky Linux 9.8, 22 Sep 2026):** host driver
> Desktop Video 15.2a1 + 2× DeckLink Quad 2 → 8 device ter-enumerate dari dalam sandbox,
> dan `engine --test 0 1080p25` menghasilkan color bars di SDI (`{"status": "ok"}`).

---

## 1. Instalasi (pengguna akhir — bundle siap pakai)

Prerequisites: Rocky Linux 9.x (sudah termasuk Flatpak
`sudo dnf install -y flatpak` kalau belum ada).

```bash
# 1. Tambah Flathub & install runtime GNOME 50 (sekali saja per mesin).
flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install -y flathub org.gnome.Platform//50

# 2. Install bundle LoaderFlow (disertakan, atau hasil CI di dist/).
./flatpak/install_rocky9.sh flatpak/LoaderFlow-Studio-x86_64.flatpak

# 3. Jalankan.
flatpak run com.loaderflow.studio
```

`install_rocky9.sh` otomatis menjalankan smoke test: interpreter Python (dari runtime,
bukan Rocky), resolusi ffmpeg/ffprobe dari bundle, dan enumerasi DeckLink (kalau driver
terpasang).

## 2. Driver DeckLink (Blackmagic Desktop Video) di host

Kartu SDI diakses lewat host — Flatpak **tidak** meng-bundle lib Blackmagic yang
proprietary. Driver Desktop Video (kernel module + userspace API) harus terpasang di host:

```bash
# Bantuan interaktif + verifikasi 4 path yang dibutuhkan manifest:
./flatpak/setup_decklink_rocky9.sh /path/ke/desktop-video-linux-<versi>
```

Yang dicek script: `/usr/lib64/libDeckLinkAPI.so`, `/usr/lib64/libDeckLinkPreviewAPI.so`,
`/usr/lib64/blackmagic/DesktopVideo/libc++.so.1`, `.../libc++abi.so.1`, node `/dev/blackmagic/*`,
lalu `engine --list` dari dalam sandbox. Kalau driver terinstall di `/usr/lib` (bukan `/usr/lib64`),
sesuaikan target symlink di `flatpak/com.loaderflow.studio.yml` lalu rebuild bundle (lihat §3).

> **Catatan kartu:** `/dev/blackmagic/io0..io7` hanya muncul kalau ada kartu fisik (atau
> VFIO pass-through). Di VM tanpa kartu, `engine --list` diharapkan gagal — itu bukan bug.

## 3. Build bundle Flatpak (pengembang)

Bisa dilakukan di mesin mana pun (Fedora/Nobara/Ubuntu — Rocky 9 sekalipun, asalkan
`flatpak-builder` terpasang):

```bash
# One-time prereqs:
sudo dnf install -y flatpak-builder   # Fedora/Rocky
#   sudo apt install -y flatpak-builder   # Ubuntu/Debian

# Build via pipeline (menangani runtime, SDK, lalu membuat dist/*.flatpak):
./build_linux.sh --flatpak

# Atau manual, sesuai manifest:
flatpak-builder --user --force-clean build-dir flatpak/com.loaderflow.studio.yml
flatpak build-bundle --arch=x86_64 ~/.local/share/flatpak/repo \
    dist/LoaderFlow-Studio-x86_64.flatpak com.loaderflow.studio master
```

Hasil: `dist/LoaderFlow-Studio-x86_64.flatpak`. Bawa file ini ke target Rocky 9 dan jalankan §1.
CI juga menghasilkan bundle otomatis lewat `.github/workflows/linux_flatpak.yml`.

## 4. Smoke test & verifikasi di Rocky 9

```bash
# Python & deps dari RUNTIME (bukan Rocky): harus 3.13.x
flatpak run --command=/app/share/loaderflow/venv/bin/python3 com.loaderflow.studio \
    -c "import sys; print(sys.version)"

# ffmpeg/ffprobe dari bundle (statis, full codec)
flatpak run --command=/app/share/loaderflow/venv/bin/python3 com.loaderflow.studio -c \
    "import sys; sys.path.insert(0,'/app/share/loaderflow'); from api.config_manager import get_ffmpeg_path, get_ffprobe_path; print(get_ffmpeg_path()); print(get_ffprobe_path())"

# DeckLink (perlu driver host + kartu)
flatpak run --command=/app/share/loaderflow/native/decklink/decklink_output_engine \
    com.loaderflow.studio --list
flatpak run --command=/app/share/loaderflow/native/decklink/decklink_output_engine \
    com.loaderflow.studio --test 0 1080p25    # 2s color bars, self-terminating
```

Independensi dari host dibuktikan dengan `ldd` di dalam sandbox: lib yang dipakai berasal dari
runtime (`/usr/lib/x86_64-linux-gnu/...`), bukan `/lib64` Rocky.

## 5. Troubleshooting umum (Rocky 9)

| Gejala | Solusi |
|---|---|
| `Desktop Video driver or DeckLinkAPI not found` | Install driver host (§2) — lib di-load dari host, bukan dari sandbox. |
| **Sandbox tidak punya internet** | Manifest sengaja tidak `--share=network` (isolasi). Backend/playback lokal tetap jalan. |
| Media di `/mnt`, `/run/media`, `/home` tidak kebaca | Sudah tercakup `--filesystem=host`; pastikan path-mount terlihat (mis. drive exFAT → `sudo dnf install fuse-exfat`). |
| Izin aneh karena SELinux | `sudo getenforce`; untuk troubleshooting bisa `sudo setenforce 0` sementara. |
| Playback ProRes hitam | Runtime GNOME membawa GStreamer + gst-libav; kalau masih gagal, cek codec di sandbox: `flatpak run --command=sh com.loaderflow.studio -c 'gst-inspect-1.0 libav >/dev/null && echo ok'`. |
| Ingin bantu perbaiki bundle | `./build_linux.sh --flatpak` lalu install ulang bundle lokal. |

## 6. Path lama (legacy — tidak lagi didukung)

Sebelum migrasi ke Tauri v2, LoaderFlow Linux memakai stack PyWebView + `webkit2gtk-4.0`,
yang *kebetulan* bisa jalan di Rocky 9 sebagai AppImage. Build lama seperti itu **tidak lagi
diproduksi** — stack sekarang Tauri v2. Jangan gunakan `build_linux.sh` (tanpa `--flatpak`) atau
AppImage di Rocky 9; semuanya mengarah ke path Flatpak dengan alasan blokir webkit/glibc di atas.

---

*Dokumen ini menyelaraskan BUILD_ROCKY_LINUX.md dengan implementasi Flatpak
(`implementation_plan_flatpak_rocky9.md`) dan pipeline `build_linux.sh --flatpak`.*
# LOADERFLOW — USER GUIDE & OPERATIONAL MANUAL
**Professional On-Set DIT & Data Wrangling Workstation**
*Versi Aplikasi: 2.0 (LoaderFlow CORE) | Dokumentasi Resmi*

---

## 📖 DAFTAR ISI
1. [Mengenal LoaderFlow](#1-mengenal-loaderflow)
2. [Instalasi & Persiapan Sistem](#2-instalasi--persiapan-sistem)
3. [Struktur Folder & Manajemen Proyek](#3-struktur-folder--manajemen-proyek)
4. [Alur Kerja Lapangan (Step-by-Step Workflow)](#4-alur-kerja-lapangan-step-by-step-workflow)
   - [Langkah 1: Setup Proyek & Metadata](#langkah-1-setup-proyek--metadata-tab-1)
   - [Langkah 2: Ingest Media Kamera & Audio](#langkah-2-ingest-media-kamera--audio-tab-1)
   - [Langkah 3: Shoot List & Metadata Tagging](#langkah-3-shoot-list--metadata-tagging-tab-2)
   - [Langkah 4: Still Gallery & 3-Way Look Comparison](#langkah-4-still-gallery--3-way-look-comparison-tab-3)
   - [Langkah 5: Transcode Proxy (FFmpeg & DaVinci Resolve)](#langkah-5-transcode-proxy-tab-4)
   - [Langkah 6: Audio-Video Sync (Timecode & Waveform)](#langkah-6-audio-video-sync)
   - [Langkah 7: Laporan Produksi & Conforming](#langkah-7-laporan-produksi--conforming-tab-5--6)
   - [Langkah 8: Delivery & Handoff Packaging](#langkah-8-delivery--handoff-packaging)
5. [Fitur Mandiri & Tool Pemulihan (Self-Healing)](#5-fitur-mandiri--tool-pemulihan-self-healing)
6. [Daftar Shortcut & Panduan Cepat (Cheatsheet)](#6-daftar-shortcut--panduan-cepat-cheatsheet)

---

## 1. MENGENAL LOADERFLOW

**LoaderFlow** dirancang khusus untuk DIT (*Digital Intermediate Technician*), Data Loader, dan Asisten Editor di industri perfilman, serial drama, dan iklan komersial. 

### Pilar Utama LoaderFlow:
- **Zero Root Pollution**: Seluruh aset terisolasi rapi di folder kanonikal (`ingested_raw/`, `proxies/`, `stills/`, `reports/`).
- **Data Protection & Read-Only Source**: Kartu memori kamera selalu diperlakukan *read-only* dengan verifikasi integritas hash (*xxHash64/MD5 MHL*).
- **Volume-Agnostic**: Proyek dapat dipindah antar SSD eksternal, RAID, maupun Mac/PC tanpa mengalami *Broken Link*.
- **Multi-Camera RAW Pipeline**: Integrasi native SDK untuk **ARRI** (`art-cmd` LogC4/Rec709), **RED** (IPP2 CST), dan **Blackmagic RAW** (BRAW SDK).
- **Dual-Engine Audio Sync**: Sinkronisasi instan berbasis *Timecode Broadcast WAV* serta *FFT Waveform Cross-Correlation*.

---

## 2. INSTALASI & PERSIAPAN SISTEM

### macOS (Apple Native PKG Installer)
1. Buka file **`LoaderFlow_Installer_macOS.dmg`**.
2. Dobel-klik file **`LoaderFlow.pkg`**.
3. Ikuti wizard instalasi standar Apple hingga selesai.
4. *LoaderFlow* akan terpasang di `/Applications/LoaderFlow.app` dan otomatis membersihkan batasan Gatekeeper (*quarantine bypass*) serta mengatur izin akses folder tanpa perlu perintah terminal manual.

### Windows
1. Jalankan installer **`LoaderFlow_Setup.exe`**.
2. Buka LoaderFlow dari Shortcut Desktop atau Start Menu.

---

## 3. STRUKTUR FOLDER & MANAJEMEN PROYEK

Setiap kali Anda membuat proyek baru di LoaderFlow, struktur folder kanonikal berikut akan dibangun secara otomatis di dalam Hardisk/SSD Target Anda:

```
[TARGET_SSD]/
└── [PROJECT_PREFIX]_[PROJECT_NAME]/       <-- Root Proyek (cth: BM_Betmen_Mules)
    ├── metadata.json                      <-- Database Metadata Video & Tagging
    ├── audio_metadata.json                <-- Database Metadata Audio WAV
    ├── ingested_raw/                      <-- RAW Master Kamera (Read-Only)
    │   └── [PREFIX]_[CARD_NAME]/          <-- Folder per Card (cth: BM_ARRI01)
    ├── ingested_audio/                    <-- RAW Audio Master
    │   └── [PREFIX]_[SOUND_ROLL]/         <-- Folder per Sound Roll
    ├── proxies/                           <-- File Video Proxy Transcode
    │   └── [PREFIX]_[CARD_NAME]/[SCENE]/
    ├── stills/                            <-- Frame Stills (LUT1, Log, LUT2, Thumb)
    │   └── [PREFIX]_[CARD_NAME]/[SCENE]/
    └── reports/                           <-- Laporan HTML, PDF, CSV, XML
```

---

## 4. ALUR KERJA LAPANGAN (STEP-BY-STEP WORKFLOW)

### Langkah 1: Setup Proyek & Metadata (Tab 1)
Sebelum menyalin data, atur identitas proyek:
1. **Project Title**: Masukkan judul proyek (contoh: `Betmen Mules`).
2. **Project Code / Prefix**: Tentukan 2–6 huruf kode singkatan proyek (contoh: `BM`). Kode ini otomatis disematkan pada seluruh folder dan aset yang dihasilkan (*BM_Scene_1*, *BM_Take_1*, *BM_ARRI01*).
3. **Project Type**:
   - **Movie / Feature Film**: Format film layar lebar/FTV.
   - **Series / Episodic**: Format serial drama/web series (mengaktifkan manajemen Episode).
4. **Crew & Tech Info**: Masukkan nama Director, DoP, DIT, Sound Recordist, Production House, serta Camera Color Space.

---

### Langkah 2: Ingest Media Kamera & Audio (Tab 1)
1. **Source Card (SRC)**: Klik *Browse* dan arahkan ke kartu memori kamera.
2. **Card Label**: Masukkan identitas kartu kamera (contoh: `A001`, `ARRI01`, `CAM_A_01`).
3. **Camera Label**: Pilih atau ketik label kamera (`CAM A`, `CAM B`, `DRONE`, dsb).
4. **Verifikasi Hash (MHL Checksum)**: Pilih algoritma verifikasi (*xxHash64* untuk kecepatan tertinggi, atau *MD5*).
5. Klik **START INGESTION**:
   - File disalin dengan verifikasi *Read-after-Write*.
   - Segel manifes `.mhl` tercatat di root proyek.
   - Thumbnail awal kamera diekstrak ke database.
6. **Audio Ingest**: Untuk master sound recordist, gunakan modul *Audio Ingest* untuk menyalin file `.WAV` ke `ingested_audio/`.

---

### Langkah 3: Shoot List & Metadata Tagging (Tab 2)
Tab Shoot List menyajikan seluruh klip yang telah di-ingest dalam bentuk tabel interaktif:
1. **Inline & Bulk Metadata Editing**:
   - Masukkan nomor **Scene**, **Shot**, **Take**, dan **Description**.
   - Beri tanda **Rating**: `OK` (Circle Take / Pilihan), `ALT` (Cadangan), `NG` (No Good / Gagal), atau `HOLD`.
   - Catat audio track mapping (Boom, Lav 1, Lav 2).
2. **Mode Penamaan File (Rename Strategy)**:
   - **Mode Rename di Metadata (No File Rename)**: Menjaga nama file proxy tetap sama persis dengan RAW kamera aslinya (`A001_C001_1208RZ_001.mov`), sementara informasi Scene & Take disematkan di metadata/report.
   - **Mode Rename Proxy File**: Menamai file proxy sesuai pola scene (`BM_Sc01_Sh01_Tk01_Proxy.mov`) untuk kebutuhan workflow offline editing tertentu.

---

### Langkah 4: Still Gallery & 3-Way Look Comparison (Tab 3)
Fitur unggulan LoaderFlow untuk mengontrol konsistensi visual di lokasi shooting:
1. **3 Slot Tampilan Warna Independen**:
   - **LUT 1 (Production Look)**: Visual frame dengan Show LUT / Production LUT utama.
   - **LOG (Native Camera RAW)**: Visual frame flat unmanaged asli dari sensor kamera untuk memantau clipping & dynamic range.
   - **LUT 2 (Alternative Look)**: Visual alternatif (misal: B&W, Night Grade, atau Artistic LUT kedua).
2. **Multi-Camera Color Pipeline**:
   - **ARRI**: LogC4 dikonversi ke Rec.709 baseline via `art-cmd` dengan flag `--embedded-look` yang presisi.
   - **RED**: RAW R3D dikonversi ke IPP2 Rec.709 baseline via hardware acceleration.
   - **Blackmagic**: BRAW dikonversi ke Gamma 2.4 Rec.709 baseline via Blackmagic RAW SDK.
3. **Still Preview**: Anda dapat membuat preview still perbandingan 3 warna ini **sebelum** proses transcode proxy dijalankan!

---

### Langkah 5: Transcode Proxy (Tab 4)
LoaderFlow menyediakan 2 engine transcode independen:

#### Opsi A: FFmpeg Pro Engine (Standalone & Cepat)
- Tidak membutuhkan aplikasi pihak ketiga.
- Pilihan codec: **Apple ProRes (Proxy / LT / 422)**, **DNxHR / DNxHD**, atau **H.264 / H.265 Web Proxy**.
- **Burn-In Metadata**: Tambahkan burn-in Timecode, Clip Name, Reel ID, Scene/Take, dan Custom Text pada sudut layar.
- **Audio Preservation**: Mempertahankan seluruh channel audio asli (1:1 Multi-Track) tanpa downmix paksa.

#### Opsi B: DaVinci Resolve Transcode Engine (Direct API Integration)
- LoaderFlow terhubung langsung ke DaVinci Resolve Studio yang sedang berjalan.
- Mengirim klip langsung ke Media Pool dan merender proxy menggunakan color grade timeline Resolve.

---

### Langkah 6: Audio-Video Sync
Untuk menggabungkan rekaman suara dari Sound Recordist dengan video kamera:
1. LoaderFlow menjalankan **Strategi 1: Timecode Overlap Matching** berbasis chunk `bext` Broadcast WAV. Jika timecode jam kamera dan sound recorder sinkron, klip langsung terkunci secara instan dan *frame-accurate*.
2. Jika timecode tidak cocok (atau kamera tanpa timecode sync), LoaderFlow otomatis mengaktifkan **Strategi 2: NumPy FFT Waveform Cross-Correlation**. Sistem mencocokkan bentuk gelombang suara mikrofon kamera dengan master audio eksternal untuk menemukan titik offset milidetik yang akurat.

---

### Langkah 7: Laporan Produksi & Conforming (Tab 5 & 6)
LoaderFlow menyediakan **7 format output laporan resmi** yang selalu sinkron 100%:

1. **Pilihan Tipe Laporan (Dropdown Exporter)**:
   - **Global Report by Card**: Urutan laporan terkelompok per Kartu Memori Kamera (`Date ➔ Card ➔ Cam ➔ File ➔ Scene ➔ Take`).
   - **Editor Report by Scene**: Urutan laporan terkelompok per Skenario/Scene untuk konsumsi Editor (`Episode ➔ Scene ➔ Shot ➔ Take ➔ Card`).
   - **Daily Report by Date**: Laporan harian berdasarkan tanggal shooting tertentu.
2. **Format Output**:
   - **Interactive HTML Report**: Laporan interaktif lengkap dengan pemutar video thumbnail dan filter pencarian.
   - **Print-Ready PDF (Vector DIT & Editor Report)**: Dokumen PDF siap cetak / kirim WhatsApp ke Sutradara, Produser, dan Pasca Produksi.
   - **Gallery HTML Report**: Laporan parade visual 3-Way Still Comparison.
   - **CSV Spreadsheet**: Database metadata untuk tim logging.
   - **FCPXML & Premiere Pro XML**: Conforming timeline NLE dengan metadata scene/take dan track audio yang sudah terpetakan.

---

### Langkah 8: Delivery & Handoff Packaging
Saat shooting selesai dan data harus diserahkan ke Editor atau Post-House:
1. Masuk ke menu **Delivery Export**.
2. Pilih cakupan yang ingin diserahkan (*All Cards*, *Episode Tertentu*, atau *Tanggal Hari Ini*).
3. LoaderFlow mengemas folder serah-terima yang bersih dan terisolasi:
   - `Proxies/`
   - `Stills/`
   - `Reports/`
   - `NLE_Conform_XML/`
4. Seluruh media internal atau file kerja yang tidak relevan otomatis disaring agar penerima data langsung siap mengedit tanpa kebingungan.

---

## 5. FITUR MANDIRI & TOOL PEMULIHAN (SELF-HEALING)

### Portabilitas Lintas Drive (Cross-Drive SSD)
Jika folder proyek dipindahkan ke drive lain atau ganti huruf drive (misal dari `/Volumes/SSD_A` ke `/Volumes/RAID_B`), LoaderFlow otomatis mendeteksi mount point baru melalui algoritma *Relative Path Fallback* sehingga tidak ada media yang *offline*.

### Tool Pemulihan Struktur Proyek
Jika ada folder atau file yang tidak sengaja tergeser manual di Finder/Explorer:
Jalankan script mandiri:
```bash
python3 tools/repair_project_structure.py "/Path/Ke/Folder_Proyek"
```
Tool ini akan menata ulang folder yang tercecer, mengembalikan prefix folder scene yang hilang, dan menyinkronkan ulang database `metadata.json`.

### Pembersihan Jejak / Privacy Wipe
Jika Anda bekerja di laptop sewaan:
1. Tutup LoaderFlow.
2. Jalankan script **`LoaderFlow_Uninstaller.command`** (macOS).
3. Seluruh history, cache sementara, dan data pendaftaran di sistem operasi akan dibersihkan tanpa meninggalkan jejak.

---

## 6. DAFTAR SHORTCUT & PANDUAN CEPAT (CHEATSHEET)

| Tombol Shortcut | Fungsi |
|---|---|
| `Spacebar` | Play / Pause Video Preview |
| `J` / `K` / `L` | Shuttle Playback (Mundur / Stop / Maju Cepat) |
| `Left Arrow` / `Right Arrow` | Step 1 Frame Mundur / Maju |
| `Up Arrow` / `Down Arrow` | Pindah ke Klip Sebelumnya / Selanjutnya di Shoot List |
| `1` / `2` / `3` | Ganti Tampilan Still Gallery (1: LUT 1, 2: LOG, 3: LUT 2) |
| `Cmd + S` (Mac) / `Ctrl + S` (Win) | Simpan Metadata / Update Changes |
| `Cmd + E` (Mac) / `Ctrl + E` (Win) | Buka Menu Export Report / Delivery |

---

*LoaderFlow — Built for Storytellers, Engineered for Technical Perfection.*

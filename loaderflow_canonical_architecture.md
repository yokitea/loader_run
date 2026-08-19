# 🎬 LOADERFLOW CANONICAL PROJECT ARCHITECTURE & WORKFLOW SPECIFICATION

Dokumen ini memetakan **Skema Besar & Standar Mutlak** alur proses kerja LoaderFlow (LF). Seluruh modul—mulai dari inisialisasi project, ingest, penataan metadata, ekstraksi preview still, batch transcode, hingga ekspor laporan—bermuara pada satu struktur folder kanonikal yang **ketat, terprediksi, dan kebal terhadap regresi/duplikasi**.

---

## 1. Core Philosophy: Single Source of Truth (SSOT)

```
[TARGET_STORAGE]
  └── [PROJECT_ROOT] (Contoh: PKM_Pendekar_Kayu_Mahoni)
        ├── 📄 metadata.json               <-- Master Database Video & Proyek
        ├── 📄 audio_metadata.json         <-- Master Database Audio/WAV
        ├── 📄 LoaderFlow_*.mhl            <-- Segel Verifikasi Checksum (xxHash/MD5)
        ├── 📁 ingested_raw/               <-- Master Video Asli (Tersusun per Card)
        ├── 📁 ingested_audio/             <-- Master Audio Asli (Tersusun per Sound Card)
        ├── 📁 proxies/                    <-- Video Proxy ProRes/DNxHR
        ├── 📁 stills/                     <-- Still Thumbnail & Graded Preview
        ├── 📁 reports/                    <-- Output Exporter (HTML, PDF, CSV, NLE)
        └── 📁 davinci_project/            <-- Arsip Proyek DaVinci Resolve (.drp)
```

### Prinsip Utama:
1. **Zero Root Pollution**: Tidak boleh ada file media (`.mov`, `.mxf`, `.mp4`, `.r3d`, `.braw`, `.wav`) yang tercecer di level root `[PROJECT_ROOT]`.
2. **Zero Parent Escape**: Tidak boleh ada folder (seperti `stills/` atau `proxies/`) yang tercipta di luar `[PROJECT_ROOT]`.
3. **Idempotent & Self-Healing**: Proses transcode berulang, pergantian metadata berulang, atau re-ingest berkali-kali **tidak akan menduplikasi atau membuat folder looping**. Sistem otomatis merestorasi dan merapikan path ke titik semestinya.

---

## 2. Peta Alur Kerja End-to-End (Workflow Pipeline)

```
[1. CREATE / OPEN PROJECT]
       │
       ▼
[2. INGEST PIPELINE] ──────────► 📁 ingested_raw/[CARD]/ & 📁 ingested_audio/[CARD]/
       │                         📁 stills/[CARD]/[CLIP]_RawThumb.jpg
       │                         📄 metadata.json & 📄 LoaderFlow_*.mhl
       ▼
[3. SHOOT LIST & METADATA] ────► Update metadata.json (Scene, Shot, Take, Rating, Episode)
       │                         Atomic save with .bak backup
       ▼
[4. PREVIEW STILLS] ───────────► 📁 stills/[CARD]/[EPISODE]/[CLIP]_Still_LUT1.jpg
       │
       ▼
[5. TRANSCODING ENGINE] ───────► 📁 proxies/[CARD]/[EPISODE]/[CLIP]_Proxy.mov
       │                         Scale-First (75% faster) + Multi-core Threading
       ▼
[6. MULTI-FORMAT EXPORTERS] ───► 📁 reports/HTML/ (Gallery & Shoot List)
                                 📁 reports/PDF/  (DIT & Editor Scene Report)
                                 📁 reports/CSV/  (Metadata Spreadsheet)
                                 📁 reports/NLE/  (FCPXML & Premiere XML)
```

---

## 3. Rincian 7 Tahap Siklus Proyek

### Tahap 1: Inisialisasi Proyek & Standar Penamaan
* **Aturan Penamaan Folder Proyek:**
  * Formula: `[PROJECT_CODE]_[PROJECT_TITLE]` (Contoh: `PKM_Pendekar_Kayu_Mahoni`).
  * Jika tanpa Project Code: `[PROJECT_TITLE]` dengan spasi diubah menjadi underscore (`_`).
* **Pembentukan Struktur Fondasi:**
  Saat proyek dibuat, 6 folder standar langsung diinisialisasi:
  1. `ingested_raw/`
  2. `ingested_audio/`
  3. `proxies/`
  4. `stills/`
  5. `reports/` (berisi subfolder `HTML/`, `PDF/`, `CSV/`, `NLE/`)
  6. `davinci_project/`

---

### Tahap 2: Ingest Pipeline (Video & Audio)
* **Aturan Penamaan Kartu (Card Normalization):**
  * Formula: `[PROJECT_CODE]_[CARD_NAME]` (Contoh: `PKM_arri01`, `PKM_Card_18`, `PKM_SOUND01`).
* **Routing Path File Ingest:**
  * **Video Card:** `ingested_raw/[SAFE_CARD_NAME]/[REL_PATH_DARI_SOURCE]`
  * **Audio Card:** `ingested_audio/[SAFE_CARD_NAME]/[REL_PATH_DARI_SOURCE]`
  * **1:1 Card Backup:** `[BACKUP_DRIVE]/[PROJECT_ROOT]/[SAFE_CARD_NAME]_BACKUP/...` (Menjaga struktur folder asli kamera seperti `DCIM/`, `CONTENTS/`, `RDC/`).
* **Inisialisasi RAW Thumbnail:**
  * Disimpan langsung ke: `stills/[SAFE_CARD_NAME]/[CLIP_NAME]_RawThumb.jpg`.
  * Path ini dikunci permanen di metadata sebagai `ingest_still_path` (tidak akan pernah hilang meski transcode dilakukan berulang kali).
* **Integritas Data:**
  * Perhitungan checksum otomatis (xxHash64 / MD5).
  * Pembuatan manifest segel MHL (`LoaderFlow_YYYY-MM-DDTHHMMSSZ.mhl`).
  * `safe_hardware_sync()` untuk memaksa flush buffer OS ke hardware storage (anti-corrupt saat eject).

---

### Tahap 3: Shoot List & Metadata Management
* **Data Metadata:**
  * Per Klip: `scene`, `shot`, `take`, `rating` (`OK` / `ALT` / `NG`), `episode`, `notes`, `isolate_shot`.
  * Per Proyek: `director`, `dop`, `ph_studio`, `editor`, `loader`, `shoot_date`, `location`.
* **Atomic Persistence:**
  * Setiap perubahan data langsung disimpan menggunakan `save_metadata_atomic` (menulis `.tmp` lalu rename atomik, disertai pembuatan cadangan `.bak`).
  * Mengeliminasi risiko rusaknya database `metadata.json` jika laptop mati mendadak di lapangan.

---

### Tahap 4: Ekstraksi Preview Stills (Single & Batch)
* **Hirarki Varian Still:**
  1. `[CLIP]_RawThumb.jpg` -> Thumbnail instan saat ingest.
  2. `[CLIP]_Proxy_Still_Log.jpg` -> Still un-graded / native log dari frame tengah klip.
  3. `[CLIP]_Proxy_Still_LUT1.jpg` -> Still graded dengan LUT primer (misal: Arri LogC4 to Rec709).
  4. `[CLIP]_Proxy_Still_LUT2.jpg` -> Still graded dengan LUT sekunder / Show LUT.
* **Routing Folder Stills (Anti-Looping Rule):**
  * **Movie Mode:** `stills/[SAFE_CARD_NAME]/[SCENE_FOLDER]/[CLIP]_Still_LUT1.jpg`
  * **Series Mode:** `stills/[SAFE_CARD_NAME]/Episode_[X]/[SCENE_FOLDER]/[CLIP]_Still_LUT1.jpg`
  * **Series Unassigned:** `stills/[SAFE_CARD_NAME]/_inbox/[CLIP]_Still_LUT1.jpg`
  * *Guard:* Sistem dilarang menempelkan nama card dua kali (`PKM_Card_18/Episode_5/PKM_Card_18` ❌ -> `PKM_Card_18/Episode_5` ✅).

---

### Tahap 5: Transcoding Engine (FFmpeg & DaVinci Resolve)
* **Naming Template:**
  * Standar: `{prefix}_{basename}_SC{scene}_SH{shot}_Proxy.mov`
  * Contoh: `PKM_A001C001_SC12_SH1_Proxy.mov`
* **Routing Folder Proxy:**
  * **Flat / By Card:** `proxies/[SAFE_CARD_NAME]/[EPISODE]/[CLIP_PROXY].mov`
  * **By Scene-Take:** `proxies/[SAFE_CARD_NAME]/[EPISODE]/[Scene_XX]/[Take_X]/[CLIP_PROXY].mov`
* **Transcode Optimization & Idempotency:**
  * **Scale-First Architecture:** Downscale 4K ke 1080p dilakukan sebelum filter 3D LUT (memangkas beban render hingga 75%).
  * **Multi-Core Threading:** `-threads 0 -filter_threads 0` memaksimalkan seluruh core CPU.
  * **Hardware Acceleration:** Smart decoding VideoToolbox untuk HEVC/H.265 dan 8-bit H.264; software decoding untuk 10-bit H.264 drone (mencegah bug pink/green chroma).
  * **Skip-Existing (Resume Session):** Jika file proxy dengan ukuran valid sudah ada di target path, transcode dilewati secara cerdas untuk menghemat baterai & waktu lapangan.
  * **Clean Overwrite on Re-render:** Jika klip ditranscode ulang (misal ganti LUT), file lama ditimpa bersih tanpa meninggalkan file `.tmp` atau duplikat.

---

### Tahap 6: Multi-Format Exporters (7 Output Terpadu)
Setiap ekspor laporan dan conforming NLE bermuara pada subfolder `reports/`:
1. `reports/HTML/shoot_list_report.html` (DIT Shoot List Report interaktif)
2. `reports/HTML/shoot_list_report_editor.html` (Editor Scene Report)
3. `reports/HTML/gallery_report.html` (Gallery View Report lokal)
4. `reports/PDF/DIT_Report.pdf` (Laporan resmi DIT siap cetak/kirim produser)
5. `reports/PDF/Editor_Scene_Report.pdf` (Laporan scene berurutan untuk ruang editing)
6. `reports/CSV/report.csv` (Spreadsheet metadata CSV lengkap)
7. `reports/NLE/timeline.fcpxml` & `timeline.xml` (Conforming timeline Final Cut Pro / Premiere / DaVinci)

---

### Tahap 7: Automated Hygiene & Self-Healing Engine
Sistem pembersih otomatis (`prune_empty_directories` & `repair_project_structure`) bertugas aktif di latar belakang:
1. **Root Cleaner:** Memindahkan file video/audio yang tidak sengaja diletakkan di root ke dalam `ingested_raw/[CARD]/`.
2. **Orphan Stills Relocator:** Mengembalikan folder `stills` yang tercipta di parent folder ke dalam `[PROJECT]/stills/`.
3. **Looping Folder Un-nester:** Meratakan folder card yang terduplikasi di dalam folder episode.
4. **Empty Folder Pruner:** Menghapus subfolder kosong yang ditinggalkan setelah klip dipindah/direlokasi, dengan tetap melindungi folder sistem utama (`ingested_raw`, `proxies`, `stills`, `reports`, `davinci_project`, `ingested_audio`).

---

## 4. Matriks Ringkasan Routing Path

| Tipe Data | Folder Tujuan Standar | Contoh Path Lengkap |
|---|---|---|
| **Master RAW Video** | `ingested_raw/[CARD]/` | `.../PKM_Pendekar/ingested_raw/PKM_arri01/A001C001.mxf` |
| **Master RAW Audio** | `ingested_audio/[SOUND_CARD]/` | `.../PKM_Pendekar/ingested_audio/PKM_S01/Track01.wav` |
| **Proxy Video** | `proxies/[CARD]/[EPISODE]/` | `.../PKM_Pendekar/proxies/PKM_arri01/Episode_1/PKM_A001C001_Proxy.mov` |
| **RAW Ingest Thumb** | `stills/[CARD]/` | `.../PKM_Pendekar/stills/PKM_arri01/A001C001_RawThumb.jpg` |
| **Graded Proxy Still** | `stills/[CARD]/[EPISODE]/` | `.../PKM_Pendekar/stills/PKM_arri01/Episode_1/PKM_A001C001_Proxy_Still_LUT1.jpg` |
| **HTML Reports** | `reports/HTML/` | `.../PKM_Pendekar/reports/HTML/gallery_report.html` |
| **PDF Reports** | `reports/PDF/` | `.../PKM_Pendekar/reports/PDF/DIT_Report.pdf` |
| **CSV Spreadsheet** | `reports/CSV/` | `.../PKM_Pendekar/reports/CSV/report.csv` |
| **NLE Timeline XML** | `reports/NLE/` | `.../PKM_Pendekar/reports/NLE/test.fcpxml` |
| **Master Metadata DB** | Root Proyek | `.../PKM_Pendekar/metadata.json` |
| **Master Checksum MHL** | Root Proyek | `.../PKM_Pendekar/LoaderFlow_2026-08-19T095009Z.mhl` |

---

## 5. 🏛️ The Two Golden Pillars (Dua Hukum Tertinggi LoaderFlow)

Seluruh pengembangan, penambahan fitur, tweaking, maupun refactoring **WAJIB** tunduk pada dua hukum emas ini. Semua proses *in-between* harus menyesuaikan ke dua pilar ini:

### Pilar 1: Struktur Folder Kanonikal (Strict Folder Hierarchy)
1. **Zero Root Pollution**: Media RAW dilarang berada di root. Wajib di `ingested_raw/[CARD]/` atau `ingested_audio/[CARD]/`.
2. **Zero Parent Escape**: Folder `stills/`, `proxies/`, `reports/` mutlak berada di dalam folder proyek.
3. **No Looping Card Folders**: Dilarang membuat folder Card looping di dalam subfolder Episode (`stills/[CARD]/[EPISODE]/` ✅ vs `stills/[CARD]/[EPISODE]/[CARD]/` ❌).

### Pilar 2: Standar Urutan Sorting Laporan (Canonical Report Sorting Standard)
Konsistensi urutan pelaporan mutlak seragam di seluruh 7 exporter (HTML, PDF, CSV, Gallery, XML conforming):
1. **1. Global Report (By Card)**:
   `Date ➔ Card ➔ Cam Label ➔ File Name ➔ Episode ➔ Scene ➔ Shot ➔ Take`
2. **2. Editor Report (By Scene)**:
   `Episode ➔ Scene ➔ Shot ➔ Take ➔ Card ➔ Cam Label ➔ File Name`
3. **3. Daily Report (By Date)**:
   `Date ➔ Card ➔ Cam Label ➔ File Name ➔ Episode ➔ Scene ➔ Shot ➔ Take`

*(Untuk format Movie, field Episode otomatis dilewati dan alur sorting lainnya identik 100%.)*

---

## 6. 🛡️ Standar Keamanan Data, Portabilitas & NLE Conforming

### A. Portabilitas Lintas Drive (Volume-Agnostic Database)
* Seluruh path yang tersimpan di `metadata.json` dan `audio_metadata.json` memiliki mekanisme fallback relatif terhadap folder root proyek yang sedang dibuka.
* Memindahkan folder proyek ke SSD lain, storage server (NAS/SAN), atau membuka proyek di komputer lain tidak akan merusak relasi file (*Zero Broken Links*).

### B. Standardisasi Audio & NLE Conforming
* **1:1 Channel Preservation:** Transcode proxy mempertahankan seluruh track audio asli (Lavalier, Boom, Stereo mix) tanpa downmix paksa.
* **Exact Timecode & Reel:** Timecode In/Out dan Reel ID pada proxy video dipastikan presisi 100% dengan file RAW master untuk menjamin conforming 1-klik di DaVinci Resolve, Premiere Pro, dan Final Cut Pro.

### C. Keamanan Kartu Kamera & Segel Checksum
* **Read-Only Master Source:** Kartu memori kamera diperlakukan sebagai media baca murni. Sistem dilarang menulis file sampah/temp ke dalam kartu kamera.
* **Checksum Verification:** Setiap copy RAW diverifikasi menggunakan hash (xxHash64/MD5) dan disegel dengan manifes `.mhl` di root proyek.

### D. Standar Struktur Paket Delivery (Handoff)
Saat fungsi *Export Files (Follow Active Report)* dijalankan, paket handoff dikemas dalam struktur mandiri:
```
[DELIVERY_FOLDER]
  ├── 📁 Proxies/       (Sesuai filter report aktif: Global / Episode / Date)
  ├── 📁 Stills/        (Graded preview visual)
  ├── 📁 Reports/       (PDF DIT, PDF Scene, HTML Gallery, CSV)
  └── 📁 NLE_Timeline/  (FCPXML / Premiere XML)
```



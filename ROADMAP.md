# LoaderFlow - Development Roadmap

Roadmap ini disusun sebagai panduan pengembangan LoaderFlow ke depannya. Fokus utama saat ini adalah memastikan stabilitas aplikasi di lapangan, sebelum berekspansi ke fitur *advanced*, rilis *cross-platform*, dan komersialisasi internasional.

---

## Phase 1: Field Testing & Stability (Status: Completed)
*Fokus: Mengumpulkan feedback dari penggunaan nyata di lapangan (khusus pengguna Mac Intel).*

- [x] **Data Integrity (Checksum)**: Menambahkan verifikasi *hash* (xxHash/MD5) saat *copy* file (Ingest) untuk memastikan 100% data bit-for-bit sama antara Card dan Master Drive.
- [x] **Thermal & Transcode Optimization**: Memantau laporan *overheating* atau performa GPU yang *stuck* saat FFmpeg melakukan proses transcode di Mac Intel tua. *(Note: Untuk Mac dengan prosesor Apple Silicon / M-Series, default setting akan diubah menjadi full GPU acceleration tanpa batasan thermal, karena arsitektur M-Series jauh lebih efisien).*
- [x] **UX/UI Polish & Assets**: Merapikan UI, implementasi ikon baru, *Splash Screen*, dan tata letak tombol Transcode.

---

## Phase 2: Core Feature Enhancements (Status: Completed)
*Fokus: Mengembangkan fitur-fitur profesional berdasarkan standar industri paska produksi.*

- [x] **Project Type & Folder Structure**: Pembagian *Project Movie* & *Project TV/Serial* (dengan hierarki Episode).
- [x] **Advanced Transcode Settings**: Pilihan resolusi proxy, codec, dan implementasi **Dual Engine (FFmpeg & DaVinci Resolve)**. FFmpeg sudah mendukung *Burn-in LUT* dan *Metadata Text Overlays*.
- [x] **Auto Color Space Transform (CST)**: Normalisasi warna Rec.709 otomatis untuk kamera standar (Sony S-Log3, Canon Log, dll via FFmpeg zscale) dan RAW format (RED, ARRI, BRAW).
- [x] **Audio Syncing**: Sinkronisasi file audio (WAV) dengan metadata Timecode video.
- [x] **Project Management**: Manajemen histori "Recent Projects".
- [ ] **UI/UX Final Polish**: Menyisir ulang dan mengganti icon/emoji in-app agar terlihat lebih elegan, premium, dan konsisten secara visual.

---

## Phase 3: Cross-Platform Expansion (Status: In Progress)
*Fokus: Membawa LoaderFlow ke ekosistem OS lain setelah pondasinya kokoh.*

- [x] **Windows (.exe) Release**: Adaptasi `build.py`, unduh FFmpeg Windows, manajemen *Drive Letter*.
- [x] **Native Installer (.dmg / .exe)**: Integrasi macOS Gatekeeper bypass script, DMG background, dan *uninstall/wipe data*.
- [ ] **Linux Release (Native DaVinci Resolve Support Target)**: 
  - Mengadaptasi library *webview* ke GTK.
  - Mempersiapkan panduan instalasi *dependencies* untuk distro target:
    - *Enterprise/RHEL Family*: CentOS, Rocky, Alma, Fedora (termasuk Nobara, Bazzite).
    - *Mainstream/Debian Family*: Ubuntu Studio (Prioritas Utama), Zorin, Linux Mint.
    - *Enthusiast/Arch Family*: Arch Linux, Manjaro, Garuda.

---

## Phase 4: NLE Integrations & External Workflows (Status: Almost Done)
*Fokus: Memperdalam integrasi LoaderFlow dengan software editing pihak ketiga, distribusi cloud, dan perangkat keras penyiaran.*

- [x] **FCPXML/Premiere Pro Enhancements**: Mengekspor XML tingkat lanjut yang mendukung sinkronisasi audio dan struktur *timeline*.
- [x] **Universal EDL (Edit Decision List) Export**: Mendukung format klasik CMX3600 EDL sebagai *fallback* universal untuk menjembatani *Timecode* ke berbagai aplikasi *editing* (Avid, Kdenlive, CapCut, dll).
- [x] **AAF Export (Avid)**: Menggunakan `pyaaf2` untuk men-*generate* file biner AAF yang mendukung *AMA Link* ke file proksi bagi pengguna Avid Media Composer.
- [~] **Cloud Distribution (Google Drive API)**: *Dibatalkan (Skipped)*. Pengguna lebih memilih menggunakan aplikasi desktop Google Drive/Dropbox bawaan untuk reliabilitas sinkronisasi *background*.
- [x] **External Monitor Preview Routing**: Fitur preview antarmuka ke *secondary monitor* untuk kemudahan pengecekan visual di lapangan.
- [ ] **SpeedFlow (SF) Integration**: Integrasi *seamless* dengan ekosistem SpeedFlow (hanya tersedia di versi **Studio**).
  - **3 Frame Grab Still**: Mengekstrak 3 frame penting (Clapper, *In point*, *Out point*) secara otomatis **setelah** proses *transcode* (agar lebih ringan dan cepat). Tiga frame penanda ini akan dikirim ke SpeedFlow sehingga langsung menjadi *rough cut offline* yang akurat.
- [ ] **Broadcast Monitor Output (DeckLink / Blackmagic Desktop Video API)**: Memungkinkan video *playback* diarahkan secara native ke DeckLink Card/SDI monitor untuk referensi akurasi warna bertaraf profesional.
- [ ] **DaVinci Resolve API 2.0 (Low Priority / Not Urgent)**: Otomatisasi pembuatan *Timeline* dan me-link proxy secara otomatis. 
  - *Catatan: Perlu dipertimbangkan ulang apakah API Resolve akan mewajibkan user memiliki versi Studio (berbayar). Evaluasi batasan akses API gratisan DaVinci Resolve.*

---

## Phase 5: Studio-Grade & Netflix Compliance
*Fokus: Mengakomodir standar sertifikasi Netflix dan industri layar lebar internasional.*

- [x] **MHL (Media Hash List) Generation**: Pembuatan file `.mhl` (standar ASC MHL) sebagai segel digital keutuhan data.
- [x] **Multi-Destination Offload**: Ingest simultan (paralel) ke beberapa drive (Primary, Backup, LTO).
- [x] **PDF Reporting**: Otomatisasi generate DIT/Offload Report dalam bentuk PDF, **lengkap dengan pengelompokan (Group by Card) dan Page Breaks**.
- [x] **Metadata Handoff (ALE/CDL)**: Ekspor format Avid Log Exchange (.ale) dan Color Decision List (.cdl).
- [x] **HTML Gallery & Shoot List**: Laporan interaktif HTML (*Shoot List* dan *Gallery*) yang juga dikelompokkan berdasarkan struktur Card.
- [x] **Native RAW Integration (BRAW, R3D, ARRIRAW)**: Mengintegrasikan SDK resmi pabrikan ke dalam *engine*
  - [x] Custom RED Transcoder (`cli/transcoders/red_wrapper.py`)
    - [x] Deteksi file `.r3d`
    - [x] Modifikasi `ingest.py` dan `transcoder.py` untuk mengolah Red SDK pipeline
    - [x] Render proxy RED RAW (Debayer) ke ProRes / DNxHR dengan Burn-in.
  - [x] Custom ARRI Transcoder (`cli/transcoders/arri_wrapper.py`)
    - [x] Gunakan `art-cmd` / `arrirawhde` untuk decoding dan proxy extraction.
  - [x] BRAW (Blackmagic RAW) Integration
    - [x] Deteksi file `.braw`
    - [x] Custom BRAW Transcoder C++ (`braw_transcoder`) & `braw_wrapper.py`
    - [x] Terapkan Gamut & Gamma Rec.709 via SDK attributes.
  - *Catatan Lisensi: R3D SDK (dan BRAW) bersifat Proprietary (tertutup). Program custom transcoder ini harus berdiri sendiri dan TIDAK BOLEH di-*link* secara statis dengan komponen berlisensi GPL (seperti library internal FFmpeg). Penggunaan sistem "piping" ke program FFmpeg eksternal akan memastikan lisensi tertutup SDK tidak tercampur dengan GPL (aman secara legal, lihat Phase 6).*

---

## Phase 6: Legal & License Audit (For International Release)
*Fokus: Memastikan LoaderFlow aman dari tuntutan hak cipta dan pelanggaran lisensi Open-Source sebelum dirilis secara internasional/komersial.*

- [ ] **Audit Distribusi FFmpeg (GPL/LGPL)**: 
  - Saat ini LoaderFlow mengunduh dan memanggil FFmpeg via *Command Line* (CLI/subprocess). Menurut hukum, ini dikategorikan sebagai *mere aggregation* dan **AMAN** dari kewajiban membuka *source code* LoaderFlow (GPL virus). 
  - *Tugas:* Tetap harus menyertakan dokumen lisensi GPL FFmpeg di dalam aplikasi, dan mencantumkan sumber *source code* FFmpeg yang digunakan.
- [ ] **Audit Python Dependencies**:
  - Mengecek ulang daftar di `requirements.txt` (FastAPI, PyInstaller, dll). Pastikan mayoritas menggunakan lisensi longgar yang ramah komersial seperti **MIT, BSD, atau Apache 2.0**. Hindari *library* berlisensi GPL atau AGPL murni jika memungkinkan.
- [ ] **Evaluasi Lisensi SDK Kamera (BRAW / RED / ARRI)**:
  - SDK dari Blackmagic, RED, dan ARRI gratis digunakan, TAPI lisensinya *Proprietary* (Tertutup). Jika di masa depan kita membuat *custom transcoder* C++ untuk BRAW, kode tersebut **tidak boleh** digabung/di-*link* secara statis dengan komponen GPL apapun. Harus murni MIT/Proprietary.
- [ ] **Pemilihan Lisensi LoaderFlow & About Page**:
  - Menentukan apakah LoaderFlow akan dirilis secara komersial penuh (Proprietary/Closed-source) atau menggunakan lisensi Open-Source permisif (seperti MIT/Apache).
  - *Tugas:* Membuat halaman khusus **About** di dalam UI LoaderFlow yang memuat semua *acknowledgment* bagi para pemegang lisensi (FFmpeg, xhtml2pdf, React, FastAPI, Red SDK, dll).
- [ ] **Engine & SDK Manager (Standalone Installer Module)**:
  - Membuat UI "Plugin Manager" di dalam LoaderFlow untuk mengunduh dan mengatur Engine pihak ketiga secara mandiri oleh pengguna (pasca-instalasi).
  - **In-App Auto-Download**: Untuk engine dengan lisensi publik (contoh: FFmpeg), aplikasi akan menjalankan *script* untuk mengunduh dan mengekstrak *binary* langsung dari server resmi ke dalam direktori lokal (misal `~/Library/Application Support/LoaderFlow/engines/`). Ini menjamin aplikasi terbebas dari tuntutan *bundling* lisensi GPL.
  - **Bring Your Own File (BYOF)**: Untuk *proprietary* SDK (BRAW, RED) yang mewajibkan klik *EULA* atau *login*, pengguna mengunduh file `.zip` secara mandiri dari situs pabrikan, lalu LoaderFlow akan menyediakan fitur "Locate SDK" untuk mengekstrak dan menempatkannya ke folder internal. Ini menjauhkan LoaderFlow dari pelanggaran hak distribusi perangkat lunak tertutup.

---

## Phase 7: Automated Updates & Vendor Sync
*Fokus: Memastikan software tidak usang saat vendor merilis pembaruan.*

- [ ] **Source SDK Updater Mechanism**: Harus disiapkan modul yang bisa mendeteksi versi SDK kamera (BRAW, RED, ARRIRAW) terbaru langsung dari *source aslinya*, atau minimal memberi notifikasi ke pengguna untuk *update pipeline transcoder* agar *support* metadata terbaru.
- [ ] **Rolling Update Architecture (Core/Launcher Separation)**: Memisahkan *compiled binary* (Launcher) dengan *source code* (Core Logic Python & JS). Memungkinkan pengiriman *bug fixes* dan fitur baru secara *Over-The-Air* (OTA) via GitHub/S3 tanpa perlu me-*rebuild* file DMG atau khawatir terkena penolakan Apple Gatekeeper, sangat mempermudah *maintenance* jangka panjang.

---

## Phase 8: Commercial Release Strategy (Monetization Tiers)
*Fokus: Membagi produk ke dalam beberapa varian untuk menjangkau target pasar yang berbeda.*

- [x] **Tier A: LoaderFlow Pro (Version 1 - STANDARD)**
  - Status: **FEATURE FREEZE & LOCKED (Siap Rilis)**.
  - Limitasi / Pengurangan Fitur: **Source Ingest dibatasi maksimal 1 destinasi** (tidak bisa paralel multi-drive), dan **TIDAK ADA fitur External Monitor / Decklink**.
  - Versi *ultimate* untuk *ingest* standar dan manajemen *data wrangler* / DIT.
  - Fitur pamungkas: **Full Metadata Inspection** (Mendeteksi ARRI, RED, BRAW, SONY, Panasonic, DJI, dll), Transcoding FFmpeg super cepat, Auto CST, Audio Sync, dan ekspor Timeline/Gallery Report.
  - Target: Videografer *freelance*, *Indie Filmmaker*, kru dokumenter.
- [ ] **Tier B: LoaderFlow Studio (Version 1 - STUDIO)**
  - Versi premium dengan fitur-fitur kelas atas untuk kolaborasi dan *broadcast*.
  - Fitur unggulan:
    - **Multi-Destination Offload**: Ingest simultan paralel tanpa batas destinasi (Primary, Backup, LTO).
    - **Integrasi SpeedFlow (SF)**: Sinkronisasi metadata *seamless* ke ekosistem SpeedFlow.
    - **3-Point Grab Stills (Clapper, In-Point, Out-Point)**: Mengekstrak 3 penanda frame kritis secara otomatis untuk membangun *auto rough cut* di SF.
    - **Integrasi DeckLink / External Monitor**: Native *video monitoring* dan *playback* diarahkan langsung ke *client monitor* / SDI / HDMI via Blackmagic Desktop Video API.
  - Target: DIT komersial kelas atas, *Post-Production House*, kru iklan/TVC.
- [ ] **Tier C: LoaderFlow Enterprise (The Ultimate Suite)**
  - Menggabungkan kekuatan **Tier A** dan **Tier B**. Pengguna bebas memilih *Engine* secara *on-the-fly* di setiap proyek.
  - Fitur eksklusif: Terintegrasi langsung dengan sistem perlindungan **DIT Vault**.
  - Target: Studio besar (Netflix, Amazon, Layar Lebar), agensi rental alat kelas atas, *Production House* berskala masif.

---

## Phase 9: LoaderFlow x DIT Vault (Enterprise Integration)
*Fokus: Menggabungkan LoaderFlow dan DIT Vault menjadi satu ekosistem "Data Protection Suite" untuk dijual ke kalangan Enterprise.*

- [ ] **Seamless Workflow**: DIT Vault secara otomatis menempel di proses *Ingest* LoaderFlow. Saat LoaderFlow melakukan ingest, DIT Vault langsung melakukan proses *stamping / vaccinating* tanpa perlu dua kali klik.
- [ ] **Unified Dashboard**: Memonitor status kesehatan file (*Checksum* dari LoaderFlow + *Vaccine Status* dari DIT Vault) dalam satu jendela UI terpusat.
- [ ] **Enterprise Licensing**: Membangun mekanisme aktivasi lisensi sistem gabungan ini untuk target market *High-End Studio* dan *Production House* berskala besar.

---

## Phase 10: LoaderFlow Observer (Remote Live DIT Monitoring Portal)
*Fokus: Web portal read-only interaktif untuk Sutradara, Produser, DoP, dan Post-Super di lokasi syuting via Wi-Fi lokal / Secure Cloud Tunnel.*

- [ ] **QR Code / PIN Pairing**: Scan QR dari monitor DIT Cart untuk pairing instan ke smartphone / iPad.
- [ ] **Live DIT Status HUD**: Live progress transfer per card, transfer speed, sisa storage, dan MHL verification status.
- [ ] **Set Footage Gallery & Stills Review**: Review visual seluruh still adegan per Scene/Shot/Take lengkap dengan *Director Notes* dan toggle Rec.709 LUT vs LOG.
- [ ] **On-Demand Web Proxy Stream Player**: Playback video proxy H.264/WebMP4 secara instan tanpa perlu transfer file fisik.
- [ ] **Live Daily DIT & Production Report**: Auto-updating summary statistik syuting harian (Take OK/NG/ALT, runtime footage, dan health status kamera).
- [ ] **100% Read-Only Safety**: Proteksi penuh agar data master dan proses render di DIT Cart tidak bisa dimodifikasi dari jarak jauh.

---

## Phase 11: LoaderFlow Version 2.0 (The Next Evolution: DIT Live Look Lab & Pro Themes)
*Fokus: Mengembangkan Command Centre Shoot List menjadi stasiun QC & Live Grading portabel, serta standarisasi tema profesional untuk berbagai kondisi pencahayaan lokasi syuting.*

### 1. DIT Live Look Lab & Realtime QC Player (Floating Window)
- [ ] **Dedicated QC Floating Window**: Membuka player video fullscreen/floating terisolasi dari tombol `FLOAT` di Shoot List untuk inspeksi mendalam klip.
- [ ] **Pure LOG Detection & Anti-Double-LUT Guard**:
  - Sistem memeriksa status proksi eksisting. Jika proksi sudah *ter-embed LUT* (Rec.709/Creative LUT), sistem **menolak** penggunaan proksi tersebut untuk grading.
  - Backend secara otomatis men-generate **Clean Neutral LOG Micro-Proxy** (dari file RAW ARRI, RED, BRAW, SONY, dll) ke *temporary scratch cache* agar kurva gamma dan gamut warna sensor tetap 100% murni tanpa distorsi *double-LUT* / *crushed shadow*.
- [ ] **GPU-Accelerated WebGL/WebGPU Color Wheels**:
  - Pengolahan warna real-time diproses 100% di GPU fragment shader (Lift, Gamma, Gain, Offset, Saturation, Temp/Tint) sehingga playback 60fps tetap mulus di hardware grafis menengah (e.g. AMD Radeon RX 580 / Intel Iris / Apple Silicon).
- [ ] **Hardware Video Scopes Real-Time**:
  - **Luma & RGB Parade Waveform**: Monitoring clipping highlight dan black level.
  - **Vectorscope**: Pengecekan garis *skin-tone* akurat.
  - **Histogram**: Distribusi tonal exposure.
- [ ] **Export 3D LUT (.cube)**:
  - Kemampuan mengekspor hasil grading menjadi file 3D LUT standar industri (`.cube` 33x33x33 atau 65x65x65) yang siap di-load ke monitor wireless sutradara (SmallHD / Teradek) atau dikirim ke Colorist DaVinci Resolve.
- [ ] **3-Point Marker Bridge ke SpeedFlow (Instant Rough-Cut)**:
  - **Poster Frame (`P`)**: Mengunci thumbnail still terbaik untuk Shoot List dan Report PDF/HTML.
  - **Mark In (`I`) & Mark Out (`O`)**: Memotong clapper board (pre-roll) dan post-roll langsung di LoaderFlow.
  - **Direct NLE Conforming**: SpeedFlow langsung membaca metadata In/Out ini untuk melakukan *Auto-Assemble Rough Cut Stringout* secara instan.
- [ ] **NLE Pro Keyboard-First Navigation**:
  - `J - K - L` Shuttle Playback (1x, 2x, 4x, 8x reverse/forward).
  - `Space` Play/Pause, `Left/Right Arrow` step frame demi frame.
  - `I` / `O` Mark In / Out, `P` Poster frame, `Shift + R` Reset Grade.

### 2. Multi-Theme Suite & Pro Slate Grey Mode
- [ ] **Pro Slate Grey Theme (`#202023` / `#2a2a2e`)**:
  - Standar warna abu-abu netral 18% (mengikuti standar DaVinci Resolve & Avid Media Composer).
  - Menghilangkan *chromatic & exposure bias* di mata DIT/Colorist serta mencegah *eye fatigue* (mata lelah) saat marathon syuting 14 jam.
- [ ] **OLED Deep Black (`#000000`)**:
  - Mode hitam pekat untuk tenda DIT yang gelap gulita (*zero light-spill*) dan hemat baterai di MacBook Mini-LED/OLED.
- [ ] **Outdoor High-Visibility / Sun-Glare Mode (`#E5E7EB`)**:
  - Mode terang kontras tinggi khusus lokasi syuting *outdoor* terik matahari (pantai, gunung, rooftop) agar angka Timecode dan nama Scene tetap terbaca jelas tanpa terhalang pantulan silau (*anti-glare*).
- [ ] **Zero-Overhead CSS Token Switching**:
  - Beralih tema secara instan via `data-theme` selector di settings tanpa membebani performa aplikasi.

---
*Document last updated: 17 August 2026 (Edisi Spesial Kemerdekaan RI 79)*

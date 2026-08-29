### NLE Design Philosophy: Keyboard-First
- **Mandatory Keyboard Shortcuts**: Untuk pengembangan aplikasi NLE (SpeedFlow) atau DIT (LoaderFlow), **SETIAP** fungsi penting (seperti cut, geser klip, insert, delete, nudging) **WAJIB** memiliki *keyboard shortcut*.
- **Rationale**: Pengguna (editor) sering bekerja di lapangan di mana penggunaan mouse atau trackpad laptop sangat menyulitkan dan membuang waktu. 
- **Actionable**: Saat merencanakan atau mengimplementasikan interaksi UI (seperti drag-and-drop), pastikan selalu menyertakan cara alternatif melalui keyboard. Selalu sediakan *guide* atau *tooltip* yang mudah diingat untuk shortcut tersebut.

### SpeedFlow Philosophy: Story Telling First
- **Core Value**: Esensi utama dari SpeedFlow adalah merangkai cerita, bukan memoles visual ("Story Telling First"). Gambar yang kurang sempurna bisa dimaafkan, tapi cerita yang buruk tidak akan pernah berhasil.
- **No Render Required**: Fokus pada pemutaran *real-time* yang ringan. Hindari fitur-fitur berat (*finishing tools*, efek kompleks) yang memaksa proses *rendering* yang membuang waktu dan memecah konsentrasi editor. 
- **Shortcut in Mind**: Desain antarmuka harus meminimalisir distraksi visual (seperti panel efek yang rumit) agar otak editor bisa 100% fokus bercerita melalui ujung jari (keyboard).
- **Actionable**: Jika ada godaan untuk menambahkan fitur *polishing* (seperti *color grading wheels*, 3D *graphics*, *noise reduction*), **TOLAK** dengan tegas dan ingatkan bahwa fitur tersebut adalah ranah "EditFlow/DaVinci", bukan SpeedFlow.

### Holistic Repair Philosophy: Check Before You Fix
- **Core Value**: Menghindari *code regression* ("benerin di sana, bolong di sini"). Mendingan ambil waktu sedikit lebih lama buat nge-trace keseluruhan fungsi yang berhubungan daripada langsung main sikat tapi malah ngerusak fungsi lain.
- **Actionable**: Setiap kali diminta ngebenerin sebuah *bug*, JANGAN langsung mengeksekusi (edit) *file* secara reaktif. Biasakan untuk mengecek fungsi-fungsi lain di dalam *file* atau keseluruhan arsitektur yang berpotensi *overlap* (terkena imbas) oleh perbaikan tersebut sebelum mulai menulis atau mengubah *code*.

### Validate Before Execution (Learn Rule)
- **Core Value**: Menghindari pengulangan kesalahan konyol dengan menggunakan metode lama atau *snippet* basi.
- **Actionable**: Sebelum mengeksekusi fitur baru atau menulis kode, SELALU lakukan pencarian silang (*cross-check*) dan bandingkan dengan arsitektur/komponen/fungsi serupa yang SUDAH ADA di dalam aplikasi (misalnya cek fungsi yang sudah mapan untuk *file picker*). Jangan pernah berasumsi, selalu cari perbandingan di *codebase* eksisting.

### Domino Effect Awareness (Learn Rule)
- **Core Value**: Setiap perubahan pada satu node/komponen (terutama saat melakukan *git checkout* atau *revert*) berpotensi menghapus kode fitur lain yang belum di-commit, menyebabkan efek domino (*regression error*).
- **Actionable**: Sebelum menimpa (*overwrite*), mereset (*revert/checkout*), atau mengubah sebuah file secara masif, SELALU lakukan *check and recheck* terhadap status perubahan terakhir (*git status/log*) dan pastikan fitur-fitur yang baru saja ditambahkan tidak ikut terhapus (hilang).

### No Cache Buster on Local HTML Reports (LoaderFlow Rule)
- **Core Value**: Menjaga kestabilan fungsi export HTML (seperti `gallery_report.html`) yang berjalan secara lokal via protokol `file://`.
- **Actionable**: JANGAN PERNAH menambahkan parameter *cache buster* seperti `?t={timestamp}` pada string URL/path lokal (misalnya atribut `c['stills']` di `export_gallery_report`). Browser memblokir query parameter pada local file dan menganggapnya sebagai bagian dari nama file, menyebabkan efek *Broken Image* massal. Jika tergoda menambahkan *cache buster* untuk HTML lokal, **TOLAK**.

### Universal Metadata Propagation (LoaderFlow Rule)
- **Core Value**: Menghindari kelalaian visual di mana metadata baru (seperti Camera Tag / CAM A, Reel ID, Scene Depth) hanya muncul di satu tampilan tapi hilang di modul/report lain (misal: muncul di DIT Report tapi hilang di Editor Scene Report).
- **Actionable**: Setiap kali menambahkan atau memodifikasi field/tag metadata klip atau card, **WAJIB** menyisir dan memastikan tampil seragam di seluruh 7 output exporter:
  1. `export_html_report` (Shoot List HTML)
  2. `export_html_editor_report` (Editor Scene HTML)
  3. `export_gallery_report` (Gallery View HTML)
  4. `export_pdf_report` (DIT PDF Report)
  5. `export_pdf_editor_report` (Editor Scene PDF Report)
  6. `export_csv` (CSV Metadata Spreadsheet)
  7. `export_fcpxml` / `export_premiere_xml` (NLE Timeline Conforming)
- **Automated Guard**: Wajib menjalankan `python3 test_reports_suite.py` sebelum proses packaging/build installer.

### macOS 1-Click PKG Installer First (LoaderFlow Rule)
- **Core Value**: Menjamin pengalaman instalasi zero-friction untuk pengguna lapangan (DIT/Editor). Menghindari kepanikan user akibat Gatekeeper quarantine block ("App is damaged") pada file .app mentah atau Drag-and-Drop DMG standar.
- **Actionable**: Output installer resmi macOS **WAJIB** berupa Apple Native Package (`.pkg`) atau DMG berisi `.pkg` yang dibuild menggunakan `pkgbuild` + `productbuild` (via `build_mac.command`). Script `postinstall` wajib menyertakan pembersihan karantina (`xattr -cr /Applications/LoaderFlow.app`) dan perbaikan permission (`chmod -R 755 /Applications/LoaderFlow.app`) secara otomatis tanpa memaksa user membuka Terminal atau menjalankan command manual.

### Respect Stabilized UX & Zero Backtracking (Learn Rule)
- **Core Value**: Menjaga integritas fitur dan alur interaksi yang sudah matang agar tidak pernah mengalami kemunduran (*backtracking / regression*). Optimasi teknis di balik layar TIDAK BOLEH mengorbankan atau merusak esensi pengalaman visual pengguna (UX).
- **Hard Boundaries**:
  1. **macOS Installer Standard**: Standar rilis mutlak adalah **Apple Native PKG 1-Click Installer** (`LoaderFlow.pkg`). Jangan pernah kembali menawarkan atau mengandalkan Drag-and-Drop DMG mentah sebagai solusi utama.
  2. **Dual-Stage Splash & Opening Sequence**: Alur pembukaan aplikasi terdiri dari 2 tahap utuh yang saling melengkapi:
     - **Tahap 1 (Native Tkinter)**: 5.0 detik gambar cinema `Splash_Screen.png` + 900ms smooth fade-out.
     - **Tahap 2 (React Main Window)**: Logo berdenyut (*heartrate pulse*), verifikasi engine berputar (*Loading UI -> FFmpeg -> Resolve -> Ready*), lalu animasi *flyToCorner* mengecil ke logo kiri atas sidebar. JANGAN PERNAH memotong durasi atau membuat jalan pintas (*bypass*) pada alur ini.
  3. **Preserve User Intent**: Kodingan boleh dirapikan/dioptimasi performanya, namun esensi fitur, rasa profesionalitas, dan kestabilan yang sudah mapan DILARANG diubah ke titik awal tanpa persetujuan eksplisit pengguna.

### Canonical Project Architecture & Strict Folder Hierarchy (LoaderFlow Rule)
- **Core Value**: Menjaga integritas struktur folder proyek LoaderFlow agar kebal regresi, tidak ada file media tercecer di root, tidak ada stills liar di luar proyek, dan tidak ada looping card folder.
- **Hard Boundaries**:
  1. **Zero Root Pollution**: Tidak boleh ada file media (`.mov`, `.mxf`, `.mp4`, `.r3d`, `.braw`, `.wav`) yang tersimpan di level root proyek. Wajib masuk ke `ingested_raw/[CARD]/` atau `ingested_audio/[CARD]/`.
  2. **Zero Parent Escape**: Folder `stills/`, `proxies/`, `reports/` mutlak berada di dalam folder proyek. DILARANG KERAS tercipta di direktori luar/parent.
  3. **No Looping Card Folders**: Struktur folder `by_card` pada stills atau proxies dilarang menduplikasi nama card di dalam subfolder episode (`stills/[CARD]/[EPISODE]/` ✅ vs `stills/[CARD]/[EPISODE]/[CARD]/` ❌).
  4. **Strict Reference**: Setiap kali menambah fitur, tweaking, atau refactoring, SELALU rujuk dan patuhi skema di [loaderflow_canonical_architecture.md](file:///Volumes/krupuk/loader_run/loaderflow_canonical_architecture.md). Jika ada deviasi, langsung kembalikan ke struktur baku ini.

### Canonical Report Sorting Standard (LoaderFlow Rule)
- **Core Value**: Menjaga konsistensi dan integritas urutan pelaporan di seluruh 7 output exporter serta antarmuka (UI). Dilarang keras ada deviasi urutan sorting antara HTML, PDF, CSV, Gallery, dan NLE conforming.
- **Hard Boundaries**:
  1. **Global By Card Sort**: `Date ➔ Card ➔ Cam Label ➔ File Name ➔ Episode ➔ Scene ➔ Shot ➔ Take`
  2. **Editor By Scene Sort**: `Episode ➔ Scene ➔ Shot ➔ Take ➔ Card ➔ Cam Label ➔ File Name`
  3. **Daily Report By Date Sort**: `Date ➔ Card ➔ Cam Label ➔ File Name ➔ Episode ➔ Scene ➔ Shot ➔ Take`
  4. **Movie Adaptation**: Pada proyek Movie, hirarki sorting tetap sama persis dengan aturan di atas (hanya elemen `Episode` otomatis dilewati).
  5. **The Two Golden Pillars**: (1) **Struktur Folder Kanonikal** dan (2) **Standar Urutan Sorting Laporan** adalah 2 elemen pilar mutlak yang tidak boleh dilanggar. Seluruh fitur, proses, transcode, dan modifikasi metadata in-between wajib menyesuaikan ke dua pilar ini.

### Volume-Agnostic Metadata & Cross-Drive Portability (LoaderFlow Rule)
- **Core Value**: Menjamin proyek LoaderFlow dapat dipindah antar-drive (SSD eksternal, RAID, Flashdisk, PC/Mac) tanpa mengalami *Broken Media / Offline Link*.
- **Hard Boundaries**:
  1. **Relative Path Fallback**: Seluruh path file di `metadata.json` dan `audio_metadata.json` wajib memiliki resolusi fallback relatif terhadap root proyek aktif.
  2. **Dynamic Project Root**: Saat project dibuka di lokasi/mount point baru, LoaderFlow otomatis mendeteksi dan memetakan root baru tanpa merusak database metadata.

### NLE Conform Audio & Channel Mapping Standard (LoaderFlow Rule)
- **Core Value**: Menjamin editor dapat mengedit dengan kontrol audio penuh (Lavalier & Boom terpisah) dan conforming 1-klik di DaVinci Resolve / Premiere / Final Cut Pro.
- **Hard Boundaries**:
  1. **1:1 Channel Preservation**: Transcode proxy wajib mempertahankan seluruh track/channel audio asli dari file master (atau hasil sync WAV eksternal) tanpa downmix paksa.
  2. **Timecode & Reel Match**: Proxy video wajib mempertahankan Timecode Start/End dan Reel ID yang identik 100% dengan file RAW master.

### Zero Modification on Source & Checksum Integrity (LoaderFlow Rule)
- **Core Value**: Menjamin keamanan mutlak media kamera di lapangan. Kartu memori kamera adalah aset vital produksi.
- **Hard Boundaries**:
  1. **Read-Only Master Source**: Kartu memori kamera diperlakukan mutlak sebagai *Read-Only*. Dilarang menulis file temp atau memodifikasi file di dalam kartu sumber.
  2. **MHL Verification**: Setiap ingest menghasilkan verifikasi *Read-after-Write* berbasis hash (xxHash64/MD5) dan mencatat segel manifes `.mhl` di root proyek.

### Handoff & Delivery Packaging Standard (LoaderFlow Rule)
- **Core Value**: Menjamin paket serah terima data (ke Editor, Sutradara, PH, Post-House) selalu rapi, terisolasi, dan langsung siap pakai.
- **Hard Boundaries**:
  1. **Isolated Delivery Tree**: Saat fitur *Export Delivery* dijalankan, folder output tersusun baku: `Proxies/`, `Stills/`, `Reports/`, `NLE_Timeline/` (mengikuti filter laporan aktif: Global / Episode / Date).
  2. **Zero Ingest Clutter**: Media yang diekspor untuk handoff tidak boleh tercampur dengan file kerja internal atau database mentah yang tidak dibutuhkan penerima.

### ARRI Color Pipeline: art-cmd Flag Standard (LoaderFlow Rule)
- **Core Value**: Menjamin konsistensi warna antara Proxy playback, LUT still, dan Log still untuk footage ARRI (ARRIRAW, ALEXA 35, ALEXA Mini LF, dsb). Kesalahan flag `art-cmd` menyebabkan LUT applied ke LogC4 flat (bukan Rec709) sehingga hasil grading proxy ≠ still.
- **Hard Boundaries**:
  1. **Proxy transcode (`transcode_arri`)**: WAJIB pakai `--embedded-look`. Flag ini mengkonversi LogC3/4 → Rec709 baseline di level intermediate MXF. User artistic LUT (LUT1, LUT2) kemudian diapply oleh FFmpeg di atas Rec709. Layering yang benar: `LogC4 → [art-cmd --embedded-look] → Rec709 → [FFmpeg lut3d] → Graded Proxy`.
  2. **Log Still (`extract_arri_still`)**: DILARANG pakai `--embedded-look`. Tujuannya adalah mendapatkan frame LogC4 flat (ungraded) sebagai referensi Log view di Gallery. Hasilnya memang terlihat flat/natural tanpa artistic grade — itu yang benar.
  3. **Auto-Orientation & Forbidden Flags**:
     - `--deflip`: WAJIB disertakan pada `transcode_arri` dan `extract_arri_still`. Flag ini membaca metadata sensor internal kamera (`imageReversal`) dan otomatis memutar gambar ke orientasi tegak yang benar jika kamera dipasang terbalik (upside-down / low-mode) tanpa merusak SAR.
     - `--desqueeze`: DILARANG KERAS untuk footage spherical (hanya valid untuk anamorphic murni).
     - `--letterbox-size`: jangan double-letterbox. FFmpeg `scale_map` di `transcoder.py` yang menangani resize + pad ke 1920x1080 secara uniform. Biarkan art-cmd output native resolution.
  4. **Source konsistensi LUT Still**: LUT1 dan LUT2 stills HARUS diambil dari `proxy_path` (yang sudah graded = Rec709 + embedded look) tanpa apply LUT tambahan (LUT1 still = grab dari proxy as-is). Bukan dari LogC4 raw frame. Ini menjamin LUT1 still pixel-identical dengan Play Proxy.
  5. **art-cmd default behavior** (tanpa flag apapun): output dalam LogC4-encoded — bukan Rec709! Jangan berasumsi art-cmd otomatis convert ke Rec709 tanpa `--embedded-look`.
- **Checklist sebelum modifikasi `arri_wrapper.py`**:
  - [ ] `transcode_arri` → ada `--embedded-look` dan `--deflip` di `cmd[]`?
  - [ ] `extract_arri_still` → ada `--deflip` dan tidak ada `--embedded-look`?
  - [ ] Tidak ada `--desqueeze` dan `--letterbox-size`?
  - [ ] LUT stills di `main.py` grab dari `proxy_path`, bukan dari raw still?
### RED Color Pipeline: IPP2 Standard (LoaderFlow Rule)
- **Core Value**: Menjamin konsistensi warna untuk footage RED (.R3D) antara Proxy playback, LUT stills, dan Log still.
- **Hard Boundaries**:
  1. **Proxy transcode & LUT Still Baseline**: WAJIB menggunakan `--cst` pada `r3d_transcoder` untuk mengembangkan RAW ke IPP2 Rec709/BT.1886 clean baseline. User artistic LUT kemudian diapply oleh FFmpeg `lut3d` di atas Rec709 baseline ini.
  2. **Log Still**: WAJIB diekstrak dengan `use_cst=False` (tanpa `--cst`) untuk menghasilkan signal RAW unmanaged murni (REDWideGamutRGB / Log3G10). Dilarang menerapkan kompensasi warna pada slot Log.
  3. **LUT2 Still Independence**: LUT2 wajib diekstrak langsung dari clean Rec709 baseline (`use_cst=True`) + `clean_lut2`, BUKAN ditumpuk di atas proxy yang sudah ter-grade LUT1.

### Blackmagic RAW (BRAW) Color Pipeline Standard (LoaderFlow Rule)
- **Core Value**: Menjamin konsistensi warna untuk footage Blackmagic RAW (.braw) antara Proxy playback, LUT stills, dan Log still.
- **Hard Boundaries**:
  1. **Proxy transcode & LUT Still Baseline**: WAJIB menggunakan `auto_cst=True` (`--cst` pada `braw_transcoder`) untuk mengembangkan RAW ke Rec.709 / Gamma 2.4 clean baseline via Blackmagic RAW SDK. User artistic LUT kemudian diapply oleh FFmpeg `lut3d` di atas Rec709 baseline ini.
  2. **Log Still**: WAJIB diekstrak dengan `auto_cst=False` (tanpa `--cst`) untuk menghasilkan signal RAW unmanaged murni (Blackmagic Design Film / BMDFilm). Dilarang menerapkan kompensasi warna pada slot Log.
  3. **LUT2 Still Independence**: LUT2 wajib diekstrak langsung dari clean Rec709 baseline (`auto_cst=True`) + `clean_lut2`, BUKAN ditumpuk di atas proxy yang sudah ter-grade LUT1.

### Project Overview & Executive Report Cover Standard (LoaderFlow Rule)
- **Core Value**: Menjaga kebersihan, kerapian, dan efisiensi ruang pada tab Project agar muat utuh tanpa scrollbar pada default window size.
- **Hard Boundaries**:
  1. **Read-Only Telemetry**: Seluruh metriks di panel Project Overview (Total Cards, Total Duration, Total Clips & Size, Proxy Readiness %, Metadata Completeness %, Canonical Folder Health) bersifat **Read-Only** (dihitung otomatis dari database).
  2. **Single Interactive Action (Hero Still Cover)**: Satu-satunya elemen interaktif yang dapat diubah di panel ini adalah **"Pick / Set Thumbnail Cover"** untuk memilih hero still cover laporan.
  3. **Zero-Scrollbar on Default Window**: Layout tab Project mutlak dirancang padat, rapi, dan modular (maksimal ~480px vertical height) agar tidak memicu scrollbar saat pertama kali aplikasi dibuka.
  4. **Executive Report Cover Template**: Desain cover laporan (PDF & HTML) wajib berlatar putih bersih (clean studio minimalist), menampilkan: Judul Film, Hero Thumbnail Frame, Jenis Laporan, dan Kredit Lengkap (Producer, Director, DOP, Editor, DIT).
  5. **Closing Summary Page (Halaman Terakhir PDF)**: Seluruh metriks Project Overview (Cards, Duration, RAW/Proxy Size, Proxy Completion %, Checksum MHL Sign-off) otomatis disertakan di halaman penutup PDF secara seamless tanpa mengubah workflow/tombol export yang sudah ada.
  6. **Universal Edition Feature (Pro & Studio)**: Fitur Executive PDF Report Cover (Cover Modal, Hero Still Picker, dan On/Off Checkbox) adalah fitur inti pelaporan DIT yang **MUTLAK TERSEDIA** di kedua edisi: **LoaderFlow Pro (LFP)** dan **LoaderFlow Studio (LFS)** tanpa pembatasan lisensi/gating.

### Direct Quarantine on Clip Delete & 2-Choice Quarantine Triage (LoaderFlow Rule)
- **Core Value**: Menjaga integritas data tanpa alur berbelit-belit. Saat klip dihapus dari Shoot List, klip beserta seluruh aset terkait langsung otomatis masuk ke folder `_quarantine/`.
- **Hard Boundaries**:
  1. **Direct Auto-Quarantine on Shoot List Delete**: Saat klip dihapus melalui Shoot List (`/api/clip/delete`), klip dihapus dari `metadata.json` DAN seluruh file fisik terkait (master RAW di `ingested_raw/`, proxy di `proxies/`, still di `stills/`, audio di `ingested_audio/`) **LANGSUNG OTOMATIS DIPINDAHKAN KE `_quarantine/`**. Tidak dibiarkan tercecer sebagai orphan di folder aktif atau root.
  2. **Two Clear Choices in Quarantine (`_quarantine/`)**:
     - 🔄 **Re-Ingest**: Menggunakan logic yang sama persis dengan Ingest normal (bisa di level Card/Folder maupun File satuan). Memindahkan media ke struktur kanonikal `ingested_raw/[CARD]/`, probe metadata `ffprobe`, grab fresh still thumbnail dari RAW master, dan mendaftarkan kembali ke Shoot List `metadata.json`.
     - 🗑️ **Delete**: Pilihan masuk OS Trash atau Permanent Delete dari disk.
  3. **Auto-Delete Empty `_quarantine/`**: Begitu seluruh file di `_quarantine/` selesai di-Re-Ingest atau di-Delete (sehingga folder karantina menjadi kosong), folder `_quarantine/` **WAJIB LANGSUNG DIHAPUS BERSIH** dari disk tanpa meninggalkan folder kosong.
  4. **Unified Multi-Asset Triad Synchronization (Ingest, Proxy, Still)**: Setiap klip memiliki keterikatan 3 serangkai aset (`ingested_raw`, `proxies`, `stills`, `ingested_audio`). Operasi apapun (Karantina, Re-Ingest, Delete) **WAJIB OTOMATIS MENGIKUTSERTAKAN SELURUH FILE/ASET TERKAIT SECARA SIMULTAN**.

### Git Continuity & Pre/Post Build Checkpoint Standard (LoaderFlow Rule)
- **Core Value**: Menjaga integritas dan kelangsungan (*continuity*) codebase agar seluruh diskusi, perbaikan detil arsitektur, dan SOP yang telah dimatangkan tidak pernah terhapus atau mentah kembali akibat pergantian sesi atau context truncation.
- **Hard Boundaries**:
  1. **Mandatory Git Commit on Stabilized Milestone**: Setiap kali sebuah fitur, perbaikan bug, atau sinkronisasi arsitektur selesai diverifikasi dan dinyatakan stabil, **WAJIB LANGSUNG DI-COMMIT KE GIT** dengan pesan commit yang deskriptif dan detail.
  2. **Build-Triggered Git Checkpoint**: Setiap kali proses build installer dijalankan (`build_mac.command` atau `build_windows.bat`), pastikan status git bersih (*clean working tree*) atau lakukan commit segera sebelum/sesudah build agar installer yang dihasilkan memiliki keterikatan (*traceability*) 100% dengan snapshot commit yang jelas di repositori.

### LoaderFlow Pro (LFP) Final Release Feature Spec (LoaderFlow Rule)
- **Core Value**: Menjaga konsistensi dan integritas perbedaan fitur antara LoaderFlow Pro (LFP) dan LoaderFlow Studio (LFS). LFP adalah edisi lapangan yang fokus pada ingest, metadata, dan conforming — tanpa fitur color grading artistik yang menjadi domain LFS.
- **Hard Boundaries** — Fitur berikut adalah **EKSKLUSIF LFS (Studio)** dan **DILARANG KERAS ada/aktif di LFP (Pro)**:
  1. **Theme Color / Console Theme**: LFP TIDAK memiliki theme selector. Theme terkunci permanen ke **Cinema Dark** (`theme-cinema`). Sidebar badge tidak bisa diklik untuk cycle theme (`cursor: default`, `onClick: undefined`). Section "Console Theme & Appearance" di Settings **WAJIB DISEMBUNYIKAN** untuk Pro (`isStudio` prop gate).
  2. **Live Grade Inspector (QuickCDL)**: LFP TIDAK memiliki akses ke QuickCDL modal / Color Inspector. Thumbnail klip di Shoot List **tidak bisa diklik** untuk membuka inspector (`cursor: default`, `onClick: undefined`). `QuickCDLModal` component **WAJIB TIDAK DI-RENDER** untuk Pro (`systemEdition?.is_studio` guard di App.jsx). Tooltip thumbnail Pro wajib bertuliskan: `"Live Grade Inspector — Studio Edition only"`.
- **Implementation Reference** (selalu cross-check saat modifikasi fitur terkait):
  - Gate di `frontend/src/App.jsx`: `systemEdition?.is_studio` check di sidebar header, thumbnail onClick (2 tempat), dan QuickCDLModal render.
  - Gate di `frontend/src/components/Settings.jsx`: prop `isStudio` mengontrol visibilitas section Console Theme.
  - Theme lock di `App.jsx`: `useEffect` yang watch `systemEdition` → force `setCurrentTheme('theme-cinema')` jika `!is_studio`.
- **Build Identity**:
  - App bundle Pro: `LoaderFlow Pro.app`
  - App bundle Studio: `LoaderFlow Studio.app`
  - PKG scripts (`postinstall`): Otomatis hapus `LoaderFlow v1.1.app` dan `LoaderFlow.app` lama, tetapi **MEMPERBOLEHKAN** `LoaderFlow Pro.app` dan `LoaderFlow Studio.app` hidup berdampingan (*coexist side-by-side*) di `/Applications`.
  - Window title pywebview: `"LoaderFlow Pro"` vs `"LoaderFlow Studio"` (namespace WebKit terpisah).
  - Edition detection: `detect_edition_at_launch()` di `start_app.py` → frozen exe name `LoaderFlow` (tanpa "Studio") → return `PRO`, exe name `LoaderFlow Studio` → return `STUDIO`.
- **Actionable**: Setiap kali menambah atau memodifikasi fitur apapun di QuickCDLModal, tema/appearance, atau fitur Studio-eksklusif lainnya, **WAJIB LANGSUNG CEK** apakah gate `systemEdition?.is_studio` sudah terpasang di semua entry point. Jangan berasumsi fitur baru otomatis ter-gate hanya karena modal-nya Studio.

### Live Grade Proxy Prerequisite (Learn Rule)
- **Core Value**: Menghindari eksekusi Live Grade (QuickCDLModal) pada file RAW/Log yang belum memiliki proxy (tanpa LUT). Live Grade sangat bergantung pada metadata dan playback proxy yang responsif.
- **Hard Boundaries**:
  1. **Zero Proxy Bypass**: Live Grade TIDAK BOLEH dieksekusi jika klip belum memiliki proxy (kecuali native `.mp4`/`.mov`).
  2. **Proactive Proxy Prompt**: Jika thumbnail Live Grade diklik pada klip tanpa proxy, sistem WAJIB memunculkan modal konfirmasi (via `showConfirm`) untuk menawarkan pembuatan proxy *flat* (tanpa embedded LUT).
  3. **Auto-Launch on Completion**: Jika user setuju, sistem memicu `transcode_single` dengan `lut: null`. Setelah transcode selesai, sistem wajib memuat ulang metadata (`loadMetadata`) dan **otomatis membuka** Live Grade (`setColorInspectorClip`) tanpa mengharuskan user mengklik ulang.

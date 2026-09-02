# LoaderFlow - Development Roadmap

Roadmap ini disusun sebagai panduan pengembangan LoaderFlow ke depannya. Fokus utama saat ini adalah memastikan stabilitas aplikasi di lapangan, sebelum berekspansi ke fitur *advanced*, rilis *cross-platform*, dan komersialisasi internasional.

---

## Phase 1: Field Testing & Stability (Status: Completed)
*Fokus: Mengumpulkan feedback dari penggunaan nyata di lapangan (khusus pengguna Mac Intel).*

- [x] **Data Integrity (Checksum)**: Menambahkan verifikasi *hash* (xxHash/MD5) saat *copy* file (Ingest) untuk memastikan 100% data bit-for-bit sama antara Card dan Master Drive.
- [x] **Thermal & Transcode Optimization**: Memantau laporan *overheating* atau performa GPU yang *stuck* saat FFmpeg melakukan proses transcode di Mac Intel tua. *(Note: Untuk Mac dengan prosesor Apple Silicon / M-Series, default setting akan diubah menjadi full GPU acceleration tanpa batasan thermal, karena arsitektur M-Series jauh lebih efisien).*
- [x] **UX/UI Polish & Assets**: Merapikan UI, implementasi ikon baru, *Splash Screen*, dan tata letak tombol Transcode.
- [ ] **Hardware-Aware Bus Topology & Adaptive Ingest Engine (Public Release Candidate)**:
  - Deteksi otomatis bus interface (USB, Thunderbolt, PCIe NVMe, SATA) via 10ms native plist inspection.
  - **Shared USB Bus Safety Switcher**: Deteksi otomatis bottleneck controller USB saat beberapa drive berbagi bus USB yang sama (misal di iMac 2015 / USB Hub).
  - **Smart Segregated / Parallel Dynamic Ingest**: Memilih otomatis mode copy optimal untuk mencegah controller crash/disconnect dan drop speed pada Mac lama.

---

## Phase 2: Core Feature Enhancements (Status: Completed)
*Fokus: Mengembangkan fitur-fitur profesional berdasarkan standar industri paska produksi.*

- [x] **Project Type & Folder Structure**: Pembagian *Project Movie* & *Project TV/Serial* (dengan hierarki Episode).
- [x] **Advanced Transcode Settings**: Pilihan resolusi proxy, codec, dan implementasi **Dual Engine (FFmpeg & DaVinci Resolve)**. FFmpeg sudah mendukung *Burn-in LUT* dan *Metadata Text Overlays*.
- [x] **Auto Color Space Transform (CST)**: Normalisasi warna Rec.709 otomatis untuk kamera standar (Sony S-Log3, Canon Log, dll via FFmpeg zscale) dan RAW format (RED, ARRI, BRAW).
- [x] **Audio Syncing**: Sinkronisasi file audio (WAV) dengan metadata Timecode video.
- [x] **Project Management**: Manajemen histori "Recent Projects".
- [ ] **Project Overview Dashboard & Executive Report Cover (Official Release Milestone)**:
  - **Read-Only Telemetry**: Total Cards, Total Clips & Master Size, Total Duration, Proxy Readiness %, Metadata Completeness %, dan Canonical Folder Health.
  - **Single Interactive Action**: Hero Thumbnail Still Picker untuk cover laporan.
  - **Zero-Scrollbar Layout**: Desain ultra-clean berstandar studio yang muat utuh pada ukuran window default.
  - **Executive Cover & Closing Summary Template**: Halaman 1 Cover putih minimalis (Judul Film, Hero Still, Jenis Laporan, Crew Credits) & Halaman Terakhir Production Overview Summary tanpa mengubah workflow pembuatan PDF yang sudah ada.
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

## Phase 4: NLE Integrations & Universal Interchange (Status: Completed / Production Ready)
*Fokus: Memperdalam integrasi LoaderFlow dengan seluruh ekosistem NLE industri paska produksi (DaVinci, Premiere, FCPX, Avid, Flame, Lightworks, Kdenlive).*

- [x] **Final Cut Pro XML (.fcpxml)**: Native FCPXML export dengan mapping Scene/Shot/Take, audio sync, dan proxy path.
- [x] **Premiere Pro & DaVinci XML (.xml)**: Standard Final Cut Pro 7 XML lingua-franca untuk conforming timeline multi-track di Adobe Premiere, DaVinci Resolve, Autodesk Flame, dan Lightworks.
- [x] **Avid Log Exchange (.ale) Exporter (V2 Studio Target)**:
  - Generate format tabel teks `.ale` resmi Avid Media Composer.
  - Memungkinkan asisten editor di studio Avid meng-import dan menautkan metadata (Scene, Shot, Take, Camera, FPS, Reel, Look, Editor, Notes) ke master bin hanya dengan 1 klik *Merge ALE*.
- [x] **Universal CMX 3600 EDL (.edl) Exporter (V2 Studio Target)**:
  - Export cut-list timeline standar universal tape-to-tape yang kompatibel dengan seluruh software editing lawas maupun modern.
- [x] **OpenTimelineIO (.otio) Engine (V2 Studio Target)**:
  - Mengintegrasikan library standar terbuka Pixar / Academy Software Foundation.
  - 1-click bridge yang secara otomatis dapat dikonversi menjadi Avid AAF, Flame XML, Resolve Timeline, Kdenlive project, hingga Blender Sequence Editor.
- [x] **External Monitor Preview Routing**: Fitur preview antarmuka ke *secondary monitor* untuk kemudahan pengecekan visual di lapangan.
- [x] **SpeedFlow (SF) Integration**: Integrasi *seamless* dengan ekosistem SpeedFlow (hanya tersedia di versi **Studio**).
  - **3 Frame Grab Still**: Mengekstrak 3 frame penting (Clapper, *In point*, *Out point*) secara otomatis **setelah** proses *transcode*. Tiga frame penanda ini akan dikirim ke SpeedFlow sehingga langsung menjadi *rough cut offline* yang akurat.
- [x] **Broadcast Monitor Output (DeckLink / Blackmagic Desktop Video API)**: Memungkinkan video *playback* diarahkan secara native ke DeckLink Card/SDI monitor untuk referensi akurasi warna bertaraf profesional (Dual Engine WebGL + Multithreaded C++ DeckLink Playout 60fps).
- [x] **Live Input Grade & On-Set Look Bridge (V2 Studio Milestone)**:
  - **Dedicated Sub-Tab**: Tab `[ 🔴 Live Feed / Live Grade ]` sebelum tab Ingest dengan tampilan kontrol yang identik dan konsisten dengan QuickCDL Inspector saat ini.
  - **Hardware Flow (SDI In ➔ In-Memory Color Engine ➔ SDI Out)**: Menerima sinyal Log dari kamera via SDI In (DeckLink Quad 2 / UltraStudio), memproses CDL / 3D LUT / False Color secara real-time dengan ultra-low latency (< 1 frame), lalu mem-broadcast sinyal graded ke monitor DOP / Sutradara (SDI Out).
  - **Zero-Storage Look & Still Staging**: Tidak merekam file video RAW berukuran ratusan GB dari live stream (kamera tetap merekam RAW internal resolusi penuh di kartu memori), melainkan menyimpan aset intelijen warna: file `.cdl`, `.cube`, snapshot frame JPG still referensi, dan tag metadata (Scene, Shot, Take, Cam Label, Timecode).
  - **The Ingest Metadata Bridge**: Saat kartu kamera selesai di-offload di tab Ingest, LoaderFlow otomatis menyinkronkan (*Auto-Match* atau *1-Click Session Bank*) look yang dibuat saat syuting langsung ke klip RAW master dan proxy transcode.

- [x] **DaVinci Resolve API 2.0 Automation**: Otomatisasi pembuatan *Timeline* dan me-link proxy secara otomatis di DaVinci Resolve Studio.

---

## 🏛️ The Tri-Pillar Production Ecosystem (Studio Architecture)
*Pola arsitektur komputasi terdistribusi untuk post-house dan set syuting profesional, memisahkan beban kerja ke mesin yang tepat tanpa bottleneck.*

```text
                  ┌─────────────────────────────────┐
                  │   HIGH-SPEED SHARED STORAGE     │
                  │   (10GbE NAS / Thunderbolt RAID)│
                  │   [Canonical Project Structure] │
                  └──────────────┬──────────────────┘
                                 │
         ┌───────────────────────┼───────────────────────┐
         │                       │                       │
         ▼                       ▼                       ▼
┌──────────────────┐    ┌──────────────────┐    ┌──────────────────┐
│  MESIN 1: DIT    │    │ MESIN 2: EDITOR  │    │ DEVICE 3: MOBILE │
│   (LoaderFlow)   │    │   (SpeedFlow)    │    │ (LF Observer)    │
│                  │    │                  │    │                  │
│ • Offload Card   │    │ • Story Telling  │    │ • Sutradara/DoP  │
│ • Checksum MHL   │    │ • Keyboard-First │    │ • iPad / Tablet  │
│ • Transcode CST  │    │ • 60fps Realtime │    │ • Split LUT & Log│
│ • Audio Sync     │    │ • Instant Rough  │    │ • Live Rating OK │
│ • Delivery Pack  │    │   Cut Assembly   │    │ • Proxy Review   │
└──────────────────┘    └──────────────────┘    └──────────────────┘
```

### 1. Dedicated Hardware Separation (Anti-Bottleneck)
- **Mesin 1 (DIT Station - LoaderFlow)**: Bekerja mandiri menghandle komputasi berat (Ingest paralel, hashing xxHash, multi-threaded transcode 4K/8K, audio sync FFT) tanpa mengganggu kelancaran playback editor.
- **Mesin 2 (Editor Station - SpeedFlow)**: Bekerja mandiri menghandle timeline NLE ultra-ringan 60fps realtime, keyboard-first storytelling, tanpa terbebani background rendering DIT.
- **Device 3 (Video Village - Observer Web Portal)**: Sutradara, DoP, Produser, Script Supervisor mengakses webapp responsif di iPad/HP via Wi-Fi lokal untuk review still split-screen LUT, rating take, dan proxy stream.

### 2. Single Source of Truth via Shared Storage (NAS / SAN / DAS)
- Seluruh aplikasi merujuk ke **Struktur Proyek Kanonikal LoaderFlow** yang sama (`ingested_raw`, `proxies`, `stills`, `metadata.json`).
- Begitu DIT selesai meng-ingest Card baru di LoaderFlow, klip langsung otomatis muncul di bin SpeedFlow editor secara live.

### 3. Seamless Companion Bridge Protocol
- LoaderFlow menyediakan tombol 1-klik **`🎬 Open in SpeedFlow`** dan **`⚡ Send to SpeedFlow Rough-Cut`** untuk menembakkan manifes klip dan 3-point markers (Clapper, In, Out) ke SpeedFlow secara instan.

---

## Phase 5: Studio-Grade & Netflix Compliance
*Fokus: Mengakomodir standar sertifikasi Netflix dan industri layar lebar internasional.*

- [x] **Centralized Atomic Metadata Writer & Recovery**: Proteksi write `metadata.json` dengan locking, physical hardware flush (`fsync`), dan auto-restore `.bak` jika file korup.
- [x] **macOS PowerAssertionGuard (Caffeinate Sleep Prevention)**: Menjaga sistem tetap aktif saat proses Ingest & Transcode berjalan, mencegah idle/deep sleep saat laptop ditinggal.
- [x] **1-Click Solid Metadata Confirmation**: Kunci konfirmasi metadata deterministik tanpa race-condition.
- [x] **Universal Editor / Supervisor Metadata**: Propagasi metadata Editor ke seluruh 7 output exporter (HTML Shoot List, HTML Editor, Gallery, PDF DIT, PDF Editor, CSV, XML).
- [x] **MHL (Media Hash List) Generation**: Pembuatan file `.mhl` (standar ASC MHL) sebagai segel digital keutuhan data.
- [x] **Multi-Destination Offload**: Ingest simultan (paralel) ke beberapa drive (Primary, Backup).
- [x] **PDF Reporting Suite**: Otomatisasi generate DIT & Editor Scene Report dalam bentuk PDF lengkap dengan Page Breaks, Timecode Range, Card Grouping, dan Editor labels.
- [x] **HTML Gallery & Shoot List**: Laporan interaktif HTML (*Shoot List* dan *Gallery*) yang juga dikelompokkan berdasarkan struktur Card & Scene.
- [x] **Native RAW Integration (BRAW, R3D, ARRIRAW)**: Mengintegrasikan SDK resmi pabrikan ke dalam *engine*.

---

## Phase 6: Legal & License Audit (Status: Completed / Production Ready)
*Fokus: Memastikan LoaderFlow aman dari tuntutan hak cipta dan pelanggaran lisensi Open-Source sebelum dirilis secara internasional/komersial.*

- [x] **Audit Distribusi FFmpeg (GPL/LGPL)**: 
  - Saat ini LoaderFlow memanggil FFmpeg via CLI (subprocess) sebagai *mere aggregation* (aman dari GPL virus).
  - *Tugas:* Tetap menyertakan dokumen lisensi GPL FFmpeg di dalam aplikasi.
- [x] **Audit Python Dependencies**:
  - Memastikan seluruh dependensi menggunakan lisensi komersial terbuka (MIT, BSD, Apache 2.0).
- [x] **Pemilihan Lisensi LoaderFlow & About Page**:
  - Halaman khusus **About** di dalam UI LoaderFlow yang memuat semua *acknowledgment* bagi pemegang lisensi.
- [x] **Engine & SDK Manager (Standalone Installer Module)**:
  - UI "Plugin Manager" in-app untuk mengunduh FFmpeg dan mengarahkan path RED/ARRI/BRAW SDK secara mandiri (*Bring Your Own File*).

---

## Phase 7: Automated Updates & Vendor Sync
*Fokus: Memastikan software tidak usang saat vendor merilis pembaruan.*

- [ ] **Source SDK Updater Mechanism**: Modul deteksi pembaruan SDK kamera terbaru.
- [ ] **Rolling Update Architecture (Core/Launcher Separation)**: Memisahkan *compiled binary* (Launcher) dengan *source code* (Core Logic Python & JS) untuk pengiriman update OTA via GitHub/S3.

---

## Phase 8: Commercial Release Strategy (Version 1: Pro vs Studio Edition)
*Fokus: Membagi lini produk Versi 1 ke dalam varian yang disesuaikan dengan kebutuhan alur kerja lapangan (Field) dan rumah produksi (PH / Studio).*

### 🏷️ Perbandingan Varian: LoaderFlow Pro vs LoaderFlow Studio (Version 1)

| Fitur & Kapabilitas | 🚚 LoaderFlow Pro (v1.1) | 🎬 LoaderFlow Studio (v1.1) |
| :--- | :---: | :---: |
| **Target Pengguna** | DIT Lapangan, Data Wrangler, Asisten Kamera | Production House (PH), High-End DIT, Post Studio |
| **Checksum Verification (xxHash64, MD5, SHA1)** | ✅ Ya (MHL Compliant) | ✅ Ya (MHL Compliant) |
| **Hardware-Aware Bus Ingest & Cascading Mode** | ✅ Ya | ✅ Ya |
| **Camera CST & RAW SDK (ARRI, RED, BRAW, Sony)** | ✅ Ya | ✅ Ya |
| **Multi-Track Audio Sync (Timecode & FFT Correlation)** | ✅ Ya | ✅ Ya |
| **7 Universal Exporters (HTML, PDF, CSV, FCPXML, XML)** | ✅ Ya | ✅ Ya |
| **NLE Timeline 1-Click Conforming (Resolve, Premiere, FCP)** | ✅ Ya | ✅ Ya |
| **🎨 Pro Slate Grey & Multi-Theme Console Ergonomics** | ❌ (Default Dark) | ✅ Ya (Slate Grey, Cinema Dark, OLED) |
| **⚡ SpeedFlow 3-Point Rough Cut Bridge (Clapper, In, Out)** | ❌ | ✅ Ya (Instant Rough-Cut Assembly) |
| **📺 Broadcast Monitor SDI Output (DeckLink / UltraStudio)** | ❌ | ✅ Ya (Color-Accurate Direct Feed) |
| **🎛️ DIT Live Look Lab & Field Exposure Restoration** | ❌ | ✅ Ya (Log Domain EV Balance & CDL) |
| **📡 Multi-Camera SDI Live Ingest & Auto-Pairing** | ❌ | ✅ Ya (Auto-Link Live Take ke Master Card) |
| **📋 Studio Interchange (Avid .ale, CMX3600 .edl, OTIO)** | ❌ | ✅ Ya (.ale Bin Merge, .edl, .otio) |
| **🌐 LoaderFlow Observer (Live Remote iPad/Phone Portal)** | ❌ | ✅ Ya (Cloudflare Tunnel & Hotspot Webapp) |

---

- [x] **Tier A: LoaderFlow Pro (Version 1.1 - FIELD / PRO EDITION)**
  - Status: **LOCKED & STABLE (`v1.1.0-field` tag & `v1-stable` branch)**.
  - Versi handal untuk ingest standar lapangan, checksum verifikasi, auto CST, audio sync, dan conforming NLE.
- [x] **Tier B: LoaderFlow Studio (Version 1.1 - FLAGSHIP STUDIO EDITION)**
  - Status: **COMPLETED & PRODUCTION READY (`v2-studio` branch)**.
  - Versi *powerhouse* dengan fitur-fitur *killer* untuk Production House (PH), High-End DIT cart, integrasi SpeedFlow, Broadcast SDI DeckLink, Live Look Lab, dan live multi-cam ingest.
- [ ] **Tier C: LoaderFlow Enterprise (The Ultimate Vault Suite)**
  - Menggabungkan seluruh fitur Pro & Studio dengan integrasi keamanan **DIT Vault** (Auto-vaccination & ransomware protection).

---

## Phase 9: LoaderFlow x DIT Vault (Enterprise Integration)
*Fokus: Menggabungkan LoaderFlow dan DIT Vault menjadi satu ekosistem "Data Protection Suite".*

- [ ] **Seamless Workflow**: DIT Vault otomatis menempel di proses Ingest LoaderFlow (*auto-vaccination*).
- [ ] **Unified Dashboard**: Status Checksum + Vaccine Status dalam satu jendela UI.

---

## Phase 10: LoaderFlow Observer (Remote Live DIT Monitoring Portal & Cloudflare Live Stream)
*Fokus: Web portal read-only interaktif untuk Sutradara, Produser, DoP, dan Klien di lokasi syuting.*

- [x] **1-Click Live Tunnel & Local Wi-Fi Engine (Ala FarmFlow.AI)**:
  - Tombol 1-klik "📡 Go Live Observer" yang otomatis membuka Cloudflare Tunnel aman + Local LAN hotspot server.
- [x] **QR Code / PIN Pairing**: Scan QR dari monitor DIT Cart untuk pairing instan ke smartphone / iPad kru di lokasi syuting.
- [x] **Cinema-Grade Gallery & Stills Feed (Pre-Graded Looks)**:
  - Review visual still adegan per Scene/Shot/Take dengan warna yang sudah dinormalisasi Rec.709 & Show Look (bukan flat log abu-abu), memanjakan mata Sutradara & Produser secara real-time!
- [x] **Live DIT Status HUD**: Live progress transfer per card, speed, storage, dan MHL status.
- [x] **On-Demand Web Proxy Stream Player**: Playback video proxy H.264/WebMP4 instan langsung di browser HP/tablet tanpa menyentuh meja DIT.
- [x] **Director Remote Approval & Rating Sync**: Sutradara bisa tap tombol "OK / Good Take" & "Director Notes" dari HP, otomatis tersinkron ke database DIT Cart.
- [x] **PWA Mobile-First Client App**: Tampilan webapp gelap mewah berstandar iPad Pro & smartphone tanpa perlu install software tambahan di HP kru.

---

## Phase 11: LoaderFlow Version 2.0 (The Next Evolution: DIT Live Look Lab & Pro Themes)
*Fokus: Stasiun QC & Live Grading portabel, serta standarisasi tema profesional.*

### 1. DIT Live Look Lab & Realtime QC Player (Floating Window)
- [x] **Dedicated QC Floating Window**: Player video fullscreen/floating terisolasi dari tombol `FLOAT`.
- [x] **Pure LOG Detection & Clean Micro-Proxy Engine**: Menghasilkan temporary clean LOG micro-proxy untuk mencegah *double-LUT* / *crushed shadow*.
- [x] **GPU-Accelerated WebGL/WebGPU Color Wheels**: Lift, Gamma, Gain, Offset, Saturation, Temp/Tint 60fps real-time.
- [x] **Hardware Video Scopes Real-Time**: Waveform RGB/Luma Parade, Vectorscope, Histogram.
- [x] **Export 3D LUT (.cube)**: Export grading menjadi file `.cube` 33x33x33 / 65x65x65.
- [x] **3-Point Marker Bridge ke SpeedFlow (Instant Rough-Cut)**: Poster frame (`P`), Mark In (`I`), Mark Out (`O`).
- [x] **NLE Pro Keyboard-First Navigation**: `J - K - L` Shuttle Playback, `Space`, Arrow frame-step.
- [x] **Live preview on Broadcast Monitor via DeckLink (The Bridge 2.0)**: Direct FFmpeg C API in-memory hardware scheduled SDI output (zero-pipe latency, multi-threaded SIMD color grading, instant VSYNC hold).



### 2. Professional Camera IDT & Two-Stage Color Science (Exposure Restoration First, Looks Second)
- [x] **Pre-bundled Official Camera Technical 3D LUT Library (Zero-Setup Out-of-the-Box)**:
  - **ARRI**: LogC3 & LogC4 (Reveal Color Science) $\to$ Rec.709
  - **Sony**: S-Log3 / S-Gamut3.Cine $\to$ s709 & LC-709TypeA
  - **RED**: Log3G10 / REDWideGamutRGB $\to$ IPP2 Rec.709
  - **Blackmagic**: BMDFILM Gen5 $\to$ Extended Video / Rec.709
  - **Canon**: C-Log2 & C-Log3 (Cinema Gamut) $\to$ Rec.709
  - **Panasonic / DJI / Fuji / Nikon**: V-Log, D-Log, F-Log2, N-Log $\to$ Rec.709
- [x] **Field Exposure Restoration & Pre-LUT CDL Balance (Stops $\pm 2$ EV, Slope/Offset/Power)**:
  - Restorasi exposure cepat di domain Log SEBELUM dikonversi ke Rec.709/Creative Look. Mencegah *crushed shadow*, *muddy skin tones*, dan *clipping*.
- [x] **2-Stage Dual-Slot Color Pipeline**:
  - `[Slot 1: Auto-Detected Technical Camera IDT (Rec.709)]` $\to$ `[Slot 2: Creative Show Look / Film Print Emulation (Opsional)]`.
- [x] **ASC CDL & DaVinci Resolve Grade Sync (`.cdl` / `.edl` CDL metadata tags)**:
  - Ekspor parameter koreksi exposure & balance lapangan langsung ke studio Colorist DaVinci Resolve secara non-destruktif.


### 3. Multi-Theme Suite & Studio Colour Grading Ergonomics
- [x] **1-Click Logo Theme Switcher (Instant Realtime UX)**: Klik langsung pada Logo LoaderFlow (kiri atas sidebar) untuk rotasi/ganti tema secara instan secara *real-time* tanpa perlu buka menu Preference/Settings. Disertai tooltip info tema aktif & persistensi otomatis ke local config.
- [x] **LoaderFlow Cinema Dark (`#141416` / `#18181b` - Current Signature Dark)**: Tema gelap bawaan yang sekarang sudah aktif, gagah, nyaman, dan menjadi identitas utama LoaderFlow.
- [x] **Pro Slate Grey Theme (`#12151b` / `#161b22`)**: Opsi standar abu-abu netral 18% (Resolve/Avid cinema standard) anti-eye-fatigue untuk ruang editing gelap.
- [x] **OLED Deep Black (`#000000` / `#0f0f11`)**: Opsi hitam pekat hemat daya laptop & zero light-spill saat di samping monitor grading.
- [x] **Outdoor Soft Light Grey Mode (`#B4B8C0` / `#9DA2AB` / `#2b3340`)**: Opsi abu-abu terang sejuk non-glare (bukan putih murni yang menyilaukan mata dan boros baterai) dengan kontras tinggi untuk kondisi kerja di bawah sinar matahari lapangan.
- [x] **Zero-Overhead CSS Token Switching**: Beralih tema instan secara mulus tanpa reload halaman via CSS tokens.


---

## Phase 12: Stop-Based False Color & Live SDI Monitoring Engine (LoaderFlow Studio Flagship)
*Fokus: Mengintegrasikan pembacaan eksposur berbasis $\pm\text{EV}$ (Stops) langsung dari kurva Log kamera (Scene-Referred), dipadukan dengan modul Live Monitoring SDI dan Mini Grading (ASC CDL).*

**Target Milestone:** LoaderFlow Studio v1.1 / v1.2-Alpha  
**Module Name:** `core/color_engine/stop_exposure` & `core/hardware/decklink_io`  
**License Compliance:** Proprietary In-House (Bebas royalti pihak ketiga / Zero trademark conflict)

```text
[Camera SDI Live Feed (DeckLink Quad 2)] 
                 │
                 ├──> [Live Buffer / GPU Texture (Metal / CUDA / Vulkan)]
                 │           │
                 │           ├──> Pipeline A: Stop False Color Shader (EV Metering)
                 │           └──> Pipeline B: ASC CDL Engine + 3D LUT (Rec.709)
                 │                       │
                 │                       └──> DeckLink SDI Output (Clean / Graded Preview)
                 │
[Ingested Clip (Shoot List Thumbnail Click)] ──> [Mini Grading Modal (CDL + Stop False Color Toggle)]
```

### 1. Workspace Placement & UX Routing
- **Sub-Tab Baru di Panel WORKSPACE**:
  Diletakkan tepat di paling awal sebelum `Ingest`:
  `[ 🔴 Live Monitor & Grade ]` $\to$ `[ 📥 Ingest ]` $\to$ `[ 📋 Shoot List ]` $\to$ `[ ⚙️ Transcode ]` $\to$ `[ 📑 Report ]` $\to$ `[ 📂 Project ]`
- **Ingested Clips Grading**:
  Klik langsung pada thumbnail video di `Shoot List` untuk membuka modal *Quick CDL / Stop Assist Viewer* tanpa mengotori tabel utama.

### 2. Color Science: Stop-Based False Color Algorithm
Alih-alih membaca persentase IRE display gamma, modul ini menghitung *relative exposure offset* ($\Delta\text{EV}$) terhadap **18% Middle Gray ($0\text{ EV}$)**.

#### A. Log De-Linearization Function per Kamera
Menyediakan transfer function decoding ke Linear Scene Light:
- **ARRI LogC4 / LogC3**
- **RED Log3G10**
- **Sony S-Log3**
- **Blackmagic Film Gen5**
- **Canon C-Log2 / C-Log3**

#### B. Stop Calculation Formula
$$\text{Linear Value } (Y) = \text{InverseLog}(\text{Pixel}_{\text{norm}})$$
$$\text{Relative Stops } (\text{EV}) = \log_2\left(\frac{Y}{Y_{\text{18\% Middle Gray}}}\right)$$

#### C. Discrete Zone Palette Mapping (15-Zone Scale)
| Zone / EV Delta | Visual Representation | Target Scene Element | Hex Color Indicator |
| :--- | :--- | :--- | :---: |
| **$\ge +6.0\text{ EV}$** | Pure White | Extreme Sensor Clipping / Sun | `#FFFFFF` |
| **$+4.0 \text{ s.d. } +5.0\text{ EV}$** | Bright Red | Specular Highlights | `#E60000` |
| **$+2.0 \text{ s.d. } +3.0\text{ EV}$** | Yellow / Orange | Fair Skin Highlights / Light Reflection | `#FFA500` |
| **$+1.0\text{ EV}$** | Warm Green / Pink | Caucasian / Asian Skin Target | `#76D7C4` |
| **$0.0\text{ EV}$** | **Solid Neutral Gray** | **18% Middle Gray Reference Target** | `#808080` |
| **$-1.0\text{ EV}$** | Light Teal | Shadow Transition / Dark Skin Tone | `#3498DB` |
| **$-2.0 \text{ s.d. } -3.0\text{ EV}$** | Deep Blue | Fill Light / Deep Shadows | `#1F4E79` |
| **$-4.0 \text{ s.d. } -5.0\text{ EV}$** | Purple / Violet | Near Black / Noise Floor | `#6C3483` |
| **$\le -6.0\text{ EV}$** | Solid Black | Crushed Black / Sensor Underexposure | `#000000` |

### 3. Mini Grading Engine (ASC CDL Standard)
- **Parameter Operasional:**
  - **Slope (Gain):** Per-channel RGB multiplier $[0.0 \text{ – } 2.0]$
  - **Offset (Lift):** Per-channel RGB additive $[-0.5 \text{ – } +0.5]$
  - **Power (Gamma):** Per-channel RGB exponent $[0.2 \text{ – } 2.0]$
  - **Saturation:** Master color matrix $[0.0 \text{ – } 2.0]$
- **Formula:**
  $$\text{Color}_{\text{out}} = \left(\text{Color}_{\text{in}} \times \text{Slope} + \text{Offset}\right)^{\text{Power}}$$
- **Interoperabilitas:**
  - Export look ke format `.cdl` / `.edl` agar match dengan DaVinci Resolve conform pipeline.
  - Export gabungan CDL + Base LUT ke file `.cube` (33-point / 65-point 3D LUT).

### 4. Hardware I/O Integration (DeckLink Quad 2 / UltraStudio)
- **Direct Frame Grab (Input):**
  - Tangkap sinyal SDI menggunakan `IDeckLinkInputCallback::VideoInputFrameArrived`.
  - Parsing *Ancillary Metadata (VANC)*: Timecode, Camera ID, Scene, Shot, Take, Record Flag.
- **Low-Latency GPU Shading:**
  - Frame YUV 10-bit di-upload via DMA ke VRAM GPU.
  - Jalankan Fragment Shader (Stop False Color / CDL Grade).
- **Live Broadcast (Output):**
  - Jadwalkan output frame ke port DeckLink SDI terpilih untuk monitor DoP / Klien via `IDeckLinkOutput::ScheduleVideoFrame`.

### 5. Implementation Roadmap for Studio
- [x] **Sprint 1 (Shader & Color Transform)**: Tulis GLSL/Metal compute shader untuk Log-to-Linear dan mapping formula $\Delta\text{EV}$ dengan tabel 15 zona warna.
- [x] **Sprint 2 (Mini Grading & Look Staging)**: Komponen UI slider ASC CDL (Slope, Offset, Power, Saturation), exporter `.cdl` / `.cube`, dan sinkronisasi ke `session_looks.json`.
- [x] **Sprint 3 (DeckLink SDK & UI Sub-Tab)**: Integrasi dynamic library DeckLink SDK (`libDeckLinkAPI`), pasang tab `[ 🔴 Live Monitor & Grade ]` pada sidebar workspace dan hubungkan trigger klik thumbnail `Shoot List`.
- [x] **Sprint 4 (QC, Packaging & Hardened Runtime)**: Stress test latency I/O (< 2 frames), validasi code signing dan notarisasi macOS.

---

## ⚡ High Frame Rate (60 FPS) GUI Optimization Blueprint
*Catatan Teknis & Solusi: Menjamin kelancaran pemutaran footage 60fps (High Speed / Action / Slow-Mo) pada antarmuka QuickCDL Inspector & Scopes.*

### 🔍 Analisis Beban Kerja GUI pada 60 FPS
1. **CPU Main-Thread Scopes Sampling:**
   - Komponen `VideoScopes` saat ini mengekstrak pixel (`getImageData`) dan menghitung kalkulasi histogram / waveform RGB secara sinkron di main thread JS pada setiap `requestAnimationFrame` (60 kali per detik).
   - Pada frame rate 60fps (frame budget hanya $16.6\text{ ms}$ per frame), kalkulasi array CPU menyita $\approx 10\text{–}14\text{ ms}$, menyisakan waktu yang terlalu sempit bagi WebKit untuk me-render antarmuka, memicu stutter / *"GUI megap-megap"*.
2. **WebGL Texture Upload Saturation:**
   - Pemanggilan `gl.texImage2D(..., video)` pada 60Hz mengunggah frame 1080p secara terus-menerus ke GPU VRAM.

### 🛠️ Solusi Terarah (Actionable Plan):
- [x] **1. Scopes Refresh Rate Decoupling (24–30 FPS Cap)**:
  - Batasi eksekusi kalkulasi `VideoScopes` pada interval $\approx 33\text{–}40\text{ ms}$ (25–30fps) saat video 60fps sedang diputar.
  - Mata manusia tetap melihat scopes bergerak sangat mulus dan *real-time*, sementara konsumsi CPU main-thread turun drastis $> 55\%$.
- [x] **2. WebGL Direct Downscaled Scope Extraction**:
  - Gunakan `gl.readPixels` atau offscreen downsampled canvas $80\times45$ khusus untuk scopes agar meminimalkan memory copy.
- [x] **3. Asynchronous Worker / RAF Throttling**:
  - Pindahkan kalkulasi berat waveform RGB ke Web Worker atau `requestVideoFrameCallback` dengan *frame-skipping guard*.
- [x] **4. DeckLink SDI Independent Pipeline**:
  - DeckLink SDI tetap berjalan lancar pada native 60fps via multithreaded C++ engine hardware FIFO, terisolasi penuh dari beban rendering antarmuka WebKit.

---
*Document last updated: September 2026 (Version 2.0 Studio Lineup & High FPS Optimization Complete)*


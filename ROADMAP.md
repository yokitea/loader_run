# LoaderFlow - Development Roadmap

Roadmap ini disusun sebagai panduan pengembangan LoaderFlow ke depannya. Fokus utama saat ini adalah memastikan stabilitas aplikasi di lapangan, sebelum berekspansi ke fitur *advanced*, rilis *cross-platform*, dan komersialisasi internasional.

---

## Phase 1: Field Testing & Stability (Status: Completed)
*Fokus: Mengumpulkan feedback dari penggunaan nyata di lapangan (khusus pengguna Mac Intel).*

- [x] **Data Integrity (Checksum)**: Menambahkan verifikasi *hash* (xxHash/MD5) saat *copy* file (Ingest) untuk memastikan 100% data bit-for-bit sama antara Card dan Master Drive.
- [x] **Thermal & Transcode Optimization**: Memantau laporan *overheating* atau performa GPU yang *stuck* saat FFmpeg melakukan proses transcode di Mac Intel tua.
- [x] **UX/UI Polish & Assets**: Merapikan UI, implementasi ikon baru, *Splash Screen*, dan tata letak tombol Transcode.

---

## Phase 2: Core Feature Enhancements (Status: Completed)
*Fokus: Mengembangkan fitur-fitur profesional berdasarkan standar industri paska produksi.*

- [x] **Project Type & Folder Structure**: Pembagian *Project Movie* & *Project TV/Serial* (dengan hierarki Episode).
- [x] **Advanced Transcode Settings**: Pilihan resolusi proxy, codec, dan implementasi **Dual Engine (FFmpeg & DaVinci Resolve)**. FFmpeg sudah mendukung *Burn-in LUT* dan *Metadata Text Overlays*.
- [x] **Audio Syncing**: Sinkronisasi file audio (WAV) dengan metadata Timecode video.
- [x] **Project Management**: Manajemen histori "Recent Projects".

---

## Phase 3: Cross-Platform Expansion (Status: In Progress)
*Fokus: Membawa LoaderFlow ke ekosistem OS lain setelah pondasinya kokoh.*

- [x] **Windows (.exe) Release**: Adaptasi `build.py`, unduh FFmpeg Windows, manajemen *Drive Letter*.
- [x] **Native Installer (.dmg / .exe)**: Integrasi macOS Gatekeeper bypass script, DMG background, dan *uninstall/wipe data*.
- [ ] **Linux (Debian/Ubuntu Studio/Arch) Release**: 
  - Mengadaptasi library *webview* ke GTK.
  - Mempersiapkan panduan instalasi *dependencies* untuk distro Linux.

---

## Phase 4: NLE (Non-Linear Editor) Integrations (Status: Almost Done)
*Fokus: Memperdalam integrasi LoaderFlow dengan software editing pihak ketiga.*

- [x] **FCPXML/Premiere Pro Enhancements**: Mengekspor XML tingkat lanjut yang mendukung sinkronisasi audio dan struktur *timeline*.
- [x] **Universal EDL (Edit Decision List) Export**: Mendukung format klasik CMX3600 EDL sebagai *fallback* universal untuk menjembatani *Timecode* ke berbagai aplikasi *editing* (Avid, Kdenlive, CapCut, dll).
- [ ] **DaVinci Resolve API 2.0**: Otomatisasi pembuatan *Timeline* dan me-link proxy secara otomatis. 
  - *Catatan: Perlu dipertimbangkan ulang apakah API Resolve akan mewajibkan user memiliki versi Studio (berbayar). Evaluasi batasan akses API gratisan DaVinci Resolve.*

---

## Phase 5: Studio-Grade & Netflix Compliance (Silverstack Alternative)
*Fokus: Mengakomodir standar sertifikasi Netflix dan industri layar lebar internasional.*

- [x] **MHL (Media Hash List) Generation**: Pembuatan file `.mhl` (standar ASC MHL) sebagai segel digital keutuhan data.
- [x] **Multi-Destination Offload**: Ingest simultan (paralel) ke beberapa drive (Primary, Backup, LTO).
- [x] **PDF Reporting**: Otomatisasi generate DIT/Offload Report dalam bentuk PDF.
- [x] **Metadata Handoff (ALE/CDL)**: Ekspor format Avid Log Exchange (.ale) dan Color Decision List (.cdl).
- [ ] **Native RAW Integration (BRAW, R3D, ARRIRAW)**: Mengintegrasikan SDK resmi pabrikan ke dalam *engine background* LoaderFlow (bypass Resolve).
  - *Catatan Lisensi: BRAW & R3D SDK bersifat tertutup (Proprietary). Harus sangat hati-hati jika dicampur dengan kode GPL (lihat Phase 6).*

---

## Phase 6: Legal & License Audit (For International Release)
*Fokus: Memastikan LoaderFlow aman dari tuntutan hak cipta dan pelanggaran lisensi Open-Source sebelum dirilis secara internasional/komersial.*

- [ ] **Audit Distribusi FFmpeg (GPL/LGPL)**: 
  - Saat ini LoaderFlow mengunduh dan memanggil FFmpeg via *Command Line* (CLI/subprocess). Menurut hukum, ini dikategorikan sebagai *mere aggregation* dan **AMAN** dari kewajiban membuka *source code* LoaderFlow (GPL virus). 
  - *Tugas:* Tetap harus menyertakan dokumen lisensi GPL FFmpeg di dalam aplikasi, dan mencantumkan sumber *source code* FFmpeg yang digunakan.
- [ ] **Audit Python Dependencies**:
  - Mengecek ulang daftar di `requirements.txt` (FastAPI, PyInstaller, dll). Pastikan mayoritas menggunakan lisensi longgar yang ramah komersial seperti **MIT, BSD, atau Apache 2.0**. Hindari *library* berlisensi GPL atau AGPL murni jika memungkinkan.
- [ ] **Evaluasi Lisensi SDK Kamera (BRAW / RED)**:
  - SDK dari Blackmagic dan RED gratis digunakan, TAPI lisensinya *Proprietary* (Tertutup). Jika di masa depan kita membuat *custom transcoder* C++ untuk BRAW, kode tersebut **tidak boleh** digabung/di-*link* secara statis dengan komponen GPL apapun. Harus murni MIT/Proprietary.
- [ ] **Pemilihan Lisensi LoaderFlow**:
  - Menentukan apakah LoaderFlow akan dirilis secara komersial penuh (Proprietary/Closed-source) atau menggunakan lisensi Open-Source permisif (seperti MIT/Apache) dengan model bisnis *Donation* / *Premium Support*.

---
*Document last updated: 17 July 2026*

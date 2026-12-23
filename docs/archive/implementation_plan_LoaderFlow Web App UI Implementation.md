# LoaderFlow Web App UI Implementation

Membangun antarmuka pengguna (UI) modern berbasis Web (Vite + React) di atas backend Python (LoaderFlow) yang portabel.

## User Review Required

> [!IMPORTANT]
> **Arsitektur Portabilitas**
> Agar aplikasi tetap portabel (bisa dijalankan langsung dari SSD tanpa instalasi rumit), saya mengusulkan arsitektur berikut:
> 1. **Backend**: Menggunakan **FastAPI** (Python). Kita akan membungkus fungsi inti (`ingest`, `transcode`, `export`) menjadi API Endpoint dan menggunakan **WebSockets** untuk mengirimkan *progress bar* secara real-time ke UI.
> 2. **Frontend**: **Vite + React** menggunakan Vanilla CSS (tanpa Tailwind, agar CSS lebih mudah dikontrol dan disesuaikan untuk tampilan premium).
> 3. **Eksekusi**: Saat mode produksi (di SSD), Vite akan di-build menjadi file statis (`dist`). FastAPI akan menyajikan (serve) file UI ini sekaligus menyediakan API-nya di satu port yang sama (misal `http://localhost:8000`).
> 4. **Starter Script**: Kita akan membuat `start.bat` atau script Python pendek yang otomatis menjalankan server dan membuka tab Chrome/browser bawaan, jadi pengguna (DIT/Loader) cuma perlu *double-click* satu file.

## Open Questions

> [!WARNING]
> 1. Apakah bro setuju dengan arsitektur **FastAPI + React (Vanilla CSS)** dan skema *portabilitas* via browser lokal ini?
> 2. Untuk fitur pemilihan folder (Source dan Destination), karena browser memiliki batasan keamanan (tidak bisa membaca path absolut sembarangan tanpa interaksi pengguna), kita akan menyediakan UI *File Explorer* kecil berbasis API, atau menggunakan `window.showDirectoryPicker()` (HTML5 File System Access API) jika memungkinkan. Apakah ini aman?

## Proposed Changes

### 1. Backend FastAPI (New Component)

Kita akan membuat folder `api` untuk menyimpan logika server web.

#### [NEW] [api/main.py](file:///e:/loader_run/api/main.py)
Aplikasi FastAPI utama. Akan berisi:
- Endpoint API (`/api/metadata`, `/api/export`, `/api/resolve`).
- WebSocket endpoints (`/ws/ingest`, `/ws/transcode`) untuk streaming *progress bar* real-time kembali ke frontend (karena Ingest & Transcode butuh waktu lama).
- Static File Mounting: Me-mount folder `frontend/dist` di path root `/` agar UI bisa diakses dari server yang sama.

#### [MODIFY] [requirements.txt](file:///e:/loader_run/requirements.txt)
Menambahkan dependensi web backend:
```text
fastapi
uvicorn
websockets
```

### 2. Frontend React + Vite (New Component)

Kita akan menginisialisasi proyek React di folder `frontend/`.

#### [NEW] [frontend/](file:///e:/loader_run/frontend)
Proyek Vite + React. Struktur utamanya:
- `index.html`: Entry point.
- `src/App.jsx`: Layout utama Dashboard (Sidebar, Header, Konten).
- `src/index.css`: Vanilla CSS dengan desain premium (*dark mode*, transisi *glassmorphism*, warna aksen sinematik).
- `src/components/`: Komponen UI terpisah (Progress Bar, Clip Gallery, Tagging Form).

### 3. Portability Starter (New Component)

#### [NEW] [start_app.py](file:///e:/loader_run/start_app.py)
Script pendek (atau `start.bat`) yang otomatis mendeteksi apakah `uvicorn` sudah jalan, memulainya di *background*, dan langsung membuka URL `http://localhost:8000` di browser bawaan OS. Ini adalah file tunggal yang akan di-*double-click* oleh DIT/Loader di lokasi syuting.

---

## Verification Plan

### Automated Tests
- Menjalankan `npm run build` di frontend untuk memastikan Vite berhasil membuat bundel statis.
- Menjalankan FastAPI server dan melakukan `curl` ke endpoint `/api` untuk memastikan koneksi hidup.

### Manual Verification
1. Menjalankan `start_app.py`.
2. Memastikan browser otomatis terbuka dengan antarmuka UI LoaderFlow yang premium.
3. Melakukan *End-to-End Test* dari UI:
   - Pilih *Source* (Mock Card) dan *Destination*.
   - Tekan "Start Ingest" dan lihat progress bar berjalan *real-time*.
   - Ubah Scene/Take/Rating lewat UI Gallery.
   - Tekan "Transcode" dan "Export".
   - Tekan "Send to DaVinci Resolve".
4. Verifikasi bahwa semua output (`metadata.json`, Proxies, Bins di Resolve) dihasilkan dengan benar persis seperti versi CLI.

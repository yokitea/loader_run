# Walkthrough - Prototipe LoaderFlow Selesai

Kita telah berhasil mengimplementasikan dan memverifikasi prototipe pertama dari **LoaderFlow**, asisten desktop di lokasi syuting untuk Loader dan DIT. Semua tugas di [task.md](file:///C:/Users/anjay/.gemini/antigravity-ide/brain/0851296a-0928-4a03-b7a3-03b7ef055add/task.md) telah diselesaikan dan diverifikasi.

---

## 1. Detail Implementasi Backend (CLI & API)

Berikut adalah file-file yang dibuat dan dikonfigurasi dalam workspace:

### Lingkungan Python & Setup
* [requirements.txt](file:///e:/loader_run/requirements.txt): Berisi daftar dependensi CLI (`click`, `rich`) dan Backend Web (`fastapi`, `uvicorn`, `websockets`).
* [cli/utils.py](file:///e:/loader_run/cli/utils.py): Secara otomatis mencari path FFmpeg/FFprobe yang diinstal via WinGet di sistem dan menambahkannya ke `PATH` lingkungan runtime.

### Modul Backend Utama
* [cli/ingest.py](file:///e:/loader_run/cli/ingest.py): Memindai kartu sumber, menyalin file dengan verifikasi hash MD5, dan mengekstrak metadata kamera (Timecode, resolusi, framerate) via `ffprobe`.
* [cli/transcoder.py](file:///e:/loader_run/cli/transcoder.py): Melakukan transcode file ke ProRes Proxy dan "membakar" (burn-in) overlay metadata menggunakan filter drawtext FFmpeg.
* [cli/exporters.py](file:///e:/loader_run/cli/exporters.py): Menghasilkan `metadata.json`, timeline CMX 3600 EDL, dan Laporan HTML.

### API Server (Baru)
* [api/main.py](file:///e:/loader_run/api/main.py): Aplikasi FastAPI yang membungkus logika CLI menjadi API (endpoint `POST /api/ingest`, `POST /api/transcode`, dll). Menggunakan **WebSockets** (`/ws/progress`) untuk mengirim status pekerjaan dan *progress bar* secara *real-time* ke antarmuka pengguna, serta endpoint khusus File Explorer (`/api/fs/list`).

---

## 2. Detail Implementasi Frontend (Web App UI)

Untuk mengubah skrip backend menjadi aplikasi yang *user-friendly*, kami membuat frontend menggunakan **Vite + React**:

* **[frontend/src/App.jsx](file:///e:/loader_run/frontend/src/App.jsx)**: Halaman Dashboard utama LoaderFlow. Menampilkan UI *glassmorphism* modern dengan *dark mode*. Memiliki kontrol untuk memilih direktori, progress bar *real-time*, Galeri Klip untuk memberi tag Scene/Take/Rating, dan tombol ekspor.
* **[frontend/src/components/FilePicker.jsx](file:///e:/loader_run/frontend/src/components/FilePicker.jsx)**: Karena browser tidak bisa membaca path absolut secara langsung demi alasan keamanan (seperti `D:\Cards`), komponen *File Explorer* khusus ini dibuat untuk berkomunikasi dengan endpoint `/api/fs/list` di backend, memungkinkan pengguna menjelajahi hard disk komputer dari UI web.
* **[frontend/src/index.css](file:///e:/loader_run/frontend/src/index.css)**: Gaya Premium Vanilla CSS tanpa library pihak ketiga (seperti Tailwind) agar tampilan tetap unik dan mudah dikontrol (gradien sinematik, efek blur *glassmorphism*).

## Arsitektur Fitur Baru

- **File Picker Kustom**: Menjembatani keterbatasan keamanan browser web (HTML5 File System Access API) dengan membuat File Explorer API di backend Python. Hasilnya, *absolute path* yang wajib ada untuk `ffmpeg` dan `resolve` berhasil didapatkan.
- **Portabilitas & One-Click Start**: Skrip `start_app.py` memaketkan *server* FastAPI (uvicorn) dan *Frontend* Vite yang sudah dikompilasi (di folder `dist`). Aplikasi jalan sebagai Desktop Web-App *hybrid*.
- **Quick Preview Thumbnail**: Untuk mempercepat proses *tagging*, sistem mengekstrak 1 *frame* (di resolusi kecil) langsung sesudah fase Ingest selesai agar pengguna bisa mengisi Scene/Take tanpa harus menunggu transcode selesai.
- **[BARU] Dual Transcode Engine**:
  - **FFmpeg (Fast & Standard)**: Engine bawaan yang super cepat untuk proxy file standar (.mp4, .mov, RED .r3d).
  - **DaVinci Resolve Engine**: Fitur pamungkas yang mampu membaca **semua format kamera sinema**. Fitur ini berjalan otomatis secara rahasia *(headless/background)*, memerintahkan DaVinci Resolve di sistem pengguna untuk menarik RAW file, dan mengekspornya menjadi format Proxy standar Industri **DNxHR SQ** (untuk Windows) atau **ProRes Proxy** (untuk Mac).
- **Gallery Report**: Menghasilkan file HTML interaktif layaknya *Camera Test Catalog* dengan layout *Main Stage* berukuran besar dan strip *thumbnail* di bawahnya.

## End-to-End Workflow & Verifikasi

### Skrip Portabilitas
* **[start_app.py](file:///e:/loader_run/start_app.py)**: Skrip "One-Click". Skrip ini mengotomatiskan proses menjalankan server Uvicorn (FastAPI) dan secara bersamaan menyajikan antarmuka React statis (`dist`). Skrip ini juga otomatis membuka tab baru di *default browser* (misal: Chrome) ke `http://127.0.0.1:8000`.

---

## 3. Cara Menjalankan Aplikasi LoaderFlow Portabel

Untuk menjalankan aplikasi ini secara lokal (misalnya langsung dari SSD Eksternal):

1. Buka Terminal / Command Prompt di folder instalasi.
2. Jalankan perintah berikut:
   ```bash
   python start_app.py
   ```
3. Browser akan otomatis terbuka ke `http://127.0.0.1:8000`.
4. Anda bisa memilih **Source Folder** (misal kartu dari kamera) dan **Destination Folder** (di SSD), lalu mulai proses *Ingest*.
5. Setelah Ingest, klip akan muncul di layar. Anda bisa memberi tag, menekan tombol **Transcode**, lalu menekan tombol **Send to DaVinci Resolve**.

> [!NOTE]
> Semua fitur (CLI dan Web App) sudah saling terhubung dengan lancar. DaVinci Resolve dapat merakit timeline langsung berdasarkan perintah dari UI Web yang diteruskan melalui backend FastAPI ke *Resolve Scripting Engine*.

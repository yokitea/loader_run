# DaVinci Resolve Transcode Engine

Untuk memproses format kamera sinema kelas atas seperti ARRIRAW (.mxf) dari Alexa 35 atau format eksklusif lainnya yang tidak didukung secara native oleh FFmpeg open-source, kita akan mengintegrasikan DaVinci Resolve sebagai *Transcode Engine* opsional.

## User Review Required

> [!WARNING]
> **ProRes Export on Windows**
> DaVinci Resolve versi Windows **tidak memiliki encoder ProRes bawaan** karena batasan lisensi dari Apple. Di sistem operasi Windows, standar industri (termasuk DaVinci Resolve, Avid, Premiere) menggunakan format **DNxHR** sebagai proxy kualitas tinggi yang setara dengan ProRes 422.
>
> Jika menggunakan *DaVinci Resolve Engine* di sistem Windows, hasil transcode akan berformat **DNxHR SQ (.mov)**. File ini sama ringannya untuk diedit dan kualitasnya identik dengan ProRes 422. Apakah ini bisa diterima?

## Open Questions

> [!IMPORTANT]
> 1. Apakah *proxy* DNxHR SQ dari DaVinci Resolve sudah sesuai untuk kebutuhan tim *Offline Editor* (mengingat lo pakai Windows)?
> 2. Apakah lo setuju kita tambahin menu *dropdown/radio button* di UI (misal di samping tombol Ingest/Transcode) buat milih **"Engine: FFmpeg (Fast)"** atau **"Engine: DaVinci Resolve (RAW Support)"**?

## Proposed Changes

Kita akan memodifikasi arsitektur backend dan frontend untuk mendukung dua engine transcoding yang bisa dipilih.

### Backend (Python/Resolve Scripting)

#### [NEW] [resolve_transcode.py](file:///e:/loader_run/resolve/resolve_transcode.py)
Skrip baru yang berkomunikasi dengan DaVinci Resolve API untuk merender proxy.
- Membaca `metadata.json`.
- Mengimpor file kamera orisinal (misal `.mxf` ARRIRAW) ke dalam *Media Pool* Resolve.
- Membuat *Timeline* sementara.
- Mengatur *Render Settings* ke mode *Individual Clips* dengan format **DNxHR SQ** ke folder `proxies/`.
- Memonitor *render progress* dan mencetaknya ke konsol agar bisa dibaca oleh API utama kita.

#### [MODIFY] [api/main.py](file:///e:/loader_run/api/main.py)
- Memodifikasi *endpoint* `/api/transcode` untuk menerima parameter `engine` (opsi: `ffmpeg` atau `resolve`).
- Jika `engine == resolve`, jalankan `subprocess.Popen` untuk mengeksekusi `resolve_transcode.py` dan baca output *progress*-nya secara *real-time* ke WebSocket UI.
- Setelah proses *render* Resolve selesai (file proxy DNxHR sudah jadi), gunakan fungsi FFmpeg yang sudah ada (`grab_still_from_proxy`) untuk mengekstrak *Still Grab*, menempelkan LUT, dan teks *burn-in* dari file proxy tersebut.

---

### Frontend (React/Vite)

#### [MODIFY] [App.jsx](file:///e:/loader_run/frontend/src/App.jsx)
- Tambahkan *State* dan elemen UI (seperti radio button/dropdown) di bagian pengaturan *Transcode* agar pengguna bisa memilih *engine* mana yang ingin dipakai.
- Kirimkan parameter `engine` tersebut ke *endpoint* API saat menekan tombol **Transcode & Stills**.

## Verification Plan

### Automated Tests
- Menjalankan `python resolve_transcode.py` secara terpisah di terminal untuk menguji koneksi DaVinci Resolve dan pastikan *render job* berhasil ditambahkan.

### Manual Verification
- Menghapus proxy yang gagal dari tes sebelumnya.
- Memilih "DaVinci Resolve Engine" di UI dan menekan *Transcode*.
- Melihat apakah DaVinci Resolve (yang sedang berjalan di background) mulai me-*render* file ARRIRAW MXF menjadi `.mov` DNxHR SQ.
- Memastikan *Still Grabs* dengan warna LUT berhasil ter-ekstrak setelah Resolve selesai merender.

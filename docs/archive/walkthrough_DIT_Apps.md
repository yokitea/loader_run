# Walkthrough - Prototipe LoaderFlow Selesai

Kita telah berhasil mengimplementasikan dan memverifikasi prototipe pertama dari **LoaderFlow**, asisten desktop di lokasi syuting untuk Loader dan DIT. Semua tugas di [task.md](file:///C:/Users/anjay/.gemini/antigravity-ide/brain/0851296a-0928-4a03-b7a3-03b7ef055add/task.md) telah diselesaikan dan diverifikasi.

---

## 1. Detail Implementasi

Berikut adalah file-file yang dibuat dan dikonfigurasi dalam workspace:

### Lingkungan Python & Setup
* [requirements.txt](file:///e:/loader_run/requirements.txt): Berisi daftar dependensi CLI (`click`, `rich`).
* [cli/utils.py](file:///e:/loader_run/cli/utils.py): Secara otomatis mencari path FFmpeg/FFprobe yang diinstal via WinGet di sistem dan menambahkannya ke `PATH` lingkungan runtime untuk memastikan aplikasi sepenuhnya portabel dan tidak memerlukan instalasi global.

### Modul Backend CLI
* [cli/ingest.py](file:///e:/loader_run/cli/ingest.py): Memindai kartu sumber untuk video, menyalin file sambil menghitung hash MD5 tingkat blok, menghasilkan manifes verifikasi, dan mengekstrak metadata kamera (Timecode, resolusi, framerate, durasi) menggunakan `ffprobe`.
* [cli/transcoder.py](file:///e:/loader_run/cli/transcoder.py): Memanggil `ffmpeg` untuk melakukan transcode file ke ProRes 422 Proxy (menyertakan LUT jika disediakan). Modul ini kemudian mengambil frame tengah dari proxy yang ditranscode dan "membakar" (burn-in) overlay metadata (Nama klip, Timecode, Scene/Take, dan status rating) menggunakan filter drawtext FreeType.
* [cli/exporters.py](file:///e:/loader_run/cli/exporters.py): Menghasilkan `metadata.json` gabungan, timeline kasar CMX 3600 EDL dari semua take yang berstatus `OK`, dan Laporan Shoot List HTML yang di-style dengan gambar thumbnail still frame serta tabel metadata.
* [cli/main.py](file:///e:/loader_run/cli/main.py): Mendaftarkan perintah click (`ingest`, `tag`, `transcode`, dan `export`) menggunakan progress bar Rich dan tabel ringkasan.

### Scripting DaVinci Resolve
* [resolve/resolve_import.py](file:///e:/loader_run/resolve/resolve_import.py): Terhubung ke DaVinci Resolve, membuat Bin di Media Pool (misalnya `Scene 10` atau `NG_Shots`), mengimpor proxy ProRes, menetapkan metadata klip (Scene, Take, Deskripsi, bendera Good Take), menerapkan kode warna (Hijau untuk OK, Kuning untuk ALT, Merah untuk NG), dan secara otomatis menyusun timeline rough cut dari semua shot yang OK.

### Pengujian Mock Ingestion
* [tests/create_mock_cards.py](file:///e:/loader_run/tests/create_mock_cards.py): Menghasilkan direktori kartu kamera palsu dengan file video yang dapat diputar beserta timecode untuk pengujian.

---

## 2. Walkthrough Verifikasi

CLI telah diuji sepenuhnya di mesin lokal:

1. **Setup Lingkungan**: Menginisialisasi virtual environment python dan menginstal dependensi.
2. **Pembuatan Mock**: Membuat 3 klip palsu (`A001C001_260712_R3X2.mov`, `A001C002_260712_R3X2.mov`, `A001C003_260712_R3X2.mov`) dengan timecode awal di dalam folder gulungan kamera simulasi [test_card_A001](file:///e:/loader_run/test_card_A001).
3. **Ingestion (Penyerapan Data)**: Menjalankan `loaderflow ingest` untuk menyalin file ke [ingested_A001](file:///e:/loader_run/ingested_A001) dengan pemeriksaan MD5.
4. **Penandaan Metadata (Tagging)**: Menganotasi take menggunakan perintah `tag`:
   * Take 1 $\rightarrow$ Scene `10`, Take `1`, Rating `OK` (Circle take)
   * Take 2 $\rightarrow$ Scene `10`, Take `2`, Rating `ALT` (Alternatif)
   * Take 3 $\rightarrow$ Scene `10`, Take `3`, Rating `NG` (No Good / Tidak Bagus)
5. **Transcoding**: Menjalankan `loaderflow transcode` untuk menghasilkan proxy ProRes dan mengambil still image. FFmpeg berhasil membakar metadata ke dalam still image tersebut.
6. **Mengekspor Laporan**: Menghasilkan laporan di dalam folder yang di-ingest:
   * [timeline.edl](file:///e:/loader_run/ingested_A001/timeline.edl) - Edit list CMX 3600.
   * [shoot_list_report.html](file:///e:/loader_run/ingested_A001/shoot_list_report.html) - Shoot list beserta thumbnail.

---

## 3. Cara Menjalankan di dalam DaVinci Resolve

Saat Anda siap untuk menguji script impor di dalam DaVinci Resolve:
1. Pastikan DaVinci Resolve terbuka.
2. Pergi ke **Preferences -> System -> General** dan pastikan **External Scripting** diatur ke **Local**.
3. Jalankan script menggunakan interpreter python virtual environment (dikonfigurasi dengan Python 3.11 untuk kompatibilitas dengan library scripting DaVinci Resolve):
   ```bash
   .\.venv\Scripts\python resolve\resolve_import.py ingested_A001
   ```
4. Periksa DaVinci Resolve: Anda akan melihat proyek baru (atau proyek saat ini) dengan klip yang secara otomatis diatur ke dalam Bin, klip yang diwarnai (Hijau/Kuning/Merah), dan timeline bernama `Rough_Cut_Timeline` yang sudah dirakit!

> [!NOTE]
> Selama verifikasi lokal, menjalankan script impor berhasil terhubung ke DaVinci Resolve, mengimpor ketiga proxy, menyortirnya ke dalam Bin (`Scene 10` dan `NG_Shots`), dan merakit timeline rough cut.

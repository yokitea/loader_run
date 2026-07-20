# Package LoaderFlow into a Portable Executable (.exe)

Bungkus aplikasi menjadi satu file `.exe` portabel agar teman-teman DIT / Loader di lapangan tinggal *double-click* dan pakai tanpa perlu *install* Python, Node.js, atau mengetik perintah apapun.

## User Review Required
> [!IMPORTANT]
> - FFmpeg tetap diwajibkan ada di laptop pengguna (bisa *install* biasa atau sekadar menaruh file `ffmpeg.exe` di dalam folder yang sama dengan aplikasi nanti). 
> - DaVinci Resolve *Send to NLE* tetap membutuhkan instalasi DaVinci Resolve versi Studio / Free dengan Python 3.11 di laptop pengguna. Aplikasi `.exe` kita akan mendeteksi `py -3.11` milik mereka saat menekan tombol tersebut.

## Proposed Changes

Kita akan menggunakan **PyInstaller** untuk membungkus kode backend (Python) sekaligus menyatukan hasil _build_ dari frontend (React/HTML/JS) ke dalam satu file.

### Backend Routing & Path Fixing
Ketika aplikasi dikonversi menjadi `.exe`, cara membaca folder akan berubah (aplikasi akan berjalan di sebuah folder _temporary_ di memori). Kita perlu memodifikasi cara aplikasi menemukan file-file ini:

#### [MODIFY] `api/main.py`
- Menambahkan fungsi pembaca jalur folder yang _PyInstaller-friendly_ (mengecek `sys._MEIPASS`).
- Menyesuaikan _mounting path_ untuk `frontend/dist` (React UI).
- Menyesuaikan jalur eksekusi untuk _script_ `resolve_import.py` dan `resolve_transcode.py`.

#### [NEW] `build.py`
- Sebuah *script* untuk otomatis melakukan:
  1. `npm run build` di folder frontend (untuk memastikan UI sudah versi terakhir).
  2. Menjalankan **PyInstaller** dengan bendera `--onefile` dan `--add-data` untuk memasukkan `frontend/dist`, `resolve`, dan modul CLI.

## Verification Plan
### Automated & Manual Verification
- Saya akan mengeksekusi *script* `build.py` tersebut.
- Hasil akhirnya adalah sebuah file bernama `LoaderFlow.exe` di dalam folder `dist/`.
- Saya akan meminta *user* untuk mencoba membuka (menjalankan) file `LoaderFlow.exe` dan mengetes apakah UI terbuka dengan normal di *browser* (http://127.0.0.1:8000).

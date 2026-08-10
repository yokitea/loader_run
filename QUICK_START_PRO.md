# LoaderFlow Pro - Installation & Quick Start Guide

Selamat datang di **LoaderFlow Pro**, *Data Protection Suite & Transcode Engine* yang dirancang khusus untuk DIT (Digital Imaging Technician) dan *Data Wrangler* profesional. Panduan singkat ini akan membantu Anda memulai.

---

## 🛠️ Bagian 1: Instalasi & Aktivasi Lisensi

### 1. Instalasi Aplikasi
1. Buka file **LoaderFlow.dmg** (Mac) atau **LoaderFlow.exe** (Windows).
2. **Mac**: *Drag-and-drop* icon LoaderFlow ke dalam folder `Applications`.
3. Buka aplikasi LoaderFlow. 
   *(Catatan untuk pengguna Mac: Jika muncul peringatan keamanan "App is from an unidentified developer", klik kanan icon aplikasi dan pilih **Open**, atau izinkan dari System Preferences > Privacy & Security).*

### 2. Masa Uji Coba (30-Day Trial)
Saat pertama kali dibuka, LoaderFlow akan masuk ke mode **Trial 30 Hari**. Anda bisa langsung menggunakan seluruh fitur secara gratis. Sisa masa percobaan dapat dilihat di pojok kanan atas antarmuka utama.

### 3. Aktivasi Lisensi Pro
Untuk membuka kunci fitur secara permanen tanpa batas waktu, Anda membutuhkan file `.lic` resmi.
1. Dapatkan file `(email_anda).lic` dari email pembelian Anda.
2. Buka LoaderFlow.
3. Klik tombol **Settings** (ikon gerigi) di pojok kanan atas aplikasi.
4. Pada bagian **License & Registration**, klik tombol **Upload License**.
5. Pilih file `.lic` yang Anda unduh dari email.
6. Akan muncul pesan sukses. **Restart aplikasi LoaderFlow**.
7. Selesai! Email lisensi Anda akan muncul di pojok kanan atas.

> **PENTING**: Simpan file `.lic` Anda di tempat yang aman. File ini adalah kunci utama *software* Anda dan tidak boleh disebarluaskan.

---

## 🚀 Bagian 2: Panduan Cepat (Quick Start)

### Langkah 1: Ingest (Backup Data Aman)
1. **Pilih Sumber (Source)**: Pada tab *Ingest*, klik **Select Card/Folder** dan pilih kartu memori atau folder hasil *shooting*.
2. **Tentukan Tujuan (Destination)**: Klik **Select Primary Dest** (Hard Disk Master) dan **Backup Dest** (opsional, untuk Hard Disk Backup). LoaderFlow bisa *copy* ke beberapa hard disk sekaligus.
3. **Isi Metadata**: Masukkan *Project Title*, tipe proyek, nama *Director*, *DoP*, dan lokasi. Informasi ini akan di- *burn* (ditempel) ke atas video proksi nantinya.
4. Klik **Start Ingest**. LoaderFlow akan mulai meng- *copy* data dengan metode *hash checksum* 100% aman (xxHash).

### Langkah 2: Inspeksi Metadata (Pro Feature)
Setelah file masuk ke *Primary Destination*:
1. Klik nama kartu di panel sebelah kiri untuk melihat daftar klip.
2. Pilih klip (seperti BRAW, RED, ARRI, Sony, dll).
3. Klik tombol **META**.
4. LoaderFlow akan membaca *header* asli dari kamera dan menampilkan info sensor, lensa, ISO, LUT *embedded*, dan profil warna (*Log*).

### Langkah 3: Transcode (Bikin Proksi untuk Editor)
1. Pindah ke tab **Transcode**.
2. **Auto CST (Color Space Transform)**: LoaderFlow secara cerdas akan mendeteksi warna dasar kamera (misal: S-Log3, V-Log) dan mengubahnya ke Rec.709 standar secara otomatis agar tidak pucat.
3. **Pilih Resolusi**: Gunakan opsi `1080p` atau `720p` untuk beban *editing* yang lebih ringan.
4. Klik **Start Transcode**.
5. LoaderFlow akan memproses seluruh video dan menaruh hasilnya di folder `PROXIES` berdampingan dengan folder asli.

### Langkah 4: Export (Handoff ke Editor)
Setelah transcode selesai, Anda bisa mengirimkan hasil ke tim paska-produksi:
- Buka tab **Export**.
- Klik **Generate HTML Report** untuk membuat galeri interaktif (*shoot list*) yang bisa dibuka di browser.
- Klik **Export FCPXML** atau **Avid AAF** untuk menghasilkan file *timeline* otomatis. Tim editor tinggal *import* XML tersebut, dan seluruh *footage* proksi akan langsung tersusun rapi beserta metadatanya di Premiere Pro, Final Cut, atau Avid.

---
*Butuh bantuan lebih lanjut? Hubungi dukungan teknis kami melalui portal dukungan pelanggan.*

# LoaderFlow - Panduan Penggunaan
**Data Protection Suite untuk DIT & Loader**

LoaderFlow adalah aplikasi desktop khusus yang dibuat untuk mempermudah pekerjaan *data wrangling* di lokasi *shooting*. Aplikasi ini mengamankan *offload* data (Ingest), membuat *proxy* secara otomatis (Transcode), mencetak laporan *shooting*, dan menyimpan *database* rapi dari semua *project* kamu.

---

## 1. Instalasi & Persiapan

1. **Ekstrak file ZIP** LoaderFlow.
2. Di dalam foldernya, kamu bakal nemuin:
   - `LoaderFlow.app` (Aplikasi utamanya)
   - `LoaderFlow_Fix_Mac_Block.command` (Script untuk ngelewatin blokir Mac)
   - `LoaderFlow_Wipe_Traces.command` (Script untuk hapus jejak/Uninstaller)
3. **Kalau muncul tulisan "App is damaged" atau "Cannot be opened":**
   - Ini wajar karena aplikasi belum didaftarkan resmi ke Mac App Store.
   - **Klik Kanan** (atau tahan `Control` + klik) file `LoaderFlow_Fix_Mac_Block.command`, lalu pilih **Open**.
   - Jendela Terminal akan terbuka dan memperbaiki aplikasinya secara otomatis.
   - Setelah itu, kamu bisa *dobel-klik* `LoaderFlow.app` buat buka aplikasinya dengan normal.

---

## 2. Alur Kerja Harian (Step-by-Step)

### Langkah 1: Isi Metadata Project (Tab 📝 Metadata)
*Sebelum ngopi data apapun, selalu mulai dari sini.*
- Isi **Project Title** (Judul), **Director**, **DoP**, **Loader**, **Shoot Date**, dan **Location**.
- *Catatan: Kamu nggak bisa mulai Ingest kalau Project Title masih kosong.*

### Langkah 2: Atur Target Folder (Tab ⚙️ Workspace)
- **Ingest Destination (DEST)**: Klik **Browse** dan pilih Hardisk Master (atau Folder Target) kamu.
  - *LoaderFlow otomatis bikinin sub-folder pakai Judul Project kamu di dalemnya biar rapi.*
- **Source Camera Card (SRC)**: Klik **Browse** dan pilih memory card kamera yang mau di-backup.
- Klik **Start Ingestion**.
- Aplikasi bakal ngopi file dengan aman ke folder `ingested_raw` dan ngekstrak metadata videonya.

### Langkah 3: Review & Transcode (Tab 🎞️ Gallery)
Setelah *copy* beres, klip-klip videonya bakal muncul di tab Gallery.
- **Review**: Arahin mouse ke *thumbnail* (gambar) buat muter videonya secara instan.
- **Tagging Metadata**: Masukkan nomer *Scene*, *Shot*, *Take*, sama *Rating* (OK, ALT, NG), plus *Notes* untuk tiap klip. Data ini bakal kesimpen otomatis buat laporan PDF/HTML nanti.
- **Transcode ke Proxy**: Klik tombol **Transcode to Proxy** di tiap klip. LoaderFlow bakal pakai *FFmpeg* buat bikin file *proxy* (H.264) yang ringan buat diedit.

### Langkah 4: Kirim ke Editor
- **Kirim ke DaVinci Resolve**: Kalau aplikasi Resolve lagi kebuka di Mac kamu, klik tombol **DaVinci Resolve** di video, klipnya bakal langsung masuk sendiri ke Media Pool!
- **Export FCPXML**: Buka tab Workspace, kamu bisa *export* file XML yang isinya semua video & tag klip kamu untuk dibawa ke Final Cut Pro atau Premiere Pro.

---

## 3. Laporan (Reports) & Database

### Shoot List & Gallery Reports (Tab 📊 & 🖼️)
LoaderFlow secara otomatis bikin laporan HTML cakep berdasarkan video dan *tagging* kamu (Scene, Shot, Rating).
- **Shoot List**: Tabel data klip yang rapi dan siap *print*.
- **Gallery Report**: Laporan visual berupa *grid* gambar beserta metadatanya.
- Laporan ini kesimpen selamanya di dalam folder `reports` di Hardisk kamu.

### Cari Klip Lama (Tab 🔍 Database)
Lagi ngerjain *shooting* sinetron atau layar lebar berhari-hari? Kamu bisa cari klip lama.
- Di tab **Database**, pilih *root* Hardisk (folder paling depan).
- Klik **Scan Database**. LoaderFlow bakal ngebaca seluruh `metadata.json` di Hardisk itu.
- Kamu bisa langsung *search* nomer *Scene* atau Tanggal tertentu dari *project* manapun di Hardisk itu!

---

## 4. Ngelanjutin Project Kemaren (Hari Ke-2)
Misal kamu lagi di Hari ke-2 dan mau ngelanjutin project kemaren:
1. Buka LoaderFlow. (Aplikasi ini pinter, dia masih hafal *Project Title* dan folder terakhir yang kamu pake).
2. Kalau mau pindah project, tinggal klik **LOAD / SWITCH PROJECT** di menu kiri, terus pilih folder *Project* yang udah ada (contoh: `Misteri_GPU_Sakti`).
3. LoaderFlow langsung nampilin semua video kemaren di tab Gallery.
4. Pilih memory card (SRC) hari ini, lalu klik **Start Ingestion**. File baru bakal otomatis kesambung (append) ke *project* yang sama. Semulus itu!

---

## 5. Menghapus Jejak / Hapus Cache (Privasi)
Kalau kamu pakai **laptop rental/sewaan**, dan nggak pengen judul *project*, *cache* sistem, atau histori terbongkar pas laptop dibalikin:
1. Tutup aplikasi LoaderFlow.
2. Dobel klik file `LoaderFlow_Wipe_Traces.command`.
3. Tekan ENTER di jendela Terminal.
4. Semua ingatan, histori, dan *cache* LoaderFlow akan **terhapus bersih** dari sistem Mac tersebut.
5. Pindahkan `LoaderFlow.app` ke Trash/Tempat Sampah. Mac-nya udah bersih dan aman!

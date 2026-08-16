# 🗺️ LoaderFlow RC (Release Candidate) Roadmap

Dokumen ini merangkum peta jalan (roadmap) pengembangan **LoaderFlow** menuju versi Release Candidate (RC). Perubahan ini difokuskan pada perombakan alur kerja (workflow) UI agar lebih selaras dengan logika kerja *Data Wrangler / DIT* di lapangan, memastikan keamanan data, dan meminimalisir *human error*.

---

## 🎯 Filosofi Utama Pembaruan
1. **Linier & Terstruktur:** Alur kerja mengalir logis dari kiri ke kanan berdasarkan dua skenario utama produksi.
2. **Otomatisasi & Restriksi Aman:** Mengurangi beban kognitif user dengan mengotomatisasi hal-hal repetitif (seperti nama Loader & Prefix) dan mengunci kolom krusial agar tidak dimodifikasi secara sembarangan.
3. **Pemisahan Fungsi Terpusat:** Memisahkan manajemen/pengorganisasian data (Preparation) dengan pemrosesan berat (Transcode).

---

## 💎 Product Tiers (Rencana Komersial)
LoaderFlow akan dibagi menjadi 3 tingkatan (tiers) sesuai kebutuhan dan kemampuan perangkat keras di lapangan:
1. **LF Standar:** 1 *Source Ingest*. Tanpa fitur *External Preview*.
2. **LF Pro:** 2 *Source Ingest* secara paralel. Dilengkapi fitur *External Preview* (untuk *2nd Monitor*).
3. **LF Studio:** 3 *Source Ingest* atau lebih (tidak terbatas, tergantung kekuatan *hardware* & *USB/Thunderbolt card reader*). Dilengkapi fitur *External Preview* (*2nd Monitor*) dan output profesional ke **Broadcast Monitor via hardware DeckLink**.

---

## 🛤️ Skenario Alur Kerja (Workflow)
Desain tab dan tombol navigasi difokuskan untuk mengakomodasi dua kutub kebutuhan lapangan:

### A. Alur Kerja Gercep (Fokus Backup & Data Wrangler)
Bagi operator yang dituntut kecepatan tanpa perlu merender *proxy*:
1. **Project:** Bikin Project Baru.
2. **Ingest:** Copy data (jangan lupa kasih nama Card). 
3. **Preparation:** Lompat ke sini (tanpa fitur *playback*). Isi Tags dasar, tekan `Create Report`.
4. **Shoot List (FINAL):** Buka dokumen PDF laporan Ingest dan serahkan ke kru.

### B. Alur Kerja Komplit (Fokus DIT & Quality Control)
Bagi DIT yang mengawal kualitas warna dan *offline editing*:
1. **Project:** Bikin Project Baru.
2. **Ingest:** Copy data & Ingest Audio (jika ada *sound mixer*).
3. **Transcode:**
   - *Pilihan 1 (Preview LUT):* Masukkan 2 alternatif LUT $\rightarrow$ tekan Preview Still $\rightarrow$ otomatis terlempar ke **Gallery** untuk cek kecocokan warna $\rightarrow$ kembali ke Transcode.
   - *Pilihan 2 (Direct Transcode):* Centang *Card* yang mau di-*transcode*, pasang *Embedded LUT*, tekan tombol `Transcode`. 
   - (Opsional) Lakukan *Auto Sync Audio* dengan menekan tombolnya.
4. **Preparation:** Playback *proxy* ringan untuk *review*, isi Tags detail, berikan *Rating*, tulis *Notes* (jika ada klip *out of focus/shake*), lalu tekan `Create Report`.
5. **Shoot List (FINAL):** Buka laporan PDF komplit (lengkap dengan *Notes* dan QC) sebagai destinasi terakhir.

---

## ✅ Fixed Bugs (Pre-RC)
Keempat *bug* krusial berikut ini telah berhasil dibasmi dari codebase LoaderFlow:

- ~~**HTML Report URL Encoding (Bug Blank Screen Farid):**~~
  - **Status:** FIXED.
  - **Penyelesaian:** Meng-inject fungsi `urllib.parse.quote()` di dalam modul `cli/exporters.py`. Sekarang, semua jalur (path) gambar untuk laporan HTML akan di-encode secara aman (misal `#` menjadi `%23`), sehingga browser tidak akan lagi menganggapnya sebagai anchor/bookmark.

- ~~**Ghost Folder (Bug Isolate Shot):**~~
  - **Status:** FIXED.
  - **Penyelesaian:** Merajut rutin pembersih (*cleanup routine*) otomatis di dalam `api/main.py`. Setelah proses pemindahan klip selesai, sistem akan memindai folder `ingested_raw`, `proxies`, `stills`, dan `ingested_audio`. Folder manapun yang terdeteksi kosong melompong (ditinggal penghuninya) akan langsung dihapus tak berbekas menggunakan `os.rmdir()`.

- ~~**Auto Sync Crash Resilience:**~~ (Bug Farid "Failed to run Auto Sync")
  - **Status:** FIXED.
  - **Penyelesaian:** Membungkus mesin sinkronisasi (`sync_clip`) di dalam kalang utama (`api/main.py`) menggunakan blok pengaman `try...except`. Kini, jika FFmpeg tersedak oleh satu klip yang corrupt, sistem hanya akan mencatat dosa tersebut di terminal (log), dan langsung beralih memproses klip berikutnya tanpa membunuh server. (Catatan: Untuk timeout akibat jumlah file yang terlampau banyak, perombakan ke sistem Background Job tetap wajib dilakukan pada milestone berikutnya).

- ~~**FCPXML Import Error (DTD Validation Failed):**~~
  - **Status:** FIXED.
  - **Penyelesaian:** Memperbarui tata bahasa generator XML di `cli/exporters.py`. Atribut `src` pada elemen `<asset>` telah dihapus, dan kini jalur file disarangkan ke dalam elemen `<media-rep kind="original-media">` sesuai dengan standar ketat FCPXML v1.9+.

---

## 📑 Struktur Tab & Detail Fitur

### 1. Tab `Project` (Setup & Identitas)
Fokus pada inisialisasi identitas proyek sebelum mulai bekerja.
- **Auto-Prefix:** Prefix otomatis ditambahkan langsung ke nama episode/project. Ditampilkan jelas di atas kolom isian agar *user* langsung menyadari bentuk *prefix* unik proyek mereka.
- **Label "Loader" $\rightarrow$ "PH/Studio/Produser":** Mengubah field input manual agar sesuai dengan hierarki produksi. Kru produksi tetap ada.
- **Auto-Detect Loader Name:** Nama "Loader" (operator) tidak lagi diisi manual di tab ini. Sistem akan **otomatis menarik nama User OS komputer (Mac/Win/Lin)** dan menampilkannya di sebelah lokasi (sebagai informasi statis).
- **Dynamic OS Title Bar:** Judul jendela aplikasi (di *title bar* MacOS/Windows) yang saat ini statis bertuliskan "LoaderFlow", akan dibuat dinamis. Ia akan otomatis menampilkan Judul Project dan Episode yang sedang aktif (misal: "LoaderFlow - Mistery Kue Nastar Eps01") agar *user* lebih *aware* dengan proyek yang sedang dikerjakan.

### 2. Tab `Ingest` (Pintu Gerbang Utama)
Fokus pada keamanan *copy* data dari *Card* memori ke penyimpanan lokal.
- **Dual-Slot Ingest (Proven Concept):** Untuk versi RC ini, UI dan sistem *backend* akan dirancang untuk bisa menerima **2 *Source* (SD Card / CFast) secara bersamaan**. Ini bertujuan untuk membuktikan (*proven*) ketangguhan *logic concurrent copy* secara paralel (Pro Tier) sebelum dilepas ke skala tak terbatas (Enterprise).
- **Mandatory Card Name:** Proses Ingest **TIDAK BISA** dijalankan jika kolom Nama Card kosong. Ini adalah kunci integritas sistem.
- **Prefix Terkunci (Locked):** Penamaan Card akan otomatis ditambahkan *Prefix* dari Tab Project (ditampilkan di atas/samping isian). *Prefix* ini dikunci secara sistem (read-only) dan tidak bisa dirubah oleh *user*.
- **Real-time Ingest Log (UI Dashboard):** Memanfaatkan ruang kosong di bagian bawah layar Ingest untuk menampilkan daftar (*list*) interaktif klip-klip yang sedang/telah berhasil disalin. **TIDAK ADA thumbnail gambar di tab ini** untuk menghemat 100% *resource processing*. Log akan didesain murni berbasis teks (nama file, *checksum hash*, dan centang hijau status sukses) dengan estetika ala terminal/*hacker*. Ini memberikan *feedback* visual instan dan meyakinkan tanpa membebani performa I/O *hardisk*.
- **Mini SOP Navigation (Post-Ingest):** Setelah proses *ingest* selesai 100%, UI akan menampilkan dua tombol navigasi bercabang yang mengedukasi *user* tentang *workflow*:
  - Tombol 1: **"Go to Preparation (Fast Track)"** $\rightarrow$ Lompat langsung ke Preparation untuk sekadar *backup* data dan cetak laporan (tanpa fitur *playback*).
  - Tombol 2: **"Go to Transcode (Standard)"** $\rightarrow$ Lanjut ke proses pembuatan *proxy* agar *user* bisa melakukan *QC*, *Playback*, dan mengisi Tags detail (Rating/Notes) di tab Preparation nanti.

### 3. Tab `Transcode` (Tahap Pemrosesan)
Fokus pada pembuatan Proxy untuk Editor Offline dan kebutuhan Preview ringan.
- **Wajib Sebelum Review:** Diposisikan sebelum proses *tagging* agar DIT bisa merender Proxy MP4 terlebih dahulu sebelum melakukan penandaan *Notes* dan *Rating* yang membutuhkan *playback*.
- **Perombakan Layout UI (2 Kelompok Besar):**
  - **Kelompok ATAS (Preview on Gallery):** Area khusus untuk mengekstrak *still image* guna keperluan perbandingan warna (LUT).
    - *Card Selector:* Dropdown untuk memilih Card mana yang akan dijadikan *sample* (sehingga tidak membebani sistem membuat *still preview* untuk semua Card yang ter-*ingest*).
    - *LUT 1 & LUT 2 Picker:* Pemilih LUT untuk komparasi.
    - *Tombol "Create Preview Still":* Diubah desainnya menjadi kotak (box) secukupnya, tidak lagi memanjang sejajar layar agar tidak disalahartikan sebagai garis pemisah (*divider*).
  - **Kelompok BAWAH (Render Transcode):** Area eksekusi *rendering* berat. Fitur pengaturan dipindahkan dari atas ke area ini:
    - *Penghapusan Fitur Rename Output:* Opsi "Rename output using metadata" **DIHAPUS**. Karena posisi Tab Transcode sekarang mendahului proses *tagging*, klip belum memiliki metadata Scene/Shot/Take. Membaca metadata bawaan (*in-camera*) ARRI/RED dianggap sebagai *overkill* untuk tahap ini dan berisiko memberatkan sistem (Anti-Bloatware), sehingga fitur ini resmi dihilangkan dari UI.
    - *Select Resolution* & *Codec*.
    - *Thermal Safe Mode (Limit CPU Load)* $\rightarrow$ *Default Unchecked*.
    - *Cards to Transcode* (dengan opsi *Embedded LUT* per Card).
    - *Tombol Eksekusi:* "Auto Sync Audio" & "Transcode Video".
    - **UX Auto Sync Audio (Smart Feedback):**
      - *Real-time Progress Bar:* Wajib ada indikator progress (seperti proses *Transcode*) agar *user* tahu bahwa aplikasi sedang bekerja mencocokkan *file*, bukan *nge-hang* atau *ngelamun*.
      - *Non-Blocking Error (Resilience):* Jika ada satu klip yang bermasalah (video *corrupt* atau audio *error*), sistem **TIDAK BOLEH BERHENTI/CRASH**. Proses *sync* untuk klip tersebut di-*skip*, dan sistem lanjut menyinkronkan klip berikutnya.
      - *Sync Status Dashboard (Hacker Aesthetic):* Memanfaatkan ruang kosong di area bawah UI untuk menampilkan daftar klip yang gagal disinkronisasi. Desain visual area ini akan dibuat bergaya ala *terminal/hacker* di film *The Matrix* (teks monospaced hijau/merah di atas *background* hitam pekat) agar *user* (seperti Farid) merasa seperti "Neo" saat memantau *log error*. Klip yang sukses (*kawin sempurna*) tidak perlu mendominasi layar. UI harus fokus menyorot:
        1. **Klip "Jomblo":** Video yang tidak menemukan pasangan file WAV-nya.
        2. **Klip Error:** File video/WAV yang *corrupt* atau gagal diproses.
        Tujuannya agar operator (Loader) punya bukti otentik dengan tampilan yang sangat meyakinkan (*intimidating/pro*) jika kegagalan *sync* murni karena kesalahan *Soundman* di lokasi, bukan karena *software* LF yang rusak.

### 4. Tab `Shoot List` (Jantung Manajemen Footage) - *Dulu: Preparation*
Pusat kontrol *Data Wrangling* dan pengorganisasian metadata tempat kru secara fisik mencatat "Shoot List".
- **Manajemen Footage Penuh:** Pengisian Tags (Scene, Shot, Take, Rating, Notes), penandaan OT (Over Time).
- **Shooting Date Input:** Menambahkan kolom isian Tanggal (*Date Picker*) di sebelah Nama Card untuk mendokumentasikan kapan materi di dalam Card tersebut direkam (sekaligus penanda implisit *Shooting Days*).
- **Transfer & Isolasi Data:** Memindahkan (*transfer*) klip ke proyek lain, mengimpor *footage* dari proyek lain, dan fungsi Isolasi Shot khusus.
    - *Visual Import UI*: Saat melakukan *Import* dari proyek LF lain, UI akan menampilkan daftar klip lengkap dengan *thumbnail*, status *proxy*, dan metadata persis seperti di tab Shoot List.
    - *Aturan Import Klip Satuan*: Saat *user* mengimpor klip satuan (eksternal), sebuah *modal/pop-up* akan muncul memaksa *user* untuk mengisi Tags dasar (Scene, Shot, Take) dan Nama Card.
- **Hierarki Folder Siap Pakai:** Memastikan struktur fisik folder tertata rapi berdasarkan metadata (Scene/Shot) tanpa perlu melakukan *transcode* (sangat berguna untuk alur kerja yang hanya butuh *Raw Backup*).
- **Tombol Confirm (Finalisasi Struktur):** Setiap kali ada perubahan manajemen *footage* (seperti pindah *clip*, import *clip*, ubah nama Scene/Shot), *user* **WAJIB** menekan tombol `Confirm`. Tombol inilah yang mengeksekusi dan memfinalisasi perpindahan/penataan struktur folder fisik, bukan tombol *Create Report*.
- **Interlock Keamanan:** Tombol `Create Report` tidak akan aktif (disabled) dan tidak bisa ditekan apabila belum dilakukan `Confirm` terhadap perubahan manajemen *footage* yang ada.
- **Conditional Playback:** Tab Shoot List **TIDAK AKAN memutar video RAW**. Fitur *playback* (klik *thumbnail* untuk memutar video) hanya akan aktif dan bisa digunakan JIKA klip tersebut sudah memiliki Proxy (sudah melewati tab Transcode).
- **UI Full Path Info:** Menambahkan teks abu-abu (*muted*) yang berisi lokasi/path lengkap target *ingest* (misal: `/Volumes/Master/FX#_card_01`) tepat di sebelah nama *Card* pada tampilan *grid*.
- **Penyelarasan Kolom & Penguncian Sistem (Etos Kerja Profesional):** Bidang-bidang input sekunder (seperti **INT/EXT**, **Location**, dan **OT**) **TETAP DIPERTAHANKAN** dan tidak akan dihapus. Meskipun operator lapangan (seperti Farid) merasa kolom ini menambah kerjaan, detail tersebut sangat krusial (*urgent*) bagi workflow Sutradara/Sutradara Gambar di produksi kelas menengah ke atas dan pasar internasional (Indie Eropa).
- **Penguncian Nama Card pada Klip:** Kolom input **Card Name** di setiap kartu klip akan diubah statusnya menjadi **kunci/read-only (tidak bisa diedit)**. Ini bertujuan untuk mencegah kesalahan operasional (*human error*) karena nama Card adalah fondasi sistem untuk pelacakan struktur folder fisik pasca-ingest.



### 5. Tab `Gallery` (Tinjauan Visual)
Tab *Quality Control* (QC) visual, diposisikan sebelum mencetak Report akhir.
- **Pemisahan Logika Proxy vs Stills**: Video *Proxy* hasil *transcode* yang muncul di Gallery murni hanya bertindak sebagai **Video Preview** biasa (menampilkan apa adanya hasil *render*). 
- **LUT/Log Split adalah Wilayah Stills**: Logika untuk membandingkan warna (LUT 1, LUT 2, Log, dan Compare/Split) **sepenuhnya dikembalikan dan dibatasi pada area *Preview Stills*** (gambar statis/foto).

### 6. Tab `Report` (Terminal Akhir) - *Dulu: Shoot List*
Tempat sentral untuk meninjau hasil akhir, men-generate dokumen PDF, CSV, atau ALE untuk diserahkan ke *Post-Production*. 
- Akan otomatis terbuka setelah *user* menekan `Create Report` di Tab Shoot List.
- **Isolasi Logika:** Tab ini murni hanya menampilkan dan mencetak dokumen PDF hasil akhir. Tidak ada lagi fungsi pengeditan metadata di sini.
- **Satpam DaVinci (Pre-flight Check):** Saat menekan tombol `Send to DaVinci Resolve`, *backend* di `api/main.py` wajib mengecek *process list* OS (`pgrep Resolve`) untuk memastikan DaVinci Resolve Studio (Minimal versi 18) sedang menyala. Jika belum terbuka, sistem akan memblokir eksekusi dan memunculkan *alert* teguran di UI. Ini penting untuk mencegah *FusionScript API* mati/bunuh diri (*Segfault*) yang menyebabkan seluruh aplikasi LoaderFlow ikut *crash* tiba-tiba.
- **Sorting Laporan Berdasarkan Scene-Shot-Take (Tipe Laporan Kedua):** Menambahkan opsi untuk mencetak **tipe PDF laporan kedua (Editor/Shoot List Report)** yang diurutkan secara sekuensial berdasarkan **Scene $\rightarrow$ Shot $\rightarrow$ Take** (berguna untuk tim pasca-produksi/editor). Pilihan ini **TIDAK MENGHAPUS** tipe laporan pertama yang sudah ada (Daily DIT Report yang dikelompokkan per Card). Pada laporan tipe kedua ini, **setiap klip wajib menyertakan rujukan nama Card asalnya** secara jelas agar editor tetap dapat melacak lokasi file fisik di dalam struktur folder card yang tidak berubah.
- **Konfirmasi Integrasi NLE:** Memastikan ekspor timeline ke NLE (FCPXML/Resolve Bins) tetap mempertahankan struktur pengelompokan folder/bin otomatis berdasarkan nomor **Scene** (seperti yang sudah berjalan saat ini).



### 7. Tab `Search Footage` (Fitur Baru!)
- **Mesin Pencari Global:** Tab baru khusus untuk mencari klip dari seluruh *card* dan metadata yang sudah di-*ingest*.
- **Advanced Filtering:** Memudahkan DIT untuk mencari *shot* spesifik berdasarkan Scene, Shot, Take, Rating, atau Card. Sangat krusial untuk proyek berdurasi panjang (berhari-hari/berminggu-minggu).

### 8. Tab `Preference` (Pengaturan Global)
- Pengaturan umum seperti yang ada saat ini.
- **Override Loader Name:** Tambahan *setting* untuk mengisi Nama Loader secara manual. Jika kosong, *default*-nya akan kembali menarik Nama User Komputer. Sangat berguna jika komputer yang digunakan adalah mesin sewaan/milik orang lain.

---

## 🚀 Target Initial Release (Commercial)
Setelah versi RC lolos QC (Quality Control) dan siap rilis komersial, fitur-fitur final berikut **wajib** sudah rampung:
1. **Apple Developer Registration:** Aplikasi ditandatangani secara resmi (*code signing & notarization*) untuk rilis komersial.
2. **Decklink Output:** Dukungan fitur *External Preview* menggunakan *hardware* Decklink untuk *Broadcast Monitor* sudah terintegrasi dan berjalan mulus.
3. **Polesan UI/UX & Ikon:** Seluruh *in-app icons* (ikon aplikasi, ikon tombol, dan elemen grafis lainnya) **wajib dipoles** agar terlihat premium, tajam, dan profesional (selaras dengan prinsip desain visual yang kuat).

---

## 💼 Strategi Jangka Panjang (Monetisasi & Distribusi)
Untuk menjaga agar aplikasi tetap hidup (*sustainable*) namun sangat berpihak dan ramah pada *freelancer* di lapangan:

1. **Skema Lisensi Perpetual (Beli Putus):** Tidak ada sistem langganan (*subscription*) yang menyebalkan. *User* cukup bayar sekali untuk memiliki versi tersebut selamanya.
2. **Siklus Pembaruan (*Update Cycle*):**
    - **Minor Update & Hotfix (3-4 Bulan):** Pembaruan kecil gratis untuk menambal *bug*, optimalisasi UI, atau dukungan kamera baru. Menjaga aplikasi tetap responsif terhadap masukan lapangan.
    - **Major Release (1 - 1,5 Tahun):** Pembaruan besar berbayar (misal dari v1 ke v2) yang membawa perombakan/fitur raksasa. **User lama (versi sebelumnya) berhak mendapat diskon potongan harga 50%** sebagai bentuk apresiasi kesetiaan pelanggan.
3. **Sistem Lisensi 100% Offline (File `.lic` ala Air Manager):** 
    - Menggunakan sistem validasi lisensi lokal berbasis *Hardware ID* yang dienkripsi menjadi *file* `.lic` (anti *crack* dan 100% *offline* di lokasi syuting).
    - **Sistem Kuota & Reset:** 1 Lisensi mendapat jatah maksimum 3 kali *generate* *file* `.lic` (sebagai toleransi wajar untuk ganti mesin atau *install* ulang OS). Jika kuota 3 kali ini habis, *user* diwajibkan mengirim *email* dari alamat yang terdaftar untuk meminta *reset* kuota secara manual kepada *developer*. Cara ini sangat efektif mencegah pembajakan sambil tetap memanusiakan *user* yang sah.
4. **Prinsip Anti-Bloatware:** Komitmen kuat untuk menjaga esensi LoaderFlow sebagai aplikasi *Data Wrangling* & *Offline Prep* yang lincah, ringan, dan fokus. Menolak penambahan fitur-fitur "gimmick" atau *In-App Purchase* jebakan yang berpotensi memberatkan kinerja (*bloatware*).

---

## 💼 Product Tiering Strategy
Untuk memaksimalkan pendapatan sekaligus mengakomodasi perbedaan kebutuhan *user*, lisensi LoaderFlow akan dibagi menjadi 3 kasta utama berdasarkan beban kerjanya:

1. **LoaderFlow Lite / Retail (Target: Pemula / YouTuber / Wedding)**
   - Harga paling murah dan merakyat.
   - **Pembatasan Ingest:** Maksimal hanya bisa memproses *Ingest* dari **1 Card/Slot** dalam satu waktu (tidak bisa paralel). Cocok untuk *shooter* tunggal.
   - **Preview Visual:** Terbatas hanya di dalam UI aplikasi (layar utama). Tidak ada dukungan monitor eksternal.
2. **LoaderFlow Pro (Target: Freelancer / Indie Filmmaker)**
   - Harga kelas menengah.
   - **Pembatasan Ingest:** Maksimal bisa memproses *Ingest* dari **2 Card/Slot** secara bersamaan.
     * *Hardware Gate Safeguard (Mac/Win/Linux):* Fitur dual-card ingest ini hanya akan aktif jika spesifikasi hardware terdeteksi memadai (Minimal **Intel Core i7 Gen 8 ke atas, AMD Ryzen 7 ke atas, atau Apple Silicon M-Series**). Jika sistem mendeteksi spesifikasi di bawah itu (misal iMac Intel i5 lawas), slot card ke-2 otomatis terkunci/dinonaktifkan secara paksa di UI untuk mencegah kegagalan transfer atau OS *hang*.
   - **Preview Visual:** Mendukung output *Full Screen* ke **Second Monitor** (layar monitor ke-2 yang dicolok via HDMI/Type-C biasa).
3. **LoaderFlow Enterprise / Studio (Target: Production House / Layar Lebar)**
   - Harga lisensi premium / level dewa.
   - **Unlimited Concurrent Ingest (3+ Slots):** Tidak ada batasan jumlah *card* yang di-*copy* bersamaan. Bebas menyolok berapapun *card reader* yang sanggup ditangani USB *hub*.
   - **LTO Tape Integration:** Mendukung *backup* dan integrasi format arsip pita magnetik LTO / LTFS yang menjadi standar wajib asuransi perfilman.
   - **Preview Visual:** Dukungan penuh untuk pengiriman sinyal 10-bit ke **Broadcast Monitor** (*hardware* kelas atas via Blackmagic DeckLink/UltraStudio atau NDI *stream*).

---

## 💻 Minimum System Requirements
Karena LoaderFlow dirancang dengan filosofi "Anti-Bloatware" dan fokus pada stabilitas, aplikasi ini tidak membutuhkan *hardware* kelas dewa. Tidak ada "Recommended Specs", selama komputer melampaui batas minimum ini, aplikasi dijamin *ngacir*:

- **Sistem Operasi (OS):** 
    - **Mac:** macOS 12 (Monterey) atau yang lebih baru.
    - **Windows:** Windows 10 (64-bit) atau yang lebih baru.
    - **Linux:** Rocky Linux 8/9 (Standar *post-production* DaVinci Resolve/Flame) atau Ubuntu 22.04 LTS.
- **Prosesor:** Intel Core i5 (64-bit) atau Apple Silicon (M1 ke atas).
- **RAM:** 8 GB RAM (Kapasitas standar yang sangat aman untuk menjalankan UI, *backend* metadata, dan proses *transcode* FFmpeg secara bersamaan tanpa *bottleneck*).
- **Penyimpanan (Storage):** 500 MB ruang kosong untuk instalasi aplikasi. Disarankan menggunakan media penyimpanan berkecepatan tinggi (SSD/NVMe) untuk lokasi tujuan *copy*/*ingest* agar proses transfer data maksimal.
- **Resolusi Layar:** Minimum 1280 x 720.

---

## 🎯 Future Vision: MobileFlow (Creator Edition)
Meskipun LoaderFlow dirancang dengan DNA industri perfilman kelas berat (DIT, *Scene*, *Shot*, *Take*, MHL, *Proxy Workflow*), ada pasar masif yang juga menderita masalah manajemen *footage*: **Content Creators (Vlogger, Youtuber, Tiktoker, Videografer Pernikahan).**
Mereka merekam menggunakan campuran berbagai *gadget* (GoPro, *Drone* DJI, iPhone, Mirrorless) dalam satu acara tanpa sistem penamaan yang rapi, yang akhirnya membuat memori *hardisk* berantakan saat *editing* (CapCut/Premiere).

Ke depannya, sangat memungkinkan untuk membuka **"Lite Mode"** atau merilis versi khusus bernama **MobileFlow** dari *engine* ini. **MobileFlow pada dasarnya adalah gabungan (Hybrid) LoaderFlow + SpeedFlow versi ringkas.**

Penyesuaian yang akan dilakukan:
- **Penyederhanaan Tags:** Mengganti wajib isi "Scene/Shot/Take" menjadi sekadar "Event Name / Location / Date".
- **Multi-Device Ingest:** Memudahkan penyedotan data dari berbagai *gadget* sekaligus ke dalam satu struktur *folder* otomatis (berdasarkan ekstensi atau asal kamera).
- **Direct Rough-Cut (No Render):** Begitu file selesai di-*ingest*, *user* bisa langsung memotong dan menyusun urutan video (*rough cut*) langsung dari *file* MP4/MOV-nya tanpa perlu menunggu proses *render* *proxy*. Sangat *run-and-gun*.
- **Mobile Screen as Broadcast Monitor:** Fitur canggih yang menyiarkan (*stream*) *playback* dari aplikasi utama langsung ke layar *handphone/tablet* secara *real-time*. Layar HP ini bertindak sebagai *Broadcast Monitor* untuk QC (Quality Control), menjamin warna dan kontras yang dilihat editor 1:1 akurat dengan apa yang akan dilihat audiens mereka nanti (karena 90% penonton TikTok/YouTube menonton dari HP).
- **Inti Tetap Sama:** Meskipun UI-nya digabungkan dan disederhanakan, *engine* di belakangnya tetap menggunakan kecepatan I/O *Ingest* dan *playback engine* yang tangguh sama dengan versi *Pro/Studio*.---
*Roadmap ini disiapkan untuk dieksekusi secara bertahap (per-fase) untuk memastikan stabilitas aplikasi pada setiap perilisannya.*

### 9. Manajemen Project di Sidebar
- **Tombol Create New Project:** Menambahkan fungsi atau tombol navigasi di panel sebelah kiri (Sidebar) untuk mempermudah pembuatan proyek baru tanpa perlu menutup (*restart*) aplikasi sepenuhnya saat sedang mengerjakan proyek (*existing project*).

### 10. Penamaan & Alur Still Image (Preview vs Transcode)
- **Still dari Video Transcode (Kondisional):** Frame yang diekstrak setelah proses transcode selesai (yang filenya disimpan di dalam subfolder scene seperti `stills/KDTQ_CAM_B/KDTQ_Scene_5/`):
  - **Jika Transcode DENGAN Embedded LUT:** Warnanya sudah matang, maka namanya diubah menjadi **`Proxy_Still_Transcode.jpg`**.
  - **Jika Transcode TANPA Embedded LUT (Log):** Warnanya tetap LOG polos, maka namanya tetap menggunakan nama standar **`Proxy_Still_Log.jpg`**.
- **Preview Stills Standalone:** Memastikan bahwa jika DIT tidak menjalankan fitur "Preview Stills" (yang mengolah komparasi LUT1/LUT2 di folder induk), galeri tetap dapat membaca visual referensi yang diambil langsung dari video transcode (`Proxy_Still_Transcode.jpg` atau `Proxy_Still_Log.jpg`), bukan sekadar menampilkan `RawThumb.jpg` polos.

### 11. Multi-NLE XML Export Support
- **General XML (FCP7 XML / Premiere Standard):** Menambahkan opsi untuk meng-ekspor file XML universal berbasis FCP7 XML (.xml) agar file timeline / metadata klip hasil ingest bisa langsung dibuka di Premiere Pro, DaVinci Resolve v17 ke bawah (tanpa scripting), dan software editing lainnya.
- **Penyelarasan UI Label:** Mengubah label tombol di tab Shoot List dari "Send to NLE (XML)" menjadi **"Export to FCP (XML)"** untuk sementara waktu, karena output yang dihasilkan saat ini baru mendukung format spesifik FCPXML (FCPX Standard). Label akan dikembalikan ke "NLE" setelah support format XML universal di-build di versi berikutnya.

### 12. FCPXML DTD Validation Error (FCP v10.8.1+)
- **DTD Validation Failure:** Pada FCP v10.8.1+, import XML gagal karena DTD mendeteksi adanya atribut `src` langsung pada elemen `<asset>` (yang melanggar standar FCPXML v1.9+). 
- **Solusi/Rencana Perbaikan:** Di `cli/exporters.py`, atribut `src="..."` harus dicabut dari elemen `<asset>` dan dialihkan ke dalam *sub-element* `<media-rep kind="original-media" src="..." />`. Ini harus di-apply secara menyeluruh karena kodingan lama yang menggunakan `<asset src="..." />` masih aktif dan belum ter-update sempurna.

### 13. Resolve Transcode 'auto_cst' NameError
- **Bug/Error:** Ketika menjalankan transcode menggunakan **DaVinci Resolve Engine**, proses langsung gagal di awal dengan error `NameError: name 'auto_cst' is not defined` (yang di-render kapital `NAME 'AUTO_CST' IS NOT DEFINED` di UI).
- **Penyebab:** Pada `api/main.py` di dalam fungsi `run_transcode` (baris 1098), terdapat pengecekan `if auto_cst:` untuk menambahkan argumen `--auto-cst` ke subprocess Resolve. Namun, variabel `auto_cst` tidak dideklarasikan atau di-pass sebagai parameter di fungsi `run_transcode` tersebut (hanya ada di loop clip individual FFmpeg).
- **Rencana Perbaikan:** Aturan kewajiban LUT ter-embed ini sudah ditiadakan untuk tipe proyek Series. Validasi pemblokiran berupa fungsi `alert` tersebut akan dihapus dari logika `handleTranscode` di `App.jsx`, sehingga user bebas melakukan transcode Series tanpa harus menyertakan LUT (misal jika ingin menghasilkan proksi flat/log).

### 15. Kecepatan Ingest & Integritas Chain of Custody (MHL Bypass)
- **Temuan Lapangan:** Operator (seperti Farid) sering melakukan *bypass* dengan meng-copy manual file dari SD Card ke HDD via Finder terlebih dahulu, baru kemudian di-ingest via LoaderFlow. Alasannya karena proses Ingest + Verifikasi Hash (xxHash/MD5) langsung dari SD Card memakan waktu terlalu lama (*bottleneck* I/O kartu memori), sedangkan kru kamera menuntut SD Card segera dikembalikan.
- **Masalah:** Alur ini merusak fungsi utama MHL (Media Hash List). MHL yang dihasilkan hanya memverifikasi kecocokan antara HDD Backup dengan Target, bukan dari kartu asli. Jika copy manual di awal korup, MHL akan mendokumentasikan file korup tersebut sebagai "aman".
- **Rencana Solusi:** 
  1. Menambahkan opsi **"Fast Ingest (Tanpa Verifikasi Hash)"** di tab Ingest untuk kebutuhan darurat kecepatan transfer.
  2. Optimalisasi performa pembacaan *streaming hash* agar verifikasi berjalan paralel dengan proses tulis untuk memangkas waktu tunggu.

### 16. Optimasi Ekstraksi Thumbnail (Rujukan Klep / Slate)
- **Temuan Lapangan:** Operator mengeluh tidak bisa melihat gambar klep (*clapperboard*) pada thumbnail klip di UI.
- **Penyebab:** Saat ini, LoaderFlow mengekstrak thumbnail dari tengah-tengah video (`duration / 2.0`). Padahal, klep biasanya dipasang di awal video (detik ke-2 s/d ke-5) dan sudah diangkat saat video mencapai pertengahan durasi.
- **Rencana Solusi:**
  1. Mengubah default ekstraksi thumbnail cepat ke detik ke-3 atau ke-5 di awal video (fokus menangkap klep).
  2. Atau, menyediakan pilihan opsi di Preferences: **"Thumbnail Mode: Clapperboard (Detik ke-3)"** atau **"Thumbnail Mode: Action (Tengah Video)"**.

### 17. Evaluasi & Catatan Perbedaan Lintas Platform (Windows vs macOS vs Linux)
- **Kompatibilitas Codec Proxy (FFmpeg):**
  - *macOS:* ProRes (`prores_videotoolbox` & `prores_ks`) dan H.264 (`h264_videotoolbox`) didukung penuh hardware acceleration.
  - *Windows:* ProRes menggunakan `prores_ks` (CPU-based software encoding). Untuk H.264 proxy, memanfaatkan `h264_nvenc` (NVIDIA) / `h264_amf` (AMD) / `h264_qsv` (Intel) jika tersedia.
  - *Linux (Ubuntu/Rocky):* ProRes menggunakan `prores_ks`. Kompatibilitas `h264_nvenc` / `h264_vaapi` bergantung pada kelengkapan driver grafik di distro.
- **Playback Browser HTML5 (pywebview):**
  - *macOS (WebKit):* Native playback untuk MP4 (H.264/AAC) dan beberapa varian ProRes.
  - *Windows (WebView2 / Edge Chromium):* Native playback sangat lancar untuk H.264/AAC MP4.
  - *Linux (WebKitGTK):* Membutuhkan paket codec `gstreamer1.0-plugins-good`, `gstreamer1.0-plugins-bad`, dan `gstreamer1.0-libav` agar HTML5 video MP4 dapat berputar di UI tanpa layar hitam.
- **Monitoring Feedback Lapangan (Beta Testing):** Memantau laporan bug pengguna Windows & Linux terkait kegagalan render proxy, playback preview, serta penanganan path lokasi drive (seperti format `C:\` vs `/Volumes/`).

### 18. Interactive Floating Tooltips (Micro-Edukasi UI)
- **Kebutuhan Lapangan:** Mengatasi masalah *operator* (seperti Farid/kru +62) yang melewatkan fitur-fitur canggih (seperti *Quick Ingest*, *Parallel Backup Drive*, *Auto-CST*) karena tidak membaca manual atau takut mencoba tombol baru.
- **Rencana Fitur:**
  - Menambahkan *micro-tooltip* melayang (*floating tooltip*) di setiap tombol, input field, dan menu utama saat kursor *mouse* diarahkan (*hover*).
  - Teks penjelasan dibuat **singkat, padat, dan bahasa praktis lapangan** (contoh pada tombol Quick Ingest: *"Bypass Hash — Copy super cepat ke 2+ HDD sekaligus tanpa membebankan verifikasi checksum. Cocok saat kru kamera terburu-buru!"*).
  - Efek visual dibuat estetik ala UI pro (dark glassmorphism, *fade-in delay* 300ms agar tidak mengganggu).
  - Menyediakan toggle di Preferences: **"Show Helpful Tooltips"** (default: On).

### 19. Disiplin Arsitektur: Redesain UI Standalone Mode (Murni Single File)
- **Masalah UI/UX:** Posisi checkbox `[ ] Standalone Mode (Single File)` yang berdampingan dengan `[ ] Thermal Safe Mode` membuat antarmuka membingungkan — terkesan seperti opsi modifier padahal ia adalah skenario eksekusi tersendiri.
- **Rencana Redesain UI:**
  - Menghapus kontrol bentuk *checkbox* untuk Standalone Mode.
  - Memisahkan Standalone Transcode menjadi blok modal/panel tersendiri yang dipicu oleh tombol aksi khusus (misal: tombol **`+ Transcode Standalone File`**), sehingga tidak membingungkan hirarki kontrol *Card Transcode*.
- **Prinsip Murni Single File (Anti-Bloatware):**
  - Mode Standalone **DIKUNCI HANYA UNTUK 1 FILE PER EKSEKUSI**. Tidak akan dikembangkan menjadi multi-file / batch picker.
  - *Filosofi:* Mengantisipasi kegagalan berantai dan menjaga performa sistem. Jika ada klip yang gagal dalam transcode massal per-card, *user* cukup memanfaatkan fitur eksisting **`Skip Already Transcoded Clips (Resume)`**.
  - Mencegah aplikasi menjadi gemuk dan kompleks hanya demi mengakomodasi logika impulsif pengguna yang enggan mengikuti alur terstruktur.

### 20. Dual Language i18n System (Bahasa Indonesia & English)
- **Masalah UI/UX:** Tampilan antarmuka saat ini masih bercampur ("gado-gado") antara istilah bahasa Inggris dan bahasa Indonesia. Beberapa istilah teknis (seperti *"Skip Already Transcoded Clips"*) sering membuat operator lapangan (seperti Farid) kebingungan menerjemahkan artinya.
- **Rencana Implementasi:**
  - Membangun modul i18n (*internationalization*) terpusat untuk mengelola seluruh teks UI, tombol, label, opsi menu, hingga *floating tooltip*.
  - Menyediakan toggle pemilih bahasa di Preferences & Header utama: **`🌐 Language / Bahasa: [ Bahasa Indonesia | English ]`**.
  - **Bahasa Indonesia (Lokal Lapangan):** Menerjemahkan seluruh istilah teknis ke dalam Bahasa Indonesia praktis yang ramah operator (contoh: *"Skip Already Transcoded Clips"* $\rightarrow$ *"Lewati Klip yang Sudah Ditranscode (Lanjutkan)"*).
  - **English (International Standard):** Tampilan standar internasional untuk kebutuhan produksi mancanegara / kru asing.
  - **Pengecualian (Except About Box):** Panel *About Box* tetap menggunakan Bahasa Inggris utuh (*LoaderFlow - Release Candidate 1*, developer `yokitea - CBUS Multimedia`) demi konsistensi *branding* dan identitas legalitas pengembang secara global.

### 21. Cross-Platform Color & Gamma Consistency (Preview Still vs Playback Proxy Sync)
- **Masalah Lapangan:** Ditemukan perbedaan tampilan warna (khususnya warna merah baju & *skin tone*) antara foto sampel **Preview Still (JPG)** dengan video **Playback Proxy (MOV/MP4)** meskipun menggunakan file 3D LUT yang sama (`.cube`).
- **Penyebab Utama:**
  1. *Color Range Mismatch:* JPG Still diolah dalam *Full Range RGB (0-255)* sedangkan Video Proxy dienkode dalam *Limited/Legal Range YUV (16-235)*.
  2. *macOS AVFoundation Gamma Shift:* Player video WebKit Mac me-render video tanpa tag Rec.709 menggunakan *Gamma 1.96* alih-alih *sRGB/Gamma 2.4*, menyebabkan warna merah/skin tone terlihat lebih pucat/oranye pada video.
  3. *Missing Color Primaries Tags:* FFmpeg tidak menyuntikkan tag metadata warna secara eksplisit pada stream video proxy.
  4. *Cross-Platform Behavior (Windows WebView2 & Linux GStreamer):* Windows GPU driver dan Linux GStreamer memerlukan metadata `-color_primaries bt709` agar matriks konversi YUV-ke-RGB konsisten 1:1 dengan rendering foto JPG.
- **Rencana Solusi Komprehensif (Mac, Windows, & Linux):**
  - **Enkoding Video Proxy (FFmpeg):** Menyuntikkan flag metadata warna eksplisit `-color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv` pada seluruh enkoder (ProRes & H.264).
  - **Ekstraksi Preview Still (JPG):** Menyamakan matriks konversi `scale=in_color_matrix=bt709:out_color_matrix=bt709,lut3d=...` dengan `-color_range tv` agar rumus YUV-ke-RGB foto dan video 100% identik.
  - **Frontend CSS Hinting:** Menambahkan `video { color-interpolation: sRGB; }` pada styling frontend.

### 22. Future Enhancement: Unified About Box with Splash Screen Graphic
- **Rencana Penyempurnaan:**
  - Menyatukan menu About native macOS dan About Modal UI React agar memiliki *branding* dan alur yang terintegrasi penuh.
  - Memasukkan karya seni / grafik **Splash Screen** resmi LoaderFlow Pro ke dalam About Box.
  - Menyusun teks narasi lengkap, credits, dan lisensi resmi setelah draft materi dipaketkan oleh developer.

### 23. LoaderFlow Observer (Remote Live DIT Monitoring & Review Portal)
- **Latar Belakang & Kebutuhan Lapangan:**
  - Di lokasi syuting, Sutradara, Produser, DoP, atau Post-Production Supervisor sering berada di tenda monitor/basecamp terpisah dari meja/gerobak DIT (*DIT Cart*).
  - Kru sering bolak-balik bertanya kepada DIT: *"Klip adegan tadi udah ke-copy belum?"*, *"Bisa liat still grab scene 12 gak?"*, atau *"Total shoot time hari ini udah berapa jam?"*.
- **Konsep Fitur: LoaderFlow Observer Portal (Web-Based Read-Only Interface):**
  - DIT mengaktifkan toggle **"Start Observer Web Portal"** di LoaderFlow.
  - Sistem membuat Web Server lokal / Secure Cloud Tunnel ringan dengan akses PIN atau **QR Code Pairing** yang bisa langsung di-scan dari layar laptop DIT menggunakan iPad/iPhone/Android/Laptop kru.
- **Fitur Khusus Antarmuka Observer (Khusus Penonton / Reviewer):**
  1. **Live DIT Transfer HUD:**
     - Menampilkan status Ingest realtime per card (`Card A: 85% • 220 MB/s`, `Card B: Verified MHL Checksum ✅`).
     - Estimasi waktu selesai copy dan total sisa storage di drive master/backup.
  2. **Set Footage Gallery & Still Grabs Review:**
     - Review visual seluruh still image adegan per Scene/Shot/Take lengkap dengan metadata dan *Director Notes*.
     - Toggle preview tampilan *Rec.709 LUT* vs *LOG profile*.
  3. **On-Demand Web Proxy Stream Player:**
     - Memutar video proxy H.264/WebMP4 secara instan dan ringan lewat browser tablet/ponsel tanpa perlu transfer file fisik.
  4. **Live Daily DIT & Production Report:**
     - Ringkasan live statistik syuting (Total klip diambil, Take OK/NG/ALT, rasio durasi footage vs target jadwal, dan status kamera).
  5. **Keamanan & Restriksi Total (Zero Tampering):**
     - Portal Observer bersifat **100% Read-Only**. Kru tidak memiliki akses untuk menghapus file, mengubah metadata master, atau membatalkan proses transcode yang sedang berjalan di DIT Cart.


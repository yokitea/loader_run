# 📝 Formulir Feedback & Evaluasi: LoaderFlow (Beta 1)

Terima kasih sudah menjadi bagian dari Beta Tester **LoaderFlow**! 
Fokus aplikasi ini adalah untuk mempercepat dan mengotomatiskan tugas **DIT / Data Wrangler / Loader** di lapangan (mulai dari *ingest*, *transcoding*, hingga penyiapan *timeline* awal). 

Mohon isi *checklist* berikut selama 30 hari masa trial ini untuk membantu kami menyempurnakan LoaderFlow.

---

## 1. Instalasi & Kestabilan Sistem
- [ ] Apakah aplikasi berjalan lancar di OS kamu? (Windows / Mac Intel / Mac M-Series)
- [ ] Apakah ada *crash* atau *force close* saat aplikasi pertama kali dibuka?
- [ ] **Catatan/Kendala:** 

## 2. Proses Ingest & Keamanan Data
- [ ] Apakah proses penyalinan data dari *memory card* ke *hard drive* (Ingest) berjalan sesuai ekspektasi?
- [ ] Apakah indikator verifikasi MD5 Checksum berfungsi dan akurat memvalidasi file?
- [ ] **Catatan/Kendala:**

## 3. Transcoding (Pembuatan Proxy & Stills)
- [ ] Apakah pembuatan Proxy (via FFmpeg internal) menghasilkan file yang bisa di-*playback* dengan lancar?
- [ ] Apakah Stills (tangkapan layar otomatis) terekstrak dengan benar di setiap klip?
- [ ] Apakah kualitas *transcoding* (*Proxy/HQ*) sudah cukup untuk kebutuhan standar *offline*?
- [ ] **Catatan/Kendala:**

## 4. Integrasi DaVinci Resolve
- [ ] Apakah fitur "Send to DaVinci Resolve" berhasil mendeteksi Resolve yang sedang terbuka?
- [ ] Apakah bin/folder (Scene, NG_Shots, dsb) terstruktur dengan benar di dalam Resolve?
- [ ] Apakah warna klip (Hijau=OK, Kuning=ALT, Merah=NG) dan metadata otomatis masuk ke Resolve?
- [ ] Apakah "Rough Cut Timeline" berhasil terbentuk sesuai urutan *Take/Scene*?
- [ ] **Catatan/Kendala:**

## 5. Laporan (Shooting Report)
- [ ] Apakah dokumen PDF & HTML yang di-*generate* sudah cukup merepresentasikan *Shooting Report* harian?
- [ ] Apakah *thumbnail* (stills) muncul dengan benar di dalam PDF?
- [ ] **Catatan/Kendala:**

---

## 💡 Permintaan Fitur (Feature Request)

> [!WARNING]
> **ATURAN KERAS:** Kami **HANYA** menerima *request* fitur yang relevan dengan **kebutuhan Loader/DIT di lapangan**. 
> Segala *request* yang sifatnya menyeberang ke wilayah pekerjaan **Offline/Online Editor** (seperti *color grading advanced*, transisi, *sync audio* multi-kamera kompleks, dsb) otomatis **TIDAK AKAN KAMI PROSES**. Tugas LoaderFlow selesai ketika data sudah rapi masuk ke *timeline* awal.

**Fitur tambahan apa yang paling kamu butuhkan sebagai Loader/DIT?**
1. 
2. 
3. 

---
*Silakan salin teks ini dan kirimkan kembali kepada tim *developer* beserta lampiran error (jika ada).*

# Per-Card Embedded LUT for Proxy Transcode

## Konteks & Masalah

Saat ini LoaderFlow punya **2 LUT slot** di tab Transcode, tapi keduanya dipakai sebagai **preview reference** untuk monitor di lapangan (buat sutradara). Ini bukan LUT yang dibakar ke dalam proxy.

**Request:** Tambah opsi **"Embedded LUT"** per card yang dibakar langsung ke dalam file proxy hasil transcode — terpisah dari LUT preview.

**Use case:**
- 🎬 **Series/Mini Series**: Editor offline request proxy Rec.709 yang siap dipakai tanpa perlu *interpret footage* manual
- 🎥 **Feature Film**: Editor request look tertentu sudah tertanam di proxy
- 📷 **Multi-Kamera**: Card A = Sony FX6 (pakai LUT Sony), Card B = ARRI (pakai LUT ARRI) — masing-masing beda LUT

---

## Rancangan UI: "Cards to Transcode" yang Diperluas

Saat ini, section "Cards to Transcode" hanya berupa checkbox list sederhana.

**Perubahannya**: Setiap card akan diperluas dengan opsi embedded LUT:

```
╔══════════════════════════════════════════════════════╗
║  Cards to Transcode                                  ║
╠══════════════════════════════════════════════════════╣
║  ☑ FX3_007  │ Embedded LUT: [Auto-detect ▼] [Browse]║
║             │ ⚠️  Sony S-Log3 detected, no LUT found ║
╠──────────────────────────────────────────────────────║
║  ☑ ARRI_004 │ Embedded LUT: [None (No bake) ▼]      ║
╚══════════════════════════════════════════════════════╝
```

**Pilihan dropdown Embedded LUT per Card:**
- `None (No bake)` — tidak ada LUT dibakar, footage raw/log tetap apa adanya
- `Auto-detect` — sistem cari LUT dari folder `~/Movies/LoaderFlow_LUTs/` berdasarkan metadata kamera
- `Browse...` — pilih `.cube` file manual

---

## Flow Lengkap

```
User pilih card → pilih mode embedded LUT (None / Auto / Manual)
        ↓
Saat Transcode:
  - "None"   → transcode tanpa lut3d filter (footage log asli)
  - "Auto"   → cari LUT di ~/Movies/LoaderFlow_LUTs/{brand}/ 
                berdasarkan metadata → apply lut3d
  - "Manual" → apply lut3d dari path yang dipilih user
        ↓
Proxy dihasilkan dengan/tanpa LUT baked sesuai pilihan
```

---

## Hubungan dengan LUT Preview (yang sudah ada)

| | LUT Preview 1 & 2 | Embedded LUT (Baru) |
|---|---|---|
| **Tujuan** | Visual reference di monitor on-set untuk sutradara | Dibakar permanen ke file proxy |
| **Kapan apply** | Ditampilkan di Shoot List / Gallery UI | Saat render/transcode |
| **Hasil** | File proxy TIDAK berubah | File proxy mengandung LUT |
| **Target** | DOP/Sutradara | Editor Offline/NLE |

---

## File yang Dimodifikasi

### Frontend
#### [MODIFY] `App.jsx`
- Expand UI card list di "Cards to Transcode" dengan embedded LUT option per card
- State baru: `cardLutMap = { "FX3_007": { mode: "auto", path: "" }, "ARRI_004": { mode: "none", path: "" } }`
- Kirim `cardLutMap` ke endpoint transcode

### Backend
#### [MODIFY] `api/main.py`
- Terima `card_lut_map` dalam payload request transcode
- Teruskan `lut_path` per clip ke `transcode_video()`

#### [MODIFY] `cli/transcoder.py`
- Implementasi `find_auto_cst_lut(camera_brand, log_profile)` untuk Auto-detect mode
- Buat folder `~/Movies/LoaderFlow_LUTs/` + README saat startup (atau bisa juga di `start_app.py`)

---

## Open Questions

> [!IMPORTANT]
> Untuk **Auto-detect**, apakah mau pakai folder `~/Movies/LoaderFlow_LUTs/` yang kita buat bersama rencana Auto-CST (rencana sebelumnya)? Sekalian jadi satu ekosistem folder LUT yang konsisten. Pake ~/Movies/LoaderFlow_LUTs/

> [!NOTE]
> LUT Preview 1 & 2 yang ada sekarang apakah mau tetap dipisahkan atau digabung jadi satu sistem LUT? Gua rekomendasikan **tetap dipisah** biar tidak membingungkan workflow on-set vs. workflow transcode. Iyak Tetep DIPISAH.

Kalau setuju, klik **Proceed** dan langsung gua bangun!

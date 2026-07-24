# Auto-CST: Smart LUT Folder System

## Masalah
Filter `curves=` saat ini tidak bisa menghasilkan Rec.709 yang akurat dari S-Log3 karena S-Log3 adalah kurva proprietary Sony yang tidak dikenali `zscale`. Satu-satunya solusi akurat adalah menggunakan file `.cube` LUT resmi dari masing-masing pabrikan.

---

## Solusi: Folder LUT Terpusat + Auto-Detect

### 1. Folder LUT Khusus di System

Saat LoaderFlow pertama kali dijalankan, sistem akan otomatis membuat folder LUT di:

```
~/Movies/LoaderFlow_LUTs/
├── Sony/
│   ├── README.txt          ← Link download LUT resmi Sony
│   └── (drop .cube here)
├── Canon/
│   ├── README.txt
│   └── (drop .cube here)
├── Panasonic/
│   ├── README.txt
│   └── (drop .cube here)
├── ARRI/
│   └── README.txt
└── Custom/                 ← Untuk LUT user lainnya
```

Folder ini **persist** di luar app, jadi LUT tidak hilang saat update LoaderFlow.

---

### 2. File Mapping: Nama LUT → Kamera

Sistem akan mengenali LUT berdasarkan nama file yang mengandung keyword tertentu:

| Camera Brand | Log Profile | Keyword yang dicari di nama file |
|---|---|---|
| Sony | S-Log3 + S-Gamut3.Cine | `slog3`, `sgamut3cine`, `sgamut3.cine` |
| Sony | S-Log3 + S-Gamut3 | `slog3`, `sgamut3` (tanpa "cine") |
| Sony | S-Log2 | `slog2` |
| Canon | C-Log2 | `clog2`, `clog-2` |
| Canon | C-Log3 | `clog3`, `clog-3` |
| Panasonic | V-Log | `vlog`, `v-log` |
| ARRI | Log C3 | `logc3`, `logc`, `arrilogc` |
| Nikon | N-Log | `nlog`, `n-log` |

---

### 3. Auto-Detect Flow (saat Transcode dengan Auto-CST aktif)

```
Clip metadata → deteksi brand + log profile
      ↓
Scan ~/Movies/LoaderFlow_LUTs/{brand}/
      ↓
Ada LUT yang cocok? → Apply LUT via lut3d filter (AKURAT)
      ↓
Tidak ada LUT? → Tampilkan WARNING "No LUT found for [kamera]. 
                  Please add LUT to LoaderFlow_LUTs/Sony/"
                  + Fallback ke zscale (kurang akurat)
```

---

### 4. Tombol "Manage LUTs" di Settings

Di dalam panel Settings LoaderFlow, akan ada tombol **"📂 Manage LUTs"** yang:
- Membuka folder `~/Movies/LoaderFlow_LUTs/` langsung di Finder
- Menampilkan status LUT yang sudah terdeteksi per kamera
- Menampilkan instruksi cara mendapatkan LUT resmi

---

### 5. README yang Disertakan di Tiap Subfolder

Contoh isi `Sony/README.txt`:
```
LoaderFlow - Auto-CST LUT for Sony Cameras
==========================================
Download official Sony S-Log3 LUTs from:
  https://pro.sony/en_GB/products/luts

Expected filenames (case-insensitive):
  For S-Log3/S-Gamut3.Cine: must contain "slog3" AND "sgamut3cine"
  For S-Log3/S-Gamut3:      must contain "slog3" AND "sgamut3"
  
Examples of valid filenames:
  SLog3_SGamut3Cine_to_Rec709.cube
  Sony_SLog3_SGamut3.Cine_709_v1.1.cube
```

---

## File yang Dimodifikasi

#### [MODIFY] `cli/transcoder.py`
- Ganti filter `curves=` dengan logika pencarian LUT otomatis
- Implementasi `find_auto_cst_lut(camera_brand, log_profile)` function
- Fallback ke `zscale` jika LUT tidak ditemukan, + cetak WARNING

#### [MODIFY] `start_app.py`
- Buat folder `~/Movies/LoaderFlow_LUTs/` beserta subfolder dan README saat startup

#### [MODIFY] `api/main.py`
- Tambah endpoint `GET /api/luts/status` untuk status LUT per brand
- Tambah endpoint `POST /api/luts/open_folder` untuk buka folder di Finder

#### [MODIFY] `frontend/src/App.jsx`
- Tambah tombol **"📂 Manage LUTs"** di panel Settings
- Tampilkan status/warning LUT yang terdeteksi di tab Transcode

---

## Open Questions

> [!IMPORTANT]
> Untuk fallback jika tidak ada LUT: apakah tetap jalan transcode dengan warning, atau **stop dan minta user download LUT dulu**? Gua rekomendasikan tetap jalan pakai fallback agar tidak blocking workflow, tapi kasih warning kuning yang jelas di UI.

Kalau sudah setuju, klik **Proceed** dan langsung gua eksekusi!

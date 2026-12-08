# Rencana Implementasi: Memecah `QuickCDLModal.jsx`

Status: **rencana, belum ada kode yang diubah.**
Target: `frontend/src/components/QuickCDLModal.jsx` (12.878 baris).
Prinsip: **tidak ada perubahan perilaku**. Setiap fase harus lulus `npm run build`,
dan setiap fase satu commit yang bisa di-revert sendiri.

---

## 1. Peta terukur (dari file saat ini)

### 1.1 Komposisi file

| Bagian | Baris | Isi |
|---|---:|---|
| Konstanta + helper murni | 7–515 | `findFactoryLutMatch`, `isCameraIdtLut`, timecode, fps, `parseCubeFile`, shader source |
| `VideoScopes` | 743–1742 | **~1.000 baris** komponen scope WebGL |
| `ColorWheel` | 1743–1885 | 143 baris |
| `PrimarySlider` | 1886–1964 | 79 baris |
| Helper kurva | 1965–2162 | `DEFAULT_CURVES`, `evaluateCurveSpline`, `hasActiveCurves`, `buildSplineLUT` |
| `ColorCurveEditor` | 2163–2553 | 391 baris |
| `ExportCustomNameModal` | 2554–2689 | 136 baris |
| `drawCinemaTestPattern` | 2690–2762 | 73 baris |
| **`QuickCDLModal` (komponen utama)** | **2763–12878** | **~10.116 baris** |

### 1.2 Di dalam komponen utama

| Metrik | Nilai |
|---|---:|
| `useState` | **109** |
| `useEffect` | **68** |
| `useRef` | **185** |
| `useCallback` | **71** |
| `useMemo` | **17** |
| Logika (hooks + handler) | 2763–9293 (~6.500 baris) |
| JSX `return (` | 9294–12878 (~3.584 baris) |

### 1.3 Section JSX (dari komentar section di dalam `return`)

| Section | Baris | Ukuran |
|---|---:|---:|
| Top control bar | 9708–10320 | ~612 |
| Left canvas area | 10324–11308 | ~985 |
|  └ Split-screen reference panel | 10637–11308 | ~670 |
| Transport scrubber + hardware strip | 11309–11800 | ~490 |
| EV telemetry panel | 11801–11953 | ~150 |
| Right console (inspector) | 11954–12613 | ~660 |
|  ├ Exposure & WB | 12047–12130 | ~84 |
|  ├ **Tab wheels** | 12132–12191 | **60** |
|  ├ **Tab primaries** | 12193–12237 | **45** |
|  ├ **Tab numbers (RGB)** | 12238–12296 | **59** |
|  ├ **Tab curves** | 12297–12319 | **23** |
|  ├ Saturation | 12319–12335 | ~17 |
|  ├ LUT section | 12336–12552 | ~216 |
|  ├ Scopes | 12553–12586 | ~34 |
|  └ Notes | 12587–12613 | ~27 |
| Session look bank | 12614–12685 | ~72 |
| Footer / action bar | 12686–12857 | ~172 |
| Export name modal | 12858–12878 | ~21 |

### 1.4 Domain state (dari 109 nama `useState`)

`scope` · `decklink` · `playback/transport` · `reference viewer` · `LUT` ·
`grade` · `export` · `marks/stills` · `batch` · `split screen` · `session looks` ·
`devices` · `UI (floating/expanded/dragging/tab)`

---

## 2. Temuan yang menentukan arah rencana

1. **"Per tab" saja tidak menyelesaikan monolit.** Empat tab hanya ~187 baris JSX
   dari 12.878. Yang besar adalah logika hook/handler (~6.500) dan section JSX
   lain (~3.400).
2. **Tab berbagi satu state induk.** Memecah tab tanpa strategi akan menghasilkan
   prop drilling 30+ argumen atau memindahkan state (mengubah urutan hook =
   risiko besar). Karena itu tab dikerjakan **setelah** fondasinya, dengan
   **context** untuk model grade, bukan props satu per satu.
3. **Tidak ada test untuk modal ini.** Gate satu-satunya adalah `npm run build`
   (syntax/import) plus uji manual di macOS. Rencana harus mengakui ini, bukan
   berpura-pura.
4. **VideoScopes adalah 1.000 baris yang mandiri** dan paling aman dipindah
   lebih dulu.
5. **Helper publik** `findFactoryLutMatch` dan `isCameraIdtLut` di-export dari
   file ini; kalau dipindah, `QuickCDLModal.jsx` harus tetap me-re-export supaya
   pemakai lama tidak rusak (saat ini tidak ada pemakai lain di `frontend/src`,
   tapi jangan bergantung pada itu).

---

## 3. Target struktur

```
frontend/src/components/quickcdl/
  QuickCDLModal.jsx          ← shell: props, state induk, komposisi layout
  quickcdl.css              ← style yang sekarang inline di file (fase akhir)

  lib/
    constants.js            ← ENABLE_ENGINE_PREVIEW, FALLBACK_FORMATS, LOG_FORMAT_INDEX, VS/FS_SOURCE
    timecode.js             ← parseClipDuration, formatTimecode, formatDuration, parseClipFps, formatDisplayFps
    media.js                ← isHighResMaster, getVideoFrameRate, getBestDeckLinkMode, parseCubeFile, isValidScopeSource
    lut.js                  ← findFactoryLutMatch, isCameraIdtLut
    curves.js               ← DEFAULT_CURVES, evaluateCurveSpline, hasActiveCurves, buildSplineLUT
    testPattern.js          ← drawCinemaTestPattern

  widgets/
    VideoScopes.jsx
    ColorWheel.jsx
    PrimarySlider.jsx
    ColorCurveEditor.jsx
    ExportCustomNameModal.jsx

  sections/
    TopControlBar.jsx
    CanvasArea.jsx
    ReferencePanel.jsx
    TransportBar.jsx
    TelemetryPanel.jsx
    GradeConsole.jsx        ← exposure/WB + tab bar + saturation
    tabs/
      WheelsTab.jsx
      PrimariesTab.jsx
      NumbersTab.jsx
      CurvesTab.jsx
    LutSection.jsx
    ScopesSection.jsx
    NotesSection.jsx
    SessionLookBank.jsx
    FooterBar.jsx

  model/
    GradeContext.jsx        ← { values, setters, clip, disabled } untuk tab & console

  hooks/                    ← fase akhir, opsional
    usePlaybackEngine.js
    useDeckLink.js
    useScopes.js
    useReferenceViewer.js
```

---

## 4. Fase

Setiap fase: satu commit, `npm run build` hijau, tidak ada perubahan perilaku
yang disengaja, dan daftar cek manual yang menyertainya.

### Fase 0 — Baseline & guard (S)
- Catat hash file dan jumlah baris.
- Jalankan `cd frontend && npm run build` untuk baseline yang hijau.
- Tulis daftar cek manual di docs ini (lihat §6).
- **Exit:** build hijau tercatat.

### Fase 1 — Helper murni & konstanta (S)
- Pindahkan §1.1 baris 7–515 ke `quickcdl/lib/*`.
- `QuickCDLModal.jsx` meng-import dan **tetap me-re-export** `findFactoryLutMatch`
  dan `isCameraIdtLut`.
- **Risiko rendah:** tidak ada React, tidak ada state.
- **Exit:** build hijau; file turun ~450 baris.

### Fase 2 — Widget mandiri (M)
- `VideoScopes` (1.000), `ColorWheel` (143), `PrimarySlider` (79),
  `ColorCurveEditor` (391), `ExportCustomNameModal` (136).
- Props ditulis eksplisit; tidak ada yang mengubah urutan hook.
- **Exit:** build hijau; file turun ~1.750 baris.

### Fase 3 — Section JSX daun (M)
Urut dari yang paling sedikit ketergantungan state:
1. `FooterBar` (~172)
2. `SessionLookBank` (~72)
3. `ScopesSection` (~34) + `NotesSection` (~27)
4. `TelemetryPanel` (~150)
5. `TopControlBar` (~612)

Tiap section menerima props eksplisit (bukan closure), dan event handler yang
dipakai bersama tetap di induk.
- **Exit:** build hijau per section; file turun ~1.000 baris.

### Fase 4 — Per tab dengan context (M–L)
Ini permintaan "per tab", dikerjakan dengan benar:
1. Buat `GradeContext` berisi nilai grade, setter, `clip`, `disabled`, dan
   `fps` — apa pun yang dibaca tab.
2. Pindahkan tab bar + section Exposure/WB + Saturation ke `GradeConsole`.
3. `WheelsTab`, `PrimariesTab`, `NumbersTab`, `CurvesTab` membaca context,
   bukan 30 props.
4. **Aturan keras:** urutan `useState`/`useEffect` di induk tidak berubah pada
   fase ini. Context tidak memindahkan hook.
- **Exit:** keempat tab hidup di file masing-masing; build hijau; uji manual:
  tiap tab mengubah nilai yang sama seperti sebelumnya.

### Fase 5 — Reference panel & transport (M)
- `ReferencePanel` (~670) dan `TransportBar` (~490).
- Keduanya bergantung pada playback/ref state; props dikelompokkan per objek.
- **Exit:** build hijau; split-screen dan transport diuji manual.

### Fase 6 — Hooks per domain (L, opsional, paling berisiko)
Hanya kalau fase 1–5 sudah stabil. Pindahkan state + efek per domain ke hooks
(`usePlaybackEngine`, `useDeckLink`, `useScopes`, `useReferenceViewer`,
`useGradeDocument`). Fase ini mengubah kepemilikan state, jadi:
- satu domain per commit;
- urutan hook di setiap commit dibandingkan dengan baseline (hook tidak boleh
  berpindah urutan);
- uji manual wajib di macOS dengan DeckLink.
- **Exit:** `QuickCDLModal.jsx` < 1.500 baris, hanya komposisi.

---

## 5. Gate verifikasi

| Gate | Fase |
|---|---|
| `cd frontend && npm run build` | 0–6 (setiap commit) |
| `node --test frontend/src/services/tauriBridge.test.js` | 0–6 (tidak menyentuh modal, tapi memastikan bridge tidak ikut rusak) |
| `grep` tidak ada nama simbol lama yang hilang dari `QuickCDLModal` export | 1–2 |
| Uji manual macOS (lihat §6) | 2–6 |

**Tidak ada gate yang bisa dijalankan di Linux untuk perilaku UI** (mesin ini tidak
punya sesi grafis). Build adalah gate otomatis; sisanya manusia di depan layar.

---

## 6. Daftar cek manual (dijalankan setelah Fase 2, 4, 5, 6)

- [ ] Buka clip, modal muncul, judul dan info clip benar.
- [ ] Wheels: lift/gamma/gain mengubah gambar dan nilai tersimpan.
- [ ] Primaries: slider mengubah gambar; reset per slider bekerja.
- [ ] Numbers: nilai RGB cocok dengan wheels.
- [ ] Curves: tambah/geser/hapus titik, reset.
- [ ] Exposure/WB dan saturation mengubah gambar.
- [ ] LUT: pilih dari library, browse `.cube`, unload.
- [ ] Scopes: waveform/parade/vector/histogram bergerak.
- [ ] Transport: play/pause, J/K/L, step, in/out, poster, 3-frame grab.
- [ ] Split-screen reference: ref clip, look bank, sync lock.
- [ ] DeckLink (kalau kartu terpasang): device, mode, on/off, SDI sync offset.
- [ ] Save look, export, dan `onLookSaved` memicu badge di App.
- [ ] Tutup modal: tidak ada error di console, tidak ada kebocoran WebGL context.

---

## 7. Risiko

| Risiko | Dampak | Mitigasi |
|---|---|---|
| Tidak ada unit test untuk modal | Regresi tidak terdeteksi otomatis | Build per commit + daftar cek manual + satu fase satu commit |
| 109 `useState`/68 `useEffect` | Urutan hook berubah = bug halus | Fase 1–5 tidak memindahkan hook; Fase 6 hanya satu domain per commit |
| WebGL & ref timing | Context hilang / frame beku | Widget dipindah utuh (bukan ditulis ulang), props eksplisit |
| DeckLink & WS engine | Tidak bisa diuji di Linux | Jangan sentuh logikanya sampai Fase 6; uji di macOS |
| Context terlalu besar | Sama buruknya dengan prop drilling | `GradeContext` hanya untuk nilai/setter grade, bukan seluruh app |
| File 12.9k baris diedit manual | Konflik dan potongan salah | Ekstraksi dengan rentang baris yang diverifikasi build setiap langkah |

---

## 8. Definisi selesai

- `QuickCDLModal.jsx` hanya berisi komposisi (target < 1.500 baris).
- Tidak ada file hasil ekstraksi yang > 1.000 baris.
- Build hijau, dan daftar cek manual §6 lulus di macOS.
- Tidak ada perubahan perilaku yang tidak disengaja (diff hanya memindahkan kode
  dan menambah props/context).

---

## 9. Langkah pertama yang disarankan

Fase 0 + Fase 1 di satu commit kecil. Itu membuktikan alat ekstraksinya bekerja
pada file ini sebelum menyentuh React sama sekali.

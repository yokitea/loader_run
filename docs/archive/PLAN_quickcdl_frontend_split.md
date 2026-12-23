# Rencana Implementasi: Memecah `QuickCDLModal.jsx`

Status: **Fase 0–5 selesai dan terverifikasi runtime di Linux. Fase 6 dicoba,
lalu di-revert** karena hasil mekanisnya tidak bisa dipertahankan perilakunya.
Target: `frontend/src/components/QuickCDLModal.jsx` — saat ini **7.743 baris**
(baseline 12.878 baris, −5.135).
Prinsip: **tidak ada perubahan perilaku**. Setiap fase harus lulus `npm run build`,
dan setiap fase satu commit yang bisa di-revert sendiri.

### Progres

| Fase | Commit | `QuickCDLModal.jsx` | Gate |
|---|---|---:|---|
| 0 baseline | — | 12.878 | build hijau |
| 1 helper murni | `56287d6a` | 11.881 | build hijau |
| 2 widget | `63eb183b` | 10.146 | build hijau |
| 3 section daun | `18ce507e` | 9.096 | build + bridge 8/8 |
| — perbaikan props Fase 3 | `a97bcb7d` | 9.096 | build + bridge 8/8 |
| 4 tab grade | `0d976c3b` | 8.892 | build + bridge 8/8 |
| 5 reference & transport | `f4f6c7d6` | 7.743 | build + bridge 8/8 |
| 6 hooks per domain | `320c509c` (revert) | 7.743 | build + bridge 8/8 + mount browser |

Catatan: gate bridge dijalankan dari `frontend/` sebagai
`node --test src/services/tauriBridge.test.js`.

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

**Realisasi (0d976c3b):** yang dipindah adalah kelima blok kondisional tab
(termasuk strip Saturation), bukan tab bar dan panel Exposure/WB. Tab bar dan
Exposure/WB tetap di induk karena keduanya memakai banyak nama di luar domain
grade; memindahkannya akan membuat `GradeContext` tumbuh menjadi context app
penuh — kebalikan dari prinsip §7. `GradeConsole` hanya pemilik provider dan
urutan render tab. Context berisi 20 nilai/setter grade, dan setiap tab
mendapatnya lewat `useGradeContext()`, tanpa hook di dalam file tab.

### Fase 5 — Reference panel & transport (M)
- `ReferencePanel` (~670) dan `TransportBar` (~490).
- Keduanya bergantung pada playback/ref state; props dikelompokkan per objek.
- **Exit:** build hijau; split-screen dan transport diuji manual.

**Realisasi (f4f6c7d6):** `ReferencePanel` (57 nama induk) dan `TransportBar`
(42 nama induk) menerima masing-masing tiga props: `state`, `refs`, `actions`.
Pengelompokan ini mekanis (nama `*Ref` → `refs`, `handle*`/`set*`/`step*`/dll →
`actions`, sisanya → `state`), dan isi JSX tidak diubah sama sekali. Helper
`formatTimecode`/`formatDuration`/`parseClipDuration`/`parseClipFps` di-import
langsung oleh `ReferencePanel`. Kedua file tidak memuat hook; pengujian manual
yang masih wajib: split-screen, sync lock, slip, scrub, J/K/L, mark in/out,
poster, dan 3-frame grab.

### Fase 6 — Hooks per domain (L, opsional, paling berisiko)
Hanya kalau fase 1–5 sudah stabil. Pindahkan state + efek per domain ke hooks
(`usePlaybackEngine`, `useDeckLink`, `useScopes`, `useReferenceViewer`,
`useGradeDocument`). Fase ini mengubah kepemilikan state, jadi:
- satu domain per commit;
- urutan hook di setiap commit dibandingkan dengan baseline (hook tidak boleh
  berpindah urutan);
- uji manual wajib di macOS dengan DeckLink.
- **Exit:** `QuickCDLModal.jsx` < 1.500 baris, hanya komposisi.

**Realisasi: dicoba lalu di-revert (`320c509c`).** Versi mekanisnya sempat
mencapai `QuickCDLModal.jsx` 899 baris dengan 71 hook, tetapi tidak layak
dipertahankan:

- 59 dari 71 hook memakai nama yang tidak pernah diterimanya (mis.
  `useSlateState` memakai `safeClip`, `useRefWebGL2` kehilangan 18 nama).
  Penyebabnya: extractor hanya me-return nama yang masih disebut teks parent,
  sehingga nama yang hanya dipakai hook yang sudah pindah ikut hilang.
- Setelah repair, 47 call site memberi nilai sebelum dideklarasikan. Grafiknya
  bersiklus (`renderWebGL` butuh `bypass`, effect setelahnya butuh
  `renderWebGL`), jadi penyelesaiannya menuntut **reorder hook** yang dilarang
  rencana ini karena tidak bisa divalidasi tanpa macOS.
- Struktur hasil repair lebih buruk dari monolit: hook dengan 100+ parameter,
  sebagian menerima output-nya sendiri.

**Yang dipelajari dan dipertahankan:** build hijau bukan bukti modal berjalan.
Pada state Fase 5 ditemukan enam section (`TopControlBar`, `TelemetryPanel`,
`FooterBar`, `SessionLookBank`, `ScopesSection`, `NotesSection`) yang dipakai di
JSX tanpa import sama sekali, `SessionLookBank` mengembalikan container JSX tanpa
parent, dan `ScopesSection` meng-import default export sebagai named. Semuanya
hanya terlihat saat modal benar-benar di-mount di browser.

**Cara menguji di Linux (terbukti):** jalankan `npm run dev` di `frontend/`,
lalu buka entry smoke sementara yang me-render `<QuickCDLModal clip={mock} ... />`
di dalam error boundary. Mount mengeksekusi seluruh hook, dan klik tab grade
mengeksekusi komponen tab. Hasil pada state sekarang: modal render (2 canvas,
36 tombol), keempat tab bersih, tidak ada error. Sisa error konsol hanya karena
backend di `:8000` tidak berjalan.

---

## 5. Gate verifikasi

| Gate | Fase |
|---|---|
| `cd frontend && npm run build` | 0–6 (setiap commit) |
| `node --test frontend/src/services/tauriBridge.test.js` | 0–6 (tidak menyentuh modal, tapi memastikan bridge tidak ikut rusak) |
| `grep` tidak ada nama simbol lama yang hilang dari `QuickCDLModal` export | 1–2 |
| Uji manual macOS (lihat §6) | 2–6 |

**Sebagian perilaku UI ternyata bisa diuji di Linux** lewat browser (bukan sesi
grafis penuh): mount modal dengan clip mock di entry smoke sementara, lalu baca
console dan klik tab. Yang tetap tidak bisa diuji di Linux: DeckLink/SDI,
WebGL hardware nyata, dan alur yang butuh backend ingest sungguhan.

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

---

## 10. Checklist kerja per fase

Cara pakai: kerjakan satu kotak, jalankan gate, centang, commit. **Satu commit per
fase**, judul `refactor(quickcdl): <fase> ...`.

### Fase 0 — baseline
- [ ] `cd frontend && npm ci` (sekali per mesin).
- [ ] `npm run build` → catat output "built in …" dan hash file:
      `git hash-object frontend/src/components/QuickCDLModal.jsx`.
- [ ] `node --test frontend/src/services/tauriBridge.test.js` → 8/8.
- [ ] Simpan daftar cek manual §6 di issue/tiket sesi.
- Gate: build hijau. Commit: tidak perlu (tidak ada perubahan file).

### Fase 1 — helper murni
- [ ] Buat `frontend/src/components/quickcdl/lib/`.
- [ ] `constants.js`: `ENABLE_ENGINE_PREVIEW`, `IS_MAC_PLATFORM`,
      `ENGINE_PUSHES_PREVIEW`, `DEBUG_REVERSE`, `REVERSE_STUCK_SEEK_MS`,
      `FALLBACK_FORMATS`, `LOG_FORMAT_INDEX`, `VS_SOURCE`, `FS_SOURCE`.
- [ ] `timecode.js`: `parseClipDuration`, `formatTimecode`, `formatDuration`,
      `parseClipFps`, `formatDisplayFps`.
- [ ] `media.js`: `isHighResMaster`, `getVideoFrameRate`, `getBestDeckLinkMode`,
      `parseCubeFile`, `isValidScopeSource`.
- [ ] `lut.js`: `findFactoryLutMatch`, `isCameraIdtLut`.
- [ ] `curves.js`: `DEFAULT_CURVES`, `evaluateCurveSpline`, `hasActiveCurves`,
      `buildSplineLUT`.
- [ ] `testPattern.js`: `drawCinemaTestPattern`.
- [ ] Di `QuickCDLModal.jsx`: hapus definisi lama, import dari modul baru,
      **re-export** `findFactoryLutMatch` dan `isCameraIdtLut`:
      `export { findFactoryLutMatch, isCameraIdtLut } from './quickcdl/lib/lut'`.
- Gate: build + test bridge. Exit: file turun ~450 baris.

### Fase 2 — widget mandiri
Urut dari yang paling mandiri (jangan ubah isi komponen, hanya pindah + props):
- [ ] `widgets/ExportCustomNameModal.jsx` (136) — props: `isOpen, type,
      initialName, notes, onClose, onConfirm, isExporting`.
- [ ] `widgets/PrimarySlider.jsx` (79) — props: `label, value, min, max, step,
      defaultValue, unit, color, trackGradient, displayValue, onDisplayChange,
      onChange, onReset`.
- [ ] `widgets/ColorWheel.jsx` (143) — props: `label, color, rgb, master,
      minMaster, maxMaster, stepMaster, onRGBChange, onMasterChange, onReset`.
- [ ] `widgets/ColorCurveEditor.jsx` (391) — props: `curves, onChange`.
- [ ] `widgets/VideoScopes.jsx` (1.000) — props persis seperti signature sekarang
      (24 props; salin dari baris 743), tanpa mengubah isi.
- Gate: build per widget. Exit: file turun ~1.750 baris.

### Fase 3 — section JSX daun
Aturan: section menerima props eksplisit; handler bersama tetap di induk.
- [ ] `sections/FooterBar.jsx` (~172).
- [ ] `sections/SessionLookBank.jsx` (~72).
- [ ] `sections/ScopesSection.jsx` (~34) + `sections/NotesSection.jsx` (~27).
- [ ] `sections/TelemetryPanel.jsx` (~150).
- [ ] `sections/TopControlBar.jsx` (~612).
- Gate: build per section + cek manual §6 baris terkait. Exit: file turun ~1.000.

### Fase 4 — per tab (dengan context)
- [ ] `model/GradeContext.jsx`: isi `{ grade, setGrade, clip, disabled, fps }`
      (hanya nilai grade, bukan seluruh app).
- [ ] `sections/GradeConsole.jsx`: tab bar + Exposure/WB + Saturation.
- [ ] Pindahkan JSX tab apa adanya ke `tabs/WheelsTab.jsx`, `tabs/PrimariesTab.jsx`,
      `tabs/NumbersTab.jsx`, `tabs/CurvesTab.jsx`; ganti akses state dengan
      `useGradeContext()`.
- [ ] **Jangan** memindahkan `useState`/`useEffect` apa pun di fase ini.
- Gate: build + cek manual 4 tab. Exit: tab baris 12132–12319 pindah semua.

### Fase 5 — reference & transport
- [ ] `sections/ReferencePanel.jsx` (~670): props dikelompokkan per objek
      (`refView`, `lookBank`, `sync`), bukan 40 argumen.
- [ ] `sections/TransportBar.jsx` (~490).
- Gate: build + cek manual split-screen dan transport.

### Fase 6 — hooks per domain (hanya setelah 3–5 stabil)
Satu domain per commit, urut dari yang paling sedikit efek samping:
- [ ] `hooks/useGradeDocument.js` (grade, marks, save/export).
- [ ] `hooks/useScopes.js` (trigger, WebGL scopes).
- [ ] `hooks/useReferenceViewer.js` (ref clip, split screen, look bank).
- [ ] `hooks/usePlaybackEngine.js` (playing, currentTime, WS engine).
- [ ] `hooks/useDeckLink.js` (devices, mode, on/off, SDI offset).
- Per commit: bandingkan urutan hook dengan baseline (lihat §7), build, uji
  manual macOS.
- Exit: `QuickCDLModal.jsx` < 1.500 baris.

---

## 11. Template commit

```
refactor(quickcdl): <fase> <ringkasan singkat>

<apa yang dipindah dan ke mana, satu paragraf>
Tidak ada perubahan perilaku: <bukti, mis. "hanya props eksplisit" /
"urutan hook tidak berubah">.

Gate: npm run build (frontend) + node --test tauriBridge.test.js
```

## 12. Kalau sesi berhenti di tengah fase

Tulis di handoff: fase terakhir yang hijau, commit hash, dan file yang sedang
dipindah. Jangan tinggalkan `QuickCDLModal.jsx` dalam keadaan setengah
diekspor tanpa commit - build adalah satu-satunya penjaga, jadi build harus
hijau sebelum berhenti.

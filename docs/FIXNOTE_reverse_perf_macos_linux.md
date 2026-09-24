# Catatan Khusus Port: Fix Performa Reverse Playback — Engine macOS & Linux

**Status**

| Platform | File | Status |
|---|---|---|
| Windows | `native/decklink/decklink_output_engine_win.cpp` | ✅ SUDAH diterapkan & ter-compile (batch reverse-perf) |
| macOS | `native/decklink/decklink_output_engine.cpp` | ⬜ BELUM — lihat §3 (mayoritas TIDAK perlu port) |
| Linux | `native/decklink/decklink_output_engine_linux.cpp` | ⬜ BELUM — lihat §3 (mayoritas TIDAK perlu port) |

Gejala yang diperbaiki (di Windows + DeckLink Quad 2):

1. **GUI jank saat tekan J** (mulai reverse) — preview `<video>` melakukan backward seek
   presisi (full-GOP decode) di pipeline WebView2.
2. **SDI DeckLink tersendat, kadang jadi still, saat rate reverse dinaikkan** (-2/-4/-8) —
   engine reverse kehabisan frame di ready queue, dan jalur stop senyap menahan frame terakhir.

Catatan ini companion dari `FIXNOTE_uaf_lut_macos_linux.md` — kerjakan di mesin yang sama.

---

## 1. Perubahan di Windows (rujukan, jangan di-copy membabi buta)

Empat perubahan di `decklink_output_engine_win.cpp` (cari berdasarkan teks, bukan nomor baris):

### W1 — Jendela cache walk `seekAccurate`: 16 → 64 frame

Cari: `if (need_av_seek && cache && (target_sec - pts) < (16 * frame_dur))`
Ganti `16` → `64`.

Saat av_seek mundur, walk dari keyframe ke target hanya menyimpan frame di bawah target
ke `ramCache`. Jendela 16 frame memaksa re-walk keyframe penuh setiap 16/absSpd frame
keluaran — di -8x tuntutan decode naik ~GOP/4 frame PER frame keluaran → ready queue
kosong → SDI judder lalu still.

### W2 — `RamFrameCache`: 64 → 128 frame + cap byte

Cari: `RamFrameCache ramCache(64);` → `RamFrameCache ramCache(128, 2304ULL << 20);`

Tambah member `max_byte_capacity` + `total_bytes` dan evict LRU dengan DUA budget
(frame count + bytes) di `put()` — detail implementasi ada di versi Windows (blok
`// Evict LRU until BOTH budgets fit`). Tujuan: satu GOP utuh + jendela walk muat di RAM
(1080p: 128 × 7.9MB ≈ 1.0GB), cap byte mencegah sesi 4K membengkak (128 × 33MB = 4.2GB).

### W3 — Deadline walk: 120ms → 450ms

Cari: `std::chrono::milliseconds(120)` di dekat `max_decode_steps = 4000` → `450`.

Walk jendela-64 pada proxy long-GOP butuh ~200-300ms. Dipotong 120ms → `SEEK_INCOMPLETE`
tiap retry; retry REVERSE selalu av_seek ulang dari keyframe (forward-continue tidak
berlaku karena `current_pts > target`) → livelock → streak 3× no-progress → stop senyap
→ DeckLink menahan frame = **still permanen**. Responsivitas aman: `cancel` (=
`shouldSeek`) di-poll tiap packet, pause/seek tetap preempt ~1ms.

### W4 — Log stop reverse (diagnostik)

Dua situs stop di cabang reverse (`noteIncomplete(...)` dan `else` penutup):
tambah `std::cerr << "[DeckLink Engine] REVERSE STOPPED: ..."`. Tanpa log ini stop
terjadi SENYAP — GUI terus menganimasikan mirror sementara SDI membeku.

---

## 2. Kenapa macOS / Linux kemungkinan TIDAK terpengaruh

Struktur mereka sudah berbeda (dicek 2026-09-24):

| Aspek | Windows (lama) | macOS / Linux |
|---|---|---|
| Cache frame | `RamFrameCache ramCache(64)` (~531MB @1080p) | `RamFrameCache ramCache(600, frameSize)` (~4.9GB @1080p) — **sudah dalam** |
| Walk ke target | `seekAccurate` + budget 4000 step/120ms + `SEEK_INCOMPLETE` | `seek()` + preroll `while(true)` dengan `abortFlag` poll — tanpa deadline, tanpa streak-stop |
| Stop reverse senyap | Ada (`noteIncomplete` → `isPlaying=false`) | Mekanisme `noteIncomplete` tidak ada |
| Window walk put | 16 frame | Belum diverifikasi — jalur put tersebar (`ramCache.put(...)` di banyak titik, termasuk keyframe/GOP) |

Konsekuensi: W1/W2 sebagian besar **N/A** (cache sudah 600), W3/W4 mekanismenya tidak ada.
Kemungkinan besar tidak ada yang harus diubah — cukup VERIFIKASI (§4).

---

## 3. Jika gejala yang sama muncul di mesin itu

1. **Reverse tersendat makin parah saat rate naik / SDI still** → cek dulu apakah walk
   mereka menyimpan frame di `ramCache` selama preroll. Cari `ramCache.put` dalam loop
   preroll `seek()` (± baris 482+ di Linux). Jika hanya frame target yang di-put →
   port pola W1: simpan seluruh walk dalam jendela ≥64 frame di bawah target.
2. **Ada stop senyap reverse** → cari `isPlaying.store(false` di dalam loop playback
   reverse; tambah log W4 agar stop terlihat di konsol.
3. **Preroll bisa menggantung lama pada file aneh** → port W3 (`max_decode_steps` +
   `seek_deadline` + `SEEK_INCOMPLETE` + `noteIncomplete`) dari Windows — hanya jika
   memang terlihat menggantung; `abortFlag` mereka sudah mencegah wedge tanpa deadline.
4. **RAM** — jangan turunkan `600`; kapasitas itu adalah bagian kenapa mesin mereka aman.

---

## 4. Verifikasi di tiap mesin

1. **Compile** — 0 error (macOS: toolchain mesin; Linux: `BUILD_LINUX.md` /
   `BUILD_ROCKY_LINUX.md`).
2. **Ramp reverse di SDI**: play → J (-1) → J (-2) → J (-4) → J (-8), tahan beberapa
   detik di tiap rate → gambar terus bergerak, **tidak pernah membeku (still)**.
   Rate tertinggi boleh judder ringan (decode budget) tapi tidak boleh berhenti.
3. **Jank GUI saat tekan J**: tekan J pertama kali — UI tidak boleh tersendat
   (perbaikan frontend-nya ada di `QuickCDLModal.jsx`, ikut repo, tidak perlu port).
4. **Log**: konsol tidak menampilkan `[DeckLink Engine] REVERSE STOPPED` (jika W4 di-port).
5. **Lompat balik**: hentikan reverse di tengah clip, putar maju, ulangi — konsisten.

---

*Bagian dari audit LoaderFlow (seri reverse-perf). Fix Windows-nya sudah masuk tree.*

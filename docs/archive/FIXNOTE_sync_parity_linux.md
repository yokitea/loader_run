# Catatan Khusus Port: Sync/Live-Calibration Parity — Engine Linux (Fix Audit #1 & #2)

**Status**

| Platform | File | Status |
|---|---|---|
| Windows | `native/decklink/decklink_output_engine_win.cpp` | ✅ referensi berbeda: `syncOffsetFrames{1.0}` dipakai sebagai wall-clock pacing (`:2485`), tanpa handler `action:sync` |
| macOS | `native/decklink/decklink_output_engine.cpp` | ✅ sumber kebenaran: default `{3.0}` (`:3445`), seek lead (`:4306-4309`), store applied (`:4574`), handler `action:sync` (`:4591-4640`), blok 2b nudge (`:5124-5144`) |
| Linux | `native/decklink/decklink_output_engine_linux.cpp` | ✅ DITERAPKAN 2026-09-25 (`-fsyntax-only` clang++ EXIT=0, 0 error, 5 warning pre-existing sama seperti baseline) |

Audit awal: `syncOffsetFrames` di Linux cuma deklarasi `{1.0}` + store dari hot-reload
`sync_offset_frames` — **tidak pernah dibaca** (dead). Handler `action:sync` tidak ada
(padahal sender sungguhan ada: `POST /api/decklink/sync` → UDP `decklink_manager.py :1331`,
payload `{"action":"sync","time":...,"sync_offset_frames":...}`). Blok `sync_time` lama
hard-seek >0.15s juga sender-nya tidak ada (mati).

Nomor baris per 2026-09-25 dan bisa bergeser — cari berdasarkan teks, bukan angka.

---

## 1. Fix #1 — `syncOffsetFrames` jadi hidup (lead + 2b nudge)

### 1a. Default & hot-reload (macOS parity)

- Deklarasi: `std::atomic<double> syncOffsetFrames{1.0};` → `{3.0};`
  + komentar mac (`Default 3 frames playout pipeline lead compensation ...`).
- Hot-reload `sync_offset_frames`: fallback `1.0` → `0.0` + clamp `±30.0`
  (mac `:4826-4828`). Catatan: nilai live datang dari heartbeat GUI
  (`sdiSyncOffset`, default `0.0`) — jadi perilaku default netral sampai user
  menggeser slider SYNC.

### 1b. Seek/play lead (mac `:4306-4309`)

Di blok `if (isPlayAction)`:

- Hitung `leadOffsetSec = syncOffsetFrames / fps` **hanya** bila `seekT >= 0 && spd > 0`
  && `activeDecoder` ada (dibaca di bawah `decoderMutex`, scope pendek).
- `targetSeekPos = max(0.0, seekT + leadOffsetSec)` (seek biasa/pause/reverse: lead 0).
- `isRedundant` dibandingkan ke `seekT + leadOffsetSec` supaya play+time berulang
  setelah lead-seek tetap ter-deteksi redundant (guard Linux `:2286` tetap utuh).
- Setelah seek prime + anchor clock: `currentAppliedOffsetFrames = leadOffsetSec > 0
  ? syncOffsetFrames : 0` — posisi sudah "bake" lead-nya, jadi blok 2b tidak
  double-apply (padanan mac `:4574`).

### 1c. Blok 2b live nudge (mac `:5124-5144`)

Disisipkan di playout loop **setelah** pause-wait (step 2, `continue`), **sebelum**
backpressure (step 3) — hanya jalan saat `isPlaying`:

- `delta = syncOffsetFrames - currentAppliedOffsetFrames`
- `delta >= 1` → `advanceCount = min(4, (int)delta)` × `decodeNextFrame` di bawah
  `decoderMutex` (frame di-skip/dibuang), `applied += advanceCount`
- `delta <= -1` → `delayCount` × decrement bookkeeping saja (comment mac dipertahankan)

### Bookkeeping `currentAppliedOffsetFrames` (deviasi sadar dari mac)

Linux memakai invariant jujur: **applied = lead yang benar-benar ter-bake di posisi**.

| Sumber seek | mac (`:4574`) | Linux (baru) |
|---|---|---|
| play + time, forward (lead terpasang) | `syncOffsetFrames` | `syncOffsetFrames` |
| play + time tanpa lead / pause-seek / scrub | `syncOffsetFrames` (tak bersyarat) | `0.0` |
| ganti `video_path` | — (tidak ada store) | `0.0` |
| soft-seek handler sync (>40 frame, target sudah termasuk lead) | inline seek, tidak update | `leadFrames` |

Alasan: dengan mac, scrub lalu play-tanpa-time tidak pernah memasang lead sama sekali
(2b delta 0 padahal lead belum terpasang); di Linux scrub → applied 0 → 2b langsung
memasang lead saat play. Store mac tanpa syarat juga berisiko double-apply di Linux
karena mekanisme pacing-nya beda.

## 2. Fix #2 — handler `action:sync` (mac `:4591-4640`)

Blok `sync_time` lama **diganti** (posisi sama: setelah hot-reload `sync_offset_frames`
& switch `video_path`, sebelum `loop`/`mark_in`/`isPlayAction`) dan menerima dua aksi:
`"action":"sync"` (sender asli) dan legacy `"action":"sync_time"`. Selalu `return;`.

Alur (hanya bila `syncT >= 0`, `isPlaying`, dan `syncPath` kosong **atau** sama dengan
`activeVideoPath` — lihat deviasi di §3):

1. Baca `fFps` (fallback 25), `isRevPlayout = playbackSpeed < 0`.
2. `effectiveSyncT = syncT + (isRevPlayout ? 0 : syncOffsetFrames)/fFps`
   (lead forward-only, mac `:4611-4615`).
3. `driftFrames = (current_pts - effectiveSyncT) * fFps`; aksi hanya bila `|drift| > 2`:
   - **Reverse**: `reverseFrameAccumulator += clamp(driftFrames*0.15, ±0.8)`
     (mac `:4618-4623`; via load/store eksplisit — compile `-std=c++17`,
     `atomic<double>` tanpa `operator+=`).
   - **Makro >40 frame**: deferred soft-seek — `targetSeekTime = effectiveSyncT`,
     `shouldSeek = true`, `currentAppliedOffsetFrames = leadFrames`,
     `flushHardwareQueue()` + notify. Step 1 playout loop yang eksekusi: flush queue,
     re-prime decoder, `playTrackingActive=false` → re-anchor clock hardware
     (Linux `:3132` setelah penambahan). Padanan mac inline seek `:4628`, tapi Linux
     wajib lewat step 1 supaya anchor clock di-reset (inline seek tanpa reset anchor
     akan melawan clock-lock catchup).
   - **Forward ahead (2..40)**: micro-hold `clamp(driftFrames*0.15, maks 0.8 frame)/ffps`
     — tidur sambil memegang `decoderMutex` (maks ±32ms @25p), playout loop ikut
     tertahan, frame antrean menyerap stall, jam GUI mengejar.
   - **Forward behind**: skip `min(4, |drift|*0.15)` frame via `decodeNextFrame`
     (bounded 4 frame per pesan).

### Kenapa Linux tidak persis mac

mac mengoreksi forward lewat `mediaFrameAccumulator -= nudge` (pacing accumulator
`:4632-4633`). Linux memakai clock-lock hardware + backpressure queue — accumulator
forward Linux **vestigial** (hanya di-reset, tidak pernah pacing) → koreksi diwakili
hold (ahead) / skip (behind), skema tujuannya sama: tarik `current_pts` ke
`effectiveSyncT` tanpa hard seek kecuali makro.

### Sengaja TIDAK di-port

- Blok `trans_type` heartbeat (mac `:4643+`) — Linux tanpa transition compositor.
- `masterSyncTime` / `hasMasterSync` — konsumen (blok 2c) sudah di-revert `32391a9e`,
  mac sendiri cuma menulisnya tanpa pembaca.
- **Audit #3 `ENGINE_PUSHES_PREVIEW`** — flag tetap `IS_MAC_PLATFORM`
  (`QuickCDLModal.jsx:13`); Linux TETAP push LFPV di vsync tapi GUI memakai mirror
  HTML5 (rAF clock, re-anchor >200ms). **Belum di-approve.**
- timeupdate source (Linux di hardware vsync `:1775`, mac saat queue — Linux lebih
  akurat), M1 preload N/A di Linux.

### Deviasi kecil yang disadari

1. **`syncPath` kosong diizinkan** — mac mensyaratkan `!syncPath.empty()`
   (`:4598`) sehingga sender asli Python (tanpa `video_path`) jadi no-op di mac;
   Linux memakai `syncPath.empty() || syncPath == activeVideoPath` supaya
   `POST /api/decklink/sync` benar-benar bekerja.
2. **Urutan pesan gabungan** — Linux memproses `sync_offset_frames` SEBELUM handler
   sync (blok hot-reload lebih dulu) → nilai offset terbaru langsung dipakai koreksi;
   mac kebalikannya (handler `:4591` sebelum hot-reload `:4824`).
3. Race kecil `reverseFrameAccumulator` (handler vs playout) — sama seperti mac
   (plain double), nudgese dormant path, diterima.

---

## 3. Verifikasi

1. **Compile**: `clang++ -fsyntax-only -std=c++17 -Wall -Wextra -I. -Iinclude_linux
   -Ilibs/IXWebSocket -Iffmpeg_win/include decklink_output_engine_linux.cpp`
   → EXIT=0, 0 error, 5 warning pre-existing (sama dengan baseline sebelum edit).
2. **Netral-default**: GUI `sdiSyncOffset` default `0.0` → lead 0 → perilaku playback
   tidak berubah sampai slider SYNC digeser.
3. **Smoke (setelah Flatpak rebuild di Nobara, test di Rocky 9)**:
   - Slider SYNC 0 → geser ke +5 saat play 1x → tanpa hard seek/lost frame,
     konten hardware maju ±5 frame dari GUI (bookkeeping 2b), tetap stabil.
   - Scrub lalu play → posisi main dari target (lead terpasang sekali, tidak dobel).
   - `POST /api/decklink/sync` (curl) saat play → tidak ada seek/ glitch untuk
     drift ≤2 frame; drift besar (paksa `time` jauh) → koreksi step-wise (skip/hold)
     atau soft-seek tunggal bila >40 frame.
   - Reverse (J) + sync → accumulator di-steer, tidak ada hard seek.

---

*Bagian dari audit LoaderFlow (seri sync/JKL parity). Scope fix #3 (engine push
preview ke GUI di Linux) masih tertahan — belum di-approve.*

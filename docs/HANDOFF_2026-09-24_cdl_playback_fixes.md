# Handoff Sesi — 24 Sep 2026: Seri Fix CDL Playback + Reverse-Perf

**Untuk agen berikutnya:** baca dokumen ini SEBELUM menambah fitur / tweak di jalur
QuickCDL ↔ DeckLink ↔ engine. Isinya: yang sudah beres, invarian yang jangan dilanggar,
di mana knob-nya, dan sisa pekerjaan.

---

## 1. Status akhir sesi

- Branch: **`fix/cdl-web-proxy-playback`** — 7 commit, **belum di-push** (lokal).
- Working tree bersih KECUALI 3 strays yang **sengaja dikecualikan** (bukan perubahan sesi
  ini — jangan di-commit kecuali user minta):
  - `native/decklink/libs/IXWebSocket` (pointer submodule)
  - `.kilo/`
  - `.github/workflows/opencode.yml`
- Semua fix teruji di hardware **DeckLink Quad 2** + konfirmasi visual user:
  GUI halus saat tekan J; SDI tidak pernah membeku (still) di reverse -1..-8.
- Aplikasi dalam keadaan ditutup; `native/decklink/decklink_output_engine.exe` sudah
  build terbaru (compile via `compile_win.bat`, SUCCESS).

### Daftar commit sesi ini

| Hash | Pesan | Isi ringkas |
|---|---|---|
| `02b867e6` | `fix(cdl): harden QuickCDLModal keyboard, WS lifecycle, and playback effects` | Ended-guard + shuttle reset, pushMarksToTransport, PLL dwell 120ms + hysteresis, SeekReason + budget + incomplete-streak, keyboard M1/M3/M4, deps TDZ (M7) |
| `03a6daf8` | `fix(tauri): honest WS acks, bind retry, and panic-free async backend proxy` | `decklink_ws.rs`: ack jujur + `request_frame` + bind retry; `lib.rs`: `invoke_backend` async (hilangkan 18 panic/kelompok) |
| `41ace405` | `fix(decklink): lut mutex scope, seek budget, bounded queues, SDI handshake` | lutMutex whole-body (UAF), budget seek 4000/120ms + `noteIncomplete`, queue wait 40/100ms, baris handshake `SDI Hardware Output ENABLED` di stdout engine |
| `287d7884` | `docs: port note for the lutMutex UAF fix on macOS/Linux engines` | `docs/FIXNOTE_uaf_lut_macos_linux.md` |
| `4ab97489` | `fix(cdl): reverse preview mirror — fastSeek + 50ms throttle under native` | Prime/direct/drain pakai `fastSeek` saat native; throttle preview 50ms |
| `0e49d183` | `fix(decklink): reverse walk cache window + seek deadline (Windows engine)` | Window walk 16→64, cache 64→128 + byte cap 2.25GB, deadline 120→450ms, log `REVERSE STOPPED` |
| `d021929a` | `docs: reverse-perf port note for macOS/Linux engines` | `docs/FIXNOTE_reverse_perf_macos_linux.md` |

---

## 2. Ringkasan yang sudah dikerjakan (biar tidak dobel)

1. **Round 1 CRITICAL/HIGH** — ended-guard `handleDeckLinkEnded` (early-return saat
   reverse), lutMutex UAF, lifecycle WS `useDeckLinkCanvasStream`, wrap authority ke
   Rust driver (`pushMarksToTransport`), PLL dwell+hysteresis, SeekReason+cancel atomic.
2. **Round 2 HIGH** — WS ack jujur (bukan `ok:true` palsu), bind 8765 retry 2s,
   `request_frame` via `LAST_PREVIEW`, bounded queue wait C++.
3. **Round 3 MEDIUM keyboard** — M1 throttle stamp (gate auto-repeat OS), M3 plain-L
   `!e.shiftKey`, M4 `window blur` clear latch K, M7 deps TDZ via bridge
   `deckLinkLatestRef`.
4. **Bug ketika runtime test** — (a) `invoke_backend` di `src-tauri/src/lib.rs` dari
   `#[tauri::command(async)]`+blocking → `#[tauri::command]`+async reqwest (nested-runtime
   drop panic); (b) baris handshake SDI di stdout engine Windows (mac-parity).
5. **Round 4 (terakhir) reverse-perf** — dua gejala:
   - *GUI jank saat tekan J* → akar: prime/mirror backward seek `currentTime` presisi
     (full-GOP decode di pipeline WebView2) + 1 seek per target frame (25-200/s).
     Fix: `fastSeek` semua rate saat native + throttle 50ms (`previewThrottleOk`).
   - *SDI judder → still saat rate naik* → akar: jendela cache walk 16 frame + LRU 64
     (di -8x re-walk keyframe tiap 2 langkah → queue kosong), dan walk >120ms deadline
     → `SEEK_INCOMPLETE` loop → 3 tick tanpa progres → **stop senyap** → frame tertahan.
     Fix: window 64, cache `(128, 2304ULL<<20)` dual-budget LRU, deadline 450ms, log stop.

---

## 3. Invarian arsitektur — JANGAN dilanggar

1. **Rust transport driver adalah SATU-SATUNYA otoritas wrap/loop.**
   `crates/vf-decklink` (driver tick `transport_step_bounds`) yang re-issue play saat
   mark boundary. GUI **tidak boleh** kirim wrap/scrub sendiri dari loop `decklink_timeupdate`
   forward (lihat komentar "Engine-side wrap is owned solely by the Rust transport driver").
2. **Single-command gate `sendNativeOnce`** (`QuickCDLModal.jsx`): intent transport
   dikirim **LEWAT WS saja jika open**, HTTP fallback hanya saat WS mati. Jangan pernah
   WS + HTTP bersamaan (double-play → engine re-enter → SDI patah).
3. **Reverse ownership di Windows**: engine C++ **menggerakkan SDI sendiri** (cabang 3B,
   `playbackSpeed`<0) — GUI **TIDAK** mengirim `/api/decklink/seek` per tick rAF (jalur
   `seekTo`/HTTP hanya untuk scrub user). rAF reverse loop = **mirror preview saja**.
   Di mac (Metal viewport) rAF loop tidak jalan (`hasNativePreview` → true).
4. **`decklink_playback_ended`** fired untuk event WS *ended* DAN *paused*; cabang reverse
   mengembalikan lebih dulu (`isPlayingRef && !hasNativePreview`) supaya pause engine tidak
   membunuh clock mirror.
5. **M7 TDZ**: `hasVideo/syncRefPlayback/seekTo/handleShuttlePause` dipakai di listener
   sebelum deklarasi → **wajib** lewat bridge `deckLinkLatestRef.current.*`.
6. **`isRateChangingRef` tidak di-arm** (keputusan eksplisit; jangan "diperbaiki").
7. **Engine stop reverse sekarang LOG-only** (`[DeckLink Engine] REVERSE STOPPED ...` ke
   stdout flush). Kalau mau nambah auto-resume, ingat: GUI tidak tahu engine berhenti —
   mirror-nya jalan terus; resume harus dari backend/driver, bukan GUI.
8. **`RamFrameCache` Windows**: `put()` evict dengan DUA budget (frame + bytes) — kalau
   menambah kapasitas, sesuaikan keduanya; `total_bytes` harus dijaga sinkron (resize path).

---

## 4. Knob / lokasi tweak (cari dengan teks, bukan nomor baris)

| Ingin mengubah… | File | Anchor teks |
|---|---|---|
| Ladder speed shuttle (J/K: 1→2→4→8) | `frontend/src/components/QuickCDLModal.jsx` | `handleShuttleReverse` / ladder `-1 → -2 → -4 → -8` |
| Throttle preview mirror reverse (50ms) | idem | `previewThrottleOk` |
| FastSeek-vs-presisi mirror | idem | `video.fastSeek(targetSec)` + komentar `Mirror-only path` |
| Watchdog/wedge seek (`REVERSE_STUCK_SEEK_MS`) | idem | `armReverseSeekWatchdogRef` + `seekingSinceRef` |
| PLL forward (dwell 120ms, steer 0.12/0.06, deadband 0.02/0.04) | idem | `lastPllRateWriteRef` |
| Jendela cache walk reverse (64 frame) | `native/decklink/decklink_output_engine_win.cpp` | `(target_sec - pts) < (64 * frame_dur)` |
| Deadline walk seek (450ms) + budget langkah (4000) | idem | `seek_deadline` / `max_decode_steps` |
| Kapasitas cache (128 frame / 2.25GB) | idem | `RamFrameCache ramCache(` + `max_byte_capacity` |
| Streak stop reverse (3× no-progress) | idem | `noteIncomplete(framePts)` |
| Pace reverse (1 detik media per VSYNC per absSpd) | idem | `Precise Framerate Clock Pacing for reverse` |
| Ack WS jujur / bind retry 8765 | `src-tauri/src/decklink_ws.rs` | `fn ack` / `bind` retry loop |
| Wrap driver (marks, step bounds) | `crates/vf-decklink/src/lib.rs` | `transport_step_bounds` / `pushMarks` |

---

## 5. Cara dev / test di mesin ini (gotcha)

- **Jalankan dev dari root**: `npm run dev` (bukan `cross-env LOADERFLOW_EDITION=... tauri dev`
  manual — `dev:tauri` panik "Couldn't recognize the current folder as a Tauri project").
  `beforeDevCommand` = `cd frontend && npm run dev`. Watcher `src-tauri` auto-rebuild app.
- **Sebelum test hardware**: `native/decklink/compile_win.bat` (wajib — engine.exe tidak
  ikut rebuild oleh cargo).
- **Harness test**:
  - Keyboard (Puppeteer): `frontend/test-keyboard.{html,jsx,mjs}` — butuh vite dev di
    127.0.0.1:5173; jalankan `node frontend/test-keyboard.mjs`.
  - WS ack: `C:\Users\anjay\AppData\Local\Temp\opencode\ws-ack-test.mjs` (di luar repo).
  - Ramp reverse + sampler CPU engine: `C:\Users\anjay\AppData\Local\Temp\opencode\reverse-ramp-test.mjs`
    & `engcpu-sampler.ps1` (di luar repo — bisa dipakai ulang / di-copy ke repo kalau perlu).
    Sinyal "still senyap": proses engine hidup tapi delta CPU ~0 tiap detik.
- **PowerShell 5.1**: `[Array]::Fill` tidak ada; `Select-String` pattern bisa pecah oleh
  ANSI color cargo (`\x1b`) → false negative. Baca file `.out` shell bila perlu.
- **Log engine**: handshake `SDI Hardware Output ENABLED` di-forward backend; forward
  stdout engine ARBITRER (mis. `REVERSE STOPPED`) **belum pasti** ter-forward — kalau butuh
  diagnostic engine di log backend, cek dulu reader stdout-nya di `api/decklink_manager.py`.
- **Test video**: `D:\loader_run\A010C003_260525AL_proxy_web.mp4` (1080p proxy).
- Build terakhir: `compile_win.bat` SUCCESS; `npm run build` → vite hijau (tahap NSIS
  installer lama >5 menit — itu packaging, bukan validasi kode; `vite build` hijau sudah cukup).

---

## 6. Sisa pekerjaan / ide tweak aman berikutnya

1. **mac/Linux**: eksekusi dua note (user sendiri per mesin):
   - `docs/FIXNOTE_uaf_lut_macos_linux.md` (UAF lutMutex — OLD/NEW copy-paste)
   - `docs/FIXNOTE_reverse_perf_macos_linux.md` (mayoritas verify-only; struktur mereka
     `RamFrameCache(600)` + preroll abortable tanpa deadline/stop-streak)
2. **Push**: semua 7 commit masih lokal — `git push -u origin fix/cdl-web-proxy-playback`
   kalau user minta.
3. **`src-tauri/src/commands/jobs.rs`** masih `reqwest::blocking` di command sync → risiko
   freeze UI saat polling job (tidak panic). Konversi async = mirror cara `invoke_backend`
   (lihat `03a6daf8`).
4. **3 strays** (submodule IXWebSocket, `.kilo/`, `opencode.yml`) — putuskan dengan user.
5. **Opsi enhance reverse** (belum diminta): auto-resume setelah `REVERSE STOPPED`
   (lihat invarian #7); push-mode stripe test ulang dengan PS ≥7
   (`[Array]::Fill` absen → frame hitam semua di test lama, path terbukti 12/12).
6. **QuickCDL perf lanjutan**: `updateProgressBar`/timecode DOM write per 30ms masih
   ditulis langsung (bukan transform) — aman di-tweak kalau jank muncul lagi.

---

## 7. Bukti verifikasi sesi terakhir (reverse-perf)

- Ramp otomatis via HTTP: `play -1` → `-2` → `-4` → `-8` → `-1` → pause → stop:
  19/19 sampel `is_streaming:true`, `sdi_enabled:true`, **0× `REVERSE STOPPED`**,
  **0× `Engine process terminated`**.
- Sampler CPU engine: delta CPU **positif setiap detik** selama semua fase reverse
  (tidak pernah flat → tidak pernah mode frame-tahan/senyap); idle hanya sebelum play
  dan setelah `/stop`.
- Konfirmasi visual user: ✅ GUI tidak jank saat J; ✅ SDI tidak pernah still walau
  rate dinaikkan.

*Catatan handoff — sesi fix LoaderFlow 24 Sep 2026. Kalau menambah fitur, pertahankan
invarian §3 dan perbarui tabel commit §1.*

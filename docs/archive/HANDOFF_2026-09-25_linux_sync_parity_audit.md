# Handoff Sesi — 25 Sep 2026: Audit Sync/JKL Linux + Port Fix #1/#2

**Untuk agen berikutnya (khusus mesin Nobara):** baca §5 SEBELUM menyentuh Flatpak.
Isinya: hasil audit yang sudah kelar (jangan di-audit ulang), dua fix yang sudah masuk
tree tapi **belum dibuild ke bundle**, dan urutan langkah build → verifikasi → smoke test
di Rocky 9.

---

## 1. Status akhir sesi (mesin macOS)

- Branch: **`fix/cdl-web-proxy-playback`** — **ahead 28 commit** dari origin, belum di-push.
- Working tree bersih KECUALI strays yang **sengaja di-commit TIDAK** (sama seperti handoff
  24 Sep): `.kilo/`, pointer submodule `native/decklink/libs/IXWebSocket`,
  `.github/workflows/opencode.yml`.
- Commit sesi audit + port ini:

| Hash | Pesan | Isi |
|---|---|---|
| `b3485e33` | `fix: repo-wide audit sweep, DeckLink detection, and scopes close` | 40 file: audit C1/H1-H7/M1-M6, deteksi DeckLink 8 device (`vf-decklink`), close scopes monitor lapis-3 |
| `8dcd90c8` | `fix(decklink): Linux sync parity — live syncOffsetFrames lead + action:sync drift handler` | **Fix audit #1 + #2** di `decklink_output_engine_linux.cpp` + `docs/FIXNOTE_sync_parity_linux.md` |

- **Belum ada bundle yang mengandung `8dcd90c8`** — `dist/LoaderFlow-Studio-x86_64.flatpak`
  dan `flatpak/LoaderFlow-Studio-x86_64.flatpak` keduanya **22 Sep (STALE)**.
- Verifikasi compile di mesin ini: `clang++ -fsyntax-only` linux engine → EXIT=0,
  0 error, 5 warning pre-existing (sama persis baseline). Mac engine tidak disentuh.

---

## 2. Hasil audit — jangan di-audit ulang

Audit sync/JKL parity mac↔linux selesai. 5 temuan, status final:

| # | Temuan | Status |
|---|---|---|
| **1** | `syncOffsetFrames` di Linux dead (deklarasi `{1.0}` + store hot-reload, **nol pembaca**); mac `{3.0}` dipakai sebagai seek lead `:4306`, store applied `:4574`, blok 2b nudge `:5124` | ✅ **FIXED** (`8dcd90c8`) |
| **2** | Handler `action:sync` tidak ada di Linux; mac full drift handler `:4591-4640`. Sender asli ADA: `POST /api/decklink/sync` → UDP (`decklink_manager.py :1331`). Blok `sync_time` Linux sender-nya tidak ada (mati) | ✅ **FIXED** (`8dcd90c8`) |
| **3** | `ENGINE_PUSHES_PREVIEW = IS_MAC_PLATFORM` (`QuickCDLModal.jsx:13`) — Linux engine **sudah** push LFPV tiap vsync (8 situs `PrepareWsFrame`, `wsSenderThread :2686`) tapi GUI abaikan (pakai mirror HTML5, rAF clock re-anchor >200ms). Komentar flag stale sejak `e9264e39` | ⛔ **DITAHAN — belum di-approve user.** Jangan dinyalakan tanpa izin |
| **4** | timeupdate source beda: mac saat queue (`:5850`), Linux di hardware vsync (`:1775-1777`) | ✅ Tidak diubah — **Linux lebih akurat**, itu benefit |
| **5** | M1 (DecoderCache preload job) N/A di Linux: `getOrOpen` sinkron (`:562`), `reversePreCacheThread` di-join saat exit (`:3432`), tanpa `.detach()` | ✅ Tidak ada yang dikerjakan |

Non-gap yang sudah diverifikasi (hemat waktu): stepFrame/JKL transport sudah netral-platform;
`isRedundant` play-guard Linux benefit; grade heartbeat field `time` unused di kedua mesin;
Linux tanpa transition compositor; flatpak skip-list mempertahankan engine dari-source;
`get_engine_binary` (`decklink_manager.py:409`) → `native/decklink/decklink_output_engine`
(fresh build), bukan bin bawaan `src-tauri/bin`.

Detail lengkap fix + deviasi sadar (invarian bookkeeping, `syncPath` kosong diizinkan,
urutan hot-reload, hold/skip pengganti accumulator): **`docs/FIXNOTE_sync_parity_linux.md`**.

---

## 3. Ringkasan apa yang berubah di engine Linux (`8dcd90c8`)

1. `syncOffsetFrames{1.0}` → `{3.0}` + komentar mac; hot-reload fallback `0.0` + clamp ±30.
2. **Seek/play lead**: `isPlayAction` menghitung `leadOffsetSec = syncOffsetFrames/fps`
   hanya bila `seekT >= 0 && spd > 0 && activeDecoder`; `targetSeekPos = max(0, seekT+lead)`;
   `isRedundant` dibandingkan ke target+lead.
3. **Blok 2b nudge** di playout loop (setelah pause-wait, sebelum backpressure): delta ≥1 →
   skip ≤4 frame; delta ≤-1 → decrement bookkeeping. Hanya jalan saat `isPlaying`.
4. **`currentAppliedOffsetFrames` dijaga jujur** (= lead yang benar-benar ter-bake):
   lead-seek → `syncOffsetFrames`; pause-seek/scrub/ganti clip → `0`; soft-seek handler → `leadFrames`.
   *(Deviasi dari mac yang menyimpan tanpa syarat — alasan di FIXNOTE §1, jangan "dikembalikan" ke mac.)*
5. **Handler `action:sync`** (menggantikan blok `sync_time`): terima `action:sync` +
   `action:sync_time`; gate `isPlaying` + path kosong/cocok; `effectiveSyncT = syncT + lead`;
   drift >2f: reverse → steer `reverseFrameAccumulator` (load/store, C++17);
   >40f → deferred seek via `targetSeekTime`/`shouldSeek` + `flushHardwareQueue`
   (step 1 playout yang eksekusi → re-anchor `playTrackingActive`);
   forward ahead → micro-hold ≤0.8f sambil pegang `decoderMutex`; forward behind → skip ≤4f.
   `return;` di akhir (pesan gabungan `sync_offset_frames` sudah diproses blok hot-reload lebih dulu).

**Netral-default**: GUI `sdiSyncOffset` default `0.0` → lead 0 → playback tidak berubah
sampai user menggeser slider SYNC. Jangan menganggap "belum teruji" = "berisiko regresi
default" — regresi hanya mungkin saat slider digeser / `POST /sync` dipanggil.

---

## 4. Invarian — JANGAN dilanggar (baca juga handoff 24 Sep §3)

1. **`ENGINE_PUSHES_PREVIEW` tetap `IS_MAC_PLATFORM`** — fix #3 belum di-approve. Linux
   engine tetap push LFPV (jangan dihapus, itu bakal dipakai kalau #3 disetujui).
2. **Order lock**: `decoderMutex` → `queueMutex`/`wsMutex` (step 1 playout sudah begini).
   Jangan pernah pegang `queueMutex` lalu minta `decoderMutex`.
3. **`currentAppliedOffsetFrames` = lead yang ter-bake**, bukan "nilai slider terakhir".
   Semua sumber yang mengubah posisi WAJIB update (lihat §3 butir 4).
4. **Koreksi sync tidak boleh inline-seek** selama clock-lock aktif — wajib lewat mekanisme
   `shouldSeek`/step-1 supaya anchor hardware di-reset (`playTrackingActive=false`).
5. Single-command gate `sendNativeOnce`, Rust transport driver = satu-satunya otoritas
   wrap/loop, engine stop reverse = LOG-only — invarian handoff 24 Sep tetap berlaku.
6. **`-std=c++17`** (Makefile:46/59) — `atomic<double>` TANPA `operator+=`; pakai
   load/store eksplisit (sudah dipakai di handler sync).
7. Flatpak `finish-args` **tanpa `--share=network`** — app hanya boleh loopback
   (8000, WS 8765, UDP 9099). Jangan menambah `--share=network` demi kemudahan build.

---

## 5. Langkah agen di Nobara (URUTAN — inilah pekerjaan utamanya)

### 5.0 Pra-syarat

```bash
# Source harus berisi commit 8dcd90c8 (cek di repo):
git log --oneline -1          # harus 8dcd90c8 atau lebih baru
git status --porcelain        # bersih kecuali .kilo/ dkk.

# Tooling + runtime (sekali saja):
command -v flatpak-builder || sudo dnf install -y flatpak-builder
flatpak remotes --columns=name | grep -qx flathub || \
  flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install -y flathub org.gnome.Platform//50 org.gnome.Sdk//50 \
  org.freedesktop.Sdk.Extension.rust-stable//25.08 \
  org.freedesktop.Sdk.Extension.node20//25.08
```

### 5.1 Build bundle (dari root repo)

```bash
flatpak-builder --user --install --force-clean build-dir flatpak/com.loaderflow.studio.yml
flatpak build-bundle --arch=x86_64 ~/.local/share/flatpak/repo \
  dist/LoaderFlow-Studio-x86_64.flatpak com.loaderflow.studio master
```

- Modul `decklink-engine` build dari source (`yml :99-100`: `make -C native/decklink clean
  decklink_output_engine`) — **file `decklink_output_engine_linux.cpp` di-copy oleh
  flatpak-builder dari working tree**, jadi otomatis memuat fix `8dcd90c8`.
- Modul engine kecil; modul `loaderflow` (cargo/npm) yang lambat — `--force-clean`
  membangun ulang semuanya. Kalau iterasi cepat hanya butuh engine, boleh pakai
  `--ccache` / biarkan `build-dir` hangat (jangan `clean` manual di dalamnya).
- **Wajib build dari source tree yang sudah di-commit** (flatpak-builder pakai file
  apa adanya; file dirty = bundle tidak ter-repro).

### 5.2 Verifikasi statik bundle (sebelum copy ke Rocky)

```bash
# 1. Marker string literal handler sync (ADA di build baru, TIDAK ADA di bundle 22 Sep):
flatpak build --command=sh build-dir /bin/sh -c \
  "strings /app/share/loaderflow/native/decklink/decklink_output_engine | grep -cF '\"action\":\"sync\"'"
# Harus >= 1 (build lama hanya punya "action":"sync_time").

# 2. Engine self-test di dalam sandbox (tanpa hardware pun jalan):
flatpak build --command=/app/share/loaderflow/native/decklink/decklink_output_engine \
  build-dir --list
```

Cek juga tanggal bundle: `ls -la dist/LoaderFlow-Studio-x86_64.flatpak` harus hari ini.

### 5.3 Install + smoke test di Rocky 9 (mesin fisik DeckLink Quad 2)

```bash
scp dist/LoaderFlow-Studio-x86_64.flatpak <rocky>:/path/
ssh <rocky> 'cd /path && ./flatpak/install_rocky9.sh ./LoaderFlow-Studio-x86_64.flatpak'
# (install_rocky9.sh sudah cek runtime + libDeckLinkAPI host + engine --list)
```

Checklist smoke test — **urut, semua harus lulus**:

1. `flatpak run --command=.../decklink_output_engine com.loaderflow.studio --list`
   → 8 device (2× Quad 2) terdeteksi.
2. `--test 0 1080p25` → SDI handshake `SDI Hardware Output ENABLED` di log.
3. Jalankan app (`flatpak run com.loaderflow.studio`), start output, buka clip:
   - **Netral default**: play normal tanpa geser slider → identik dengan bundle lama
     (lead 0). Regresi di sini = bug, laporkan.
   - **Slider SYNC**: geser 0 → +5 saat play 1x → konten SDI maju ±5 frame dari GUI
     TANPA seek/lost-frame (koreksi lewat 2b, halus), playback stabil.
   - **Scrub → play**: scrub ke posisi lalu play → mulai tepat dari target;
     tidak boleh lompat dobel (lead hanya sekali).
   - **Sinkronisasi paksa**: `curl -X POST http://127.0.0.1:8000/api/decklink/sync
     -H 'Content-Type: application/json' -d '{"time": <posisi_sekarang>}'` saat play →
     tidak ada glitch (drift ≤2 frame = no-op). Kirim `time` yang jauh (~>1.6s beda) →
     1 soft-seek tunggal lalu stabil (bukan seek-loop tiap 250ms).
   - **Reverse**: J (-1 → -2 → -4), tahan → tidak ada `REVERSE STOPPED`, tidak still
     (invarian reverse-perf 24 Sep masih berlaku).
   - **Ganti clip saat play** → bookkeeping reset (led 1 frame langsung dipasang lagi
     oleh 2b bila slider >0).
4. Kumpulkan log: `flatpak run` stdout + `journalctl --user -f` bila perlu; kalau ada
   anomali, catat timestamp + langkah + bandingkan dengan bundle 22 Sep (build lama
   bisa dipasang ulang untuk A/B).

### 5.4 Kalau ada kegagalan build

- `appstream-compose` sudah di-skip di Rocky (`1d2fc5b9`) — error appstream = bukan blocker.
- Engine module gagal compile → baca log `decklink-engine` saja (kecil), jangan tenggelam
  di log cargo/npm; kesalahan C++ pasti muncul dari `decklink_output_engine_linux.cpp`.
- Setelah perbaikan engine: **commit dulu** baru build ulang (lihat 5.1 catatan dirty tree).

---

## 6. Sisa pekerjaan / keputusan yang menunggu user

1. **Fix #3 (`ENGINE_PUSHES_PREVIEW` di Linux)** — menunggu approve. Kalau disetujui:
   ubah flag di `QuickCDLModal.jsx:13` ke platform-agnostic + handle LFPV binary di
   listener (sekarang `useDeckLinkCanvasStream` membuangnya) + pertahankan mirror HTML5
   sebagai fallback saat WS frame tidak ada. Ref audit: flag diperkenalkan `1f5401bd`,
   komentar basi sejak `e9264e39`.
2. **Push 28 commit** — belum di-push; hanya kalau user minta.
3. **Bundle 22 Sep di `dist/` dan `flatpak/`** — file lama jangan tertukar dengan hasil
   build baru; pertimbangkan hapus/overwrite keduanya.
4. **Strays** (`.kilo/`, submodule IXWebSocket, `opencode.yml`) — putuskan dengan user.
5. Belum ada sender frontend untuk `POST /api/decklink/sync` (route map ada,
   `tauriBridge.js:101`, pemanggil nol) — handler siap kalau PLL heartbeat mau
   diaktifkan ulang (fetch-nya pernah ada, di-revert `32391a9e`).
6. `docs/LINUX_STATUS_NOTES.md` masih framing "Hold Sementara, fokus Mac/Win" —
   usul perbarui setelah smoke test Nobara/Rocky kelar.

---

*Catatan handoff — sesi audit sync/JKL LoaderFlow 25 Sep 2026. Kalau menambah fitur,
pertahankan invarian §4 dan perbarui tabel commit §1.*

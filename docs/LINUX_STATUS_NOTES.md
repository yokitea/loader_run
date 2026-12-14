# LINUX — STATUS & CATATAN PROSES (Hold Sementara, fokus Mac/Win)

> Update terakhir: 22 Sep 2026 — **Pause total kerja Linux** (`fix/cdl-web-proxy-playback`).
> Nama "Studio/Pro" di dokumen ini historis; produk sekarang **LoaderFlow (CORE)** dan **LoaderFlow Pro**.
> Prioritas sekarang: poles mac/win untuk selling. Catatan ini = sumber kebenaran tunggal saat
> melanjutkan Linux, + peta penyelarasan dengan versi Mac/Win.
>
> Pendamping: `docs/FIXPLAN_cdl_proxy_playback.md` (akar masalah render-loop CDL + fix awal).

---

## 1. Ringkasan Eksekutif

Masalah user: buka clip RAW di GUI Linux → proxy ProRes tidak bisa di-decode Chromium/WebKitGTK →
harus transcode ke web-cache H.264 setiap kali → terasa "render di open". Keputusan user: **A + C sekaligus**:

- **(A)** Default kualitas proxy di Linux → `h264_proxy` (H.264 MP4 720p) → proxy baru langsung playable, nol render.
- **(C)** Pre-warm web-cache H.264 di dalam `transcode_single` → proxy ProRes yang tetap dibuat juga langsung
  playable di open berikutnya (cache dibangun sekali per file, saat transcode).

Keduanya **implemented, committed, pushed, dan terverifikasi di app terinstall (harness sandbox)**,
kecuali verifikasi GUI final + 1 temuan terbaru ("generating preview proxy looping") yang **belum final** (§3).

**Penting untuk mac/win**: perubahan ini **tidak mengubah perilaku macOS** (default tetap ProRes), dan
**justru memperbaiki Windows** (default jadi H.264; Chromium/WebKit Windows juga tidak bisa decode ProRes).
Detail di §5.

---

## 2. Sudah Selesai (Committed + Pushed + Terverifikasi)

Branch: `fix/cdl-web-proxy-playback` (base `feature/tauri-migration`)
HEAD == origin == **`0bdc01b1`** — semua sudah di `origin`.

| Commit | Isi |
|---|---|
| `ec160814` | build(flatpak): skip untracked `*_linux` engine build artifacts |
| `1d2fc5b9` | build(flatpak): skip appstream-compose di Rocky 9 |
| `198f99a9` | feat(engines): native Linux raw decode RED/ARRI/BRAW (SDK engine ELF) |
| `8e520ab3` | fix(red): stop GUI proxy-render loop (Mach-O red_transcoder) |
| **`40f1d89d`** | **feat(proxy): Linux default H.264 proxy + web-cache pre-warm di transcode** (A+C) |
| **`0bdc01b1`** | **fix(proxy): orphan-proxy migration jangan clobber transcode segar** |

### 2.1 Perubahan file (40f1d89d + 0bdc01b1)

| File | Perubahan |
|---|---|
| `cli/transcoder.py` | (a) **branch encoder H.264 baru** di `transcode_video()`: `quality.startswith("h264")` → `libx264 veryfast crf20 yuv420p profile high, aac 128k, +faststart, -f mp4`. Sebelumnya `h264_proxy` jatuh diam-diam ke branch ProRes = ProRes dalam file `.mp4` (rusak). (b) resolve default `"proxy"` di awal fungsi: `h264_proxy` kalau bukan darwin, `prores_proxy` kalau darwin. |
| `api/main.py` | (a) `effective_proxy_quality(quality)`: normalize `"proxy"/None/"default"/"none"` → `h264_proxy` (non-darwin) / `prores_proxy` (darwin). Dipakai di `run_transcode_single` + branch ffmpeg di `run_transcode`. (b) `_prewarm_web_cache(proxy_path)`: kalau proxy **bukan** browser-compatible (`is_video_browser_compatible` False), panggil `get_cached_web_compatible_video` (bangun cache H.264) — dipanggil setelah thumbnail di `transcode_single` dan per-clip di batch ffmpeg. (c) **out_ext mengikuti kodek**: batch ffmpeg pakai `{out_ext}` (`proxy_clip_name` + 4 lokasi proxy/symlink path); branch **DaVinci engine sengaja tetap `.mov`** (ProRes-only). (d) guard migrasi: `shutil.move(old_proxy, proxy_path)` hanya jalan kalau `not os.path.exists(proxy_path)` (dan sama untuk still) — mencegah file H.264 segar di-clobber ProRes lama saat re-generate (.mov→.mp4 beda path). |
| `frontend/src/App.jsx` | `transcodeQuality` default platform-aware: `navigator.platform` MAC → `'prores_proxy'`, selainnya → `'h264_proxy'`. |
| `frontend/src/components/QuickCDLModal.jsx` | Teks progres "Decoding RAW bitstream to Apple ProRes Proxy..." → "...to playback proxy..." (netral, karena output bisa H.264). |

### 2.2 Verifikasi (app TERINSTALL, harness sandbox `~/.loaderflow/h264_verify.py`)

Semua jalan di dalam flatpak runtime (venv `/app/share/loaderflow`), pakai ffmpeg user
`~/.loaderflow/engines/ffmpeg/` + ffprobe (via `get_ffprobe_path()`):

| Check | Hasil |
|---|---|
| `effective_proxy_quality("proxy")` di Linux | `h264_proxy` ✓ |
| `effective_proxy_quality(None)` | `h264_proxy` ✓ |
| `effective_proxy_quality("prores_proxy")` (eksplisit) | `prores_proxy` (dihormati) ✓ |
| Transcode default (testsrc) → `.mp4` | codec **h264**, `is_video_browser_compatible=True` ✓ |
| Transcode `prores_proxy` eksplisit → `.mov` | codec **prores**, compatible=False (expected) ✓ |
| Pre-warm ProRes | `_prewarm_web_cache` → cache `.mp4` dibuat di `web_proxy_cache/` ✓ |
| **E2E RED R3D** (SDK decode → default) | **h264 1280×720 `.mp4`**, compatible=True ✓ |
| Guard migrasi + semua fungsi | ada di `/app/share/loaderflow/api/main.py` terinstall ✓ |
| Argumen ffmpeg branch H.264 (runtime ffmpeg) | `codec_name=h264, profile=High, pix_fmt=yuv420p` ✓ |

Catatan tambahan:
- Bonus: auto-fallback CDL modal (`quality: 'h264_proxy'`) yang dulu diam-diam jadi ProRes-in-.mp4 → sekarang beneran H.264.
- transcode_video: SDK native = **decoder RAW** (red_transcoder / braw decode / art-cmd), **ffmpeg = encoder selalu** → H.264 aman untuk sumber RAW segala merek.
- `transcode_arri` selalu bikin intermediate ProRes MXF (kecuali quality=="high") → aman untuk h264.

### 2.3 Build Linux (recipe yang terbukti)

- Mesin: Rocky 9.8, system flatpak-builder 1.2.3 (fallback org.flatpak.Builder 1.4.9), module cache `/home/bond/.flatpak-builder/cache`.
- Working dir build wajib di **xfs** (`/home/bond/loaderflow_flatpak_build`) — repo di exFAT (symlink tak didukung).
- Langkah:
  1. `cd /home/bond && flatpak-builder --user --force-clean /home/bond/loaderflow_flatpak_build <repo>/flatpak/com.loaderflow.studio.yml`
  2. `flatpak-builder --user --export-only --repo=/home/bond/.local/share/flatpak/repo /home/bond/loaderflow_flatpak_build <repo>/flatpak/com.loaderflow.studio.yml` — **harus sertakan argumen manifest** (kalau tidak → "MANIFEST must be specified").
  3. `flatpak build-bundle --arch=x86_64 … dist/LoaderFlow-Studio-x86_64.flatpak com.loaderflow.studio master`
  4. `flatpak install --user -y dist/LoaderFlow-Studio-x86_64.flatpak`
- **Hanya scope user** — runtime `org.gnome.Platform//50` + `org.gnome.Sdk//50` + app = user saja, **system kosong**. Error "requires the runtime org.gnome.Platform/x86_64/50 which was not found" muncul kalau dijalankan tanpa `--user` / via sudo. Launch: `flatpak run com.loaderflow.studio` (atau menu KDE).
- Build dir `/home/bond/loaderflow_flatpak_build` berisi app FINISHED (isi = `40f1d89d` + patch manual `api/main.py` = `0bdc01b1`; sudah terverifikasi isinya sama dengan HEAD). Bundle terakhir: `dist/LoaderFlow-Studio-x86_64.flatpak` (86,138,272 B) **sudah terinstall**.
- Catatan: `type: dir` sources disalin SAAT ekstraksi module (snapshot) — edit source tree di tengah build TIDAK masuk ke build yang berjalan.

---

## 3. Sedang / Belum Final (Open)

### 3.1 ⚠️ Temuan terbaru: "generating preview proxy **looping**" (BRAW + RED)

Gejala user (22 Sep, sesi 18:41–18:43): buka footage BRAW dan RED → langsung "generating preview
proxy" berulang/loop. **Belum ter-identifikasi akar & belum final.** Status investigasi:

Evidence yang sudah dikumpulkan:
- `web_proxy_cache/` (under `~/.var/app/com.loaderflow.studio/cache/loaderflow/`) = **38 file**;
  ada **4 entri baru jam 18:41–18:43** (0f3a89ea…160KB, 6e2539ff…284KB, 8ce82d2e…3.3MB, 7a98051a…20MB)
  → key **baru**, tidak ada churn key sama → belum terbukti "loop sejati" (re-transcode file sama).
  Waktu itu = sesi tes user setelah install build baru.
- Log GUI `/tmp/loaderflow_gui.log` **stale** (mtime 18:05) → sesi tes 18:41–43 **tidak terekam**
  (log dibikin ulang/redirect beda?) → tidak ada jejak `[WebVideoCache]`/`transcode_single` dari sesi itu.
- Pre-warm + web_video pakai fungsi cache YANG SAMA (`get_cached_web_compatible_video`, key
  `webcompat_fast_v1|{path}_{mtime}`) → key cocok antar keduanya (dibuktikan harness).

Hipotesis yang belum ditutup:
1. Cache web dibangun **per-clip saat open** (satu kali per file, exFAT mtime granularity 2s / atime
   churn) → user persepsinya "loop" padahal cuma bangun cache tiap clip baru. (paling mungkin kalau
   proxy lama belum pernah di-cache — tapi 24 entri lama sudah ada sejak sesi 17:31–17:48)
2. **Loop sejati di frontend**: kandidat video / toast / `handleAutoProxyFallback` re-trigger saat
   cache sedang ditulis (race) → kamera geser kandidat → re-request → bangun lagi. Perlu baca ulang
   `QuickCDLModal.jsx` (`mainVideoCandidates` ~4252, `handleAutoProxyFallback` ~5092, toast).
3. **BRAW jalur default (h264) baru, belum diuji** di harness (cuma RED + testsrc) → mungkin
   `transcode_video` BRAW+h264 gantung/gagal → progres "Generating..." tak selesai → terlihat loop.
   **Uji BRAW wajib**.
4. Perubahan default kualitas memicu **auto-fallback kini berhasil** (h264 beneran) → modal meng-generate
   proxy baru otomatis → beberapa clip berurutan → terlihat "generating… looping" — perlu dilihat
   log/state `proxyGenFailed`.

### 3.2 Verifikasi GUI (checklist langkah terakhir) — BELUM TUNTAS

1. Launch `flatpak run com.loaderflow.studio` normal.
2. Buka clip RAW → CDL modal → **playback instan tanpa toast "⏳ Preparing H.264 web proxy"** di open.
3. ⚡ Generate Proxy pada clip ber-proxy ProRes `.mov` → hasil `_Proxy.mp4` H.264, `.mov` lama UTUH.
4. Panel Transcode: default tampil H.264.

### 3.3 Prioritas lanjut (urutan wajar)

1. Uji BRAW (dan ARRI) via harness: `transcode_video(…, quality="proxy")` → pastikan h264 `.mp4` selesai.
2. Baca ulang `QuickCDLModal.jsx` (candidates + fallback + toast) & `api/main.py` web_video/cache untuk
   menutup hipotesis loop.
3. Minta user sesi tes ULANG dengan log segar (redirect ke `/tmp/loaderflow_gui.log`), bandingkan mtime
   cache vs entri baru → tentukan loop sejati / bukan.
4. GUI checklist §3.2.

---

## 4. Akan Difinalisasi di Linux (Roadmap)

- [ ] Tutup investigasi "generating preview proxy looping" (§3.1) — ini PR blocking sebelum GUI dianggap hijau.
- [ ] Selesaikan checklist verifikasi GUI (§3.2).
- [ ] (Opsional) branch encoder `h265_hq` — saat ini masih jatuh ke ProRes (sama seperti h264 dulu); kalau
      mau ditawarkan, tambah branch `libx265` + `-f mp4`.
- [ ] (Opsional) Putuskan apakah default Windows mau diubah juga (lihat §5 — saat ini default Windows
      **sudah** h264 karena `effective_proxy_quality` non-darwin).
- [ ] (Opsional) Pertimbangkan sinkronisasi `cli/transcoder.py` branch h264 untuk dipakai macOS kalau
      user eksplisit milih H.264 di mac (sekarang: h264 branch tersedia lintas platform, mac default
      tetap ProRes).

---

## 5. Persiapan Penyelarasan Mac/Win

### 5.1 Perilaku per platform (SETELAH perubahan ini)

| Platform | Default `"proxy"` | Hasil | Efek |
|---|---|---|---|
| macOS | `prores_proxy` | ProRes `.mov` | **Tidak berubah dari sebelumnya** (AVFoundation decode native) |
| Windows | `h264_proxy` | H.264 `.mp4` | **Membaik**: sebelumnya default → ProRes → Chromium/WebKit Win tidak bisa decode → render di open; sekarang langsung playable |
| Linux | `h264_proxy` | H.264 `.mp4` | Tujuan utama A+C |

- Eksplisit `prores_proxy`/`dnxhr_*` tetap dihormati di semua OS → **pre-warm web-cache (C) menutup
  jalur ProRes** di semua platform: proxy ProRes yang sengaja dibikin tetap instan saat open.
- `effective_proxy_quality` + frontend default = satu sumber kebenaran:
  - Backend: `api/main.py` — dipakai `transcode_single` + batch ffmpeg.
  - Frontend: `App.jsx` default `transcodeQuality` (navigator.platform MAC → prores).
  - CLI langsung (`transcode_video(quality="proxy")`) → resolve sendiri di `cli/transcoder.py`.

### 5.2 Hal yang perlu diselaraskan saat poles mac/win

1. **Branch h264 (libx264) sekarang cross-platform** — kalau mac/win mau menawarkan H.264 transcode,
   tinggal pakai `h264_proxy` (sudah jalan). Untuk mac ada opsi tambahan: `videotoolbox` preset kalau
   mau hardware (belum diimplementasikan).
2. **`out_ext` vs branch DaVinci**: DaVinci engine branch di `run_transcode` sengaja tetap `.mov`
   (ProRes-only). Kalau nanti DaVinci dipakai di Windows, ingat ia tidak memproduksi H.264.
3. **Pre-warm (C)**: fungsi `_prewarm_web_cache` & cache path pakai `~/.var/app/...` di Linux;
   di mac/win cache path di-resolve `api/main.py` (XDG/home) — pastikan saat sinkronisasi kode tidak
   hardcode path Linux.
4. **Engine/SDK deployment model (semua OS)**: binari engine (red_transcoder / braw_transcoder /
   art-cmd + SDK .so/.dylib) di-deploy ke `~/.loaderflow/engines/` saat runtime, BUKAN di bundle.
   - Linux: engine ELF di `cli/transcoders/{red,braw}_linux` + SDK (RED R3DSDKv9_2_1, ARRI, BlackmagicRAW, BRAW, libixwebsocket).
   - mac: R3DSDK dylib (`REDR3D.dylib` dkk — di-skip di manifest Linux), ARRI SDK, BRAW.
   - windows: `.exe` prebuilt di-skip di manifest Linux; perlu dicek path & env-nya utuh.
   - DeckLink: Linux via `/run/host` shim + `decklink_output_engine` (dibangun dari source `.cpp`,
     bukan binary tracked) + `libixwebsocket_linux.a`.
5. **Hal yang mau di-poles user di mac/win** → kalau melibatkan `api/main.py`/`cli/transcoder.py`/
   frontend proxy flow, **colek file yang sama** dengan yang diubah di branch ini — kemungkinan besar
   butuh merge/pick saat balik ke Linux. Rekomendasi: catat hash/commit mac-win-nya biar bisa
   di-cherry-pick seamless.

### 5.3 Jebakan yang sudah diketahui (jangan diulang)

- `h264_proxy` dulu TIDAK punya branch encoder → jatuh ke ProRes-in-`.mp4` (broken). Kalau mac/win
  menambah kualitas baru, pastikan ada branch encodernya atau jatuh ke ProRes dengan ekstensi `.mov`.
- Web-cache dulu ditulis ke `/tmp` sandbox (ephemeral) → re-transcode tiap launch (FIXPLAN §1). Sudah
  dipindah ke persistent cache dir.
- exFAT (transit disk) punya mtime granularity 2s + rawan churn → kalau loop cache muncul lagi di
  mac/win, cek dulu mtime/key cache, bukan asumsi loop di frontend.

---

## 6. Lingkungan & Kebiasaan Kerja (Constraints yang Harus Diingat)

- **Sudo tetap di terminal user** — gw (agent) tidak sudo; perintah root diserahkan ke user.
- Repo di **exFAT** (`/run/media/bond/krupuk/loader_run`) → flatpak build/karya yang butuh symlink
  wajib di `/home/bond` (xfs).
- **WIP user yang TIDAK boleh disentuh/di-commit** (masih uncommitted di worktree):
  - `D native/decklink/decklink_output_engine` (dihapus — engine sekarang dibangun dari source)
  - `m native/decklink/libs/IXWebSocket` (dirty)
  - `?? test_dji_cdl/`
  - `?? cli/transcoders/{red,braw}_transcoder_linux` (engine ELF)
  - `?? Blackmagic RAW/BlackmagicRAW/`
  - `?? .flatpak-builder/` (state dir, jangan di-commit)
- SDK untracked di lokasi user: `RED/R3DSDK/R3DSDKv9_2_1`, `ARRI/`, `Blackmagic RAW/`, `BRAW/`.
- Test clips (48 fps RAW, di transit/exFAT):
  - RED: `/run/media/bond/transit/TEst/PL_Percobaan_Linux/ingested_raw/PL_RED/PL_Scene_3/C003_C007_0211U9_001.R3D`
  - ARRI: `…/PL_ARRI/PL_Scene_5/DW0001C029_251020_140241_a1I7H.mxf`
  - BRAW: `…/PL_BRAW/PL_Scene_4/A001_01122118_C111.braw`
  - Proxy terverifikasi ada di `proxies/PL_*/PL_Scene_*/<name>_Proxy.mov`
- Verifikasi SDK lama yang masih relevan: `/tmp/loaderflow_gui.log` (30KB, 17:30–17:37: **SDI re-test
  PASSED** — DeckLink device 0, engine UDP IPC 9099, start/stop clean 1080p25/50/24; tidak ada
  `[WebVideoCache]` gagal / `transcode_single` tak terduga).

---

## 7. Cheatsheet Perintah

```bash
# Launch Linux (user scope — runtime hanya di user!)
flatpak run com.loaderflow.studio

# Harness verifikasi backend (di dalam sandbox, app terinstall)
flatpak run --command=/app/share/loaderflow/venv/bin/python3 com.loaderflow.studio \
    /home/bond/.loaderflow/h264_verify.py

# Build Linux (wajib dari /home/bond, xfs)
cd /home/bond && flatpak-builder --user --force-clean /home/bond/loaderflow_flatpak_build \
    /run/media/bond/krupuk/loader_run/flatpak/com.loaderflow.studio.yml
flatpak-builder --user --export-only --repo=/home/bond/.local/share/flatpak/repo \
    /home/bond/loaderflow_flatpak_build \
    /run/media/bond/krupuk/loader_run/flatpak/com.loaderflow.studio.yml   # PASTIKAN ada manifest!
flatpak build-bundle --arch=x86_64 /home/bond/.local/share/flatpak/repo \
    dist/LoaderFlow-Studio-x86_64.flatpak com.loaderflow.studio master
flatpak install --user -y dist/LoaderFlow-Studio-x86_64.flatpak

# Kalau perlu scope system (biasanya TIDAK; cukup user):
sudo flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
sudo flatpak install -y flathub org.gnome.Platform//50
```

---

## 8. Status Git Terakhir

```
40f1d89d feat(proxy): Linux default H.264 proxy + web-cache pre-warm at transcode time
0bdc01b1 fix(proxy): never let orphan-proxy migration clobber a fresh transcode
HEAD == origin/fix/cdl-web-proxy-playback == 0bdc01b1
```

Seluruh perubahan Linux = 4 file (`api/main.py`, `cli/transcoder.py`, `frontend/src/App.jsx`,
`frontend/src/components/QuickCDLModal.jsx`), 92 insertions / 13 deletions sejak `ec160814`.
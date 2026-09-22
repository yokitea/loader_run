# FIXPLAN — CDL Playback: ProRes Proxy Dimainkan sebagai Raw (1–2 fps)

Branch PR: `fix/cdl-web-proxy-playback`  →  base: `feature/tauri-migration`

## Ringkasan masalah

Saat membuka UI Color/Live Grade (QuickCDLModal), video di viewport utama **tetap mengambil file
RAW** (master `/ingested_raw`) alih-alih proxy project (`/proxies`), berakibat:

- Master 4K di-decode software → **1–2 fps**.
- Clip yang proxy-nya ProRes (semua DJI/Sony) atau RAW tak ter-decode (BRAW/R3D/ARRI) tidak bisa
  diputar lewat WebKitGTK.

## Akar masalah (hasil diagnosis end-to-end)

1. **`/api/file/web_video` transcode cache ke `/tmp` sandbox** (`tempfile.gettempdir()`) yang
   ephemeral per-launch → *re-transcode semua proxy tiap app start*.
2. Endpoint menjawab **setelah transcode penuh**, dan profil lama (`ultrafast` 1080p) lambat →
   stall-hitam → GStreamer `error` → kandidat geser ke RAW.
3. Perbaikan awal memakai output **MP4 fragmented (`empty_moov`)** untuk start instan: terbukti
   GStreamer murni bisa memutarnya, tapi **loader media WebKit (WebKitGTK) tidak mau** →
   `<video>` error → cycle kandidat → kandidat `Web Master (H.264)` = raw `.MP4` yang H.264
   → disidang **langsung (rangeable)** → pemain "berhasil" tapi main RAW 1–2 fps.
   - Bukti: DJI_0521 ter-transcode penuh ke cache (89.76 s), tetapi user tetap melihat 1–2 fps.
4. Kandidat raw dibangun dengan `is_video_browser_compatible==True` karena `.MP4`/H.264, sehingga
   selalu menang saat kandidat web-proxy gagal.

## Perbaikan yang diterapkan

### Backend — `api/main.py` (area `/api/file/web_video`)

- **Cache persisten**: `$XDG_CACHE_HOME/loaderflow/web_proxy_cache` =
  `~/.var/app/com.loaderflow.studio/cache/loaderflow/web_proxy_cache` di sandbox Flatpak.
  Tidak lagi `/tmp` → tidak transcode ulang per launch.
- **Profil transcode cepat**: turunkan ke `scale=min(1280,iw)` (720p/lebih kecil),
  `libx264 veryfast crf 25`, `-g 24 -bf 0 -tune fastdecode` → transcode ±detik, ukuran cache
  ±10× lebih kecil dari ProRes.
- **Output non-fragmented + `-movflags +faststart`** (moov di depan) — kontainer yang 100%
  didukung loader media WebKit.
- **Tidak ada lagi streaming fragmented** (`stream_web_compatible_video` dihapus) — hindari
  awal-putar yang ditolak WebKit.
- `web_video` sekarang: browser-compatible → `FileResponse` langsung; selain itu transcode-once →
  `FileResponse(cache)` dengan `Accept-Ranges: bytes`.
- **Key cache** diganti prefix `webcompat_fast_v1|` dan cache lama (fragmented) di-purge agar
  output lama tidak pernah tersaji ulang.
- Gagal total → `HTTPException 415` (bukan fallback senyap ke raw).

### Frontend — `frontend/src/components/QuickCDLModal.jsx`

- Toast status **"Preparing H.264 web proxy…"** selama kandidat web disiapkan, dibersihkan saat
  `loadeddata`.
- `onError` pada `<video>` utama: jika **semua kandidat habis** (proxy hilang/rusak + raw
  tak-ter-decode) → panggil `handleAutoProxyFallback()` yang **membuat proxy H.264 720p ke folder
  project** `proxies/<Card>/<Scene>/…mp4` (hirarki LFS, patuh `transcode_single`) lalu memuat ulang.
- `generatingProxyRef` di-reset ketika klip berganti (mencegah state basi).

Prioritas sumber (sesuai arahan pengguna): **proxy project → raw jika ffmpeg bisa → generate
proxy ke folder project**.

## Hasil verifikasi

- `py_compile api/main.py` OK; tanpa referensi `stream_web_compatible_video` tersisa.
- Build Flatpak + install: commit app `2b55fc60` (sandbox berjalan, backend uvicorn baru).
- End-to-end di sandbox (`flatpak enter`):
  - DJI_0521 (ProRes 117→233 MB) → cache 49 MB, **non-fragmented**, moov @ offset 36, h264 1280×720,
    durasi 89.76 s.
  - `curl -r` → `206 Partial Content`, `content-range` valid.
  - `gst-launch` (stack media yang sama dengan WebKit: qtdemux → h264parse → avdec_h264)
    memutar penuh: **1907 frame, 0 drop, EOS**.
  - Catatan: tes `gst` via HTTP gagal hanya karena portal-proxy D-Bus di sandbox — artefak
    harness, bukan respons server; loader media WebKit memakai stack HTTP sendiri.
- Cache persisten terisi otomatis saat app dibuka (restore session) → bukaan berikutnya instan.

## Status

- [x] Diagnosa akar masalah
- [x] Implementasi backend + frontend
- [x] Build/install Flatpak + verifikasi teknis ke-cache
- [x] Review lanjutan: 3 cacat ditemukan & diperbaiki (lihat bagian di bawah)
- [ ] **Tes tangan user di modal CDL** (DJI_0521 harus 25 fps dari proxy, bukan 1–2 fps)
- [x] Regenerate bundle `.flatpak` untuk distribusi (`flatpak/LoaderFlow-Studio-x86_64.flatpak`, +83 MB, smoke checks Flatpak lulus: python 3.13.15 runtime GNOME, ffmpeg/ffprobe resolve ke bundel, transcode proxy → H.264 720p@25 faststart jalan di dalam sandbox, Range 206 OK)
- [ ] (Opsional) Commit + merge PR setelah konfirmasi user

## Rencana tindak lanjut

1. User mengetes ulang DJI_0521 (sudah ter-cache → langsung muter), lalu klip ARRI/BRAW/RED.
2. Bila mulus: merge PR (`gh pr merge --squash`), regenerate bundle `LoaderFlow-Studio-x86_64.flatpak`.
3. Item terpisah (tidak termasuk PR ini): tes Rocky 9 asli; vendoring crates+npm tanpa
   `--share=network` untuk standar Flathub.

## Revisi 2 — 3 cacat ditemukan saat review lanjutan (sudah diperbaiki)

Review ulang menemukan tiga cacat yang membuat jalur "proxy → raw → generate proxy"
**belum benar-benar tertutup**, meski fix backend faststart-nya sudah valid.

### Cacat 1 (tinggi) — polling status ke endpoint yang tidak ada

`QuickCDLModal.jsx` memanggil `/api/progress/${jobId}` di **dua** tempat:

- `handleQuickTranscode()` (Quick 1-Click Proxy Generator, sudah ada sebelum PR ini), dan
- `handleAutoProxyFallback()` (baru, bagian dari PR ini).

`/api/progress/{job_id}` **tidak ada** di backend. Enumerasi seluruh route (`api/main.py` + 3
router: `config_manager`, `decklink_manager`, `observer_manager` = 90 route) hanya menemukan:

- `GET /api/status/{job_id}` → `api/main.py:2373` (konvensi yang dipakai `App.jsx` di 8 tempat
  dan sudah di-port native di `tauriBridge.js:179`),
- `WS /ws/progress` → `api/main.py:2151`.

`vite.config.js` tidak punya proxy/rewrite, jadi endpoint itu 404 di semua mode. Akibatnya
status job tidak pernah terdeteksi selesai: di dev progress nyangkut di `pct 5` selamanya
(404 JSON FastAPI → `prog.status` undefined → cabang `else`), di produksi `res.json()` gagal
karena body 404 `StaticFiles` bukan JSON. Pola serupa juga memakai `/api/project/metadata`
yang tidak ada; endpoint metadata yang benar adalah `GET /api/metadata?dest_dir=`
(`api/main.py:2738`).

**Perbaikan:** kedua call-site memakai `/api/status/${jobId}` dan status backend yang
sebenarnya (`run_transcode_single` menulis `{"status": "success" | "error"}` —
`api/main.py:3745-3747`), jadi `'success'` ikut diterima di samping `'completed'` /
`progress >= 100`. Endpoint metadata diganti ke `/api/metadata` dengan guard `res.ok`. Error
pada poll tidak lagi ditelan (`handleQuickTranscode` sekarang menampilkan toast, bukan
diam-diam `stopProxyPoll()`).

### Cacat 2 (sedang) — jaring terakhir bisa dilewati RAW 4K

`handleAutoProxyFallback()` hanya dipanggil saat **kandidat terakhir** `<video>` gagal. Namun
kandidat `Web Master (H.264)` disajikan `/api/file/web_video` **langsung tanpa transcode**
ketika master-nya H.264 `.mp4` (`is_video_browser_compatible()` → True di `api/main.py:6678`).
File itu tetap *load* (hanya 1–2 fps) sehingga `onError` tidak pernah menyala dan fallback
tidak pernah jalan — persis gejala asli, hanya tertutup oleh suksesnya kandidat web-proxy.

**Perbaikan:** guard `isHighResMaster()` (helper baru di `QuickCDLModal.jsx`) memakai
`clip.resolution` (format `"WxH"`, mis. `"3840x2160"`) + fallback tekstual (`4K`/`UHD`).
Di non-macOS, master > 1080p tidak dimasukkan ke daftar kandidat sehingga rantai `onError`
mencapai generator proxy; master RAW dikembalikan hanya bila generasi proxy memang gagal
(`proxyGenFailed`). macOS tidak diubah karena AVFoundation men-decode 4K/ProRes via hardware.
Kriterion tinggi-frame dipilih agar DCI 2K (`2048x1080`) dan 1080p tetap diputar langsung.

### Cacat 3 (sedang) — path proxy hasil generate ditebak

`handleAutoProxyFallback()` menebak output: `masterSrc.replace('ingested_raw','proxies')` +
`.mp4`. Padahal `run_transcode_single` menulis ke `proxy_path` yang **sudah terdaftar** di
metadata (klip project) dan mempertahankan ekstensinya (`.mov` untuk sebagian besar proxy
kamera) — lihat `api/main.py:3593-3594` dan `3619-3625`; tebakan `.mp4` sering menunjuk file
yang tidak ada. `generatingProxyRef` juga tidak pernah di-reset setelah sukses, sehingga tidak
ada percobaan ulang sampai klip diganti.

**Perbaikan:** setelah job sukses, path dibaca kembali dari `/api/metadata?dest_dir=`
(`proxy_path` klip, dicocokkan via `name`/`id`/`ingested_path`); tebakan lama hanya dipakai
sebagai fallback bila metadata tidak terbaca. `generatingProxyRef` di-reset setelah sukses.

### Verifikasi revisi 2

- `python -m py_compile api/main.py` → OK (backend tidak berubah di revisi ini).
- Lint file yang diubah (`npx oxlint@1.71.0` dengan `.oxlintrc.json` repo, termasuk
  `react/rules-of-hooks`): **0 error**, 156 warning (semuanya pre-existing style, mis.
  `no-useless-escape`); perbandingan sebelum/sesudah pada ruleset yang sama: 121 → 120 warning,
  jadi tidak ada warning baru.
- Unit test frontend `node --test src/services/tauriBridge.test.js`: **8/8 PASS** (butuh
  `frontend/node_modules` terpasang; tanpa itu `import('@tauri-apps/api/core')` gagal dan
  `tauriInvoke` mengembalikan `null`, sehingga test gagal karena lingkungan, bukan karena kode).
- Helper `isHighResMaster()` diuji langsung dari source file: **16/16 case** (1080p / DCI 2K /
  UHD 4K / DCI 4K / 6K / vertikal / metadata teks / metadata kosong).
- Belum dijalankan: `vite build` (butuh `npm install` di `frontend/`, belum terpasang di mesin
  kerja ini).

## L2 — Linux: `red_transcoder` Mach-O membuat GUI "maksa render proxy terus" (retry loop)

**Gejala (Rocky 9.8, Flatpak, 2026-09-22):** SDI output jalan, tapi log backend berisi
`Failed to start RED transcoder for ...R3D: [Errno 8] Exec format error:
'/home/bond/.loaderflow/engines/red/red_transcoder'` **berulang tiap ~2 detik** selama user
memutar/memindah klip RED di GUI — pengguna melihatnya sebagai "GUI maksa render proxy terus".

**Akar masalah:**
1. **`red_transcoder` = binary macOS (Mach-O x86_64)** — baik di `~/.loaderflow/engines/red/`
   (hasil copy SDK RED macOS), di repo (`cli/transcoders/red/red_transcoder` yang ter-track di
   git, 93312 B, `file` → Mach-O), maupun di bundle Flatpak. Di Linux binary ini **tidak akan
   pernah bisa jalan** (`Exec format error`), dan binary Linux-nya tidak pernah dibangun
   (membutuhkan RED R3D **Linux** SDK; yang tersedia di mesin ini hanya SDK macOS).
2. **Frontend versi lama** (bundle 1.2.0 yang ter-install belum memuat fix kandidat di PR ini):
   saat kandidat `<video>` terakhir gagal → `handleAutoProxyFallback()` → POST
   `/api/transcode_single` dengan `src_file` = master `.R3D` → backend masuk cabang R3D
   `transcode_video` → `get_r3d_info` spawn Mach-O → gagal instan → job `error` →
   `generatingProxyRef` di-reset → `<video>` gagal lagi → fallback lagi → **loop ~2 detik**.
3. Proxy `.mov` yang ada (H.264 1920×1080 yuv420p — bukan ProRes) sebenarnya **bisa diputar
   langsung**: `GET /api/file/web_video?path=<proxy.mov>` → HTTP 200 instan (fast path
   `is_video_browser_compatible`), dan SDI memutarnya mulus. Loop murni berasal dari churn
   fallback, bukan dari kebutuhan raw→proxy yang asli.

**Perbaikan yang diterapkan (commit `4e4d0e1f`):**
- `cli/transcoders/red_wrapper.py`: `_validate_platform_binary()` — validasi magic header
  (ELF di Linux / Mach-O di macOS / PE di Windows) + memoized `RedTranscoderUnavailable`.
  `get_red_transcoder_path()` menolak binary arsitektur salah dengan pesan jelas, sekali per
  proses (bukan spam per panggilan).
- `cli/transcoder.py`: cabang R3D menangkap `RedTranscoderUnavailable` khusus → pesan satu
  baris yang jelas + `return False`; perbaiki env var: `LD_LIBRARY_PATH` di Linux (bukan
  `DYLD_LIBRARY_PATH` yang macOS-only).
- `api/config_manager.py`: copy bundled `red_transcoder` ke engine dir **hanya jika**
  `_is_runnable_binary()` lolos (ELF/arsitektur benar); binary Mach-O dilewati + warning.
- `frontend/src/components/QuickCDLModal.jsx`: `handleAutoProxyFallback()` kini punya guard
  terminal `|| proxyGenFailed` — setelah gagal sekali untuk satu klip, tidak ada auto-retry
  (di-reset saat klip berganti; tombol manual ⚡ Generate Proxy tetap bisa dicoba).
- `flatpak/com.loaderflow.studio.yml`: module `cli` men-skip `red_transcoder` (Mach-O) dan
  `red_transcoder.exe` (PE) — bundle Linux tidak lagi membawa binary arsitektur salah.

**Status di mesin Rocky ini:** backend fix sudah diverifikasi via venv sandbox
(`transcode_video` pada `.R3D` → pesan jelas + `False`, tanpa exception/loop). Backend fix
berlaku pada restart app; fix frontend (guard terminal) butuh **rebuild bundle + reinstall**
karena frontend ter-embed di binary Tauri. Lihat `implementation_plan_flatpak_rocky9.md` §12.

**Realitas RED di Linux**: tanpa RED R3D Linux SDK, decode/transcode RAW R3D **tidak tersedia**;
perilaku yang benar adalah *proxy-only playback* (proxy `.mov`/`.mp4` yang ada tetap diputar,
termasuk ke SDI). Untuk mengaktifkan raw decode: bangun `red_transcoder` dari
`cli/transcoders/red/red_transcoder.cpp` dengan SDK Linux dan commit binary Linux-nya.

### Verifikasi revisi 3 (L2)
- `python3 -m py_compile api/config_manager.py cli/transcoder.py cli/transcoders/red_wrapper.py` → OK.
- Di venv Flatpak (`/app/share/loaderflow/venv/bin/python3`): `get_engine_path("red")` →
  `/home/bond/.loaderflow/engines/red/red_transcoder`; `_is_runnable_binary` → **False**;
  `get_red_transcoder_path()` → `RedTranscoderUnavailable` (pesan jelas, memoized);
  `transcode_video(<R3D>, quality="proxy")` → cetak pesan + `RESULT: False`.
- Tidak ada perubahan perilaku di macOS/Windows: validasi per-platform menjaga binary asli
  masing-masing OS.

### Sisa batasan yang diketahui

Klip **tanpa proxy sama sekali** + master 4K H.264: karena tidak ada kandidat proxy, `<video>`
masih jatuh ke `videoFileUrl(master)` (`getVideoPath()`) dan RAW tetap diputar 1–2 fps —
generator hanya dipicu oleh `onError`, yang tidak terjadi pada master H.264. Perilaku ini sama
seperti sebelum PR (tidak ada regresi), tapi belum ikut dibenahi di sini; kalau diinginkan,
langkah berikutnya adalah memicu generator secara proaktif untuk master high-res tanpa proxy.

---

### Penyelesaian raw decode Linux — RED / ARRI / BRAW (semua native)

**Status (2026-09-22):** raw decode diaktifkan penuh untuk ketiga codec di Linux. Engine
binary ELF Linux dideploy ke `~/.loaderflow/engines/{red,arri,braw}/` (xfs — repo di exFAT
tidak mendukung symlink untuk SDK), tiap engine membawa shared libs SDK-nya sendiri, dan
diverifikasi **end-to-end lewat backend ter-install** (venv sandbox Flatpak):

- **RED** — `red_transcoder` ELF Linux (106 896 B) dari `red_transcoder.cpp` + RED R3D
  **Linux** SDK (`Lib/linux64/libR3DSDK.a`, build statis); runtime
  `REDR3D-x64.so`, `REDDecoder-x64.so`, `REDOpenCL-x64.so`, `REDCuda-x64.so` dari
  `Redistributable/linux/` dideploy berdampingan. Verifikasi:
  `get_red_transcoder_path()` → magic `7f454c46` (ELF); `get_r3d_info()`
  (`C003_C007_0211U9_001.R3D`) → `6144×3240 @23.976, 320 frame`;
  `transcode_video(<.R3D>, quality="proxy")` → **True**, proxy H.264 29.6 MB.
- **ARRI** — `ARRIReferenceTool_CMD_1.0.0_rhel8_gcc85_x64` (ELF, RPATH `$ORIGIN/../lib`)
  dideploy utuh (`bin/` + `lib/`; soname symlink `.so.9`/`.so.5` direkonstruksi di xfs
  karena exFAT menggagalkan ekstraksi symlink tar). `art-cmd process`
  (`--video-codec prores422lt`, `--target-colorspace AWG4/D65/LogC4` → cabang LogC4) jalan.
  Verifikasi via `transcode_video` pada ALEXA 35 ARRIRAW `.mxf` (2.5 GB,
  `DW0001C029_251020_140241_a1I7H`) → **True**, proxy 101 MB; `art-cmd export` → metadata
  valid.
- **BRAW** — `braw_transcoder` ELF Linux dengan cabang `__linux__` baru di
  `braw_transcoder.cpp`: string C polos (`typedef const char* StringRef`), factory
  `CreateBlackmagicRawFactoryInstanceFromPath` via `/proc/self/exe` (+ `setenv
  LD_LIBRARY_PATH` ke dir engine), `Variant` memakai `bstrVal = nullptr` sebelum
  `VariantClear` (SDK meng-`free` string variant → string literal segfault). Digabung
  dengan `BlackmagicRawAPIDispatch.cpp` SDK Linux. Runtime BRAW 5.1
  (`libBlackmagicRawAPI.so` + `libDecoder{CUDA,OpenCL}.so` +
  `libInstructionSetServices{AVX,AVX2}.so` + `libc++.so.1`/`libc++abi.so.1`) dibundel di
  `~/.loaderflow/engines/braw/`. Verifikasi: `--info` → `6144×2560 @23.976, 53 frame`;
  decode `--frame 0`/`--cst --frame 0` byte-exact (62 914 560 B = 6144×2560×4);
  `transcode_video(<.braw>, quality="proxy")` → **True**, proxy H.264 81 MB.

**Gotcha Flatpak khas BRAW (libc++ tersembunyi):** env app mengekspor
`LD_LIBRARY_PATH=/app/lib/decklink`; libc++.so.1 milik DeckLink di `/app/lib/decklink`
menang atas RUNPATH SDK saat `dlopen(libBlackmagicRawAPI.so)` → gagal `undefined symbol:
_ZNSt19bad_optional_accessD1Ev`. Solusi: `braw_wrapper.get_braw_spawn_env()` menambahkan
**`LD_PRELOAD` libc++ SDK sendiri** (+ `LD_LIBRARY_PATH` dir engine) pada setiap spawn
`braw_transcoder` (`get_braw_info`, `transcode_braw`, `extract_single_frame`, dan cabang
BRAW di `cli/transcoder.py`). Di host tanpa decklink tidak ada masalah; di sandbox preload
memastikan copy SDK yang cocok menang.

**Perubahan repo (commit ini):**
- `cli/transcoders/red/red_transcoder` & `cli/transcoders/braw/braw_transcoder` yang
  ter-track kini **ELF Linux** (sebelumnya Mach-O); `*.exe` tetap di-skip di manifest.
- `Makefile` red/braw mendapat target `linux` (`make linux`): RED link `libR3DSDK.a`
  linux64 + `-ldl -lpthread -lrt`; BRAW compile + `BlackmagicRawAPIDispatch.cpp` SDK
  Linux (`LINUX_SDK_INC`), tanpa `-lBlackmagicRawAPI` (dispatch yang dlopen).
- Validasi platform paralel RED ditambahkan: `_braw_binary_error` (`braw_wrapper.py`) dan
  `_art_cmd_binary_error` + daftar path Linux (`arri_wrapper.py`); `config_manager`
  `linux_paths` arri menambah `ARRI/art-cmd_1.0.0_rhel8_gcc85_x64/bin/art-cmd`.
- Manifest Flatpak: skip `transcoders/braw/braw_transcoder` (+ `.exe`). Biner engine + SDK
  shared libs dideploy **runtime** ke `~/.loaderflow/engines/`, bukan di bundle
  (komentar skip diperbarui).

**Verifikasi:** semua uji lewat backend hot-patch ter-install (venv sandbox Flatpak)
seperti RED di §L2 di atas; `transcode_video` proxy untuk R3D / ARRIRAW / BRAW → `True` +
file output ada. Backup hot-patch: `/tmp/redtest/backup_20260922_144021` (L2) dan
`/tmp/redtest/backup_braw_20260922_151843`. Frontend terminal gate + *bundle rebuild +
reinstall* Flatpak masih diperlukan untuk bundling final (lihat
`implementation_plan_flatpak_rocky9.md` §12).

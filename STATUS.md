# LoaderFlow — STATUS (single source of truth)

> Rencana fix runtime Linux (hulu-ke-hilir): docs/fix_plan_linux_runtime_v2.0.0.md

> File ini WALI state proyek. Update tiap kali state berubah (lihat AGENTS.md).
> Terakhir di-update: 2026-12-25 (**PR #8 MERGED** → `release/v2.0.0` merge commit `1e72cb68`: P1-13 DLL Windows ship — install root di-prepend ke PATH di spawn_sidecar (Windows-only) → engine/ffmpeg/braw resolve DLL via env inheritance, bukan andalkan cwd. Sebelumnya **PR #7 MERGED** → `2d362989`: P1-6 Observer portal UI gate ship — OBSERVER_ENABLED flag jadi sumber kebenaran mount observer + frontend gate entry point, modal mati tak lagi ditampilkan. **PR #6 MERGED** `b4e29eba`: P1-5 race metadata.json ship — writer raw dialihkan ke locked atomic writer + project lock reentrant per-thread + BlockingIOError disurface. **PR #5 MERGED** `1feae48a`: P1-3 supervisor sidecar ship — restart-on-crash + handshake retry + backoff + status jujur. **PR #4 MERGED** `4a2c7a0d`: Priority 4 ship (pro build + vf-decklink CI gate). **PR #3 MERGED** `cb565c0c`: semua fix audit masuk — cluster NameError, P1-1 structured job status, soname engine noble; repo publik → Actions gratis).

## Snapshot

- **Branch aktif:** `release/v2.0.0` (sync origin, head `1e72cb68`). P1-13 → **PR #8 MERGED** (merge commit `1e72cb68`, off `fix/dll-windows`). P1-6 → **PR #7 MERGED** (merge commit `2d362989`, off `fix/observer-gate`). P1-5 → **PR #6 MERGED** (merge commit `b4e29eba`, off `fix/metadata-race`). P1-3 → **PR #5 MERGED** (merge commit `1feae48a`, off `fix/supervisor-sidecar`). Priority 4 → **PR #4 MERGED** `4a2c7a0d`. Audit-fix → **PR #3 MERGED** `cb565c0c`. Work berikutnya: backlog P1/P2 (DLL Windows ✅ PR #8; sisa P1-4, P1-7..P1-12, P1-14).
- **Produk:** LoaderFlow **CORE** & **Pro**. Tiga platform aktif: **Mac, Windows, Linux** (AppImage + DEB).
- **Toolchain:** di-pin **Rust 1.96** via `rust-toolchain.toml`.
- **Verifier:** CI (`ci.yml`, `mac_build.yml`, `windows_build.yml`). Jangan andalkan build lokal untuk validasi rilis. Repo **publik** → Actions gratis (sebelumnya private → kuota menit habis → billing error).

## Audit kode-first v2.0.0 (24-25 Des 2026) → fix branch

- **Audit:** kode-first (bukan dokumen), per modul satu-per-satu. Hasil lengkap di **`docs/AUDIT_REPORT.md`**. Verdict keseluruhan **PARTIAL** — app terinstal & jalan di semua platform, tapi beberapa fitur inti mati/berisiko + pipeline rilis tak bisa memverifikasi/menyegarkan artefak.
- **Severity (dedup):** P0×6 (cluster NameError sidecar + soname engine DeckLink), P1×~16, P2×~30, P3×~35.
- **Fix branch:** `fix/sidecar-nameerror-cluster` (off `release/v2.0.0`) → **PR #3 MERGED** `cb565c0c` (merge commit). Perbaikan **arsitektural** (bukan workaround), conventional commits, CI = verifier.
- **Fix yang sudah ship di branch ini:**
  - NameError/undefined cluster: `ec9a7769` (api,cli), `5443e758` (delete_clip hardening), `00199f18` (metadata endpoint path), `db32c745` (cli progress_cb 6-arg + still_result), `99e73a47` (verified_log→100% + label analyzing).
  - Tauri/preset/bundle: `cf820c80` (presets resolver `resolve_project_root`), `10a631d4` (ship presets di 3 tauri conf), `70e6444d` (flatpak bin `loaderflow-studio`→`loaderflow` + bundle tools/), `3a7f234b` (bundle tools/).
  - CI/release: `72bdbe74` (pyflakes gate), `763c4ad4` (style api), `8a5bc7cd` (preview+exit), `ab0ce226` (dispatch `release_tag` input di 4 build workflow).
  - **UI backend health `2d8074a2`:** frontend sekarang poll `get_backend_status` tiap 3s + banner merah (python/root/last_error) saat sidecar down/error, di atas splash. Sebelumnya frontend **tak pernah** panggil command ini → sidecar mati = UI diam, semua fitur HTTP gagal di balik `.catch` yang ditelan.
  - **decklink_ws gate Windows `554d5cd7`:** WS server Tauri hanya untuk Windows (engine minimal); mac/linux C++ engine owns port 8765. Sebelumnya spawn di semua OS → rebutan port + module compiled-but-unused (dead-code warning). Gate `mod` + spawn ke `decklink`+`windows`.
  - **Engine Linux noble `453250e7` + `357eb8a6`:** engine di-relink ke soname noble (libavformat/libavcodec **.60**, libswscale **.7**, libavutil **.58**) + runner `ubuntu-26.04`→`ubuntu-24.04` + apt noble dev libs (`libavformat60`/`libavcodec60`/`libavutil58` 7:6.1.1) → linuxdeploy bundle lib yang **cocok** dgn engine. Sebelumnya soname .62/.9/.58 (orphan di noble) → DeckLink/SDI output **mati** di Ubuntu 24.04. `357eb8a6`: Linux install step tak lagi menimpa bare `src-tauri/bin/decklink_output_engine` (universal Mach-O macOS) — clobber cuma ganggu bundle mac; linux pakai nama triple.
  - **P1-1 `1f6bb16b` + `3f35e807`:** `job_get_status`/`job_cancel` → **async + async reqwest** (pola `invoke_backend`; sync command jalan di main thread → webview freeze tauri#4996, dan `reqwest::blocking` panic "Cannot drop a runtime" di async worker). Error **terstruktur** `JobStatusError` (`backend_unavailable`/`job_not_found`/`sidecar_error`/`internal`) → tauriBridge map **503/404/502/500**. Sidecar down bukan lagi "Job not found"(404) — UI bisa bedain backend mati vs job hilang. `job_cancel` jujur: `BACKEND_UNAVAILABLE` kalau native & sidecar dua-duanya nggak respon (sebelumnya selalu `Ok`). Test frontend 8/8 hijau.
  - **P1-3 supervisor sidecar PR #5 `1feae48a`** (branch `fix/supervisor-sidecar`): sidecar FastAPI dulu di-spawn sekali + handshake one-shot 25s → crash pasca-handshake = semua fitur HTTP mati sampai restart app; cold start >25s tak pernah diretry (status permanen false). Sekarang thread **supervisor**: handshake di-retry across grace window + recycle sidecar (kill process-group + respawn config sama) saat child exit/hang (30 probe gagal) dgn backoff eksponensial 1s→30s (interruptible 200ms) + `get_backend_status()` jujur (running/pid/last_error). `stop_python_backend()` set `SUPERVISOR_SHUTDOWN` (supervisor stand-down saat teardown). `spawn_sidecar()` dipakai bersama launch initial & restart. CI PR #5 hijau (rust/frontend/python/lint).
- **Priority 4 — Pro build & vf-decklink CI gate → PR #4 MERGED `4a2c7a0d`** (branch `feat/pro-build-vf-decklink`, off `release/v2.0.0`): `package.json` tambah `dev:pro`/`build:pro` (`LOADERFLOW_EDITION=PRO` + `LOADERFLOW_PRO_BUILD=1` + `tauri --features pro`) — sebelumnya `build_linux.sh` (L294/L352) memanggil `npm run build:pro`/`dev:pro` yang **tak ada** → hard-fail "Missing script". Gate `LOADERFLOW_PRO_BUILD` di `rebuild_engine.sh` hidup kembali (P2-REBUILD-GATE-DEAD). `build_linux.sh` jalur non-all PRO pass `--features pro` (sebelumnya feature DeckLink tak pernah dikompil). CI rust job: `cargo check -p loaderflow --features pro` + `cargo test -p vf-decklink` (base check `--no-default-features` tak pernah kompilasi vf-decklink). Verifikasi lokal: `cargo check --features pro` exit 0, `cargo test -p vf-decklink` 5/5; CI PR #4 hijau (frontend/rust/python/lint).
- **P1-5 race metadata.json PR #6 `b4e29eba`** (branch `fix/metadata-race`): `metadata.json` punya dua penulis (LoaderFlow & SpeedFlow) yang sama-sama read-modify-write, tapi beberapa path API nulis **raw tanpa project lock** dan `save_metadata_atomic` **menelen `BlockingIOError`** → commit SpeedFlow bisa hilang senyap, dan write nested LoaderFlow (mis. color detect_format di dalam `project_lock`) stall 5s lawan lock sendiri lalu gagal. Sekarang: (1) semua writer raw dialihkan ke `save_metadata_atomic` locked — `color.batch_apply`, `project.regenerate_stills`, `project_merger` (metadata + audio), `media_files.optimize_stills`; `catalog.move_clips` kini pegang `project_lock` di sekitar tiap `export_json` (sequential src→tgt, bukan nested). (2) `save_metadata_atomic` retry sekali saat kontensi lalu **raise `BlockingIOError` yang menyebut owner** (bukan return False senyap); `makedirs` dipindah keluar retry loop. (3) `project_lock` **reentrant per-thread** (refcount `threading.local`): nested acquire di thread yg sama tak stall lagi; **thread lain tetap serialisasi** di klaim on-disk (protokol wire `mkdir` + `owner.json` TIDAK berubah → SpeedFlow tak terpengaruh). (4) `clip.delete_clip` pertahankan 500 "quarantine inconsistency" + log owner saat metadata.json kontensi. Verifikasi: unittest project lock 5/5 (termasuk `test_two_threads_do_not_overlap` — cross-thread tetap serialisasi), suite demo/license 3/3, harness race fungsional 6/6 (reentrant refcount, nested save 0.00s, kontensi disurface 10.3s, retry-then-succeed 5.3s, stale steal, cross-thread serialisasi); pyflakes 0 undefined-name. CI PR #6 hijau (rust 3m5s / frontend 36s / python 33s / lint 24s).
- **P1-6 Observer portal UI gate PR #7 `2d362989`** (branch `fix/observer-gate`): router Observer **sengaja tak di-mount di 2.0.0**, tapi frontend tetap menampilkan tombol Observer + menu "Open Observer Village Portal" → membuka `ObserverPortalModal` yang semua endpoint `/api/observer/*`-nya 404 (fitur mati ditampilkan hidup). Sekarang: `OBSERVER_ENABLED` (flag, `api/edition.py`) jadi satu-satunya sumber kebenaran mount observer; `api/main.py` gate mount router padanya (pola sama dgn DeckLink PRO_BUILD; di 2.0.0 False → tak di-mount); `/api/system/edition` expose `"observer"`; frontend tambah state `observerAvailable` (default **false** = fail-safe tersembunyi) di-set dari fetch edition, dan **gate kedua entry point** (tombol Project Overview + option menu Export Metadata). Hasil: UI Observer tersembunyi di 2.0.0 (modal mati hilang); saat backend nanti mount router + flip `OBSERVER_ENABLED`, UI muncul otomatis. Verifikasi: py_compile clean, pyflakes gate api/cli/tests 0 undefined-name, suite license/demo 3/3 lulus (edition endpoint boot & tetap accessible); CI PR #7 hijau (frontend 28s — build JSX valid / rust 3m56s / python 33s / lint 23s).
- **P1-13 DLL Windows PR #8 `1e72cb68`** (branch `fix/dll-windows`): DLL ffmpeg bundled (avcodec/avformat/…) install ke app root (`tauri.windows.conf.json` `bin/*.dll`→`./`), tapi konsumen child-process — `decklink_output_engine.exe` (`native/decklink/`) & `ffmpeg.exe` (`ffmpeg/bin/`) — cari DLL via exe-dir + cwd + PATH; sebelumnya cuma jalan kebetulan via cwd sidecar (= root_dir), launch dgn cwd lain = DLL load engine/ffmpeg gagal. Sekarang `spawn_sidecar` prepend install root ke PATH (**Windows-only**) → sidecar + semua descendant (engine/ffmpeg/braw transcoder) resolve DLL via env inheritance eksplisit, bukan andalkan cwd. Linux/mac tak berubah (RPATH/soname, P0-6). Komplementer `add_ffmpeg_to_path()` (yang tambah `ffmpeg/bin`, bukan root DLL). Verifikasi: `cargo check --no-default-features` & `--features pro` exit 0 lokal; semua spawn site (decklink_manager L908/1161/1878, braw_wrapper) inherit env (tak ada `env=` custom yang drop PATH); CI PR #8 hijau (rust 2m57s / frontend 37s / python 35s / lint 24s). Runtime Windows = konfirmasi final; mekanisme sound via env inheritance.
- **Build v2.0.0:** Win/mac di-refresh 25-Des 09:58–10:10 UTC (engine mac/win tak terpengaruh fix Linux → asset lama tetap valid). **Linux di-refresh 25-Des 11:29 UTC** dari `453250e7` (runner noble): DEB `LoaderFlow_2.0.0_amd64.deb` **254,198,314 B** + AppImage `LoaderFlow_2.0.0_amd64.AppImage` **292,784,632 B** — engine noble soname + lib .60/.60/.7/.58 ter-bundle → DeckLink/SDI jalan di Ubuntu 24.04.
- **Backlog P1/P2 (belum — detail di `docs/AUDIT_REPORT.md` §3-4):** ~~P1-1 `job_get_status` conflates sidecar-down vs job-missing~~ **✅ SHIP `1f6bb16b`+`3f35e807`** (enum `JobStatusError` + reqwest async + mapping frontend 404/503/502); ~~P1-3 supervisor sidecar one-shot handshake~~ **✅ SHIP PR #5 `1feae48a`** (supervisor thread: restart-on-crash + handshake retry + backoff + status jujur); quick-cdl hardcode dev path (P1-4, Pro-only); unregistered `start_transcode`/`export_report` di tauriBridge (P2-7); dead IO commands (P2-8); `kill_pid` tanpa SIGTERM grace + job map unbounded (P2-9); CLI dead duplicate commands + cli→api coupling + 4× get_ffmpeg_path duplikat; router dead imports; ~~non-atomic write + ignored bool returns (metadata writers)~~ **✅ SHIP P1-5 `b4e29eba`**; ~~DLL Windows resolusi rapuh (P1-13)~~ **✅ SHIP PR #8 `1e72cb68`** (root di-prepend ke PATH di spawn_sidecar → engine/ffmpeg resolve DLL via env inheritance).

## State rilis v2.0.0 (per 24-Des-2026, semua di `release/v2.0.0`)

| Item | Status |
|---|---|
| CI Windows | ✅ green — installer **terverifikasi**: api/ (37 file), cli/ (47), python-runtime (5698 file), ffmpeg/bin, DLL root, `native/decklink/decklink_output_engine.exe` (440 KB) |
| CI macOS (arm64-only) | ✅ green `b063c1af` — bundle **terverifikasi**: engine universal `rwxr-xr-x`, python-runtime, ffmpeg+ffprobe arm64, api/ cli/, Info.plist 2.0.0 |
| CI Linux (x64) | ✅ green — runner **ubuntu-24.04** (noble); engine di-link vs soname ffmpeg **.60/.60/.7/.58** (noble, bukan .62/26.04) — terverifikasi `objdump -p` engine dlm DEB; AppImage self-contained (RUNPATH=$ORIGIN) + DEB depends noble-ready (`libavformat62 \| libavformat60`, dll) |
| Tag `v2.0.0` | ✅ **RELEASED** — GitHub Release berisi `LoaderFlow_2.0.0_x64-setup.exe` (169 MB) + `LoaderFlow_2.0.0_aarch64.dmg` (120 MB) |

### Fix-chain terbaru (setelah audit rilis)

- `4bbb9e51` **pin python-build-standalone** (tag 20261215 / CPython 3.12.16): hilangkan API `releases/latest` (curl exit 56 di runner mac) + jq tak pernah match `%2B` di browser_download_url; download pakai resume-loop `-C -` + integrity check `tar -tzf`; hardening sama utk FFmpeg/ffprobe
- `b063c1af` **exec bit engine mac**: blob ter-commit 644 → bundle tanpa `+x` → `Command::new()` EACCES saat runtime; git mode → 100755 + chmod defensif di workflow (Windows tak terpengaruh, .exe tak butuh exec bit)

### Sisa item non-blocking (tech debt, follow-up pasca-rilis)

- Windows Authenticode signing (belum), auto-updater (belum), CI clippy (belum)
- ~103 `.unwrap()` non-test di src-tauri/src
- LICENSE + README.md di root belum ada; `Cargo.toml` "MIT OR Apache" aneh utk produk komersial closed-source
- frontend/package.json versi 0.0.0; 1 dependabot vuln (high) di default branch
- Mac unsigned (nunggu Apple dev account)

### Fix yang sudah masuk (commit chain)

- `cc3194c7` bundle Python sidecar via Tauri resources (Win: embeddable zip+pip; Mac: python-build-standalone per-arch)
- `775f1713` bundle FFmpeg/ffprobe (Win: gyan.dev exe; Mac: ffmpeg-static + @ffprobe-installer)
- `6235d9ef` verify import `aaf2` (bukan `pyaaf2`)
- `42dd0f3a` resource patterns → directory-walk mode (fix GlobPathNotFound)
- `f3710b65` **fix engine path**: single-file resource map me-renaming exe jadi `native/decklink`; sekarang target eksplisit + `vf-decklink` cari `native/decklink` di bawah exe-dir/Resources (CWD-independent)
- `14bf26d0` **fix layout DEB/RPM Linux**: resolve_project_root/resolve_python/engine candidates nambah /usr/lib/LoaderFlow (exe di /usr/bin gak nemu resources → sidecar gak spawn, "Error creating new project: undefined"); frontend error message bukan undefined lagi. CI green `51579969477`, release Linux asset di-refresh
- `4197b98b` CI mac **arm64-only** (Intel = build lokal Hackintosh, lihat `docs/build_local_macos.md`)
- `01b680dd` jq 1.7 strict escape → karakter class `[.]`
- `e1f452d5` regex asset python-build-standalone: tambah segmen tanggal `[+][0-9]+-`
- `2f0ac3fd` curl retry (`--retry 5 --retry-all-errors`) untuk transient network failure (curl 56)

## Engine (adopsi SpeedFlow)

- `crates/` di-track di workspace; sumber kanonik **github.com/yokitea/SpeedFlow**. Copy sekarang = snapshot 22 Okt 2026; versi 4 Des 2026 belum di-sync (opsional).

## Folder stale di root (JANGAN commit, sudah di-ignore)

`apps/`, `native_decklink/`, `sf_engine/`, `dit-vault/`, `build_sf_engine*.bat`.

## Next steps

1. ~~PR #3~~ **✅ MERGED** `cb565c0c` (merge commit, bukan force-push) → semua fix audit di `release/v2.0.0`.
2. User retest DEB Linux: Create New Project + DeckLink SDI + banner backend-health (sidecar down harus terlihat, bukan diam).
3. ~~Priority 4 (Pro build `LOADERFLOW_PRO_BUILD`/`npm run build:pro` + vf-decklink CI check)~~ **✅ SHIP PR #4 `4a2c7a0d`**. ~~P1-3 supervisor sidecar~~ **✅ SHIP PR #5 `1feae48a`**. ~~P1-5 race metadata.json~~ **✅ SHIP PR #6 `b4e29eba`** (writer raw → locked atomic writer + project lock reentrant per-thread + BlockingIOError disurface). ~~Observer Portal (P1-6)~~ **✅ SHIP PR #7 `2d362989`** (OBSERVER_ENABLED flag + UI entry points di-gate; modal mati tak lagi ditampilkan). ~~DLL Windows (P1-13)~~ **✅ SHIP PR #8 `1e72cb68`** (root di-prepend ke PATH di spawn_sidecar → engine/ffmpeg resolve DLL via env inheritance, bukan cwd). Lanjut backlog P1/P2 dari `docs/AUDIT_REPORT.md` (§3-4): P1-4 quick-cdl hardcode, P1-7..P1-12, P1-14.
4. Build Intel di Hackintosh: ikuti `docs/build_local_macos.md`.
5. Pasca-merge: update STATUS, lalu infrastruktur jualan (Gumroad/Apple; demo & website di repo terpisah).
6. Known gaps non-blocking: signing Windows/Apple, no auto-updater, clippy di CI, ~103 unwrap src-tauri, LICENSE+README root, Cargo.toml "MIT OR Apache" ganjil utk komersial, frontend version 0.0.0.
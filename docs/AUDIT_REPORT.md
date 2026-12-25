# AUDIT REPORT — LoaderFlow v2.0.0

> **Mode: AUDIT & REPORT ONLY.** Tidak ada kode produksi yang diubah, di-commit, atau di-build penuh selama audit. Satu-satunya output: file ini + catatan kerja di `/tmp/audit_work/`.
> **Tanggal audit:** 2026-12-24 → 2026-12-25 (sesi otomatis ~20:30 WIB s.d. ~04:00 WIB).
> **State yang diaudit:** branch `release/v2.0.0` @ `8e9347cb` ("fix(api): import save_metadata_atomic in project router").
> **Prinsip:** kode-first — dokumen (STATUS.md, fix_plan, ROADMAP) TIDAK dijadikan sumber kebenaran; setiap klaim diverifikasi dari kode/artefak/CI. Perbaikan yang direkomendasi bersifat **struktural/arsitektural**, bukan tambal-sulam.
> **Catatan:** Ringkasan eksekutif (5–10 poin paling krusial) berada di **akhir laporan** (§8), sesuai permintaan.
> **Status pasca-audit (25-Des-2026):** P0 + mayoritas P1/P2 sudah diperbaiki secara **arsitektural** di branch `fix/sidecar-nameerror-cluster` → **PR #3** (merge ke `release/v2.0.0`; CI hijau, build v2.0.0 Win/mac/Linux di-refresh dgn fix). Laporan ini = record audit; status fix per item ada di `STATUS.md` + riwayat commit. Backlog yang belum tertangani terdaftar di §4.

---

## 1. Metodologi & cakupan

Audit dilakukan bertahap (maks. 3–4 subagent paralel per batch, sesuai batas 4 subagent aktif):

- **Batch 1 (4 agen):** `api/` (FastAPI sidecar), `src-tauri/` (shell Rust/Tauri v2), `frontend/` (React), `cli/` (engine Python).
- **Batch 2 (2 agen):** `crates/` (engine kanonik Rust), build/CI/bundling.
- **Verifikasi mandiri (parent):** pyflakes fresh, AST import-resolution, diff endpoint (param-aware), boot uvicorn live + dump OpenAPI, smoke venv, unduhan & inspeksi DEB rilis (`dpkg-deb`, `readelf`, `ldd`, `strings`), verifikasi GitHub release/CI/run via `gh`, cek workspace Cargo.toml & dependency graph.

**Verifikasi runtime:** venv `/tmp/lf-smoke` (Python 3.14.4, semua `requirements.txt` terpasang, `pip check` bersih). Boot uvicorn `api.main:app` port 8765 OK. Artefak rilis: DEB (251 MB) diunduh & diekstrak; AppImage/NSIS/DMG diekstrak (7z/`--appimage-extract`).

**Konteks arsitektur (dari kode, bukan dokumen):**
- `cli/` = **engine library**, diimpor sidecar FastAPI. Rust TIDAK pernah spawn `cli/` sebagai subprocess (grep `src-tauri/src/` kosong).
- `crates/` = engine kanonik Rust; `apps/`, `native_decklink/`, `sf_engine/`, `dit-vault/` = copy stale (git-ignored, tidak diaudit).
- `native/decklink/` = engine C++ terpisah (binary committed).

---

## 2. Verdict per modul

| Modul | Verdict | Alasan singkat |
|---|---|---|
| `api/` (FastAPI sidecar) | **PARTIAL** | Boot bersih (94 operasi), license gate CORRECT, path DEB konsisten dgn Rust. Tapi **6 alur fitur inti mati via NameError** (metadata read, tagging, marks, merge, delete, reports); observer_manager dead; duplicate operation ID. |
| `cli/` (engine Python) | **PARTIAL** | ingest/utils/project_lock/exporters/license_manager/cdl_engine READY; main.py/transcoder PARTIAL; 3 nama fungsi hilang (rename) → 3 fitur degradasi/mati senyap; catalog.py bypass project_lock. |
| `src-tauri/` (shell Rust) | **PARTIAL** | Proxy HTTP + resolve_* READY; sidecar lifecycle PARTIAL (tanpa supervisor/restart); bundling PARTIAL (soname engine, DLL Windows rapuh); commands/jobs PARTIAL (sync blocking, RwLock poison). |
| `frontend/` (React) | **PARTIAL** | Transport Tauri solid & teruji (8/8 test lulus); kelas bug "undefined" masih hidup di banyak catch; `/api/metadata/load` 404; Observer portal mati; polling tanpa batas. |
| `crates/` (engine Rust) | **PARTIAL** | vf-metadata/vf-color/vf-io READY; vf-decklink PARTIAL (zero CI coverage); **3 crate orphan = 44% LOC tak pernah compile**; double control plane + WS 8765 race. |
| Build/CI/bundling | **PARTIAL** | python-runtime READY (nyata di 4 bundle); tapi **release-freshness BROKEN** (aset basi), Pro tak pernah dikompilasi, `rebuild_engine.sh` gate mati, CI tak pernah `tauri build`. |
| **Keseluruhan v2.0.0** | **PARTIAL** | App terinstal & jalan di semua platform; namun beberapa fitur inti mati/berisiko dan pipeline rilis tidak dapat memverifikasi/menyegarkan artefak. |

**Rekap severity (gabungan semua modul, setelah deduplikasi):**
- **P0: 6** — 5 cluster NameError sidecar + 1 soname engine DeckLink.
- **P1: ~16** — rilis basi, Pro tak dikompilasi, tanpa supervisor sidecar, orphan crates, race metadata, Observer mati, DLL Windows, dll.
- **P2: ~30**, **P3: ~35** (diringkas di §4).

---

## 3. Temuan terurut severity

Format: **[P#] ID — judul** | lokasi | bukti | dampak dunia nyata | rekomendasi arsitektural.
Severity: **P0** = crash/fitur utama mati; **P1** = perilaku salah/data risk; **P2** = dead code/hygiene; **P3** = minor.

### P0 — crash / fitur utama mati

**[P0-1] GET /api/metadata selalu 500** | `api/routers/metadata.py:19,23` (+`cli/` mengonfirmasi) |
Bukti: `raise HTTPException(...)` → `HTTPException` tak terimport (baris 19); `cleanup_empty_quarantine(dest_dir)` tak terimport (baris 23); blok auto-persist re-anchor baris 309–310 (`project_lock`, `metadata_lock`, `export_json`) juga tak terimport. |
Dampak: endpoint metadata Shoot List **selalu 500** apa pun kondisi file — frontend tidak bisa memuat metadata proyek lewat jalur ini; auto-persist re-anchor tak pernah persist. |
Rekomendasi: perbaiki import header (`from fastapi import HTTPException`, `from api.project_helpers import cleanup_empty_quarantine`, `from cli.project_lock import project_lock`, `from api.metadata_io import ...`); tambah **exception handler global** agar NameError tidak menjadi 500 polos; **gate pyflakes di CI** (lihat P2-HYGIENE).

**[P0-2] POST /api/tag selalu 500** | `api/routers/tag.py:87` |
Bukti: `save_metadata_atomic` dipakai tanpa import (kelas bug yang sama dengan `project.py` yang sudah diperbaiki di `8e9347cb`, tapi `tag.py` & `clip.py` tertinggal). |
Dampak: tagging DIT **tidak pernah persist** — operasi tulis tag selalu 500. |
Rekomendasi: import `save_metadata_atomic`; **standardisasi kontrak writer metadata** (semua writer lewat `save_metadata_atomic` yang locked — lihat P1-RACE).

**[P0-3] Merge multi-SSD mati total** | `api/routers/project.py:205,213` |
Bukti: `inspect_project_for_merge` & `execute_project_merge` tak terimport (hasil refactor ekstraksi). |
Dampak: fitur merge multi-SSD **mati total** (500 saat dipanggil). |
Rekomendasi: import kedua fungsi dari modul sumbernya; pastikan refactor ekstraksi selalu menyertakan import pemakainya.

**[P0-4] delete_folder selalu 500 (semua platform)** | `api/project_helpers.py:445` |
Bukti: `sys` dipakai tanpa import. |
Dampak: `delete_folder` **selalu 500** di semua platform. |
Rekomendasi: `import sys`; sejajarkan dengan P0-1 (import header + exception handler global).

**[P0-5] Report HTML/PDF + CSV export mati** | `api/report_helpers.py:19,21,67,72` + `api/routers/reports.py:82` |
Bukti: `_get_filtered_report_data` selalu NameError (`HTTPException`, `load_metadata_safe` tak terimport) → `generate_html`/`generate_pdf` selalu 500; `export_csv` (reports.py:82) juga 500. |
Dampak: seluruh permukaan **report (HTML/PDF/CSV) mati**. |
Rekomendasi: perbaiki import report_helpers; satu seam ekspor laporan yang teruji.

**[P0-6] DeckLink engine mati di Ubuntu 24.04 (soname host-coupled)** | `native/decklink/Makefile`, `src-tauri/bin/decklink_output_engine-x86_64-unknown-linux-gnu`, `src-tauri/tauri.linux.conf.json` (deb.depends), `.github/workflows/linux_build.yml` |
Bukti (terverifikasi langsung pada artefak shipped): `readelf -d` engine → NEEDED `libavformat.so.62`, `libavcodec.so.62`, `libswscale.so.9`, `libavutil.so.60`, **tanpa RPATH/RUNPATH**. Runner CI = ubuntu-26.04; engine TIDAK di-rebuild (`LOADERFLOW_PRO_BUILD` tak pernah di-set). Ubuntu 24.04 (noble) menyediakan `libavformat60/libavcodec60/libswscale7/libavutil58` → **Depends DEB terpenuhi (apt sukses)** tapi binary hanya bisa memuat `.62/.9/.60` → `ldd` gagal saat spawn. Engine exit sebelum PRINT READY → `RuntimeError("DeckLink engine exited prematurely")`. **Tidak ada edition gate di `decklink_manager.py`** → CORE pun terdampak bila permukaan DeckLink tercapai. |
Dampak: di noble (24.04 LTS + turunannya — target Linux dominan), user instal DEB sukses, app terbuka, tapi **setiap sesi output DeckLink SDI mati saat start engine**. Metadata DEB aktif menjanjikan dukungan via alternatif `.60/.7/.58` yang tak bisa memenuhi binary. |
Rekomendasi arsitektural: buat engine **self-contained** agar ffmpeg host tidak bocor ke artefak — (a) **static-link libav* ke engine**, ATAU (b) **bundle set `.so` + `RPATH=$ORIGIN`** di samping engine. Lalu nyatakan `Depends` sesuai soname nyata (buang alternatif palsu ATAU build matrix per-distro). Tambah **CI smoke test engine di container `ubuntu:24.04`**. *Catatan: konfirmasi runtime di noble = NEED MANUAL CHECK (mesin audit ini 26.04).*

### P1 — perilaku salah / data risk

**[P1-1] Aset rilis v2.0.0 basi — tidak memuat fix `8e9347cb`** | GitHub release + inspeksi DEB langsung |
Bukti: aset Linux (DEB/AppImage) dibuat 2026-12-24 12:21–12:22 UTC (build `14bf26d0`), **sebelum** `8e9347cb` (12:43 UTC); aset Win/mac 23 Des (sebelum kedua fix). Run dispatch `51587523207` (build dari `8e9347cb`, **sukses**) tapi step **"Create Release" = skipped** (di-gate `refs/tags/v*`). Tag run `25b49f6b` hanya build Win+Mac; aset Linux di-upload **manual** dari artefak dispatch `14bf26d0`. **Verifikasi langsung DEB shipped:** `api/routers/project.py` memakai `save_metadata_atomic` (baris 92/316/564) **tanpa import** → bug NameError masih ada di DEB. |
Dampak: user fresh-install v2.0.0 (semua platform) masih kena NameError `save_metadata_atomic` saat create/save project — fix yang sudah "selesai" tidak sampai ke user. |
Rekomendasi: **publish step dengan `tag_name` input eksplisit pada workflow_dispatch** (atau tag-only publish + canary prerelease untuk build dispatch); **assert freshness aset vs HEAD branch** sebelum publish; idealnya release otomatis sync saat push ke release branch.

**[P1-2] Pro tidak pernah dikompilasi di CI — semua artefak CORE** | `.github/workflows/*`, `src-tauri/Cargo.toml:25-26`, `frontend/package.json:6-12`, `build_linux.sh:32-43` |
Bukti: tidak ada `--features pro` di mana pun; `cfg!(feature="pro")` (lib.rs:327) selalu false di CI; default features `[]`; `cargo tauri build` tidak meneruskan `--features`; `npm run build:pro`/`build:dev` **tidak ada** → `build_linux.sh --pro/--all/--dev` hard-fail (`npm error Missing script`). Konsekuensi: **`vf-decklink` (2.598 LOC) tidak pernah terkompilasi/teruji di CI mana pun**; v2.0.0 = base build, permukaan Pro hanya via build manual yang tak tervalidasi. |
Dampak: kode DeckLink/Pro rilis tidak terverifikasi otomatis; regresi di vf-decklink/decklink_ws/decklink_manager lolos CI. |
Rekomendasi: **CI feature matrix** (`cargo check -p loaderflow --features pro` + `cargo test -p vf-decklink`); tambah npm script `build:pro`/`build:dev`; validasi jalur `--pro` end-to-end.

**[P1-3] Tidak ada supervisor/restart sidecar** | `src-tauri/src/lib.rs:100-101, 350-460` |
Bukti: spawn sidecar + handshake one-shot 25s (`BACKEND_HANDSHAKE_PATH=/api/system/edition`), tanpa loop restart. Crash pasca-handshake (OOM/panic/kill OS) = `running=false` permanen; handshake gagal sekali → status permanen false meski backend kemudian sehat. |
Dampak: **semua API/fitur sidecar mati sampai restart app**; user melihat status "backend mati" padahal bisa pulih. |
Rekomendasi: **supervisor loop** dengan exponential backoff + restart on exit; handshake **retry berkala** (bukan one-shot); surface status sidecar yang jujur.

**[P1-4] 3 crate orphan = 44% LOC `crates/` tak pernah compile** | `crates/sf-engine-rs`, `crates/vf-camera-ffi`, `crates/vf-capture`; root `Cargo.toml` |
Bukti (terverifikasi mandiri): workspace member hanya `src-tauri` + `vf-metadata/vf-color/vf-decklink/vf-io`; `Cargo.lock` hanya 5 package itu. `sf-engine-rs` (~5.563 LOC, 64 unsafe), `vf-camera-ffi` (~460 LOC, 13 unsafe, macOS-only, path hardcoded `/Users/rush`), `vf-capture` (~611 LOC) **bukan member, absen dari Cargo.lock, tak direferensikan CI mana pun**. `sf-engine-rs/build.rs` menunjuk `sf_engine/build` + `native_decklink` yang **git-ignored → absen di fresh clone**. |
Dampak: ~5.783 dari 13.081 LOC (44%) tak pernah dikompilasi di pipeline mana pun → unsafe code & error architecture tak terverifikasi; false sense of "engine Rust teruji". |
Rekomendasi: putuskan nasib — **jadikan workspace member + CI** (cargo check/test), ATAU **archive/pindahkan keluar `crates/`** agar jelas dead; perbaiki `build.rs` agar tidak bergantung folder git-ignored.

**[P1-5] Race metadata.json + lost-update lintas proses** | `api/routers/catalog.py:377,650` (+`api/routers/metadata.py:292`), `api/metadata_io.py:39-49`, `cli/project_lock.py:78-107` |
Bukti: `catalog.py` & `metadata.py` menulis `metadata.json` via `export_json`/tulis polos **tanpa `project_lock`** (hanya `metadata_io.py:43` + `color.py:121` yang pakai). Pola RMW `metadata_io.py:39-49` = read tanpa lock → write dengan lock → lost-update; `BlockingIOError` ditelan → save gagal tanpa tanda. `project_lock` sendiri solid (flock + heartbeat + steal + recovery `.recovering`). |
Dampak: **race vs SpeedFlow** (penulis eksternal) → field metadata bisa hilang senyap (persis skenario yang diwaspadai docstring `project_lock`); save gagal diam-diam saat konten diproteksi lock. |
Rekomendasi: **force semua writer `metadata.json` lewat `save_metadata_atomic` (locked)**; retry eksplisit + surface `BlockingIOError` (jangan ditelan); pertimbangkan writer terpusat (satu seam tulis metadata).

**[P1-6] Observer Portal hilang total tapi UI tetap aktif** | `api/observer_manager.py` (dead), `api/main.py` (~337 "deliberately not mounted in 2.0.0"), `frontend/components/ObserverPortalModal.jsx:14,38,45,63` |
Bukti: `observer_manager.py` **zero importir** (dead code); lazy import-nya (baris 272/382/533) mereferensi nama tak terdefinisi di `api.main` (`project_config`, `is_transcoding`, `transcode_progress`, `get_metadata_path`, `atomic_save_metadata`[^1]) → ImportError saat dipanggil bila dihidupkan. Frontend modal memanggil `/api/observer/status|start|stop|config` → **tidak di-mount → semua 404**; `fetchStatus` menelan error, modal tampil dengan URL fallback yang juga tak ada. |
Dampak: tombol Observer (2 titik) tetap membuka modal yang **mati semua 404** — fitur hilang di 2.0.0 tanpa indikator. |
Rekomendasi: **gate UI dari edition/feature-flag** (sembunyikan tombol bila router tak ter-mount), ATAU mount router observer + perbaiki lazy import-nya. *[^1] catatan: `metadata_io` mendefinisikan `save_metadata_atomic`, bukan `atomic_save_metadata`.*

**[P1-7] Kelas bug "undefined" masih hidup di banyak catch** | `frontend/src/App.jsx:997,1011,1325,2658,2992,8212,8232`; `components/ProjectMergeModal.jsx:50,81`; `components/Settings.jsx:39`; `components/QuickCDLModal.jsx` (banyak) |
Bukti: `invoke_backend` Rust `Result<_,String>` (lib.rs:542) → promise reject dengan **string**; `apiFetch` (tauriBridge.js:455-471) rethrow string utk method non-idempoten; banyak `catch(e)` baca `e.message`/`res.statusText` tanpa fallback. Bug historis "Error creating new project: undefined" **sudah aman HANYA di App.jsx:8241** (`(e && e.message) || e`). Objek Response-like proxy Tauri tak punya `statusText`. |
Dampak: saat sidecar mati/proxy error/LicenseGate tolak, dialog menampilkan **"Error deleting clip: undefined"**, toast "❌ undefined". |
Rekomendasi: **satu helper `extractErrorMessage(e)`** (handle string | Error | `{detail,message}`) dipakai SEMUA catch; lebih baik, **`apiFetch` menormalkan semua rejections jadi `Error` dengan `.message` terisi** (seam transport sudah ada — normalisasi di satu tempat) + sertakan `statusText`/`detail` pada objek Response-like proxy.

**[P1-8] `/api/metadata/load` tidak ada di backend → fallback buka proyek langsung selalu 404** | `frontend/src/App.jsx:2593` |
Bukti: `apiFetch('/api/metadata/load?dest_dir=...')`; dump 94 operasi hanya punya `GET /api/metadata` (tanpa `/load`). Jalur ini dieksekusi saat `scan_root` mengembalikan 0 proyek (folder yang dipilih adalah proyek itu sendiri). |
Dampak: user buka folder proyek valid secara langsung → alert **"No LoaderFlow project (metadata.json) found..."** padahal metadata ada. |
Rekomendasi: pakai `GET /api/metadata?dest_dir=` (sudah dipakai QuickCDLModal.jsx:2616) atau native `load_metadata` — **satu seam, bukan endpoint duplikat**.

**[P1-9] Polling status tanpa batas retry & cleanup unmount** | `frontend/src/App.jsx:2917 dst (8 loop)` |
Bukti: polling `/api/status/{id}` spin 600ms tanpa batas retry & tanpa cleanup saat unmount → spin selamanya saat 404/reject. QuickCDL proxy poll sudah benar sebagai pembanding. |
Dampak: saat job status 404/mati, UI spin terus (boros + membingungkan user). |
Rekomendasi: batas retry + backoff + cleanup interval saat unmount (pola QuickCDL).

**[P1-10] `detect_camera_brand_and_log` hilang → auto-CST/LUT per-brand mati senyap** | `api/routers/transcode.py:486`, `cli/transcoder.py:400` (sumber: `cli/ingest.py`) |
Bukti: fungsi di-rename → `detect_camera_info`/`detect_camera_details` (cli/ingest.py:258/134); call-site ditelan try/except → fallback curve generik senyap. |
Dampak: auto-CST/LUT per-brand **mati**, user dapat curve generik tanpa peringatan. |
Rekomendasi: **restore alias `detect_camera_brand_and_log`** (atau perbaiki call-site ke nama baru) di cli — kontrak call-site.

**[P1-11] `extract_still` hilang → refresh_still 500 untuk master non-RAW** | `api/routers/color.py:196` |
Bukti: `cli/ingest` hanya punya `extract_quick_thumbnail` (signature beda). RAW (.braw/.r3d/.ari/.arx) OK; non-RAW (.mov/.mp4/.mxf) → 500. |
Dampak: refresh thumbnail/still untuk master non-RAW gagal. |
Rekomendasi: definisikan `extract_still` di cli (kontrak call-site) atau arahkan ke `extract_quick_thumbnail` dengan signature sesuai.

**[P1-12] `format_custom_rename` hilang → job transcode GAGAL dengan custom rename** | `api/routers/transcode.py:1021` (tanpa try lokal; sumber: `cli/utils.py`) |
Bukti: `cli/utils` hanya punya `generate_proxy_filename` (signature beda). |
Dampak: job transcode **gagal** saat `rename_proxy` + `rename_template` dipakai. |
Rekomendasi: definisikan `format_custom_rename` di cli (kontrak call-site).

**[P1-13] Windows: DLL resolusi rapuh** | `src-tauri/tauri.windows.conf.json` (`bundle.resources {"bin/*.dll":"./"}`), `src-tauri/src/lib.rs`, `crates/vf-decklink/src/decklink.rs:64-69` |
Bukti: DLL dibundel ke **app root** (`./`) sementara konsumen ada di `native/decklink/` (engine.exe) & `ffmpeg/bin/ffmpeg.exe`; **tak ada `SetDllDirectory`/`.current_dir()`** → Windows hanya mencari di direktori exe + PATH. `cargo test -p vf-decklink` lulus karena cwd = `src-tauri/` (root DLL). |
Dampak: hanya bekerja jika cwd = install dir (default NSIS). Shortcut/launch dari cwd lain → engine/gstreamer fail load DLL. |
Rekomendasi: set **DLL search path eksplisit** (`SetDllDirectory`/manifest) atau taruh DLL di direktori konsumen; jangan bergantung cwd.

**[P1-14] Double control plane + WS 8765 race (mac/linux)** | `crates/vf-decklink/src/decklink.rs:93-97,304`, `src-tauri/src/decklink_ws.rs:2,600`, `native/decklink/decklink_decklink_output_engine.cpp:3632`, `api/decklink_manager.py:1160,1877` |
Bukti: **4 pengontrol untuk 1 engine C++** (C++ engine, vf-decklink Rust, decklink_ws.rs bridge, Python sidecar). `decklink_ws.rs` bind **8765 unconditional** di bawah feature gate (tanpa OS gate) sementara engine juga bind 8765 (cpp:3632) → race bind; documented ownership tidak ditegakkan di kode. Python sidecar & Rust crate **sama-sama spawn engine**, tanpa pre-spawn probe, name-based kill saling hit. |
Dampak: di mac/linux, bind 8765 bisa kalah → WS transport gagal; double-spawn bisa bentrok. |
Rekomendasi: **tegakkan ownership tunggal** (satu pihak bind 8765; pihak lain connect), tambah **pre-spawn probe** (cek port/proses) sebelum spawn engine.

### P2 — dead code / hygiene (diringkas)

- **[P2-API-HYGIENE] pyflakes 1834 finding, tak di-gate di CI** → kelas bug NameError berulang (P0-1..5). Rekom: gate pyflakes/ruff di CI + exception handler global.
- **[P2-DUP-OPID] Duplicate operation ID ×3** (`get_web_video`, `resolve_playable_video`, `get_file` — `api/routers/media_files.py`) | penyebab **terkonfirmasi**: `@router.api_route(methods=["GET","HEAD"])` → 1 route object dipakai 2 operasi dengan operationId sama (FastAPI `openapi/utils.py:288`), **bukan** double-include. Rekom: pisahkan operationId per method atau satu route eksplisit.
- **[P2-RMW-LOST] `metadata_io.py:39-49` RMW lost-update + `BlockingIOError` ditelan** (lihat P1-5).
- **[P2-LICENSE-CLOCK] License demo bisa beku/reset** — clock-patok ≤ `last_seen+3600s` membekukan trial; 2 mirror reset dihapus (obfuscation, didokumentasikan kode). Rekom: nyatakan aturan clock-patk secara eksplisit + test.
- **[P2-CLI-MAIN-DUP] `cli/main.py` 3 definisi duplikat** (aktif = def kedua, runtime-verified) + dead block baris 239+. Rekom: hapus duplikat.
- **[P2-SPEEDFLOW-HTTP] `api/routers/speedflow.py:28,33` `HTTPException` undefined** → error path 500 alih-alih 404/400. Rekom: import.
- **[P2-PYAAF2] `pyaaf2` absen di venv smoke** → AAF export skip senyap; kemungkinan install-fail diabaikan CI. Rekom: pin + cek install di CI.
- **[P2-IMPORT-MASSAL] import massal 15 nama exporters di 13 router** (wiring speedflow functions ADA di speedflow.py:37,60 — bukan hilang) → import berat/basi. Rekom: lazy import.
- **[P2-SYNC-BLOCK] `job_get_status`/`job_cancel` masih SYNC blocking main thread** (1,5s + 2×0,6s) padahal tauri#4996 sudah diperbaiki di `invoke_backend`. Rekom: async-kan.
- **[P2-RWLOCK-POISON] RwLock poison ditelan diam-diam** → job macet "running". Rekom: handle poison.
- **[P2-MACOS-WINDOW-CLOSE] macOS window-close membunuh sidecar padahal app hidup, tanpa respawn**. Rekom: pisahkan lifecycle window vs app.
- **[P2-SPEEDFLOW-EXE] `speedflow-native.exe` TIDAK dibundel** (tak ada di conf mana pun; `resolve_speedflow-binary` hardcoded `C:\Users\anjay`; `crates/vf-decklink/src/decklink.rs:64-69` fallback `C:/Users/anjay/...`) → Quick CDL native gagal di rilis Windows. Rekom: bundel + path dinamis.
- **[P2-FFMPEG-DRIFT] ffmpeg Windows "latest" (gyan.dev) vs DLL committed** → drift versi. Rekom: pin versi + checksum.
- **[P2-TOOLCHAIN-IMPLICIT] `dtolnay/rust-toolchain@stable` tanpa version input** → pin bergantung `rust-toolchain.toml` 1.96.0 dihormati. Rekom: explicit toolchain input / assert rustc-version.
- **[P2-UNPINNED-BIN] ffmpeg "latest" (eugeneware Linux/gyan.dev Win), get-pip unpinned; Win python.org embeddable 3.12.10 vs Linux/mac PBS 3.12.16** (kontrak beda). Rekom: pin + checksum + build manifest.
- **[P2-CI-NO-TAURI-BUILD] CI tak pernah `tauri build`** (`--no-default-features` skip decklink/pro; stub python-runtime/ffmpeg) → **24 Des membuktikan gap: CI ijo saat Build Linux gagal; bundle.deb wrong-schema di 66dbf15a lolos CI**. Rekom: bundle job + post-bundle extraction check.
- **[P2-DEB-DEPENDS-DUP] DEB Depends 10 entri dgn duplikat `libwebkit2gtk-4.1-0`+`libgtk-3-0`** | Tauri merge = `json_patch::merge` (RFC 7386, **arrays REPLACE**, tauri-utils 2.9.3 terverifikasi) → config committed (base=4, platform=8 superset) menghasilkan 8 bersih di build berikutnya; 10 yang shipped tak cocok replace(8) maupun append(12) → **DEB shipped berasal dari tree state yang tak cocok**. Rekom: single source of truth + CI assertion pada control Depends.
- **[P2-BUILD_LINUX-DIVERGE] `build_linux.sh` di ROOT repo (bukan `scripts/`), divergen dari CI**: `.venv_linux` vs `src-tauri/python-runtime` (Tauri bundle yang terakhir → local build mungkin rusak), ffmpeg pinned b6.1.1 vs CI latest, ffmpeg disalin ke direktori salah. Rekom: align atau hapus per AGENTS.md.
- **[P2-REBUILD-GATE-DEAD] `rebuild_engine.sh` gate mati** — `LOADERFLOW_PRO_BUILD=1` tak pernah di-set saat build (hanya runtime env, lib.rs:361) → engine tak pernah di-rebuild; **binary committed = kebenaran yang ships** (DEB engine == committed, BuildID `8f9d784f…`). Rekom: set env saat build ATAU nyatakan engine = artefak committed (jangan rebuild).
- **[P2-UNWRAP-PROD] ~30 `lock().unwrap()` produksi di vf-decklink** di bawah workspace `panic="abort"` → poison mutex = abort process; stringly `Result<_,String>` kehilangan tipe error. Rekom: typed error + handle poison.
- **[P2-BIN-DUPL] Engine binary duplikat `native/decklink/` ↔ `src-tauri/bin/`** tanpa CI freshness gate. Rekom: satu sumber + CI check.
- **[P2-DEV-PROD-MIX] dev/prod engine discovery campur** (`decklink.rs:20-23` `CARGO_MANIFEST_DIR/../../native/...` vs resolve engine runtime). Rekom: pisahkan.

### P3 — minor (diringkas)

- **[P3-FP] False positive terverifikasi** (JANGAN "diperbaiki"): `cli/ingest.py:170 all_tags_str` (guard `locals()` selalu False → dead branch, runtime-safe); `cdl_engine.py:372 np`×2 (string annotation, numpy lokal, tanpa `get_type_hints`); `cli/main.py:244,246,249` (dead code unreachable).
- **[P3-MEDIA-SVC] `api/media_services.py:126 verify_license_access()`** dead (tak punya caller), isinya NameError fail-open. Rekom: hapus atau mount.
- **[P3-DECKLINK-PATH] `_get_ffmpeg` fallback pakai `Path` tanpa import** (latent, PRO_BUILD only).
- **[P3-PRO-ALIAS] `pro=["decklink"]` pure alias** (Cargo.toml:25-26).
- **[P3-SHADER] vf-color `.metal` shader tak direferensikan** (`GradingPipeline.metal`, `LedCanvasMapper.metal`).
- **[P3-I18N] i18n 67 key tapi hanya 6 terpakai**.
- **[P3-PUPPETEER] puppeteer di dependencies + test tak di-wire ke CI** (test `tauriBridge.test.js` 8/8 lulus via `node --test`, tapi CI hanya `npm run build`).
- **[P3-WX] `api/routers/export.py`,`transcode.py` `raise Exception` polos** → 500 generik (pesan hilang).
- **[P3-LUTS] `pick_lut_dir` tidak persist (silent)**; `restore_factory_presets` 500.
- **[P3-FLATPAK] flatpak workflow stale** (`com.loaderflow.studio`, tak pernah fire di tag).
- **[P3-REPO-HYGIENE] Sampah untracked**: `sys` (6MB executable di root), `globtest/` (crate cargo test), submodule `native/decklink/libs/IXWebSocket` dirty, banyak `test_*.py`/`*.obj`/media stray di root, `__pycache__` root. Rekom: bersihkan/ignore; pisahkan scratch.
- **[P3-TOOLS-DEAD] `tools/qwen_agent/qwen_agent.py` (syntax py2 `exec`) + `tools/ws_monitor_LFPV.py` (syntax error baris 18)** — tak dibundel (resources hanya api/cli/ffmpeg/python-runtime) → dead. Rekom: hapus/arsip atau perbaiki.
- **[P3-OPCODE] opencode.yml checkout@v6 vs v4 + unpinned @latest action**; postinstall script target "LoaderFlow Studio/Pro.app" (productName=LoaderFlow); `rebuild_engine.sh` jalan 2× per build.
- **[P3-NAMESPACE] `cli/` tak punya `__init__.py` level atas** (namespace package) — inkonsisten dgn subpaket; risiko tabrakan namespace minor.
- **[P3-WARN] 6 compiler warning** (unused import/mut) di vf-decklink/vf-metadata; tanpa clippy.

[^1]: `api/metadata_io.py` mendefinisikan `save_metadata_atomic`; `observer_manager.py` mereferensikan `atomic_save_metadata` (nama salah) → ImportError bila dihidupkan.

---

## 4. Hasil verifikasi endpoint & bundling (diff)

### 4.1 Endpoint diff (param-aware)

- **Backend authoritative: 94 operasi** (dump OpenAPI live `/openapi.json` 200). Scan regex lama "119 route" = **overcount** (api_route GET+HEAD + duplikat).
- **Kandidat frontend literal yang TIDAK match backend** (klasifikasi final dari agen frontend):
  - `/api/preview` → **DEAD** (`handlePreview` tanpa pemanggil).
  - `/api/exit` → browser-fallback only (404 benign).
  - `/api/color/cdl/looks` → **TEST ONLY**.
  - `/api/decklink/grade` → **DEAD export** (FastAPI punya `/update_grade`).
  - `/api/metadata/save` → native OK / HTTP fallback 404.
  - `/api/metadata/load` (App.jsx:2593) → **TIDAK ADA di backend** (hanya `GET /api/metadata`) → P1-8.
  - `/api/status/` → **OK** (concat base + `{job_id}` cocok).
  - `/api/ingest/cancel/` → **OK** (concat base → match `/api/ingest/cancel/{job_id}`).
  - `/api/example`, `/api/upload` → test file only.
  - **Ekstra invoke tanpa command Rust:** `start_transcode` & `export_report` (DEAD exports). 31 command lainnya cocok dengan `generate_handler!`.
- **Rust → sidecar:** hanya `/api/status/1` ditemukan di lib.rs — tapi itu **KOMENTAR** (lib.rs:507) → false positive diff.
- **Route WS backend (terverifikasi):** `/ws/scopes`, `/ws/progress` (scopes.py:50,107, prefix kosong) + `/api/decklink/ws` (decklink_manager.py:1548, prefix `/api/decklink`, **hanya di-mount saat PRO_BUILD**) + `/ws/stream` observer (dead). **Rilis = CORE → `/api/decklink/ws` tak ter-mount.** `/api/decklink/ws` tidak masuk WS_READ allowlist → di mode demo/expired WS-nya kena gate.

### 4.2 License gate (verifikasi)

- `api/access_policy.py` + `license_gate.py`: allowlist konsisten (ALWAYS/READ_ONLY/DEMO_WRITE/WS_READ/EXPIRED_WRITE). **Tidak ada write-bocor di read-only.** WS ditolak pre-accept (close 4403); HTTP reject 403 `{detail,message}`. Cache status 2 dtk (risiko stale ≤2 dtk setelah aktivasi, minor).
- **`/api/status` polos → 403** (bukan 404): `fnmatch("/api/status", "/api/status/*")` gagal → tak masuk READ_ONLY. Route asli = `GET /api/status/{job_id}` (match → allowed di demo). **Bukan bug**, tapi health-check URL dari Rust harus pakai path yang match.

### 4.3 Bundling (verifikasi artefak nyata)

- **python-runtime: READY** — Python **3.12.16 nyata & berjalan** di DEB + AppImage; payload NSIS (7z) & DMG terverifikasi di listing. Kontrak sidecar (python-build-standalone pinned + static ffmpeg + engine committed) terpenuhi.
- **ffmpeg bundled: STATIK** (`readelf` tanpa NEEDED) → self-contained ✓ (jalan terlepas dari system libs).
- **Engine DEB: soname host-coupled** → P0-6.
- **Binary `loaderflow`:** NEEDED `libwebkit2gtk-4.1.so.0`, `libsoup-3.0`, `libjavascriptcoregtk-4.1` → **Depends alternatif `libwebkit2gtk-4.0-37` palsu di Ubuntu lama** (22.04 hanya punya 4.0) → app bisa gagal load di 22.04 meski apt sukses. (Satu kelas dengan P0-6; disarankan depends webkit sesuai soname nyata.)
- **DEB layout: BENAR** — `/usr/bin/loaderflow` + `/usr/lib/LoaderFlow/{api,cli,ffmpeg,native/decklink/decklink_output_engine}`; string `/usr/lib/LoaderFlow` ada di binary (fix `14bf26d0` ✓).
- **DEB control: duplikat depends** (webkit+gtk 2×) → P2-DEB-DEPENDS-DUP.

---

## 5. Konfigurasi & toolchain (verifikasi)

- `tauri.conf.json`: productName LoaderFlow, identifier com.loaderflow.app; `beforeBuildCommand` = `bash scripts/rebuild_engine.sh && cd frontend && npm run build` (cwd .. — **didukung schema + CI**, bukan temuan); `frontendDist ../frontend/dist` konsisten; devUrl 127.0.0.1:5173; assetProtocol scope sangat luas (semua drive A:–Z:, /run/media, /mnt, /home, /Volumes) — diterima untuk app desktop post-production, dicatat saja.
- `rust-toolchain.toml`: pin 1.96.0 konsisten (tapi CI pakai `dtolnay/rust-toolchain@stable` tanpa version input → pin implisit, P2-TOOLCHAIN-IMPLICIT).
- Workspace `Cargo.toml`: release profile `panic="abort"`, `lto=true`, `opt-level="s"`, `strip=true` → memperkuat P2-UNWRAP-PROD (panic=abort + unwrap = abort process).

---

## 6. NEED MANUAL CHECK (konsolidasi)

Hal yang **tidak bisa/ tidak sempat diverifikasi otomatis** — butuh manusia/mesin lain:

1. **Runtime DEB di Ubuntu 24.04/22.04 asli** — konfirmasi P0-6 (engine mati di noble) + webkit 4.1 vs 4.0 di 22.04. (Mesin audit = 26.04.)
2. **Apakah CORE frontend/experience user benar-benar mencapai permukaan DeckLink SDI output** — menentukan blast radius P0-6 (apakah affects semua user di noble atau hanya yang pakai DeckLink). (`App.jsx`/`FilePicker.jsx` referensi edition.)
3. **`cargo check -p loaderflow` penuh** — local timeout 600s (EXIT 124); semua 4 vf crate **clean (warnings saja)**, `loaderflow` mid-compile. Verifikasi via log CI.
4. **Perilaku engine saat bind 8765 gagal** (cpp:4930 — exit atau continue?) + double-spawn runtime di Pro build.
5. **Windows DLL resolution saat spawn** — engine.exe di `native/decklink/` vs `av*-63.dll` di bundle root; sidecar cwd=root_dir (lib.rs:358) kemungkinan menyelamatkannya via cwd search order → butuh test runtime Windows.
6. **Perilaku macOS window-close + `native_viewport.mm`** dengan hardware (IOSurface/CAMetalLayer/CVDisplayLink) — butuh macOS + hardware.
7. **Konflik port 8765 engine-vs-Rust di mac/linux** (Rust selalu bind duluan?) — runtime.
8. **`sf-engine-rs/build.rs` di fresh clone** (build.rs menunjuk folder git-ignored).
9. **Konsumen vf-color `.metal` shader** — pastikan tak ada yang load dari luar repo.
10. **Freshness engine binary ↔ source** — tanggal commit konsisten di revisi ini, tapi tanpa CI gate; rebuild-and-compare akan memastikannya.
11. **pyaaf2 di environment ship** — apakah `pip install -r requirements.txt` pernah gagal diam-diam di pyaaf2 (venv smoke 3.14 tak punya → kemungkinan install-fail diabaikan CI).
12. **Frekuensi write `catalog.py`** (hot path vs jarang) → urgensi race P1-5.
13. **Apakah `GET /api/metadata` yang selalu 500 benar-benar jalur utama frontend** untuk shoot list (mungkin frontend pakai `/api/project/tree`) — dampak user-presise.
14. **Sync job registry Rust↔Python** untuk `job_get_status` (ranah Rust) — apakah `POST /api/ingest` (proxy Python) membuat job yang terlihat `job_get_status` (Rust JobManager), atau polling FE-04 selalu 404.
15. **Audit unwrap/expect jalur produksi** filesystem.rs/metadata.rs/color.rs/videos.rs (jumlah mentah 31/27/16/12 termasuk test).
16. **NSIS shortcut WorkingDirectory** — default Tauri NSIS set working dir ke install dir (memperkuat P1-13); konfirmasi dgn installer nyata.
17. **34 `useEffect` App.jsx (9.5k baris)** — hanya spot-check; audit deps/stale-closure menyeluruh belum tuntas.
18. **Windows/macOS workflows** — hanya linux_build.yml dibaca detail baris-per-baris.
19. **pywebview & AppKit/pyobjc** (`cli/utils.py:65,452`) — truly guarded (try/except ImportError) atau crash di runtime? Tak ada di requirements.
20. **DMG depth** — terverifikasi di listing level saja (aarch64; extract di Mac).

---

## 7. Rekomendasi arsitektural (tema)

Prinsip: **perbaikan struktural, bukan tambal-sulam.**

1. **Kontrak writer metadata terpusat.** Semua penulis `metadata.json` WAJIB lewat `save_metadata_atomic` (locked) — satu seam, hilangkan race + lost-update + BlockingIOError yang ditelan. (P0-2, P1-5)
2. **Import header yang hidup + exception handler global + gate pyflakes di CI.** Kelas bug NameError (P0-1..5) muncul karena refactor ekstraksi meninggalkan import basi. Struktural: (a) perbaiki import, (b) exception handler global agar NameError ≠ 500 polos, (c) **CI gate pyflakes/ruff** agar regresi tertangkap sebelum rilis.
3. **Engine self-contained.** Static-link libav* ke DeckLink engine ATAU bundle `.so` + `RPATH=$ORIGIN`; nyatakan `Depends` sesuai soname nyata; CI smoke test di container `ubuntu:24.04`. (P0-6, webkit 4.1.)
4. **Pipeline rilis yang bisa memverifikasi & menyegarkan.** Publish step dengan `tag_name` eksplisit di dispatch; assert freshness aset vs HEAD; CI `tauri build` + post-bundle extraction check; CI feature matrix (`--features pro`). (P1-1, P1-2, P2-CI-NO-TAURI-BUILD.)
5. **Supervisor sidecar.** Loop restart + handshake retry berkala + status jujur. (P1-3)
6. **Ownership tunggal DeckLink.** Tegakkan satu pihak bind 8765 + pre-spawn probe sebelum spawn engine; hilangkan double control plane. (P1-14)
7. **Keputusan nasib crate orphan.** Jadikan member + CI, ATAU archive keluar `crates/`. (P1-4)
8. **Normalisasi error di seam transport.** `apiFetch` menormalkan semua rejections jadi `Error` ber-`.message`; helper `extractErrorMessage` tunggal; sertakan `statusText`/`detail` pada Response-like proxy. (P1-7)
9. **Gate UI dari edition/feature-flag.** Observer portal, DeckLink surface — sembunyikan UI bila backend tak ter-mount. (P1-6, P1-2)
10. **Path & bundling eksplisit.** `SetDllDirectory`/search path Windows; bundel `speedflow-native.exe`; path dinamis (hapus `C:\Users\anjay`/`/Users/rush`). (P1-13, P2-SPEEDFLOW-EXE)
11. **Wire test ke CI.** `node --test` frontend (8/8 lulus) + `cargo test` + pyflakes gate → CI menjadi verifier sungguhan, bukan sekadar build. (P3-PUPPETEER, P2-*)
12. **Hygiene repo.** Bersihkan sampah root (`sys`, `globtest/`, submodule dirty, `test_*.py` stray); single source of truth untuk depends/config. (P3-REPO-HYGIENE, P2-DEB-DEPENDS-DUP)

---

## 8. RINGKASAN EKSEKUTIF — 10 hal paling krusial untuk direview

1. **6 alur fitur inti sidecar mati via NameError (P0).** `GET /api/metadata`, `POST /api/tag`, merge multi-SSD, `delete_folder`, report HTML/PDF, CSV export **selalu 500**. Akar sama: refactor ekstraksi meninggalkan import header basi. **26 dari 51 undefined name = confirmed runtime bug** (17 latent, 8 false positive). Fix struktural: perbaiki import + exception handler global + **gate pyflakes di CI**.
2. **DeckLink engine mati di Ubuntu 24.04 (P0).** Engine terpaku soname ffmpeg `.62/.9/.60` tanpa RPATH; `Depends` DEB memberi alternatif `.60/.7/.58` yang terpenuhi apt tapi tak bisa dimuat binary → engine exit sebelum READY di noble (target Linux dominan). App tetap jalan; output SDI mati. Fix: static-link ffmpeg ATAU bundle `.so`+RPATH; CI smoke test `ubuntu:24.04`. **Blast radius (apakah CORE user terdampak) = NEED MANUAL CHECK.**
3. **Aset rilis v2.0.0 basi — fix `8e9347cb` tidak sampai ke user (P1).** Keempat platform tidak memuat import `save_metadata_atomic`; **DEB shipped terbukti masih punya bug NameError project.py** (verifikasi langsung). Root cause: "Create Release" di-gate `refs/tags/v*` → dispatch tak pernah refresh; tag run hanya Win+Mac; aset Linux di-upload manual. Fix: publish step dengan tag_name di dispatch + assert freshness.
4. **Pro tidak pernah dikompilasi di CI — semua artefak CORE (P1).** Tak ada `--features pro`; `npm run build:pro` hilang → `--pro` hard-fail; `vf-decklink` (2.598 LOC) tak pernah di-compile/test. Permukaan Pro rilis = build manual tak tervalidasi. Fix: CI feature matrix.
5. **Tidak ada supervisor sidecar (P1).** Crash pasca-handshake = semua API mati sampai restart app; handshake one-shot 25s → status permanen false. Fix: supervisor loop + handshake retry.
6. **3 crate orphan = 44% LOC `crates/` tak pernah compile (P1).** `sf-engine-rs`, `vf-camera-ffi`, `vf-capture` bukan workspace member, absen dari Cargo.lock, tak di-build/test CI; `sf-engine-rs/build.rs` bergantung folder git-ignored. Putuskan: jadikan member+CI atau archive.
7. **Race metadata.json + lost-update (P1).** `catalog.py` & `metadata.py` tulis tanpa `project_lock`; RMW read-tanpa-lock → lost-update vs SpeedFlow; `BlockingIOError` ditelan → save gagal diam-diam. Fix: semua writer lewat `save_metadata_atomic` (locked).
8. **Observer Portal hilang total tapi UI tetap aktif (P1).** `observer_manager` tidak di-mount (dead, lazy import-nya rusak) tapi tombol Observer tetap membuka modal → semua 404. Fix: gate UI dari edition, atau mount router.
9. **Windows: DLL rapuh + `speedflow-native.exe` tak dibundel (P1/P2).** DLL di app root, konsumen di subdirektori, tanpa `SetDllDirectory` → hanya jalan jika cwd=install dir; `speedflow-native.exe` hardcoded `C:\Users\anjay` → Quick CDL native gagal di Windows rilis.
10. **Kelas bug "undefined" + hygiene/CI gap (P1/P2/P3).** Banyak catch baca `err.message`/`res.statusText` tanpa fallback → dialog "undefined" saat sidecar mati (bug historis App.jsx:8241 sudah aman, tapi kelasnya hidup di jalur lain); polling tanpa batas; WS tanpa reconnect/4403; pyflakes 1834 finding tak di-gate; test frontend 8/8 lulus tapi tak di-wire ke CI; i18n 67 key cuma 6 terpakai; DEB depends duplikat; repo sampah (`sys` 6MB, `globtest/`, submodule dirty).

**Kesimpulan keseluruhan: v2.0.0 = PARTIAL.** App terinstal & jalan di semua platform (python-runtime nyata, ffmpeg static, layout DEB benar, license gate benar, bug "Error creating new project" diperbaiki). Namun **beberapa fitur inti mati/berisiko** (cluster NameError sidecar, DeckLink di noble, Observer, Pro surface) dan **pipeline rilis tidak dapat memverifikasi/menyegarkan artefak** (aset basi, Pro tak dikompilasi, CI tak `tauri build`). Prioritas review: poin 1–4 di atas.

---

## Appendix A — 51 undefined name (pyflakes, tree @ `8e9347cb`) + klasifikasi

Total pyflakes: **1834 finding**; **51 undefined name di 15 file**. Klasifikasi (agen api + cli): **26 CONFIRMED** (21 hard-500/silent, 5 silent-skip), **17 LATENT**, **8 FALSE POSITIVE**.

| Lokasi | Nama | Status |
|---|---|---|
| `api/routers/metadata.py:19` | `HTTPException` | CONFIRMED → GET /api/metadata 500 |
| `api/routers/metadata.py:23` | `cleanup_empty_quarantine` | CONFIRMED → GET /api/metadata 500 |
| `api/routers/metadata.py:309` | `project_lock`, `metadata_lock` | CONFIRMED → auto-persist tak pernah persist |
| `api/routers/metadata.py:310` | `export_json` | CONFIRMED |
| `api/routers/tag.py:87` | `save_metadata_atomic` | CONFIRMED → POST /api/tag 500 |
| `api/routers/project.py:205,213` | `inspect_project_for_merge`, `execute_project_merge` | CONFIRMED → merge mati |
| `api/routers/project.py:48,67,310` | `load_metadata_safe` | CONFIRMED → reingest/reindex 500 |
| `api/routers/project.py:114,358,450,586,622` | `json` | CONFIRMED → regenerate_stills/create_episode 500 |
| `api/routers/project.py:120` | `export_json` | CONFIRMED |
| `api/project_helpers.py:445` | `sys` | CONFIRMED → delete_folder 500 |
| `api/report_helpers.py:19,67,72` | `HTTPException` | CONFIRMED → report 500 |
| `api/report_helpers.py:21` | `load_metadata_safe` | CONFIRMED |
| `api/routers/reports.py:82` | `export_csv` | CONFIRMED → CSV 500 |
| `api/routers/reports.py:285,287` | `run_speedflow_launch`, `run_resolve` | CONFIRMED |
| `api/routers/clip.py:175,230,624` | `save_metadata_atomic` | CONFIRMED → thumbnail/marks/delete tak persist |
| `api/routers/system.py:308,320` | `get_licenses_path` | CONFIRMED → license text 500 |
| `api/routers/speedflow.py:28,33` | `HTTPException` | CONFIRMED → error path 500 (seharusnya 404/400) |
| `api/routers/luts.py:79,95,145` | `init_lut_directories` | CONFIRMED → restore_factory_presets 500 |
| `api/routers/luts.py:165,167` | `get_config`, `save_config` | CONFIRMED → pick_lut_dir silent |
| `api/decklink_manager.py:461,466,470,471,472` | `Path` | LATENT (PRO_BUILD only, `_get_ffmpeg` fallback) |
| `api/media_services.py:126` | `get_license_status` | DEAD (`verify_license_access` tanpa caller) |
| `cli/ingest.py:170` | `all_tags_str` | **FALSE POSITIVE** (guard `locals()` dead branch) |
| `cli/main.py:244,246` | `progress`, `main_task` | DEAD/unreachable (P2) |
| `cli/main.py:249` | `src` | DEAD/unreachable (P2) |
| `cli/color_engine/cdl_engine.py:372` | `np` ×2 | **FALSE POSITIVE** (string annotation) |

**Catatan fix `8e9347cb`:** `api/routers/project.py:11` kini `from api.metadata_io import save_metadata_atomic` (dipakai di 93/317/565) — **TAPI** file yang sama masih punya 10 undefined name lain, dan `clip.py` + `tag.py` (kelas bug sama) **belum** diperbaiki.

---

## Appendix B — referensi verifikasi

- Pyflakes fresh: `/tmp/pyflakes_fresh.txt` (1834); undefined list: `/tmp/audit_work/undefined_all.txt` (51).
- OpenAPI dump: `/tmp/openapi.json`, `/tmp/openapi_routes.txt` (94 operasi).
- Smoke venv: `/tmp/lf-smoke` (30 paket, `pip check` bersih, 26/26 modul import OK).
- DEB shipped: `/tmp/LoaderFlow_2.0.0_amd64.deb` (251 MB), ekstraksi `/tmp/lf_deb_x`.
- Laporan agen lengkap: `/tmp/audit_work/{api,tauri,cli,frontend,crates,buildci}.md`.
- CI runs terverifikasi ijo: 51587523207 (Build Linux App, `8e9347cb`, Create Release skipped), 51587524238 (CI, `8e9347cb`), 51579969477, 51584210811, 51573092361.

*Audit: read-only. Tidak ada perubahan file produksi, commit, atau full-build. Laporan ini satu-satunya output dokumen.*
# Handoff — 2026-12-08: LoaderFlow ke siap-produksi & SpeedFlow native

Sesi panjang, dua repo. Dokumen ini adalah estafet: baca ini dulu, lalu
`docs/PLAN_quickcdl_frontend_split.md` kalau melanjutkan pekerjaan frontend.

Aturan main repo: `AGENTS.md`. Untuk SpeedFlow: `PHILOSOPHY.md` dan
`docs/handoff-prompt.md`.

---

## 1. Di mana semuanya berada

### SpeedFlow (`/home/scanflow/SpeedFlow`, `main` tidak tersentuh)

Worktree terpisah: `/home/scanflow/.local/share/opencode/worktree/777a54/rebase-windows-port`
Branch: `rebase/windows-port`

```
3386606 test(editorial): port the branch's editorial tests, and fix what they find
d2c162c feat(viewport): publish the picture on POSIX, and show it on Linux
e5c6b1e port(linux): compile and run the native app on Linux
330e937 port(windows): finish the platform seams on top of main
7e84554 rebase(windows-port): feat/windows-port-wip onto main (squashed)
c946189 (main)
```

Terakhir diverifikasi: `cargo test -p speedflow-native` di Linux **279 passed /
0 failed / 20 ignored**; `cargo check --tests --target x86_64-pc-windows-msvc`
PASS; `make -C sf_engine abi-test` 643/643.

### LoaderFlow (`/run/media/scanflow/krupuk/loader_run`, working tree tidak disentuh)

Worktree kerja: `/tmp/opencode/lr-wt`
Branch: `lock/flow-metadata`, lalu `chore/production-prep` (di atasnya).

```
03725114 docs(frontend): the plan for splitting QuickCDLModal
8de912b0 refactor(api): the last 48 endpoints leave main.py
6c28a7d7 refactor(api): runtime state, web cache and media/report helpers
a6422a95 refactor(api): paths, metadata, tag and clip routers
ab963bae refactor(api): edition, metadata IO and the first two routers
ff806fc1 refactor(api): move the 39 request models out of main.py
bf734dac production-prep: one product, loopback API, real SpeedFlow timeline
ddd639a4 lock: honour .flow_metadata.lock/ around metadata.json writes
27e5b67d (branch asal: fix/cdl-web-proxy-playback)
```

Tidak ada yang di-push. Untuk membawa masuk:
`git merge lock/flow-metadata chore/production-prep` dari branch kerja lu,
atau cherry-pick sesuai kebutuhan.

---

## 2. Yang sudah selesai

### SpeedFlow
- `feat/windows-port-wip` di-rebase ke `main` (squash) dan diseleksi: fitur
  editorial (Quick CDL, scene spans, subclips, editorial summary) diport ke API
  main yang baru; platform Windows (viewport D3D11/DXGI, Win32 dialog, win stubs,
  tooling) ikut.
- `viewport_texture_linux.rs`: pembaca segment POSIX + upload texture wgpu;
  engine `viewport_out.cpp` sekarang punya publisher POSIX (header + tabel slot
  3 buffer) dan `selftest` viewport **PASS** di Linux.
- Perbaikan artefak merge: preprocessor `viewport_out.cpp`, resep `ar` Makefile,
  `-latomic` di `sf-engine-rs/build.rs`, fitur `x11/wayland` eframe.
- Test editorial branch diport; 3 langsung gagal dan menemukan 3 lubang nyata
  (save tidak menulis identitas subclip, `seek_frame` tanpa clamp Quick CDL,
  worker save async tidak di-poll).

### LoaderFlow
- **Lock lintas proses** `.flow_metadata.lock/` (protokol sama dengan
  `vf-metadata::ProjectLock`), dipasang di 3 jalur tulis metadata, plus
  `metadata_lock` jadi `RLock` (deadlock laten diperbaiki).
- **Satu produk**: `dit-vault/` dihapus; edisi selalu Studio; script Pro dan
  `build_appimage_pro.py` dihapus.
- **Build reproducible**: `.gitmodules` IXWebSocket
  (`https://github.com/machinezone/IXWebSocket` @ `85cd8869`); engine Linux
  terbukti dibangun setelah `git submodule update --init`.
- **SpeedFlow integration**: `export_speedflow_timeline()` menulis skema
  `.sfproj` asli (frame, mark in/out aturan `rough_cut.rs`, scene spans) ke
  `speedflow/timeline.sfproj` dan `speedflow/episodes/<Episode_N>/timeline.sfproj`;
  launch membuka folder project, bukan JSON.
- **Pecah `api/main.py`**: 8.183 → 630 baris, 0 endpoint tersisa, 19 router +
  10 modul bersama.

---

## 3. Yang terverifikasi dan yang tidak

**Terverifikasi di mesin ini (Linux):**
- SpeedFlow: Linux & Windows `cargo check`, suite Linux 279/279, engine
  `abi-test` 643/643 dan `selftest` viewport PASS.
- LoaderFlow: `cargo check --workspace` PASS (setelah engine + `frontend/dist`),
  `import api.main` PASS, `TestClient` routing PASS, `python api/main.py` sampai
  `Application startup complete`, frontend test 8/8, unittest lock 5/5,
  round-trip exporter timeline.

**Tidak bisa diverifikasi di sini (butuh macOS/Windows/DeckLink/layar):**
- Build & runtime macOS/Windows asli, hardware DeckLink, warna di layar.
- Perilaku UI modal Quick CDL (tidak ada sesi grafis di mesin ini).
- Uji 7 hari lapangan hanya membuktikan offload, metadata shoot list, dan PDF;
  Quick CDL, DeckLink, dan Observer belum teruji lapangan.

---

## 4. Cara mereproduksi lingkungan

```bash
# LoaderFlow worktree
cd /tmp/opencode/lr-wt

# venv python untuk cek import (sekali per mesin)
/tmp/opencode/lf-venv/bin/python -m py_compile api/main.py
LOADERFLOW_EDITION=STUDIO /tmp/opencode/lf-venv/bin/python -c "import api.main; print('OK')"

# engine + frontend dist sebelum cargo check
git submodule update --init native/decklink/libs/IXWebSocket
bash scripts/rebuild_engine.sh
(cd frontend && npm ci && PUPPETEER_SKIP_DOWNLOAD=1 npm run build)
CARGO_TARGET_DIR=/tmp/opencode/lf-target cargo check --workspace

# test frontend
node --test frontend/src/services/tauriBridge.test.js
```

```bash
# SpeedFlow worktree
cd /home/scanflow/.local/share/opencode/worktree/777a54/rebase-windows-port
make -C sf_engine abi-lib
CARGO_TARGET_DIR=/tmp/opencode/sf-target cargo test -p speedflow-native
CARGO_TARGET_DIR=/tmp/opencode/sf-target-win \
  cargo check -p speedflow-native --tests --target x86_64-pc-windows-msvc
```

Catatan lingkungan:
- Target `x86_64-pc-windows-msvc` sudah dipasang di toolchain ini.
- Mesin ini tidak punya symlink dev `libatomic.so`; pakai
  `LIBRARY_PATH=/tmp/opencode/atomic` (berisi symlink ke `libatomic.so.1`) untuk
  link Linux, atau `make ... CXX="clang++ -L/tmp/opencode/atomic"` untuk engine.
- `CARGO_TARGET_DIR` global mesin ini menunjuk `~/.cache/audioflow-target`;
  repo SpeedFlow sendiri punya `.cargo/config.toml` yang di branch sudah
  dikomentari.

---

## 5. Jebakan yang sudah memakan waktu (jangan terulang)

1. **Line number basi.** Parse AST sekali lalu menghapus beberapa rentang = potongan salah.
   Selalu parse ulang file sebelum setiap pemindahan.
2. **Dekorator ikut pindah.** `@atexit.register` tertinggal dan menempel ke fungsi berikutnya
   saat `_cleanup_power_guard` dipindah.
3. **`LoggerWriter` butuh `isatty()`.** `python api/main.py` crash di formatter uvicorn tanpa itu.
4. **`#![cfg(target_os = "macos")]` di modul viewport** membuat "portable half"-nya tidak
   pernah benar-benar portable.
5. **Gitlink tanpa `.gitmodules`** = clone bersih tidak punya header IXWebSocket.
6. **Auto-merge bisa menghasilkan kode rusak yang tidak konflik** (preprocessor
   `#elif` tanpa `#if`, `ar` tanpa nama archive). Build setelah merge, selalu.
7. **`extern crate objc` tanpa cfg** = build Linux gagal; sudah di-cfg di branch.

---

## 6. Antrean berikutnya, urut

1. **Frontend split QuickCDLModal** — ikuti `docs/PLAN_quickcdl_frontend_split.md`.
   Fase 0–6 sudah di-commit (helper → widget → section → tab via `GradeContext`
   → reference panel & transport → 71 hook domain); `QuickCDLModal.jsx`
   12.878 → **899 baris**. Gate tiap commit: `cd frontend && npm run build` +
   `node --test src/services/tauriBridge.test.js` (8/8). Urutan hook terjaga
   secara konstruksi; multiset hook identik dengan baseline Fase 5.
   Nama hook sudah dirapikan ke nama domain pendek (`8881c173`).
   **Wajib berikutnya sebelum rilis:** uji manual macOS (daftar §6 di
   `PLAN_quickcdl_frontend_split.md`), dan push branch
   `chore/production-prep` dari mesin yang punya kredensial GitHub.
2. **Test gate LoaderFlow**: CI yang benar-benar menjalankan `cargo test`,
   `node --test`, dan suite Python minimal untuk ingest/commit/export.
3. **Pin `requirements.txt`** dari lingkungan yang benar-benar dipakai.
4. **Repo hygiene**: filter history (465 MB tree, 2,3 GB `.git`), keluarkan SDK
   Blackmagic/Qt, media uji, dan artefak; hapus sisa `import atexit` ganda.
5. **Hardening lanjutan**: `tarfile.extractall(filter='data')`,
   `shell=True` dengan path dari request.
6. **Rotasi lisensi PRO** yang ter-commit (`user@loaderflow.com.lic`) dan
   pemisahan trial extender. Ini keputusan bisnis, bukan kode.
7. **Observer**: pin default baru (dibuat otomatis) perlu dites di UI nyata.

---

## 7. Satu kalimat

Backend LoaderFlow sudah dipecah dan produk disatukan; yang tersisa besar
adalah frontend (`QuickCDLModal.jsx`), test gate, dan kebersihan repo — semuanya
sudah punya peta dan urutan di dokumen ini.

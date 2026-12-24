# Rencana Fix Runtime Linux v2.0.0 — Hulu ke Hilir

> Dibuat: 2026-12-24 (sesi testing Linux DEB). Sumber kebenaran state: `STATUS.md`.
> Verifikasi selalu via CI (`linux_build.yml`), tanpa full-build lokal.

## Rantai Masalah & Root Cause

### [SELESAI] 1. "Error creating new project: undefined"
- Gejala: dialog error di Create New Project; semua API mati.
- Root cause: layout DEB — binary /usr/bin/loaderflow, resources /usr/lib/LoaderFlow. `resolve_project_root` walk-up dari exe dir gak nemu `api/main.py` → sidecar FastAPI gak spawn. Rust proxy throw string → frontend baca `e.message` = undefined.
- Fix: `14bf26d0` — tambah kandidat ../lib/LoaderFlow + /usr/lib/LoaderFlow di resolve_project_root, resolve_python, get_engine_candidates (vf-decklink); frontend surface pesan error asli.
- Verifikasi: CI run 51579969477 HIJAU; string /usr/lib/LoaderFlow confirmed di binary; release Linux asset di-refresh.

### [SELESAI] 2. TRIAL_EXPIRED di fresh install
- Root cause: BUKAN bug — jam demo per-mesin (signed + mirror 2 lokasi, anti-bypass). first_launch = 8 Des (pemakaian build lama/dev), 14 hari → expired 22 Des.
- Tindakan: hapus ~/.loaderflow/.registry + ~/.config/loaderflow/.demo_state → fresh 14 hari (verified: days_remaining 14).
- Follow-up opsional (UX): pesan expired tampil tanggal+sisa hari; opsi reset trial buat tester; tombol aktivasi dari dialog.

### [DITERAPAKAN DI SESI PENUTUPAN INI] 3. NameError: save_metadata_atomic is not defined
- Gejala: "Failed to initialize project: name 'save_metadata_atomic' is not defined" (screenshot 19:36).
- Root cause: api/routers/project.py pakai save_metadata_atomic (3 call-site) tapi TIDAK import. Sumber kanonik: api/metadata_io.py. Router lain (catalog.py, color.py, main.py) sudah import benar — cuma project.py bolong.
- Dampak: semua jalur create-project via project.py. Berpotential sama di Win/Mac kalau ada yang test create project di sana.
- Fix: tambah baris 'from api.metadata_io import save_metadata_atomic' — di-apply, di-commit, di-push + dispatch CI di sesi penutupan ini (cek git log untuk hash).
- Catatan: percobaan patch pertama gagal di assert yang salah tulis (TypeError), bukan di patch-nya sendiri; di-apply ulang dan diverifikasi.

## Checklist Hulu-ke-Hilir (sesi berikutnya)

1. Pantau hasil CI linux_build (commit fix import). Kalau HIJAU: download artifact → verifikasi (binary contains symbol, depends utuh, engine/python +x) → `gh release upload --clobber` AppImage + DEB ke Release v2.0.0.
2. User: reinstall DEB → retest **Create New Project** (harus sukses) + **DeckLink SDI**.
3. Update STATUS.md.

## Fix Hulu (pencegahan repeat bug sejenis)

- CI smoke import: tambah step `python -c "import api.main"` (runtime bundled/seeded) di linux_build.yml/ci.yml → nangkep kelas bug NameError/ImportError SEBELUM bundle. Ini satu-satunya pengaman otomatis buat kode Python yang sekarang gak ada test-nya di CI.
- Audit import seluruh router: cari semua nama yang dipakai tapi gak di-import (py_compile gak nangkep ini karena NameError runtime).

## Tech Debt Non-Blocking (pasca-rilis)

- Windows Authenticode; auto-updater; clippy (~103 `.unwrap()`); LICENSE/README; mac unsigned; dependabot (dit-vault stale); sync fix-chain workflow ke main; warning kosmetik drwx------ ffmpeg di AppDir.

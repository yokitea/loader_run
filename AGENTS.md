# AGENTS.md — kontrak kerja agen (Gemini / OpenCode di Mac & Win)

Kamu lagi kerja di mesin yang TIDAK punya lingkungan build lengkap. Aturan main:

## 1. Baca dulu, baru sentuh kode

1. `STATUS.md` — state proyek terkini (satu-satunya sumber kebenaran).
2. `ROADMAP.md` + `docs/archive/handoff_2026-12-15.md` — konteks terakhir.
3. `loaderflow_canonical_architecture.md` — arsitektur.
4. `.agents/AGENTS.md` — filosofi kerja: keyboard-first, check-before-fix, validate-before-execution. WAJIB dipatuhi.

## 2. CI = verifier, bukan build lokal

- JANGAN coba full-build app di lokal (decklink/native sering gagal di mesin baru).
- Alur benar: edit → commit di branch pendek → push → cek CI (`windows_build.yml` / `mac_build.yml` / `ci.yml`).
- Toolchain di-pin via `rust-toolchain.toml` (1.96). Kalau rustup nag, ikuti.

## 3. Git

- Branch kerja: turunan dari `release/v2.0.0`, nama `fix/…` atau `feat/…`.
- Conventional commits (`fix(scope): …`, `feat(scope): …`, `chore: …`).
- Jangan force-push ke `release/v2.0.0` / `main`.
- `main` = stable; `release/v2.0.0` = rilis aktif.

## 4. Folder yang JANGAN disentuh/commit

`apps/`, `native_decklink/`, `sf_engine/`, `dit-vault/` — copy stale SpeedFlow, sudah di-ignore. Engine kanonik ada di `crates/` (source: github.com/yokitea/SpeedFlow).

## 5. Docs

- State berubah → update `STATUS.md` (jangan bikin file handoff baru sembarangan).
- Handoff lama semua di `docs/archive/` — read-only, jangan update.
- Docs baru = `STATUS.md` / `docs/` saja; jangan numpuk `.md` di root.

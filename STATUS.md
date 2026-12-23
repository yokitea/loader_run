# LoaderFlow — STATUS (single source of truth)

> File ini WALI state proyek.更新 tiap kali state berubah (lihat AGENTS.md).
> Terakhir di-update: 2026-12-23 (sesi cleanup & tidying).

## Snapshot

- **Branch aktif:** `release/v2.0.0` (sync origin + beberapa commit lokal belum di-push).
- **Produk:** LoaderFlow **CORE** & **Pro**. Linux di-pause; prioritas **Mac & Windows** (buat dijual).
- **Toolchain:** di-pin **Rust 1.96** via `rust-toolchain.toml` (mesin lama masih 1.88 dan gagal compile).
- **Verifier:** JANGAN andalkan build lokal di mesin Mac/Win — pakai **CI**: `ci.yml`, `mac_build.yml`, `windows_build.yml`, `linux_flatpak.yml`. Push branch → CI yang jadi hakim.

## Engine (adopsi SpeedFlow)

- `crates/` (vf-metadata, vf-color, vf-decklink, vf-io + sf-engine-rs, vf-capture, vf-camera-ffi) **sudah di-track** di workspace — bug "fresh clone gak bisa build" sudah beres (commit 71ed75e9).
- Sumber kanonik engine: **github.com/yokitea/SpeedFlow** (`/home/scanflow/SpeedFlow`). Copy yang dipakai sekarang = snapshot **22 Okt 2026**; SpeedFlow versi terbaru **4 Des 2026** BELUM di-sync. Kalau mau engine fresh: re-sync dulu, jangan edit langsung di sini.

## State build

- Dev build Windows: OK (handoff 15-Des-2026, arsip di `docs/archive/`).
- 2 error release-build dari handoff 15-Des (duplikat enum `RgbaPremult`/`DpxIn`; `as_str` vs `as_str_owned`) — file `colorspace.rs` & `lut_pipeline.rs` **sudah tidak ada** pasca restrukturisasi 14-Des. Status error: **perlu verifikasi ulang via CI** (kemungkinan sudah hilang, belum terbukti).
- Repo sudah dinormalisasi LF (`.gitattributes`); semua branch lama merged sudah di-prune; histori historis di-tag: `archive/v1-stable`, `archive/backup-current-sep02`.

## Folder stale di root (JANGAN commit, sudah di-ignore)

`apps/`, `native_decklink/`, `sf_engine/`, `dit-vault/`, `build_sf_engine.bat`, `build_sf_engine2.bat` — copy kerja lama dari SpeedFlow.

## Next steps

1. Push `release/v2.0.0` → trigger CI mac/windows; verifikasi release build benar-benar green.
2. Kalau masih ada error release build → fix di branch pendek, merge ke `release/v2.0.0`.
3. Release build green di Mac + Win → tag **v2.0.0**.
4. (Opsional) re-sync engine dari SpeedFlow 4-Des, uji via CI sebelum adopsi.

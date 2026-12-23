# LoaderFlow — STATUS (single source of truth)

> File ini WALI state proyek. Update tiap kali state berubah (lihat AGENTS.md).
> Terakhir di-update: 2026-12-23 (sesi bundle fix + release pipeline mac/win).

## Snapshot

- **Branch aktif:** `release/v2.0.0` (sync origin).
- **Produk:** LoaderFlow **CORE** & **Pro**. Linux di-pause; prioritas **Mac & Windows** (buat dijual).
- **Toolchain:** di-pin **Rust 1.96** via `rust-toolchain.toml`.
- **Verifier:** CI (`ci.yml`, `mac_build.yml`, `windows_build.yml`). Jangan andalkan build lokal untuk validasi rilis.

## State rilis v2.0.0 (per 23-Des-2026, semua di `release/v2.0.0`)

| Item | Status |
|---|---|
| CI (push `e1f452d5` / `2f0ac3fd`) | ✅ green |
| Windows build `f3710b65` | ✅ green — installer **terverifikasi**: api/ (37 file), cli/ (47), python-runtime (5698 file, python.exe+dll+site-packages), ffmpeg/bin, DLL root, dan `native/decklink/decklink_output_engine.exe` (440 KB) di path benar |
| macOS build `2f0ac3fd` (arm64-only) | ⏳ run 51380410809 masih queued/running — tunggu hasil |
| Tag `v2.0.0` | ⏳ menunggu mac hijau → tag trigger auto-release (NSIS exe + DMG) |

### Fix yang sudah masuk (commit chain)

- `cc3194c7` bundle Python sidecar via Tauri resources (Win: embeddable zip+pip; Mac: python-build-standalone per-arch)
- `775f1713` bundle FFmpeg/ffprobe (Win: gyan.dev exe; Mac: ffmpeg-static + @ffprobe-installer)
- `6235d9ef` verify import `aaf2` (bukan `pyaaf2`)
- `42dd0f3a` resource patterns → directory-walk mode (fix GlobPathNotFound)
- `f3710b65` **fix engine path**: single-file resource map me-renaming exe jadi `native/decklink`; sekarang target eksplisit + `vf-decklink` cari `native/decklink` di bawah exe-dir/Resources (CWD-independent)
- `4197b98b` CI mac **arm64-only** (Intel = build lokal Hackintosh, lihat `docs/build_local_macos.md`)
- `01b680dd` jq 1.7 strict escape → karakter class `[.]`
- `e1f452d5` regex asset python-build-standalone: tambah segmen tanggal `[+][0-9]+-`
- `2f0ac3fd` curl retry (`--retry 5 --retry-all-errors`) untuk transient network failure (curl 56)

## Engine (adopsi SpeedFlow)

- `crates/` di-track di workspace; sumber kanonik **github.com/yokitea/SpeedFlow**. Copy sekarang = snapshot 22 Okt 2026; versi 4 Des 2026 belum di-sync (opsional).

## Folder stale di root (JANGAN commit, sudah di-ignore)

`apps/`, `native_decklink/`, `sf_engine/`, `dit-vault/`, `build_sf_engine*.bat`.

## Next steps

1. Tunggu mac build `2f0ac3fd` (run 51380410809) selesai.
2. Kalau hijau → verifikasi DMG (isi `native/decklink/decklink_output_engine`, python-runtime, ffmpeg) → **tag `v2.0.0`** di `release/v2.0.0` → auto-release (NSIS exe + DMG arm64).
3. Kalau merah → baca job log (`gh api repos/yokitea/loader_run/actions/jobs/$JID/logs`), fix di commit kecil.
4. Build Intel di Hackintosh: ikuti `docs/build_local_macos.md`.
5. Pasca-tag: update STATUS, lalu lanjut ke infrastruktur jualan (Gumroad/Apple; demo & website di repo terpisah).
6. Known gaps (non-blocking untuk tag): signing Windows/Apple, no auto-updater, clippy di CI, ~103 unwrap di src-tauri, LICENSE+README root, Cargo.toml "MIT OR Apache" ganjil utk komersial, frontend version 0.0.0.
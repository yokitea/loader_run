# LoaderFlow — STATUS (single source of truth)

> Rencana fix runtime Linux (hulu-ke-hilir): docs/fix_plan_linux_runtime_v2.0.0.md

> File ini WALI state proyek. Update tiap kali state berubah (lihat AGENTS.md).
> Terakhir di-update: 2026-12-24 (mac+win CI green, tag v2.0.0; linux CI green — AppImage+DEB).

## Snapshot

- **Branch aktif:** `release/v2.0.0` (sync origin).
- **Produk:** LoaderFlow **CORE** & **Pro**. Tiga platform aktif: **Mac, Windows, Linux** (AppImage + DEB).
- **Toolchain:** di-pin **Rust 1.96** via `rust-toolchain.toml`.
- **Verifier:** CI (`ci.yml`, `mac_build.yml`, `windows_build.yml`). Jangan andalkan build lokal untuk validasi rilis.

## State rilis v2.0.0 (per 24-Des-2026, semua di `release/v2.0.0`)

| Item | Status |
|---|---|
| CI Windows | ✅ green — installer **terverifikasi**: api/ (37 file), cli/ (47), python-runtime (5698 file), ffmpeg/bin, DLL root, `native/decklink/decklink_output_engine.exe` (440 KB) |
| CI macOS (arm64-only) | ✅ green `b063c1af` — bundle **terverifikasi**: engine universal `rwxr-xr-x`, python-runtime, ffmpeg+ffprobe arm64, api/ cli/, Info.plist 2.0.0 |
| CI Linux (x64) | ✅ green 8affada2 — runner ubuntu-26.04 (soname ffmpeg .62 match engine); AppImage self-contained terverifikasi (engine +x RUNPATH=$ORIGIN, libav .62 bundled, python3 +x, ffmpeg/ffprobe +x, api/cli) + DEB depends 8 (webkit/gtk/asound/appindicator + ffmpeg 4 alternatif) |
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

1. Tunggu mac build `2f0ac3fd` (run 51380410809) selesai.
2. Kalau hijau → verifikasi DMG (isi `native/decklink/decklink_output_engine`, python-runtime, ffmpeg) → **tag `v2.0.0`** di `release/v2.0.0` → auto-release (NSIS exe + DMG arm64).
3. Kalau merah → baca job log (`gh api repos/yokitea/loader_run/actions/jobs/$JID/logs`), fix di commit kecil.
4. Build Intel di Hackintosh: ikuti `docs/build_local_macos.md`.
5. Pasca-tag: update STATUS, lalu lanjut ke infrastruktur jualan (Gumroad/Apple; demo & website di repo terpisah).
6. Known gaps (non-blocking untuk tag): signing Windows/Apple, no auto-updater, clippy di CI, ~103 unwrap di src-tauri, LICENSE+README root, Cargo.toml "MIT OR Apache" ganjil utk komersial, frontend version 0.0.0.
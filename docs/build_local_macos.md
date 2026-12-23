# Build Lokal LoaderFlow di macOS (Hackintosh friendly)

> Untuk build macOS DI LUAR CI — mis. build Intel (x86_64) di Hackintosh,
> atau quick iteration tanpa nunggu antrean runner GitHub.
> CI tetap hakim untuk rilis: setelah build lokal OK, push -> cek CI.

## Prasyarat (sekali install)

```bash
xcode-select --install          # Xcode Command Line Tools
# Node 20+ (pakai nvm biar gampang ganti versi)
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
nvm install 20 && nvm use 20
# Rust — toolchain 1.96 otomatis kepakai via rust-toolchain.toml
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
```

## Langkah build (copy-paste, auto-detect arsitektur)

Jalankan dari root repo. Skrip di bawah otomatis pilih target sesuai mesin
(Intel Hackintosh -> `x86_64-apple-darwin`, Apple Silicon -> `aarch64-apple-darwin`):

```bash
set -euo pipefail
cd ~/path/ke/loader_run          # GANTI: lokasi repo

# 0) Deteksi arsitektur
if [ "$(uname -m)" = "arm64" ]; then
  T="aarch64-apple-darwin"; FA="arm64"; else T="x86_64-apple-darwin"; FA="x64"; fi
rustup target add "$T"

# 1) Dependencies
npm ci
npm ci --prefix frontend

# 2) Python sidecar (python-build-standalone, relocatable,自带 pip)
rm -rf src-tauri/python-runtime
URL=$(curl -sfL "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest" \
  | jq -r --arg t "$T" '.assets[].browser_download_url | select(test("cpython-3[.]12[.][0-9]+[+][0-9]+-" + $t + "-install_only[.]tar.gz$"))' \
  | head -1)
test -n "$URL"
curl -sfL "$URL" -o /tmp/py.tar.gz
tar -xzf /tmp/py.tar.gz -C src-tauri
mv src-tauri/python src-tauri/python-runtime
src-tauri/python-runtime/bin/python3 -m pip install --no-warn-script-location -r requirements.txt
src-tauri/python-runtime/bin/python3 -c "import uvicorn, fastapi, numpy, PIL, aaf2, rsa; print('python-runtime OK')"

# 3) FFmpeg/ffprobe
mkdir -p ffmpeg/bin
curl -sfL "https://github.com/eugeneware/ffmpeg-static/releases/latest/download/ffmpeg-darwin-$FA" -o ffmpeg/bin/ffmpeg
chmod +x ffmpeg/bin/ffmpeg
TB=$(curl -s "https://registry.npmjs.org/@ffprobe-installer/darwin-$FA" \
  | python3 -c "import json,sys;d=json.load(sys.stdin);v=d['dist-tags']['latest'];print(d['versions'][v]['dist']['tarball'])")
curl -sfL "$TB" -o /tmp/ffprobe.tgz
tar -xzf /tmp/ffprobe.tgz -C /tmp
cp /tmp/package/ffprobe ffmpeg/bin/ffprobe
chmod +x ffmpeg/bin/ffprobe
ffmpeg/bin/ffmpeg -version | head -1

# 4) Build (edition Studio via script npm; unsigned karena APPLE_* kosong)
npm run build -- --target "$T"
```

## Hasil

- DMG: `target/$T/release/bundle/dmg/*.dmg`
- APP: `target/$T/release/bundle/macos/*.app`

Jalankan tanpa install: `open "target/$T/release/bundle/macos/LoaderFlow.app"`

## Catatan

- **Unsigned**: tanpa Apple ID, app tidak dinotarize. Di mesin sendiri OK;
  di mesin lain mungkin perlu `xattr -dr com.apple.quarantine /Applications/LoaderFlow.app`.
- **Intel Hackintosh** build `x86_64-apple-darwin` (native) — jangan paksa
  `aarch64-apple-darwin` di Intel: python step-nya gak bisa eksekusi binary arm64.
- CI macOS sekarang **arm64-only** (`mac_build.yml`); Intel = urusan lokal ini.
- Jangan full-build di Linux box (decklink/native sering gagal) — CI yang verifikasi.
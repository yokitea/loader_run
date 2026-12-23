# Implementation Plan — Flatpak Distribution for Rocky Linux 9 (and other enterprise Linux)

Status: **PLAN ONLY — no code changes yet.**
Owner: LoaderFlow Studio (Tauri 2 + Rust core + Python/FastAPI sidecar + native DeckLink engine).

---

## 1. Problem statement

Rocky Linux 9 (RHEL 9 clone) is a target user platform, but the current Linux build is
**not runnable there**, for two independent reasons:

| # | Blocker | Detail |
|---|---------|--------|
| B1 | **glibc generation gap** | Current build host (Nobara/Fedora 44) has **glibc 2.43** + GCC 16. Rocky 9 has **glibc 2.34**. glibc is forward-ABI: a binary linked against 2.43 will not load on 2.34. AppImage does **not** bundle glibc, so it fails too. |
| B2 | **Tauri v2 needs webkit2gtk-4.1 + glib >= 2.70** | Rocky 9 ships webkit2gtk **4.0** (`webkit2gtk3`) and **glib 2.68**. `webkit2gtk4.1` is **not** in Rocky 9 / EPEL 9. Tauri v2's `soup3` crate pulls `gio >= 2.70`, so a **native build inside Rocky 9 also fails**. This is a known upstream limitation. |

Consequence: we cannot build on Rocky 9, and we cannot ship Fedora-built binaries to Rocky 9.
The `build_linux.sh` header that advertises "Rocky Linux 9" support (and prints a
`dnf install webkit2gtk4.1-devel` line) is **incorrect** and must be corrected.

## 2. Chosen approach: Flatpak

A Flatpak app runs against a **runtime** (`org.gnome.Platform`) that supplies glibc,
webkit2gtk-4.1, glib, GTK, and GStreamer. The app is compiled against the runtime's SDK,
so it never depends on the host's glibc/webkit. This is the officially supported way to
ship Tauri v2 to older enterprise distributions.

Why Flatpak over alternatives:

- **vs. native rpm/deb/AppImage**: cannot solve B1/B2 without shipping a newer glibc/webkit.
- **vs. downgrade to Tauri v1** (webkit2gtk-4.0, present on Rocky 9): large migration,
  loses v2 APIs, and does not help the engine/ffmpeg/glibc story.
- **vs. rebuild glib/gtk/webkit in a Rocky container**: fragile cascade, effectively
  maintaining a second distro. Rejected.

## 3. Current runtime assumptions that the Flatpak must satisfy

These are the hard constraints discovered from the code:

1. **Python sidecar launch** — `src-tauri/src/lib.rs`
   - `resolve_project_root()` needs a directory containing `api/main.py`.
   - `resolve_python()` prefers `LOADERFLOW_PYTHON` env, else `<exe_dir>/python-runtime/bin/python3`,
     else `root/.venv_linux/bin/python3`, else `python3` on PATH.
   - It then runs `python3 -m uvicorn api.main:app` with `cwd = root_dir`
     and env `LOADERFLOW_EDITION`.
2. **Native engine lookup** — `api/decklink_manager.py:get_engine_binary()` searches
   `<exe_dir>/native/decklink/decklink_output_engine`, then
   `<project>/native/decklink/decklink_output_engine`.
3. **ffmpeg/ffprobe lookup** — `api/config_manager.py` checks `<base>/ffmpeg/bin/ffmpeg`, etc.,
   then `shutil.which('ffmpeg')` (i.e. PATH).
4. **Engine link dependencies** — `native/decklink/Makefile` links, at build time, against
   system `libavformat/libavcodec/libswscale/libavutil` **and** the DeckLink SDK dispatch
   (`include_linux/DeckLinkAPIDispatch.cpp`, which at runtime resolves the host
   `libDeckLinkAPI.so` from the Desktop Video driver).
5. **WebKit/GStreamer env** — `package.json` sets `WEBKIT_FORCE_COMPOSITING_MODE=1`,
   `WEBKIT_GST_DMABUF_SINK_DISABLED=1`, and disables VA-API decoders via
   `GST_PLUGIN_FEATURE_RANK`. These must be set inside the sandbox too.
6. **Media access** — the frontend asset protocol scope allows arbitrary paths
   (`/media`, `/run/media`, `/mnt`, `/home`). A DIT tool reads AND writes media anywhere.

## 4. Target runtime and SDK

- Runtime: `org.gnome.Platform//50` (already installed locally; freedesktop 25.08 branch).
  WebKitGTK 2.48 → includes `requestVideoFrameCallback` (needed by the native
  reverse-preview path) and WebGL.
- SDK: `org.gnome.Sdk//50` (not yet installed).
- Extensions (branch `25.08`):
  - `org.freedesktop.Sdk.Extension.node20` (frontend build).
  - `org.freedesktop.Sdk.Extension.rust-stable` (Tauri/Rust build).
  - `org.freedesktop.Platform.ffmpeg-full//25.08` (FFmpeg libs for the native engine).
- The Python interpreter comes from the GNOME runtime; site-packages are bundled by us.

> Branch choice must be pinned to a runtime still receiving WebKit security updates.
> Confirm against https://flatpak.org/runtimes/ before freezing.

## 5. Proposed manifest layout

```
flatpak/
  com.loaderflow.studio.yml          # app manifest (this file is the source of truth)
  com.loaderflow.studio.metainfo.xml # optional AppStream metadata (nice-to-have)
  loaderflow.sh                      # runtime wrapper: sets env, execs the Tauri binary
  python-requirements.txt            # pinned mirror of repo requirements.txt (hashes)
  patches/
    decklink-makefile-flatpak.patch  # link against ffmpeg-full instead of system sonames
```

### 5.1 Manifest skeleton (draft)

```yaml
app-id: com.loaderflow.studio
runtime: org.gnome.Platform
runtime-version: '50'
sdk: org.gnome.Sdk
command: loaderflow.sh
sdk-extensions:
  - org.freedesktop.Sdk.Extension.node20
  - org.freedesktop.Sdk.Extension.rust-stable
finish-args:
  - --share=ipc
  - --socket=fallback-x11
  - --socket=wayland
  - --socket=pulseaudio
  - --device=dri                 # GPU for WebGL viewport
  - --device=all                 # DeckLink PCIe + raw device nodes
  - --filesystem=host            # DIT reads/writes media anywhere
  - --env=LOADERFLOW_ROOT=/app/share/loaderflow
  - --env=LOADERFLOW_PYTHON=/app/share/loaderflow/venv/bin/python3
  - --env=LOADERFLOW_EDITION=STUDIO
  - --env=WEBKIT_FORCE_COMPOSITING_MODE=1
  - --env=WEBKIT_GST_DMABUF_SINK_DISABLED=1
  - --env=GST_PLUGIN_FEATURE_RANK=vah264dec:NONE,vah265dec:NONE,vaav1dec:NONE,vavp8dec:NONE,vavp9dec:NONE,vampeg2dec:NONE,vulkanh264dec:NONE,vulkanh265dec:NONE,vadeinterlace:NONE,vacompositor:NONE
  - --env=GST_VAAPI_ALL_DRIVERS=0
modules:
  # 1. Native DeckLink engine  -> /app/share/loaderflow/native/decklink/
  # 2. Python venv             -> /app/share/loaderflow/venv/
  # 3. Python sources + ffmpeg -> /app/share/loaderflow/{api,...}, /app/bin/ffmpeg
  # 4. Frontend dist           -> build-time only (fed into Tauri build)
  # 5. Tauri/Rust binary       -> /app/bin/loaderflow-studio
```

### 5.2 Module breakdown

**M1 — Native engine**
- Apply `decklink-makefile-flatpak.patch` so the Makefile links against the
  `ffmpeg-full` extension prefix instead of hardcoded `/usr/lib64/libavformat.so.62`.
- Build with `ORG_GNOME_PLATFORM`-provided toolchain; install the binary to
  `/app/share/loaderflow/native/decklink/decklink_output_engine`.
- Decide the DeckLink dispatch strategy (see §6).

**M2 — Python environment**
- Create `/app/share/loaderflow/venv` from the runtime's `python3` (`python3 -m venv`).
- `pip install --require-hashes -r python-requirements.txt`.
- Verify `python3 -m uvicorn` resolves inside the venv (uvicorn installed there).

**M3 — Python sources + ffmpeg**
- Install `api/` to `/app/share/loaderflow/api/` (so `resolve_project_root()` finds
  `api/main.py` via `LOADERFLOW_ROOT`).
- Bundle `ffmpeg` and `ffprobe` statically into `/app/bin` (PATH is `/app/bin`),
  so `config_manager.get_*_path()` finds them via `shutil.which`.

**M4 — Frontend**
- `npm ci && npm run build` using the node20 extension; output feeds M5's Tauri build
  (`frontendDist: ../frontend/dist`).

**M5 — Tauri/Rust binary**
- `cargo build --release` with the rust-stable extension; `tauri build` produces
  `loaderflow-studio`; install to `/app/bin`.
- Tauri's `externalBin` (the engine) will also be staged; we keep M1's copy as the
  canonical one used by `get_engine_binary()`.

## 6. Open design decisions (need a call before coding)

1. **DeckLink library inside the sandbox**
   `DeckLinkAPIDispatch.cpp` `dlopen`s the host `libDeckLinkAPI.so` from the Desktop Video
   driver. Inside Flatpak, host `/usr/lib` is not visible.
   - Option A: bundle `libDeckLinkAPI.so` from the SDK into `/app/lib` + rpath.
     Question: redistribution license of the Blackmagic SDK lib.
   - Option B: require the host driver and expose it read-only (e.g. `--filesystem=host-os`
     or a narrower bind). Less clean, may still need device nodes.
   - Option C: keep the engine as an **unbundled** host dependency for SDI and provide
     a "no-SDI" preview-only path inside the sandbox (relates to the earlier Option B
     engine-frame-streaming work). Larger scope.
   **Recommendation: prototype A; fall back to B if license forbids.**

2. **ffmpeg strategy**: static `ffmpeg`/`ffprobe` in `/app/bin` (simple, matches
   `shutil.which`) vs. relying on `ffmpeg-full` extension CLI. Static is preferred for
   deterministic behavior; only the **engine's libav\*** linkage must use `ffmpeg-full`.

3. **Python version**: runtime python (GNOME 50 → 3.13). Repo `requirements.txt` targets
   >= 3.9; verify every wheel (numpy, Pillow, pyaaf2, fpdf2, fastapi, uvicorn, xxhash,
   pydantic, websockets, rsa) has a cp312 manylinux wheel. Pin with hashes.

4. **`--device=all` vs narrower**: required for DeckLink, but broad. Acceptable for a
   professional DIT tool; document it. If a narrower rule works, prefer it.

5. **`--filesystem=host` vs `home` + `removable`**: DIT workflows may touch `/mnt`,
   `/run/media`, network mounts. `host` is the pragmatic choice; document the tradeoff.

## 7. Code/config changes required (outside the manifest)

These are small, deliberate, non-hacky changes — no change to playback logic:

1. **Env override already exists**: `LOADERFLOW_ROOT` / `LOADERFLOW_PYTHON` are already
   supported by `resolve_project_root()`/`resolve_python()`. No Rust change needed.
2. **`get_engine_binary()`**: confirm `/app/share/loaderflow/native/decklink/...` is reachable
   from the running binary. If `sys.executable` is the venv python at
   `/app/share/loaderflow/venv/bin/python3`, then `exe_dir = .../venv/bin` and the search
   paths (`../native/decklink`) will **not** match. Either:
   - add `/app/share/loaderflow/native/decklink` as an explicit candidate, or
   - set a new `LOADERFLOW_ENGINE` env override.
   Prefer an explicit env override (minimal, testable).
3. **`config_manager.get_ffmpeg_path()`**: already falls back to PATH → `/app/bin/ffmpeg`.
   Optionally add a `LOADERFLOW_FFMPEG` override for symmetry.
4. **`build_linux.sh`**: fix the misleading Rocky 9 claim; point users to the Flatpak
   bundle instead. Keep native rpm/deb for Fedora/Ubuntu only.
5. **CI**: add a Flatpak build job (e.g. `flathub/flatpak-builder` action or a Rocky 9
   container running `flatpak-builder`). Cannot use Fedora/native runners for the rpm step.

## 8. Verification / acceptance tests

Run all of these on a **clean Rocky Linux 9 VM** (the actual target), with the host
Desktop Video driver installed:

1. `flatpak install ./LoaderFlow_Studio.flatpak` then launch from the app menu.
2. App window opens (WebKitGTK 4.1 from runtime, no host webkit needed).
3. Backend handshake: `get_backend_status()` returns running; `api/main.py` resolves
   from `/app/share/loaderflow`.
4. ffmpeg/ffprobe resolve and transcode a proxy file.
5. WebGL viewport renders; JKL (incl. reverse) works as on the dev machine.
6. DeckLink ON: engine starts, SDI output present on the Quad 2; SDI OFF: preview works.
7. Media read/write at `/mnt`, `/run/media`, `/home` (asset protocol + checksums).
8. No dependency on host glibc/webkit: confirm with `ldd` inside the sandbox and by
   running on a minimal Rocky 9 install.

Also verify the **same bundle** still runs on Fedora/Nobara/Ubuntu (Flatpak portability).

### 8.1 Rocky Linux 9 — step-by-step (prebuilt bundle)

Create the transferable bundle on the build host:

```bash
flatpak build-bundle --arch=x86_64 ~/.local/share/flatpak/repo \
    LoaderFlow-Studio-x86_64.flatpak com.loaderflow.studio master
```

On the Rocky 9 target:

```bash
# 1. Flatpak + Flathub (Rocky 9 stock Flatpak is fine).
sudo dnf install -y flatpak
flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo

# 2. Runtime the app is built against (not contained in the bundle).
flatpak install -y flathub org.gnome.Platform//50

# 3. Blackmagic Desktop Video (kernel module + userspace API). Reboot if asked.
#    Verify the paths the manifest's symlink shim expects:
ls -l /usr/lib64/libDeckLinkAPI.so /usr/lib64/libDeckLinkPreviewAPI.so
ls -l /usr/lib64/blackmagic/DesktopVideo/libc++.so.1 \
      /usr/lib64/blackmagic/DesktopVideo/libc++abi.so.1
# If Desktop Video landed in /usr/lib (not /usr/lib64), update the four ln -sf
# targets in flatpak/com.loaderflow.studio.yml and rebuild.

# 4. Install and run our app (bundle carries the app only, all deps are in the runtime).
flatpak install --user -y ./LoaderFlow-Studio-x86_64.flatpak
flatpak run com.loaderflow.studio
```

Acceptance checks on Rocky 9 (each must pass):

```bash
# Backend + interpreter are ours (runtime python, not Rocky's python3).
flatpak run --command=/app/share/loaderflow/venv/bin/python3 com.loaderflow.studio \
    -c "import sys; print(sys.version)"

# Static ffmpeg resolves from the bundle, not the runtime's codec-limited one.
flatpak run --command=/app/share/loaderflow/venv/bin/python3 com.loaderflow.studio \
    -c "import sys; sys.path.insert(0,'/app/share/loaderflow'); from api.config_manager import get_ffmpeg_path, get_ffprobe_path; print(get_ffmpeg_path(), get_ffprobe_path())"
# expect: /app/share/loaderflow/ffmpeg/bin/ffmpeg .../ffprobe

# DeckLink enumeration from inside the sandbox (needs Desktop Video + card).
flatpak run --command=/app/share/loaderflow/native/decklink/decklink_output_engine \
    com.loaderflow.studio --list

# 2s color bars to output 0 (safe, self-terminating).
flatpak run --command=/app/share/loaderflow/native/decklink/decklink_output_engine \
    com.loaderflow.studio --test 0 1080p25
# expect: {"status": "ok", "device": 0, "mode": "1080p25"}
```

Then in the GUI: load a clip, confirm SDI OFF preview + JKL (incl. reverse), toggle SDI ON
and confirm output on the Quad. Also confirm the app is independent of host webkit/glibc
(`ldd` inside the sandbox shows `/usr/lib/x86_64-linux-gnu/...`, not Rocky's `/lib64`).

## 9. Milestones

- **M0** — Freeze runtime branch + resolve §6 open decisions (esp. DeckLink lib license).
- **M1** — Manifest builds the Tauri binary + Python sidecar + frontend (no DeckLink yet);
  app launches and backend runs. *First demoable Flatpak.*
- **M2** — Bundle ffmpeg/ffprobe; verify proxy transcode.
- **M3** — Link/build native engine against `ffmpeg-full`; verify SDI ON/OFF on Rocky 9.
- **M4** — Fix `build_linux.sh` messaging + add CI job; produce signed `.flatpak`.
- **M5** — Write user install docs (Flathub vs. self-hosted `.flatpak` + driver prereq).

## 10. Risks / unknowns

- **DeckLink SDK redistribution** (blocks bundling; see §6.1).
- **Blackmagic Desktop Video on Rocky 9**: the host driver must work with kernel 5.14
  (DKMS). Must be validated on the target VM/hardware; not a Flatpak concern but a
  deployment prerequisite.
- **ffmpeg-full ABI**: engine must link the extension's libav\* at the exact branch
  matching the runtime; mismatched sonames break startup.
- **GStreamer codecs**: WebKit media decoding inside the sandbox needs `gst-libav` /
  `gst-plugins-*` from the runtime; verify H.264/H.265/ProRes proxy playback.
- **Runtime EOL**: pinning `//46` means tracking GNOME runtime updates for WebKit CVEs.

## 11. Explicit non-goals

- No changes to reverse-playback/seek logic (SDI OFF blank-frame tradeoff stays as-is).
- No migration away from Tauri v2.
- No removal of the native rpm/deb/AppImage targets (they remain for Fedora/Ubuntu).

## 12. As-built notes (supersedes the drafts above)

Status at time of writing: **M1 ✅, M2 ✅, M3 core ✅, M3 hardware-verified ✅, M4 ✅**
(verified on the Fedora build host AND on physical Rocky Linux 9.8 with 2× DeckLink
Quad 2, 2026-09-22). Key deviations from the draft:

- **Module layout.** Four modules: `ffmpeg` (static archive), `decklink-engine`, and a
  single `loaderflow` module that builds frontend + Rust + Python venv + sources. The
  engine is a *separate* module so iterating on it does not invalidate the slow
  Rust/LTO cache of `loaderflow`. The engine module does **not** run the Makefile `all`
  target (which copies into `src-tauri/bin`); it builds the bare target and installs it.
- **FFmpeg for the engine — no `ffmpeg-full` extension needed.** The GNOME **SDK** already
  ships FFmpeg dev headers + `libavformat.so` (61.7.100) and the **runtime** ships
  `libavformat.so.61` / `libavcodec.so.61`. The Makefile's `/usr/lib/x86_64-linux-gnu/...`
  wildcards match these, so the engine links `libav*.so.61` and runs against the runtime.
  (The runtime's `/usr/bin/ffmpeg` is codec-limited, so the static CLI from M2 is used for
  transcodes; `api/config_manager.py` prefers `<app>/ffmpeg/bin`, so we install there.)
- **DeckLink library strategy — host, not bundled (§6.1 resolved).** Flatpak **rejects**
  sharing `/usr` paths (`Path "/usr" is reserved by Flatpak`), so `--filesystem=/usr/lib64/...`
  cannot work. Solution: `--filesystem=host-os` (host `/usr` read-only at `/run/host/usr`)
  plus a symlink shim in `/app/lib/decklink` (on `LD_LIBRARY_PATH`) pointing at
  `/run/host/usr/lib64/libDeckLinkAPI.so`, `libDeckLinkPreviewAPI.so`, and the two libc++
  libs in `/run/host/usr/lib64/blackmagic/DesktopVideo/`. **Do not** shim `libgcc_s.so.1`
  (host copy is older; runtime `libhwy.so.1` needs `GCC_13.0.0`). Nothing proprietary is
  redistributed — symlinks only; the host Desktop Video install remains a prerequisite.
- **Engine build fix.** `libixwebsocket_linux.a` is non-PIC; the SDK toolchain defaults to
  PIE. Added `-no-pie` to the Linux `LDFLAGS` in `native/decklink/Makefile`.
- **`LOADERFLOW_ENGINE` override not required.** `get_engine_binary()`'s project-base
  candidate resolves to `/app/share/loaderflow/native/decklink/decklink_output_engine`
  (confirmed inside the sandbox), so no code change was needed. The prebuilt engine in
  `src-tauri/bin` remains only to satisfy `tauri-build`'s `externalBin` step.
- **`config.json` is safe.** `get_app_dir()` is `~/.loaderflow` (i.e. the writable
  `~/.var/app/com.loaderflow.studio/...` home), not the read-only `/app`.
- **Sandbox facts.** Separate network namespace (isolated loopback, no internet unless
  `--share=network` is added to finish-args); `/tmp` is private; host media is reachable
  via `--filesystem=host`; `/dev/blackmagic/io0..io7` reachable via `--device=all`.
- **Verified so far:** static `ffmpeg`/`ffprobe` 7.0.2 resolve and transcode a host clip;
  engine `--list` returns all 8 DeckLink Quad outputs inside the sandbox; backend resolves
  the engine path; **§8 acceptance passed on physical Rocky 9.8** (host driver
  `Desktop Video 15.2a1` + DKMS on kernel 5.14.0-687.38.1):
  - `/dev/blackmagic/io0..io7` present, 2× DeckLink Quad 2 enumerated from the sandbox;
  - `engine --test 0 1080p25` → `{"status": "ok", "device": 0, "mode": "1080p25"}`
    (2 s color bars actually output on SDI);
  - **End-to-end live stream (2026-09-22):** `POST /api/decklink/start`
    (`video_path=proxy_web.mp4`, dev 0, 1080p25) → `{"status":"active",
    "mode":"ffmpeg_native"}`; `/api/decklink/status` → `is_streaming:true`,
    `is_sdi_active:true`; engine log shows `Initial frame decoded and rendered to
    SDI output at t=0s` + `Scheduled SDI Output ACTIVE … (1080p25 1920x1080)`;
    WS preview (same frames as SDI, `PrepareWsFrame` per output slot) counted
    **101 frames / 4 s ≈ 25.2 fps** — exactly the 1080p25 output rate.
  Repeatable harnesses (run inside the sandbox via `flatpak run --command=sh`):
  `scripts/sdi_stream_test.sh` (full API path) and `scripts/sdi_frame_proof.sh`
  (engine-direct + WS frame count = SDI frame count).
  Provider sign off: `flatpak/setup_decklink_rocky9.sh` installs & verifies the host
  driver automatically (auto-extract tarball, kernel-devel-$(uname -r) for DKMS).
- Minor cosmetic blemish (not a bug, do not chase): `/api/decklink/start` reports
  `"sdi_enabled": false` even when hardware output is live — the flag only turns true
  if the engine prints a `SDI Hardware Output ENABLED` banner that no longer exists in
  the engine source. `/api/decklink/status`'s `is_sdi_active` is the authoritative field.
- **Visual SDI confirm (2026-09-22, project `PL_Percobaan_Linux`, dev 0):** the user
  confirmed the clip appears on the SDI monitor while the GUI drives the live backend
  (`flatpak enter` → `/api/decklink/start`), RED `.R3D` clips included (via their H.264
  `.mov` proxies). M3 visual sign-off complete.
- **RED transcoder loop on Linux — fixed** (commit `4e4d0e1f`, FIXPLAN §L2): the GUI
  repeatedly POSTed `/api/transcode_single` for `.R3D` masters (~2 s cadence, "maksa
  render proxy terus") because the shipped `red_transcoder` is a **macOS Mach-O** binary
  that can never run on Linux (`Exec format error`). Fixes: platform validation +
  memoized `RedTranscoderUnavailable` in `red_wrapper.py`; clean catch in the `cli/transcoder.py`
  R3D branch (+ `LD_LIBRARY_PATH` instead of `DYLD_LIBRARY_PATH`); `config_manager.py`
  only copies a platform-runnable bundled transcoder; `handleAutoProxyFallback()` terminal
  gate (`proxyGenFailed`) so a failed auto-proxy never auto-retries; flatpak manifest skips
  the Mach-O `red_transcoder` + `red_transcoder.exe` from the Linux bundle. Backend fixes
  verified inside the sandbox venv; frontend gate requires a bundle rebuild to take effect
  (frontend is embedded in the Tauri binary). Linux RED raw decode stays unavailable until a
  `red_transcoder` is built from `red_transcoder.cpp` against the RED R3D Linux SDK — the app
  now falls back cleanly to the existing proxy instead of spinning.
- **Native RAW decode — RED / ARRI / BRAW on Linux (2026-09-22).** The engine binaries
  are now native Linux ELF builds deployed to `~/.loaderflow/engines/{red,arri,braw}/`
  with their SDK shared libs alongside (RED R3D `.so` set; Blackmagic RAW 5.1
  `libBlackmagicRawAPI.so` + decoders + libc++; ARRI `lib/` with soname symlinks —
  recreated on xfs because the git worktree lives on exFAT, which drops tar symlinks).
  Verified end-to-end through the installed backend inside the sandbox venv:
  `transcode_video(..., quality="proxy")` → True with output files for a `.R3D` (6K,
  29.6 MB), an ALEXA 35 ARRIRAW `.mxf` (101 MB), and a `.braw` clip (81 MB). One
  Flatpak-specific gotcha: the app env exports `LD_LIBRARY_PATH=/app/lib/decklink`,
  whose libc++ lacks `std::bad_optional_access` symbols the BRAW SDK needs, so
  `braw_wrapper.get_braw_spawn_env()` preloads the SDK's own `libc++.so.1`
  (`LD_PRELOAD`, engine dir first) at every `braw_transcoder` spawn. Repo Makefiles
  gained `make linux` targets for red/braw; the tracked `red_transcoder`/
  `braw_transcoder` are now the Linux ELF builds; wrapper + `config_manager` engine-path
  platform validation mirrors `red_wrapper._validate_platform_binary`; the flatpak
  manifest skips the `.exe` artifacts (engines + SDK libs are deployed at runtime, not
  bundled). See FIXPLAN §L2 "Penyelesaian raw decode Linux".
- Remaining known nits: none outstanding (the `SyntaxWarning: invalid escape sequence '\.'`
  at the old `api/main.py:458` is already fixed — `resolve_dest_path()` now uses a raw
  docstring; `py_compile` on `api/*.py` + `cli/*.py` is warning-free).
  M4 messaging fix landed in commit `ce909344` (`build_linux.sh --flatpak`, Rocky 9 docs,
  `linux_flatpak.yml` CI, DeckLink host helper).

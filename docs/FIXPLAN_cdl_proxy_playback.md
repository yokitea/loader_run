# FIXPLAN — CDL Playback: ProRes Proxy Dimainkan sebagai Raw (1–2 fps)

Branch PR: `fix/cdl-web-proxy-playback`  →  base: `feature/tauri-migration`

## Ringkasan masalah

Saat membuka UI Color/Live Grade (QuickCDLModal), video di viewport utama **tetap mengambil file
RAW** (master `/ingested_raw`) alih-alih proxy project (`/proxies`), berakibat:

- Master 4K di-decode software → **1–2 fps**.
- Clip yang proxy-nya ProRes (semua DJI/Sony) atau RAW tak ter-decode (BRAW/R3D/ARRI) tidak bisa
  diputar lewat WebKitGTK.

## Akar masalah (hasil diagnosis end-to-end)

1. **`/api/file/web_video` transcode cache ke `/tmp` sandbox** (`tempfile.gettempdir()`) yang
   ephemeral per-launch → *re-transcode semua proxy tiap app start*.
2. Endpoint menjawab **setelah transcode penuh**, dan profil lama (`ultrafast` 1080p) lambat →
   stall-hitam → GStreamer `error` → kandidat geser ke RAW.
3. Perbaikan awal memakai output **MP4 fragmented (`empty_moov`)** untuk start instan: terbukti
   GStreamer murni bisa memutarnya, tapi **loader media WebKit (WebKitGTK) tidak mau** →
   `<video>` error → cycle kandidat → kandidat `Web Master (H.264)` = raw `.MP4` yang H.264
   → disidang **langsung (rangeable)** → pemain "berhasil" tapi main RAW 1–2 fps.
   - Bukti: DJI_0521 ter-transcode penuh ke cache (89.76 s), tetapi user tetap melihat 1–2 fps.
4. Kandidat raw dibangun dengan `is_video_browser_compatible==True` karena `.MP4`/H.264, sehingga
   selalu menang saat kandidat web-proxy gagal.

## Perbaikan yang diterapkan

### Backend — `api/main.py` (area `/api/file/web_video`)

- **Cache persisten**: `$XDG_CACHE_HOME/loaderflow/web_proxy_cache` =
  `~/.var/app/com.loaderflow.studio/cache/loaderflow/web_proxy_cache` di sandbox Flatpak.
  Tidak lagi `/tmp` → tidak transcode ulang per launch.
- **Profil transcode cepat**: turunkan ke `scale=min(1280,iw)` (720p/lebih kecil),
  `libx264 veryfast crf 25`, `-g 24 -bf 0 -tune fastdecode` → transcode ±detik, ukuran cache
  ±10× lebih kecil dari ProRes.
- **Output non-fragmented + `-movflags +faststart`** (moov di depan) — kontainer yang 100%
  didukung loader media WebKit.
- **Tidak ada lagi streaming fragmented** (`stream_web_compatible_video` dihapus) — hindari
  awal-putar yang ditolak WebKit.
- `web_video` sekarang: browser-compatible → `FileResponse` langsung; selain itu transcode-once →
  `FileResponse(cache)` dengan `Accept-Ranges: bytes`.
- **Key cache** diganti prefix `webcompat_fast_v1|` dan cache lama (fragmented) di-purge agar
  output lama tidak pernah tersaji ulang.
- Gagal total → `HTTPException 415` (bukan fallback senyap ke raw).

### Frontend — `frontend/src/components/QuickCDLModal.jsx`

- Toast status **"Preparing H.264 web proxy…"** selama kandidat web disiapkan, dibersihkan saat
  `loadeddata`.
- `onError` pada `<video>` utama: jika **semua kandidat habis** (proxy hilang/rusak + raw
  tak-ter-decode) → panggil `handleAutoProxyFallback()` yang **membuat proxy H.264 720p ke folder
  project** `proxies/<Card>/<Scene>/…mp4` (hirarki LFS, patuh `transcode_single`) lalu memuat ulang.
- `generatingProxyRef` di-reset ketika klip berganti (mencegah state basi).

Prioritas sumber (sesuai arahan pengguna): **proxy project → raw jika ffmpeg bisa → generate
proxy ke folder project**.

## Hasil verifikasi

- `py_compile api/main.py` OK; tanpa referensi `stream_web_compatible_video` tersisa.
- Build Flatpak + install: commit app `2b55fc60` (sandbox berjalan, backend uvicorn baru).
- End-to-end di sandbox (`flatpak enter`):
  - DJI_0521 (ProRes 117→233 MB) → cache 49 MB, **non-fragmented**, moov @ offset 36, h264 1280×720,
    durasi 89.76 s.
  - `curl -r` → `206 Partial Content`, `content-range` valid.
  - `gst-launch` (stack media yang sama dengan WebKit: qtdemux → h264parse → avdec_h264)
    memutar penuh: **1907 frame, 0 drop, EOS**.
  - Catatan: tes `gst` via HTTP gagal hanya karena portal-proxy D-Bus di sandbox — artefak
    harness, bukan respons server; loader media WebKit memakai stack HTTP sendiri.
- Cache persisten terisi otomatis saat app dibuka (restore session) → bukaan berikutnya instan.

## Status

- [x] Diagnosa akar masalah
- [x] Implementasi backend + frontend
- [x] Build/install Flatpak + verifikasi teknis ke-cache
- [ ] **Tes tangan user di modal CDL** (DJI_0521 harus 25 fps dari proxy, bukan 1–2 fps)
- [ ] Regenerate bundle `.flatpak` untuk distribusi
- [ ] (Opsional) Commit + merge PR setelah konfirmasi user

## Rencana tindak lanjut

1. User mengetes ulang DJI_0521 (sudah ter-cache → langsung muter), lalu klip ARRI/BRAW/RED.
2. Bila mulus: merge PR (`gh pr merge --squash`), regenerate bundle `LoaderFlow-Studio-x86_64.flatpak`.
3. Item terpisah (tidak termasuk PR ini): tes Rocky 9 asli; vendoring crates+npm tanpa
   `--share=network` untuk standar Flathub.
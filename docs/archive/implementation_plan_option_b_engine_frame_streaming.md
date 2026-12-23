# Implementation Plan — Opsi B: Engine Frame Streaming untuk Preview Native (DeckLink/SDI ON)

Status: **DRAFT — siap dieksekusi**
Tanggal audit: 2026-09-21
Target: Linux (pywebview/WebKitGTK) + DeckLink Quad 2. Berlaku juga untuk macOS/Windows bila engine dipakai.

> **CATATAN PENTING UNTUK AGEN PELAKSANA**
> - Nomor baris di dokumen ini dari audit 2026-09-21 dan **akan bergeser** setelah edit. Selalu cari **anchor string** yang disertakan (blok `grep -n "..."`), jangan andalkan nomor baris saja.
> - **JANGAN** jalankan perintah `git` (commit/checkout/status) kecuali user memintanya eksplisit.
> - Model/agen tidak bisa melihat gambar/video. Verifikasi visual WAJIB pakai `ffmpeg`/`ffprobe`/PIL (lihat §13).
> - Ada kemungkinan **sesi AI lain (Antigravity/Gemini)** mengedit `QuickCDLModal.jsx` bersamaan. Sebelum edit, baca ulang file & pastikan anchor masih ada. Jika bentrok, koordinasi dengan user.
> - Setiap perubahan frontend WAJIB lolos: `npm run build` + `./node_modules/.bin/oxlint src/components/QuickCDLModal.jsx` (workdir `frontend/`).
> - Setiap perubahan engine WAJIB lolos build: `make -C native/decklink` (lihat §16).

---

## 1. Ringkasan Eksekutif

Preview GUI pada mode native (DeckLink ON) saat ini didorong dengan **meng-seek elemen `<video>` HTML5** mengikuti clock engine. Pendekatan ini punya langit-langit keras (seek ~130ms → ~5–8 step/detik), memicu **blank frame** di WebKitGTK (`seeked` fire sebelum frame ter-decode ter-present), dan memaksa **dua clock** (engine SDI vs HTML5) yang harus didamaikan dengan watchdog/rVFC/prime-seek.

**Opsi B** menghapus akar masalah: engine C++ (yang sudah men-decode frame untuk SDI) juga **mengirim frame preview (raw, pre-grade) ke GUI via WebSocket 8765**. GUI berhenti meng-seek HTML5 saat native aktif, dan hanya meng-upload frame engine ke texture WebGL. Hasil: reverse mulus mengikuti SDI, nol blank-on-seek, satu sumber kebenaran (clock engine), dan semua workaround native bisa dihapus.

Infrastruktur ini **sudah setengah jadi** di engine (dulu ada, lalu di-nonaktifkan): `wsFrameQueue`, `wsCv`, `wsDownscaledBuf`, `PrepareWsFrame`, `BroadcastFrameToWS`, header komentar "WebSocket 8765 Frame Server for 1:1 bit-for-bit GUI preview parity". Rencana ini menghidupkan kembali & melengkapinya.

---

## 2. Akar Masalah (mengapa workaround menumpuk)

| Gejala | Penyebab | Workaround sekarang |
|---|---|---|
| Reverse beku (SDI OFF) | seek no-op → WebKit tak fire `seeked` → lock `isSeekingInFlightRef` nyangkut | prime-seek 1 frame mundur |
| Blank frame (SDI ON) | `seeked` fire sebelum frame ter-present → upload hitam | tunda upload ke `requestVideoFrameCallback` + fallback 250ms |
| Stutter / tidak mulus | ceiling seek HTML5 ~5–8/detik | tidak bisa diperbaiki (batas alat) |
| Preview beku (SDI ON) | mirror preview hilang / dual-clock | GUI Preview Mirror + watchdog |
| Kompleksitas | dua clock harus disinkronkan | guard berlapis (watchdog, rVFC-gate, drift-align) |

Semua di atas hilang bila preview **tidak lagi meng-seek `<video>`** saat native aktif.

---

## 3. Audit Kondisi Kode Saat Ini (bukti)

### 3.1 Engine — `native/decklink/decklink_output_engine_linux.cpp`
- `RunStream(...)` di `~1448`. Dimensi output: `width`, `height` (dari display mode), `frameSize = width*height*4` (`~1501`).
- `frameDataPtrs[NUM_BUFFERS]` (`NUM_BUFFERS=16`, `~1498-1500`) = buffer BGRA hasil pipeline, dikirim ke SDI.
- **Frame-WS dinonaktifkan**:
  - `std::string wsDownscaledBuf[NUM_BUFFERS]; // retained dummy for signature compatibility` (`~1522`)
  - `auto PrepareWsFrame = [&](int, const uint8_t*, double) {};` (`~1539`) — **no-op**
  - `auto BroadcastFrameToWS = [&](const uint8_t*, double playbackTime, int=0){ ... }` (`~1967`) — hanya kirim JSON `timeupdate`, **bukan frame**.
  - `wsFrameQueue` / `wsCv` (`~1524-1525`) **tidak punya consumer thread** (tidak ada `wsCv.wait`).
  - `wsFrameQueue.push_back(wsDownscaledBuf[...])` di `~2512`, `~2559` **dead code** (selalu kosong karena `wsDownscaledBuf` kosong). `wsFrameQueue.clear()` di `~2186/2341/2425/2770`.
- WS server: `ix::WebSocketServer wsServer(8765, "0.0.0.0")` (`~1964`), `listen()`+`start()` (`~2571-2576`). Client callback `~2544`.
- `frameScheduledHandler(slot)` (`~1541`) mengirim JSON `timeupdate` saat `isPlaying`; dipanggil di tiap output frame (`~2304/2388/2478/2539/2775`).
- Titik render (sumber raw = pre-grade, top-down) via `RenderFrameParallel(src, frameDataPtrs[writeSlot], params)`:
  - `~1950` (precache fill semua slot — **JANGAN** push), `~2300`, `~2384`, `~2473`, `~2535` (src=`heldRawFrame`), `~2765`, `~3103`, `~3138`, `~3249` (src=`rawReadBuf`).
- `RenderFrameParallel` (`~1794`) mem-flip vertikal bila `!noFlip` (SDI butuh bottom-up). `rawVideoBuf`/`heldRawFrame`/`rawReadBuf` = **top-down** (sesuai orientasi video HTML5). Engine diluncurkan dengan `--noflip` (`api/decklink_manager.py:1125`).
- `scaleFrameToBgra` (`~210`) menghasilkan BGRA top-down (decoder output).
- Engine menerima grade lengkap dari GUI via `/api/decklink/play` (`QuickCDLModal.jsx:7690`): `view_mode`, `bypass`, `exposure`, `contrast`, LUT, dll. → **engine & GUI memakai grade yang sama**. Karena itu preview **harus memakai frame RAW pre-grade** (biar GUI meng-grade sekali; kalau kirim frame graded → double grade).

### 3.2 GUI — `frontend/src/hooks/useDeckLinkCanvasStream.js`
- Konek ke `ws://127.0.0.1:8765` (default param). `onmessage` (`~84`): **abaikan non-string** → `if (typeof event.data !== 'string') return;`. Belum ada `ws.binaryType`.
- Return (`~169`): `{ sendScrub, sendPlay, sendPause, sendSpeed, sendCommand, isConnected, hasReceivedFrame: true }`.

### 3.3 GUI — `frontend/src/components/QuickCDLModal.jsx`
- `nativeStream = useDeckLinkCanvasStream(null, isNativeActive)` (`~3170`); `nativeStreamRef.current = nativeStream` (`~3177`).
- `isNativeActive = Boolean(nativeEngineRunning || isDeckLinkNativeMode)` (`~3166`); `isNativeViewportActive` = macOS Metal saja (`~3169`, di Linux `false`).
- `handleDeckLinkTime` (`~3252`): reverse branch (`~3262`), **GUI Preview Mirror** (seek HTML5, `~3281-3314`) — ini yang akan digantikan.
- Render loop `render()` (`~6496`), blok upload HTML5 (`~6533-6551`): `uploadSourceTexture(gl, video, true)`.
- Reverse rAF clock `isReversingActive` (`~6674`) sudah `!isNativeActiveRef.current` → **otomatis mati** saat native.
- `uploadSourceTexture(gl, source, isPlayback, targetTex)` (`~4070`) — hanya menerima elemen VIDEO/IMG/canvas, **tidak** bisa `Uint8Array`.
- Ref terkait: `glTextureRef`, `glTextureWidthRef/HeightRef`, `isCurrentTextureBGRA` (`~2749`), `renderWebGLRef`.
- WS GUI→engine (arah sebaliknya, sudah binary): `ws://127.0.0.1:8000/api/decklink/ws` (`~3536`, `deckLinkWsRef`), dipakai `pushVideoFrameToDeckLink` (`~5924`, `ws.send(bgra.buffer)` `~5975`) → **bukti binary WS sudah terbukti jalan di codebase ini**.

---

## 4. Tujuan & Non-Tujuan

**Tujuan**
1. Preview native (DeckLink ON) mengikuti clock engine 1:1, mulus untuk reverse & forward, **nol blank frame**.
2. Menghapus ketergantungan pada seek `<video>` HTML5 saat native aktif.
3. Menyediakan jalur rollback (feature flag) tanpa rework.

**Non-tujuan (fase ini)**
- Mengubah mode non-native / SDI OFF (tetap pakai rAF + seek HTML5 yang sudah baik: 0 blank).
- Mengubah jalur audio.
- Mengganti protokol command yang ada (JSON `play/pause/scrub/speed/request_frame` tetap).
- Menyentuh macOS Metal viewport (`isNativeViewportActive`) — tidak relevan di Linux.

---

## 5. Arsitektur Target

```
┌─────────────────────── decklink_output_engine (C++) ───────────────────────┐
│ decoder ─► rawVideoBuf (BGRA, top-down, PRE-grade)                          │
│                │                                                            │
│                ├─► RenderFrameParallel ─► frameDataPtrs[slot] (graded) ─► SDI│
│                │                                                            │
│                └─► PushPreviewFrame(slot, rawVideoBuf, pts)                 │
│                        │ sws_scale BGRA→RGBA, downscale (≤640px, top-down)  │
│                        ▼                                                    │
│                   wsFrameQueue (latest-only, depth 1) ──wsCv──► SenderThread│
│                                                                    │        │
│  frameScheduledHandler ─► JSON {timeupdate} ───────────────────────┤        │
└────────────────────────────────────────────────────────────────────┼────────┘
                        WebSocket ws://127.0.0.1:8765                 │
                                                                     ▼
┌────────────────────────── GUI (QuickCDLModal) ─────────────────────────────┐
│ useDeckLinkCanvasStream:                                                    │
│   ws.binaryType='arraybuffer'                                               │
│   text  → dispatch 'decklink_timeupdate' (existing)                         │
│   binary→ parse header → latestFrameRef {w,h,format,flip,ptsMs,data,seq}    │
│                                                                             │
│ render() rAF:                                                               │
│   if (isNativeActiveRef.current)                                            │
│       f = nativeStream.getLatestFrame(); if new seq:                        │
│           uploadNativeFrameTexture(gl, f) → renderWebGL(true)               │
│   else  → jalur HTML5 existing (tidak diubah)                               │
└─────────────────────────────────────────────────────────────────────────────┘
```

Prinsip: **raw pre-grade** dikirim; GUI tetap meng-grade dengan shader-nya sendiri → preview GUI == SDI (parameter sama) tanpa double grade.

---

## 6. Spesifikasi Protokol Frame (WS 8765, binary)

Pesan WS binary = **16-byte header + payload RGBA top-down**.

| Offset | Size | Field | Nilai |
|---|---|---|---|
| 0 | 4 | magic | ASCII `LFPV` = `0x4C 0x46 0x50 0x56` |
| 4 | 1 | version | `1` |
| 5 | 1 | format | `0`=RGBA8888, `1`=BGRA8888 (default `0`) |
| 6 | 1 | flags | bit0 = flipY (1 = payload bottom-up, GUI harus flip) |
| 7 | 1 | reserved | `0` |
| 8 | 2 | width | uint16 LE (pixel) |
| 10 | 2 | height | uint16 LE (pixel) |
| 12 | 4 | pts_ms | int32 LE (timestamp media, ms) |
| 16 | W*H*4 | payload | pixel RGBA/BGRA |

Catatan:
- Karena pesan text (JSON) dan binary dibedakan oleh opcode WS, GUI bisa memisahkan via `typeof event.data !== 'string'` / `instanceof ArrayBuffer`.
- `pts_ms` dipakai GUI untuk deteksi frame baru (monotonik saat play/reverse; berubah saat scrub/pause re-render). Bila dua frame punya `pts_ms` sama (mis. re-render grade di posisi sama), GUI tetap harus menerima → tambahkan juga `seq` di sisi GUI (counter lokal per pesan), bukan hanya `pts_ms`.
- Preview default: `max(width,height) = 640`, aspect dipertahankan, dimensi dibulatkan ke bilangan genap. 1920x1080 → 640x360 (≈0.88 MB/frame). Loopback aman. Bila GC WebKit berat, turunkan ke 480x270 (≈0.5 MB) atau tambah Phase 1b JPEG.

---

## 7. Keputusan Desain (default yang direkomendasikan)

- **D1 — Sumber pixel: RAW pre-grade** (dari `rawVideoBuf`/`heldRawFrame`/`rawReadBuf`). Alasan: engine & GUI memakai parameter grade yang sama; kirim graded → double grade. Fallback bila ada mismatch: kirim graded + GUI bypass shader (lebih invasif, hindari).
- **D2 — Orientasi: top-down RGBA**. `rawVideoBuf` top-down; `sws_scale` ke `AV_PIX_FMT_RGBA` top-down; GUI upload dengan `UNPACK_FLIP_Y_WEBGL=false`. Flag `flipY` disediakan untuk kasus sumber bottom-up.
- **D3 — Cakupan: SELALU pakai frame engine saat native aktif** (forward, reverse, scrub, pause). Lebih sederhana & 1:1. Validasi forward sebagai item QA; rollback lewat flag.
- **D4 — Latest-only, drop-to-latest**. Depth queue = 1. Jika GUI lambat, frame lama dibuang. Tidak ada akumulasi.
- **D5 — Feature flag**. GUI: konstanta `ENABLE_ENGINE_PREVIEW` (default `true`). Engine: selalu kirim bila ada client; tidak perlu flag (tidak berefek kalau GUI tidak pakai).

---

## 8. Workstream A — Engine C++ (`native/decklink/decklink_output_engine_linux.cpp`)

### A1. State & helper preview
**Lokasi:** dekat deklarasi `wsFrameQueue` (anchor: `std::deque<std::string> wsFrameQueue;`).

Tambahkan:
```cpp
// ─── Option B: Preview frame streaming state ───
constexpr int PREVIEW_MAX_DIM = 640;      // ubah ke 480 bila GC WebKit berat
int previewW = 0, previewH = 0;
std::vector<uint8_t> previewRGBA;
std::vector<uint8_t> lastPreviewRaw;      // raw top-down BGRA frame terakhir (untuk request_frame/client-open)
double lastPreviewPts = 0.0;
SwsContext* previewSws = nullptr;
std::mutex previewMutex;
std::atomic<bool> wsSenderStop{false};
```

### A2. `PushPreviewFrame`
**Lokasi:** setelah `frameSize`/`width`/`height` diketahui dan setelah `wsFrameQueue`/`wsCv` dideklarasikan (mis. tepat sebelum `frameScheduledHandler`).

Ganti `auto PrepareWsFrame = ...no-op...;` dengan implementasi nyata (nama boleh tetap `PrepareWsFrame` atau baru `PushPreviewFrame`):
```cpp
auto PushPreviewFrame = [&](int /*slot*/, const uint8_t* rawTopDownBGRA, double pts) {
    if (!rawTopDownBGRA || width <= 0 || height <= 0) return;
    if (wsClientCount.load(std::memory_order_relaxed) <= 0) return;

    std::lock_guard<std::mutex> lk(previewMutex);

    if (previewW == 0) {
        double ar = (double)width / (double)height;
        int pw = PREVIEW_MAX_DIM;
        int ph = (int)std::lround((double)PREVIEW_MAX_DIM / ar);
        pw &= ~1; ph &= ~1;
        previewW = std::max(2, pw);
        previewH = std::max(2, ph);
        previewRGBA.assign((size_t)previewW * previewH * 4, 0);
    }
    if (!previewSws) {
        previewSws = sws_getContext(width, height, AV_PIX_FMT_BGRA,
                                    previewW, previewH, AV_PIX_FMT_RGBA,
                                    SWS_FAST_BILINEAR, nullptr, nullptr, nullptr);
        if (!previewSws) return;
    }
    const uint8_t* src[4] = { rawTopDownBGRA, nullptr, nullptr, nullptr };
    int srcLs[4] = { width * 4, 0, 0, 0 };
    uint8_t* dst[4] = { previewRGBA.data(), nullptr, nullptr, nullptr };
    int dstLs[4] = { previewW * 4, 0, 0, 0 };
    sws_scale(previewSws, src, srcLs, 0, height, dst, dstLs);

    lastPreviewRaw.assign(rawTopDownBGRA, rawTopDownBGRA + (size_t)width * height * 4);
    lastPreviewPts = pts;

    std::string pkt;
    pkt.resize(16);
    pkt[0]='L'; pkt[1]='F'; pkt[2]='P'; pkt[3]='V';
    pkt[4]=1; pkt[5]=0; pkt[6]=0; pkt[7]=0;
    uint16_t w16=(uint16_t)previewW, h16=(uint16_t)previewH;
    std::memcpy(&pkt[8],  &w16, 2);
    std::memcpy(&pkt[10], &h16, 2);
    int32_t ptsMs=(int32_t)std::llround(pts * 1000.0);
    std::memcpy(&pkt[12], &ptsMs, 4);
    pkt.append(reinterpret_cast<const char*>(previewRGBA.data()), previewRGBA.size());

    {
        std::lock_guard<std::mutex> qlk(wsMutex);
        wsFrameQueue.clear();
        wsFrameQueue.push_back(std::move(pkt));
    }
    wsCv.notify_one();
};
```
> `#include <cmath>` / `<cstdint>` / `<cstring>` — pastikan sudah ada (kemungkinan sudah via header lain; tambah bila perlu).

### A3. Sender thread
**Lokasi:** setelah `wsServer->start();` sukses (anchor: `wsServer->start();`), sebelum UDP thread.

```cpp
std::thread wsSenderThread([&]() {
    while (!wsSenderStop.load(std::memory_order_acquire)) {
        std::string pkt;
        {
            std::unique_lock<std::mutex> lk(wsMutex);
            wsCv.wait_for(lk, std::chrono::milliseconds(250), [&]{
                return !wsFrameQueue.empty() || wsSenderStop.load(std::memory_order_acquire);
            });
            if (wsFrameQueue.empty()) continue;
            pkt = std::move(wsFrameQueue.back());
            wsFrameQueue.clear();
        }
        if (pWsServer) {
            for (auto client : pWsServer->getClients()) {
                if (client->getReadyState() == ix::ReadyState::Open) {
                    client->sendBinary(pkt);   // IXWebSocket: sendBinary(const std::string&)
                }
            }
        }
    }
});
```
Cleanup di akhir `RunStream` (sebelum return, semua jalur keluar):
```cpp
wsSenderStop.store(true, std::memory_order_release);
wsCv.notify_all();
if (wsSenderThread.joinable()) wsSenderThread.join();
if (previewSws) { sws_freeContext(previewSws); previewSws = nullptr; }
```
> Pastikan cleanup terpasang di SEMUA jalur return `RunStream` (termasuk error early-return). Gunakan RAII guard (struct dengan destructor) agar aman.

### A4. Wiring titik render
Tambahkan `PushPreviewFrame(writeSlot, <rawSrc>, <pts>)` **tepat setelah** tiap `RenderFrameParallel(...)` berikut (kecuali precache `~1950`):

| Anchor (grep) | rawSrc | pts |
|---|---|---|
| `RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);` (×5: ~2300/2384/2473/2765/3103/3138) | `rawVideoBuf.data()` | `activeDecoder ? activeDecoder->current_pts_sec : slotPts[writeSlot]` |
| `RenderFrameParallel(heldRawFrame.data(), frameDataPtrs[writeSlot], actParams);` (~2535) | `heldRawFrame.data()` | `activeDecoder ? activeDecoder->current_pts_sec : slotPts[writeSlot]` |
| `RenderFrameParallel(rawReadBuf.data(), frameDataPtrs[writeSlot], activeParams);` (~3249) | `rawReadBuf.data()` | `slotPts[writeSlot]` |

> Gunakan `grep -n "RenderFrameParallel("` untuk menemukan semua lokasi. Pastikan `writeSlot` valid (`0..NUM_BUFFERS-1`) dan buffer raw tidak null.
> **JANGAN** tambahkan di loop precache `~1950` (itu mengisi semua 16 slot, bukan frame yang ditampilkan).

### A5. `request_frame` & client-open
Ganti blok dead-code `PrepareWsFrame(...); if (!wsDownscaledBuf[held].empty()) {...}` di:
- `request_frame` handler (anchor: `if (isReqFrame) {`, ~2503-2516)
- client `Open` callback (anchor: `WebSocket GUI Client connected on 8765`, ~2544-2562)

dengan:
```cpp
if (!lastPreviewRaw.empty()) {
    PushPreviewFrame(held, lastPreviewRaw.data(), lastPreviewPts);
}
```
(Jika belum ada frame sama sekali, tidak kirim apa-apa; GUI menunggu frame pertama.)

### A6. Hapus/dead-code bersihkan (opsional tapi disarankan)
- Hapus `wsDownscaledBuf` dan sisa referensinya (setelah A5).
- Hapus `wsFrameQueue.clear()` yang tersisa di jalur `~2186/2341/2425/2770` bila tidak lagi diperlukan (tidak berbahaya, tapi bersihkan).

### A7. Build
```bash
make -C native/decklink
```
Pastikan tidak ada error; binary `native/decklink/decklink_output_engine` ter-update (Makefile juga menyalin ke `src-tauri/bin/`).

---

## 9. Workstream B — Hook Transport (`frontend/src/hooks/useDeckLinkCanvasStream.js`)

1. Tambah ref: `const latestFrameRef = useRef(null);`
2. Saat membuat socket (`const ws = new WebSocket(wsUrl);`), set: `ws.binaryType = 'arraybuffer';`
3. Di `ws.onmessage`, **sebelum** guard string, tangani binary:
```js
ws.onmessage = (event) => {
  const raw = event.data;

  // ── Binary preview frame (Option B) ──
  if (raw instanceof ArrayBuffer) {
    if (raw.byteLength < 16) return;
    const dv = new DataView(raw);
    if (dv.getUint8(0) !== 0x4C || dv.getUint8(1) !== 0x46 ||
        dv.getUint8(2) !== 0x50 || dv.getUint8(3) !== 0x56) return; // 'LFPV'
    const format = dv.getUint8(5);
    const flip   = (dv.getUint8(6) & 1) === 1;
    const width  = dv.getUint16(8, true);
    const height = dv.getUint16(10, true);
    const ptsMs  = dv.getInt32(12, true);
    const data   = new Uint8Array(raw, 16);
    const prevSeq = latestFrameRef.current ? latestFrameRef.current.seq : 0;
    latestFrameRef.current = { width, height, format, flip, ptsMs, data, seq: prevSeq + 1 };
    return;
  }

  if (typeof raw !== 'string') return;
  // ... existing JSON handling (timeupdate / seek_ack / ended) ...
};
```
4. Tambah ke return: `getLatestFrame: () => latestFrameRef.current,`
5. (Opsional) Saat `isEnabled` false / cleanup, set `latestFrameRef.current = null;`

> Catatan: `new Uint8Array(raw, 16)` berbagi buffer dengan pesan WS; aman karena tidak dimutasi. Tidak perlu `createImageBitmap` (upload langsung dari typed array).

---

## 10. Workstream C — GUI Render (`frontend/src/components/QuickCDLModal.jsx`)

### C1. Flag & ref
Dekat konstanta atas file (module scope) tambah:
```js
const ENABLE_ENGINE_PREVIEW = true; // rollback: set false
```
Dekat ref lain (~`2749`):
```js
const lastNativeFrameSeqRef = useRef(0);
```

### C2. Fungsi upload frame engine
Dekat `uploadSourceTexture` (~`4070`):
```js
const uploadNativeFrameTexture = useCallback((gl, frame) => {
  const tex = glTextureRef.current;
  if (!gl || !tex || !frame || !frame.data) return false;
  const { width: w, height: h, data, flip } = frame;
  if (!w || !h) return false;
  try {
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, !!flip);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
    glTextureWidthRef.current = w;
    glTextureHeightRef.current = h;
    isCurrentTextureBGRA.current = false;
    return true;
  } catch (err) {
    console.warn('uploadNativeFrameTexture error:', err);
    return false;
  }
}, []);
```
> `format` 0=RGBA diasumsikan. Bila engine mengirim BGRA (format 1), sesuaikan: set `isCurrentTextureBGRA.current = true` dan/atau swizzle di shader (cek uniform BGRA yang sudah ada). Default engine = RGBA (lihat A2).

### C3. Cabang render
Di `render()` (~`6533`), ganti kondisi blok upload HTML5 agar native memakai frame engine. Anchor: `if (gl && glTextureRef.current) {` di dalam blok playback.

```js
if (ENABLE_ENGINE_PREVIEW && isNativeActiveRef.current && gl && glTextureRef.current) {
  const f = nativeStreamRef.current?.getLatestFrame?.();
  if (f && f.seq !== lastNativeFrameSeqRef.current) {
    lastNativeFrameSeqRef.current = f.seq;
    if (uploadNativeFrameTexture(gl, f)) {
      if (renderWebGLRef.current) renderWebGLRef.current(true);
    }
  }
} else if (gl && glTextureRef.current) {
  // ... blok HTML5 existing TIDAK diubah ...
}
```
> Jangan lupa: timecode/progress bar tetap dari `nativeCurrentTimeRef` (sudah di-update `handleDeckLinkTime`). Tidak perlu mengubahnya.

### C4. Matikan GUI Preview Mirror native
Di `handleDeckLinkTime` reverse branch (~`3288`), ubah guard:
```js
if (!ENABLE_ENGINE_PREVIEW && vid && !isNativeViewportActiveRef.current) {
```
sehingga mirror seek HTML5 tidak lagi dijalankan saat Opsi B aktif.

### C5. Pastikan tidak ada seek HTML5 lain saat native
Cek `handleShuttleReverse` (`~7662`, `if (!isNativeViewportActiveRef.current && video)`) dan `handleShuttlePause`/`seekTo` (~`7123`). Saat native + Opsi B, seek HTML5 tidak lagi menggerakkan preview, tetapi masih boleh terjadi sebagai efek samping (tidak berbahaya). Untuk kebersihan, gate dengan `ENABLE_ENGINE_PREVIEW` agar `<video>` tidak di-seek saat native. **Verifikasi** tidak ada kode yang mengandalkan `video.currentTime` untuk UI saat native.

### C6. Build & lint
```bash
npm run build
./node_modules/.bin/oxlint src/components/QuickCDLModal.jsx src/hooks/useDeckLinkCanvasStream.js
```

---

## 11. Workstream D — Nonaktifkan & Hapus Workaround (setelah Opsi B terbukti)

Jalankan **hanya setelah** §13 lulus. Hapus dengan hati-hati satu per satu, build tiap langkah:

1. **GUI Preview Mirror** di `handleDeckLinkTime` (~`3281-3314`) — hapus seluruh blok.
2. **rVFC deferral native** di `onSeeked` (grep `requestVideoFrameCallback` di sekitar `onSeeked`, ~`8820-8831`) — hapus cabang `isRevMode && isNativeActiveRef.current` bila seek HTML5 native sudah tidak dipakai.
3. Guard native di `armReverseSeekWatchdogRef` (~`7326-7329`) — evaluasi; mungkin masih dipakai non-native.
4. **Prime-seek** di `handleShuttleReverse` non-native (`~7669-7684`) — **JANGAN hapus** (itu untuk SDI OFF, tetap perlu).
5. Dead-code engine (`wsDownscaledBuf`, dll) — sudah dibersihkan di A6.

> Prinsip: hapus hanya yang **khusus jalur native**. Jalur SDI OFF (rAF + seek HTML5 + prime-seek + watchdog) tetap dipertahankan.

---

## 12. Fase Rollout

| Fase | Isi | Gate |
|---|---|---|
| **P0** | Spike verifikasi: engine kirim 1 frame dummy periodik; GUI terima & log. | Frame diterima dengan header valid (§13.1) |
| **P1** | A2+A3+A4 minimal (hanya jalur reverse `~2300/2384/2473/2765`) + B + C. | Reverse native mulus, 0 blank (§13.2) |
| **P2** | A4 lengkap (forward/scrub/pause/pipe) + A5. | Forward & scrub native pakai frame engine (§13.3) |
| **P3** | QA forward, split-screen, ref, LUT/CDL, scopes. | Tidak ada regresi |
| **P4** | Workstream D (hapus workaround). | Semua lulus |

Rollback kapan saja: `ENABLE_ENGINE_PREVIEW = false` → kembali ke perilaku sekarang (engine tetap kirim frame, GUI abaikan).

---

## 13. Test Plan & Verifikasi

### 13.1 Uji protokol (tanpa GUI)
Konek client WS ke `ws://127.0.0.1:8765` saat engine jalan, validasi binary frame:
```bash
python3 - <<'PY'
import asyncio, struct
try:
    import websockets
except ImportError:
    raise SystemExit("pip install websockets")
async def main():
    async with websockets.connect("ws://127.0.0.1:8765") as ws:
        n=0
        while n<30:
            m=await asyncio.wait_for(ws.recv(), timeout=5)
            if isinstance(m,(bytes,bytearray)):
                assert m[:4]==b'LFPV', m[:4]
                ver=m[4]; fmt=m[5]; flags=m[6]
                w,h=struct.unpack_from('<HH',m,8); pts=struct.unpack_from('<i',m,12)[0]
                assert len(m)==16+w*h*4, (len(m),w,h)
                print(f"frame {n}: {w}x{h} fmt={fmt} flip={flags&1} pts={pts}ms bytes={len(m)}")
                n+=1
        print("OK")
asyncio.run(main())
PY
```
Ekspektasi: ~20–30 frame/detik (tergantung output), `w×h*4+16 == len`.

### 13.2 Uji visual reverse (metodologi yang sudah dipakai)
Agen tidak bisa melihat video. Rekam layar lalu analisis dengan Python+PIL:
- **Blank detector**: bagi preview pane jadi grid; frame dianggap blank bila mean/standar deviasi seragam & gelap (mis. mean < 45 dan std < 8). Target: **0 blank** sepanjang segmen native.
- **Motion detector**: diff antar frame pada crop preview; target: tidak ada jeda `motion < 1.0` lebih dari 1 frame berturut-turut.
- **Sinkron**: bandingkan `pts` preview vs timecode UI; toleransi ≤ 1 frame.

Contoh skeleton:
```python
# ffmpeg -i rec.mp4 -vf fps=30 frames/%05d.png  (lalu loop PIL)
from PIL import Image, ImageStat
import glob
for p in sorted(glob.glob('frames/*.png')):
    im = Image.open(p).convert('L').crop(PREVIEW_BOX)
    st = ImageStat.Stat(im)
    if st.mean[0] < 45 and st.stddev[0] < 8:
        print('BLANK', p)
```
Ganti `PREVIEW_BOX` sesuai posisi pane (tentukan dari resolusi rekaman).

### 13.3 Uji fungsi
- Forward native: preview jalan, grade (CDL/LUT/view_mode/zebra) tampil benar, tidak double grade.
- Reverse native pada beberapa kecepatan (1x, 2x, 4x, 8x): mulus, loop mark in/out benar.
- Scrub slider: preview update mengikuti; tidak ada blank.
- Pause: frame terakhir tetap; ubah grade saat pause → preview ter-update (via re-render engine `~2535`).
- Split-screen & reference: tidak berubah.
- SDI OFF (non-native): **tidak berubah** (regresi dicek).

---

## 14. Risiko & Mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| Bandwidth/GC besar (raw RGBA) | GUI tersendat/GC | Mulai 640x360; turunkan ke 480x270; opsi Phase 1b: encode JPEG (avcodec MJPEG) |
| Sender thread block/mati | preview beku | latest-only depth 1; `sendBinary` non-blocking; join bersih via RAII |
| Double grade | warna salah | kirim RAW pre-grade (D1); verifikasi grade |
| Orientasi salah (terbalik) | preview flip | flag `flipY` di header; uji `UNPACK_FLIP_Y_WEBGL` |
| `pts_ms` sama untuk 2 frame | frame terlewat | deteksi frame baru pakai `seq` lokal GUI, bukan `pts_ms` |
| Jalur return `RunStream` tidak join thread | crash saat stop | RAII guard cleanup |
| Bentrok edit sesi AI lain | konflik | baca ulang anchor sebelum edit; build tiap langkah |
| Forward native regresi | preview forward rusak | D3 di-gate flag; QA forward di P3 |

---

## 15. Definition of Done & Cleanup

- [ ] Engine mengirim binary frame `LFPV` valid (uji §13.1 lulus).
- [ ] GUI meng-upload frame engine saat native aktif (forward+reverse+scrub+pause).
- [ ] Reverse native: **0 blank**, motion kontinu, sinkron ≤1 frame (§13.2).
- [ ] Forward/grade/scopes/split-screen tidak regresi.
- [ ] SDI OFF tidak berubah.
- [ ] `npm run build` + oxlint lulus; `make -C native/decklink` lulus.
- [ ] Workstream D selesai (workaround native dihapus, dead-code engine dibersihkan).
- [ ] `ENABLE_ENGINE_PREVIEW=false` mengembalikan perilaku lama (rollback terbukti).

---

## 16. Perintah Build/Run

```bash
# Engine (workdir repo root)
make -C native/decklink

# Frontend (workdir frontend/)
npm run build
./node_modules/.bin/oxlint src/components/QuickCDLModal.jsx src/hooks/useDeckLinkCanvasStream.js

# Engine manual (debug, jika perlu)
native/decklink/decklink_output_engine --list
native/decklink/decklink_output_engine <devIdx> 1080p25 --noflip --udp-port 9099 --video <path.mp4> --time 0
# Engine normalnya diluncurkan app via api/decklink_manager.py (mode ffmpeg_native, arg --noflip).
```

---

## 17. Catatan Handoff

- **Anchor, bukan baris**: gunakan `grep -n` untuk `wsFrameQueue`, `PrepareWsFrame`, `RenderFrameParallel(`, `WebSocket GUI Client connected`, `wsServer->start()`, `GUI Preview Mirror`, `if (gl && glTextureRef.current)`.
- **Urutan aman**: kerjakan engine dulu (P1), uji protokol §13.1 tanpa GUI, baru GUI.
- **Jangan sentuh** jalur non-native (SDI OFF) selain menambah guard `ENABLE_ENGINE_PREVIEW`.
- **Sesi AI paralel**: `QuickCDLModal.jsx` bisa berubah; selalu re-read sebelum edit.
- **Tidak ada git** kecuali diminta user.
- Jika bandwidth raw terlalu berat, lanjut Phase 1b: ganti `pkt.append(RGBA)` dengan JPEG (`avcodec_find_encoder(AV_CODEC_ID_MJPEG)`) dan di GUI `createImageBitmap(new Blob([payload],{type:'image/jpeg'}))` sebelum `texImage2D`.

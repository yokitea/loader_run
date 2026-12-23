# Catatan Khusus Port: Fix UAF `lutMutex` — Engine macOS & Linux

**Status**

| Platform | File | Status |
|---|---|---|
| Windows | `native/decklink/decklink_output_engine_win.cpp` | ✅ SUDAH diterapkan & ter-compile (fix #2 audit) |
| macOS | `native/decklink/decklink_output_engine.cpp` | ✅ SUDAH diterapkan & ter-compile (universal, 2026-09-24) |
| Linux | `native/decklink/decklink_output_engine_linux.cpp` | ✅ SUDAH diterapkan & ter-compile (M3, 2026-09-24) — catatan sebelumnya keliru menandai ✅ padahal blok OLD masih ada |

Catatan ini copy-paste ready: blok **OLD** = kode yang ada sekarang, blok **NEW** = ganti persis.
Nomor baris per 2026-09-24 dan bisa bergeser — cari berdasarkan teks (`const float* lutData`), bukan angka.

---

## 1. Masalah (sama di ketiga platform)

`RenderFrameParallel` mengambil pointer ke tabel LUT di memori:

```cpp
lutData = currentLUT.table.data();   // diambil di bawah lutMutex
```

tetapi lock-nya dilepas **sebelum** pointer dipakai di `workerPool.RunParallel(...)`. Di sela-sela itu thread perintah bisa menukar/membebaskan `currentLUT`:

- **macOS**: `ApplyLutUpdate` (± baris 2255–2304) → `currentLUT = it->second;` / `currentLUT = tempLut;` / `currentLUT.clear();`
- **Linux**: handler color payload (± baris 2210–2211) → `currentLUT.load(newLutPath);`

Hasil: worker thread membaca tabel yang sudah di-**free** → *use-after-free* → crash.
Paling mudah memicunya: **ganti/toggle LUT saat playback berjalan**.

**Rujukan fix (Windows, sudah masuk tree):** `decklink_output_engine_win.cpp` baris 1879–1907 —
`lutMutex` dipegang untuk **seluruh** body render:

```cpp
// cuplikan fix Windows — hanya referensi, jangan diubah
std::lock_guard<std::mutex> renderLock(renderMutex);
PrimaryLookupTables luts;
BuildPrimaryTables(params, luts);
std::lock_guard<std::mutex> lutLock(lutMutex);   // ← kunci untuk SELURUH render
const float* lutData = nullptr;
int lutSize = 0;
if (currentLUT.size > 0 && !currentLUT.table.empty()) {
    lutData = currentLUT.table.data();
    lutSize = currentLUT.size;
}
// ...
workerPool.RunParallel([&](size_t s, size_t count) {
    // ... ProcessFrameSlice(..., lutData, lutSize);   ← masih di bawah lutLock
});
```

---

## 2. macOS — `native/decklink/decklink_output_engine.cpp`

Lokasi: `RenderFrameParallel` (± baris 3182–3241). Ada **dua** blok `lutMutex` di fungsi ini
(Metal `has_lut` + sampel CPU) — hanya sampel CPU yang diubah; lihat kotak peringatan.

### 2.1 GANTI blok ini (± baris 3223–3231)

**OLD:**

```cpp
        const float* lutData = nullptr;
        int lutSize = 0;
        {
            std::lock_guard<std::mutex> lock(lutMutex);
            if (currentLUT.size > 0 && !currentLUT.table.empty()) {
                lutData = currentLUT.table.data();
                lutSize = currentLUT.size;
            }
        }
```

**NEW:**

```cpp
        // Hold lutMutex until the end of the render (port of the Windows UAF fix —
        // see decklink_output_engine_win.cpp RenderFrameParallel). The command
        // thread swaps/frees currentLUT under this mutex (ApplyLutUpdate: swap /
        // clear / load); the old code sampled the pointer under a scope that ended
        // before workerPool.RunParallel, so a LUT change during playback could
        // free the table mid-slice (use-after-free crash).
        // Lock order is renderMutex -> lutMutex; ApplyLutUpdate only ever holds
        // lutMutex alone, so no lock-order inversion is possible.
        // lutMutex is NOT recursive: the Metal `has_lut` block above must keep its
        // own (already closed) scope — do not extend it below this point.
        const float* lutData = nullptr;
        int lutSize = 0;
        std::lock_guard<std::mutex> lutLock(lutMutex);
        if (currentLUT.size > 0 && !currentLUT.table.empty()) {
            lutData = currentLUT.table.data();
            lutSize = currentLUT.size;
        }
```

Sisa fungsi (blok Metal di atas, `const size_t totalThreads ...`, `workerPool.RunParallel`,
penutup `};`) **tidak diubah**. `lutLock` hidup sampai akhir lambda sehingga
`ProcessFrameSlice(..., lutData, lutSize)` ikut terkunci.

### ⚠️ PERINGATAN — jangan lock `lutMutex` dua kali (deadlock)

- Blok Metal `mp.has_lut` (± baris 3208–3211) juga `lock_guard(lutMutex)`.
  **Biarkan persis seperti adanya** — scope-nya tertutup SEBELUM `lutLock` di atas diambil,
  jadi tidak pernah bertumpuk.
- `lutMutex` **non-rekursif**: jika ada `lock_guard(lutMutex)` kedua yang masih aktif di dalam
  scope `lutLock`, engine akan **hang** (bukan crash). Gejala: setelah fix, engine menggantung
  saat ganti LUT → cari `lutMutex` dobel dalam satu scope.

### 2.2 Kenapa lock-order aman

- Render: `renderMutex` → `lutMutex` (diambil berurutan, dilepas terbalik — urutan baku ✓).
- Penulis LUT (`ApplyLutUpdate`, ± 2255–2304): hanya memegang `lutMutex` sendirian →
  tidak pernah menunggu `renderMutex` → tidak mungkin terjadi lock-order inversion.

### 2.3 Tradeoff yang diterima (sama dengan Windows)

- Load file `.cube` non-cached (`tempLut.load`, ± 2278) terjadi **di bawah** `lutMutex` →
  render bisa tersendat satu-dua frame selama load. Jalur cache (`lutCache` hit) hanya swap
  pointer → hitungan mikrodetik. Diterima: crash jauh lebih jelek daripada drop frame.
- Path Metal (`metalGrader.render`) tidak membaca tabel CPU `currentLUT` — tidak ada UAF di
  situ; scope-nya sengaja tidak disentuh.

---

## 3. Linux — `native/decklink/decklink_output_engine_linux.cpp`

Lokasi: `RenderFrameParallel` (± baris 1858–1908). Tidak ada blok Metal — hanya satu situs.

### 3.1 GANTI blok ini (± baris 1861–1869)

**OLD:** (teks sama persis dengan mac)

```cpp
        const float* lutData = nullptr;
        int lutSize = 0;
        {
            std::lock_guard<std::mutex> lock(lutMutex);
            if (currentLUT.size > 0 && !currentLUT.table.empty()) {
                lutData = currentLUT.table.data();
                lutSize = currentLUT.size;
            }
        }
```

**NEW:**

```cpp
        // Hold lutMutex until the end of the render (port of the Windows UAF fix —
        // see decklink_output_engine_win.cpp RenderFrameParallel). The UDP command
        // thread reloads currentLUT under this mutex (currentLUT.load in the color
        // payload handler, ~line 2210); the old code sampled the pointer under a
        // scope that ended before workerPool.RunParallel, so a LUT change during
        // playback could free the table mid-slice (use-after-free crash).
        // Lock order is renderMutex -> lutMutex; the writer only holds lutMutex
        // alone (the paramsMutex scope closes first), so no lock-order inversion.
        // lutMutex is NOT recursive — do not re-lock it inside this scope.
        const float* lutData = nullptr;
        int lutSize = 0;
        std::lock_guard<std::mutex> lutLock(lutMutex);
        if (currentLUT.size > 0 && !currentLUT.table.empty()) {
            lutData = currentLUT.table.data();
            lutSize = currentLUT.size;
        }
```

Sisa fungsi (fast-path identitas, `BuildPrimaryTables`, `workerPool.RunParallel`) tidak diubah.

### 3.2 Tradeoff yang sama

`currentLUT.load(newLutPath)` (± 2211) melakukan file I/O di bawah `lutMutex` → render block
sebentar saat load `.cube` non-cached. Sama dengan Windows/mac — diterima.

---

## 4. Verifikasi di tiap mesin

1. **Compile** — 0 error:
   - macOS: build engine mac dengan toolchain mesin tsb (Xcode Command Line Tools).
   - Linux: ikuti `BUILD_LINUX.md` / `BUILD_ROCKY_LINUX.md` di root repo.
   - Opsional & recommended (sekali saja): tambah `-fsanitize=address -g`.
     Sebelum fix: ASan `heap-use-after-free` di `ProcessFrameSlice`. Sesudah fix: bersih.
2. **Fungsi**: play di DeckLink SDI → ganti/toggle Custom LUT (on↔off, ganti file)
   **cepat-cepat saat playback** → tidak crash, gambar LUT ter-update.
3. **Anti-deadlock**: ganti LUT non-cached tidak menggantung engine
   (jika hang = ada `lutMutex` dobel — lihat kotak peringatan di bagian macOS).
4. **Regresi ringan**: toggle bypass & view mode (false color/zebra/blue only) tetap jalan —
   jalur identitas & Metal tidak diubah.

---

*Bagian dari audit LoaderFlow (seri fix UAF LUT). Fix Windows-nya sudah masuk tree, belum di-commit.*

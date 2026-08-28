/*
 * decklink_output_engine.cpp — LoaderFlow Studio
 * ================================================
 * Ultra-Low-Latency, High-Performance SDI Output Engine.
 *
 * ARSITEKTUR (v2 — Scheduled Output):
 *   - Scheduled Output via StartScheduledPlayback() + ScheduledFrameCompleted() callback
 *   - Callback dipanggil oleh DeckLink hardware real-time thread di setiap VSYNC boundary
 *   - Tidak bergantung pada OS thread scheduling → ZERO jitter
 *   - STDIN Reader (main thread): baca frame, copy ke slot, publish atomic
 *   - ScheduledFrameCompleted callback: ambil slot terbaru, ScheduleVideoFrame untuk VSYNC berikutnya
 *   - Ini cara yang sama dengan DaVinci Resolve, Premiere, dll.
 *
 * CATATAN DisplayVideoFrameSync (DEPRECATED untuk video):
 *   DisplayVideoFrameSync hanya untuk still frame per DeckLink SDK documentation.
 *   Untuk continuous video, WAJIB menggunakan StartScheduledPlayback.
 */

#include <iostream>
#include <vector>
#include <string>
#include <cstring>
#include <csignal>
#include <unistd.h>
#include <thread>
#include <mutex>
#include <atomic>
#include <chrono>
#include <CoreFoundation/CoreFoundation.h>
#include "DeckLinkAPI.h"
#include "DeckLinkAPIVideoOutput_v14_2_1.h"
#include "DeckLinkAPIVideoInput_v14_2_1.h"

static volatile bool g_running = true;

void signal_handler(int signum) {
    (void)signum;
    g_running = false;
}

static std::string CFStringToStdString(CFStringRef cfStr) {
    if (!cfStr) return "";
    char buffer[512] = {0};
    if (CFStringGetCString(cfStr, buffer, sizeof(buffer), kCFStringEncodingUTF8)) {
        return std::string(buffer);
    }
    return "";
}

static BMDDisplayMode GetDisplayModeFromString(const std::string& modeStr, int& outWidth, int& outHeight,
                                                BMDTimeValue& outFrameDuration, BMDTimeScale& outTimeScale) {
    outWidth = 1920;
    outHeight = 1080;

    if (modeStr == "1080p24" || modeStr == "24") {
        outFrameDuration = 1000; outTimeScale = 24000; return bmdModeHD1080p24;
    } else if (modeStr == "1080p2398" || modeStr == "23.98" || modeStr == "23.976") {
        outFrameDuration = 1001; outTimeScale = 24000; return bmdModeHD1080p2398;
    } else if (modeStr == "1080p25" || modeStr == "25") {
        outFrameDuration = 1000; outTimeScale = 25000; return bmdModeHD1080p25;
    } else if (modeStr == "1080p2997" || modeStr == "29.97") {
        outFrameDuration = 1001; outTimeScale = 30000; return bmdModeHD1080p2997;
    } else if (modeStr == "1080p30" || modeStr == "30") {
        outFrameDuration = 1000; outTimeScale = 30000; return bmdModeHD1080p30;
    } else if (modeStr == "1080p50" || modeStr == "50") {
        outFrameDuration = 1000; outTimeScale = 50000; return bmdModeHD1080p50;
    } else if (modeStr == "1080p5994" || modeStr == "59.94") {
        outFrameDuration = 1001; outTimeScale = 60000; return bmdModeHD1080p5994;
    } else if (modeStr == "1080p60" || modeStr == "60") {
        outFrameDuration = 1000; outTimeScale = 60000; return bmdModeHD1080p6000;
    }

    outFrameDuration = 1000; outTimeScale = 25000;
    return bmdModeHD1080p25;
}

// ─── ListDevices ────────────────────────────────────────────────────────────

static int ListDevices() {
    IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
    if (!iterator) {
        std::cout << "{\"error\": \"Desktop Video driver or DeckLinkAPI.framework not found.\"}" << std::endl;
        return 1;
    }

    std::cout << "[" << std::endl;
    IDeckLink* deckLink = nullptr;
    int idx = 0;
    bool first = true;

    while (iterator->Next(&deckLink) == S_OK) {
        CFStringRef modelNameCF = nullptr, displayNameCF = nullptr;
        std::string modelName = "Unknown DeckLink", displayName = "DeckLink Device";

        if (deckLink->GetModelName(&modelNameCF) == S_OK && modelNameCF) {
            modelName = CFStringToStdString(modelNameCF); CFRelease(modelNameCF);
        }
        if (deckLink->GetDisplayName(&displayNameCF) == S_OK && displayNameCF) {
            displayName = CFStringToStdString(displayNameCF); CFRelease(displayNameCF);
        }

        bool canOutput = false, canInput = false;
        IDeckLinkOutput_v14_2_1* out = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&out) == S_OK && out) {
            canOutput = true; out->Release();
        }
        IDeckLinkInput_v14_2_1* in = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkInput_v14_2_1, (void**)&in) == S_OK && in) {
            canInput = true; in->Release();
        }

        if (!first) std::cout << "," << std::endl;
        first = false;

        std::cout << "  {"
                  << "\"index\": " << idx << ", "
                  << "\"name\": \"" << displayName << "\", "
                  << "\"model\": \"" << modelName << "\", "
                  << "\"can_output\": " << (canOutput ? "true" : "false") << ", "
                  << "\"can_input\": " << (canInput ? "true" : "false") << ", "
                  << "\"supported_modes\": [\"1080p2398\", \"1080p24\", \"1080p25\", \"1080p2997\", \"1080p30\", \"1080p50\", \"1080p5994\", \"1080p60\"]"
                  << "}";

        deckLink->Release();
        idx++;
    }

    iterator->Release();
    std::cout << "\n]" << std::endl;
    return 0;
}

// ─── Color bar test pattern ───────────────────────────────────────────────

static void GenerateColorBars(uint8_t* buf, int w, int h) {
    uint8_t colors[7][4] = {
        {235,235,235,255}, {235,235,16,255}, {16,235,235,255}, {16,235,16,255},
        {235,16,235,255},  {235,16,16,255},  {16,16,235,255}
    };
    int bw = w / 7;
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            int bi = std::min(x / bw, 6);
            int off = (y * w + x) * 4;
            // BGRA output
            buf[off+0] = colors[bi][2]; buf[off+1] = colors[bi][1];
            buf[off+2] = colors[bi][0]; buf[off+3] = colors[bi][3];
        }
    }
}

// ─── Fast Pixel Converter ─────────────────────────────────────────────────
// bgraInput=true  → FFmpeg output is already BGRA (pix_fmt=bgra): just memcpy rows
//                    (optionally flipped). ~10x faster — zero R/B swap needed.
// bgraInput=false → Classic RGBA→BGRA swap with optional vertical flip.
static inline void CopyOrConvertToBGRA(const uint8_t* __restrict src, uint8_t* __restrict dst,
                                        int width, int height, bool noFlip, bool bgraInput) {
    const size_t rowBytes = width * 4;
    if (bgraInput) {
        // BGRA input: just copy rows (optionally reordering for vertical flip)
        for (int y = 0; y < height; ++y) {
            const uint8_t* __restrict sRow = noFlip ? (src + y * rowBytes) : (src + (height - 1 - y) * rowBytes);
            std::memcpy(dst + y * rowBytes, sRow, rowBytes);
        }
    } else {
        // RGBA input: swap R <-> B channels, optionally flip vertically
        for (int y = 0; y < height; ++y) {
            const uint8_t* __restrict sRow = noFlip ? (src + y * rowBytes) : (src + (height - 1 - y) * rowBytes);
            uint8_t* __restrict dRow = dst + y * rowBytes;
            const uint32_t* __restrict s32 = reinterpret_cast<const uint32_t*>(sRow);
            uint32_t* __restrict d32 = reinterpret_cast<uint32_t*>(dRow);
            for (int x = 0; x < width; ++x) {
                uint32_t pixel = s32[x];
                // Little-endian: RGBA → BGRA
                uint32_t r = pixel & 0x000000FF;
                uint32_t b = (pixel & 0x00FF0000) >> 16;
                d32[x] = (pixel & 0xFF00FF00) | (r << 16) | b;
            }
        }
    }
}

// ─── RunStream (Scheduled Output) ────────────────────────────────────────
//
// WAJIB menggunakan Scheduled Output untuk continuous video playback.
// DisplayVideoFrameSync adalah untuk still frame SAJA (per DeckLink SDK docs).
// Scheduled Output: DeckLink hardware memanggil callback dari real-time thread
// di setiap VSYNC boundary — ZERO OS thread scheduling jitter.

static int RunStream(int targetDeviceIndex, const std::string& modeStr, bool noFlip = false, bool bgraInput = false) {
    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);

    IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
    if (!iterator) {
        std::cerr << "[DeckLink Engine] Error: Cannot create DeckLink Iterator." << std::endl;
        return 1;
    }

    IDeckLink* deckLink = nullptr;
    int currentIdx = 0;
    IDeckLink* targetDevice = nullptr;

    while (iterator->Next(&deckLink) == S_OK) {
        if (currentIdx == targetDeviceIndex) { targetDevice = deckLink; break; }
        deckLink->Release();
        currentIdx++;
    }
    iterator->Release();

    if (!targetDevice) {
        std::cerr << "[DeckLink Engine] Error: Device index " << targetDeviceIndex << " not found." << std::endl;
        return 1;
    }

    IDeckLinkOutput_v14_2_1* deckLinkOutput = nullptr;
    if (targetDevice->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&deckLinkOutput) != S_OK || !deckLinkOutput) {
        std::cerr << "[DeckLink Engine] Error: Device does not support video output." << std::endl;
        targetDevice->Release();
        return 1;
    }

    int width = 1920, height = 1080;
    BMDTimeValue frameDuration;
    BMDTimeScale timeScale;
    BMDDisplayMode displayMode = GetDisplayModeFromString(modeStr, width, height, frameDuration, timeScale);

    if (deckLinkOutput->EnableVideoOutput(displayMode, bmdVideoOutputFlagDefault) != S_OK) {
        std::cerr << "[DeckLink Engine] Error: Failed to enable video output mode " << modeStr << std::endl;
        deckLinkOutput->Release();
        targetDevice->Release();
        return 1;
    }

    // ─── Pre-allocate frame pool (Quad-Buffer) ─────────────────────────────
    constexpr int NUM_BUFFERS = 4;
    IDeckLinkMutableVideoFrame_v14_2_1* videoFrames[NUM_BUFFERS] = {nullptr, nullptr, nullptr, nullptr};
    uint8_t* frameDataPtrs[NUM_BUFFERS] = {nullptr, nullptr, nullptr, nullptr};
    const size_t frameSize = width * height * 4;

    for (int i = 0; i < NUM_BUFFERS; ++i) {
        if (deckLinkOutput->CreateVideoFrame(width, height, width * 4,
                                             bmdFormat8BitBGRA, bmdFrameFlagDefault, &videoFrames[i]) != S_OK || !videoFrames[i]) {
            std::cerr << "[DeckLink Engine] Error: Failed to create video frame " << i << std::endl;
            deckLinkOutput->DisableVideoOutput();
            deckLinkOutput->Release();
            targetDevice->Release();
            return 1;
        }
        void* fb = nullptr;
        videoFrames[i]->GetBytes(&fb);
        frameDataPtrs[i] = static_cast<uint8_t*>(fb);
        std::memset(frameDataPtrs[i], 0, frameSize);
        for (size_t px = 0; px < frameSize; px += 4) {
            frameDataPtrs[i][px + 3] = 255; // Alpha = 255, black frame
        }
    }

    // ─── Scheduled Output Callback ─────────────────────────────────────────
    // Dipanggil DeckLink hardware dari real-time thread di setiap VSYNC.
    // Tidak ada OS thread scheduling jitter — ini yang membuat DaVinci mulus.
    std::atomic<int>  readyFrameIndex{-1};
    std::atomic<int>  displayedIndex{0};
    std::atomic<bool> callbackActive{true};
    std::atomic<int64_t> nextScheduleTime{0};

    struct ScheduledCallback : IDeckLinkVideoOutputCallback_v14_2_1 {
        IDeckLinkOutput_v14_2_1*             output       = nullptr;
        IDeckLinkMutableVideoFrame_v14_2_1** frames       = nullptr;
        std::atomic<int>*                    readyIdx     = nullptr;
        std::atomic<int>*                    displayedIdx = nullptr;
        std::atomic<bool>*                   active       = nullptr;
        std::atomic<int64_t>*                nextTime     = nullptr;
        BMDTimeValue                         fd           = 0;
        BMDTimeScale                         ts           = 0;
        int                                  numBufs      = 0;

        // Dipanggil oleh DeckLink hardware real-time thread setiap frame selesai ditampilkan.
        // Kita schedule frame berikutnya dari sini — HARDWARE TIMED, ZERO JITTER.
        HRESULT ScheduledFrameCompleted(IDeckLinkVideoFrame_v14_2_1*,
                                         BMDOutputFrameCompletionResult) override {
            if (!active->load(std::memory_order_relaxed)) return S_OK;

            // Ambil slot terbaru (atau pertahankan slot saat ini jika belum ada frame baru)
            int slot = readyIdx->exchange(-1, std::memory_order_acq_rel);
            if (slot < 0 || slot >= numBufs)
                slot = displayedIdx->load(std::memory_order_acquire);
            displayedIdx->store(slot, std::memory_order_release);

            // Schedule frame untuk VSYNC berikutnya
            int64_t t = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
            output->ScheduleVideoFrame(frames[slot], (BMDTimeValue)t, fd, ts);
            return S_OK;
        }

        HRESULT ScheduledPlaybackHasStopped() override { return S_OK; }
        HRESULT QueryInterface(REFIID, LPVOID*) override { return E_NOINTERFACE; }
        ULONG   AddRef()  override { return 1; }
        ULONG   Release() override { return 1; }
    } callback;

    callback.output      = deckLinkOutput;
    callback.frames      = videoFrames;
    callback.readyIdx    = &readyFrameIndex;
    callback.displayedIdx= &displayedIndex;
    callback.active      = &callbackActive;
    callback.nextTime    = &nextScheduleTime;
    callback.fd          = frameDuration;
    callback.ts          = timeScale;
    callback.numBufs     = NUM_BUFFERS;

    deckLinkOutput->SetScheduledFrameCompletionCallback(&callback);

    // ─── Pre-roll: antrian frame sebelum StartScheduledPlayback ────────────
    // DeckLink butuh minimal 1 frame dalam antrian sebelum bisa di-start.
    // Kita antri NUM_BUFFERS frame hitam untuk startup bersih.
    int64_t t = 0;
    for (int i = 0; i < NUM_BUFFERS; ++i, t += frameDuration) {
        deckLinkOutput->ScheduleVideoFrame(videoFrames[0], (BMDTimeValue)t, frameDuration, timeScale);
    }
    nextScheduleTime.store(t, std::memory_order_relaxed);

    // ─── Start hardware-scheduled playback ─────────────────────────────────
    if (deckLinkOutput->StartScheduledPlayback(0, timeScale, 1.0) != S_OK) {
        std::cerr << "[DeckLink Engine] Error: Failed to start scheduled playback." << std::endl;
        for (int i = 0; i < NUM_BUFFERS; ++i) if (videoFrames[i]) videoFrames[i]->Release();
        deckLinkOutput->DisableVideoOutput();
        deckLinkOutput->Release();
        targetDevice->Release();
        return 1;
    }

    // Signal Python: siap menerima frame dari stdin
    std::cout << "READY" << std::endl;
    fflush(stdout);
    std::cerr << "[DeckLink Engine] Scheduled SDI Output ACTIVE — Device " << targetDeviceIndex
              << " (" << modeStr << " " << width << "x" << height
              << " | fd=" << frameDuration << " ts=" << timeScale << ")" << std::endl;

    // ─── STDIN Reader (Main Thread) ─────────────────────────────────────────
    // Baca frame dari Python pipe, copy ke slot, publish atomic.
    // Callback DeckLink hardware yang mengambil frame ini di setiap VSYNC.
    std::vector<uint8_t> rawReadBuf(frameSize);
    int currentWriteSlot = 0;

    while (g_running) {
        size_t bytesRead = 0;
        while (bytesRead < frameSize && g_running) {
            ssize_t r = read(STDIN_FILENO, rawReadBuf.data() + bytesRead, frameSize - bytesRead);
            if (r <= 0) {
                if (r == 0) { g_running = false; break; }
                if (errno == EINTR) continue;
                g_running = false;
                break;
            }
            bytesRead += r;
        }

        if (bytesRead == frameSize && g_running) {
            // Cari slot yang TIDAK sedang di-display oleh callback
            int currentlyDisplayed = displayedIndex.load(std::memory_order_acquire);
            int nextSlot = (currentWriteSlot + 1) % NUM_BUFFERS;
            if (nextSlot == currentlyDisplayed) {
                nextSlot = (nextSlot + 1) % NUM_BUFFERS;
            }

            // Copy/Convert → BGRA ke frame slot
            // bgraInput=true: memcpy rows saja (FFmpeg pix_fmt=bgra, ~10x faster)
            // bgraInput=false: RGBA→BGRA swap per pixel
            CopyOrConvertToBGRA(rawReadBuf.data(), frameDataPtrs[nextSlot], width, height, noFlip, bgraInput);

            // Publish frame (lock-free atomic): callback DeckLink akan mengambilnya
            readyFrameIndex.store(nextSlot, std::memory_order_release);
            currentWriteSlot = nextSlot;
        }
    }

    // ─── Cleanup ────────────────────────────────────────────────────────────
    callbackActive.store(false, std::memory_order_release);
    deckLinkOutput->StopScheduledPlayback(0, nullptr, timeScale);
    // Tunggu max 200ms agar callback yang sedang berjalan selesai
    std::this_thread::sleep_for(std::chrono::milliseconds(200));

    std::cerr << "[DeckLink Engine] Stopping Scheduled SDI Output..." << std::endl;
    for (int i = 0; i < NUM_BUFFERS; ++i) {
        if (videoFrames[i]) videoFrames[i]->Release();
    }
    deckLinkOutput->DisableVideoOutput();
    deckLinkOutput->Release();
    targetDevice->Release();
    std::cerr << "[DeckLink Engine] SDI Output RELEASED cleanly." << std::endl;

    return 0;
}


// ─── main ─────────────────────────────────────────────────────────────────

int main(int argc, char** argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stdin, NULL, _IONBF, 0);

    if (argc < 2) {
        std::cerr << "Usage: decklink_output_engine --list\n"
                  << "       decklink_output_engine --stream <device_index> <mode_name> [--noflip] [--bgra]\n"
                  << "       decklink_output_engine --test <device_index> <mode_name>\n"
                  << "\n"
                  << "Flags:\n"
                  << "  --noflip   Skip vertical flip (for top-down video sources like FFmpeg native)\n"
                  << "  --bgra     Input is already BGRA (no R/B swap needed — ~10x faster converter)\n";
        return 1;
    }

    std::string arg1 = argv[1];

    if (arg1 == "--list") {
        return ListDevices();
    } else if (arg1 == "--stream") {
        int devIdx  = (argc > 2) ? std::stoi(argv[2]) : 0;
        std::string mode = (argc > 3) ? argv[3] : "1080p25";
        bool noFlip = false;
        bool bgraInput = false;
        for (int i = 4; i < argc; ++i) {
            std::string flag(argv[i]);
            if (flag == "--noflip")  noFlip    = true;
            if (flag == "--bgra")    bgraInput  = true;
        }
        return RunStream(devIdx, mode, noFlip, bgraInput);
    } else if (arg1 == "--test") {
        int devIdx  = (argc > 2) ? std::stoi(argv[2]) : 0;
        std::string mode = (argc > 3) ? argv[3] : "1080p25";

        IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
        if (!iterator) return 1;
        IDeckLink* deckLink = nullptr;
        int currentIdx = 0;
        IDeckLink* targetDevice = nullptr;

        while (iterator->Next(&deckLink) == S_OK) {
            if (currentIdx == devIdx) { targetDevice = deckLink; break; }
            deckLink->Release();
            currentIdx++;
        }
        iterator->Release();
        if (!targetDevice) return 1;

        IDeckLinkOutput_v14_2_1* out = nullptr;
        if (targetDevice->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&out) != S_OK || !out) return 1;

        int w = 1920, h = 1080;
        BMDTimeValue fd; BMDTimeScale ts;
        BMDDisplayMode dm = GetDisplayModeFromString(mode, w, h, fd, ts);

        out->EnableVideoOutput(dm, bmdVideoOutputFlagDefault);
        IDeckLinkMutableVideoFrame_v14_2_1* vf = nullptr;
        out->CreateVideoFrame(w, h, w * 4, bmdFormat8BitBGRA, bmdFrameFlagDefault, &vf);
        void* fb = nullptr;
        vf->GetBytes(&fb);
        GenerateColorBars((uint8_t*)fb, w, h);

        out->DisplayVideoFrameSync(vf);
        std::cout << "{\"status\": \"ok\", \"device\": " << devIdx << ", \"mode\": \"" << mode << "\"}" << std::endl;
        sleep(2);

        vf->Release();
        out->DisableVideoOutput();
        out->Release();
        targetDevice->Release();
        return 0;
    }

    return 0;
}

/*
 * decklink_output_engine.cpp — LoaderFlow Studio
 * ================================================
 * Scheduled Video Output mode (hardware-clocked).
 *
 * ARSITEKTUR BARU:
 *   - Pakai ScheduleVideoFrame() bukan DisplayVideoFrameSync()
 *   - DeckLink hardware clock yang mengatur timing — bukan kita
 *   - Frame pool 4 buah pre-allocated, recycled via callback
 *   - STDIN reader → ring buffer 2 slot (newest-wins)
 *   - StartScheduledPlayback() → hardware output locked to framerate
 *
 * Kenapa sebelumnya choppy + delay:
 *   - DisplayVideoFrameSync() = blocking per frame, menunggu hardware VSYNC
 *   - Tidak ada preroll → DeckLink output blank lalu burst
 *   - STDIN reader overwrite stagingBuf tanpa sync dengan display timing
 */

#include <iostream>
#include <vector>
#include <string>
#include <cstring>
#include <csignal>
#include <unistd.h>
#include <thread>
#include <mutex>
#include <condition_variable>
#include <atomic>
#include <queue>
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
    } else if (modeStr == "1080p2398" || modeStr == "23.98") {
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

// ─── Scheduled Output Callback ────────────────────────────────────────────

/*
 * FramePool: 4 pre-allocated IDeckLinkMutableVideoFrame untuk recycle.
 * DeckLink callback mengembalikan frame ke pool setelah hardware selesai
 * — tidak ada malloc di hot path.
 */
struct FramePool {
    std::mutex mu;
    std::queue<IDeckLinkMutableVideoFrame_v14_2_1*> free_frames;

    IDeckLinkMutableVideoFrame_v14_2_1* acquire() {
        std::unique_lock<std::mutex> lk(mu);
        if (free_frames.empty()) return nullptr;
        auto* f = free_frames.front();
        free_frames.pop();
        return f;
    }

    void release(IDeckLinkMutableVideoFrame_v14_2_1* f) {
        std::unique_lock<std::mutex> lk(mu);
        free_frames.push(f);
    }
};

/*
 * PixelRing: ring buffer 2 slot untuk STDIN→display pipeline.
 * STDIN writer selalu tulis ke slot kosong atau overwrite slot lama.
 * Display reader selalu ambil slot terbaru (newest-wins, tidak menumpuk).
 */
struct PixelRing {
    static constexpr int SLOTS = 2;
    std::mutex mu;
    std::condition_variable cv;
    std::vector<uint8_t> buf[SLOTS];
    bool has_new[SLOTS] = {false, false};
    int write_slot = 0;
    bool any_new = false;

    // Inisialisasi slot dengan ukuran frame
    void init(size_t frame_size) {
        for (int i = 0; i < SLOTS; i++) buf[i].resize(frame_size);
    }

    // STDIN thread tulis frame baru
    void push(const uint8_t* data, size_t sz) {
        std::unique_lock<std::mutex> lk(mu);
        memcpy(buf[write_slot].data(), data, sz);
        has_new[write_slot] = true;
        write_slot = (write_slot + 1) % SLOTS;
        any_new = true;
        cv.notify_one();
    }

    // Display thread ambil frame terbaru (return false jika timeout)
    bool pop(std::vector<uint8_t>& out, int timeout_ms) {
        std::unique_lock<std::mutex> lk(mu);
        if (!cv.wait_for(lk, std::chrono::milliseconds(timeout_ms), [this]{ return any_new || !g_running; })) {
            return false; // timeout — repeat last frame
        }
        if (!g_running) return false;

        // Ambil slot yang paling baru ditulis
        int read_slot = (write_slot + SLOTS - 1) % SLOTS;
        // Jika slot itu belum ada data, coba slot lain
        if (!has_new[read_slot]) {
            read_slot = write_slot % SLOTS;
        }
        if (!has_new[read_slot]) return false;

        memcpy(out.data(), buf[read_slot].data(), out.size());
        has_new[read_slot] = false;
        any_new = false;
        for (int i = 0; i < SLOTS; i++) if (has_new[i]) { any_new = true; break; }
        return true;
    }
};

/*
 * OutputCallback: dipanggil oleh DeckLink hardware tepat setiap frame boundary.
 * Ini adalah kunci smooth output — tidak ada manual sleep/VSYNC wait.
 */
class OutputCallback : public IDeckLinkVideoOutputCallback_v14_2_1 {
public:
    IDeckLinkOutput_v14_2_1* output;
    FramePool& pool;
    PixelRing& ring;
    BMDTimeValue frameDuration;
    BMDTimeScale timeScale;
    int width, height;
    bool noFlip;
    std::atomic<BMDTimeValue> nextScheduleTime{0};
    std::vector<uint8_t> lastFrame;  // hold-last-frame pada underrun

    OutputCallback(IDeckLinkOutput_v14_2_1* o, FramePool& p, PixelRing& r,
                   BMDTimeValue fd, BMDTimeScale ts, int w, int h, bool nf)
        : output(o), pool(p), ring(r), frameDuration(fd), timeScale(ts),
          width(w), height(h), noFlip(nf), lastFrame(w * h * 4, 0) {}

    // ScheduleNextFrame dipanggil sekali di awal dan dari callback untuk preroll
    void ScheduleNextFrame() {
        auto* frame = pool.acquire();
        if (!frame) return;  // pool habis — akan dipanggil lagi dari callback

        void* fb = nullptr;
        frame->GetBytes(&fb);
        uint8_t* dst = (uint8_t*)fb;

        // Ambil frame terbaru dari ring (timeout 2ms — jika kosong pakai last frame)
        std::vector<uint8_t> newFrame(width * height * 4);
        bool got = ring.pop(newFrame, 2);
        const uint8_t* src = got ? newFrame.data() : lastFrame.data();
        if (got) memcpy(lastFrame.data(), newFrame.data(), lastFrame.size());

        const size_t frameSize = width * height * 4;
        const size_t rowBytes = width * 4;

        if (noFlip) {
            // FFmpeg native: top-to-bottom, hanya RGBA→BGRA swap
            for (size_t i = 0; i < frameSize; i += 4) {
                dst[i+0] = src[i+2]; dst[i+1] = src[i+1];
                dst[i+2] = src[i+0]; dst[i+3] = src[i+3];
            }
        } else {
            // WebSocket push: WebGL readPixels bottom-to-top, flip + RGBA→BGRA
            for (int y = 0; y < height; ++y) {
                const uint8_t* sRow = src + (height - 1 - y) * rowBytes;
                uint8_t* dRow = dst + y * rowBytes;
                for (size_t x = 0; x < rowBytes; x += 4) {
                    dRow[x+0] = sRow[x+2]; dRow[x+1] = sRow[x+1];
                    dRow[x+2] = sRow[x+0]; dRow[x+3] = sRow[x+3];
                }
            }
        }

        BMDTimeValue t = nextScheduleTime.load();
        output->ScheduleVideoFrame(frame, t, frameDuration, timeScale);
        nextScheduleTime.store(t + frameDuration);
    }

    // DeckLink SDK memanggil ini tepat setelah frame ditampilkan
    HRESULT ScheduledFrameCompleted(IDeckLinkVideoFrame_v14_2_1* completedFrame,
                                    BMDOutputFrameCompletionResult result) override {
        (void)result;
        // Kembalikan frame ke pool
        pool.release(static_cast<IDeckLinkMutableVideoFrame_v14_2_1*>(completedFrame));
        // Schedule frame berikutnya
        if (g_running) ScheduleNextFrame();
        return S_OK;
    }

    HRESULT ScheduledPlaybackHasStopped() override { return S_OK; }

    // IUnknown boilerplate
    HRESULT QueryInterface(REFIID, LPVOID*) override { return E_NOINTERFACE; }
    ULONG AddRef() override { return 1; }
    ULONG Release() override { return 1; }
};

// ─── RunStream ───────────────────────────────────────────────────────────

static int RunStream(int targetDeviceIndex, const std::string& modeStr, bool noFlip = false) {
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

    // ─── Buat frame pool (4 frame pre-allocated) ───
    const size_t frameSize = width * height * 4;
    constexpr int POOL_SIZE = 4;
    FramePool pool;

    for (int i = 0; i < POOL_SIZE; i++) {
        IDeckLinkMutableVideoFrame_v14_2_1* f = nullptr;
        if (deckLinkOutput->CreateVideoFrame(width, height, width * 4,
                                              bmdFormat8BitBGRA, bmdFrameFlagDefault, &f) != S_OK) {
            std::cerr << "[DeckLink Engine] Error: Failed to create frame " << i << std::endl;
            deckLinkOutput->DisableVideoOutput();
            deckLinkOutput->Release();
            targetDevice->Release();
            return 1;
        }
        pool.free_frames.push(f);
    }

    // ─── Ring buffer STDIN→display ───
    PixelRing ring;
    ring.init(frameSize);

    // ─── Setup callback ───
    OutputCallback cb(deckLinkOutput, pool, ring, frameDuration, timeScale, width, height, noFlip);
    deckLinkOutput->SetScheduledFrameCompletionCallback(&cb);

    // ─── Preroll: schedule 3 color bar frames sebelum playback dimulai ───
    // DeckLink perlu minimal 2-3 frame di queue sebelum StartScheduledPlayback
    std::vector<uint8_t> barBuf(frameSize);
    GenerateColorBars(barBuf.data(), width, height);

    for (int i = 0; i < 3; i++) {
        auto* frame = pool.acquire();
        if (!frame) break;
        void* fb = nullptr;
        frame->GetBytes(&fb);
        memcpy(fb, barBuf.data(), frameSize);
        BMDTimeValue t = cb.nextScheduleTime.load();
        deckLinkOutput->ScheduleVideoFrame(frame, t, frameDuration, timeScale);
        cb.nextScheduleTime.store(t + frameDuration);
    }

    // ─── Start hardware-clocked playback ───
    if (deckLinkOutput->StartScheduledPlayback(0, timeScale, 1.0) != S_OK) {
        std::cerr << "[DeckLink Engine] Error: StartScheduledPlayback failed." << std::endl;
        deckLinkOutput->DisableVideoOutput();
        deckLinkOutput->Release();
        targetDevice->Release();
        return 1;
    }

    std::cerr << "[DeckLink Engine] SDI Output ACTIVE — Scheduled mode " << modeStr
              << " (hardware-clocked, " << frameDuration << "/" << timeScale << ")" << std::endl;
    std::cout << "READY" << std::endl;

    // ─── STDIN reader: baca frame 1-per-1 dan push ke ring buffer ───
    std::vector<uint8_t> readBuf(frameSize);
    while (g_running) {
        size_t bytesRead = 0;
        while (bytesRead < frameSize && g_running) {
            ssize_t r = read(STDIN_FILENO, readBuf.data() + bytesRead, frameSize - bytesRead);
            if (r <= 0) {
                if (r == 0) { g_running = false; break; }
                if (errno == EINTR) continue;
                g_running = false;
                break;
            }
            bytesRead += r;
        }

        if (bytesRead == frameSize && g_running) {
            ring.push(readBuf.data(), frameSize);
        }
    }

    // ─── Cleanup ───
    deckLinkOutput->StopScheduledPlayback(0, nullptr, timeScale);
    std::this_thread::sleep_for(std::chrono::milliseconds(100));

    // Release semua frame di pool
    while (!pool.free_frames.empty()) {
        pool.free_frames.front()->Release();
        pool.free_frames.pop();
    }

    deckLinkOutput->DisableVideoOutput();
    deckLinkOutput->SetScheduledFrameCompletionCallback(nullptr);
    deckLinkOutput->Release();
    targetDevice->Release();
    std::cerr << "[DeckLink Engine] SDI Output RELEASED cleanly." << std::endl;
    return 0;
}

// ─── main ─────────────────────────────────────────────────────────────────

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "Usage: decklink_output_engine --list\n"
                  << "       decklink_output_engine --stream <device_index> <mode_name> [--noflip]\n"
                  << "       decklink_output_engine --test <device_index> <mode_name>\n";
        return 1;
    }

    std::string arg1 = argv[1];

    if (arg1 == "--list") {
        return ListDevices();
    } else if (arg1 == "--stream") {
        int devIdx  = (argc > 2) ? std::stoi(argv[2]) : 0;
        std::string mode = (argc > 3) ? argv[3] : "1080p25";
        bool noFlip = false;
        for (int i = 4; i < argc; ++i) {
            if (std::string(argv[i]) == "--noflip") noFlip = true;
        }
        return RunStream(devIdx, mode, noFlip);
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

        // Test: pakai sync untuk static test pattern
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

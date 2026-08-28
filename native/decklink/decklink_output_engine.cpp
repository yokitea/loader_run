#include <iostream>
#include <vector>
#include <string>
#include <cstring>
#include <csignal>
#include <unistd.h>
#include <thread>
#include <mutex>
#include <atomic>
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

static BMDDisplayMode GetDisplayModeFromString(const std::string& modeStr, int& outWidth, int& outHeight, BMDTimeValue& outFrameDuration, BMDTimeScale& outTimeScale) {
    outWidth = 1920;
    outHeight = 1080;
    
    if (modeStr == "1080p24" || modeStr == "24") {
        outFrameDuration = 1000; outTimeScale = 24000;
        return bmdModeHD1080p24;
    } else if (modeStr == "1080p2398" || modeStr == "23.98" || modeStr == "23.976") {
        outFrameDuration = 1001; outTimeScale = 24000;
        return bmdModeHD1080p2398;
    } else if (modeStr == "1080p25" || modeStr == "25") {
        outFrameDuration = 1000; outTimeScale = 25000;
        return bmdModeHD1080p25;
    } else if (modeStr == "1080p2997" || modeStr == "29.97") {
        outFrameDuration = 1001; outTimeScale = 30000;
        return bmdModeHD1080p2997;
    } else if (modeStr == "1080p30" || modeStr == "30") {
        outFrameDuration = 1000; outTimeScale = 30000;
        return bmdModeHD1080p30;
    } else if (modeStr == "1080p50" || modeStr == "50") {
        outFrameDuration = 1000; outTimeScale = 50000;
        return bmdModeHD1080p50;
    } else if (modeStr == "1080p5994" || modeStr == "59.94") {
        outFrameDuration = 1001; outTimeScale = 60000;
        return bmdModeHD1080p5994;
    } else if (modeStr == "1080p60" || modeStr == "60") {
        outFrameDuration = 1000; outTimeScale = 60000;
        return bmdModeHD1080p6000;
    }
    
    outFrameDuration = 1000; outTimeScale = 25000;
    return bmdModeHD1080p25;
}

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
        CFStringRef modelNameCF = nullptr;
        CFStringRef displayNameCF = nullptr;
        
        std::string modelName = "Unknown DeckLink";
        std::string displayName = "DeckLink Device";

        if (deckLink->GetModelName(&modelNameCF) == S_OK && modelNameCF) {
            modelName = CFStringToStdString(modelNameCF);
            CFRelease(modelNameCF);
        }

        if (deckLink->GetDisplayName(&displayNameCF) == S_OK && displayNameCF) {
            displayName = CFStringToStdString(displayNameCF);
            CFRelease(displayNameCF);
        }

        bool canOutput = false;
        bool canInput = false;

        IDeckLinkOutput_v14_2_1* deckLinkOutput = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&deckLinkOutput) == S_OK && deckLinkOutput) {
            canOutput = true;
            deckLinkOutput->Release();
        }

        IDeckLinkInput_v14_2_1* deckLinkInput = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkInput_v14_2_1, (void**)&deckLinkInput) == S_OK && deckLinkInput) {
            canInput = true;
            deckLinkInput->Release();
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

static void GenerateColorBars(uint8_t* buffer, int width, int height) {
    uint8_t colors[7][4] = {
        {235, 235, 235, 255}, // White (75%)
        {235, 235,  16, 255}, // Yellow
        { 16, 235, 235, 255}, // Cyan
        { 16, 235,  16, 255}, // Green
        {235,  16, 235, 255}, // Magenta
        {235,  16,  16, 255}, // Red
        { 16,  16, 235, 255}  // Blue
    };

    int barWidth = width / 7;

    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            int barIdx = x / barWidth;
            if (barIdx > 6) barIdx = 6;
            
            int pixelOffset = (y * width + x) * 4;
            buffer[pixelOffset + 0] = colors[barIdx][2]; // Blue
            buffer[pixelOffset + 1] = colors[barIdx][1]; // Green
            buffer[pixelOffset + 2] = colors[barIdx][0]; // Red
            buffer[pixelOffset + 3] = colors[barIdx][3]; // Alpha
        }
    }
}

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
        if (currentIdx == targetDeviceIndex) {
            targetDevice = deckLink;
            break;
        }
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
        std::cerr << "[DeckLink Engine] Error: Device " << targetDeviceIndex << " does not support video output." << std::endl;
        targetDevice->Release();
        return 1;
    }

    int width = 1920, height = 1080;
    BMDTimeValue frameDuration;
    BMDTimeScale timeScale;
    BMDDisplayMode displayMode = GetDisplayModeFromString(modeStr, width, height, frameDuration, timeScale);

    BMDVideoOutputFlags outputFlags = bmdVideoOutputFlagDefault;
    if (deckLinkOutput->EnableVideoOutput(displayMode, outputFlags) != S_OK) {
        std::cerr << "[DeckLink Engine] Error: Failed to enable video output mode " << modeStr << std::endl;
        deckLinkOutput->Release();
        targetDevice->Release();
        return 1;
    }

    IDeckLinkMutableVideoFrame_v14_2_1* videoFrame = nullptr;
    if (deckLinkOutput->CreateVideoFrame(width, height, width * 4, bmdFormat8BitBGRA, bmdFrameFlagDefault, &videoFrame) != S_OK || !videoFrame) {
        std::cerr << "[DeckLink Engine] Error: Failed to create video frame buffer." << std::endl;
        deckLinkOutput->DisableVideoOutput();
        deckLinkOutput->Release();
        targetDevice->Release();
        return 1;
    }

    void* frameBytes = nullptr;
    videoFrame->GetBytes(&frameBytes);

    // Initial Test Pattern to confirm SDI connection
    GenerateColorBars((uint8_t*)frameBytes, width, height);
    deckLinkOutput->DisplayVideoFrameSync(videoFrame);

    std::cerr << "[DeckLink Engine] SDI Output ACTIVE on Device " << targetDeviceIndex << " (" << modeStr << " 1920x1080 BGRA)" << std::endl;
    std::cout << "READY" << std::endl;

    const size_t frameSize = width * height * 4;
    std::atomic<bool> hasNewFrame(false);
    std::mutex bufMutex;
    std::vector<uint8_t> stagingBuf(frameSize);

    // High-performance display worker thread that handles hardware VSYNC without blocking STDIN
    std::thread displayThread([&]() {
        std::vector<uint8_t> localBuf(frameSize);
        const size_t rowBytes = width * 4;

        while (g_running) {
            bool hasWork = false;
            if (hasNewFrame.load(std::memory_order_acquire)) {
                {
                    std::lock_guard<std::mutex> lock(bufMutex);
                    memcpy(localBuf.data(), stagingBuf.data(), frameSize);
                    hasNewFrame.store(false, std::memory_order_release);
                }
                hasWork = true;
            }

            if (hasWork) {
                const uint8_t* src = localBuf.data();
                uint8_t* dst = (uint8_t*)frameBytes;

                if (noFlip) {
                    // FFmpeg native mode: frames are top-to-bottom, only RGBA -> BGRA swap
                    for (size_t i = 0; i < frameSize; i += 4) {
                        dst[i + 0] = src[i + 2]; // B
                        dst[i + 1] = src[i + 1]; // G
                        dst[i + 2] = src[i + 0]; // R
                        dst[i + 3] = src[i + 3]; // A
                    }
                } else {
                    // WebSocket push mode: WebGL readPixels is bottom-to-top, flip vertically
                    for (int y = 0; y < height; ++y) {
                        const uint8_t* srcRow = src + (height - 1 - y) * rowBytes;
                        uint8_t* dstRow = dst + y * rowBytes;
                        for (size_t x = 0; x < rowBytes; x += 4) {
                            dstRow[x + 0] = srcRow[x + 2]; // B
                            dstRow[x + 1] = srcRow[x + 1]; // G
                            dstRow[x + 2] = srcRow[x + 0]; // R
                            dstRow[x + 3] = srcRow[x + 3]; // A
                        }
                    }
                }
                deckLinkOutput->DisplayVideoFrameSync(videoFrame);
            } else {
                usleep(1000); // 1ms sleep when idle
            }
        }
    });

    std::vector<uint8_t> readBuf(frameSize);
    while (g_running) {
        size_t bytesRead = 0;
        while (bytesRead < frameSize && g_running) {
            ssize_t r = read(STDIN_FILENO, readBuf.data() + bytesRead, frameSize - bytesRead);
            if (r <= 0) {
                if (r == 0) {
                    g_running = false;
                    break;
                }
                if (errno == EINTR) continue;
                g_running = false;
                break;
            }
            bytesRead += r;
        }

        if (bytesRead == frameSize) {
            std::lock_guard<std::mutex> lock(bufMutex);
            memcpy(stagingBuf.data(), readBuf.data(), frameSize);
            hasNewFrame.store(true, std::memory_order_release);
        }
    }

    if (displayThread.joinable()) {
        displayThread.join();
    }

    std::cerr << "[DeckLink Engine] Stopping SDI Output..." << std::endl;
    videoFrame->Release();
    deckLinkOutput->DisableVideoOutput();
    deckLinkOutput->Release();
    targetDevice->Release();
    std::cerr << "[DeckLink Engine] SDI Output RELEASED cleanly." << std::endl;

    return 0;
}

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "Usage: decklink_output_engine --list\n"
                  << "       decklink_output_engine --stream <device_index> <mode_name>\n"
                  << "       decklink_output_engine --test <device_index> <mode_name>\n";
        return 1;
    }

    std::string arg1 = argv[1];

    if (arg1 == "--list") {
        return ListDevices();
    } else if (arg1 == "--stream") {
        int devIdx = (argc > 2) ? std::stoi(argv[2]) : 0;
        std::string mode = (argc > 3) ? argv[3] : "1080p25";
        // --noflip flag: set when FFmpeg native mode (frames already top-to-bottom)
        bool noFlip = false;
        for (int i = 4; i < argc; ++i) {
            if (std::string(argv[i]) == "--noflip") noFlip = true;
        }
        return RunStream(devIdx, mode, noFlip);
    } else if (arg1 == "--test") {
        int devIdx = (argc > 2) ? std::stoi(argv[2]) : 0;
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

        IDeckLinkOutput_v14_2_1* deckLinkOutput = nullptr;
        if (targetDevice->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&deckLinkOutput) != S_OK || !deckLinkOutput) return 1;

        int width = 1920, height = 1080;
        BMDTimeValue fd; BMDTimeScale ts;
        BMDDisplayMode dm = GetDisplayModeFromString(mode, width, height, fd, ts);

        deckLinkOutput->EnableVideoOutput(dm, bmdVideoOutputFlagDefault);
        IDeckLinkMutableVideoFrame_v14_2_1* vf = nullptr;
        deckLinkOutput->CreateVideoFrame(width, height, width * 4, bmdFormat8BitBGRA, bmdFrameFlagDefault, &vf);

        void* fb = nullptr;
        vf->GetBytes(&fb);
        GenerateColorBars((uint8_t*)fb, width, height);
        deckLinkOutput->DisplayVideoFrameSync(vf);

        std::cout << "{\"status\": \"ok\", \"device\": " << devIdx << ", \"mode\": \"" << mode << "\"}" << std::endl;
        sleep(2);

        vf->Release();
        deckLinkOutput->DisableVideoOutput();
        deckLinkOutput->Release();
        targetDevice->Release();
        return 0;
    }

    return 0;
}

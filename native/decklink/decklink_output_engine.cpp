/*
 * decklink_output_engine.cpp — LoaderFlow Studio
 * ================================================
 * Ultra-Low-Latency, High-Performance SDI Output Engine.
 *
 * ARSITEKTUR "THE BRIDGE" (v3 — In-Memory Multithreaded Color Pipeline & UDP IPC):
 *   - Scheduled Output via StartScheduledPlayback() + ScheduledFrameCompleted() callback
 *   - Decoupled from FFmpeg: FFmpeg pure video decoder (flat raw stream via STDIN)
 *   - Real-time In-Memory Color Processing (Multithreaded CPU SIMD / AVX2 / Neon optimized):
 *       * White Balance (Temperature & Tint)
 *       * Exposure (EV Stops multiplier)
 *       * ASC CDL (Slope, Offset, Power, Saturation) with Contrast & Pivot
 *       * 3D LUT (.cube) Trilinear Interpolation with fast caching & blending
 *       * View Assists: Log (pure flat), Bypass, Mono, Blue-Only, False Color (15-zone), Zebra (45-degree)
 *   - Non-blocking UDP IPC Receiver on localhost port (default: 9099):
 *       * Receives JSON parameter updates (< 0.05ms)
 *       * Updates color state without restarting or interrupting video playback
 *       * When paused: immediately re-renders currently held raw frame for 0ms SDI feedback
 *   - Quad-buffer lock-free hardware output queue for jitter-free 24/25/30/50/60 fps
 */

#include <iostream>
#include <vector>
#include <string>
#include <sstream>
#include <fstream>
#include <cstring>
#include <csignal>
#include <cmath>
#include <algorithm>
#include <queue>
#include <deque>
#include <list>
#include <unordered_map>
#include <functional>
#include <unistd.h>
#include <thread>
#include <mutex>
#include <atomic>
#include <condition_variable>
#include <chrono>
#include <sys/un.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <filesystem>
#include <CoreFoundation/CoreFoundation.h>
#include <memory>

#include <ixwebsocket/IXWebSocketServer.h>
#include <ixwebsocket/IXNetSystem.h>

#ifdef ENABLE_METAL
#include "metal_color_grader.h"
#endif

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libswscale/swscale.h>
#include <libavutil/opt.h>
#include <libavutil/imgutils.h>
#include <libavutil/hwcontext.h>
#include <libavutil/pixdesc.h>
}

#ifdef __APPLE__
static enum AVPixelFormat g_vt_hw_pix_fmt = AV_PIX_FMT_VIDEOTOOLBOX;

static enum AVPixelFormat get_vt_hw_format(AVCodecContext *ctx, const enum AVPixelFormat *pix_fmts) {
    (void)ctx;
    for (const enum AVPixelFormat *p = pix_fmts; *p != -1; p++) {
        if (*p == g_vt_hw_pix_fmt) return *p;
    }
    return pix_fmts[0];
}
#endif

#include "DeckLinkAPI.h"
#include "DeckLinkAPIVideoOutput_v14_2_1.h"
#include "DeckLinkAPIVideoInput_v14_2_1.h"

// ─── macOS Zero-Copy GPU Texture Sharing via IOSurface & POSIX SHM ─────────
#if defined(__APPLE__)
#include <TargetConditionals.h>
#if TARGET_OS_MAC
#include <IOSurface/IOSurface.h>
#include <sys/mman.h>

struct SharedViewportHeader {
    uint32_t magic;                          // 0x5350464C ("SPFL")
    uint32_t width;                          // 1920
    uint32_t height;                         // 1080
    std::atomic<uint32_t> current_surface_id;// Atomic active IOSurfaceID
    std::atomic<uint64_t> frame_index;       // Monotonically incrementing counter
    int64_t  pts_microseconds;               // Presentation timestamp
};

static SharedViewportHeader* g_sharedHeader = nullptr;
static int g_shmFd = -1;
static const char* kSpeedFlowShmName = "/speedflow_viewport_shm";

static IOSurfaceRef g_iosurfaces[3] = { nullptr, nullptr, nullptr };
static uint32_t g_iosurface_ids[3] = { 0, 0, 0 };
static int g_iosurface_curr_idx = 0;
static std::mutex g_iosurface_mutex;

static void InitSharedIOSurfacesAndShmLocked(int w, int h) {
    // 1. Setup POSIX Shared Memory
    if (!g_sharedHeader) {
        g_shmFd = shm_open(kSpeedFlowShmName, O_CREAT | O_RDWR, 0666);
        if (g_shmFd >= 0) {
            ftruncate(g_shmFd, sizeof(SharedViewportHeader));
            void* ptr = mmap(nullptr, sizeof(SharedViewportHeader), PROT_READ | PROT_WRITE, MAP_SHARED, g_shmFd, 0);
            if (ptr != MAP_FAILED) {
                g_sharedHeader = static_cast<SharedViewportHeader*>(ptr);
                g_sharedHeader->magic = 0x5350464C;
                g_sharedHeader->width = w;
                g_sharedHeader->height = h;
                g_sharedHeader->current_surface_id.store(0, std::memory_order_relaxed);
                g_sharedHeader->frame_index.store(0, std::memory_order_relaxed);
                g_sharedHeader->pts_microseconds = 0;
                std::cout << "[DeckLink Engine] Shared memory viewport initialized: " << kSpeedFlowShmName << std::endl;
            } else {
                std::cerr << "[DeckLink Engine] Failed to mmap shared memory: " << strerror(errno) << std::endl;
            }
        } else {
            std::cerr << "[DeckLink Engine] Failed to shm_open: " << strerror(errno) << std::endl;
        }
    }

    // 2. Setup 3 Global IOSurface Buffers
    int bpe = 4;
    int pixelFmt = 'BGRA'; // kCVPixelFormatType_32BGRA
    size_t bytesPerRow = ((size_t)w * bpe + 255) & ~255;
    size_t allocSize = bytesPerRow * (size_t)h;

    for (int i = 0; i < 3; ++i) {
        if (g_iosurfaces[i]) {
            CFRelease(g_iosurfaces[i]);
            g_iosurfaces[i] = nullptr;
        }

        CFMutableDictionaryRef props = CFDictionaryCreateMutable(kCFAllocatorDefault, 8, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
        int wVal = w, hVal = h;
        CFNumberRef wNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberIntType, &wVal);
        CFNumberRef hNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberIntType, &hVal);
        CFNumberRef bpeNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberIntType, &bpe);
        CFNumberRef fmtNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberIntType, &pixelFmt);
        size_t bprVal = bytesPerRow;
        CFNumberRef bprNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberLongType, &bprVal);
        size_t szVal = allocSize;
        CFNumberRef szNum = CFNumberCreate(kCFAllocatorDefault, kCFNumberLongType, &szVal);

        CFDictionarySetValue(props, kIOSurfaceWidth, wNum);
        CFDictionarySetValue(props, kIOSurfaceHeight, hNum);
        CFDictionarySetValue(props, kIOSurfaceBytesPerElement, bpeNum);
        CFDictionarySetValue(props, kIOSurfacePixelFormat, fmtNum);
        CFDictionarySetValue(props, kIOSurfaceBytesPerRow, bprNum);
        CFDictionarySetValue(props, kIOSurfaceAllocSize, szNum);
        CFDictionarySetValue(props, kIOSurfaceIsGlobal, kCFBooleanTrue);

        g_iosurfaces[i] = IOSurfaceCreate(props);
        if (g_iosurfaces[i]) {
            g_iosurface_ids[i] = IOSurfaceGetID(g_iosurfaces[i]);
            std::cout << "[DeckLink Engine] IOSurface [" << i << "] allocated, ID: " << g_iosurface_ids[i] << std::endl;
        } else {
            std::cerr << "[DeckLink Engine] Failed to create IOSurface [" << i << "]" << std::endl;
        }

        CFRelease(wNum);
        CFRelease(hNum);
        CFRelease(bpeNum);
        CFRelease(fmtNum);
        CFRelease(bprNum);
        CFRelease(szNum);
        CFRelease(props);
    }
}

// Public entry: acquires the mutex then runs the locked body.
// PushFrameToSharedIOSurface already holds the mutex, so it must call
// InitSharedIOSurfacesAndShmLocked directly — calling this would self-deadlock
// on the non-recursive g_iosurface_mutex (macOS-only hang on first frame push
// when startup init was partial).
static void InitSharedIOSurfacesAndShm(int w, int h) {
    std::lock_guard<std::mutex> lock(g_iosurface_mutex);
    InitSharedIOSurfacesAndShmLocked(w, h);
}

static void PushFrameToSharedIOSurface(const uint8_t* bgra, int w, int h, int64_t ptsUs = 0) {
    if (!bgra || w <= 0 || h <= 0) return;
    std::lock_guard<std::mutex> lock(g_iosurface_mutex);
    if (!g_iosurfaces[0] || !g_sharedHeader) {
        InitSharedIOSurfacesAndShmLocked(w, h); // already hold g_iosurface_mutex
    }
    if (!g_iosurfaces[0] || !g_sharedHeader) return;

    int idx = g_iosurface_curr_idx;
    g_iosurface_curr_idx = (g_iosurface_curr_idx + 1) % 3;
    IOSurfaceRef surf = g_iosurfaces[idx];
    if (!surf) return;

    IOSurfaceLock(surf, 0, nullptr);
    void* base = IOSurfaceGetBaseAddress(surf);
    if (base) {
        size_t stride = IOSurfaceGetBytesPerRow(surf);
        size_t rowBytes = (size_t)w * 4;
        if (stride == rowBytes) {
            std::memcpy(base, bgra, rowBytes * h);
        } else {
            for (int y = 0; y < h; ++y) {
                std::memcpy((uint8_t*)base + y * stride, bgra + y * rowBytes, rowBytes);
            }
        }
    }
    IOSurfaceUnlock(surf, 0, nullptr);

    // Atomic memory barrier update for zero torn-reads
    uint32_t activeId = g_iosurface_ids[idx];
    g_sharedHeader->pts_microseconds = ptsUs;
    std::atomic_thread_fence(std::memory_order_release);
    g_sharedHeader->current_surface_id.store(activeId, std::memory_order_release);
    g_sharedHeader->frame_index.fetch_add(1, std::memory_order_release);
}
#endif
#endif

// ─── Flame-Style In-Memory RAM Frame Cache ─────────────────────────────────
// High-speed LRU Frame Store utilizing abundant system RAM (e.g. 64 GB Mac Pro)
// for sub-millisecond instantaneous scrubbing and 60fps jitter-free reverse playback.
struct RamCachedFrame {
    std::string key;
    std::vector<uint8_t> bgra;
    double pts = 0.0;
    int64_t frameIndex = 0;
};

class RamFrameCache {
private:
    std::mutex mtx;
    size_t maxFrames;
    size_t frameByteSize;
    // M4: hard RAM budget (dual with frame count). At 1080p the 600-frame cap
    // binds first (~4.9GB); at 4K (≈33MB/frame) 600 would be ~20GB without this.
    size_t maxByteCap;
    size_t totalBytes = 0;
    std::list<RamCachedFrame> lruList; // front = MRU, back = LRU
    std::unordered_map<std::string, std::list<RamCachedFrame>::iterator> indexMap;

public:
    RamFrameCache(size_t maxCount = 600, size_t fSize = 1920 * 1080 * 4,
                  size_t byteCap = 6ULL << 30)
        : maxFrames(maxCount), frameByteSize(fSize), maxByteCap(byteCap) {}

    static std::string makeKey(const std::string& path, int64_t frameIdx) {
        return path + "#" + std::to_string(frameIdx);
    }

    bool get(const std::string& path, int64_t frameIdx, uint8_t* dstBgra, double* outPts = nullptr) {
        if (!dstBgra || path.empty() || frameIdx < 0) return false;
        std::lock_guard<std::mutex> lock(mtx);
        std::string k = makeKey(path, frameIdx);
        auto it = indexMap.find(k);
        if (it == indexMap.end()) return false;

        // Move to front of LRU
        lruList.splice(lruList.begin(), lruList, it->second);
        std::memcpy(dstBgra, it->second->bgra.data(), frameByteSize);
        if (outPts) {
            *outPts = it->second->pts;
        }
        return true;
    }

    // Probes for closest frame within tolerance frames (e.g., +/- 1 frame)
    bool getClosest(const std::string& path, int64_t frameIdx, int tolerance, uint8_t* dstBgra, double* outPts = nullptr, int64_t* outActualIdx = nullptr, bool allowFuture = true) {
        if (!dstBgra || path.empty() || frameIdx < 0) return false;
        std::lock_guard<std::mutex> lock(mtx);
        for (int d = 0; d <= tolerance; ++d) {
            int64_t candidates[2];
            int candidateCount = 0;
            if (d == 0) {
                candidates[candidateCount++] = frameIdx;
            } else {
                candidates[candidateCount++] = frameIdx - d;
                if (allowFuture) {
                    candidates[candidateCount++] = frameIdx + d;
                }
            }
            for (int c = 0; c < candidateCount; ++c) {
                int64_t target = candidates[c];
                if (target < 0) continue;
                std::string k = makeKey(path, target);
                auto it = indexMap.find(k);
                if (it != indexMap.end()) {
                    lruList.splice(lruList.begin(), lruList, it->second);
                    std::memcpy(dstBgra, it->second->bgra.data(), frameByteSize);
                    if (outPts) *outPts = it->second->pts;
                    if (outActualIdx) *outActualIdx = target;
                    return true;
                }
            }
        }
        return false;
    }

    void put(const std::string& path, int64_t frameIdx, double pts, const uint8_t* srcBgra) {
        if (!srcBgra || path.empty() || frameIdx < 0) return;
        std::lock_guard<std::mutex> lock(mtx);
        std::string k = makeKey(path, frameIdx);
        auto it = indexMap.find(k);
        if (it != indexMap.end()) {
            std::memcpy(it->second->bgra.data(), srcBgra, frameByteSize);
            it->second->pts = pts;
            lruList.splice(lruList.begin(), lruList, it->second);
            return;
        }

        // M4: evict until BOTH budgets fit — frame count AND total bytes.
        // Prefer buffer-reuse (no malloc/free thrash) while over capacity.
        while (!lruList.empty() &&
               (lruList.size() >= maxFrames || (totalBytes + frameByteSize) > maxByteCap)) {
            auto last = std::prev(lruList.end());
            indexMap.erase(last->key);
            if (totalBytes >= frameByteSize) totalBytes -= frameByteSize;
            last->key = k;
            last->frameIndex = frameIdx;
            last->pts = pts;
            if (last->bgra.size() != frameByteSize) last->bgra.resize(frameByteSize);
            std::memcpy(last->bgra.data(), srcBgra, frameByteSize);
            totalBytes += frameByteSize;
            lruList.splice(lruList.begin(), lruList, last);
            indexMap[k] = lruList.begin();
            return;
        }

        // Insert new entry at front (initial growth up to maxFrames / maxByteCap)
        lruList.emplace_front();
        auto& entry = lruList.front();
        entry.key = k;
        entry.frameIndex = frameIdx;
        entry.pts = pts;
        entry.bgra.resize(frameByteSize);
        std::memcpy(entry.bgra.data(), srcBgra, frameByteSize);
        totalBytes += frameByteSize;
        indexMap[k] = lruList.begin();
    }

    bool has(const std::string& path, int64_t frameIdx) {
        if (path.empty() || frameIdx < 0) return false;
        std::lock_guard<std::mutex> lock(mtx);
        return indexMap.find(makeKey(path, frameIdx)) != indexMap.end();
    }

    size_t size() {
        std::lock_guard<std::mutex> lock(mtx);
        return lruList.size();
    }

    void clear() {
        std::lock_guard<std::mutex> lock(mtx);
        indexMap.clear();
        lruList.clear();
        totalBytes = 0; // M4
    }
};

// ─── Direct In-Memory Video Decoder (FFmpeg C API) ──────────────────────────

struct VideoDecoder {
    mutable std::recursive_mutex opMutex;
    AVFormatContext* fmt_ctx = nullptr;
    AVCodecContext* codec_ctx = nullptr;
    AVBufferRef* hw_device_ctx = nullptr;
    AVStream* stream = nullptr;
    SwsContext* sws_ctx = nullptr;
    int video_stream_index = -1;
    AVPacket* packet = nullptr;
    AVFrame* raw_frame = nullptr;
    AVFrame* sw_frame = nullptr;
    int target_width = 1920;
    int target_height = 1080;
    std::string opened_path = "";
    double duration_sec = 0.0;
    double current_pts_sec = 0.0;
    bool is_hw_accel = false;
    bool has_cached_frame = false;
    int cur_in_w = 0;
    int cur_in_h = 0;
    int cur_in_fmt = -1;

    void scaleFrameToBgra(AVFrame* in_frame, uint8_t* dst_bgra) {
        if (!in_frame || !dst_bgra) return;
        AVFrame* f = in_frame;
#ifdef __APPLE__
        if (in_frame->format == AV_PIX_FMT_VIDEOTOOLBOX) {
            if (sw_frame && av_hwframe_transfer_data(sw_frame, in_frame, 0) == 0) {
                f = sw_frame;
            }
        }
#endif

        if (!sws_ctx || cur_in_w != f->width || cur_in_h != f->height || cur_in_fmt != f->format) {
            if (sws_ctx) sws_freeContext(sws_ctx);
            sws_ctx = sws_getContext(
                f->width, f->height, (AVPixelFormat)f->format,
                target_width, target_height, AV_PIX_FMT_BGRA,
                SWS_BILINEAR, nullptr, nullptr, nullptr
            );
            if (sws_ctx) {
                int in_full = (codec_ctx && codec_ctx->color_range == AVCOL_RANGE_JPEG) ? 1 : 0;
                int out_full = 1; // BGRA for DeckLink hardware is full range [0..255]
                int brightness = 0, contrast = 1 << 16, saturation = 1 << 16;
                bool isBt709 = (codec_ctx && (codec_ctx->colorspace == AVCOL_SPC_BT709 || codec_ctx->height >= 720));
                const int* inv_table = sws_getCoefficients(isBt709 ? SWS_CS_ITU709 : SWS_CS_ITU601);
                const int* table = sws_getCoefficients(SWS_CS_DEFAULT);
                sws_setColorspaceDetails(sws_ctx, inv_table, in_full, table, out_full, brightness, contrast, saturation);
            }
            cur_in_w = f->width;
            cur_in_h = f->height;
            cur_in_fmt = f->format;
        }

        if (sws_ctx) {
            uint8_t* dst_data[4] = { dst_bgra, nullptr, nullptr, nullptr };
            int dst_linesize[4] = { target_width * 4, 0, 0, 0 };
            sws_scale(sws_ctx, f->data, f->linesize, 0, f->height, dst_data, dst_linesize);
        }

#ifdef __APPLE__
        if (in_frame->format == AV_PIX_FMT_VIDEOTOOLBOX && sw_frame) {
            av_frame_unref(sw_frame);
        }
#endif
    }

    bool open(const std::string& path, int outW = 1920, int outH = 1080) {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (path.empty()) return false;
        if (opened_path == path && fmt_ctx != nullptr) return true;
        close();

        target_width = outW;
        target_height = outH;

        AVDictionary* opts = nullptr;
        if (path.rfind("rtsp://", 0) == 0 || path.rfind("http://", 0) == 0) {
            av_dict_set(&opts, "rtsp_transport", "tcp", 0);
            av_dict_set(&opts, "stimeout", "3000000", 0); // 3 sec timeout
            av_dict_set(&opts, "max_delay", "500000", 0); // 500ms max delay
            av_dict_set(&opts, "fflags", "nobuffer", 0);
        }

        if (avformat_open_input(&fmt_ctx, path.c_str(), nullptr, &opts) < 0) {
            if (opts) av_dict_free(&opts);
            std::cerr << "[VideoDecoder] Failed to open: " << path << std::endl;
            return false;
        }
        if (opts) av_dict_free(&opts);

        if (avformat_find_stream_info(fmt_ctx, nullptr) < 0) {
            std::cerr << "[VideoDecoder] Failed to find stream info: " << path << std::endl;
            close();
            return false;
        }

        video_stream_index = av_find_best_stream(fmt_ctx, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
        if (video_stream_index < 0) {
            std::cerr << "[VideoDecoder] No video stream found: " << path << std::endl;
            close();
            return false;
        }

        stream = fmt_ctx->streams[video_stream_index];
        const AVCodec* codec = avcodec_find_decoder(stream->codecpar->codec_id);
        if (!codec) {
            std::cerr << "[VideoDecoder] Decoder not found for codec ID " << stream->codecpar->codec_id << std::endl;
            close();
            return false;
        }

        codec_ctx = avcodec_alloc_context3(codec);
        if (!codec_ctx) {
            close();
            return false;
        }

        if (avcodec_parameters_to_context(codec_ctx, stream->codecpar) < 0) {
            close();
            return false;
        }

        // Multi-threaded decoding: Enable all available CPU cores for maximum decoding throughput
        codec_ctx->thread_count = 0; // auto detect all CPU cores
        if (codec->capabilities & AV_CODEC_CAP_FRAME_THREADS) {
            codec_ctx->thread_type = FF_THREAD_FRAME | FF_THREAD_SLICE;
        } else if (codec->capabilities & AV_CODEC_CAP_SLICE_THREADS) {
            codec_ctx->thread_type = FF_THREAD_SLICE;
        }

        // Hardware acceleration: Enable Apple VideoToolbox specifically for H.264 (8-bit) and HEVC (8/10-bit)
        is_hw_accel = false;
#ifdef __APPLE__
        bool is_h264_10bit = false;
        if (stream->codecpar->codec_id == AV_CODEC_ID_H264) {
            if (stream->codecpar->format == AV_PIX_FMT_YUV420P10LE ||
                stream->codecpar->format == AV_PIX_FMT_YUV420P10BE ||
                stream->codecpar->format == AV_PIX_FMT_YUV422P10LE ||
                stream->codecpar->format == AV_PIX_FMT_YUV444P10LE ||
                stream->codecpar->bits_per_raw_sample > 8) {
                is_h264_10bit = true;
            }
        }

        if ((stream->codecpar->codec_id == AV_CODEC_ID_H264 && !is_h264_10bit) ||
            stream->codecpar->codec_id == AV_CODEC_ID_HEVC) {
            int err = av_hwdevice_ctx_create(&hw_device_ctx, AV_HWDEVICE_TYPE_VIDEOTOOLBOX, nullptr, nullptr, 0);
            if (err >= 0) {
                codec_ctx->hw_device_ctx = av_buffer_ref(hw_device_ctx);
                codec_ctx->get_format = get_vt_hw_format;
                is_hw_accel = true;
                std::cerr << "[VideoDecoder] Apple VideoToolbox GPU Hardware Acceleration ACTIVE for: " 
                          << codec->name << (stream->codecpar->codec_id == AV_CODEC_ID_HEVC ? " (HEVC/H.265)" : " (H.264/AVC)") << std::endl;
            } else {
                std::cerr << "[VideoDecoder] Failed to initialize VideoToolbox context, falling back to CPU decoding" << std::endl;
            }
        }
#endif

        if (avcodec_open2(codec_ctx, codec, nullptr) < 0) {
            std::cerr << "[VideoDecoder] Failed to open codec: " << codec->name << std::endl;
            close();
            return false;
        }

        packet = av_packet_alloc();
        raw_frame = av_frame_alloc();
        sw_frame = av_frame_alloc();
        opened_path = path;

        if (target_width <= 0 && codec_ctx) target_width = codec_ctx->width;
        if (target_height <= 0 && codec_ctx) target_height = codec_ctx->height;

        if (fmt_ctx->duration > 0) {
            duration_sec = (double)fmt_ctx->duration / (double)AV_TIME_BASE;
        } else if (stream->duration > 0) {
            duration_sec = (double)stream->duration * av_q2d(stream->time_base);
        } else {
            duration_sec = 0.0;
        }

        std::cerr << "[VideoDecoder] Opened " << path << " (" << codec_ctx->width << "x" << codec_ctx->height 
                  << " -> " << target_width << "x" << target_height << " BGRA, dur=" << duration_sec << "s"
                  << (is_hw_accel ? ", HW: VideoToolbox" : ", SW: Multi-Core CPU") << ")" << std::endl;
        return true;
    }

    bool decodeNextFrame(uint8_t* dst_bgra) {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (!fmt_ctx || !codec_ctx || !raw_frame || !packet || !dst_bgra) return false;

        if (has_cached_frame) {
            has_cached_frame = false;
            scaleFrameToBgra(raw_frame, dst_bgra);
            return true;
        }

        while (true) {
            // Check if decoder already has frames ready to output
            int ret = avcodec_receive_frame(codec_ctx, raw_frame);
            if (ret == 0) {
                scaleFrameToBgra(raw_frame, dst_bgra);
                if (raw_frame->best_effort_timestamp != AV_NOPTS_VALUE && stream) {
                    current_pts_sec = (double)raw_frame->best_effort_timestamp * av_q2d(stream->time_base);
                } else {
                    double fps = getFramerate();
                    current_pts_sec += (fps > 1.0 ? 1.0 / fps : 0.04);
                }
                return true;
            } else if (ret == AVERROR_EOF) {
                return false;
            }

            // Read packet from file
            int r = av_read_frame(fmt_ctx, packet);
            if (r < 0) {
                // Flush decoder at EOF
                avcodec_send_packet(codec_ctx, nullptr);
                ret = avcodec_receive_frame(codec_ctx, raw_frame);
                if (ret == 0) {
                    scaleFrameToBgra(raw_frame, dst_bgra);
                    if (raw_frame->best_effort_timestamp != AV_NOPTS_VALUE && stream) {
                        current_pts_sec = (double)raw_frame->best_effort_timestamp * av_q2d(stream->time_base);
                    } else {
                        double fps = getFramerate();
                        current_pts_sec += (fps > 1.0 ? 1.0 / fps : 0.04);
                    }
                    return true;
                }
                return false;
            }

            if (packet->stream_index == video_stream_index) {
                avcodec_send_packet(codec_ctx, packet);
            }
            av_packet_unref(packet);
        }
    }

    static inline double snapStandardFps(double fps) {
        if (std::fabs(fps - (24000.0 / 1001.0)) < 0.03) return 24000.0 / 1001.0;
        if (std::fabs(fps - 24.0) < 0.03) return 24.0;
        if (std::fabs(fps - 25.0) < 0.05) return 25.0;
        if (std::fabs(fps - (30000.0 / 1001.0)) < 0.03) return 30000.0 / 1001.0;
        if (std::fabs(fps - 30.0) < 0.03) return 30.0;
        if (std::fabs(fps - 50.0) < 0.05) return 50.0;
        if (std::fabs(fps - (60000.0 / 1001.0)) < 0.03) return 60000.0 / 1001.0;
        if (std::fabs(fps - 60.0) < 0.03) return 60.0;
        return fps;
    }

    double getFramerate() const {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (stream) {
            // In FFmpeg, r_frame_rate is the nominal stream rate (24, 25, 29.97, etc.).
            // Prioritize r_frame_rate over avg_frame_rate because container calculation
            // artifacts often make avg_frame_rate slightly non-integer (e.g. 11250/449 = 25.056 fps).
            if (stream->r_frame_rate.num > 0 && stream->r_frame_rate.den > 0) {
                double fps = av_q2d(stream->r_frame_rate);
                if (fps > 1.0 && fps < 240.0) return snapStandardFps(fps);
            }
            if (stream->avg_frame_rate.num > 0 && stream->avg_frame_rate.den > 0) {
                double fps = av_q2d(stream->avg_frame_rate);
                if (fps > 1.0 && fps < 240.0) return snapStandardFps(fps);
            }
        }
        return 25.0;
    }

    int getNativeWidth() const { return codec_ctx ? codec_ctx->width : target_width; }
    int getNativeHeight() const { return codec_ctx ? codec_ctx->height : target_height; }
    int getTargetWidth() const { return target_width; }
    int getTargetHeight() const { return target_height; }

    void seekKeyframeOnly(double seconds) {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (!fmt_ctx || video_stream_index < 0) return;
        int64_t target_ts = 0;
        double tb = (stream) ? av_q2d(stream->time_base) : (1.0 / AV_TIME_BASE);
        if (stream) {
            target_ts = (int64_t)(seconds / tb);
        } else {
            target_ts = (int64_t)(seconds * AV_TIME_BASE);
        }

        if (seconds <= 0.001) {
            avformat_seek_file(fmt_ctx, video_stream_index, INT64_MIN, 0, 0, 0);
        } else {
            if (av_seek_frame(fmt_ctx, video_stream_index, target_ts, AVSEEK_FLAG_BACKWARD) < 0) {
                avformat_seek_file(fmt_ctx, video_stream_index, INT64_MIN, target_ts, target_ts, 0);
            }
        }
        if (codec_ctx) {
            avcodec_flush_buffers(codec_ctx);
        }

        current_pts_sec = seconds;
        has_cached_frame = false;
    }

    void seek(double seconds, const std::atomic<bool>* abortFlag = nullptr) {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (!fmt_ctx || video_stream_index < 0) return;
        int64_t target_ts = 0;
        double tb = (stream) ? av_q2d(stream->time_base) : (1.0 / AV_TIME_BASE);
        if (stream) {
            target_ts = (int64_t)(seconds / tb);
        } else {
            target_ts = (int64_t)(seconds * AV_TIME_BASE);
        }

        if (seconds <= 0.001) {
            avformat_seek_file(fmt_ctx, video_stream_index, INT64_MIN, 0, 0, 0);
        } else {
            av_seek_frame(fmt_ctx, video_stream_index, target_ts, AVSEEK_FLAG_BACKWARD);
        }
        if (codec_ctx) {
            avcodec_flush_buffers(codec_ctx);
        }

        current_pts_sec = seconds;
        has_cached_frame = false;

        // Frame-accurate GOP preroll: decode forward until reaching exact target PTS
        double fps = getFramerate();
        double frame_dur = (fps > 1.0) ? (1.0 / fps) : 0.04;
        double target_threshold = std::max(0.0, seconds - (frame_dur * 0.5));

        while (true) {
            // Seek preemption: abort immediately if a newer seek request arrived!
            if (abortFlag && abortFlag->load(std::memory_order_relaxed)) {
                break;
            }

            int ret = avcodec_receive_frame(codec_ctx, raw_frame);
            if (ret == 0) {
                double pts = 0.0;
                if (raw_frame->best_effort_timestamp != AV_NOPTS_VALUE && stream) {
                    pts = (double)raw_frame->best_effort_timestamp * tb;
                } else {
                    pts = current_pts_sec;
                }
                if (pts >= target_threshold || seconds <= 0.001) {
                    current_pts_sec = (seconds <= 0.001) ? 0.0 : pts;
                    has_cached_frame = true;
                    break;
                }
            } else if (ret == AVERROR(EAGAIN)) {
                int r = av_read_frame(fmt_ctx, packet);
                if (r >= 0) {
                    if (packet->stream_index == video_stream_index) {
                        avcodec_send_packet(codec_ctx, packet);
                    }
                    av_packet_unref(packet);
                } else {
                    break;
                }
            } else {
                break;
            }
        }
    }

    void close() {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (sw_frame)      { av_frame_free(&sw_frame); sw_frame = nullptr; }
        if (raw_frame)     { av_frame_free(&raw_frame); raw_frame = nullptr; }
        if (packet)        { av_packet_free(&packet); packet = nullptr; }
        if (sws_ctx)       { sws_freeContext(sws_ctx); sws_ctx = nullptr; }
        if (codec_ctx)     { avcodec_free_context(&codec_ctx); codec_ctx = nullptr; }
        if (hw_device_ctx) { av_buffer_unref(&hw_device_ctx); hw_device_ctx = nullptr; }
        if (fmt_ctx)       { avformat_close_input(&fmt_ctx); fmt_ctx = nullptr; }
        video_stream_index = -1;
        stream = nullptr;
        opened_path = "";
        duration_sec = 0.0;
        current_pts_sec = 0.0;
        is_hw_accel = false;
        has_cached_frame = false;
        cur_in_w = 0;
        cur_in_h = 0;
        cur_in_fmt = -1;
    }

    ~VideoDecoder() {
        close();
    }
};

// ─── Thread-Safe LRU Video Decoder Cache & Background Preload ───────────────

class DecoderCache {
private:
    std::mutex cacheMutex;
    struct Entry {
        std::string path;
        std::shared_ptr<VideoDecoder> decoder;
    };
    std::list<Entry> lruList;
    std::unordered_map<std::string, std::list<Entry>::iterator> cacheMap;
    size_t maxCapacity;

    // M1: owned preload threads — NEVER detach. decoderCache is a RunStream
    // stack local; a detached thread capturing `this` can outlive the cache
    // (UAF on cacheMutex/lruList) and call dec->seek() on a dying decoder.
    // Join all jobs in shutdown()/dtor so lifetime is bounded by this scope.
    struct PreloadJob {
        std::thread th;
        std::atomic<bool> done{false};
    };
    std::mutex jobMutex;
    std::vector<std::shared_ptr<PreloadJob>> jobs;
    std::atomic<bool> stopping{false};

    void reapDoneJobsLocked() {
        for (auto it = jobs.begin(); it != jobs.end(); ) {
            if ((*it)->done.load(std::memory_order_acquire)) {
                if ((*it)->th.joinable()) (*it)->th.join();
                it = jobs.erase(it);
            } else {
                ++it;
            }
        }
    }

public:
    DecoderCache(size_t capacity = 12) : maxCapacity(capacity) {}

    ~DecoderCache() { shutdown(); }

    // M1: stop + join every outstanding preload before this object dies.
    void shutdown() {
        stopping.store(true, std::memory_order_release);
        std::vector<std::shared_ptr<PreloadJob>> toJoin;
        {
            std::lock_guard<std::mutex> lk(jobMutex);
            toJoin.swap(jobs);
        }
        for (auto& j : toJoin) {
            if (j && j->th.joinable()) j->th.join();
        }
    }

    std::shared_ptr<VideoDecoder> getOrOpen(const std::string& path, int outW, int outH) {
        if (path.empty()) return nullptr;
        std::lock_guard<std::mutex> lk(cacheMutex);
        auto it = cacheMap.find(path);
        if (it != cacheMap.end()) {
            lruList.splice(lruList.begin(), lruList, it->second);
            return it->second->decoder;
        }

        auto dec = std::make_shared<VideoDecoder>();
        if (!dec->open(path, outW, outH)) {
            return nullptr;
        }

        if (lruList.size() >= maxCapacity) {
            auto& old = lruList.back();
            cacheMap.erase(old.path);
            lruList.pop_back();
        }

        lruList.push_front({path, dec});
        cacheMap[path] = lruList.begin();
        return dec;
    }

    std::shared_ptr<VideoDecoder> getIfOpen(const std::string& path) {
        if (path.empty()) return nullptr;
        std::lock_guard<std::mutex> lk(cacheMutex);
        auto it = cacheMap.find(path);
        if (it != cacheMap.end()) {
            lruList.splice(lruList.begin(), lruList, it->second);
            return it->second->decoder;
        }
        return nullptr;
    }

    void preload(const std::string& path, int outW, int outH, double targetT = 0.0) {
        if (path.empty() || stopping.load(std::memory_order_acquire)) return;
        std::lock_guard<std::mutex> lk(jobMutex);
        reapDoneJobsLocked();
        if (stopping.load(std::memory_order_acquire)) return;
        // Cap concurrent preloads — drop rather than stack unbounded joinable threads.
        if (jobs.size() >= 4) return;

        auto job = std::make_shared<PreloadJob>();
        job->th = std::thread([this, job, path, outW, outH, targetT]() {
            if (!stopping.load(std::memory_order_acquire)) {
                auto dec = getOrOpen(path, outW, outH);
                if (dec && targetT >= 0.0 && !stopping.load(std::memory_order_acquire)) {
                    dec->seek(targetT);
                }
            }
            job->done.store(true, std::memory_order_release);
        });
        jobs.push_back(job);
    }

    void clear() {
        std::lock_guard<std::mutex> lk(cacheMutex);
        lruList.clear();
        cacheMap.clear();
    }
};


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

    // 720p Progressive
    if (modeStr == "720p50") {
        outWidth = 1280; outHeight = 720;
        outFrameDuration = 1000; outTimeScale = 50000; return bmdModeHD720p50;
    } else if (modeStr == "720p5994" || modeStr == "720p59.94") {
        outWidth = 1280; outHeight = 720;
        outFrameDuration = 1001; outTimeScale = 60000; return bmdModeHD720p5994;
    } else if (modeStr == "720p60") {
        outWidth = 1280; outHeight = 720;
        outFrameDuration = 1000; outTimeScale = 60000; return bmdModeHD720p60;
    }
    // 1080p Progressive
    else if (modeStr == "1080p2398" || modeStr == "1080p23.98" || modeStr == "23.98" || modeStr == "23.976") {
        outFrameDuration = 1001; outTimeScale = 24000; return bmdModeHD1080p2398;
    } else if (modeStr == "1080p24" || modeStr == "24") {
        outFrameDuration = 1000; outTimeScale = 24000; return bmdModeHD1080p24;
    } else if (modeStr == "1080p25" || modeStr == "25") {
        outFrameDuration = 1000; outTimeScale = 25000; return bmdModeHD1080p25;
    } else if (modeStr == "1080p2997" || modeStr == "1080p29.97" || modeStr == "29.97") {
        outFrameDuration = 1001; outTimeScale = 30000; return bmdModeHD1080p2997;
    } else if (modeStr == "1080p30" || modeStr == "30") {
        outFrameDuration = 1000; outTimeScale = 30000; return bmdModeHD1080p30;
    } else if (modeStr == "1080p50" || modeStr == "50") {
        outFrameDuration = 1000; outTimeScale = 50000; return bmdModeHD1080p50;
    } else if (modeStr == "1080p5994" || modeStr == "1080p59.94" || modeStr == "59.94") {
        outFrameDuration = 1001; outTimeScale = 60000; return bmdModeHD1080p5994;
    } else if (modeStr == "1080p60" || modeStr == "60") {
        outFrameDuration = 1000; outTimeScale = 60000; return bmdModeHD1080p6000;
    }
    // 1080i Interlaced
    else if (modeStr == "1080i50") {
        outFrameDuration = 1000; outTimeScale = 25000; return bmdModeHD1080i50;
    } else if (modeStr == "1080i5994" || modeStr == "1080i59.94") {
        outFrameDuration = 1001; outTimeScale = 30000; return bmdModeHD1080i5994;
    } else if (modeStr == "1080i60") {
        outFrameDuration = 1000; outTimeScale = 30000; return bmdModeHD1080i6000;
    }

    outFrameDuration = 1000; outTimeScale = 25000;
    return bmdModeHD1080p25;
}

// ─── Color Grading & View Assist State ─────────────────────────────────────

struct CurvePoint {
    float x = 0.0f;
    float y = 0.0f;
};

struct ColorParams {
    double time = 0.0;
    int64_t frame = 0;
    std::string view_mode = "lut1";      // "lut1", "log", "false_color", "zebra", "blue_only", "mono"
    bool bypass = false;
    std::string zebra_mode = "highlights"; // "highlights", "skin", "gray"
    std::string log_format = "sony_slog3";
    int log_format_idx = 3;               // 0=LogC3, 1=LogC4, 2=Log3G10, 3=S-Log3, 4=BMD Gen5, etc.
    float exposure = 0.0f;
    float contrast = 1.0f;
    float pivot = 0.18f;
    float temperature = 0.0f;
    float tint = 0.0f;
    float highlights = 0.0f;
    float shadows = 0.0f;
    float slope[3] = {1.0f, 1.0f, 1.0f};
    float offset[3] = {0.0f, 0.0f, 0.0f};
    float power[3] = {1.0f, 1.0f, 1.0f};
    float saturation = 1.0f;
    std::string lut_path = "";
    float lut_mix = 1.0f;
    std::vector<CurvePoint> curve_master;
    std::vector<CurvePoint> curve_r;
    std::vector<CurvePoint> curve_g;
    std::vector<CurvePoint> curve_b;
};

// ─── 3D LUT (.cube) Structure & Fast Trilinear Sampler ──────────────────────

struct LUTCube {
    int size = 0;
    std::vector<float> table; // size * size * size * 3 (R, G, B)
    std::string loaded_path = "";

    void clear() {
        size = 0;
        table.clear();
        loaded_path = "";
    }

    bool load(const std::string& path) {
        if (path.empty()) {
            clear();
            return true;
        }
        if (path == loaded_path && size > 0) return true;
        clear();
        std::ifstream file(path);
        if (!file.is_open()) return false;

        std::string line;
        int parsed_size = 0;
        std::vector<float> parsed_table;

        while (std::getline(file, line)) {
            // Trim whitespace
            size_t first = line.find_first_not_of(" \t\r\n");
            if (first == std::string::npos) continue;
            size_t last = line.find_last_not_of(" \t\r\n");
            std::string s = line.substr(first, (last - first + 1));

            if (s.empty() || s[0] == '#') continue;

            // Header keyword lines (starts with an alpha letter)
            char c0 = s[0];
            if ((c0 >= 'A' && c0 <= 'Z') || (c0 >= 'a' && c0 <= 'z')) {
                std::string upper_s = s;
                std::transform(upper_s.begin(), upper_s.end(), upper_s.begin(), [](unsigned char c){ return std::toupper(c); });

                if (upper_s.find("LUT_3D_SIZE") == 0 || upper_s.find("3DLUTSIZE") == 0 || upper_s.find("3D_LUT_SIZE") == 0 || upper_s.find("LUT3DSIZE") == 0) {
                    size_t space_pos = s.find_first_of(" \t");
                    if (space_pos != std::string::npos) {
                        int sz = std::atoi(s.c_str() + space_pos);
                        if (sz > 0 && sz <= 129) {
                            parsed_size = sz;
                            parsed_table.reserve(parsed_size * parsed_size * parsed_size * 3);
                        }
                    }
                    continue;
                }

                if (upper_s.find("TITLE") == 0 || upper_s.find("DOMAIN_") == 0 || upper_s.find("LUT_1D_SIZE") == 0 || upper_s.find("1DLUTSIZE") == 0) {
                    continue;
                }
            }

            // High-speed float extraction using strtof (avoids slow std::istringstream heap allocations)
            const char* ptr = s.c_str();
            char* end = nullptr;
            float r = strtof(ptr, &end);
            if (end == ptr) continue;
            ptr = end;
            float g = strtof(ptr, &end);
            if (end == ptr) continue;
            ptr = end;
            float b = strtof(ptr, &end);
            if (end == ptr) continue;

            parsed_table.push_back(r);
            parsed_table.push_back(g);
            parsed_table.push_back(b);
        }

        if (parsed_size > 0 && (int)parsed_table.size() == parsed_size * parsed_size * parsed_size * 3) {
            size = parsed_size;
            bool is_dat = (path.size() >= 4 && (strcasecmp(path.c_str() + path.size() - 4, ".dat") == 0));
            if (is_dat) {
                // Transpose DaVinci Resolve .dat (r outer, b inner) to standard Adobe .cube layout (b outer, r inner)
                table.resize(parsed_table.size());
                for (int b = 0; b < size; ++b) {
                    for (int g = 0; g < size; ++g) {
                        for (int r = 0; r < size; ++r) {
                            int dst_idx = ((b * size + g) * size + r) * 3;
                            int src_idx = ((r * size + g) * size + b) * 3;
                            table[dst_idx + 0] = parsed_table[src_idx + 0];
                            table[dst_idx + 1] = parsed_table[src_idx + 1];
                            table[dst_idx + 2] = parsed_table[src_idx + 2];
                        }
                    }
                }
            } else {
                table = std::move(parsed_table);
            }
            loaded_path = path;
            return true;
        }

        return false;
    }

    inline void sample(float r, float g, float b, float& out_r, float& out_g, float& out_b) const {
        if (size <= 1 || table.empty()) {
            out_r = r; out_g = g; out_b = b;
            return;
        }

        float max_idx = (float)(size - 1);
        float rf = std::max(0.0f, std::min(1.0f, r)) * max_idx;
        float gf = std::max(0.0f, std::min(1.0f, g)) * max_idx;
        float bf = std::max(0.0f, std::min(1.0f, b)) * max_idx;

        int r0 = (int)rf;
        int g0 = (int)gf;
        int b0 = (int)bf;
        int r1 = std::min(r0 + 1, size - 1);
        int g1 = std::min(g0 + 1, size - 1);
        int b1 = std::min(b0 + 1, size - 1);

        float dr = rf - (float)r0;
        float dg = gf - (float)g0;
        float db = bf - (float)b0;

        int stride_g = size;
        int stride_b = size * size;

        auto get_rgb = [&](int ri, int gi, int bi, float& cr, float& cg, float& cb) {
            int idx = (ri + gi * stride_g + bi * stride_b) * 3;
            cr = table[idx + 0];
            cg = table[idx + 1];
            cb = table[idx + 2];
        };

        float c000_r, c000_g, c000_b;
        float c100_r, c100_g, c100_b;
        float c010_r, c010_g, c010_b;
        float c110_r, c110_g, c110_b;
        float c001_r, c001_g, c001_b;
        float c101_r, c101_g, c101_b;
        float c011_r, c011_g, c011_b;
        float c111_r, c111_g, c111_b;

        get_rgb(r0, g0, b0, c000_r, c000_g, c000_b);
        get_rgb(r1, g0, b0, c100_r, c100_g, c100_b);
        get_rgb(r0, g1, b0, c010_r, c010_g, c010_b);
        get_rgb(r1, g1, b0, c110_r, c110_g, c110_b);
        get_rgb(r0, g0, b1, c001_r, c001_g, c001_b);
        get_rgb(r1, g0, b1, c101_r, c101_g, c101_b);
        get_rgb(r0, g1, b1, c011_r, c011_g, c011_b);
        get_rgb(r1, g1, b1, c111_r, c111_g, c111_b);

        // Trilinear interpolation
        float c00_r = c000_r * (1.0f - dr) + c100_r * dr;
        float c00_g = c000_g * (1.0f - dr) + c100_g * dr;
        float c00_b = c000_b * (1.0f - dr) + c100_b * dr;

        float c01_r = c001_r * (1.0f - dr) + c101_r * dr;
        float c01_g = c001_g * (1.0f - dr) + c101_g * dr;
        float c01_b = c001_b * (1.0f - dr) + c101_b * dr;

        float c10_r = c010_r * (1.0f - dr) + c110_r * dr;
        float c10_g = c010_g * (1.0f - dr) + c110_g * dr;
        float c10_b = c010_b * (1.0f - dr) + c110_b * dr;

        float c11_r = c011_r * (1.0f - dr) + c111_r * dr;
        float c11_g = c011_g * (1.0f - dr) + c111_g * dr;
        float c11_b = c011_b * (1.0f - dr) + c111_b * dr;

        float c0_r = c00_r * (1.0f - dg) + c10_r * dg;
        float c0_g = c00_g * (1.0f - dg) + c10_g * dg;
        float c0_b = c00_b * (1.0f - dg) + c10_b * dg;

        float c1_r = c01_r * (1.0f - dg) + c11_r * dg;
        float c1_g = c01_g * (1.0f - dg) + c11_g * dg;
        float c1_b = c01_b * (1.0f - dg) + c11_b * dg;

        out_r = c0_r * (1.0f - db) + c1_r * db;
        out_g = c0_g * (1.0f - db) + c1_g * db;
        out_b = c0_b * (1.0f - db) + c1_b * db;
    }
};

// ─── Mathematical Assists & Log Helpers ────────────────────────────────────

static inline float DecodeLogLuma(float v, int fmt) {
    v = std::max(0.0f, std::min(1.0f, v));
    if (fmt == 0) { // ARRI LogC3
        if (v < 0.1496582f) return std::max(0.0f, (v - 0.0928f) / 5.555556f);
        return std::max(0.0f, (std::pow(10.0f, (v - 0.385537f) / 0.247190f) - 0.052272f) / 5.555556f);
    }
    if (fmt == 1) { // ARRI LogC4
        float a = (262144.0f - 16.0f) / 117.45f;
        float b = 928.0f / 1023.0f;
        float c = 95.0f / 1023.0f;
        float lin = (std::pow(2.0f, (v - c) / b * 14.0f) - 0.015625f) / (a * 0.015625f);
        return std::max(0.0f, lin * (0.18f / 0.695612f));
    }
    if (fmt == 2) { // RED Log3G10
        if (v < 0.0f) return std::max(0.0f, (v / 15.1927f) - 0.01f);
        return std::max(0.0f, (std::pow(10.0f, v / 0.224282f) - 1.0f) / 155.975327f - 0.01f);
    }
    if (fmt == 3) { // Sony S-Log3
        if (v >= 0.16736f) return std::max(0.0f, std::pow(10.0f, (v - 0.410557f) / 0.25562f) * 0.18f - 0.01f);
        return std::max(0.0f, (v - 0.09286f) * 0.01f / (0.16736f - 0.09286f));
    }
    if (fmt == 4) { // BMD Gen5
        if (v < 0.13388f) return std::max(0.0f, (v - 0.005494f) / 0.086928f);
        return std::max(0.0f, std::exp((v - 0.6300586f) * 8.2836059f));
    }
    if (fmt == 5 || fmt == 6) { // Canon C-Log2 / C-Log3
        if (v < 0.09286f) return std::max(0.0f, -(std::pow(10.0f, (0.09286f - v) / 0.24136f)) * 0.135529f + 0.135529f);
        return std::max(0.0f, (std::pow(10.0f, (v - 0.24136f)) * 0.135529f - 0.135529f));
    }
    if (fmt == 7) { // DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro)
        if (v <= 0.14f) return std::max(0.0f, (v - 0.0929f) / 6.025f);
        return std::max(0.0f, (std::pow(10.0f, (v - 0.398f) / 0.261f) - 0.0054f) / 0.9946f);
    }
    if (fmt == 8) { // DJI D-Log M (Pocket 3, Action 4/5, Air 3)
        if (v < 0.08f) return std::max(0.0f, v / 1.5f);
        return std::max(0.0f, std::pow(std::max(0.0f, (v - 0.06f) / 0.94f), 2.4f));
    }
    if (fmt == 9) { // Panasonic V-Log
        if (v < 0.181f) return std::max(0.0f, (v - 0.125f) / 5.6f);
        return std::max(0.0f, std::pow(10.0f, (v - 0.423f) / 0.2415f) - 0.0087f);
    }
    if (fmt == 10) { // Fujifilm F-Log
        if (v < 0.100583f) return std::max(0.0f, (v - 0.092864f) / 8.799461f);
        return std::max(0.0f, (std::pow(10.0f, (v - 0.384316f) / 0.245281f) - 0.006497f) / 0.993503f);
    }
    if (fmt == 11) { // Rec.709 / BT.709 Standard Gamma 2.4 (Proxy Playback)
        return std::pow(v, 2.4f);
    }
    return v;
}

static inline void GetFalseColorRGB(float ev, float& r, float& g, float& b) {
    if (ev >= 5.0f)       { r = 1.000f; g = 1.000f; b = 1.000f; } // Clip White (+5 EV and above)
    else if (ev >= 3.0f)  { r = 0.902f; g = 0.000f; b = 0.000f; } // Over Danger Red (+3 to +5 EV)
    else if (ev >= 1.5f)  { r = 1.000f; g = 0.647f; b = 0.000f; } // Skin Highlight Orange (+1.5 to +3 EV)
    else if (ev >= 0.5f)  { r = 0.950f; g = 0.550f; b = 0.650f; } // Skin Pink (+0.5 to +1.5 EV)
    else if (ev >= -0.5f) { r = 0.200f; g = 0.800f; b = 0.200f; } // 18% Middle Gray Green (-0.5 to +0.5 EV)
    else if (ev >= -1.5f) { r = 0.200f; g = 0.700f; b = 0.900f; } // Lower Mid Light Cyan (-1.5 to -0.5 EV)
    else if (ev >= -3.0f) { r = 0.100f; g = 0.300f; b = 0.800f; } // Shadow Blue / Aspal (-3.0 to -1.5 EV)
    else if (ev >= -5.0f) { r = 0.400f; g = 0.100f; b = 0.500f; } // Shadow Purple (-5.0 to -3.0 EV)
    else                  { r = 0.000f; g = 0.000f; b = 0.000f; } // Clip Black (below -5.0 EV)
}

static inline uint8_t ClampToByte(float v) {
    float scaled = v * 255.0f + 0.5f;
    if (scaled <= 0.0f) return 0;
    if (scaled >= 255.0f) return 255;
    return (uint8_t)scaled;
}

static inline float EvaluateCurve1D(float val, const std::vector<CurvePoint>& pts) {
    if (pts.size() < 2) return std::max(0.0f, std::min(1.0f, val));
    if (val <= pts.front().x) return std::max(0.0f, std::min(1.0f, pts.front().y));
    if (val >= pts.back().x) return std::max(0.0f, std::min(1.0f, pts.back().y));

    size_t n = pts.size();
    if (n == 2) {
        float dx = pts[1].x - pts[0].x;
        if (dx <= 1e-6f) return pts[0].y;
        float t = (val - pts[0].x) / dx;
        return std::max(0.0f, std::min(1.0f, pts[0].y + t * (pts[1].y - pts[0].y)));
    }

    std::vector<float> h(n - 1);
    std::vector<float> d(n - 1);
    for (size_t i = 0; i < n - 1; ++i) {
        float dx = pts[i + 1].x - pts[i].x;
        h[i] = dx;
        d[i] = (dx > 1e-6f) ? ((pts[i + 1].y - pts[i].y) / dx) : 0.0f;
    }

    std::vector<float> m(n, 0.0f);
    m[0] = d[0];
    m[n - 1] = d[n - 2];

    for (size_t i = 1; i < n - 1; ++i) {
        if (d[i - 1] * d[i] <= 0.0f) {
            m[i] = 0.0f;
        } else {
            float w1 = 2.0f * h[i] + h[i - 1];
            float w2 = h[i] + 2.0f * h[i - 1];
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);
        }
    }

    for (size_t i = 0; i < n - 1; ++i) {
        if (std::abs(d[i]) < 1e-6f) {
            m[i] = 0.0f;
            m[i + 1] = 0.0f;
        } else {
            float alpha = m[i] / d[i];
            float beta = m[i + 1] / d[i];
            if (alpha < 0.0f) { m[i] = 0.0f; alpha = 0.0f; }
            if (beta < 0.0f) { m[i + 1] = 0.0f; beta = 0.0f; }
            float sumSq = alpha * alpha + beta * beta;
            if (sumSq > 9.0f) {
                float tau = 3.0f / std::sqrt(sumSq);
                m[i] = tau * alpha * d[i];
                m[i + 1] = tau * beta * d[i];
            }
        }
    }

    size_t idx = 0;
    for (size_t i = 0; i < n - 1; ++i) {
        if (pts[i].x <= val && val <= pts[i + 1].x) {
            idx = i;
            break;
        }
    }

    float x0 = pts[idx].x, y0 = pts[idx].y;
    float y1 = pts[idx + 1].y;
    float dx = h[idx];
    if (dx <= 1e-6f) return std::max(0.0f, std::min(1.0f, y0));

    float t = (val - x0) / dx;
    float t2 = t * t;
    float t3 = t2 * t;

    float h00 = 2.0f * t3 - 3.0f * t2 + 1.0f;
    float h10 = t3 - 2.0f * t2 + t;
    float h01 = -2.0f * t3 + 3.0f * t2;
    float h11 = t3 - t2;

    float out_y = h00 * y0 + h10 * dx * m[idx] + h01 * y1 + h11 * dx * m[idx + 1];
    return std::max(0.0f, std::min(1.0f, out_y));
}

// ─── Precomputed 1D Primary Tables for ASC CDL / Exposure / WB / Gamma / Curves ─

struct PrimaryLookupTables {
    float r[256];
    float g[256];
    float b[256];
};

static inline void BuildPrimaryTables(const ColorParams& params, PrimaryLookupTables& luts) {
    float exp_mult = std::pow(2.0f, params.exposure);
    float gain_r = std::max(0.0f, 1.0f + params.temperature * 0.4f + params.tint * 0.2f);
    float gain_g = std::max(0.0f, 1.0f - params.tint * 0.4f);
    float gain_b = std::max(0.0f, 1.0f - params.temperature * 0.4f + params.tint * 0.2f);

    float final_sr = params.slope[0] * gain_r * exp_mult * params.contrast;
    float final_sg = params.slope[1] * gain_g * exp_mult * params.contrast;
    float final_sb = params.slope[2] * gain_b * exp_mult * params.contrast;

    float pivot_offset = params.pivot * (1.0f - params.contrast);
    float final_or = params.offset[0] * params.contrast + pivot_offset;
    float final_og = params.offset[1] * params.contrast + pivot_offset;
    float final_ob = params.offset[2] * params.contrast + pivot_offset;

    float pow_r = params.power[0];
    float pow_g = params.power[1];
    float pow_b = params.power[2];

    bool apply_curves = (params.view_mode != "false_color" && params.view_mode != "log");

    for (int i = 0; i < 256; ++i) {
        float in_val = (float)i * (1.0f / 255.0f);

        // R
        float r = std::max(0.0f, in_val * final_sr + final_or);
        if (pow_r != 1.0f && r > 0.0f) r = std::pow(r, pow_r);
        if (apply_curves && !params.curve_r.empty()) r = EvaluateCurve1D(r, params.curve_r);
        if (apply_curves && !params.curve_master.empty()) r = EvaluateCurve1D(r, params.curve_master);
        luts.r[i] = r;

        // G
        float g = std::max(0.0f, in_val * final_sg + final_og);
        if (pow_g != 1.0f && g > 0.0f) g = std::pow(g, pow_g);
        if (apply_curves && !params.curve_g.empty()) g = EvaluateCurve1D(g, params.curve_g);
        if (apply_curves && !params.curve_master.empty()) g = EvaluateCurve1D(g, params.curve_master);
        luts.g[i] = g;

        // B
        float b = std::max(0.0f, in_val * final_sb + final_ob);
        if (pow_b != 1.0f && b > 0.0f) b = std::pow(b, pow_b);
        if (apply_curves && !params.curve_b.empty()) b = EvaluateCurve1D(b, params.curve_b);
        if (apply_curves && !params.curve_master.empty()) b = EvaluateCurve1D(b, params.curve_master);
        luts.b[i] = b;
    }
}

// ─── Parallel Generation-Barrier Worker Pool for Image Processing ────────────

class FrameThreadPool {
public:
    explicit FrameThreadPool(size_t numThreads = 0) {
        if (numThreads == 0) {
            numThreads = std::thread::hardware_concurrency();
            if (numThreads == 0) numThreads = 4; // safe fallback if OS doesn't report core count
            if (numThreads > 16) numThreads = 16; // clamp ceiling to prevent micro-slice synchronization overhead
        }
        num_threads_ = numThreads;
        stop_ = false;
        generation_ = 0;
        completed_ = 0;

        for (size_t i = 0; i < num_threads_; ++i) {
            workers_.emplace_back([this, i]() {
                uint64_t my_gen = 0;
                while (true) {
                    {
                        std::unique_lock<std::mutex> lock(mutex_);
                        cv_start_.wait(lock, [this, my_gen]() {
                            return stop_ || (generation_ > my_gen);
                        });
                        if (stop_) return;
                        my_gen = generation_;
                    }

                    if (task_fn_) {
                        task_fn_(i, num_threads_);
                    }

                    if (++completed_ == num_threads_) {
                        std::lock_guard<std::mutex> lock(mutex_);
                        cv_done_.notify_one();
                    }
                }
            });
        }
    }

    ~FrameThreadPool() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            stop_ = true;
        }
        cv_start_.notify_all();
        for (std::thread& w : workers_) {
            if (w.joinable()) w.join();
        }
    }

    void RunParallel(std::function<void(size_t, size_t)> fn) {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            task_fn_ = fn;
            completed_ = 0;
            generation_++;
        }
        cv_start_.notify_all();

        std::unique_lock<std::mutex> lock(mutex_);
        cv_done_.wait(lock, [this]() { return completed_ == num_threads_; });
    }

    size_t GetNumThreads() const { return num_threads_; }

private:
    size_t num_threads_;
    std::vector<std::thread> workers_;
    std::mutex mutex_;
    std::condition_variable cv_start_;
    std::condition_variable cv_done_;
    std::function<void(size_t, size_t)> task_fn_;
    std::atomic<size_t> completed_{0};
    uint64_t generation_{0};
    bool stop_{false};
};

// ─── Core High-Performance Vectorized Image Processing Kernel ────────────────

static void ProcessFrameSlice(const uint8_t* __restrict src, uint8_t* __restrict dst,
                              int width, int start_y, int end_y, int height, bool noFlip,
                              const ColorParams& params, const PrimaryLookupTables& luts,
                              const float* __restrict lut_data, int lut_size) {
    const size_t rowBytes = width * 4;

    bool has_sat = (std::abs(params.saturation - 1.0f) > 0.001f);
    bool has_lut = (lut_data && lut_size > 1 && params.lut_mix > 0.0f);
    const float lut_max_idx = (float)(lut_size - 1);
    const int stride_g = lut_size * 3;
    const int stride_b = lut_size * lut_size * 3;

    bool has_hl_sh = (params.shadows != 0.0f || params.highlights != 0.0f);

    bool is_log = (params.view_mode == "log");
    bool is_bypass = params.bypass;
    bool is_false_color = (params.view_mode == "false_color");
    bool is_zebra = (params.view_mode == "zebra");
    bool is_blue_only = (params.view_mode == "blue_only");
    bool is_mono = (params.view_mode == "mono");

    for (int y = start_y; y < end_y; ++y) {
        int src_y = noFlip ? y : (height - 1 - y);
        const uint8_t* __restrict sRow = src + src_y * rowBytes;
        uint8_t* __restrict dRow = dst + y * rowBytes;

        for (int x = 0; x < width; ++x) {
            int off = x * 4;
            // When noFlip is false (WebGL / WebSocket Push), input buffer is RGBA from gl.readPixels (byte 0=R, 1=G, 2=B)
            // When noFlip is true (FFmpeg native), input buffer is BGRA from ffmpeg -pix_fmt bgra (byte 0=B, 1=G, 2=R)
            uint8_t r_raw, g_raw, b_raw;
            if (noFlip) {
                b_raw = sRow[off + 0];
                g_raw = sRow[off + 1];
                r_raw = sRow[off + 2];
            } else {
                r_raw = sRow[off + 0];
                g_raw = sRow[off + 1];
                b_raw = sRow[off + 2];
            }

            if (!noFlip || is_log) {
                // When noFlip is false (WebGL / Live Grade Push): WebGL canvas has already applied
                // CDL, 3D LUT, and View Assists in hardware GPU shaders.
                // Passthrough flip + RGBA-to-BGRA without double-grading:
                dRow[off + 0] = b_raw;
                dRow[off + 1] = g_raw;
                dRow[off + 2] = r_raw;
                dRow[off + 3] = 255;
                continue;
            }

            float r, g, b;

            if (is_bypass) {
                r = (float)r_raw * (1.0f / 255.0f);
                g = (float)g_raw * (1.0f / 255.0f);
                b = (float)b_raw * (1.0f / 255.0f);
            } else {
                // 1 & 2. 1D Precomputed ASC CDL Primary (Exposure, WB, Contrast, Pivot, Slope, Offset, Power)
                r = luts.r[r_raw];
                g = luts.g[g_raw];
                b = luts.b[b_raw];

                // 3. Highlights Rolloff & Shadows Lift / Recovery
                if (has_hl_sh) {
                    float avgLuma = (r + g + b) * 0.33333333f;
                    if (params.shadows != 0.0f) {
                        float sToe = std::max(0.0f, std::min(1.0f, 1.0f - avgLuma * 1.6f));
                        float sCurve = sToe * sToe * (3.0f - 2.0f * sToe);
                        float sAdj = params.shadows * 0.45f * sCurve;
                        r += sAdj * (1.0f - r * 0.4f);
                        g += sAdj * (1.0f - g * 0.4f);
                        b += sAdj * (1.0f - b * 0.4f);
                    }
                    if (params.highlights != 0.0f) {
                        float hShoulder = std::max(0.0f, std::min(1.0f, (avgLuma - 0.35f) * 1.54f));
                        float hCurve = hShoulder * hShoulder * (3.0f - 2.0f * hShoulder);
                        float hAdj = params.highlights * 0.45f * hCurve;
                        r -= hAdj * r;
                        g -= hAdj * g;
                        b -= hAdj * b;
                    }
                    r = std::max(0.0f, std::min(1.0f, r));
                    g = std::max(0.0f, std::min(1.0f, g));
                    b = std::max(0.0f, std::min(1.0f, b));
                }

                // 4. Saturation (Rec.709 Luma)
                if (has_sat && !is_false_color) {
                    float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                    r = std::max(0.0f, std::min(1.0f, luma + params.saturation * (r - luma)));
                    g = std::max(0.0f, std::min(1.0f, luma + params.saturation * (g - luma)));
                    b = std::max(0.0f, std::min(1.0f, luma + params.saturation * (b - luma)));
                }

                // 5. Direct Contiguous Vectorized 3D LUT Sampling (unless in False Color)
                if (has_lut && !is_false_color) {
                    float rf = std::max(0.0f, std::min(1.0f, r)) * lut_max_idx;
                    float gf = std::max(0.0f, std::min(1.0f, g)) * lut_max_idx;
                    float bf = std::max(0.0f, std::min(1.0f, b)) * lut_max_idx;

                    int r0 = (int)rf;
                    int g0 = (int)gf;
                    int b0 = (int)bf;
                    int r1 = (r0 < lut_size - 1) ? r0 + 1 : r0;
                    int g1 = (g0 < lut_size - 1) ? g0 + 1 : g0;
                    int b1 = (b0 < lut_size - 1) ? b0 + 1 : b0;

                    float dr = rf - (float)r0;
                    float dg = gf - (float)g0;
                    float db = bf - (float)b0;

                    int r0_3 = r0 * 3;
                    int r1_3 = r1 * 3;
                    int i00 = g0 * stride_g + b0 * stride_b;
                    int i10 = g1 * stride_g + b0 * stride_b;
                    int i01 = g0 * stride_g + b1 * stride_b;
                    int i11 = g1 * stride_g + b1 * stride_b;

                    const float* p000 = lut_data + i00 + r0_3;
                    const float* p100 = lut_data + i00 + r1_3;
                    const float* p010 = lut_data + i10 + r0_3;
                    const float* p110 = lut_data + i10 + r1_3;
                    const float* p001 = lut_data + i01 + r0_3;
                    const float* p101 = lut_data + i01 + r1_3;
                    const float* p011 = lut_data + i11 + r0_3;
                    const float* p111 = lut_data + i11 + r1_3;

                    float c00_r = p000[0] + dr * (p100[0] - p000[0]);
                    float c00_g = p000[1] + dr * (p100[1] - p000[1]);
                    float c00_b = p000[2] + dr * (p100[2] - p000[2]);

                    float c10_r = p010[0] + dr * (p110[0] - p010[0]);
                    float c10_g = p010[1] + dr * (p110[1] - p010[1]);
                    float c10_b = p010[2] + dr * (p110[2] - p010[2]);

                    float c01_r = p001[0] + dr * (p101[0] - p001[0]);
                    float c01_g = p001[1] + dr * (p101[1] - p001[1]);
                    float c01_b = p001[2] + dr * (p101[2] - p001[2]);

                    float c11_r = p011[0] + dr * (p111[0] - p011[0]);
                    float c11_g = p011[1] + dr * (p111[1] - p011[1]);
                    float c11_b = p011[2] + dr * (p111[2] - p011[2]);

                    float c0_r = c00_r + dg * (c10_r - c00_r);
                    float c0_g = c00_g + dg * (c10_g - c00_g);
                    float c0_b = c00_b + dg * (c10_b - c00_b);

                    float c1_r = c01_r + dg * (c11_r - c01_r);
                    float c1_g = c01_g + dg * (c11_g - c01_g);
                    float c1_b = c01_b + dg * (c11_b - c01_b);

                    float lut_r = c0_r + db * (c1_r - c0_r);
                    float lut_g = c0_g + db * (c1_g - c0_g);
                    float lut_b = c0_b + db * (c1_b - c0_b);

                    if (params.lut_mix < 1.0f) {
                        r = r + params.lut_mix * (lut_r - r);
                        g = g + params.lut_mix * (lut_g - g);
                        b = b + params.lut_mix * (lut_b - b);
                    } else {
                        r = lut_r; g = lut_g; b = lut_b;
                    }
                }
            }

            // 6. Assists (False Color, Zebra, Blue Only, Mono) - active regardless of bypass (on graded or raw)
            if (is_false_color) {
                float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                float lin = DecodeLogLuma(luma, params.log_format_idx);
                float ev = (lin <= 0.00001f) ? -12.0f : std::log2(std::max(0.000001f, lin * (1.0f / 0.18f)));
                GetFalseColorRGB(ev, r, g, b);
            } else if (is_zebra) {
                float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                float zMin = 0.95f, zMax = 1.05f;
                if (params.zebra_mode == "skin") {
                    zMin = 0.68f; zMax = 0.76f;
                } else if (params.zebra_mode == "gray") {
                    zMin = 0.38f; zMax = 0.44f;
                }
                bool is_masked = (luma >= zMin && luma <= zMax && luma > 0.02f);

                if (is_masked) {
                    int diag = (x + y) & 15;
                    if (diag < 8) { r = 1.0f; g = 1.0f; b = 1.0f; }
                    else         { r = 0.0f; g = 0.0f; b = 0.0f; }
                } else {
                    r *= 0.85f;
                    g *= 0.85f;
                    b *= 0.85f;
                }
            } else if (is_blue_only) {
                r = b; g = b;
            } else if (is_mono) {
                float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                r = luma; g = luma; b = luma;
            }

            // Write BGRA output byte
            dRow[off + 0] = ClampToByte(b);
            dRow[off + 1] = ClampToByte(g);
            dRow[off + 2] = ClampToByte(r);
            dRow[off + 3] = 255;
        }
    }
}

// ─── Fast JSON Parameter Parser ─────────────────────────────────────────────

static void ParseColorParamsJson(const std::string& json, ColorParams& p, std::string& out_new_lut_path) {
    auto find_key = [&](const std::string& key) -> size_t {
        std::string pattern = "\"" + key + "\"";
        size_t pos = 0;
        while ((pos = json.find(pattern, pos)) != std::string::npos) {
            size_t after = pos + pattern.size();
            while (after < json.size() && (json[after] == ' ' || json[after] == '\t' || json[after] == '\r' || json[after] == '\n')) {
                after++;
            }
            if (after < json.size() && json[after] == ':') {
                return pos;
            }
            pos += pattern.size();
        }
        return std::string::npos;
    };

    auto get_string = [&](const std::string& key) -> std::string {
        size_t pos = find_key(key);
        if (pos == std::string::npos) return "";
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return "";
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos || json[val_start] != '"') return "";
        size_t q2 = json.find("\"", val_start + 1);
        if (q2 == std::string::npos) return "";
        return json.substr(val_start + 1, q2 - val_start - 1);
    };

    auto get_float = [&](const std::string& key, float default_val) -> float {
        size_t pos = find_key(key);
        if (pos == std::string::npos) return default_val;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return default_val;
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos) return default_val;
        if (json.substr(val_start, 4) == "null") return default_val;
        try {
            return std::stof(json.substr(val_start));
        } catch (...) {
            return default_val;
        }
    };

    auto get_bool = [&](const std::string& key, bool default_val) -> bool {
        size_t pos = find_key(key);
        if (pos == std::string::npos) return default_val;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return default_val;
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos) return default_val;
        if (json.substr(val_start, 4) == "true") return true;
        if (json.substr(val_start, 5) == "false") return false;
        return default_val;
    };

    auto get_float_arr3 = [&](const std::string& key, float arr[3]) {
        size_t pos = find_key(key);
        if (pos == std::string::npos) return;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return;
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos || json[val_start] != '[') return;
        size_t b1 = val_start;
        size_t b2 = json.find("]", b1);
        if (b2 == std::string::npos) return;
        std::string inner = json.substr(b1 + 1, b2 - b1 - 1);
        std::replace(inner.begin(), inner.end(), ',', ' ');
        std::istringstream iss(inner);
        float a, b, c;
        if (iss >> a >> b >> c) {
            arr[0] = a; arr[1] = b; arr[2] = c;
        }
    };

    auto get_int64 = [&](const std::string& key, int64_t default_val) -> int64_t {
        size_t pos = find_key(key);
        if (pos == std::string::npos) return default_val;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return default_val;
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos) return default_val;
        if (json.substr(val_start, 4) == "null") return default_val;
        try {
            return std::stoll(json.substr(val_start));
        } catch (...) {
            return default_val;
        }
    };

    auto get_double = [&](const std::string& key, double default_val) -> double {
        size_t pos = find_key(key);
        if (pos == std::string::npos) return default_val;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return default_val;
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos) return default_val;
        if (json.substr(val_start, 4) == "null") return default_val;
        try {
            return std::stod(json.substr(val_start));
        } catch (...) {
            return default_val;
        }
    };

    if (find_key("time") != std::string::npos)  p.time = get_double("time", p.time);
    if (find_key("frame") != std::string::npos) p.frame = get_int64("frame", p.frame);

    if (find_key("bypass") != std::string::npos) p.bypass = get_bool("bypass", p.bypass);
    
    std::string vm = get_string("view_mode");
    if (!vm.empty()) p.view_mode = vm;

    std::string zm = get_string("zebra_mode");
    if (!zm.empty()) p.zebra_mode = zm;

    std::string lf = get_string("log_format");
    if (!lf.empty()) {
        p.log_format = lf;
        std::string lfc = lf;
        std::transform(lfc.begin(), lfc.end(), lfc.begin(), ::tolower);
        if (lfc.find("logc3") != std::string::npos) p.log_format_idx = 0;
        else if (lfc.find("logc4") != std::string::npos) p.log_format_idx = 1;
        else if (lfc.find("log3g10") != std::string::npos || lfc.find("red") != std::string::npos) p.log_format_idx = 2;
        else if (lfc.find("slog3") != std::string::npos || lfc.find("s_log3") != std::string::npos || lfc.find("sony") != std::string::npos) p.log_format_idx = 3;
        else if (lfc.find("gen5") != std::string::npos || lfc.find("bmd") != std::string::npos || lfc.find("blackmagic") != std::string::npos) p.log_format_idx = 4;
        else if (lfc.find("clog2") != std::string::npos || lfc.find("c_log2") != std::string::npos) p.log_format_idx = 5;
        else if (lfc.find("clog3") != std::string::npos || lfc.find("c_log3") != std::string::npos) p.log_format_idx = 6;
        else if (lfc.find("dlog_m") != std::string::npos || lfc.find("dlogm") != std::string::npos) p.log_format_idx = 8;
        else if (lfc.find("dlog") != std::string::npos || lfc.find("d_log") != std::string::npos) p.log_format_idx = 7;
        else if (lfc.find("vlog") != std::string::npos || lfc.find("v_log") != std::string::npos || lfc.find("panasonic") != std::string::npos) p.log_format_idx = 9;
        else if (lfc.find("flog") != std::string::npos || lfc.find("f_log") != std::string::npos || lfc.find("fuji") != std::string::npos) p.log_format_idx = 10;
        else if (lfc.find("rec709") != std::string::npos || lfc.find("bt709") != std::string::npos || lfc.find("709") != std::string::npos) p.log_format_idx = 11;
        else p.log_format_idx = 3;
    }

    if (find_key("exposure") != std::string::npos) p.exposure = get_float("exposure", p.exposure);
    if (find_key("contrast") != std::string::npos) p.contrast = get_float("contrast", p.contrast);
    if (find_key("pivot") != std::string::npos)    p.pivot = get_float("pivot", p.pivot);
    if (find_key("temperature") != std::string::npos) p.temperature = get_float("temperature", p.temperature);
    if (find_key("tint") != std::string::npos)        p.tint = get_float("tint", p.tint);
    if (find_key("highlights") != std::string::npos)  p.highlights = get_float("highlights", p.highlights);
    if (find_key("shadows") != std::string::npos)     p.shadows = get_float("shadows", p.shadows);
    if (find_key("cdl_saturation") != std::string::npos) p.saturation = get_float("cdl_saturation", p.saturation);
    if (find_key("lut_mix") != std::string::npos)     p.lut_mix = get_float("lut_mix", p.lut_mix);

    get_float_arr3("cdl_slope", p.slope);
    get_float_arr3("cdl_offset", p.offset);
    get_float_arr3("cdl_power", p.power);

    auto get_curve_pts = [&](const std::string& ch_name, std::vector<CurvePoint>& out_pts) {
        size_t pos = find_key(ch_name);
        if (pos == std::string::npos) return;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return;
        size_t val_start = json.find_first_not_of(" \t\r\n", colon + 1);
        if (val_start == std::string::npos || json[val_start] != '[') return;
        size_t b1 = val_start;
        size_t b2 = json.find("]", b1);
        if (b2 == std::string::npos) return;
        std::string inner = json.substr(b1, b2 - b1 + 1);

        std::vector<CurvePoint> parsed;
        size_t cur = 0;
        while ((cur = inner.find("{", cur)) != std::string::npos) {
            size_t end_brace = inner.find("}", cur);
            if (end_brace == std::string::npos) break;
            std::string pt_str = inner.substr(cur, end_brace - cur + 1);

            float px = 0.0f, py = 0.0f;
            size_t x_pos = pt_str.find("\"x\"");
            if (x_pos != std::string::npos) {
                size_t c = pt_str.find(":", x_pos);
                if (c != std::string::npos) {
                    try { px = std::stof(pt_str.substr(c + 1)); } catch (...) {}
                }
            }
            size_t y_pos = pt_str.find("\"y\"");
            if (y_pos != std::string::npos) {
                size_t c = pt_str.find(":", y_pos);
                if (c != std::string::npos) {
                    try { py = std::stof(pt_str.substr(c + 1)); } catch (...) {}
                }
            }
            parsed.push_back({px, py});
            cur = end_brace + 1;
        }
        if (parsed.size() >= 2) {
            std::sort(parsed.begin(), parsed.end(), [](const CurvePoint& a, const CurvePoint& b) {
                return a.x < b.x;
            });
            out_pts = parsed;
        }
    };

    if (json.find("\"curves\"") != std::string::npos || json.find("\"curve_master\"") != std::string::npos || json.find("\"master\"") != std::string::npos) {
        std::vector<CurvePoint> m_pts, r_pts, g_pts, b_pts;
        get_curve_pts("master", m_pts);
        if (m_pts.empty()) get_curve_pts("curve_master", m_pts);
        if (m_pts.empty()) get_curve_pts("curves.master", m_pts);
        if (!m_pts.empty()) p.curve_master = m_pts;

        get_curve_pts("red", r_pts);
        if (r_pts.empty()) get_curve_pts("curve_r", r_pts);
        if (r_pts.empty()) get_curve_pts("curves.red", r_pts);
        if (r_pts.empty()) get_curve_pts("curve_red", r_pts);
        if (!r_pts.empty()) p.curve_r = r_pts;

        get_curve_pts("green", g_pts);
        if (g_pts.empty()) get_curve_pts("curve_g", g_pts);
        if (g_pts.empty()) get_curve_pts("curves.green", g_pts);
        if (g_pts.empty()) get_curve_pts("curve_green", g_pts);
        if (!g_pts.empty()) p.curve_g = g_pts;

        get_curve_pts("blue", b_pts);
        if (b_pts.empty()) get_curve_pts("curve_b", b_pts);
        if (b_pts.empty()) get_curve_pts("curves.blue", b_pts);
        if (b_pts.empty()) get_curve_pts("curve_blue", b_pts);
        if (!b_pts.empty()) p.curve_b = b_pts;
    }


    if (json.find("\"lut_path\"") != std::string::npos) {
        std::string lp = get_string("lut_path");
        p.lut_path = lp;
        out_new_lut_path = lp;
    }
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
            buf[off+0] = colors[bi][2]; buf[off+1] = colors[bi][1];
            buf[off+2] = colors[bi][0]; buf[off+3] = colors[bi][3];
        }
    }
}

// ─── RunStream (Scheduled Output with In-Memory Color Pipeline & Direct FFmpeg Decoding) ────────────

static int RunStream(int targetDeviceIndex, const std::string& modeStr, bool noFlip = false, int udpPort = 9099, const std::string& initialVideoPath = "", double initialTime = 0.0) {
    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);
    signal(SIGHUP, signal_handler);
#ifdef SIGPIPE
    signal(SIGPIPE, SIG_IGN);
#endif

    int width = 1920, height = 1080;
    BMDTimeValue frameDuration = 1000;
    BMDTimeScale timeScale = 25000;
    BMDDisplayMode displayMode = GetDisplayModeFromString(modeStr, width, height, frameDuration, timeScale);

    IDeckLink* targetDevice = nullptr;
    IDeckLinkOutput_v14_2_1* deckLinkOutput = nullptr;

    if (targetDeviceIndex >= 0) {
        IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
        if (iterator) {
            IDeckLink* deckLink = nullptr;
            int currentIdx = 0;
            while (iterator->Next(&deckLink) == S_OK) {
                if (currentIdx == targetDeviceIndex) { targetDevice = deckLink; break; }
                deckLink->Release();
                currentIdx++;
            }
            iterator->Release();
        }

        if (targetDevice) {
            if (targetDevice->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&deckLinkOutput) == S_OK && deckLinkOutput) {
                if (deckLinkOutput->EnableVideoOutput(displayMode, bmdVideoOutputFlagDefault) != S_OK) {
                    std::cerr << "[DeckLink Engine] Warning: Failed to enable video output mode " << modeStr << ". Falling back to Virtual Viewport." << std::endl;
                    deckLinkOutput->Release();
                    deckLinkOutput = nullptr;
                } else {
                    std::cout << "[DeckLink Engine] SDI Hardware Output ENABLED on device " << targetDeviceIndex << " (" << modeStr << ")." << std::endl;
                }
            } else {
                std::cerr << "[DeckLink Engine] Warning: Device " << targetDeviceIndex << " does not support video output. Running in Virtual Viewport mode." << std::endl;
            }
        } else {
            std::cout << "[DeckLink Engine] Device index " << targetDeviceIndex << " not found or no hardware. Running in Virtual Viewport Mode." << std::endl;
        }
    } else {
        std::cout << "[DeckLink Engine] Running in Virtual Native Viewport Mode (No DeckLink SDI, Apple Metal GPU Accelerated)." << std::endl;
    }

#if defined(__APPLE__) && TARGET_OS_MAC
    InitSharedIOSurfacesAndShm(width, height);
#endif

    // ─── Pre-allocate responsive low-latency 16-buffer pool (butter-smooth broadcast playback) ───
    constexpr int NUM_BUFFERS = 16;
    IDeckLinkMutableVideoFrame_v14_2_1* videoFrames[NUM_BUFFERS] = {nullptr};
    uint8_t* frameDataPtrs[NUM_BUFFERS] = {nullptr};
    const size_t frameSize = width * height * 4;

    for (int i = 0; i < NUM_BUFFERS; ++i) {
        if (deckLinkOutput) {
            if (deckLinkOutput->CreateVideoFrame(width, height, width * 4,
                                                 bmdFormat8BitBGRA, bmdFrameFlagDefault, &videoFrames[i]) != S_OK || !videoFrames[i]) {
                std::cerr << "[DeckLink Engine] Error: Failed to create video frame " << i << std::endl;
                deckLinkOutput->DisableVideoOutput();
                deckLinkOutput->Release();
                if (targetDevice) targetDevice->Release();
                return 1;
            }
            void* fb = nullptr;
            videoFrames[i]->GetBytes(&fb);
            frameDataPtrs[i] = static_cast<uint8_t*>(fb);
        } else {
            frameDataPtrs[i] = static_cast<uint8_t*>(std::calloc(1, frameSize));
        }
        std::memset(frameDataPtrs[i], 0, frameSize);
        for (size_t px = 0; px < frameSize; px += 4) {
            frameDataPtrs[i][px + 3] = 255; // Alpha = 255, black frame
        }
    }

    double slotPts[NUM_BUFFERS] = {0.0};
    std::string slotVideoPath[NUM_BUFFERS];
    std::atomic<int> wsClientCount{0};
    std::atomic<bool> isPlaying{false};
    std::atomic<int>     displayedIndex{0}; // currently/most recently displayed slot (for hold/pause)
    std::atomic<bool>    callbackActive{true};
    std::atomic<int64_t> nextScheduleTime{0};

    // ─── Deterministic Buffer State (Zero-Leak, Zero-Duplicate Architecture) ──────────
    std::mutex queueMutex;
    std::condition_variable queueCv;
    std::queue<int> readyQueue;       // slots containing freshly rendered frames ready to output
    int inFlight[NUM_BUFFERS] = {0};
    bool isQueued[NUM_BUFFERS] = {false};
    bool isWriting[NUM_BUFFERS] = {false};

    // Pre-roll: slot 0 is scheduled 4 times for a rock-solid 160ms runway
    inFlight[0] = 4;

    auto drainReadyQueue = [&]() {
        while (!readyQueue.empty()) {
            int s = readyQueue.front();
            readyQueue.pop();
            if (s >= 0 && s < NUM_BUFFERS) {
                isQueued[s] = false;
            }
        }
    };

    auto hasFreeSlot = [&]() -> bool {
        int held = displayedIndex.load(std::memory_order_relaxed);
        for (int i = 0; i < NUM_BUFFERS; ++i) {
            if (inFlight[i] == 0 && !isQueued[i] && !isWriting[i] && i != held) {
                return true;
            }
        }
        return false;
    };

    auto acquireFreeSlot = [&]() -> int {
        int held = displayedIndex.load(std::memory_order_relaxed);
        for (int i = 0; i < NUM_BUFFERS; ++i) {
            if (inFlight[i] == 0 && !isQueued[i] && !isWriting[i] && i != held) {
                isWriting[i] = true;
                return i;
            }
        }
        for (int i = 0; i < NUM_BUFFERS; ++i) {
            if (inFlight[i] == 0 && !isQueued[i] && !isWriting[i]) {
                isWriting[i] = true;
                return i;
            }
        }
        return -1;
    };

    struct ScheduledCallback : IDeckLinkVideoOutputCallback_v14_2_1 {
        IDeckLinkOutput_v14_2_1*             output       = nullptr;
        IDeckLinkMutableVideoFrame_v14_2_1** frames       = nullptr;
        std::mutex*                          qMutex       = nullptr;
        std::condition_variable*             qCv          = nullptr;
        std::queue<int>*                     readyQ       = nullptr;
        bool*                                isQueuedArr  = nullptr;
        int*                                 inFlightArr  = nullptr;
        std::atomic<int>*                    displayedIdx = nullptr;
        std::atomic<bool>*                   active       = nullptr;
        std::atomic<int64_t>*                nextTime     = nullptr;
        BMDTimeValue                         fd           = 0;
        BMDTimeScale                         ts           = 0;
        int                                  numBufs      = 0;
        uint8_t**                            frameDataArr = nullptr;
        int                                  frameW       = 0;
        int                                  frameH       = 0;

        HRESULT ScheduledFrameCompleted(IDeckLinkVideoFrame_v14_2_1* completedFrame,
                                         BMDOutputFrameCompletionResult) override {
            if (!active->load(std::memory_order_relaxed) || !g_running) return S_OK;

            int slotToDisplay = -1;
            bool hasNewFrameFromQueue = false;

            {
                std::lock_guard<std::mutex> lock(*qMutex);

                // 1. Decrement in-flight count for completedFrame
                if (completedFrame) {
                    for (int i = 0; i < numBufs; ++i) {
                        if (frames[i] == completedFrame) {
                            if (inFlightArr[i] > 0) inFlightArr[i]--;
                            break;
                        }
                    }
                } else if (!output) {
                    // Virtual Clock mode: no hardware DMA holding buffers
                    for (int i = 0; i < numBufs; ++i) {
                        inFlightArr[i] = 0;
                    }
                }

                // 2. Select next slot to display (moving video or paused/still held frame)
                int prevHeld = displayedIdx->load(std::memory_order_relaxed);
                if (!readyQ->empty()) {
                    slotToDisplay = readyQ->front();
                    readyQ->pop();
                    if (slotToDisplay >= 0 && slotToDisplay < numBufs) {
                        isQueuedArr[slotToDisplay] = false;
                    }
                    displayedIdx->store(slotToDisplay, std::memory_order_release);
                    hasNewFrameFromQueue = true;
                } else {
                    slotToDisplay = prevHeld;
                }

                // 3. Mark newly scheduled slot as in-flight (Only for real DeckLink hardware DMA)
                if (output && slotToDisplay >= 0 && slotToDisplay < numBufs) {
                    inFlightArr[slotToDisplay]++;
                }

                // Always notify decoder thread so it can immediately produce next frame without lag
                qCv->notify_all();
            }

            // 4. Schedule next frame (Strict 1:1 pacing with hardware clock drift protection)
            if (slotToDisplay >= 0) {
                int64_t t = 0;
                if (output) {
                    BMDTimeValue streamTime = 0;
                    if (output->GetScheduledStreamTime(ts, &streamTime, nullptr) == S_OK) {
                        int64_t sTime = (int64_t)streamTime;
                        int64_t curNext = nextTime->load(std::memory_order_relaxed);
                        int64_t minRunway = sTime + (int64_t)fd;
                        int64_t maxRunway = sTime + 4 * (int64_t)fd;
                        if (curNext < minRunway || curNext > maxRunway) {
                            // Re-anchor schedule runway to streamTime + 2 frames (tight 80ms latency at 25p)
                            nextTime->store(sTime + 2 * (int64_t)fd, std::memory_order_relaxed);
                        }
                    }
                    t = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
                    output->ScheduleVideoFrame(frames[slotToDisplay], (BMDTimeValue)t, fd, ts);
                } else {
                    t = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
                }

#if defined(__APPLE__) && TARGET_OS_MAC
                if (frameDataArr && slotToDisplay >= 0 && slotToDisplay < numBufs && frameDataArr[slotToDisplay]) {
                    if (hasNewFrameFromQueue) {
                        PushFrameToSharedIOSurface(frameDataArr[slotToDisplay], frameW, frameH, t);
                    }
                }
#endif
            }
            return S_OK;
        }

        // M2: re-entrancy guard + owned restart thread — a raw .detach() here
        // captures `this` (stack ScheduledCallback) and can outlive RunStream.
        // Port of linux isRestartingPlayout; joinRestart() runs at cleanup.
        std::atomic<bool> isRestartingPlayout{false};
        std::thread restartThread;
        std::mutex restartMx;

        void joinRestartThread() {
            std::thread t;
            {
                std::lock_guard<std::mutex> lk(restartMx);
                t = std::move(restartThread);
            }
            if (t.joinable()) t.join();
        }

        HRESULT ScheduledPlaybackHasStopped() override {
            if (!active->load(std::memory_order_relaxed) || !g_running || !output) return S_OK;
            if (isRestartingPlayout.exchange(true, std::memory_order_acq_rel)) {
                return S_OK; // M2: already restarting — do not stack threads
            }
            std::cerr << "[DeckLink Engine] Warning: Scheduled playback stopped. Restarting scheduled playout..." << std::endl;
            std::thread prev;
            {
                std::lock_guard<std::mutex> lk(restartMx);
                prev = std::move(restartThread);
                restartThread = std::thread([this]() {
                    std::this_thread::sleep_for(std::chrono::milliseconds(20));
                    if (!active->load(std::memory_order_relaxed) || !g_running) {
                        isRestartingPlayout.store(false, std::memory_order_release);
                        return;
                    }
                    int held = displayedIdx->load(std::memory_order_relaxed);
                    if (held < 0 || held >= numBufs) held = 0;
                    {
                        std::lock_guard<std::mutex> lock(*qMutex);
                        while (!readyQ->empty()) readyQ->pop();
                        for (int i = 0; i < numBufs; ++i) {
                            inFlightArr[i] = 0;
                            isQueuedArr[i] = false;
                        }
                        inFlightArr[held] = 4;
                    }
                    int64_t t = 0;
                    for (int i = 0; i < 4; ++i, t += fd) {
                        output->ScheduleVideoFrame(frames[held], (BMDTimeValue)t, fd, ts);
                    }
                    nextTime->store(t, std::memory_order_relaxed);
                    output->StartScheduledPlayback(0, ts, 1.0);
                    isRestartingPlayout.store(false, std::memory_order_release);
                });
            }
            // M2: join previous restart (≤20ms sleep + schedule) so we never
            // stack unbounded detached threads on a flapping SDI callback.
            if (prev.joinable()) prev.join();
            return S_OK;
        }
        HRESULT QueryInterface(REFIID, LPVOID*) override { return E_NOINTERFACE; }
        ULONG   AddRef()  override { return 1; }
        ULONG   Release() override { return 1; }
    } callback;

    callback.output      = deckLinkOutput;
    callback.frames      = videoFrames;
    callback.qMutex      = &queueMutex;
    callback.qCv         = &queueCv;
    callback.readyQ      = &readyQueue;
    callback.isQueuedArr = isQueued;
    callback.inFlightArr = inFlight;
    callback.displayedIdx= &displayedIndex;
    callback.active      = &callbackActive;
    callback.nextTime    = &nextScheduleTime;
    callback.fd          = frameDuration;
    callback.ts          = timeScale;
    callback.numBufs     = NUM_BUFFERS;
    callback.frameDataArr= frameDataPtrs;
    callback.frameW      = width;
    callback.frameH      = height;

    std::thread virtualClockThread;
    if (deckLinkOutput) {
        deckLinkOutput->SetScheduledFrameCompletionCallback(&callback);

        // ─── Pre-roll (4 frames for rock-solid 160ms runway) ───────────────────
#if defined(__APPLE__) && TARGET_OS_MAC
        PushFrameToSharedIOSurface(frameDataPtrs[0], width, height, 0);
#endif
        int64_t t = 0;
        for (int i = 0; i < 4; ++i, t += frameDuration) {
            deckLinkOutput->ScheduleVideoFrame(videoFrames[0], (BMDTimeValue)t, frameDuration, timeScale);
        }
        nextScheduleTime.store(t, std::memory_order_relaxed);

        if (deckLinkOutput->StartScheduledPlayback(0, timeScale, 1.0) != S_OK) {
            std::cerr << "[DeckLink Engine] Error: Failed to start scheduled playback." << std::endl;
            for (int i = 0; i < NUM_BUFFERS; ++i) if (videoFrames[i]) videoFrames[i]->Release();
            deckLinkOutput->DisableVideoOutput();
            deckLinkOutput->Release();
            if (targetDevice) targetDevice->Release();
            return 1;
        }
    } else {
#if defined(__APPLE__) && TARGET_OS_MAC
        PushFrameToSharedIOSurface(frameDataPtrs[0], width, height, 0);
#endif
        nextScheduleTime.store(4 * frameDuration, std::memory_order_relaxed);
        std::cout << "[Virtual Viewport] Starting Virtual Clock pacing thread (" << ((double)timeScale / (double)frameDuration) << " fps)..." << std::endl;
        virtualClockThread = std::thread([&callback, frameDuration, timeScale, &callbackActive]() {
            using clock = std::chrono::steady_clock;
            int64_t intervalNs = (int64_t)(1000000000ULL * (uint64_t)frameDuration / (uint64_t)timeScale);
            if (intervalNs <= 0) intervalNs = 40000000;
            auto frameInterval = std::chrono::nanoseconds(intervalNs);
            auto nextFrameTime = clock::now();
            while (g_running && callbackActive.load(std::memory_order_relaxed)) {
                callback.ScheduledFrameCompleted(nullptr, (BMDOutputFrameCompletionResult)0);
                nextFrameTime += frameInterval;
                auto now = clock::now();
                if (now < nextFrameTime) {
                    std::this_thread::sleep_until(nextFrameTime);
                } else if (now - nextFrameTime > frameInterval * 2) {
                    nextFrameTime = now;
                }
            }
        });
    }

    // ─── In-Memory Grading & Multithreaded Worker State ────────────────────
    ColorParams currentParams;
    std::mutex paramsMutex;
    LUTCube currentLUT;
    std::mutex lutMutex;

    FrameThreadPool workerPool;

    // Raw un-graded frame buffer storage (for holding & instant re-render)
    std::vector<uint8_t> heldRawFrame(frameSize, 0);
    std::atomic<bool> hasHeldRawFrame{false};
    std::mutex heldRawMutex;

    std::mutex renderMutex;

#ifdef ENABLE_METAL
    MetalColorGrader metalGrader;
    bool metalAvailable = metalGrader.init(width, height);
    if (metalAvailable) {
        std::cerr << "[DeckLink Output Engine] Apple Metal GPU Acceleration ACTIVE on: " << metalGrader.getDeviceName() << " (" << width << "x" << height << ")" << std::endl;
    } else {
        std::cerr << "[DeckLink Output Engine] Metal GPU not available — using Multi-Threaded SIMD CPU Fallback" << std::endl;
    }
#else
    bool metalAvailable = false;
#endif

    // ─── In-Memory LUT Cache & High-Speed Handover ───────────────────────────
    std::unordered_map<std::string, LUTCube> lutCache;

    auto ApplyLutUpdate = [&](const std::string& newLutPath) {
        if (!newLutPath.empty() && newLutPath != "none") {
            bool needLoad = false;
            {
                std::lock_guard<std::mutex> lk(lutMutex);
                needLoad = (currentLUT.loaded_path != newLutPath);
            }
            if (needLoad) {
                std::lock_guard<std::mutex> lk(lutMutex);
                auto it = lutCache.find(newLutPath);
                if (it != lutCache.end()) {
#ifdef ENABLE_METAL
                    if (metalAvailable) {
                        if (it->second.size > 0 && !it->second.table.empty()) {
                            metalGrader.updateLut(it->second.table.data(), it->second.size);
                        } else {
                            metalGrader.updateLut(nullptr, 0);
                        }
                    }
#endif
                    currentLUT = it->second;
                } else {
                    LUTCube tempLut;
                    if (tempLut.load(newLutPath)) {
#ifdef ENABLE_METAL
                        if (metalAvailable) {
                            if (tempLut.size > 0 && !tempLut.table.empty()) {
                                metalGrader.updateLut(tempLut.table.data(), tempLut.size);
                            } else {
                                metalGrader.updateLut(nullptr, 0);
                            }
                        }
#endif
                        currentLUT = tempLut;
                        lutCache[newLutPath] = std::move(tempLut);
                    }
                }
            }
        } else {
#ifdef ENABLE_METAL
            if (metalAvailable) {
                metalGrader.updateLut(nullptr, 0);
            }
#endif
            std::lock_guard<std::mutex> lk(lutMutex);
            if (!currentLUT.loaded_path.empty()) {
                currentLUT.clear();
            }
        }
    };

    // ─── CPU Frame Transition Compositor ─────────────────────────────────────
    // Blends outgoing frame (out) and incoming frame (in) pixel-by-pixel.
    // All buffers are BGRA, 4 bytes/pixel, width*height*4 bytes total.
    // progress: 0.0 = fully outgoing, 1.0 = fully incoming (mirrors WebGL applyTransition)
    auto CompositeTransitionCPU = [&](
        const uint8_t* inBuf,   // active clip decoded frame (BGRA)
        const uint8_t* outBuf,  // outgoing clip held frame (BGRA, unused for single-sided)
        uint8_t*       dst,     // destination scratch buffer
        float          progress,
        int            transType,
        bool           isSingleSided = false,
        bool           isTailFade    = false
    ) {
        if (!inBuf || !dst) return;
        const int totalPixels = width * height;
        float p  = std::max(0.0f, std::min(1.0f, progress));
        float ip = 1.0f - p; // inverse progress

        if (isSingleSided) {
            // Single-sided edge transition (Head Fade In or Tail Fade Out)
            // Head Fade In (!isTailFade): p 0.0 -> 1.0 (black/white -> full video)
            // Tail Fade Out (isTailFade): p 0.0 -> 1.0 (full video -> black/white)
            float t = isTailFade ? (1.0f - p) : p; // 1.0 = 100% video, 0.0 = 100% black/white

            switch (transType) {
                case 1: // Dip to Black / Fade Black
                case 3: { // Cross Dissolve (for single clip, dissolves in from / out to black)
                    for (int i = 0; i < totalPixels; ++i) {
                        const int o = i * 4;
                        dst[o+0] = (uint8_t)(inBuf[o+0] * t + 0.5f);
                        dst[o+1] = (uint8_t)(inBuf[o+1] * t + 0.5f);
                        dst[o+2] = (uint8_t)(inBuf[o+2] * t + 0.5f);
                        dst[o+3] = 255;
                    }
                    break;
                }
                case 2: { // Dip to White / Fade White
                    float whiteAmt = 255.0f * (1.0f - t);
                    for (int i = 0; i < totalPixels; ++i) {
                        const int o = i * 4;
                        dst[o+0] = (uint8_t)(inBuf[o+0] * t + whiteAmt + 0.5f);
                        dst[o+1] = (uint8_t)(inBuf[o+1] * t + whiteAmt + 0.5f);
                        dst[o+2] = (uint8_t)(inBuf[o+2] * t + whiteAmt + 0.5f);
                        dst[o+3] = 255;
                    }
                    break;
                }
                case 4: { // Wipe Left
                    int edgeX = (int)(t * width);
                    for (int y = 0; y < height; ++y) {
                        for (int x = 0; x < width; ++x) {
                            const int o = (y * width + x) * 4;
                            if (x < edgeX) {
                                dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1]; dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                            } else {
                                dst[o+0] = 0; dst[o+1] = 0; dst[o+2] = 0; dst[o+3] = 255;
                            }
                        }
                    }
                    break;
                }
                case 5: { // Wipe Right
                    int edgeX = (int)((1.0f - t) * width);
                    for (int y = 0; y < height; ++y) {
                        for (int x = 0; x < width; ++x) {
                            const int o = (y * width + x) * 4;
                            if (x >= edgeX) {
                                dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1]; dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                            } else {
                                dst[o+0] = 0; dst[o+1] = 0; dst[o+2] = 0; dst[o+3] = 255;
                            }
                        }
                    }
                    break;
                }
                case 6: { // Wipe Up
                    int edgeY = (int)(t * height);
                    for (int y = 0; y < height; ++y) {
                        for (int x = 0; x < width; ++x) {
                            const int o = (y * width + x) * 4;
                            if (y < edgeY) {
                                dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1]; dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                            } else {
                                dst[o+0] = 0; dst[o+1] = 0; dst[o+2] = 0; dst[o+3] = 255;
                            }
                        }
                    }
                    break;
                }
                case 7: { // Wipe Down
                    int edgeY = (int)((1.0f - t) * height);
                    for (int y = 0; y < height; ++y) {
                        for (int x = 0; x < width; ++x) {
                            const int o = (y * width + x) * 4;
                            if (y >= edgeY) {
                                dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1]; dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                            } else {
                                dst[o+0] = 0; dst[o+1] = 0; dst[o+2] = 0; dst[o+3] = 255;
                            }
                        }
                    }
                    break;
                }
                default:
                    std::memcpy(dst, inBuf, (size_t)totalPixels * 4);
                    break;
            }
            return;
        }

        if (!outBuf) {
            std::memcpy(dst, inBuf, (size_t)totalPixels * 4);
            return;
        }

        switch (transType) {
            case 1: { // Dip to Black: Outgoing fades to black, then Incoming fades in from black
                if (p < 0.5f) {
                    float t = 1.0f - (p * 2.0f); // 1.0 -> 0.0
                    for (int i = 0; i < totalPixels; ++i) {
                        const int o = i * 4;
                        dst[o+0] = (uint8_t)(outBuf[o+0] * t + 0.5f);
                        dst[o+1] = (uint8_t)(outBuf[o+1] * t + 0.5f);
                        dst[o+2] = (uint8_t)(outBuf[o+2] * t + 0.5f);
                        dst[o+3] = 255;
                    }
                } else {
                    float t = (p - 0.5f) * 2.0f; // 0.0 -> 1.0
                    for (int i = 0; i < totalPixels; ++i) {
                        const int o = i * 4;
                        dst[o+0] = (uint8_t)(inBuf[o+0] * t + 0.5f);
                        dst[o+1] = (uint8_t)(inBuf[o+1] * t + 0.5f);
                        dst[o+2] = (uint8_t)(inBuf[o+2] * t + 0.5f);
                        dst[o+3] = 255;
                    }
                }
                break;
            }
            case 2: { // Dip to White / Camera Flash: Outgoing blooms to white, then Incoming decays from white
                if (p < 0.5f) {
                    float t = p * 2.0f; // 0.0 -> 1.0
                    float flashBloom = std::pow(t, 1.2f);
                    float it = 1.0f - flashBloom;
                    for (int i = 0; i < totalPixels; ++i) {
                        const int o = i * 4;
                        dst[o+0] = (uint8_t)(outBuf[o+0] * it + 255.0f * flashBloom + 0.5f);
                        dst[o+1] = (uint8_t)(outBuf[o+1] * it + 255.0f * flashBloom + 0.5f);
                        dst[o+2] = (uint8_t)(outBuf[o+2] * it + 255.0f * flashBloom + 0.5f);
                        dst[o+3] = 255;
                    }
                } else {
                    float t = (p - 0.5f) * 2.0f; // 0.0 -> 1.0
                    float flashDecay = std::pow(1.0f - t, 1.2f); // 1.0 -> 0.0
                    float it = 1.0f - flashDecay;
                    for (int i = 0; i < totalPixels; ++i) {
                        const int o = i * 4;
                        dst[o+0] = (uint8_t)(inBuf[o+0] * it + 255.0f * flashDecay + 0.5f);
                        dst[o+1] = (uint8_t)(inBuf[o+1] * it + 255.0f * flashDecay + 0.5f);
                        dst[o+2] = (uint8_t)(inBuf[o+2] * it + 255.0f * flashDecay + 0.5f);
                        dst[o+3] = 255;
                    }
                }
                break;
            }
            case 3: { // Cross Dissolve: lerp(outgoing, incoming, progress)
                for (int i = 0; i < totalPixels; ++i) {
                    const int o = i * 4;
                    dst[o+0] = (uint8_t)(outBuf[o+0] * ip + inBuf[o+0] * p + 0.5f);
                    dst[o+1] = (uint8_t)(outBuf[o+1] * ip + inBuf[o+1] * p + 0.5f);
                    dst[o+2] = (uint8_t)(outBuf[o+2] * ip + inBuf[o+2] * p + 0.5f);
                    dst[o+3] = 255;
                }
                break;
            }
            case 4: { // Wipe Left (sweep right): x < progress*width → incoming, else outgoing
                int edgeX = (int)(p * width);
                for (int y = 0; y < height; ++y) {
                    for (int x = 0; x < width; ++x) {
                        const int o = (y * width + x) * 4;
                        if (x < edgeX) {
                            dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1];
                            dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                        } else {
                            dst[o+0] = outBuf[o+0]; dst[o+1] = outBuf[o+1];
                            dst[o+2] = outBuf[o+2]; dst[o+3] = 255;
                        }
                    }
                }
                break;
            }
            case 5: { // Wipe Right (sweep left): x > (1-progress)*width → incoming, else outgoing
                int edgeX = (int)(ip * width);
                for (int y = 0; y < height; ++y) {
                    for (int x = 0; x < width; ++x) {
                        const int o = (y * width + x) * 4;
                        if (x >= edgeX) {
                            dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1];
                            dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                        } else {
                            dst[o+0] = outBuf[o+0]; dst[o+1] = outBuf[o+1];
                            dst[o+2] = outBuf[o+2]; dst[o+3] = 255;
                        }
                    }
                }
                break;
            }
            case 6: { // Wipe Up (sweep down): y < progress*height → incoming, else outgoing
                int edgeY = (int)(p * height);
                for (int y = 0; y < height; ++y) {
                    for (int x = 0; x < width; ++x) {
                        const int o = (y * width + x) * 4;
                        if (y < edgeY) {
                            dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1];
                            dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                        } else {
                            dst[o+0] = outBuf[o+0]; dst[o+1] = outBuf[o+1];
                            dst[o+2] = outBuf[o+2]; dst[o+3] = 255;
                        }
                    }
                }
                break;
            }
            case 7: { // Wipe Down (sweep up): y > (1-progress)*height → incoming, else outgoing
                int edgeY = (int)(ip * height);
                for (int y = 0; y < height; ++y) {
                    for (int x = 0; x < width; ++x) {
                        const int o = (y * width + x) * 4;
                        if (y >= edgeY) {
                            dst[o+0] = inBuf[o+0]; dst[o+1] = inBuf[o+1];
                            dst[o+2] = inBuf[o+2]; dst[o+3] = 255;
                        } else {
                            dst[o+0] = outBuf[o+0]; dst[o+1] = outBuf[o+1];
                            dst[o+2] = outBuf[o+2]; dst[o+3] = 255;
                        }
                    }
                }
                break;
            }
            default: { // No transition / passthrough
                std::memcpy(dst, inBuf, (size_t)totalPixels * 4);
                break;
            }
        }
    };

    auto ApplyMotionAnimation = [](
        int motionIn, int motionOut,
        float basePosX, float basePosY,
        float baseScaleX, float baseScaleY,
        float baseOpacity,
        float inDurSec, float outDurSec, float clipDurSec, float elapsedSec
    ) {
        struct MotionRes { float px; float py; float sx; float sy; float op; };
        MotionRes r = { basePosX, basePosY, baseScaleX, baseScaleY, baseOpacity };
        if (clipDurSec <= 0.001f) return r;

        // Clip boundary protection: outside clip boundaries, layer must not be visible!
        if (elapsedSec < 0.0f) {
            r.op = 0.0f;
            return r;
        }
        if (elapsedSec >= clipDurSec) {
            r.op = 0.0f;
            return r;
        }

        // 1. In Motion
        if (inDurSec > 0.001f && elapsedSec >= 0.0f && elapsedSec < inDurSec) {
            float p = std::max(0.0f, std::min(1.0f, elapsedSec / inDurSec));
            float inv = 1.0f - p;
            float e = 1.0f - (inv * inv * inv); // cubic ease-out

            if (motionIn == 1) { // slide_left (push in from right)
                r.px = basePosX + (1.0f - e) * 1.5f;
                r.op = baseOpacity * std::min(1.0f, p / 0.25f);
            } else if (motionIn == 2) { // slide_right (push in from left)
                r.px = basePosX - (1.0f - e) * 1.5f;
                r.op = baseOpacity * std::min(1.0f, p / 0.25f);
            } else if (motionIn == 3) { // slide_up (push in from bottom)
                r.py = basePosY - (1.0f - e) * 1.5f;
                r.op = baseOpacity * std::min(1.0f, p / 0.25f);
            } else if (motionIn == 4) { // slide_down (push in from top)
                r.py = basePosY + (1.0f - e) * 1.5f;
                r.op = baseOpacity * std::min(1.0f, p / 0.25f);
            } else if (motionIn == 5) { // zoom_pop
                r.sx = baseScaleX * e;
                r.sy = baseScaleY * e;
                r.op = baseOpacity * std::min(1.0f, p / 0.25f);
            } else if (motionIn == 6) { // zoom_pull / push_pull
                float sMul = 1.0f + 0.4f * (1.0f - e);
                r.sx = baseScaleX * sMul;
                r.sy = baseScaleY * sMul;
                r.op = baseOpacity * std::min(1.0f, p / 0.25f);
            } else if (motionIn == 7) { // dissolve
                r.op = baseOpacity * e;
            }
        }
        // 2. Out Motion
        else if (outDurSec > 0.001f) {
            float rem = clipDurSec - elapsedSec;
            if (rem >= 0.0f && rem < outDurSec) {
                float p = std::max(0.0f, std::min(1.0f, rem / outDurSec)); // 1.0 down to 0.0
                float q = 1.0f - p; // 0.0 up to 1.0 (exit progress)
                float e = q * q * q; // cubic ease-in

                if (motionOut == 1) { // slide_left (exit left)
                    r.px = basePosX - e * 1.5f;
                    r.op = baseOpacity * std::min(1.0f, p / 0.25f);
                } else if (motionOut == 2) { // slide_right (exit right)
                    r.px = basePosX + e * 1.5f;
                    r.op = baseOpacity * std::min(1.0f, p / 0.25f);
                } else if (motionOut == 3) { // slide_up (exit top)
                    r.py = basePosY + e * 1.5f;
                    r.op = baseOpacity * std::min(1.0f, p / 0.25f);
                } else if (motionOut == 4) { // slide_down (exit bottom)
                    r.py = basePosY - e * 1.5f;
                    r.op = baseOpacity * std::min(1.0f, p / 0.25f);
                } else if (motionOut == 5) { // zoom_pop
                    r.sx = baseScaleX * (1.0f - e);
                    r.sy = baseScaleY * (1.0f - e);
                    r.op = baseOpacity * std::min(1.0f, p / 0.25f);
                } else if (motionOut == 6) { // zoom_pull / push_pull
                    float sMul = 1.0f + 0.4f * e;
                    r.sx = baseScaleX * sMul;
                    r.sy = baseScaleY * sMul;
                    r.op = baseOpacity * std::min(1.0f, p / 0.25f);
                } else if (motionOut == 7) { // dissolve
                    r.op = baseOpacity * p;
                }
            }
        }
        return r;
    };

    // ─── Multi-Track DVE (Picture-in-Picture / Transform) Compositor ──────────
    struct DveState {
        bool        active        = false;
        std::string videoPath;
        double      seekTime      = -1.0;
        float       scaleX        = 1.0f;
        float       scaleY        = 1.0f;
        float       posX          = 0.0f;
        float       posY          = 0.0f;
        float       rotation      = 0.0f; // radians
        bool        flipH         = false;
        bool        flipV         = false;
        int         blendMode     = 0;    // 0=normal, 1=screen, 2=multiply, 3=add, 4=overlay
        float       cropL         = 0.0f;
        float       cropR         = 0.0f;
        float       cropT         = 0.0f;
        float       cropB         = 0.0f;
        float       baseOpacity   = 1.0f;
        float       opacity       = 1.0f;
        float       inDurSec      = 0.0f;
        float       outDurSec     = 0.0f;
        float       clipDurSec    = 0.0f;
        float       elapsedSec    = 0.0f;
        int         motionIn      = 0;    // 0=none, 1=slide_l, 2=slide_r, 3=slide_u, 4=slide_d, 5=pop, 6=push_pull, 7=dissolve
        int         motionOut     = 0;
        float       basePosX      = 0.0f;
        float       basePosY      = 0.0f;
        float       baseScaleX    = 1.0f;
        float       baseScaleY    = 1.0f;
    };

    auto CompositeDVE_CPU = [&](
        const uint8_t* baseBuf,
        const uint8_t* v2Buf,
        uint8_t*       dst,
        const DveState& dve
    ) {
        if (!dve.active || !v2Buf) {
            if (dst != baseBuf) std::memcpy(dst, baseBuf, (size_t)width * height * 4);
            return;
        }

        if (dst != baseBuf) std::memcpy(dst, baseBuf, (size_t)width * height * 4);

        float sx = std::max(0.001f, dve.scaleX);
        float sy = std::max(0.001f, dve.scaleY);
        float px = dve.posX;
        float py = dve.posY;
        float op = std::max(0.0f, std::min(1.0f, dve.opacity));
        if (op <= 0.001f) return;

        float cosR = std::cos(dve.rotation);
        float sinR = std::sin(dve.rotation);

        // Visible crop range in normalized V2 quad space
        float cL = std::max(0.0f, std::min(1.0f, dve.cropL));
        float cR = std::max(0.0f, std::min(1.0f, 1.0f - dve.cropR));
        float cT = std::max(0.0f, std::min(1.0f, dve.cropT));
        float cB = std::max(0.0f, std::min(1.0f, 1.0f - dve.cropB));

        if (cL >= cR || cT >= cB) return;

        float quadX[4] = { cL, cR, cL, cR };
        float quadY[4] = { cT, cT, cB, cB };

        float minU = 1e9f, maxU = -1e9f, minV = 1e9f, maxV = -1e9f;

        // Forward map 4 corners to find screen bounding box
        for (int k = 0; k < 4; ++k) {
            float rot_x = (quadX[k] - 0.5f) * sx;
            float rot_y = (quadY[k] - 0.5f) * sy;
            float p_x = rot_x * cosR + rot_y * sinR;
            float p_y = -rot_x * sinR + rot_y * cosR;
            float u = p_x + 0.5f + px;
            float v = p_y + 0.5f - py;
            if (dve.flipH) u = 1.0f - u;
            if (dve.flipV) v = 1.0f - v;
            minU = std::min(minU, u);
            maxU = std::max(maxU, u);
            minV = std::min(minV, v);
            maxV = std::max(maxV, v);
        }

        int xMin = std::max(0, (int)std::floor(minU * width));
        int xMax = std::min(width, (int)std::ceil(maxU * width) + 1);
        int yMin = std::max(0, (int)std::floor(minV * height));
        int yMax = std::min(height, (int)std::ceil(maxV * height) + 1);

        if (xMin >= xMax || yMin >= yMax) return;

        const float invW = 1.0f / (float)width;
        const float invH = 1.0f / (float)height;
        const float invSx = 1.0f / sx;
        const float invSy = 1.0f / sy;
        const int blendMode = dve.blendMode;

        const float du = dve.flipH ? -invW : invW;
        const float d_uv2_x = (du * cosR) * invSx;
        const float d_uv2_y = (du * sinR) * invSy;

        const int intOp = (int)std::round(op * 256.0f);

        const int dy = yMax - yMin;
        const size_t totalThreads = workerPool.GetNumThreads();
        const int sliceH = (dy + (int)totalThreads - 1) / (int)totalThreads;

        auto processRows = [&](int startY, int endY) {
            for (int y = startY; y < endY; ++y) {
                float raw_v = (y + 0.5f) * invH;
                float v = dve.flipV ? (1.0f - raw_v) : raw_v;
                float py_rel = v - 0.5f + py;

                float raw_u0 = (xMin + 0.5f) * invW;
                float u0 = dve.flipH ? (1.0f - raw_u0) : raw_u0;
                float px_rel0 = u0 - 0.5f - px;

                float rot_x0 = px_rel0 * cosR - py_rel * sinR;
                float rot_y0 = px_rel0 * sinR + py_rel * cosR;

                float cur_uv2_x = rot_x0 * invSx + 0.5f;
                float cur_uv2_y = rot_y0 * invSy + 0.5f;

                int dstRowOff = y * width * 4;

                for (int x = xMin; x < xMax; ++x) {
                    float uv2_x = cur_uv2_x;
                    float uv2_y = cur_uv2_y;
                    cur_uv2_x += d_uv2_x;
                    cur_uv2_y += d_uv2_y;

                    if (uv2_x < cL || uv2_x > cR || uv2_y < cT || uv2_y > cB) {
                        continue;
                    }

                    int srcX = std::max(0, std::min(width - 1, (int)(uv2_x * width)));
                    int srcY = std::max(0, std::min(height - 1, (int)(uv2_y * height)));

                    int dOff = dstRowOff + x * 4;
                    int sOff = srcY * width * 4 + srcX * 4;

                    int br = baseBuf[dOff + 0];
                    int bg = baseBuf[dOff + 1];
                    int bb = baseBuf[dOff + 2];

                    int fr = v2Buf[sOff + 0];
                    int fg = v2Buf[sOff + 1];
                    int fb = v2Buf[sOff + 2];

                    int res_r, res_g, res_b;

                    if (blendMode == 1) { // Screen
                        int bl_r = 255 - (((255 - br) * (255 - fr) + 127) / 255);
                        int bl_g = 255 - (((255 - bg) * (255 - fg) + 127) / 255);
                        int bl_b = 255 - (((255 - bb) * (255 - fb) + 127) / 255);
                        res_r = br + (((bl_r - br) * intOp) >> 8);
                        res_g = bg + (((bl_g - bg) * intOp) >> 8);
                        res_b = bb + (((bl_b - bb) * intOp) >> 8);
                    } else if (blendMode == 2) { // Multiply
                        int bl_r = (br * fr + 127) / 255;
                        int bl_g = (bg * fg + 127) / 255;
                        int bl_b = (bb * fb + 127) / 255;
                        res_r = br + (((bl_r - br) * intOp) >> 8);
                        res_g = bg + (((bl_g - bg) * intOp) >> 8);
                        res_b = bb + (((bl_b - bb) * intOp) >> 8);
                    } else if (blendMode == 3) { // Add
                        res_r = std::min(255, br + ((fr * intOp) >> 8));
                        res_g = std::min(255, bg + ((fg * intOp) >> 8));
                        res_b = std::min(255, bb + ((fb * intOp) >> 8));
                    } else if (blendMode == 4) { // Overlay
                        int bl_r = (br < 128) ? ((2 * br * fr + 127) / 255) : (255 - ((2 * (255 - br) * (255 - fr) + 127) / 255));
                        int bl_g = (bg < 128) ? ((2 * bg * fg + 127) / 255) : (255 - ((2 * (255 - bg) * (255 - fg) + 127) / 255));
                        int bl_b = (bb < 128) ? ((2 * bb * fb + 127) / 255) : (255 - ((2 * (255 - bb) * (255 - fb) + 127) / 255));
                        res_r = br + (((bl_r - br) * intOp) >> 8);
                        res_g = bg + (((bl_g - bg) * intOp) >> 8);
                        res_b = bb + (((bl_b - bb) * intOp) >> 8);
                    } else { // Normal (0)
                        res_r = (br * (256 - intOp) + fr * intOp) >> 8;
                        res_g = (bg * (256 - intOp) + fg * intOp) >> 8;
                        res_b = (bb * (256 - intOp) + fb * intOp) >> 8;
                    }

                    dst[dOff + 0] = (uint8_t)std::max(0, std::min(255, res_r));
                    dst[dOff + 1] = (uint8_t)std::max(0, std::min(255, res_g));
                    dst[dOff + 2] = (uint8_t)std::max(0, std::min(255, res_b));
                    dst[dOff + 3] = 255;
                }
            }
        };

        if (dy < 4 || totalThreads <= 1) {
            processRows(yMin, yMax);
        } else {
            workerPool.RunParallel([&](size_t s, size_t /*count*/) {
                int startY = yMin + (int)s * sliceH;
                int endY = std::min(yMax, startY + sliceH);
                if (startY < endY) {
                    processRows(startY, endY);
                }
            });
        }
    };

    // ─── Graphic / Background (G1 Layer: Image, Color, Gradient) Compositor ──────────
    struct G1State {
        bool        active      = false;
        std::string imagePath;
        std::string version;
        float       baseOpacity = 1.0f;
        float       opacity     = 1.0f;
        float       scaleX      = 1.0f;
        float       scaleY      = 1.0f;
        float       posX        = 0.0f;
        float       posY        = 0.0f;
        bool        isBg        = false;
        int         blendMode   = 0; // 0=normal, 1=screen, 2=multiply, 3=add
        float       inDurSec    = 0.0f;
        float       outDurSec   = 0.0f;
        float       clipDurSec  = 0.0f;
        float       elapsedSec  = 0.0f;
        int         motionIn    = 0;
        int         motionOut   = 0;
        float       basePosX    = 0.0f;
        float       basePosY    = 0.0f;
        float       baseScaleX  = 1.0f;
        float       baseScaleY  = 1.0f;
    };

    auto CompositeG1_CPU = [&](
        uint8_t*       dst,
        const uint8_t* g1Buf,
        const G1State& g1,
        int            g1W = 1920,
        int            g1H = 1080
    ) {
        if (!g1.active || !g1Buf || !dst) return;
        float op = std::max(0.0f, std::min(1.0f, g1.opacity));
        if (op <= 0.001f) return;

        float sx = std::max(0.001f, g1.scaleX);
        float sy = std::max(0.001f, g1.scaleY);
        float px = g1.posX;
        float py = g1.posY;

        // Fast path: full frame 1:1, no transform offset, and dimensions match
        if (std::fabs(sx - 1.0f) < 0.001f && std::fabs(sy - 1.0f) < 0.001f &&
            std::fabs(px) < 0.001f && std::fabs(py) < 0.001f &&
            g1W == width && g1H == height) {
            const int totalPixels = width * height;
            for (int i = 0; i < totalPixels; ++i) {
                int off = i * 4;
                uint8_t a = g1Buf[off + 3];
                if (a == 0) continue;
                float alpha = (a / 255.0f) * op;
                if (alpha <= 0.001f) continue;

                uint8_t sB = g1Buf[off + 0];
                uint8_t sG = g1Buf[off + 1];
                uint8_t sR = g1Buf[off + 2];
                uint8_t dB = dst[off + 0];
                uint8_t dG = dst[off + 1];
                uint8_t dR = dst[off + 2];

                uint8_t blB = sB, blG = sG, blR = sR;
                if (g1.blendMode == 1) { // Screen
                    blB = (uint8_t)(255 - ((255 - dB) * (255 - sB)) / 255);
                    blG = (uint8_t)(255 - ((255 - dG) * (255 - sG)) / 255);
                    blR = (uint8_t)(255 - ((255 - dR) * (255 - sR)) / 255);
                } else if (g1.blendMode == 2) { // Multiply
                    blB = (uint8_t)((dB * sB) / 255);
                    blG = (uint8_t)((dG * sG) / 255);
                    blR = (uint8_t)((dR * sR) / 255);
                } else if (g1.blendMode == 3) { // Add
                    blB = (uint8_t)std::min(255, (int)dB + (int)sB);
                    blG = (uint8_t)std::min(255, (int)dG + (int)sG);
                    blR = (uint8_t)std::min(255, (int)dR + (int)sR);
                }

                if (alpha >= 0.999f && g1.blendMode == 0) {
                    dst[off + 0] = sB;
                    dst[off + 1] = sG;
                    dst[off + 2] = sR;
                    dst[off + 3] = 255;
                } else {
                    float ialpha = 1.0f - alpha;
                    dst[off + 0] = (uint8_t)(dB * ialpha + blB * alpha + 0.5f);
                    dst[off + 1] = (uint8_t)(dG * ialpha + blG * alpha + 0.5f);
                    dst[off + 2] = (uint8_t)(dR * ialpha + blR * alpha + 0.5f);
                    dst[off + 3] = 255;
                }
            }
            return;
        }

        // Transformed path (scale / pos / UV stretch)
        float minU = 0.5f + px - 0.5f * sx;
        float maxU = 0.5f + px + 0.5f * sx;
        float minV = 0.5f - py - 0.5f * sy;
        float maxV = 0.5f - py + 0.5f * sy;

        int xMin = std::max(0, (int)std::floor(minU * width));
        int xMax = std::min(width, (int)std::ceil(maxU * width));
        int yMin = std::max(0, (int)std::floor(minV * height));
        int yMax = std::min(height, (int)std::ceil(maxV * height));

        if (xMin >= xMax || yMin >= yMax || g1W <= 0 || g1H <= 0) return;

        float invW = 1.0f / (float)width;
        float invH = 1.0f / (float)height;
        float invSx = 1.0f / sx;
        float invSy = 1.0f / sy;

        for (int y = yMin; y < yMax; ++y) {
            float v = (y + 0.5f) * invH;
            float uv_y = (v - 0.5f + py) * invSy + 0.5f;
            if (uv_y < 0.0f || uv_y > 1.0f) continue;
            int srcY = std::max(0, std::min(g1H - 1, (int)(uv_y * g1H)));

            int dstRowOff = y * width * 4;
            int srcRowOff = srcY * g1W * 4;

            for (int x = xMin; x < xMax; ++x) {
                float u = (x + 0.5f) * invW;
                float uv_x = (u - 0.5f - px) * invSx + 0.5f;
                if (uv_x < 0.0f || uv_x > 1.0f) continue;
                int srcX = std::max(0, std::min(g1W - 1, (int)(uv_x * g1W)));

                int dOff = dstRowOff + x * 4;
                int sOff = srcRowOff + srcX * 4;

                uint8_t a = g1Buf[sOff + 3];
                if (a == 0) continue;
                float alpha = (a / 255.0f) * op;
                if (alpha <= 0.001f) continue;

                uint8_t sB = g1Buf[sOff + 0];
                uint8_t sG = g1Buf[sOff + 1];
                uint8_t sR = g1Buf[sOff + 2];
                uint8_t dB = dst[dOff + 0];
                uint8_t dG = dst[dOff + 1];
                uint8_t dR = dst[dOff + 2];

                uint8_t blB = sB, blG = sG, blR = sR;
                if (g1.blendMode == 1) { // Screen
                    blB = (uint8_t)(255 - ((255 - dB) * (255 - sB)) / 255);
                    blG = (uint8_t)(255 - ((255 - dG) * (255 - sG)) / 255);
                    blR = (uint8_t)(255 - ((255 - dR) * (255 - sR)) / 255);
                } else if (g1.blendMode == 2) { // Multiply
                    blB = (uint8_t)((dB * sB) / 255);
                    blG = (uint8_t)((dG * sG) / 255);
                    blR = (uint8_t)((dR * sR) / 255);
                } else if (g1.blendMode == 3) { // Add
                    blB = (uint8_t)std::min(255, (int)dB + (int)sB);
                    blG = (uint8_t)std::min(255, (int)dG + (int)sG);
                    blR = (uint8_t)std::min(255, (int)dR + (int)sR);
                }

                if (alpha >= 0.999f && g1.blendMode == 0) {
                    dst[dOff + 0] = sB;
                    dst[dOff + 1] = sG;
                    dst[dOff + 2] = sR;
                    dst[dOff + 3] = 255;
                } else {
                    float ialpha = 1.0f - alpha;
                    dst[dOff + 0] = (uint8_t)(dB * ialpha + blB * alpha + 0.5f);
                    dst[dOff + 1] = (uint8_t)(dG * ialpha + blG * alpha + 0.5f);
                    dst[dOff + 2] = (uint8_t)(dR * ialpha + blR * alpha + 0.5f);
                    dst[dOff + 3] = 255;
                }
            }
        }
    };

    // ─── Character Generator (G2 Overlay / Lower Thirds / Titles) Compositor ──────────
    struct CgState {
        bool        active      = false;
        std::string imagePath;
        std::string version;
        float       baseOpacity = 1.0f;
        float       opacity     = 1.0f;
        float       scaleX      = 1.0f;
        float       scaleY      = 1.0f;
        float       posX        = 0.0f;
        float       posY        = 0.0f;
        float       inDurSec    = 0.0f;
        float       outDurSec   = 0.0f;
        float       clipDurSec  = 0.0f;
        float       elapsedSec  = 0.0f;
        bool        isScroll    = false;
    };

    auto CompositeCG_CPU = [&](
        uint8_t*       dst,
        const uint8_t* cgBuf,
        const CgState& cg,
        int            cgW = 1920,
        int            cgH = 1080
    ) {
        if (!cg.active || !cgBuf || !dst) return;
        float op = std::max(0.0f, std::min(1.0f, cg.opacity));
        if (op <= 0.001f) return;

        // ─── Scrolling Credits Roll Playout Mode ───
        if (cg.isScroll && cgH > 0) {
            float clipDur = std::max(0.1f, cg.clipDurSec);
            float scrollProgress = std::max(0.0f, std::min(1.0f, cg.elapsedSec / clipDur));
            float totalDist = (float)(height + cgH);
            float startY = (float)height - scrollProgress * totalDist;

            int yStart = std::max(0, (int)std::floor(startY));
            int yEnd = std::min(height, (int)std::ceil(startY + cgH));
            int maxW = std::min(width, cgW);

            for (int y = yStart; y < yEnd; ++y) {
                int srcY = (int)((float)y - startY);
                if (srcY < 0 || srcY >= cgH) continue;

                // Soft edge feathering at top 120px and bottom 120px
                float edgeFade = 1.0f;
                if (y < 120) edgeFade = (float)y / 120.0f;
                else if (y > height - 120) edgeFade = (float)(height - y) / 120.0f;
                float effAlpha = op * edgeFade;
                if (effAlpha <= 0.001f) continue;
                int alphaScale = (int)(effAlpha * 256.0f + 0.5f);

                int dstRowOff = y * width * 4;
                int srcRowOff = srcY * cgW * 4;

                for (int x = 0; x < maxW; ++x) {
                    int sOff = srcRowOff + x * 4;
                    uint8_t a = cgBuf[sOff + 3];
                    if (a == 0) continue;

                    int effA = (a * alphaScale) >> 8;
                    if (effA <= 0) continue;
                    int dOff = dstRowOff + x * 4;

                    if (effA >= 255) {
                        dst[dOff + 0] = cgBuf[sOff + 0];
                        dst[dOff + 1] = cgBuf[sOff + 1];
                        dst[dOff + 2] = cgBuf[sOff + 2];
                        dst[dOff + 3] = 255;
                    } else {
                        int invA = 255 - effA;
                        dst[dOff + 0] = (uint8_t)((dst[dOff + 0] * invA + cgBuf[sOff + 0] * effA + 127) / 255);
                        dst[dOff + 1] = (uint8_t)((dst[dOff + 1] * invA + cgBuf[sOff + 1] * effA + 127) / 255);
                        dst[dOff + 2] = (uint8_t)((dst[dOff + 2] * invA + cgBuf[sOff + 2] * effA + 127) / 255);
                        dst[dOff + 3] = 255;
                    }
                }
            }
            return;
        }

        float sx = std::max(0.001f, cg.scaleX);
        float sy = std::max(0.001f, cg.scaleY);
        float px = cg.posX;
        float py = cg.posY;

        // Fast path: full frame 1:1, no transform offset
        if (std::fabs(sx - 1.0f) < 0.001f && std::fabs(sy - 1.0f) < 0.001f &&
            std::fabs(px) < 0.001f && std::fabs(py) < 0.001f) {
            const int totalPixels = width * height;
            for (int i = 0; i < totalPixels; ++i) {
                int off = i * 4;
                uint8_t a = cgBuf[off + 3];
                if (a == 0) continue;
                float alpha = (a / 255.0f) * op;
                if (alpha <= 0.001f) continue;
                if (alpha >= 0.999f) {
                    dst[off + 0] = cgBuf[off + 0];
                    dst[off + 1] = cgBuf[off + 1];
                    dst[off + 2] = cgBuf[off + 2];
                    dst[off + 3] = 255;
                } else {
                    float ialpha = 1.0f - alpha;
                    dst[off + 0] = (uint8_t)(dst[off + 0] * ialpha + cgBuf[off + 0] * alpha + 0.5f);
                    dst[off + 1] = (uint8_t)(dst[off + 1] * ialpha + cgBuf[off + 1] * alpha + 0.5f);
                    dst[off + 2] = (uint8_t)(dst[off + 2] * ialpha + cgBuf[off + 2] * alpha + 0.5f);
                    dst[off + 3] = 255;
                }
            }
            return;
        }

        // Transformed path (scale / pos)
        float minU = 0.5f + px - 0.5f * sx;
        float maxU = 0.5f + px + 0.5f * sx;
        float minV = 0.5f - py - 0.5f * sy;
        float maxV = 0.5f - py + 0.5f * sy;

        int xMin = std::max(0, (int)std::floor(minU * width));
        int xMax = std::min(width, (int)std::ceil(maxU * width));
        int yMin = std::max(0, (int)std::floor(minV * height));
        int yMax = std::min(height, (int)std::ceil(maxV * height));

        if (xMin >= xMax || yMin >= yMax) return;

        float invW = 1.0f / (float)width;
        float invH = 1.0f / (float)height;
        float invSx = 1.0f / sx;
        float invSy = 1.0f / sy;

        for (int y = yMin; y < yMax; ++y) {
            float v = (y + 0.5f) * invH;
            float uv_y = (v - 0.5f + py) * invSy + 0.5f;
            if (uv_y < 0.0f || uv_y > 1.0f) continue;
            int srcY = std::max(0, std::min(height - 1, (int)(uv_y * height)));

            int dstRowOff = y * width * 4;
            int srcRowOff = srcY * width * 4;

            for (int x = xMin; x < xMax; ++x) {
                float u = (x + 0.5f) * invW;
                float uv_x = (u - 0.5f - px) * invSx + 0.5f;
                if (uv_x < 0.0f || uv_x > 1.0f) continue;
                int srcX = std::max(0, std::min(width - 1, (int)(uv_x * width)));

                int dOff = dstRowOff + x * 4;
                int sOff = srcRowOff + srcX * 4;

                uint8_t a = cgBuf[sOff + 3];
                if (a == 0) continue;
                float alpha = (a / 255.0f) * op;
                if (alpha <= 0.001f) continue;

                if (alpha >= 0.999f) {
                    dst[dOff + 0] = cgBuf[sOff + 0];
                    dst[dOff + 1] = cgBuf[sOff + 1];
                    dst[dOff + 2] = cgBuf[sOff + 2];
                    dst[dOff + 3] = 255;
                } else {
                    float ialpha = 1.0f - alpha;
                    dst[dOff + 0] = (uint8_t)(dst[dOff + 0] * ialpha + cgBuf[sOff + 0] * alpha + 0.5f);
                    dst[dOff + 1] = (uint8_t)(dst[dOff + 1] * ialpha + cgBuf[sOff + 1] * alpha + 0.5f);
                    dst[dOff + 2] = (uint8_t)(dst[dOff + 2] * ialpha + cgBuf[sOff + 2] * alpha + 0.5f);
                    dst[dOff + 3] = 255;
                }
            }
        }
    };

    // Helper: Execute parallel grading on src -> dst (Metal GPU accelerated with CPU SIMD fallback)
    auto RenderFrameParallel = [&](const uint8_t* srcBuf, uint8_t* dstBuf, const ColorParams& params) {
        std::lock_guard<std::mutex> renderLock(renderMutex);
        PrimaryLookupTables luts;
        BuildPrimaryTables(params, luts);

#ifdef ENABLE_METAL
        if (metalAvailable) {
            MetalColorParams mp;
            if (params.view_mode == "log") mp.view_mode = 1;
            else if (params.view_mode == "false_color") mp.view_mode = 2;
            else if (params.view_mode == "zebra") mp.view_mode = 3;
            else if (params.view_mode == "blue_only") mp.view_mode = 4;
            else if (params.view_mode == "mono") mp.view_mode = 5;
            else mp.view_mode = 0; // lut1

            mp.bypass = params.bypass;
            if (params.zebra_mode == "skin") mp.zebra_mode = 1;
            else if (params.zebra_mode == "gray") mp.zebra_mode = 2;
            else mp.zebra_mode = 0; // highlights

            mp.log_format_idx = params.log_format_idx;
            mp.highlights = params.highlights;
            mp.shadows = params.shadows;
            mp.saturation = params.saturation;
            mp.lut_mix = params.lut_mix;

            {
                std::lock_guard<std::mutex> lock(lutMutex);
                mp.has_lut = (currentLUT.size > 0 && !currentLUT.table.empty());
            }

            memcpy(mp.primary_lut_r, luts.r, 256 * sizeof(float));
            memcpy(mp.primary_lut_g, luts.g, 256 * sizeof(float));
            memcpy(mp.primary_lut_b, luts.b, 256 * sizeof(float));

            if (metalGrader.render(srcBuf, dstBuf, width, height, noFlip, mp)) {
                return;
            }
        }
#endif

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

        const size_t totalThreads = workerPool.GetNumThreads();
        const int sliceHeight = height / (int)totalThreads;

        workerPool.RunParallel([&](size_t s, size_t count) {
            int start_y = (int)s * sliceHeight;
            int end_y = (s == count - 1) ? height : (int)(s + 1) * sliceHeight;
            ProcessFrameSlice(srcBuf, dstBuf, width, start_y, end_y, height, noFlip, params, luts, lutData, lutSize);
        });
    };

    // ─── Video Decoder Transport State (The Bridge 2.0) ───────────────────
    std::mutex decoderMutex;
    DecoderCache decoderCache(12);
    std::shared_ptr<VideoDecoder> activeDecoder = nullptr;
    RamFrameCache ramCache(600, frameSize, 6ULL << 30); // M4: 600-frame depth + 6GB byte cap (4K guard)

    // Buffer for command-driven atomic decode & seek
    std::vector<uint8_t> cmdRawBuf(frameSize, 0);
    std::atomic<uint64_t> playoutGeneration{0};

    // ─── Reverse Pre-Cache Background Thread ─────────────────────────────────
    // Flame-style: a dedicated background thread pre-fills ramCache with all
    // GOPs below the current reverse position so the render thread never blocks.
    // reversePreCacheEpoch is a launch counter: each launch bumps it so the
    // previous thread sees a mismatch and exits promptly. We always JOIN the
    // previous thread (never detach) — detached threads capture & of RunStream
    // locals (ramCache, generations) and would UAF if they outlived this scope;
    // a joinable std::thread left un-joined at scope exit calls std::terminate.
    std::atomic<uint64_t> reversePreCacheGen{0};
    std::atomic<uint64_t> reversePreCacheEpoch{0};
    std::thread          reversePreCacheThread;

    // Launch (or re-launch) the background pre-cache thread for reverse playback.
    // Opens a SEPARATE VideoDecoder for the same file so the main decoder is never
    // disturbed.  The thread decodes forward from (targetT - GOP_budget) → targetT
    // for every GOP going backward toward t=0, filling ramCache on each frame.
    auto launchReversePreCache = [&](const std::string& filePath, double targetT,
                                     int outW, int outH, double fileFps,
                                     uint64_t curGen) {
        // Invalidate any running pre-cache thread, then join it before relaunch.
        const uint64_t myEpoch =
            reversePreCacheEpoch.fetch_add(1, std::memory_order_acq_rel) + 1;
        reversePreCacheGen.store(curGen, std::memory_order_release);

        if (reversePreCacheThread.joinable())
            reversePreCacheThread.join(); // exits on epoch/gen mismatch

        reversePreCacheThread = std::thread([&, filePath, targetT, outW, outH,
                                              fileFps, curGen, myEpoch]() {
            auto stillValid = [&]() {
                return g_running &&
                       reversePreCacheEpoch.load(std::memory_order_acquire) == myEpoch &&
                       reversePreCacheGen.load(std::memory_order_acquire) == curGen &&
                       playoutGeneration.load(std::memory_order_acquire) == curGen;
            };
            // Open an independent decoder — never touches activeDecoder
            auto bgDecoder = std::make_shared<VideoDecoder>();
            if (!bgDecoder->open(filePath, outW, outH)) return;

            std::vector<uint8_t> bgBuf(outW * outH * 4, 0);

            // Walk backward from targetT toward 0, one keyframe-boundary at a time.
            // Each iteration decodes one full GOP segment and stores every frame.
            double segEnd = targetT;
            while (segEnd > 0.001) {
                if (!stillValid()) return; // generation/epoch changed or shutting down

                // Seek BACKWARD to the keyframe preceding segEnd.
                // IMPORTANT: seekKeyframeOnly sets current_pts_sec = requested time,
                // NOT the actual keyframe PTS that FFmpeg landed on.
                // We must decode the first frame to discover the real keyframe PTS.
                bgDecoder->seekKeyframeOnly(segEnd);

                if (!stillValid()) return;

                // Decode first frame → reveals the actual keyframe PTS
                if (!bgDecoder->decodeNextFrame(bgBuf.data())) break;
                double gopStart = bgDecoder->current_pts_sec; // ACTUAL keyframe PTS

                // Store the keyframe itself
                {
                    int64_t kfIdx = (int64_t)std::round(gopStart * fileFps);
                    ramCache.put(filePath, kfIdx, gopStart, bgBuf.data());
                }

                // Decode remaining frames from gopStart+1 → segEnd, storing every frame
                while (true) {
                    if (!stillValid()) return;
                    if (!bgDecoder->decodeNextFrame(bgBuf.data())) break;
                    int64_t idx = (int64_t)std::round(bgDecoder->current_pts_sec * fileFps);
                    ramCache.put(filePath, idx, bgDecoder->current_pts_sec, bgBuf.data());
                    if (bgDecoder->current_pts_sec >= segEnd) break;
                }

                // Next segment: end just before this GOP's keyframe (triggers previous keyframe)
                if (gopStart <= 0.001) break; // reached start of file
                segEnd = gopStart - (1.0 / fileFps);
            }
        });
    };

    std::atomic<bool> isLooping{false};
    std::atomic<bool> shouldSeek{false};
    std::atomic<double> targetSeekTime{0.0};
    std::atomic<double> playbackSpeed{1.0};
    std::atomic<double> syncOffsetFrames{3.0}; // Default 3 frames playout pipeline lead compensation (~120ms at 25p). Active during playback only.
    std::atomic<double> currentAppliedOffsetFrames{0.0};
    std::atomic<double> masterSyncTime{-1.0};
    std::atomic<bool> hasMasterSync{false};
    std::atomic<bool> hasDecoderVideo{false};
    std::string activeVideoPath = initialVideoPath;

    // ─── Transition Compositor State ──────────────────────────────────────────────
    // Blends the outgoing clip's last frame (transOutFrameBuf) with the
    // incoming clip's current frame (rawVideoBuf) to produce SDI transitions.
    struct TransitionState {
        int    type          = 0;    // 0=none,1=fade_black,2=fade_white,3=dissolve,
                                     // 4=wipe_left,5=wipe_right,6=wipe_up,7=wipe_down
        float  progress      = 1.0f; // 0.0=fully outgoing, 1.0=fully incoming
        float  durSec        = 0.0f;
        bool   active        = false;
        bool   inHasHandle   = true; // false = incoming clip has no head handle, hold frame 0 until progress >= 0.5
        bool   isSingleSided = false;// true = single-sided clip edge fade (fadeIn / fadeOut)
        bool   isTailFade    = false;// false = Head Fade In, true = Tail Fade Out
        bool   outReversed   = false;// true = outgoing clip has reverse motion
        double outSpeed      = 1.0;  // outgoing clip playback speed multiplier
        bool   inReversed    = false;// true = incoming clip has reverse motion
        double inSpeed       = 1.0;  // incoming clip playback speed multiplier
        double timelineSpeed = 1.0;  // playhead speed along timeline (+1.0 = forward play, -1.0 = reverse shuttle)
    };
    std::mutex           transMutex;
    TransitionState      currentTransition;
    std::vector<uint8_t> blendBuf(frameSize, 0); // scratch buffer for composited frame

    // AB Roll Secondary Decoder (outgoing clip) — both clips decoded live simultaneously
    std::mutex                    transDecoderMutex;
    std::shared_ptr<VideoDecoder> transDecoder     = nullptr;
    std::string                   transDecoderPath;
    std::vector<uint8_t>          transRawBuf(frameSize, 0);      // live decoded outgoing frame
    std::vector<uint8_t>          transOutFrameBuf(frameSize, 0); // fallback: frozen heldRawFrame snapshot
    bool                          hasTransOutFrame = false;
    std::vector<uint8_t>          incomingHoldBuf(frameSize, 0);  // frozen frame 0 of incoming clip when no head handle
    bool                          hasIncomingHold  = false;

    // Multi-Track DVE Secondary Decoder (V2 overlay / PiP / PnP)
    std::mutex                    dveMutex;
    DveState                      currentDve;
    std::shared_ptr<VideoDecoder> dveDecoder       = nullptr;
    std::string                   dveDecoderPath;
    std::vector<uint8_t>          dveRawBuf(frameSize, 0);
    std::vector<uint8_t>          dveBlendBuf(frameSize, 0);

    // Graphic / Background State (G1 Layer: Images, Colors, Gradients)
    std::mutex                    g1Mutex;
    G1State                       currentG1;
    std::string                   g1DecoderPath;
    std::string                   g1DecoderVersion;
    int                           g1RawWidth       = width;
    int                           g1RawHeight      = height;
    std::vector<uint8_t>          g1RawBuf(frameSize, 0);
    bool                          hasG1Frame       = false;

    auto LoadG1Image = [&](const std::string& path, const std::string& ver) -> bool {
        if (path.empty()) return false;
        VideoDecoder dec;
        if (dec.open(path, width, 0)) {
            g1RawWidth = dec.getTargetWidth();
            g1RawHeight = dec.getTargetHeight();
            size_t reqSize = (size_t)g1RawWidth * (size_t)g1RawHeight * 4;
            if (g1RawBuf.size() != reqSize) {
                g1RawBuf.resize(reqSize, 0);
            }
            if (dec.decodeNextFrame(g1RawBuf.data())) {
                hasG1Frame = true;
                g1DecoderPath = path;
                g1DecoderVersion = ver;
                std::cout << "[DeckLink Engine] Successfully decoded G1 Graphic: " << path 
                          << " (" << g1RawWidth << "x" << g1RawHeight << ", isBg=" << currentG1.isBg << ", ver=" << ver << ")" << std::endl;
                return true;
            }
        }
        std::cerr << "[DeckLink Engine] Failed to decode G1 Graphic: " << path << std::endl;
        return false;
    };

    // Character Generator State (G2 overlay / Lower Thirds / Titles)
    std::mutex                    cgMutex;
    CgState                       currentCg;
    std::string                   cgDecoderPath;
    std::string                   cgDecoderVersion;
    bool                          cgDecoderWasScroll = false;
    int                           cgRawWidth       = width;
    int                           cgRawHeight      = height;
    std::vector<uint8_t>          cgRawBuf(frameSize, 0);
    bool                          hasCgFrame       = false;

    auto LoadCgImage = [&](const std::string& path, const std::string& ver) -> bool {
        if (path.empty()) return false;
        VideoDecoder dec;
        int targetH = currentCg.isScroll ? 0 : height;
        if (dec.open(path, width, targetH)) {
            cgRawWidth = dec.getTargetWidth();
            cgRawHeight = dec.getTargetHeight();
            size_t reqSize = (size_t)cgRawWidth * (size_t)cgRawHeight * 4;
            if (cgRawBuf.size() != reqSize) {
                cgRawBuf.resize(reqSize, 0);
            }
            if (dec.decodeNextFrame(cgRawBuf.data())) {
                hasCgFrame = true;
                cgDecoderPath = path;
                cgDecoderVersion = ver;
                cgDecoderWasScroll = currentCg.isScroll;
                std::cout << "[DeckLink Engine] Successfully decoded CG Overlay: " << path 
                          << " (" << cgRawWidth << "x" << cgRawHeight << ", isScroll=" << currentCg.isScroll << ", ver=" << ver << ")" << std::endl;
                return true;
            }
        }
        std::cerr << "[DeckLink Engine] Failed to decode CG Overlay: " << path << std::endl;
        return false;
    };

    // Map string type name to int code (mirrors WebGL getTransitionTypeCode)
    auto transTypeCode = [](const std::string& s) -> int {
        if (s == "fade_black")  return 1;
        if (s == "fade_white")  return 2;
        if (s == "dissolve")    return 3;
        if (s == "wipe_left")   return 4;
        if (s == "wipe_right")  return 5;
        if (s == "wipe_up")     return 6;
        if (s == "wipe_down")   return 7;
        return 0; // none
    };



    // DDA Frame Rate Accumulators for exact 1.0x playout across all media/SDI frame rates
    double mediaFrameAccumulator = 0.0;
    double reverseFrameAccumulator = 0.0;
    double dveForwardAccumulator = 0.0;
    double dveReverseAccumulator = 0.0;

    std::condition_variable playbackCv;
    std::mutex playbackCvMutex;

    if (!activeVideoPath.empty()) {
        std::lock_guard<std::mutex> lk(decoderMutex);
        activeDecoder = decoderCache.getOrOpen(activeVideoPath, width, height);
        if (activeDecoder) {
            hasDecoderVideo.store(true, std::memory_order_release);
            if (initialTime > 0.0) {
                activeDecoder->seek(initialTime);
            }
            std::vector<uint8_t> initRawBuf(frameSize, 0);
            if (activeDecoder->decodeNextFrame(initRawBuf.data())) {
                double fFps = activeDecoder->getFramerate();
                if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                int64_t initIdx = (int64_t)std::round(activeDecoder->current_pts_sec * fFps);
                ramCache.put(activeVideoPath, initIdx, activeDecoder->current_pts_sec, initRawBuf.data());

                {
                    std::lock_guard<std::mutex> hlk(heldRawMutex);
                    std::memcpy(heldRawFrame.data(), initRawBuf.data(), frameSize);
                    hasHeldRawFrame.store(true, std::memory_order_release);
                }
                // Pre-render actual first frame into slot 0 immediately so held pre-roll displays the real picture!
                RenderFrameParallel(initRawBuf.data(), frameDataPtrs[0], currentParams);
                slotPts[0] = activeDecoder->current_pts_sec;
                slotVideoPath[0] = activeVideoPath;

                // Also push a pre-rendered frame into readyQueue so hardware callback immediately has it
                int writeSlot = -1;
                {
                    std::lock_guard<std::mutex> lock(queueMutex);
                    writeSlot = acquireFreeSlot();
                }
                if (writeSlot >= 0) {
                    RenderFrameParallel(initRawBuf.data(), frameDataPtrs[writeSlot], currentParams);
                    slotPts[writeSlot] = activeDecoder->current_pts_sec;
                    slotVideoPath[writeSlot] = activeVideoPath;
                    std::lock_guard<std::mutex> qlk(queueMutex);
                    isWriting[writeSlot] = false;
                    isQueued[writeSlot] = true;
                    readyQueue.push(writeSlot);
                    queueCv.notify_all();
                }
                std::cerr << "[DeckLink Engine] Initial frame decoded and rendered to SDI output at t=" << initialTime << "s" << std::endl;
            }
        }
    }

    // ─── WebSocket Server (GUI Integration) ──────────────────────────
    ix::initNetSystem();
    std::unique_ptr<ix::WebSocketServer> wsServer = std::make_unique<ix::WebSocketServer>(8765, "0.0.0.0");

    auto UpdateSharedSurfaceFrame = [&](int slot, const uint8_t* frameBuf, double playbackTime) {
        if (slot >= 0 && slot < NUM_BUFFERS) {
            slotPts[slot] = playbackTime;
            slotVideoPath[slot] = activeVideoPath;
        }
#if defined(__APPLE__) && TARGET_OS_MAC
        if (frameBuf && width > 0 && height > 0) {
            PushFrameToSharedIOSurface(frameBuf, width, height, (int64_t)(playbackTime * 1000000.0));
        }
#endif
    };

    // Pre-push initial frame into shared IOSurface
    if (frameDataPtrs[0]) {
        UpdateSharedSurfaceFrame(0, frameDataPtrs[0], slotPts[0]);
    }

    std::atomic<bool> flushPipeRequested{false};
    std::atomic<bool> isStreamIngesting{false};

    // H2: WS callback thread and udpThread both enter handleCommandJson concurrently.
    // Serialize command processing so compound updates (activeDecoder/path, transitions,
    // LUT params, accumulators) never interleave from two command sources.
    std::mutex commandMutex;

    auto handleCommandJson = [&](const std::string& jsonStr) {
        if (jsonStr.empty()) return;
        std::lock_guard<std::mutex> cmdLock(commandMutex);

        auto extract_double = [&](const std::string& key, double default_val) -> double {
            size_t pos = jsonStr.find("\"" + key + "\"");
            if (pos == std::string::npos) return default_val;
            size_t colon = jsonStr.find(":", pos);
            if (colon == std::string::npos) return default_val;
            size_t val_start = jsonStr.find_first_not_of(" \t\r\n", colon + 1);
            if (val_start == std::string::npos) return default_val;
            try { return std::stod(jsonStr.substr(val_start)); } catch (...) { return default_val; }
        };

        auto extract_bool = [&](const std::string& key, bool default_val) -> bool {
            size_t pos = jsonStr.find("\"" + key + "\"");
            if (pos == std::string::npos) return default_val;
            size_t colon = jsonStr.find(":", pos);
            if (colon == std::string::npos) return default_val;
            size_t val_start = jsonStr.find_first_not_of(" \t\r\n", colon + 1);
            if (val_start == std::string::npos) return default_val;
            if (jsonStr.compare(val_start, 4, "true") == 0) return true;
            if (jsonStr.compare(val_start, 5, "false") == 0) return false;
            return default_val;
        };

        auto extract_string = [&](const std::string& key) -> std::string {
            size_t pos = jsonStr.find("\"" + key + "\"");
            if (pos == std::string::npos) return "";
            size_t colon = jsonStr.find(":", pos);
            if (colon == std::string::npos) return "";
            size_t nextComma = jsonStr.find_first_of(",}", colon);
            std::string rawVal = jsonStr.substr(colon + 1, (nextComma == std::string::npos ? jsonStr.length() : nextComma) - colon - 1);
            if (rawVal.find("null") != std::string::npos) return "";
            size_t q1 = jsonStr.find("\"", colon);
            if (q1 == std::string::npos || (nextComma != std::string::npos && q1 > nextComma)) return "";
            size_t q2 = jsonStr.find("\"", q1 + 1);
            if (q2 == std::string::npos) return "";
            return jsonStr.substr(q1 + 1, q2 - q1 - 1);
        };

        // 0. Stop / Blackout & Exit
        if (jsonStr.find("\"action\":\"stop\"") != std::string::npos ||
            jsonStr.find("\"action\": \"stop\"") != std::string::npos ||
            jsonStr.find("\"action\":\"quit\"") != std::string::npos ||
            jsonStr.find("\"action\": \"quit\"") != std::string::npos) {
            std::cerr << "[DeckLink Engine] Received STOP command — initiating immediate shutdown and SDI blackout" << std::endl;
            isPlaying.store(false, std::memory_order_release);
            playbackSpeed.store(0.0, std::memory_order_release);
            g_running = false;
            queueCv.notify_all();
            playbackCv.notify_all();
            return;
        }

        // 1. Pipeline Flush
        if (jsonStr.find("\"action\":\"flush_pipe\"") != std::string::npos ||
            jsonStr.find("\"action\": \"flush_pipe\"") != std::string::npos) {
            {
                std::lock_guard<std::mutex> lock(queueMutex);
                drainReadyQueue();
                queueCv.notify_all();
            }
            playbackCv.notify_all();
            flushPipeRequested.store(true, std::memory_order_release);
            return;
        }

        // 2. Blank / Gap on Timeline
        if (jsonStr.find("\"action\":\"blank\"") != std::string::npos ||
            jsonStr.find("\"action\": \"blank\"") != std::string::npos) {
            isPlaying.store(false, std::memory_order_release);
            playbackSpeed.store(0.0, std::memory_order_release);
            {
                std::lock_guard<std::mutex> tlk(transMutex);
                currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                hasTransOutFrame = false;
                hasIncomingHold  = false;
            }
            {
                std::lock_guard<std::mutex> dvelk(dveMutex);
                currentDve.active = false;
                currentDve.videoPath.clear();
            }

            // Parse G1 graphic overlay on blank gap
            if (jsonStr.find("\"g1_image_path\"") != std::string::npos || jsonStr.find("\"g1_active\"") != std::string::npos) {
                bool g1Active = extract_bool("g1_active", false);
                std::string g1Path = extract_string("g1_image_path");
                std::string g1Version = extract_string("g1_version");
                float g1Opacity = (float)extract_double("g1_opacity", 1.0);
                std::lock_guard<std::mutex> g1lk(g1Mutex);
                if (g1Active && !g1Path.empty() && g1Opacity > 0.001f) {
                    currentG1.active      = true;
                    currentG1.imagePath   = g1Path;
                    currentG1.version     = g1Version;
                    currentG1.baseOpacity = (float)extract_double("g1_base_opacity", 1.0);
                    currentG1.opacity     = g1Opacity;
                    currentG1.scaleX      = (float)extract_double("g1_scale_x", 1.0);
                    currentG1.scaleY      = (float)extract_double("g1_scale_y", 1.0);
                    currentG1.posX        = (float)extract_double("g1_pos_x", 0.0);
                    currentG1.posY        = (float)extract_double("g1_pos_y", 0.0);
                    currentG1.isBg        = (extract_string("g1_is_bg") == "true" || extract_bool("g1_is_bg", false));
                    currentG1.blendMode   = (int)extract_double("g1_blend_mode", 0.0);

                    bool needReload = (g1DecoderPath != g1Path || g1DecoderVersion != g1Version || !hasG1Frame);
                    if (needReload) {
                        LoadG1Image(g1Path, g1Version);
                    }
                } else {
                    currentG1.active  = false;
                    currentG1.opacity = 0.0f;
                }
            } else {
                std::lock_guard<std::mutex> g1lk(g1Mutex);
                currentG1.active = false;
                currentG1.opacity = 0.0f;
            }

            // Parse CG overlay on blank gap
            if (jsonStr.find("\"cg_image_path\"") != std::string::npos || jsonStr.find("\"cg_active\"") != std::string::npos) {
                bool cgActive = extract_bool("cg_active", false);
                std::string cgPath = extract_string("cg_image_path");
                std::string cgVersion = extract_string("cg_version");
                float cgOpacity = (float)extract_double("cg_opacity", 1.0);
                std::lock_guard<std::mutex> cglk(cgMutex);
                if (cgActive && !cgPath.empty() && cgOpacity > 0.001f) {
                    currentCg.active      = true;
                    currentCg.imagePath   = cgPath;
                    currentCg.version     = cgVersion;
                    currentCg.baseOpacity = (float)extract_double("cg_base_opacity", 1.0);
                    currentCg.opacity     = cgOpacity;
                    currentCg.scaleX      = (float)extract_double("cg_scale_x", 1.0);
                    currentCg.scaleY      = (float)extract_double("cg_scale_y", 1.0);
                    currentCg.posX        = (float)extract_double("cg_pos_x", 0.0);
                    currentCg.posY        = (float)extract_double("cg_pos_y", 0.0);
                    currentCg.inDurSec    = (float)extract_double("cg_in_dur_sec", 0.0);
                    currentCg.outDurSec   = (float)extract_double("cg_out_dur_sec", 0.0);
                    currentCg.clipDurSec  = (float)extract_double("cg_clip_dur_sec", 0.0);
                    currentCg.elapsedSec  = (float)extract_double("cg_elapsed_sec", 0.0);
                    currentCg.isScroll    = (extract_string("cg_is_scroll") == "true" || extract_bool("cg_is_scroll", false));

                    bool needReload = (cgDecoderPath != cgPath || cgDecoderVersion != cgVersion || !hasCgFrame || cgDecoderWasScroll != currentCg.isScroll);
                    if (needReload) {
                        LoadCgImage(cgPath, cgVersion);
                    }
                } else {
                    currentCg.active  = false;
                    currentCg.opacity = 0.0f;
                }
            } else {
                std::lock_guard<std::mutex> cglk(cgMutex);
                currentCg.active = false;
                currentCg.opacity = 0.0f;
            }

            {
                std::lock_guard<std::mutex> hlk(heldRawMutex);
                std::memset(heldRawFrame.data(), 0, frameSize);
                hasHeldRawFrame.store(true, std::memory_order_release);
            }
            {
                std::lock_guard<std::mutex> qlk(queueMutex);
                drainReadyQueue();
                for (int i = 0; i < NUM_BUFFERS; ++i) {
                    if (frameDataPtrs[i]) {
                        std::memset(frameDataPtrs[i], 0, frameSize);
                        for (size_t px = 0; px < frameSize; px += 4) {
                            frameDataPtrs[i][px + 3] = 255;
                        }
                        {
                            std::lock_guard<std::mutex> g1lk(g1Mutex);
                            if (currentG1.active && hasG1Frame && currentG1.opacity > 0.001f) {
                                CompositeG1_CPU(frameDataPtrs[i], g1RawBuf.data(), currentG1, g1RawWidth, g1RawHeight);
                            }
                        }
                        {
                            std::lock_guard<std::mutex> cglk(cgMutex);
                            if (currentCg.active && hasCgFrame && currentCg.opacity > 0.001f) {
                                CompositeCG_CPU(frameDataPtrs[i], cgRawBuf.data(), currentCg, cgRawWidth, cgRawHeight);
                            }
                        }
                    }
                }
#if defined(__APPLE__) && TARGET_OS_MAC
                if (frameDataPtrs[0]) {
                    PushFrameToSharedIOSurface(frameDataPtrs[0], width, height, 0);
                }
#endif
            }
            return;
        }

        // Preload Upcoming Clip in Background (Lookahead Handover)
        if (jsonStr.find("\"action\":\"preload\"") != std::string::npos ||
            jsonStr.find("\"action\": \"preload\"") != std::string::npos) {
            std::string preloadPath = extract_string("video_path");
            double preloadTime = extract_double("time", 0.0);
            if (!preloadPath.empty()) {
                // NEVER preload or seek the actively playing video decoder in a background thread!
                bool isActivePlaying = false;
                {
                    std::lock_guard<std::mutex> dlk(decoderMutex);
                    if (activeDecoder && activeVideoPath == preloadPath && isPlaying.load(std::memory_order_relaxed)) {
                        isActivePlaying = true;
                    }
                }
                if (!isActivePlaying) {
                    decoderCache.preload(preloadPath, width, height, preloadTime);
                }
            }
            return;
        }

        // 3. Transport Actions: Play, Pause, Seek, Scrub with ATOMIC File Open & Seek
        std::string newVPath = extract_string("video_path");
        double seekT = extract_double("time", -1.0);
        if (seekT < 0.0) {
            double fVal = extract_double("frame", -1.0);
            if (fVal >= 0.0) {
                double fFps = (activeDecoder ? activeDecoder->getFramerate() : 25.0);
                if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                seekT = fVal / fFps;
            }
        }
        bool isCut = extract_bool("seamless_cut", false);
        double spd = extract_double("speed", 1.0);

        if (jsonStr.find("\"loop\"") != std::string::npos) {
            bool loopVal = extract_bool("loop", isLooping.load(std::memory_order_relaxed));
            isLooping.store(loopVal, std::memory_order_release);
        }

        bool isPlayAction = (jsonStr.find("\"action\":\"play\"") != std::string::npos ||
                             jsonStr.find("\"action\": \"play\"") != std::string::npos ||
                             jsonStr.find("\"cmd\":\"play\"") != std::string::npos ||
                             jsonStr.find("\"cmd\": \"play\"") != std::string::npos);

        bool isPauseAction = (jsonStr.find("\"action\":\"pause\"") != std::string::npos ||
                              jsonStr.find("\"action\": \"pause\"") != std::string::npos ||
                              jsonStr.find("\"cmd\":\"pause\"") != std::string::npos ||
                              jsonStr.find("\"cmd\": \"pause\"") != std::string::npos);

        bool isSeekAction = (jsonStr.find("\"action\":\"seek\"") != std::string::npos ||
                             jsonStr.find("\"action\": \"seek\"") != std::string::npos ||
                             jsonStr.find("\"action\":\"scrub\"") != std::string::npos ||
                             jsonStr.find("\"action\": \"scrub\"") != std::string::npos ||
                             jsonStr.find("\"cmd\":\"seek\"") != std::string::npos ||
                             jsonStr.find("\"cmd\": \"seek\"") != std::string::npos ||
                             jsonStr.find("\"cmd\":\"scrub\"") != std::string::npos ||
                             jsonStr.find("\"cmd\": \"scrub\"") != std::string::npos);

        bool isReqFrame = (jsonStr.find("\"cmd\":\"request_frame\"") != std::string::npos ||
                           jsonStr.find("\"cmd\": \"request_frame\"") != std::string::npos);

        bool isSpeedAction = (jsonStr.find("\"action\":\"speed\"") != std::string::npos ||
                              jsonStr.find("\"action\": \"speed\"") != std::string::npos ||
                              jsonStr.find("\"cmd\":\"speed\"") != std::string::npos ||
                              jsonStr.find("\"cmd\": \"speed\"") != std::string::npos);

        if (isSpeedAction) {
            double prevS = playbackSpeed.load(std::memory_order_relaxed);
            playbackSpeed.store(spd, std::memory_order_release);
            // If dropping from Fast Shuttle (|prevS| >= 3.5) into normal reverse playback (spd < 0.0):
            if (std::fabs(prevS) >= 3.5 && spd < 0.0 && spd > -3.5 && activeDecoder) {
                uint64_t curGen = playoutGeneration.load(std::memory_order_relaxed);
                double curT = activeDecoder->current_pts_sec;
                launchReversePreCache(activeVideoPath, curT, width, height, activeDecoder->getFramerate(), curGen);
            }
            return;
        }

        double prevSpd = playbackSpeed.load(std::memory_order_relaxed);
        bool wasPlayingBefore = isPlaying.load(std::memory_order_relaxed);
        bool isSeamlessTransEntry = false;
        if (isPlayAction || isPauseAction || isSeekAction || isReqFrame) {
            if (isPlayAction) {
                playbackSpeed.store(spd, std::memory_order_release);
                isPlaying.store(true, std::memory_order_release);
            } else if (isPauseAction || isSeekAction) {
                playbackSpeed.store(0.0, std::memory_order_release);
                isPlaying.store(false, std::memory_order_release);
            }

            // Parse & update Color Grading / LUT if bundled in transport command (Atomic Handover across cuts)
            if (jsonStr.find("\"lut_path\"") != std::string::npos || jsonStr.find("\"view_mode\"") != std::string::npos || jsonStr.find("\"exposure\"") != std::string::npos) {
                ColorParams newParams;
                std::string newLutPath;
                {
                    std::lock_guard<std::mutex> lock(paramsMutex);
                    newParams = currentParams;
                    newLutPath = currentParams.lut_path;
                    ParseColorParamsJson(jsonStr, newParams, newLutPath);
                    currentParams = newParams;
                }
                if (jsonStr.find("\"lut_path\"") != std::string::npos) {
                    ApplyLutUpdate(newLutPath);
                }
            }

            // ─── Parse & Setup Transition (AB Roll or Single-Sided Edge Fade) ───
            // AB Roll: open transDecoder for outgoing clip so both decode live.
            // Single-Sided: attenuate incoming clip to/from black/white directly.
            if (jsonStr.find("\"trans_type\"") != std::string::npos) {
                std::string tTypeStr     = extract_string("trans_type");
                std::string tOutPath     = extract_string("trans_out_video_path");
                double      tDurSec      = extract_double("trans_dur_sec", 0.0);
                double      tElapsed     = extract_double("trans_elapsed_sec", 0.0);
                double      tOutTime     = extract_double("trans_out_time", -1.0);
                bool        tInHandle    = extract_bool("trans_in_has_handle", true);
                bool        tSingleSided = extract_bool("trans_single_sided", false);
                bool        tIsTail      = extract_bool("trans_is_tail", false);
                bool        tOutRev      = extract_bool("trans_out_reversed", false);
                double      tOutSpd      = std::abs(extract_double("trans_out_speed", 1.0));
                bool        tInRev       = extract_bool("trans_in_reversed", false);
                double      tInSpd       = std::abs(extract_double("trans_in_speed", 1.0));
                double      tTimelineSpd = extract_double("timeline_speed", (spd >= 0.0 ? 1.0 : -1.0));
                if (tOutSpd < 0.05) tOutSpd = 1.0;
                if (tInSpd < 0.05) tInSpd = 1.0;
                int         tCode        = transTypeCode(tTypeStr);

                std::lock_guard<std::mutex> tlk(transMutex);
                if (tCode > 0 && tDurSec > 0.001) {
                    float initProgress = (float)(tElapsed / tDurSec);
                    initProgress = std::max(0.0f, std::min(1.0f, initProgress));

                    if (tSingleSided) {
                        // Single-sided clip edge fade (Head Fade In or Tail Fade Out)
                        currentTransition = { tCode, initProgress, (float)tDurSec, true, true, true, tIsTail, false, 1.0, tInRev, tInSpd, tTimelineSpd };
                        hasTransOutFrame = false;
                        hasIncomingHold  = false;
                        std::cerr << "[Transition] START SINGLE-SIDED type=" << tCode
                                  << " isTail=" << (tIsTail ? "true" : "false")
                                  << " dur=" << tDurSec << "s prog=" << initProgress << std::endl;
                    } else {
                        // True AB Roll between two clips
                        isSeamlessTransEntry = isPlaying.load(std::memory_order_relaxed) &&
                                               !isSeekAction &&
                                               (!tOutPath.empty() && activeVideoPath == tOutPath);

                        double lastDecodedA_Pts = -1.0;
                        if (isSeamlessTransEntry) {
                            std::lock_guard<std::mutex> dlk(decoderMutex);
                            if (activeDecoder) {
                                lastDecodedA_Pts = activeDecoder->current_pts_sec;
                            }
                        }

                        if (isSeamlessTransEntry && lastDecodedA_Pts > 0.0 && lastDecodedA_Pts >= tOutTime) {
                            double transLeadSec = lastDecodedA_Pts - tOutTime;
                            float adjustedProgress = (float)(transLeadSec / tDurSec);
                            initProgress = std::max(0.0f, std::min(1.0f, adjustedProgress));
                            // Adjust incoming clip seek time to match the already-buffered lead frames
                            if (tInRev) {
                                seekT = std::max(0.0, seekT - transLeadSec * tInSpd);
                            } else {
                                seekT = std::max(0.0, seekT + transLeadSec * tInSpd);
                            }
                        }

                        bool liveDecOk = false;
                        if (!tOutPath.empty()) {
                            std::lock_guard<std::mutex> dlk(transDecoderMutex);
                            bool isSameSourceCut = (!newVPath.empty() && newVPath == tOutPath);
                            if (!transDecoder || transDecoder->opened_path != tOutPath || (isSameSourceCut && transDecoder == activeDecoder)) {
                                if (isSameSourceCut) {
                                    // CRITICAL FIX: Klip A & Klip B dari file yang sama (same-source cut).
                                    // Buka decoder independen agar decodeNextFrame() dan seek() tidak bertabrakan dengan activeDecoder!
                                    transDecoder = std::make_shared<VideoDecoder>();
                                    transDecoder->open(tOutPath, width, height);
                                } else {
                                    transDecoder = decoderCache.getOrOpen(tOutPath, width, height);
                                }
                                transDecoderPath = tOutPath;
                            }
                            if (transDecoder) {
                                double seekTarget = (isSeamlessTransEntry && lastDecodedA_Pts > 0.0 && lastDecodedA_Pts >= tOutTime)
                                    ? lastDecodedA_Pts
                                    : ((tOutTime >= 0.0) ? tOutTime : tElapsed);
                                if (seekTarget >= 0.0) transDecoder->seek(seekTarget);
                                if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                    liveDecOk = true;
                                }
                            }
                        }

                        if (!liveDecOk) {
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            if (hasHeldRawFrame.load(std::memory_order_relaxed)) {
                                std::memcpy(transOutFrameBuf.data(), heldRawFrame.data(), frameSize);
                                hasTransOutFrame = true;
                            } else {
                                std::memset(transOutFrameBuf.data(), 0, frameSize);
                                hasTransOutFrame = true;
                            }
                        } else {
                            std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                            hasTransOutFrame = true;
                        }

                        currentTransition = { tCode, initProgress, (float)tDurSec, true, tInHandle, false, false, tOutRev, tOutSpd, tInRev, tInSpd, tTimelineSpd };
                        std::cerr << "[Transition] START AB-ROLL type=" << tCode
                                  << " dur=" << tDurSec << "s prog=" << initProgress
                                  << " inHandle=" << (tInHandle ? "true" : "false")
                                  << " outRev=" << (tOutRev ? "true" : "false")
                                  << " inRev=" << (tInRev ? "true" : "false") << std::endl;
                    }
                } else if (tCode == 0 || tTypeStr == "none") {
                    currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                    hasTransOutFrame = false;
                    hasIncomingHold  = false;
                    {
                        std::lock_guard<std::mutex> dlk(transDecoderMutex);
                        transDecoder = nullptr;
                        transDecoderPath.clear();
                    }
                }
            } else if (isSeekAction || isPauseAction) {
                // Scrub / seek / pause without transition info: clear transition
                std::lock_guard<std::mutex> tlk(transMutex);
                currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                hasTransOutFrame = false;
                hasIncomingHold  = false;
                {
                    std::lock_guard<std::mutex> dlk(transDecoderMutex);
                    transDecoder = nullptr;
                    transDecoderPath.clear();
                }
            }

            // ─── Parse Multi-Track DVE Parameters (V2 Picture-in-Picture / Transform) ───
            if (jsonStr.find("\"v2_video_path\"") != std::string::npos) {
                std::string v2Path = extract_string("v2_video_path");
                std::lock_guard<std::mutex> dvelk(dveMutex);
                if (!v2Path.empty()) {
                    currentDve.active      = true;
                    currentDve.videoPath   = v2Path;
                    currentDve.seekTime    = extract_double("v2_time", -1.0);
                    currentDve.scaleX      = (float)extract_double("v2_scale_x", 1.0);
                    currentDve.scaleY      = (float)extract_double("v2_scale_y", 1.0);
                    currentDve.posX        = (float)extract_double("v2_pos_x", 0.0);
                    currentDve.posY        = (float)extract_double("v2_pos_y", 0.0);
                    currentDve.rotation    = (float)extract_double("v2_rot", 0.0);
                    currentDve.flipH       = extract_bool("v2_flip_h", false);
                    currentDve.flipV       = extract_bool("v2_flip_v", false);
                    currentDve.blendMode   = (int)extract_double("v2_blend_mode", 0.0);
                    currentDve.cropL       = (float)extract_double("v2_crop_l", 0.0);
                    currentDve.cropR       = (float)extract_double("v2_crop_r", 0.0);
                    currentDve.cropT       = (float)extract_double("v2_crop_t", 0.0);
                    currentDve.cropB       = (float)extract_double("v2_crop_b", 0.0);
                    currentDve.baseOpacity = (float)extract_double("v2_base_opacity", 1.0);
                    currentDve.opacity     = (float)extract_double("v2_opacity", 1.0);
                    currentDve.inDurSec    = (float)extract_double("v2_in_dur_sec", 0.0);
                    currentDve.outDurSec   = (float)extract_double("v2_out_dur_sec", 0.0);
                    currentDve.clipDurSec  = (float)extract_double("v2_clip_dur_sec", 0.0);
                    currentDve.elapsedSec  = (float)extract_double("v2_elapsed_sec", 0.0);
                    currentDve.motionIn    = (int)extract_double("v2_motion_in", 0.0);
                    currentDve.motionOut   = (int)extract_double("v2_motion_out", 0.0);
                    currentDve.basePosX    = (float)extract_double("v2_base_pos_x", currentDve.posX);
                    currentDve.basePosY    = (float)extract_double("v2_base_pos_y", currentDve.posY);
                    currentDve.baseScaleX  = (float)extract_double("v2_base_scale_x", currentDve.scaleX);
                    currentDve.baseScaleY  = (float)extract_double("v2_base_scale_y", currentDve.scaleY);
                } else {
                    currentDve.active    = false;
                    currentDve.videoPath.clear();
                    dveDecoder = nullptr;
                    dveDecoderPath.clear();
                }
            } else if (isSeekAction || isPauseAction) {
                std::lock_guard<std::mutex> dvelk(dveMutex);
                currentDve.active    = false;
                currentDve.videoPath.clear();
                dveDecoder = nullptr;
                dveDecoderPath.clear();
            }

            // ─── Parse Character Generator (G2 CG Overlay / Lower Thirds / Titles) ───
            if (jsonStr.find("\"cg_image_path\"") != std::string::npos || jsonStr.find("\"cg_active\"") != std::string::npos) {
                bool cgActive = extract_bool("cg_active", false);
                std::string cgPath = extract_string("cg_image_path");
                std::string cgVersion = extract_string("cg_version");
                float cgOpacity = (float)extract_double("cg_opacity", 1.0);
                std::lock_guard<std::mutex> cglk(cgMutex);
                if (cgActive && !cgPath.empty() && cgOpacity > 0.001f) {
                    currentCg.active      = true;
                    currentCg.imagePath   = cgPath;
                    currentCg.version     = cgVersion;
                    currentCg.baseOpacity = (float)extract_double("cg_base_opacity", 1.0);
                    currentCg.opacity     = cgOpacity;
                    currentCg.scaleX      = (float)extract_double("cg_scale_x", 1.0);
                    currentCg.scaleY      = (float)extract_double("cg_scale_y", 1.0);
                    currentCg.posX        = (float)extract_double("cg_pos_x", 0.0);
                    currentCg.posY        = (float)extract_double("cg_pos_y", 0.0);
                    currentCg.inDurSec    = (float)extract_double("cg_in_dur_sec", 0.0);
                    currentCg.outDurSec   = (float)extract_double("cg_out_dur_sec", 0.0);
                    currentCg.clipDurSec  = (float)extract_double("cg_clip_dur_sec", 0.0);
                    currentCg.elapsedSec  = (float)extract_double("cg_elapsed_sec", 0.0);
                    currentCg.isScroll    = (extract_string("cg_is_scroll") == "true" || extract_bool("cg_is_scroll", false));

                    bool needReload = (cgDecoderPath != cgPath || cgDecoderVersion != cgVersion || !hasCgFrame || cgDecoderWasScroll != currentCg.isScroll);
                    if (needReload) {
                        LoadCgImage(cgPath, cgVersion);
                    }
                } else {
                    currentCg.active  = false;
                    currentCg.opacity = 0.0f;
                }
            }

            // ─── Parse G1 Graphics Overlay (Logo / Watermark / Image / Solid / Gradient) ───
            if (jsonStr.find("\"g1_image_path\"") != std::string::npos || jsonStr.find("\"g1_active\"") != std::string::npos) {
                bool g1Active = extract_bool("g1_active", false);
                std::string g1Path = extract_string("g1_image_path");
                std::string g1Version = extract_string("g1_version");
                float g1Opacity = (float)extract_double("g1_opacity", 1.0);
                std::lock_guard<std::mutex> g1lk(g1Mutex);
                if (g1Active && !g1Path.empty() && g1Opacity > 0.001f) {
                    currentG1.active      = true;
                    currentG1.imagePath   = g1Path;
                    currentG1.version     = g1Version;
                    currentG1.opacity     = g1Opacity;
                    currentG1.scaleX      = (float)extract_double("g1_scale_x", 1.0);
                    currentG1.scaleY      = (float)extract_double("g1_scale_y", 1.0);
                    currentG1.posX        = (float)extract_double("g1_pos_x", 0.0);
                    currentG1.posY        = (float)extract_double("g1_pos_y", 0.0);
                    currentG1.isBg        = (extract_string("g1_is_bg") == "true" || extract_bool("g1_is_bg", false));
                    currentG1.blendMode   = (int)extract_double("g1_blend_mode", 0.0);
                    currentG1.inDurSec    = (float)extract_double("g1_in_dur_sec", 0.0);
                    currentG1.outDurSec   = (float)extract_double("g1_out_dur_sec", 0.0);
                    currentG1.clipDurSec  = (float)extract_double("g1_clip_dur_sec", 0.0);
                    currentG1.elapsedSec  = (float)extract_double("g1_elapsed_sec", 0.0);
                    currentG1.motionIn    = (int)extract_double("g1_motion_in", 0.0);
                    currentG1.motionOut   = (int)extract_double("g1_motion_out", 0.0);
                    currentG1.basePosX    = (float)extract_double("g1_base_pos_x", currentG1.posX);
                    currentG1.basePosY    = (float)extract_double("g1_base_pos_y", currentG1.posY);
                    currentG1.baseScaleX  = (float)extract_double("g1_base_scale_x", currentG1.scaleX);
                    currentG1.baseScaleY  = (float)extract_double("g1_base_scale_y", currentG1.scaleY);
                    currentG1.baseOpacity = (float)extract_double("g1_base_opacity", 1.0);

                    bool needReload = (g1DecoderPath != g1Path || g1DecoderVersion != g1Version || !hasG1Frame);
                    if (needReload) {
                        LoadG1Image(g1Path, g1Version);
                    }
                } else {
                    currentG1.active  = false;
                    currentG1.opacity = 0.0f;
                }
            }

            // ATOMIC CRITICAL SECTION: Fetch/Open from DecoderCache + Seek + Prime SDI frame under decoderMutex
            {
                std::lock_guard<std::mutex> lk(decoderMutex);
                bool pathChanged = false;

                // Resolve seekT from frame number when time not directly provided
                if (seekT < 0.0 && isSeekAction) {
                    double fNum = extract_double("frame", -1.0);
                    if (fNum >= 0.0) {
                        double fFps = 25.0;
                        if (activeDecoder) fFps = activeDecoder->getFramerate();
                        if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                        seekT = fNum / fFps;
                    } else {
                        seekT = 0.0;
                    }
                }
                if (isReqFrame && seekT < 0.0) {
                    seekT = 0.0;
                }

                if (!newVPath.empty()) {
                    if (!activeDecoder || activeDecoder->opened_path != newVPath) {
                        pathChanged = true;
                        auto dec = decoderCache.getOrOpen(newVPath, width, height);
                        if (dec) {
                            activeDecoder = dec;
                            hasDecoderVideo.store(true, std::memory_order_release);
                            activeVideoPath = newVPath;
                        } else {
                            hasDecoderVideo.store(isPlayAction, std::memory_order_release);
                            activeDecoder = nullptr;
                            activeVideoPath.clear();
                        }
                    }
                } else if (isPlayAction && !activeDecoder) {
                    // Solid black generator / gap playout mode (e.g. CG scrolling on black)
                    hasDecoderVideo.store(true, std::memory_order_release);
                    activeDecoder = nullptr;
                    activeVideoPath.clear();
                    playoutGeneration.fetch_add(1, std::memory_order_acq_rel);
                    mediaFrameAccumulator = 0.0;
                    reverseFrameAccumulator = 0.0;
                    dveForwardAccumulator = 0.0;
                    dveReverseAccumulator = 0.0;

                    // Drain unplayed frames from previous clip to prevent any flash/pop
                    {
                        std::lock_guard<std::mutex> qlk(queueMutex);
                        drainReadyQueue();
                    }

                    // Reset transition state completely
                    {
                        std::lock_guard<std::mutex> tlk(transMutex);
                        currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                        hasTransOutFrame = false;
                        hasIncomingHold  = false;
                    }

                    // Reset held raw frame to pure black
                    {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memset(heldRawFrame.data(), 0, frameSize);
                        for (size_t px = 0; px < frameSize; px += 4) {
                            heldRawFrame[px + 3] = 255;
                        }
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }
                    std::memset(transOutFrameBuf.data(), 0, frameSize);
                    for (size_t px = 0; px < frameSize; px += 4) {
                        transOutFrameBuf[px + 3] = 255;
                    }

                    // Reset DVE if not actively specified
                    if (jsonStr.find("\"v2_video_path\"") == std::string::npos) {
                        std::lock_guard<std::mutex> dvelk(dveMutex);
                        currentDve.active = false;
                        currentDve.videoPath.clear();
                    }
                } else if (isSeekAction && !activeDecoder) {
                    // Safe guard for null/empty incoming clip when no decoder is currently active
                    hasDecoderVideo.store(false, std::memory_order_release);
                    activeDecoder = nullptr;
                    activeVideoPath.clear();
                    {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memset(heldRawFrame.data(), 0, frameSize);
                        for (size_t px = 0; px < frameSize; px += 4) {
                            heldRawFrame[px + 3] = 255;
                        }
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }
                }

                if (seekT >= 0.0 && hasDecoderVideo.load(std::memory_order_acquire) && activeDecoder) {
                    double fFps = activeDecoder->getFramerate();
                    if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                    bool isForwardPlay = isPlayAction && (spd > 0.0);
                    double leadFrames = isForwardPlay ? syncOffsetFrames.load(std::memory_order_acquire) : 0.0;
                    double offsetSec = leadFrames * (1.0 / fFps);
                    double targetT = std::max(0.0, seekT + offsetSec);

                    bool isCurrentlyPlaying = isPlaying.load(std::memory_order_relaxed);
                    bool isSpeedDirectionReversed = (spd < 0.0 && prevSpd >= 0.0) || (spd >= 0.0 && prevSpd < 0.0);
                    bool ptsDiscontinuity = isCut ? (std::fabs(activeDecoder->current_pts_sec - targetT) > 0.08)
                                                  : (std::fabs(activeDecoder->current_pts_sec - targetT) > 1.5);
                    bool willSeek = (pathChanged || isSeekAction || isPauseAction || isReqFrame ||
                                     (!wasPlayingBefore && seekT >= 0.0) ||
                                     isSpeedDirectionReversed ||
                                     ptsDiscontinuity);

                    if (willSeek) {
                        playoutGeneration.fetch_add(1, std::memory_order_acq_rel);
                        mediaFrameAccumulator = 0.0;
                        reverseFrameAccumulator = 0.0;
                        dveForwardAccumulator = 0.0;
                        dveReverseAccumulator = 0.0;

                        // Drain unplayed frames of previous clip on scrub/seek (non-cut)
                        if (!isCut && !isSeamlessTransEntry) {
                            std::lock_guard<std::mutex> qlk(queueMutex);
                            drainReadyQueue();
                        }

                        bool gotSeekFrame = false;
                        bool isFastShuttle = (std::fabs(spd) >= 3.5);
                        if (isFastShuttle) {
                            // Instantaneous I-Frame Shuttle startup: decode single target keyframe, zero preroll overhead!
                            activeDecoder->seekKeyframeOnly(targetT);
                            if (activeDecoder->decodeNextFrame(cmdRawBuf.data())) {
                                gotSeekFrame = true;
                            }
                            activeDecoder->current_pts_sec = targetT;
                        } else if (spd < 0.0) {
                            // Single-pass reverse prime: seek directly to keyframe once, decode forward to targetT,
                            // caching every intermediate frame into ramCache. cmdRawBuf holds the final frame at targetT.
                            activeDecoder->seekKeyframeOnly(targetT);
                            uint64_t curGen = playoutGeneration.load(std::memory_order_relaxed);
                            double firstGopKeyframePts = -1.0;
                            int framesCached = 0;
                            while (!shouldSeek.load(std::memory_order_relaxed) && curGen == playoutGeneration.load(std::memory_order_relaxed)) {
                                if (!activeDecoder->decodeNextFrame(cmdRawBuf.data())) break;
                                gotSeekFrame = true;
                                if (firstGopKeyframePts < 0.0) {
                                    firstGopKeyframePts = activeDecoder->current_pts_sec;
                                }
                                int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * fFps);
                                ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, cmdRawBuf.data());
                                framesCached++;
                                if (activeDecoder->current_pts_sec >= targetT) break;
                            }

                            // If this GOP has fewer than 25 frames backward from targetT (e.g. targetT is close to GOP keyframe),
                            // decode preceding GOP right here so ramCache has 25-50 contiguous frames before playout begins!
                            if (framesCached < 25 && firstGopKeyframePts > 0.05 && curGen == playoutGeneration.load(std::memory_order_relaxed)) {
                                double prevSegEnd = firstGopKeyframePts - (1.0 / fFps);
                                activeDecoder->seekKeyframeOnly(prevSegEnd);
                                double prevGopKeyframePts = -1.0;
                                std::vector<uint8_t> tempPreBuf(width * height * 4, 0);
                                while (!shouldSeek.load(std::memory_order_relaxed) && curGen == playoutGeneration.load(std::memory_order_relaxed)) {
                                    if (!activeDecoder->decodeNextFrame(tempPreBuf.data())) break;
                                    if (prevGopKeyframePts < 0.0) {
                                        prevGopKeyframePts = activeDecoder->current_pts_sec;
                                    }
                                    int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * fFps);
                                    ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, tempPreBuf.data());
                                    if (activeDecoder->current_pts_sec >= prevSegEnd) break;
                                }
                                if (prevGopKeyframePts >= 0.0) {
                                    firstGopKeyframePts = prevGopKeyframePts;
                                }
                            }

                            double cachedPts = targetT;
                            int64_t tIdx = (int64_t)std::round(targetT * fFps);
                            if (ramCache.getClosest(activeVideoPath, tIdx, 0, cmdRawBuf.data(), &cachedPts)) {
                                activeDecoder->current_pts_sec = cachedPts;
                            } else {
                                activeDecoder->current_pts_sec = targetT;
                            }
                            // 2. Async: background thread fills all earlier GOPs so full-clip
                            //    reverse play is smooth from frame 1, without blocking render.
                            //    Pre-cache begins from the frame immediately before this GOP's keyframe!
                            if (firstGopKeyframePts > 0.05) {
                                double nextSegEnd = firstGopKeyframePts - (1.0 / fFps);
                                launchReversePreCache(activeVideoPath, nextSegEnd, width, height, fFps, curGen);
                            }
                        } else {
                            // Direct synchronous seek directly to target in-point PTS under decoderMutex
                            activeDecoder->seek(targetT, &shouldSeek);

                            // Decode the seek/cut in-point frame immediately to prime decoder and SDI
                            if (activeDecoder->decodeNextFrame(cmdRawBuf.data())) {
                                gotSeekFrame = true;
                                int64_t targetFrameIdx = (int64_t)std::round(activeDecoder->current_pts_sec * fFps);
                                ramCache.put(activeVideoPath, targetFrameIdx, activeDecoder->current_pts_sec, cmdRawBuf.data());
                            }
                        }

                        if (gotSeekFrame) {

                            // Always preserve decoded frame 0 into heldRawFrame!
                            // Single-sided edge fades attenuate to black in RenderFrameParallel / post-grading,
                            // so heldRawFrame must contain valid frame pixels for pulldown repeats!
                            {
                                std::lock_guard<std::mutex> hlk(heldRawMutex);
                                std::memcpy(heldRawFrame.data(), cmdRawBuf.data(), frameSize);
                                hasHeldRawFrame.store(true, std::memory_order_release);
                            }

                            bool isTransActive = false;
                            {
                                std::lock_guard<std::mutex> tlk(transMutex);
                                isTransActive = currentTransition.active;
                            }

                            // ─── DVE Multi-Track Composite for Seek / Still Frame ───
                            const uint8_t* renderSeekSrc = cmdRawBuf.data();
                            {
                                std::lock_guard<std::mutex> dvelk(dveMutex);
                                if (currentDve.active && !currentDve.videoPath.empty()) {
                                    if (!dveDecoder || dveDecoder->opened_path != currentDve.videoPath || (activeDecoder && dveDecoder == activeDecoder)) {
                                        if (activeDecoder && activeDecoder->opened_path == currentDve.videoPath) {
                                            dveDecoder = std::make_shared<VideoDecoder>();
                                            dveDecoder->open(currentDve.videoPath, width, height);
                                        } else {
                                            dveDecoder = decoderCache.getOrOpen(currentDve.videoPath, width, height);
                                        }
                                        dveDecoderPath = currentDve.videoPath;
                                    }
                                    if (dveDecoder) {
                                        double dSeek = (currentDve.seekTime >= 0.0) ? currentDve.seekTime : targetT;
                                        dveDecoder->seek(dSeek);
                                        if (dveDecoder->decodeNextFrame(dveRawBuf.data())) {
                                            CompositeDVE_CPU(cmdRawBuf.data(), dveRawBuf.data(), dveBlendBuf.data(), currentDve);
                                            renderSeekSrc = dveBlendBuf.data();
                                        }
                                    }
                                }
                            }

                            if (isTransActive && !currentTransition.isSingleSided) {
                                std::memcpy(incomingHoldBuf.data(), renderSeekSrc, frameSize);
                                hasIncomingHold = true;
                                if (hasTransOutFrame) {
                                    CompositeTransitionCPU(
                                        renderSeekSrc,
                                        transOutFrameBuf.data(),
                                        blendBuf.data(),
                                        currentTransition.progress,
                                        currentTransition.type,
                                        false,
                                        false
                                    );
                                    renderSeekSrc = blendBuf.data();
                                }
                            }

                            // Push directly into readyQueue so Blackmagic SDI receives the cut/seek frame immediately
                            // For seamless AB roll transitions during continuous playback, playout thread seamlessly composites
                            // outgoing + incoming frames without queue disruption or artificial frame injection!
                            bool shouldRenderSeekFrame = !isSeamlessTransEntry && (isSeekAction || !isPlaying.load(std::memory_order_relaxed) || !isCut);
                            if (shouldRenderSeekFrame) {
                                int writeSlot = -1;
                                {
                                    std::lock_guard<std::mutex> qlk(queueMutex);
                                    writeSlot = acquireFreeSlot();
                                    if (writeSlot < 0) {
                                        int held = displayedIndex.load(std::memory_order_relaxed);
                                        if (held >= 0 && held < NUM_BUFFERS) writeSlot = held;
                                    }
                                }
                                if (writeSlot >= 0) {
                                    ColorParams activeParams;
                                    {
                                        std::lock_guard<std::mutex> plk(paramsMutex);
                                        activeParams = currentParams;
                                    }
                                    RenderFrameParallel(renderSeekSrc, frameDataPtrs[writeSlot], activeParams);

                                    // Single-sided edge fade attenuation (post-grading for pure total black / white)
                                    if (isTransActive && currentTransition.isSingleSided) {
                                        float p = std::max(0.0f, std::min(1.0f, currentTransition.progress));
                                        float t = currentTransition.isTailFade ? (1.0f - p) : p;
                                        uint8_t* dst = frameDataPtrs[writeSlot];
                                        const int totalPixels = width * height;

                                        if (currentTransition.type == 2) {
                                            // Dip / Fade to White
                                            float whiteAmt = 255.0f * (1.0f - t);
                                            for (int i = 0; i < totalPixels; ++i) {
                                                const int o = i * 4;
                                                dst[o+0] = (uint8_t)(dst[o+0] * t + whiteAmt + 0.5f);
                                                dst[o+1] = (uint8_t)(dst[o+1] * t + whiteAmt + 0.5f);
                                                dst[o+2] = (uint8_t)(dst[o+2] * t + whiteAmt + 0.5f);
                                                dst[o+3] = 255;
                                            }
                                        } else {
                                            // Dip / Fade to Black
                                            if (currentTransition.isTailFade && p >= 1.0f) {
                                                std::memset(dst, 0, frameSize);
                                                for (int i = 0; i < totalPixels; ++i) {
                                                    dst[i * 4 + 3] = 255;
                                                }
                                            } else {
                                                for (int i = 0; i < totalPixels; ++i) {
                                                    const int o = i * 4;
                                                    dst[o+0] = (uint8_t)(dst[o+0] * t + 0.5f);
                                                    dst[o+1] = (uint8_t)(dst[o+1] * t + 0.5f);
                                                    dst[o+2] = (uint8_t)(dst[o+2] * t + 0.5f);
                                                    dst[o+3] = 255;
                                                }
                                            }
                                        }
                                    }

                                    {
                                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                                        std::memcpy(heldRawFrame.data(), renderSeekSrc, frameSize);
                                        hasHeldRawFrame.store(true, std::memory_order_release);
                                    }

                                    // ─── G1 Graphics Overlay Composite for Seek / Still Frame ───
                                    {
                                        std::lock_guard<std::mutex> g1lk(g1Mutex);
                                        if (currentG1.active && hasG1Frame && currentG1.opacity > 0.001f) {
                                            CompositeG1_CPU(frameDataPtrs[writeSlot], g1RawBuf.data(), currentG1, g1RawWidth, g1RawHeight);
                                        }
                                    }

                                    // ─── Character Generator (G2 Overlay) Composite for Seek / Still Frame ───
                                    {
                                        std::lock_guard<std::mutex> cglk(cgMutex);
                                        if (currentCg.active && hasCgFrame && currentCg.opacity > 0.001f) {
                                            CompositeCG_CPU(frameDataPtrs[writeSlot], cgRawBuf.data(), currentCg, cgRawWidth, cgRawHeight);
                                        }
                                    }

                                    slotPts[writeSlot] = activeDecoder->current_pts_sec;
                                    UpdateSharedSurfaceFrame(writeSlot, frameDataPtrs[writeSlot], activeDecoder->current_pts_sec);

                                    {
                                        std::lock_guard<std::mutex> qlk(queueMutex);
                                        isWriting[writeSlot] = false;
                                        isQueued[writeSlot] = true;
                                        readyQueue.push(writeSlot);
                                        queueCv.notify_all();
                                    }
                                }
                            } else {
                                std::lock_guard<std::mutex> hlk(heldRawMutex);
                                std::memcpy(heldRawFrame.data(), renderSeekSrc, frameSize);
                                hasHeldRawFrame.store(true, std::memory_order_release);
                            }
                        }

                        if (isSeekAction && wsServer) {
                            std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(activeDecoder->current_pts_sec) + "}";
                            for (auto client : wsServer->getClients()) {
                                if (client->getReadyState() == ix::ReadyState::Open) {
                                    client->sendUtf8Text(ackMsg);
                                }
                            }
                        }
                    }
                    currentAppliedOffsetFrames.store(syncOffsetFrames.load(std::memory_order_acquire), std::memory_order_release);
                }
            }

            if (isPauseAction || isReqFrame) {
                int held = displayedIndex.load(std::memory_order_relaxed);
                if (held < 0 || held >= NUM_BUFFERS) held = 0;
                if (frameDataPtrs[held]) {
                    UpdateSharedSurfaceFrame(held, frameDataPtrs[held], slotPts[held]);
                }
            }

            playbackCv.notify_all();
            queueCv.notify_all();
            return;
        }
        // 9. Sync & Calibration Actions
        else if (jsonStr.find("\"action\":\"sync\"") != std::string::npos ||
                 jsonStr.find("\"action\": \"sync\"") != std::string::npos) {
            double syncT = extract_double("time", -1.0);
            std::string syncPath = extract_string("video_path");
            if (syncT >= 0.0) {
                masterSyncTime.store(syncT, std::memory_order_release);
                hasMasterSync.store(true, std::memory_order_release);
                if (!syncPath.empty() && isPlaying.load(std::memory_order_relaxed)) {
                    bool transActive = false;
                    {
                        std::lock_guard<std::mutex> tlk(transMutex);
                        transActive = currentTransition.active;
                    }
                    if (!transActive) {
                        std::lock_guard<std::mutex> lk(decoderMutex);
                        if (activeDecoder && activeDecoder->opened_path == syncPath) {
                            double fFps = activeDecoder->getFramerate();
                            if (fFps <= 1.0) fFps = 25.0;
                            double curSpdVal = playbackSpeed.load(std::memory_order_relaxed);
                            bool isRevPlayout = (curSpdVal < 0.0);
                            double leadFrames = (isPlaying.load(std::memory_order_relaxed) && !isRevPlayout)
                                ? syncOffsetFrames.load(std::memory_order_acquire)
                                : 0.0;
                            double leadOffsetSec = leadFrames * (1.0 / fFps);
                            double effectiveSyncT = syncT + leadOffsetSec;
                            double driftSec = activeDecoder->current_pts_sec - effectiveSyncT;
                            double driftFrames = driftSec * fFps;
                            if (isRevPlayout) {
                                // Reverse drift correction: gently steer reverseFrameAccumulator without hard seek
                                if (std::fabs(driftFrames) > 2.0) {
                                    double nudge = std::max(-0.8, std::min(0.8, driftFrames * 0.15));
                                    reverseFrameAccumulator += nudge;
                                }
                            } else {
                                if (std::fabs(driftFrames) > 2.0) {
                                    if (std::fabs(driftFrames) > 40.0) {
                                        // Catastrophic macro drift (> 1.6s): soft-seek to resync immediately
                                        activeDecoder->seek(effectiveSyncT, &shouldSeek);
                                        mediaFrameAccumulator = 0.0;
                                    } else {
                                        // Smooth drift: proportional accumulator nudge to gently pull into exact sync without decoder interruption
                                        double nudge = std::max(-0.8, std::min(0.8, driftFrames * 0.15));
                                        mediaFrameAccumulator -= nudge;
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // ─── Update Transition Progress from JS Heartbeat ─────────────────
            // JS sends trans_type + trans_elapsed_sec every 250ms during an active transition.
            // We update progress so the compositor stays frame-accurate even if UDP is bursty.
            if (jsonStr.find("\"trans_type\"") != std::string::npos) {
                std::string tTypeStr     = extract_string("trans_type");
                int         tCode        = transTypeCode(tTypeStr);
                bool        tSingleSided = extract_bool("trans_single_sided", false);
                bool        tIsTail      = extract_bool("trans_is_tail", false);
                double      tDurSec      = extract_double("trans_dur_sec", 0.0);
                double      tElapsed     = extract_double("trans_elapsed_sec", -1.0);
                bool        tOutRev      = extract_bool("trans_out_reversed", false);
                double      tOutSpd      = std::abs(extract_double("trans_out_speed", 1.0));
                bool        tInRev       = extract_bool("trans_in_reversed", false);
                double      tInSpd       = std::abs(extract_double("trans_in_speed", 1.0));
                double      tTimelineSpd = extract_double("timeline_speed", (playbackSpeed.load(std::memory_order_relaxed) >= 0.0 ? 1.0 : -1.0));
                if (tOutSpd < 0.05) tOutSpd = 1.0;
                if (tInSpd < 0.05) tInSpd = 1.0;

                std::lock_guard<std::mutex> tlk(transMutex);
                if (tCode > 0 && tDurSec > 0.001) {
                    if (!currentTransition.active) {
                        // Mid-playback activation (e.g. playhead entering Tail Fade Out)
                        float initProgress = (tElapsed >= 0.0) ? (float)(tElapsed / tDurSec) : 0.0f;
                        initProgress = std::max(0.0f, std::min(1.0f, initProgress));
                        currentTransition = { tCode, initProgress, (float)tDurSec, true, true, tSingleSided, tIsTail, tOutRev, tOutSpd, tInRev, tInSpd, tTimelineSpd };
                        hasTransOutFrame = false;
                        hasIncomingHold  = false;
                    } else {
                        currentTransition.outReversed   = tOutRev;
                        currentTransition.outSpeed      = tOutSpd;
                        currentTransition.inReversed    = tInRev;
                        currentTransition.inSpeed       = tInSpd;
                        currentTransition.timelineSpeed = tTimelineSpd;
                        if (tElapsed >= 0.0 && currentTransition.durSec > 0.001f) {
                            float newProg = (float)(tElapsed / (double)currentTransition.durSec);
                            // Prevent 250ms progress micro-jitter: only adjust if drift is substantial (> 0.08)
                            if (std::fabs(currentTransition.progress - newProg) > 0.08f) {
                                currentTransition.progress = std::max(0.0f, std::min(1.0f, newProg));
                            }
                        }
                    }
                } else if (tCode == 0 || tTypeStr == "none") {
                    // trans_type=none: transition completed or cancelled
                    // If currently holding a completed tail fade (progress >= 1.0f), do NOT revert to raw un-faded video!
                    if (!currentTransition.active || !currentTransition.isTailFade || currentTransition.progress < 1.0f) {
                        currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                        hasTransOutFrame = false;
                        hasIncomingHold  = false;
                        {
                            std::lock_guard<std::mutex> dlk(transDecoderMutex);
                            transDecoder = nullptr;
                            transDecoderPath.clear();
                        }
                    }
                }
            }

            // ─── Update DVE State & Sync from JS Heartbeat ─────────────────
            if (jsonStr.find("\"v2_video_path\"") != std::string::npos) {
                std::string v2Path = extract_string("v2_video_path");
                std::lock_guard<std::mutex> dvelk(dveMutex);
                if (!v2Path.empty()) {
                    currentDve.active      = true;
                    currentDve.videoPath   = v2Path;
                    currentDve.seekTime    = extract_double("v2_time", -1.0);
                    currentDve.scaleX      = (float)extract_double("v2_scale_x", 1.0);
                    currentDve.scaleY      = (float)extract_double("v2_scale_y", 1.0);
                    currentDve.posX        = (float)extract_double("v2_pos_x", 0.0);
                    currentDve.posY        = (float)extract_double("v2_pos_y", 0.0);
                    currentDve.rotation    = (float)extract_double("v2_rot", (double)currentDve.rotation);
                    currentDve.flipH       = extract_bool("v2_flip_h", currentDve.flipH);
                    currentDve.flipV       = extract_bool("v2_flip_v", currentDve.flipV);
                    currentDve.blendMode   = (int)extract_double("v2_blend_mode", (double)currentDve.blendMode);
                    currentDve.cropL       = (float)extract_double("v2_crop_l", 0.0);
                    currentDve.cropR       = (float)extract_double("v2_crop_r", 0.0);
                    currentDve.cropT       = (float)extract_double("v2_crop_t", 0.0);
                    currentDve.cropB       = (float)extract_double("v2_crop_b", 0.0);
                    currentDve.baseOpacity = (float)extract_double("v2_base_opacity", currentDve.baseOpacity);
                    currentDve.opacity     = (float)extract_double("v2_opacity", currentDve.opacity);
                    currentDve.inDurSec    = (float)extract_double("v2_in_dur_sec", currentDve.inDurSec);
                    currentDve.outDurSec   = (float)extract_double("v2_out_dur_sec", currentDve.outDurSec);
                    currentDve.clipDurSec  = (float)extract_double("v2_clip_dur_sec", currentDve.clipDurSec);
                    currentDve.elapsedSec  = (float)extract_double("v2_elapsed_sec", currentDve.elapsedSec);
                    currentDve.motionIn    = (int)extract_double("v2_motion_in", (double)currentDve.motionIn);
                    currentDve.motionOut   = (int)extract_double("v2_motion_out", (double)currentDve.motionOut);
                    currentDve.basePosX    = (float)extract_double("v2_base_pos_x", (double)currentDve.basePosX);
                    currentDve.basePosY    = (float)extract_double("v2_base_pos_y", (double)currentDve.basePosY);
                    currentDve.baseScaleX  = (float)extract_double("v2_base_scale_x", (double)currentDve.baseScaleX);
                    currentDve.baseScaleY  = (float)extract_double("v2_base_scale_y", (double)currentDve.baseScaleY);

                    // Soft resync DVE secondary decoder only on catastrophic macro drift (> 1.5s)
                    if (dveDecoder && dveDecoder->opened_path == v2Path && currentDve.seekTime >= 0.0) {
                        if (std::fabs(dveDecoder->current_pts_sec - currentDve.seekTime) > 1.5) {
                            dveDecoder->seek(currentDve.seekTime);
                            dveForwardAccumulator = 0.0;
                            dveReverseAccumulator = 0.0;
                        }
                    }
                } else {
                    currentDve.active    = false;
                    currentDve.videoPath.clear();
                    dveDecoder = nullptr;
                    dveDecoderPath.clear();
                }
            }

            // ─── Update CG State & Sync from JS Heartbeat ─────────────────
            if (jsonStr.find("\"cg_image_path\"") != std::string::npos || jsonStr.find("\"cg_active\"") != std::string::npos) {
                bool cgActive = extract_bool("cg_active", false);
                std::string cgPath = extract_string("cg_image_path");
                std::string cgVersion = extract_string("cg_version");
                float cgOpacity = (float)extract_double("cg_opacity", 1.0);
                std::lock_guard<std::mutex> cglk(cgMutex);
                if (cgActive && !cgPath.empty() && cgOpacity > 0.001f) {
                    currentCg.active      = true;
                    currentCg.imagePath   = cgPath;
                    currentCg.version     = cgVersion;
                    currentCg.baseOpacity = (float)extract_double("cg_base_opacity", 1.0);
                    currentCg.opacity     = cgOpacity;
                    currentCg.scaleX      = (float)extract_double("cg_scale_x", 1.0);
                    currentCg.scaleY      = (float)extract_double("cg_scale_y", 1.0);
                    currentCg.posX        = (float)extract_double("cg_pos_x", 0.0);
                    currentCg.posY        = (float)extract_double("cg_pos_y", 0.0);
                    currentCg.inDurSec    = (float)extract_double("cg_in_dur_sec", 0.0);
                    currentCg.outDurSec   = (float)extract_double("cg_out_dur_sec", 0.0);
                    currentCg.clipDurSec  = (float)extract_double("cg_clip_dur_sec", 0.0);
                    currentCg.elapsedSec  = (float)extract_double("cg_elapsed_sec", 0.0);
                    currentCg.isScroll    = (extract_string("cg_is_scroll") == "true" || extract_bool("cg_is_scroll", false));

                    bool needReload = (cgDecoderPath != cgPath || cgDecoderVersion != cgVersion || !hasCgFrame || cgDecoderWasScroll != currentCg.isScroll);
                    if (needReload) {
                        LoadCgImage(cgPath, cgVersion);
                    }
                } else {
                    currentCg.active  = false;
                    currentCg.opacity = 0.0f;
                }
            }

            // ─── Update G1 State & Sync from JS Heartbeat ─────────────────
            if (jsonStr.find("\"g1_image_path\"") != std::string::npos || jsonStr.find("\"g1_active\"") != std::string::npos) {
                bool g1Active = extract_bool("g1_active", false);
                std::string g1Path = extract_string("g1_image_path");
                std::string g1Version = extract_string("g1_version");
                float g1Opacity = (float)extract_double("g1_opacity", 1.0);
                std::lock_guard<std::mutex> g1lk(g1Mutex);
                if (g1Active && !g1Path.empty() && g1Opacity > 0.001f) {
                    currentG1.active      = true;
                    currentG1.imagePath   = g1Path;
                    currentG1.version     = g1Version;
                    currentG1.opacity     = g1Opacity;
                    currentG1.scaleX      = (float)extract_double("g1_scale_x", 1.0);
                    currentG1.scaleY      = (float)extract_double("g1_scale_y", 1.0);
                    currentG1.posX        = (float)extract_double("g1_pos_x", 0.0);
                    currentG1.posY        = (float)extract_double("g1_pos_y", 0.0);
                    currentG1.isBg        = (extract_string("g1_is_bg") == "true" || extract_bool("g1_is_bg", false));
                    currentG1.blendMode   = (int)extract_double("g1_blend_mode", 0.0);
                    currentG1.inDurSec    = (float)extract_double("g1_in_dur_sec", (double)currentG1.inDurSec);
                    currentG1.outDurSec   = (float)extract_double("g1_out_dur_sec", (double)currentG1.outDurSec);
                    currentG1.clipDurSec  = (float)extract_double("g1_clip_dur_sec", (double)currentG1.clipDurSec);
                    currentG1.elapsedSec  = (float)extract_double("g1_elapsed_sec", (double)currentG1.elapsedSec);
                    currentG1.motionIn    = (int)extract_double("g1_motion_in", (double)currentG1.motionIn);
                    currentG1.motionOut   = (int)extract_double("g1_motion_out", (double)currentG1.motionOut);
                    currentG1.basePosX    = (float)extract_double("g1_base_pos_x", (double)currentG1.basePosX);
                    currentG1.basePosY    = (float)extract_double("g1_base_pos_y", (double)currentG1.basePosY);
                    currentG1.baseScaleX  = (float)extract_double("g1_base_scale_x", (double)currentG1.baseScaleX);
                    currentG1.baseScaleY  = (float)extract_double("g1_base_scale_y", (double)currentG1.baseScaleY);
                    currentG1.baseOpacity = (float)extract_double("g1_base_opacity", (double)currentG1.baseOpacity);

                    bool needReload = (g1DecoderPath != g1Path || g1DecoderVersion != g1Version || !hasG1Frame);
                    if (needReload) {
                        LoadG1Image(g1Path, g1Version);
                    }
                } else {
                    currentG1.active  = false;
                    currentG1.opacity = 0.0f;
                }
            }
            return;
        }


        // Live Calibration Offset: "sync_offset_frames"
        if (jsonStr.find("\"sync_offset_frames\"") != std::string::npos) {
            double newOffset = extract_double("sync_offset_frames", 0.0);
            if (newOffset < -30.0) newOffset = -30.0;
            if (newOffset > 30.0) newOffset = 30.0;
            syncOffsetFrames.store(newOffset, std::memory_order_release);
        }

        // 10. Live Color Grading Updates
        ColorParams newParams;
        std::string newLutPath;
        bool hasLutField = (jsonStr.find("\"lut_path\"") != std::string::npos);
        bool isTransOngoing = false;
        {
            std::lock_guard<std::mutex> tlk(transMutex);
            isTransOngoing = currentTransition.active;
        }
        if (!isTransOngoing) {
            std::lock_guard<std::mutex> lock(paramsMutex);
            newParams = currentParams;
            newLutPath = currentParams.lut_path;
            ParseColorParamsJson(jsonStr, newParams, newLutPath);
            currentParams = newParams;
        }

        if (hasLutField && !isTransOngoing) {
            ApplyLutUpdate(newLutPath);
        }

        // Re-render instant frame if stream is PAUSED / IDLE
        if (!isPlaying.load(std::memory_order_acquire) && hasHeldRawFrame.load(std::memory_order_acquire)) {
            int writeSlot = -1;
            {
                std::unique_lock<std::mutex> lock(queueMutex);
                drainReadyQueue();
                writeSlot = acquireFreeSlot();
                if (writeSlot < 0) {
                    int held = displayedIndex.load(std::memory_order_relaxed);
                    if (held >= 0 && held < NUM_BUFFERS) writeSlot = held;
                }
            }
            if (writeSlot >= 0) {
                {
                    std::lock_guard<std::mutex> lk(heldRawMutex);
                    RenderFrameParallel(heldRawFrame.data(), frameDataPtrs[writeSlot], newParams);
                }
                {
                    std::lock_guard<std::mutex> g1lk(g1Mutex);
                    if (currentG1.active && hasG1Frame && currentG1.opacity > 0.001f) {
                        CompositeG1_CPU(frameDataPtrs[writeSlot], g1RawBuf.data(), currentG1, g1RawWidth, g1RawHeight);
                    }
                }
                {
                    std::lock_guard<std::mutex> cglk(cgMutex);
                    if (currentCg.active && hasCgFrame && currentCg.opacity > 0.001f) {
                        CompositeCG_CPU(frameDataPtrs[writeSlot], cgRawBuf.data(), currentCg, cgRawWidth, cgRawHeight);
                    }
                }
                {
                    std::lock_guard<std::mutex> qlk(queueMutex);
                    isWriting[writeSlot] = false;
                    isQueued[writeSlot] = true;
                    readyQueue.push(writeSlot);
                    queueCv.notify_all();
                }
                UpdateSharedSurfaceFrame(writeSlot, frameDataPtrs[writeSlot], activeDecoder ? activeDecoder->current_pts_sec : 0.0);
            }
        }
    };

    wsServer->setOnClientMessageCallback([&](std::shared_ptr<ix::ConnectionState>, ix::WebSocket& clientWs, const ix::WebSocketMessagePtr& msg) {
        if (msg->type == ix::WebSocketMessageType::Open) {
            wsClientCount.fetch_add(1, std::memory_order_relaxed);
            std::cout << "[DeckLink Engine] WebSocket GUI Client connected on 8765." << std::endl;
            double curTime = 0.0;
            std::string curPath;
            int held = 0;
            {
                // H2: snapshot under commandMutex so Open cannot tear-read while a command mutates state
                std::lock_guard<std::mutex> cmdLock(commandMutex);
                held = displayedIndex.load(std::memory_order_relaxed);
                if (held < 0 || held >= NUM_BUFFERS) held = 0;
                curTime = slotPts[held];
                if (curTime <= 0.0 && activeDecoder) curTime = activeDecoder->current_pts_sec;
                curPath = slotVideoPath[held];
                if (curPath.empty()) curPath = activeVideoPath;
            }
            std::ostringstream initStream;
            initStream << "{\"event\":\"timeupdate\",\"type\":\"timeupdate\",\"hardwareTime\":"
                       << std::fixed << std::setprecision(4) << curTime
                       << ",\"time\":" << std::fixed << std::setprecision(4) << curTime
                       << ",\"video_path\":\"" << curPath << "\"}";
            clientWs.sendUtf8Text(initStream.str());
            if (frameDataPtrs[held]) {
                UpdateSharedSurfaceFrame(held, frameDataPtrs[held], curTime);
            }
        } else if (msg->type == ix::WebSocketMessageType::Close) {
            int prev = wsClientCount.fetch_sub(1, std::memory_order_relaxed);
            if (prev < 1) wsClientCount.store(0, std::memory_order_relaxed);
        } else if (msg->type == ix::WebSocketMessageType::Message) {
            handleCommandJson(msg->str);
        }
    });

    auto wsRes = wsServer->listen();
    if (!wsRes.first) {
        std::cerr << "[DeckLink Engine] Error: Failed to start WebSocket server on 8765: " << wsRes.second << std::endl;
    } else {
        wsServer->start();
        std::cout << "[DeckLink Engine] WebSocket Command Server started on ws://0.0.0.0:8765" << std::endl;
    }

    // ─── UDP IPC Listener Thread ───────────────────────────────────────────
    int udpSock = socket(AF_INET, SOCK_DGRAM, 0);
    if (udpSock >= 0) {
        int opt = 1;
        setsockopt(udpSock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

        sockaddr_in addr;
        std::memset(&addr, 0, sizeof(addr));
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = inet_addr("127.0.0.1");
        addr.sin_port = htons(udpPort);

        if (bind(udpSock, (sockaddr*)&addr, sizeof(addr)) < 0) {
            std::cerr << "[DeckLink Engine] Warning: Failed to bind UDP IPC port " << udpPort << std::endl;
            close(udpSock);
            udpSock = -1;
        } else {
            struct timeval tv;
            tv.tv_sec = 0;
            tv.tv_usec = 50000; // 50ms
            setsockopt(udpSock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        }
    }

    std::thread udpThread([&]() {
        if (udpSock < 0) return;
        char rxBuf[8192];
        while (g_running) {
            ssize_t n = recvfrom(udpSock, rxBuf, sizeof(rxBuf) - 1, 0, nullptr, nullptr);
            if (n > 0) {
                rxBuf[n] = '\0';
                std::string jsonStr(rxBuf);

                // UDP Draining & Coalescing: Discard stale seek packets when scrubbing!
                if (jsonStr.find("\"action\":\"seek\"") != std::string::npos ||
                    jsonStr.find("\"action\": \"seek\"") != std::string::npos) {
                    char peekBuf[8192];
                    while (true) {
                        ssize_t m = recvfrom(udpSock, peekBuf, sizeof(peekBuf) - 1, MSG_PEEK | MSG_DONTWAIT, nullptr, nullptr);
                        if (m <= 0) break;
                        peekBuf[m] = '\0';
                        std::string peekStr(peekBuf);
                        if (peekStr.find("\"action\":\"seek\"") != std::string::npos ||
                            peekStr.find("\"action\": \"seek\"") != std::string::npos) {
                            // Actually consume the peeked seek packet from socket
                            recvfrom(udpSock, peekBuf, sizeof(peekBuf) - 1, MSG_DONTWAIT, nullptr, nullptr);
                            jsonStr = std::move(peekStr);
                        } else {
                            // Non-seek packet (e.g. "play", "pause", "speed") -> leave in socket for next iteration
                            break;
                        }
                    }
                }

                handleCommandJson(jsonStr);
            }
        }
        close(udpSock);
    });

    // Unix Domain Socket Ingest (Fallback for RAW Still Image / Direct Frame Push)
    const char* sockPath = "/tmp/loaderflow_decklink.sock";
    bool useUnixSocket = true;
    int serverSock = -1;
    if (useUnixSocket && sockPath) {
        unlink(sockPath);
        serverSock = socket(AF_UNIX, SOCK_STREAM, 0);
        sockaddr_un saddr;
        std::memset(&saddr, 0, sizeof(saddr));
        saddr.sun_family = AF_UNIX;
        std::strncpy(saddr.sun_path, sockPath, sizeof(saddr.sun_path) - 1);
        if (bind(serverSock, (sockaddr*)&saddr, sizeof(saddr)) == 0) {
            listen(serverSock, 5);
            struct timeval tvAccept;
            tvAccept.tv_sec = 0;
            tvAccept.tv_usec = 200000;
            setsockopt(serverSock, SOL_SOCKET, SO_RCVTIMEO, &tvAccept, sizeof(tvAccept));
        } else {
            close(serverSock);
            serverSock = -1;
        }
    }

    // Signal Python: Engine is ready
    std::cout << "READY" << std::endl;
    fflush(stdout);
    std::cerr << "[DeckLink Engine] Scheduled SDI Output ACTIVE — The Bridge 2.0 (Direct C++ Decoder + UDP Port "
              << udpPort << ") | Device " << targetDeviceIndex << " (" << modeStr << " " << width << "x" << height << ")" << std::endl;

    // ─── Dual Ingest Architecture: Direct Video Decoder Thread & Unix Socket Fallback ───

    // Buffer for reading raw frames
    std::vector<uint8_t> rawVideoBuf(frameSize, 0);

    // Dedicated Thread for Direct C++ Video Playback (Hardware-Queue Backpressure Paced)
    std::thread videoPlaybackThread([&]() {

        while (g_running) {
            // 1. Check if seeking requested
            if (shouldSeek.exchange(false, std::memory_order_acq_rel)) {
                double sTime = targetSeekTime.load(std::memory_order_acquire);
                std::cerr << "[THREAD SEEK] Starting seek to sTime=" << sTime << " activePath=" << activeVideoPath << std::endl;
                std::lock_guard<std::mutex> lk(decoderMutex);
                if (hasDecoderVideo.load(std::memory_order_acquire) && activeDecoder) {
                    double fileFps = activeDecoder->getFramerate();
                    if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) {
                        fileFps = (double)timeScale / (double)frameDuration;
                    }
                    int64_t targetFrameIdx = (int64_t)std::round(sTime * fileFps);

                    bool gotSeekFrame = false;
                    double actualPts = sTime;

                    activeDecoder->seek(sTime, &shouldSeek);
                    if (shouldSeek.load(std::memory_order_relaxed)) {
                        std::cerr << "[THREAD SEEK] Preempted by newer seek!" << std::endl;
                        continue;
                    }
                    if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                        gotSeekFrame = true;
                        actualPts = activeDecoder->current_pts_sec;
                        ramCache.put(activeVideoPath, targetFrameIdx, actualPts, rawVideoBuf.data());
                    }
                    std::cerr << "[THREAD SEEK] Finished seek to sTime=" << sTime << " -> actualPts=" << actualPts << " current_pts=" << activeDecoder->current_pts_sec << " gotFrame=" << gotSeekFrame << std::endl;

                    if (gotSeekFrame) {
                        if (shouldSeek.load(std::memory_order_relaxed)) {
                            continue;
                        }
                        {
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                            hasHeldRawFrame.store(true, std::memory_order_release);
                        }

                        // Grab free slot to push frame immediately to SDI
                        int writeSlot = -1;
                        {
                            std::unique_lock<std::mutex> lock(queueMutex);
                            // Always flush unplayed stale frames from readyQueue on seek / scrub
                            drainReadyQueue();
                            writeSlot = acquireFreeSlot();
                            if (writeSlot < 0) {
                                int held = displayedIndex.load(std::memory_order_relaxed);
                                if (held >= 0 && held < NUM_BUFFERS) writeSlot = held;
                            }
                        }
                        if (writeSlot >= 0) {
                            ColorParams activeParams;
                            {
                                std::lock_guard<std::mutex> plk(paramsMutex);
                                activeParams = currentParams;
                            }
                            RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                            slotPts[writeSlot] = activeDecoder->current_pts_sec;

                            {
                                std::lock_guard<std::mutex> qlk(queueMutex);
                                isWriting[writeSlot] = false;
                                isQueued[writeSlot] = true;
                                readyQueue.push(writeSlot);
                                queueCv.notify_all();
                            }

                            UpdateSharedSurfaceFrame(writeSlot, frameDataPtrs[writeSlot], actualPts);

                            if (wsServer) {
                                std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(actualPts) + "}";
                                for (auto client : wsServer->getClients()) {
                                    if (client->getReadyState() == ix::ReadyState::Open) {
                                        client->sendUtf8Text(ackMsg);
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 2. When paused or idle: cleanly wait for next play/seek event
            if (!isPlaying.load(std::memory_order_acquire)) {
                std::unique_lock<std::mutex> lk(playbackCvMutex);
                playbackCv.wait_for(lk, std::chrono::milliseconds(25), [&]() {
                    return !g_running || isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                });
                continue;
            }

            // 2b. Live Dynamic Frame Nudge when SYNC slider is adjusted during active playback
            {
                double targetOffset = syncOffsetFrames.load(std::memory_order_acquire);
                double appliedOffset = currentAppliedOffsetFrames.load(std::memory_order_relaxed);
                double delta = targetOffset - appliedOffset;
                if (delta >= 1.0) {
                    int advanceCount = std::min(4, (int)delta);
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    if (activeDecoder) {
                        for (int i = 0; i < advanceCount; ++i) {
                            activeDecoder->decodeNextFrame(rawVideoBuf.data());
                        }
                    }
                    currentAppliedOffsetFrames.store(currentAppliedOffsetFrames.load() + (double)advanceCount);
                } else if (delta <= -1.0) {
                    // Negative delta: hardware is behind GUI — skip waiting, hardware will catch up
                    // by consuming backpressure frames immediately.
                    int delayCount = std::min(4, (int)(-delta));
                    currentAppliedOffsetFrames.store(currentAppliedOffsetFrames.load() - (double)delayCount);
                }
            }

            // 3. Decode Next Video Frame
            uint64_t myGen = playoutGeneration.load(std::memory_order_acquire);
            bool gotFrame = false;
            double fileFps = 25.0;
            double curSpd = playbackSpeed.load(std::memory_order_relaxed);
            double framePts = 0.0;
            std::string framePath = "";

            {
                std::lock_guard<std::mutex> lk(decoderMutex);
                if (myGen != playoutGeneration.load(std::memory_order_acquire)) {
                    continue;
                }

                double outputFps = (double)timeScale / (double)frameDuration;
                if (outputFps <= 1.0 || std::isnan(outputFps)) outputFps = 25.0;

                if (!activeDecoder) {
                    // Solid black generator / gap playout mode (e.g. CG scrolling on black)
                    std::memset(rawVideoBuf.data(), 0, frameSize);
                    for (size_t px = 0; px < frameSize; px += 4) {
                        rawVideoBuf[px + 3] = 255;
                    }
                    gotFrame = true;
                    framePts += (curSpd / outputFps);
                } else {
                    fileFps = activeDecoder->getFramerate();
                    if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) {
                        fileFps = outputFps;
                    }

                bool isFastShuttle = (std::fabs(curSpd) >= 3.5);
                if (isFastShuttle) {
                    // ─── Broadcast I-Frame Fast Shuttle Playout (±4x, ±8x, ±16x) ───
                    // Decodes exactly 1 keyframe per VSync period directly at target PTS.
                    // Bypasses Long-GOP delta P/B decoding and RAM cache, eliminating stalls!
                    reverseFrameAccumulator = 0.0;
                    mediaFrameAccumulator = 0.0;

                    double deltaSec = (curSpd / outputFps);
                    double targetT = activeDecoder->current_pts_sec + deltaSec;
                    if (targetT < 0.0) targetT = 0.0;
                    if (activeDecoder->duration_sec > 0.0 && targetT > activeDecoder->duration_sec) {
                        targetT = activeDecoder->duration_sec;
                    }

                    activeDecoder->seekKeyframeOnly(targetT);
                    if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                        gotFrame = true;
                    } else if (hasHeldRawFrame.load(std::memory_order_acquire)) {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                        gotFrame = true;
                    }
                } else if (curSpd < 0.0) {
                    // Check if incoming clip in active transition has no head handle and is before cut point
                    bool holdIncomingFrame = false;
                    {
                        std::lock_guard<std::mutex> tlk(transMutex);
                        if (currentTransition.active && !currentTransition.inHasHandle && currentTransition.progress < 0.5f) {
                            holdIncomingFrame = true;
                        }
                    }

                    if (holdIncomingFrame && hasIncomingHold) {
                        std::memcpy(rawVideoBuf.data(), incomingHoldBuf.data(), frameSize);
                        gotFrame = true;
                    } else {
                        // ─── Flame-Style RAM Cache Reverse Playout (J key) ───
                        reverseFrameAccumulator += (fileFps / outputFps) * (-curSpd);
                        if (reverseFrameAccumulator >= 1.0) {
                            int steps = (int)reverseFrameAccumulator;
                            reverseFrameAccumulator -= (double)steps;

                            double targetT = activeDecoder->current_pts_sec - (steps / fileFps);
                            if (targetT < 0.0) targetT = 0.0;
                            int64_t targetFrameIdx = (int64_t)std::round(targetT * fileFps);

                            double cachedPts = targetT;
                            // allowFuture = false: strictly prohibit picking future frames during reverse!
                            if (ramCache.getClosest(activeVideoPath, targetFrameIdx, 1, rawVideoBuf.data(), &cachedPts, nullptr, false)) {
                                activeDecoder->current_pts_sec = cachedPts;
                                gotFrame = true;
                            } else {
                                // Cache miss during reverse: wait briefly (up to 8ms) for background pre-cache thread
                                for (int retry = 0; retry < 4; ++retry) {
                                    std::this_thread::sleep_for(std::chrono::milliseconds(2));
                                    if (ramCache.getClosest(activeVideoPath, targetFrameIdx, 1, rawVideoBuf.data(), &cachedPts, nullptr, false)) {
                                        activeDecoder->current_pts_sec = cachedPts;
                                        gotFrame = true;
                                        break;
                                    }
                                }

                                if (!gotFrame) {
                                    // Inline GOP decode fallback: synchronously decode from keyframe up to targetT
                                    activeDecoder->seekKeyframeOnly(targetT);
                                    while (true) {
                                        if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) break;
                                        int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * fileFps);
                                        ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                                        if (activeDecoder->current_pts_sec >= targetT) {
                                            gotFrame = true;
                                            break;
                                        }
                                    }

                                    if (gotFrame) {
                                        activeDecoder->current_pts_sec = targetT;
                                    } else {
                                        activeDecoder->current_pts_sec = std::max(0.0, activeDecoder->current_pts_sec - (1.0 / fileFps));
                                        uint64_t curGen = playoutGeneration.load(std::memory_order_relaxed);
                                        if (reversePreCacheGen.load(std::memory_order_relaxed) != curGen) {
                                            launchReversePreCache(activeVideoPath, targetT, width, height, fileFps, curGen);
                                        }
                                        bool isTransActive = false;
                                        {
                                            std::lock_guard<std::mutex> tlk(transMutex);
                                            isTransActive = currentTransition.active;
                                        }
                                        if (isTransActive && hasIncomingHold) {
                                            std::memcpy(rawVideoBuf.data(), incomingHoldBuf.data(), frameSize);
                                        } else if (hasHeldRawFrame.load(std::memory_order_acquire)) {
                                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                                            std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                                        }
                                        gotFrame = true;
                                    }
                                }
                            }
                            // In reverse playback, clamp cleanly to frame 0 instead of setting gotFrame = false
                            // so playback stays continuous and does not stall/freeze active transitions!
                            if (targetT <= 0.0001 || !gotFrame) {
                                if (!gotFrame) {
                                    bool isTransActive = false;
                                    {
                                        std::lock_guard<std::mutex> tlk(transMutex);
                                        isTransActive = currentTransition.active;
                                    }
                                    if (isTransActive && hasIncomingHold) {
                                        std::memcpy(rawVideoBuf.data(), incomingHoldBuf.data(), frameSize);
                                    } else if (hasHeldRawFrame.load(std::memory_order_acquire)) {
                                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                                        std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                                    }
                                }
                                gotFrame = true;
                            }
                        } else {
                            // Repeat held frame for fractional reverse speed (e.g. -50% speed)
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                            gotFrame = true;
                        }
                    }
                } else {
                    // Check if incoming clip in active transition has no head handle and is before cut point
                    bool holdIncomingFrame = false;
                    {
                        std::lock_guard<std::mutex> tlk(transMutex);
                        if (currentTransition.active && !currentTransition.inHasHandle && currentTransition.progress < 0.5f) {
                            holdIncomingFrame = true;
                        }
                    }

                    if (holdIncomingFrame && hasIncomingHold) {
                        // Hold incoming clip on its own frame 0 until cut point (progress >= 0.5)
                        std::memcpy(rawVideoBuf.data(), incomingHoldBuf.data(), frameSize);
                        gotFrame = true;
                    } else {
                        // ─── Real-Time Timeline-Conformed Forward Decoding (24, 25, 30, 50, 60 fps) ───
                        // DDA Accumulator: Eliminates the 25fps freeze bug on 50p/60p SDI outputs!
                        mediaFrameAccumulator += (fileFps / outputFps) * curSpd;
                        if (mediaFrameAccumulator >= 1.0) {
                            int toDecode = (int)mediaFrameAccumulator;
                            mediaFrameAccumulator -= (double)toDecode;

                            for (int k = 0; k < toDecode; ++k) {
                                if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                                    gotFrame = false;
                                    break;
                                }
                                gotFrame = true;
                            }
                            if (!gotFrame && hasHeldRawFrame.load(std::memory_order_acquire)) {
                                // Transient decode under-run across cut / GOP boundary: smoothly fallback to held frame
                                std::lock_guard<std::mutex> hlk(heldRawMutex);
                                std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                                gotFrame = true;
                            }
                            if (gotFrame) {
                                int64_t cIdx = (int64_t)std::round(activeDecoder->current_pts_sec * fileFps);
                                ramCache.put(activeVideoPath, cIdx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                            }
                        } else {
                            // Pulldown repeat of held frame (e.g. 25fps displayed on 50p/60p monitor)
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                            gotFrame = true;
                        }
                    }
                }
                }

                if (gotFrame && activeDecoder) {
                    framePts = activeDecoder->current_pts_sec;
                    framePath = activeVideoPath;
                }
            }

            if (gotFrame) {
                if (myGen != playoutGeneration.load(std::memory_order_acquire)) {
                    continue;
                }

                {
                    std::lock_guard<std::mutex> tlk(transMutex);
                    if (!currentTransition.active) {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }
                }

                if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed) || myGen != playoutGeneration.load(std::memory_order_acquire)) {
                    continue;
                }

                // 5. Acquire Free Hardware Buffer Slot (Maintain pipeline for flawless SDI playout)
                int writeSlot = -1;
                {
                    std::unique_lock<std::mutex> lock(queueMutex);
                    queueCv.wait(lock, [&]() {
                        return !g_running || (hasFreeSlot() && readyQueue.size() < 11) || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed) || myGen != playoutGeneration.load(std::memory_order_acquire);
                    });
                    if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed) || myGen != playoutGeneration.load(std::memory_order_acquire)) continue;
                    writeSlot = acquireFreeSlot();
                }

                if (writeSlot >= 0) {
                    if (myGen != playoutGeneration.load(std::memory_order_acquire)) {
                        continue;
                    }
                    ColorParams activeParams;
                    {
                        std::lock_guard<std::mutex> plk(paramsMutex);
                        activeParams = currentParams;
                    }

                    // ─── Transition Compositor ──────────────────────────────────────────
                    // For single-sided edge fades: decoded video is graded, then attenuated post-grading for pure total black.
                    // For AB Roll: outgoing live/frozen frame is blended with incoming frame before grading.
                    const uint8_t* renderSrc = rawVideoBuf.data();
                    bool isSingleSidedFade = false;
                    int singleSidedType = 0;
                    float singleSidedProgress = 1.0f;
                    bool singleSidedIsTail = false;
                    bool isTransitionActive = false;

                    {
                        std::lock_guard<std::mutex> tlk(transMutex);
                        if (currentTransition.active) {
                            isTransitionActive = true;
                            double outputFps2 = (double)timeScale / (double)frameDuration;
                            if (outputFps2 <= 0.0 || std::isnan(outputFps2)) outputFps2 = 25.0;

                            double tlSpd = (currentTransition.timelineSpeed != 0.0) ? currentTransition.timelineSpeed : (curSpd >= 0.0 ? 1.0 : -1.0);
                            if (currentTransition.isSingleSided) {
                                isSingleSidedFade = true;
                                singleSidedType = currentTransition.type;
                                singleSidedIsTail = currentTransition.isTailFade;

                                if (tlSpd < 0.0) {
                                    if (currentTransition.progress > 0.0f) {
                                        currentTransition.progress -= (float)((-tlSpd) / outputFps2 / currentTransition.durSec);
                                        currentTransition.progress = std::max(currentTransition.progress, 0.0f);
                                    }
                                    singleSidedProgress = currentTransition.progress;

                                    if (currentTransition.isTailFade && currentTransition.progress <= 0.0f) {
                                        // Reverse tail fade complete: back into 100% video clip
                                        currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                                        hasTransOutFrame = false;
                                        hasIncomingHold  = false;
                                        isSingleSidedFade = false;
                                    }
                                } else {
                                    if (currentTransition.progress < 1.0f) {
                                        currentTransition.progress += (float)((tlSpd > 0.0 ? tlSpd : 1.0) / outputFps2 / currentTransition.durSec);
                                        currentTransition.progress = std::min(currentTransition.progress, 1.0f);
                                    }
                                    singleSidedProgress = currentTransition.progress;

                                    if (!currentTransition.isTailFade && currentTransition.progress >= 1.0f) {
                                        // Head fade in complete -> incoming clip is at 100% video brightness
                                        currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                                        hasTransOutFrame = false;
                                        hasIncomingHold  = false;
                                        isSingleSidedFade = false;
                                    }
                                }
                                // For Tail Fade Out forward: keep currentTransition.active = true!
                                // Once progress reaches 1.0f, it will hold total black!
                            } else if (hasTransOutFrame) {
                                // True AB-Roll between two clips
                                if (tlSpd < 0.0) {
                                    // ─── Reverse Timeline Playout across Cut Point (J key shuttle) ───
                                    if (currentTransition.progress > 0.0f) {
                                        currentTransition.progress -= (float)((-tlSpd) / outputFps2 / currentTransition.durSec);
                                        currentTransition.progress = std::max(currentTransition.progress, 0.0f);

                                        // Step transDecoder according to effectiveOutRate
                                        double effectiveOutRate = tlSpd * (currentTransition.outReversed ? -currentTransition.outSpeed : currentTransition.outSpeed);
                                        const uint8_t* outgoingSrc = transOutFrameBuf.data(); // default: frozen
                                        {
                                            std::lock_guard<std::mutex> dlk(transDecoderMutex);
                                            if (transDecoder) {
                                                if (effectiveOutRate > 0.0) {
                                                    if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                                        outgoingSrc = transRawBuf.data();
                                                        std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                                                    }
                                                } else {
                                                    double targetPts = transDecoder->current_pts_sec - ((-effectiveOutRate) / outputFps2);
                                                    if (targetPts >= 0.0) {
                                                        transDecoder->seek(targetPts);
                                                        if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                                            outgoingSrc = transRawBuf.data();
                                                            std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        // Composite: incoming clip (rawVideoBuf) + outgoing/attenuation → blendBuf
                                        CompositeTransitionCPU(
                                            rawVideoBuf.data(),
                                            outgoingSrc,
                                            blendBuf.data(),
                                            currentTransition.progress,
                                            currentTransition.type,
                                            false,
                                            false
                                        );
                                        renderSrc = blendBuf.data();
                                    } else {
                                        // Reverse AB Roll complete: playhead reached Clip A (outgoing)
                                        // CRITICAL FIX: DO NOT revert to rawVideoBuf (Clip B) or clear transition!
                                        // Continue stepping transDecoder backwards so Clip A plays seamlessly until
                                        // the cutover command to Clip A arrives!
                                        double effectiveOutRate = tlSpd * (currentTransition.outReversed ? -currentTransition.outSpeed : currentTransition.outSpeed);
                                        const uint8_t* outgoingSrc = transOutFrameBuf.data();
                                        {
                                            std::lock_guard<std::mutex> dlk(transDecoderMutex);
                                            if (transDecoder) {
                                                if (effectiveOutRate > 0.0) {
                                                    if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                                        outgoingSrc = transRawBuf.data();
                                                        std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                                                    }
                                                } else {
                                                    double targetPts = transDecoder->current_pts_sec - ((-effectiveOutRate) / outputFps2);
                                                    if (targetPts >= 0.0) {
                                                        transDecoder->seek(targetPts);
                                                        if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                                            outgoingSrc = transRawBuf.data();
                                                            std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                        renderSrc = outgoingSrc;
                                    }
                                } else {
                                    // ─── Forward Timeline Playout across Cut Point (Space / L play) ───
                                    if (currentTransition.progress < 1.0f) {
                                        currentTransition.progress += (float)((tlSpd > 0.0 ? tlSpd : 1.0) / outputFps2 / currentTransition.durSec);
                                        currentTransition.progress = std::min(currentTransition.progress, 1.0f);

                                        // Step transDecoder according to effectiveOutRate
                                        // If outReversed == false, media steps forward (decodeNextFrame).
                                        // If outReversed == true, media steps backward monotonically (seek backward)!
                                        double effectiveOutRate = tlSpd * (currentTransition.outReversed ? -currentTransition.outSpeed : currentTransition.outSpeed);
                                        const uint8_t* outgoingSrc = transOutFrameBuf.data(); // default: frozen
                                        {
                                            std::lock_guard<std::mutex> dlk(transDecoderMutex);
                                            if (transDecoder) {
                                                if (effectiveOutRate > 0.0) {
                                                    // Forward outgoing playback: normal forward decode
                                                    if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                                        outgoingSrc = transRawBuf.data(); // live frame
                                                        std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                                                    }
                                                } else {
                                                    // Reverse outgoing playback: step backward monotonically frame by frame!
                                                    double targetPts = transDecoder->current_pts_sec - ((-effectiveOutRate) / outputFps2);
                                                    if (targetPts >= 0.0) {
                                                        transDecoder->seek(targetPts);
                                                        if (transDecoder->decodeNextFrame(transRawBuf.data())) {
                                                            outgoingSrc = transRawBuf.data();
                                                            std::memcpy(transOutFrameBuf.data(), transRawBuf.data(), frameSize);
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        // Composite: active clip (rawVideoBuf) + outgoing/attenuation → blendBuf
                                        CompositeTransitionCPU(
                                            rawVideoBuf.data(),
                                            outgoingSrc,
                                            blendBuf.data(),
                                            currentTransition.progress,
                                            currentTransition.type,
                                            false,
                                            false
                                        );
                                        renderSrc = blendBuf.data();
                                    } else {
                                        // Forward AB Roll transition complete: release transDecoder and clear state
                                        { std::lock_guard<std::mutex> dlk(transDecoderMutex); transDecoder = nullptr; transDecoderPath.clear(); }
                                        currentTransition = { 0, 1.0f, 0.0f, false, true, false, false };
                                        hasTransOutFrame = false;
                                        hasIncomingHold  = false;
                                    }
                                }
                            }
                        }
                    }

                    // ─── Multi-Track DVE Compositor (V2 PiP / PnP / Transform) ──────────
                    {
                        std::lock_guard<std::mutex> dvelk(dveMutex);
                        if (currentDve.active && !currentDve.videoPath.empty()) {
                            if (!dveDecoder || dveDecoder->opened_path != currentDve.videoPath || (activeDecoder && dveDecoder == activeDecoder)) {
                                if (activeDecoder && activeDecoder->opened_path == currentDve.videoPath) {
                                    dveDecoder = std::make_shared<VideoDecoder>();
                                    dveDecoder->open(currentDve.videoPath, width, height);
                                } else {
                                    dveDecoder = decoderCache.getOrOpen(currentDve.videoPath, width, height);
                                }
                                dveDecoderPath = currentDve.videoPath;
                                if (dveDecoder && currentDve.seekTime >= 0.0) {
                                    dveDecoder->seek(currentDve.seekTime);
                                    dveDecoder->decodeNextFrame(dveRawBuf.data());
                                }
                            }
                            if (dveDecoder) {
                                double outFps = (double)timeScale / (double)frameDuration;
                                if (outFps <= 0.0 || std::isnan(outFps)) outFps = 25.0;
                                double pSpd = playbackSpeed.load(std::memory_order_relaxed);
                                double v2Fps = dveDecoder->getFramerate();
                                if (v2Fps <= 1.0 || std::isnan(v2Fps) || v2Fps > 240.0) v2Fps = outFps;

                                bool gotDveFrame = false;

                                if (pSpd < 0.0) {
                                    // ─── Flame-Style RAM Cache Reverse Playout for V2 DVE ───
                                    dveReverseAccumulator += (v2Fps / outFps) * (-pSpd);
                                    if (dveReverseAccumulator >= 1.0) {
                                        int steps = (int)dveReverseAccumulator;
                                        dveReverseAccumulator -= (double)steps;

                                        double targetT = dveDecoder->current_pts_sec - (steps / v2Fps);
                                        if (targetT < 0.0) targetT = 0.0;
                                        int64_t targetFrameIdx = (int64_t)std::round(targetT * v2Fps);

                                        double cachedPts = targetT;
                                        if (ramCache.getClosest(currentDve.videoPath, targetFrameIdx, 1, dveRawBuf.data(), &cachedPts)) {
                                            dveDecoder->current_pts_sec = cachedPts;
                                            gotDveFrame = true;
                                        } else {
                                            double chunkStartSec = std::max(0.0, targetT - 2.0);
                                            dveDecoder->seekKeyframeOnly(chunkStartSec);
                                            while (!shouldSeek.load(std::memory_order_relaxed) && myGen == playoutGeneration.load(std::memory_order_relaxed)) {
                                                if (!dveDecoder->decodeNextFrame(dveRawBuf.data())) break;
                                                int64_t idx = (int64_t)std::round(dveDecoder->current_pts_sec * v2Fps);
                                                ramCache.put(currentDve.videoPath, idx, dveDecoder->current_pts_sec, dveRawBuf.data());
                                                if (dveDecoder->current_pts_sec >= targetT) {
                                                    gotDveFrame = true;
                                                    break;
                                                }
                                            }
                                            if (ramCache.getClosest(currentDve.videoPath, targetFrameIdx, 1, dveRawBuf.data(), &cachedPts)) {
                                                dveDecoder->current_pts_sec = cachedPts;
                                                gotDveFrame = true;
                                            }
                                        }
                                        if (targetT <= 0.0001 || !gotDveFrame) {
                                            gotDveFrame = true;
                                        }
                                    } else {
                                        // Repeat held frame for fractional reverse speed / pulldown
                                        gotDveFrame = true;
                                    }
                                } else if (pSpd > 0.0) {
                                    // ─── Forward Playout for V2 DVE ───
                                    dveForwardAccumulator += (v2Fps / outFps) * pSpd;
                                    if (dveForwardAccumulator >= 1.0) {
                                        int toDecode = (int)dveForwardAccumulator;
                                        dveForwardAccumulator -= (double)toDecode;
                                        for (int k = 0; k < toDecode; ++k) {
                                            if (!dveDecoder->decodeNextFrame(dveRawBuf.data())) break;
                                            int64_t idx = (int64_t)std::round(dveDecoder->current_pts_sec * v2Fps);
                                            ramCache.put(currentDve.videoPath, idx, dveDecoder->current_pts_sec, dveRawBuf.data());
                                            gotDveFrame = true;
                                        }
                                    } else {
                                        gotDveFrame = true; // Repeat held frame for pulldown
                                    }
                                } else {
                                    // Still frame / Paused
                                    gotDveFrame = true;
                                }

                                if (gotDveFrame) {
                                    if (pSpd != 0.0) {
                                        currentDve.elapsedSec = std::max(0.0f, currentDve.elapsedSec + (float)(pSpd / outFps));
                                    }
                                    if (currentDve.motionIn != 0 || currentDve.motionOut != 0) {
                                        auto m = ApplyMotionAnimation(
                                            currentDve.motionIn, currentDve.motionOut,
                                            currentDve.basePosX, currentDve.basePosY,
                                            currentDve.baseScaleX, currentDve.baseScaleY,
                                            currentDve.baseOpacity,
                                            currentDve.inDurSec, currentDve.outDurSec,
                                            currentDve.clipDurSec, currentDve.elapsedSec
                                        );
                                        currentDve.posX = m.px;
                                        currentDve.posY = m.py;
                                        currentDve.scaleX = m.sx;
                                        currentDve.scaleY = m.sy;
                                        currentDve.opacity = m.op;
                                    } else {
                                        float op = currentDve.baseOpacity;
                                        if (currentDve.inDurSec > 0.001f && currentDve.elapsedSec < currentDve.inDurSec) {
                                            op *= std::max(0.0f, std::min(1.0f, currentDve.elapsedSec / currentDve.inDurSec));
                                        }
                                        if (currentDve.outDurSec > 0.001f && currentDve.clipDurSec > 0.001f) {
                                            float rem = currentDve.clipDurSec - currentDve.elapsedSec;
                                            if (rem < currentDve.outDurSec) {
                                                op *= std::max(0.0f, std::min(1.0f, rem / currentDve.outDurSec));
                                            }
                                        }
                                        if (currentDve.clipDurSec > 0.001f && (currentDve.elapsedSec < 0.0f || currentDve.elapsedSec >= currentDve.clipDurSec)) {
                                            op = 0.0f;
                                        }
                                        currentDve.opacity = op;
                                    }

                                    CompositeDVE_CPU(renderSrc, dveRawBuf.data(), dveBlendBuf.data(), currentDve);
                                    renderSrc = dveBlendBuf.data();
                                }
                            }
                        }
                    }

                    RenderFrameParallel(renderSrc, frameDataPtrs[writeSlot], activeParams);

                    // ─── Single-Sided Edge Fade Attenuation (Post-Grading for Pure Total Black / White) ───
                    if (isSingleSidedFade) {
                        float p = std::max(0.0f, std::min(1.0f, singleSidedProgress));
                        float t = singleSidedIsTail ? (1.0f - p) : p;
                        uint8_t* dst = frameDataPtrs[writeSlot];
                        const int totalPixels = width * height;

                        if (singleSidedType == 2) {
                            // Dip / Fade to White
                            float whiteAmt = 255.0f * (1.0f - t);
                            for (int i = 0; i < totalPixels; ++i) {
                                const int o = i * 4;
                                dst[o+0] = (uint8_t)(dst[o+0] * t + whiteAmt + 0.5f);
                                dst[o+1] = (uint8_t)(dst[o+1] * t + whiteAmt + 0.5f);
                                dst[o+2] = (uint8_t)(dst[o+2] * t + whiteAmt + 0.5f);
                                dst[o+3] = 255;
                            }
                        } else {
                            // Dip / Fade to Black (type 1, 3, etc.)
                            if (singleSidedIsTail && p >= 1.0f) {
                                // 100% PURE TOTAL SDI BLACK - No LUT lift, no color contamination!
                                std::memset(dst, 0, frameSize);
                                for (int i = 0; i < totalPixels; ++i) {
                                    dst[i * 4 + 3] = 255;
                                }
                            } else {
                                for (int i = 0; i < totalPixels; ++i) {
                                    const int o = i * 4;
                                    dst[o+0] = (uint8_t)(dst[o+0] * t + 0.5f);
                                    dst[o+1] = (uint8_t)(dst[o+1] * t + 0.5f);
                                    dst[o+2] = (uint8_t)(dst[o+2] * t + 0.5f);
                                    dst[o+3] = 255;
                                }
                            }
                        }
                    }

                    // Update heldRawFrame with latest un-graded raw frame
                    {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        // During active transition, preserve raw incoming frame rather than blended composite!
                        if (isTransitionActive) {
                            std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                        } else {
                            std::memcpy(heldRawFrame.data(), renderSrc, frameSize);
                        }
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }

                    // ─── G1 Graphics Overlay Playout Composite ───
                    {
                        std::lock_guard<std::mutex> g1lk(g1Mutex);
                        if (currentG1.active) {
                            bool needReload = (g1DecoderPath != currentG1.imagePath || g1DecoderVersion != currentG1.version || !hasG1Frame);
                            if (needReload && !currentG1.imagePath.empty()) {
                                LoadG1Image(currentG1.imagePath, currentG1.version);
                            }
                            if (hasG1Frame) {
                                double outFps = (double)timeScale / (double)frameDuration;
                                if (outFps <= 0.0 || std::isnan(outFps)) outFps = 25.0;
                                double pSpd = playbackSpeed.load(std::memory_order_relaxed);
                                if (pSpd != 0.0) {
                                    currentG1.elapsedSec = std::max(0.0f, currentG1.elapsedSec + (float)(pSpd / outFps));
                                }
                                if (currentG1.motionIn != 0 || currentG1.motionOut != 0) {
                                    auto m = ApplyMotionAnimation(
                                        currentG1.motionIn, currentG1.motionOut,
                                        currentG1.basePosX, currentG1.basePosY,
                                        currentG1.baseScaleX, currentG1.baseScaleY,
                                        currentG1.baseOpacity,
                                        currentG1.inDurSec, currentG1.outDurSec,
                                        currentG1.clipDurSec, currentG1.elapsedSec
                                    );
                                    currentG1.posX = m.px;
                                    currentG1.posY = m.py;
                                    currentG1.scaleX = m.sx;
                                    currentG1.scaleY = m.sy;
                                    currentG1.opacity = m.op;
                                }
                                if (currentG1.opacity > 0.001f) {
                                    CompositeG1_CPU(frameDataPtrs[writeSlot], g1RawBuf.data(), currentG1, g1RawWidth, g1RawHeight);
                                }
                            }
                        }
                    }

                    // ─── Character Generator (G2 Overlay) Playout Composite ───
                    {
                        std::lock_guard<std::mutex> cglk(cgMutex);
                        if (currentCg.active) {
                            bool needReload = (cgDecoderPath != currentCg.imagePath || cgDecoderVersion != currentCg.version || !hasCgFrame || cgDecoderWasScroll != currentCg.isScroll);
                            if (needReload && !currentCg.imagePath.empty()) {
                                LoadCgImage(currentCg.imagePath, currentCg.version);
                            }
                            if (hasCgFrame) {
                                double outFps = (double)timeScale / (double)frameDuration;
                                if (outFps <= 0.0 || std::isnan(outFps)) outFps = 25.0;
                                double pSpd = playbackSpeed.load(std::memory_order_relaxed);
                                if (pSpd != 0.0) {
                                    currentCg.elapsedSec = std::max(0.0f, currentCg.elapsedSec + (float)(pSpd / outFps));
                                }

                                float op = currentCg.baseOpacity;
                                if (currentCg.inDurSec > 0.001f && currentCg.elapsedSec < currentCg.inDurSec) {
                                    op *= std::max(0.0f, std::min(1.0f, currentCg.elapsedSec / currentCg.inDurSec));
                                }
                                if (currentCg.outDurSec > 0.001f && currentCg.clipDurSec > 0.001f) {
                                    float rem = currentCg.clipDurSec - currentCg.elapsedSec;
                                    if (rem < currentCg.outDurSec) {
                                        op *= std::max(0.0f, std::min(1.0f, rem / currentCg.outDurSec));
                                    }
                                }
                                if (currentCg.clipDurSec > 0.001f && currentCg.elapsedSec > currentCg.clipDurSec) {
                                    op = 0.0f;
                                }
                                currentCg.opacity = op;

                                if (currentCg.opacity > 0.001f) {
                                    CompositeCG_CPU(frameDataPtrs[writeSlot], cgRawBuf.data(), currentCg, cgRawWidth, cgRawHeight);
                                }
                            }
                        }
                    }

                    slotPts[writeSlot] = framePts;

                    // Push directly into readyQueue so Blackmagic hardware VSYNC is NEVER starved!
                    {
                        std::lock_guard<std::mutex> lock(queueMutex);
                        isWriting[writeSlot] = false;
                        isQueued[writeSlot] = true;
                        readyQueue.push(writeSlot);
                        queueCv.notify_all();
                    }

                    // ─── GUI Timeline Sync: Broadcast timeupdate & frame to WebSocket clients ───
                    // Throttle to ~25fps to avoid flooding the WS connection while keeping GUI silky smooth.
                    {
                        static std::chrono::steady_clock::time_point lastTimeupdateSent{};
                        auto now = std::chrono::steady_clock::now();
                        auto msSinceLast = std::chrono::duration_cast<std::chrono::milliseconds>(now - lastTimeupdateSent).count();
                        if (msSinceLast >= 15 && wsServer) {
                            lastTimeupdateSent = now;
                            std::string tuMsg = "{\"event\":\"timeupdate\",\"time\":" + std::to_string(framePts) + "}";
                            for (auto client : wsServer->getClients()) {
                                if (client->getReadyState() == ix::ReadyState::Open) {
                                    client->sendUtf8Text(tuMsg);
                                }
                            }
                        }
                    }
                }
            } else {
                // Check if this iteration was superseded by a seek / cut command
                if (myGen != playoutGeneration.load(std::memory_order_acquire)) {
                    continue;
                }

                // EOF reached (or start of clip in reverse)
                if (isPlaying.load(std::memory_order_acquire) && isLooping.load(std::memory_order_acquire)) {
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    if (activeDecoder) {
                        if (curSpd < 0.0) {
                            activeDecoder->seek(activeDecoder->duration_sec > 0 ? activeDecoder->duration_sec : 1000.0);
                        } else {
                            activeDecoder->seek(0.0);
                        }
                    }
                } else {
                    bool isRealEof = false;
                    {
                        std::lock_guard<std::mutex> lk(decoderMutex);
                        if (activeDecoder && activeDecoder->duration_sec > 0.0) {
                            if (curSpd < 0.0) {
                                isRealEof = (activeDecoder->current_pts_sec <= 0.05);
                            } else {
                                isRealEof = (activeDecoder->current_pts_sec >= (activeDecoder->duration_sec - 0.15));
                            }
                        }
                    }

                    if (isRealEof) {
                        // M5: never stop reverse silently — match Windows REVERSE STOPPED.
                        if (curSpd < 0.0) {
                            double eofPts = 0.0;
                            {
                                std::lock_guard<std::mutex> lk(decoderMutex);
                                if (activeDecoder) eofPts = activeDecoder->current_pts_sec;
                            }
                            std::cerr << "[DeckLink Engine] REVERSE STOPPED: hit start of clip (t="
                                      << eofPts << ", speed=" << curSpd << ")" << std::endl;
                        }
                        isPlaying.store(false, std::memory_order_release);
                        if (wsServer) {
                            for (auto client : wsServer->getClients()) {
                                client->sendUtf8Text("{\"event\":\"ended\"}");
                            }
                        }
                    }
                }
            }
        }
    });

    std::vector<uint8_t> rawReadBuf(frameSize);

    while (g_running) {
        int clientFd = -1;
        if (serverSock >= 0) {
            struct pollfd pfd;
            pfd.fd = serverSock;
            pfd.events = POLLIN;
            int pr = poll(&pfd, 1, 100);
            if (pr <= 0) {
                if (!g_running) break;
                continue;
            }
            clientFd = accept(serverSock, nullptr, nullptr);
            if (clientFd < 0) {
                if (!g_running) break;
                continue;
            }

            int rcvBufSize = (int)frameSize;
            setsockopt(clientFd, SOL_SOCKET, SO_RCVBUF, &rcvBufSize, sizeof(rcvBufSize));
        } else {
            clientFd = STDIN_FILENO;
        }

        isStreamIngesting.store(true, std::memory_order_release);
        bool streamEnded = false;
        while (g_running) {
            size_t bytesRead = 0;
            streamEnded = false;
            while (bytesRead < frameSize && g_running) {
                if (clientFd != STDIN_FILENO) {
                    struct pollfd pfdClient;
                    pfdClient.fd = clientFd;
                    pfdClient.events = POLLIN;
                    int prc = poll(&pfdClient, 1, 100);
                    if (prc <= 0) {
                        if (!g_running) { streamEnded = true; break; }
                        continue;
                    }
                }
                ssize_t r = read(clientFd, rawReadBuf.data() + bytesRead, frameSize - bytesRead);
                if (r < 0) {
                    if (errno == EINTR) continue;
                    streamEnded = true;
                    break;
                } else if (r == 0) {
                    streamEnded = true;
                    break;
                }
                bytesRead += r;
            }

            if (streamEnded || bytesRead != frameSize || !g_running) {
                break;
            }

            // Save to held frame buffer for instant paused grading
            {
                std::lock_guard<std::mutex> lk(heldRawMutex);
                std::memcpy(heldRawFrame.data(), rawReadBuf.data(), frameSize);
                hasHeldRawFrame.store(true, std::memory_order_release);
            }

            int writeSlot = -1;
            {
                std::unique_lock<std::mutex> lock(queueMutex);
                queueCv.wait(lock, [&]() { return !g_running || hasFreeSlot(); });
                if (!g_running) break;
                writeSlot = acquireFreeSlot();
            }

            if (writeSlot >= 0) {
                ColorParams activeParams;
                {
                    std::lock_guard<std::mutex> lock(paramsMutex);
                    activeParams = currentParams;
                }

                RenderFrameParallel(rawReadBuf.data(), frameDataPtrs[writeSlot], activeParams);

                {
                    std::lock_guard<std::mutex> lock(queueMutex);
                    while (readyQueue.size() >= 2) {
                        int staleSlot = readyQueue.front();
                        readyQueue.pop();
                        if (staleSlot >= 0 && staleSlot < NUM_BUFFERS) {
                            isQueued[staleSlot] = false;
                        }
                    }
                    isWriting[writeSlot] = false;
                    isQueued[writeSlot] = true;
                    readyQueue.push(writeSlot);
                    queueCv.notify_all();
                }
            }
        }
        isStreamIngesting.store(false, std::memory_order_release);

        if (clientFd >= 0 && clientFd != STDIN_FILENO) {
            close(clientFd);
        } else if (clientFd == STDIN_FILENO && streamEnded) {
            // STDIN reached EOF (SpeedFlow closed/exited) -> shut down immediately
            g_running = false;
            break;
        }
    }

    if (serverSock >= 0) {
        close(serverSock);
        unlink(sockPath);
    }

    // ─── Cleanup ───────────────────────────────────────────────────────────
    g_running = false;
    queueCv.notify_all();
    if (wsServer) wsServer->stop();
    if (videoPlaybackThread.joinable()) videoPlaybackThread.join();
    if (udpThread.joinable()) udpThread.join();

    // Abort + join reverse pre-cache before scope exit — leaving a joinable
    // std::thread un-joined at destruction calls std::terminate (H1).
    reversePreCacheEpoch.fetch_add(1, std::memory_order_acq_rel);
    reversePreCacheGen.store(~0ULL, std::memory_order_release);
    if (reversePreCacheThread.joinable()) reversePreCacheThread.join();

    // M1: stop + join DecoderCache preload jobs before the stack local dies.
    decoderCache.shutdown();

    callbackActive.store(false, std::memory_order_release);
    if (virtualClockThread.joinable()) virtualClockThread.join();
    // M2: join ScheduledPlaybackHasStopped restart thread before callback dies.
    callback.joinRestartThread();

    if (deckLinkOutput) {
        deckLinkOutput->StopScheduledPlayback(0, nullptr, timeScale);
        std::this_thread::sleep_for(std::chrono::milliseconds(100));

        std::cerr << "[DeckLink Engine] Stopping Scheduled SDI Output and Blacking Out..." << std::endl;
        for (int i = 0; i < NUM_BUFFERS; ++i) {
            if (videoFrames[i]) {
                void* bytes = nullptr;
                if (videoFrames[i]->GetBytes(&bytes) == S_OK && bytes) {
                    std::memset(bytes, 0, frameSize);
                }
                videoFrames[i]->Release();
                videoFrames[i] = nullptr;
            }
        }
        deckLinkOutput->DisableVideoOutput();
        deckLinkOutput->Release();
        if (targetDevice) targetDevice->Release();
        std::cerr << "[DeckLink Engine] SDI Output RELEASED cleanly." << std::endl;
    } else {
        for (int i = 0; i < NUM_BUFFERS; ++i) {
            if (frameDataPtrs[i]) {
                std::free(frameDataPtrs[i]);
                frameDataPtrs[i] = nullptr;
            }
        }
        std::cerr << "[Virtual Viewport Engine] Virtual playback engine stopped cleanly." << std::endl;
    }

    return 0;
}

// ─── main ─────────────────────────────────────────────────────────────────

int main(int argc, char** argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stdin, NULL, _IONBF, 0);

    if (argc < 2) {
        std::cerr << "Usage: decklink_output_engine --list\n"
                  << "       decklink_output_engine --stream <device_index> <mode_name> [--noflip] [--udp-port <port>] [--video <path>]\n"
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
        int udpPort = 9099;
        std::string videoPath = "";
        double initialTime = 0.0;
        for (int i = 4; i < argc; ++i) {
            std::string flag(argv[i]);
            if (flag == "--noflip") noFlip = true;
            if (flag == "--udp-port" && i + 1 < argc) {
                udpPort = std::stoi(argv[++i]);
            }
            if (flag == "--video" && i + 1 < argc) {
                videoPath = argv[++i];
            }
            if (flag == "--time" && i + 1 < argc) {
                initialTime = std::stod(argv[++i]);
            }
        }
        return RunStream(devIdx, mode, noFlip, udpPort, videoPath, initialTime);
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


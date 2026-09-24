/*
 * decklink_output_engine_linux.cpp — LoaderFlow Studio (Linux)
 * ==============================================================
 * Ultra-Low-Latency, High-Performance SDI Output Engine.
 *
 * ARSITEKTUR "THE BRIDGE" (v3 — In-Memory Multithreaded Color Pipeline, Direct Decoder & WebSocket 8765):
 *   - Scheduled Output via StartScheduledPlayback() + ScheduledFrameCompleted() callback
 *   - Direct Video Decoder with bundled high-performance FFmpeg backend (H.264, HEVC 10-bit DJI, ProRes, RAW)
 *   - WebSocket 8765 Frame Server for 1:1 bit-for-bit GUI preview parity at 60fps VSync
 *   - Real-time In-Memory Color Processing (Multithreaded CPU SIMD / AVX2 optimized):
 *       * White Balance (Temperature & Tint)
 *       * Exposure (EV Stops multiplier)
 *       * ASC CDL (Slope, Offset, Power, Saturation) with Contrast & Pivot
 *       * 3D LUT (.cube) Trilinear Interpolation with fast caching & blending
 *       * View Assists: Log (pure flat), Bypass, Mono, Blue-Only, False Color (15-zone), Zebra (45-degree)
 *   - Non-blocking UDP IPC Receiver on localhost port (default: 9099):
 *       * Receives JSON parameter updates (< 0.05ms)
 *       * Updates color state without restarting or interrupting video playback
 *       * When paused: immediately re-renders currently held raw frame for 0ms SDI feedback
 *   - Octa-buffer lock-free hardware output queue for jitter-free 24/25/30/50/60 fps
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
#include <functional>
#include <unistd.h>
#include <thread>
#include <mutex>
#include <atomic>
#include <condition_variable>
#include <chrono>
#include <sys/socket.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <filesystem>
#include <iomanip>
#include <unordered_map>

#include <ixwebsocket/IXWebSocketServer.h>
#include <ixwebsocket/IXNetSystem.h>

#include "include_linux/DeckLinkAPI.h"
#include "include_linux/DeckLinkAPIVideoOutput_v14_2_1.h"
#include "include_linux/DeckLinkAPIVideoInput_v14_2_1.h"

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libswscale/swscale.h>
#include <libavutil/opt.h>
#include <libavutil/imgutils.h>
#include <libavutil/pixdesc.h>
}

// ─── Flame-Style In-Memory LRU Frame Cache ───────────────────────────────────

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
    std::list<RamCachedFrame> lruList;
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

        lruList.splice(lruList.begin(), lruList, it->second);
        std::memcpy(dstBgra, it->second->bgra.data(), frameByteSize);
        if (outPts) *outPts = it->second->pts;
        return true;
    }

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
    AVStream* stream = nullptr;
    SwsContext* sws_ctx = nullptr;
    int video_stream_index = -1;
    AVPacket* packet = nullptr;
    AVFrame* raw_frame = nullptr;
    int target_width = 1920;
    int target_height = 1080;
    std::string opened_path = "";
    double duration_sec = 0.0;
    double current_pts_sec = 0.0;
    bool has_cached_frame = false;
    int cur_in_w = 0;
    int cur_in_h = 0;
    int cur_in_fmt = -1;

    void scaleFrameToBgra(AVFrame* in_frame, uint8_t* dst_bgra) {
        if (!in_frame || !dst_bgra) return;
        AVFrame* f = in_frame;

        // Zero-copy direct copy if source frame is already BGRA/BGR0 matching target resolution
        if ((f->format == AV_PIX_FMT_BGRA || f->format == AV_PIX_FMT_BGR0) && f->width == target_width && f->height == target_height) {
            int rowBytes = target_width * 4;
            if (f->linesize[0] == rowBytes) {
                std::memcpy(dst_bgra, f->data[0], rowBytes * target_height);
            } else {
                for (int y = 0; y < target_height; ++y) {
                    std::memcpy(dst_bgra + y * rowBytes, f->data[0] + y * f->linesize[0], rowBytes);
                }
            }
            return;
        }

        if (!sws_ctx || cur_in_w != f->width || cur_in_h != f->height || cur_in_fmt != f->format) {
            if (sws_ctx) sws_freeContext(sws_ctx);
            sws_ctx = sws_getContext(
                f->width, f->height, (AVPixelFormat)f->format,
                target_width, target_height, AV_PIX_FMT_BGRA,
                SWS_FAST_BILINEAR, nullptr, nullptr, nullptr
            );
            if (sws_ctx) {
                int in_full = (codec_ctx && codec_ctx->color_range == AVCOL_RANGE_JPEG) ? 1 : 0;
                int out_full = 1;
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
    }

    bool open(const std::string& path, int outW = 1920, int outH = 1080) {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (path.empty()) return false;
        if (opened_path == path && fmt_ctx != nullptr) return true;
        close();

        target_width = outW;
        target_height = outH;

        AVDictionary* opts = nullptr;
        av_dict_set(&opts, "probesize", "5000000", 0);
        av_dict_set(&opts, "analyzeduration", "5000000", 0);
        if (path.rfind("rtsp://", 0) == 0 || path.rfind("http://", 0) == 0) {
            av_dict_set(&opts, "rtsp_transport", "tcp", 0);
            av_dict_set(&opts, "stimeout", "3000000", 0);
            av_dict_set(&opts, "max_delay", "500000", 0);
            av_dict_set(&opts, "fflags", "nobuffer", 0);
        }

        if (avformat_open_input(&fmt_ctx, path.c_str(), nullptr, &opts) < 0) {
            if (opts) av_dict_free(&opts);
            std::cerr << "[VideoDecoder Linux] Failed to open: " << path << std::endl;
            return false;
        }
        if (opts) av_dict_free(&opts);

        if (avformat_find_stream_info(fmt_ctx, nullptr) < 0) {
            std::cerr << "[VideoDecoder Linux] Failed to find stream info: " << path << std::endl;
            close();
            return false;
        }

        video_stream_index = av_find_best_stream(fmt_ctx, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
        if (video_stream_index < 0) {
            std::cerr << "[VideoDecoder Linux] No video stream found: " << path << std::endl;
            close();
            return false;
        }

        stream = fmt_ctx->streams[video_stream_index];
        const AVCodec* codec = avcodec_find_decoder(stream->codecpar->codec_id);
        if (!codec) {
            std::cerr << "[VideoDecoder Linux] Decoder not found for codec ID " << stream->codecpar->codec_id << std::endl;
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

        // Multi-threaded low-delay decoding tuned for high-framerate SDI playback
        unsigned int hwCores = std::thread::hardware_concurrency();
        codec_ctx->thread_count = std::max(2u, std::min(8u, hwCores));
        if (codec->capabilities & AV_CODEC_CAP_FRAME_THREADS) {
            codec_ctx->thread_type = FF_THREAD_FRAME | FF_THREAD_SLICE;
        } else if (codec->capabilities & AV_CODEC_CAP_SLICE_THREADS) {
            codec_ctx->thread_type = FF_THREAD_SLICE;
        }
        codec_ctx->flags |= AV_CODEC_FLAG_LOW_DELAY;
#ifdef AV_CODEC_FLAG2_FAST
        codec_ctx->flags2 |= AV_CODEC_FLAG2_FAST;
#endif

        if (avcodec_open2(codec_ctx, codec, nullptr) < 0) {
            std::cerr << "[VideoDecoder Linux] Failed to open codec: " << codec->name << std::endl;
            close();
            return false;
        }

        packet = av_packet_alloc();
        raw_frame = av_frame_alloc();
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

        std::cerr << "[VideoDecoder Linux] Opened " << path << " (" << codec_ctx->width << "x" << codec_ctx->height 
                  << " -> " << target_width << "x" << target_height << " BGRA, dur=" << duration_sec << "s, Multi-Threaded CPU)" << std::endl;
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

            int r = av_read_frame(fmt_ctx, packet);
            if (r < 0) {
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

        // Fast frame-accurate GOP preroll: decode forward to target PTS
        double fps = getFramerate();
        double frame_dur = (fps > 1.0) ? (1.0 / fps) : 0.04;
        double target_threshold = std::max(0.0, seconds - (frame_dur * 0.5));

        while (true) {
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
                continue;
            } else if (ret == AVERROR_EOF) {
                break;
            }

            int r = av_read_frame(fmt_ctx, packet);
            if (r < 0) {
                avcodec_send_packet(codec_ctx, nullptr);
                ret = avcodec_receive_frame(codec_ctx, raw_frame);
                if (ret == 0) {
                    has_cached_frame = true;
                }
                break;
            }

            if (packet->stream_index == video_stream_index) {
                avcodec_send_packet(codec_ctx, packet);
            }
            av_packet_unref(packet);
        }
    }

    void setLoop(bool /*enable*/) {
        // Handled in playout loop via seek(0.0)
    }

    void close() {
        std::lock_guard<std::recursive_mutex> lk(opMutex);
        if (raw_frame) { av_frame_free(&raw_frame); raw_frame = nullptr; }
        if (packet)    { av_packet_free(&packet); packet = nullptr; }
        if (sws_ctx)   { sws_freeContext(sws_ctx); sws_ctx = nullptr; }
        if (codec_ctx) { avcodec_free_context(&codec_ctx); codec_ctx = nullptr; }
        if (fmt_ctx)   { avformat_close_input(&fmt_ctx); fmt_ctx = nullptr; }
        video_stream_index = -1;
        stream = nullptr;
        opened_path = "";
        duration_sec = 0.0;
        current_pts_sec = 0.0;
        has_cached_frame = false;
        cur_in_w = 0;
        cur_in_h = 0;
        cur_in_fmt = -1;
    }

    ~VideoDecoder() {
        close();
    }
};

// ─── Thread-Safe LRU Video Decoder Cache ─────────────────────────────────────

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

public:
    DecoderCache(size_t capacity = 12) : maxCapacity(capacity) {}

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
            auto oldest = std::prev(lruList.end());
            cacheMap.erase(oldest->path);
            lruList.pop_back();
        }

        lruList.push_front({path, dec});
        cacheMap[path] = lruList.begin();
        return dec;
    }

    void clear() {
        std::lock_guard<std::mutex> lk(cacheMutex);
        cacheMap.clear();
        lruList.clear();
    }
};

static volatile bool g_running = true;

void signal_handler(int signum) {
    (void)signum;
    g_running = false;
}

static BMDDisplayMode GetDisplayModeFromString(const std::string& rawModeStr, int& outWidth, int& outHeight,
                                                BMDTimeValue& outFrameDuration, BMDTimeScale& outTimeScale) {
    outWidth = 1920;
    outHeight = 1080;

    std::string modeStr;
    for (char c : rawModeStr) {
        if (c != ' ' && c != '_' && c != '-' && c != '\t' && c != '\r' && c != '\n') {
            modeStr += (char)std::tolower(c);
        }
    }
    if (modeStr.size() > 3 && modeStr.rfind("fps") == modeStr.size() - 3) {
        modeStr = modeStr.substr(0, modeStr.size() - 3);
    }

    // 720p Progressive
    if (modeStr == "720p50" || modeStr == "72050") {
        outWidth = 1280; outHeight = 720;
        outFrameDuration = 1000; outTimeScale = 50000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 720p50 (1280x720 @ 50.0 fps)" << std::endl;
        return bmdModeHD720p50;
    } else if (modeStr == "720p5994" || modeStr == "720p59.94" || modeStr == "7205994") {
        outWidth = 1280; outHeight = 720;
        outFrameDuration = 1001; outTimeScale = 60000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 720p59.94 (1280x720 @ 59.94 fps)" << std::endl;
        return bmdModeHD720p5994;
    } else if (modeStr == "720p60" || modeStr == "72060") {
        outWidth = 1280; outHeight = 720;
        outFrameDuration = 1000; outTimeScale = 60000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 720p60 (1280x720 @ 60.0 fps)" << std::endl;
        return bmdModeHD720p60;
    }
    // 1080p Progressive
    else if (modeStr == "1080p2398" || modeStr == "1080p23.98" || modeStr == "23.98" || modeStr == "23.976" || modeStr == "10802398") {
        outFrameDuration = 1001; outTimeScale = 24000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p23.98 (1920x1080 @ 23.976 fps)" << std::endl;
        return bmdModeHD1080p2398;
    } else if (modeStr == "1080p24" || modeStr == "24" || modeStr == "108024") {
        outFrameDuration = 1000; outTimeScale = 24000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p24 (1920x1080 @ 24.0 fps)" << std::endl;
        return bmdModeHD1080p24;
    } else if (modeStr == "1080p25" || modeStr == "25" || modeStr == "108025") {
        outFrameDuration = 1000; outTimeScale = 25000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p25 (1920x1080 @ 25.0 fps)" << std::endl;
        return bmdModeHD1080p25;
    } else if (modeStr == "1080p2997" || modeStr == "1080p29.97" || modeStr == "29.97" || modeStr == "10802997") {
        outFrameDuration = 1001; outTimeScale = 30000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p29.97 (1920x1080 @ 29.97 fps)" << std::endl;
        return bmdModeHD1080p2997;
    } else if (modeStr == "1080p30" || modeStr == "30" || modeStr == "108030") {
        outFrameDuration = 1000; outTimeScale = 30000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p30 (1920x1080 @ 30.0 fps)" << std::endl;
        return bmdModeHD1080p30;
    } else if (modeStr == "1080p50" || modeStr == "50" || modeStr == "108050") {
        outFrameDuration = 1000; outTimeScale = 50000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p50 (1920x1080 @ 50.0 fps)" << std::endl;
        return bmdModeHD1080p50;
    } else if (modeStr == "1080p5994" || modeStr == "1080p59.94" || modeStr == "59.94" || modeStr == "10805994") {
        outFrameDuration = 1001; outTimeScale = 60000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p59.94 (1920x1080 @ 59.94 fps)" << std::endl;
        return bmdModeHD1080p5994;
    } else if (modeStr == "1080p60" || modeStr == "60" || modeStr == "108060" || modeStr == "1080p6000") {
        outFrameDuration = 1000; outTimeScale = 60000;
        std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' -> 1080p60 (1920x1080 @ 60.0 fps)" << std::endl;
        return bmdModeHD1080p6000;
    }
    // Default 1080p25
    outFrameDuration = 1000;
    outTimeScale = 25000;
    std::cerr << "[DeckLink Engine] Negotiated display mode: '" << rawModeStr << "' unrecognized, defaulting to 1080p25 (1920x1080 @ 25.0 fps)" << std::endl;
    return bmdModeHD1080p25;
}

// ─── Multithreaded Task Dispatcher ─────────────────────────────────────────

class FrameThreadPool {
private:
    std::vector<std::thread> workers;
    std::queue<std::function<void()>> tasks;
    std::mutex queue_mutex;
    std::condition_variable cv;
    std::condition_variable cv_done;
    std::atomic<size_t> active_tasks{0};
    bool stop = false;
    size_t num_threads = 4;

public:
    FrameThreadPool(size_t threads = 0) {
        if (threads == 0) {
            threads = std::thread::hardware_concurrency();
            if (threads < 2) threads = 2;
            if (threads > 8) threads = 8; // Cap at 8 threads to prevent thread contention with decoder and WebKit
        }
        num_threads = threads;
        for (size_t i = 0; i < num_threads; ++i) {
            workers.emplace_back([this]() {
                while (true) {
                    std::function<void()> task;
                    {
                        std::unique_lock<std::mutex> lock(this->queue_mutex);
                        this->cv.wait(lock, [this]() { return this->stop || !this->tasks.empty(); });
                        if (this->stop && this->tasks.empty()) return;
                        task = std::move(this->tasks.front());
                        this->tasks.pop();
                    }
                    task();
                    if (--active_tasks == 0) {
                        cv_done.notify_all();
                    }
                }
            });
        }
    }

    size_t GetNumThreads() const { return num_threads; }

    void RunParallel(const std::function<void(size_t thread_id, size_t total_threads)>& func) {
        active_tasks.store(num_threads);
        {
            std::unique_lock<std::mutex> lock(queue_mutex);
            for (size_t i = 0; i < num_threads; ++i) {
                tasks.emplace([func, i, this]() {
                    func(i, this->num_threads);
                });
            }
        }
        cv.notify_all();

        std::unique_lock<std::mutex> lock(queue_mutex);
        cv_done.wait(lock, [this]() { return this->active_tasks == 0; });
    }

    ~FrameThreadPool() {
        {
            std::unique_lock<std::mutex> lock(queue_mutex);
            stop = true;
        }
        cv.notify_all();
        for (std::thread& worker : workers) {
            if (worker.joinable()) worker.join();
        }
    }
};

// ─── Color Grading & LUT Pipeline Structures ───────────────────────────────

struct CurvePoint {
    float x = 0.0f;
    float y = 0.0f;
};

struct ColorParams {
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

    std::string view_mode = "lut1"; // lut1, log, bypass, mono, blue_only, false_color, zebra
    bool bypass = false;
    std::string zebra_mode = "highlights"; // highlights, skin, gray
    int log_format_idx = 3; // default S-Log3

    std::vector<CurvePoint> curve_master;
    std::vector<CurvePoint> curve_r;
    std::vector<CurvePoint> curve_g;
    std::vector<CurvePoint> curve_b;
};

struct PrimaryLookupTables {
    float r[256];
    float g[256];
    float b[256];
};

struct LUTCube {
    int size = 0;
    std::vector<float> table; // RGB floats [size * size * size * 3]
    std::string path = "";

    bool load(const std::string& cubePath) {
        if (cubePath.empty() || cubePath == path) return (size > 0);
        std::ifstream file(cubePath);
        if (!file.is_open()) return false;

        path = cubePath;
        size = 0;
        table.clear();

        std::string line;
        while (std::getline(file, line)) {
            if (line.empty() || line[0] == '#') continue;
            std::istringstream ss(line);
            std::string token;
            ss >> token;
            if (token == "LUT_3D_SIZE") {
                ss >> size;
                if (size < 2 || size > 65) { file.close(); return false; }
                table.reserve(size * size * size * 3);
            } else if (size > 0 && !token.empty()) {
                float r = 0, g = 0, b = 0;
                try {
                    r = std::stof(token);
                    if (ss >> g && ss >> b) {
                        table.push_back(r);
                        table.push_back(g);
                        table.push_back(b);
                    }
                } catch (...) {}
            }
        }
        file.close();
        return (size > 0 && (int)table.size() == size * size * size * 3);
    }

    inline void sample(float in_r, float in_g, float in_b, float& out_r, float& out_g, float& out_b) const {
        if (size <= 0 || table.empty()) {
            out_r = in_r; out_g = in_g; out_b = in_b;
            return;
        }

        float r = std::max(0.0f, std::min(1.0f, in_r)) * (size - 1);
        float g = std::max(0.0f, std::min(1.0f, in_g)) * (size - 1);
        float b = std::max(0.0f, std::min(1.0f, in_b)) * (size - 1);

        int r0 = (int)r, r1 = std::min(r0 + 1, size - 1);
        int g0 = (int)g, g1 = std::min(g0 + 1, size - 1);
        int b0 = (int)b, b1 = std::min(b0 + 1, size - 1);

        float dr = r - r0;
        float dg = g - g0;
        float db = b - b0;

        const float* const tbl = table.data();
        const int sizeSq = size * size;
        const float* b0_plane = tbl + (b0 * sizeSq) * 3;
        const float* b1_plane = tbl + (b1 * sizeSq) * 3;

        const float* p00 = b0_plane + (g0 * size + r0) * 3;
        const float* p10 = b0_plane + (g0 * size + r1) * 3;
        const float* p01 = b0_plane + (g1 * size + r0) * 3;
        const float* p11 = b0_plane + (g1 * size + r1) * 3;

        const float* q00 = b1_plane + (g0 * size + r0) * 3;
        const float* q10 = b1_plane + (g0 * size + r1) * 3;
        const float* q01 = b1_plane + (g1 * size + r0) * 3;
        const float* q11 = b1_plane + (g1 * size + r1) * 3;

        float c00_r = p00[0] * (1.0f - dr) + p10[0] * dr;
        float c00_g = p00[1] * (1.0f - dr) + p10[1] * dr;
        float c00_b = p00[2] * (1.0f - dr) + p10[2] * dr;

        float c01_r = q00[0] * (1.0f - dr) + q10[0] * dr;
        float c01_g = q00[1] * (1.0f - dr) + q10[1] * dr;
        float c01_b = q00[2] * (1.0f - dr) + q10[2] * dr;

        float c10_r = p01[0] * (1.0f - dr) + p11[0] * dr;
        float c10_g = p01[1] * (1.0f - dr) + p11[1] * dr;
        float c10_b = p01[2] * (1.0f - dr) + p11[2] * dr;

        float c11_r = q01[0] * (1.0f - dr) + q11[0] * dr;
        float c11_g = q01[1] * (1.0f - dr) + q11[1] * dr;
        float c11_b = q01[2] * (1.0f - dr) + q11[2] * dr;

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
    return v;
}

static inline void GetFalseColorRGB(float ev, float& r, float& g, float& b) {
    if (ev >= 5.0f)       { r = 1.000f; g = 1.000f; b = 1.000f; }
    else if (ev >= 3.0f)  { r = 0.902f; g = 0.000f; b = 0.000f; }
    else if (ev >= 1.5f)  { r = 1.000f; g = 0.647f; b = 0.000f; }
    else if (ev >= 0.5f)  { r = 0.950f; g = 0.550f; b = 0.650f; }
    else if (ev >= -0.5f) { r = 0.200f; g = 0.800f; b = 0.200f; }
    else if (ev >= -1.5f) { r = 0.200f; g = 0.700f; b = 0.900f; }
    else if (ev >= -3.0f) { r = 0.100f; g = 0.300f; b = 0.800f; }
    else if (ev >= -5.0f) { r = 0.400f; g = 0.100f; b = 0.500f; }
    else                  { r = 0.000f; g = 0.000f; b = 0.000f; }
}

static void BuildPrimaryTables(const ColorParams& p, PrimaryLookupTables& luts) {
    float expFactor = std::pow(2.0f, p.exposure);
    float r_temp = 1.0f + (p.temperature > 0.0f ? p.temperature * 0.4f : p.temperature * 0.2f);
    float b_temp = 1.0f - (p.temperature > 0.0f ? p.temperature * 0.2f : p.temperature * 0.4f);
    float g_tint = 1.0f + (p.tint > 0.0f ? p.tint * 0.3f : p.tint * 0.15f);
    float m_tint = 1.0f - (p.tint > 0.0f ? p.tint * 0.15f : p.tint * 0.3f);

    float r_wb = r_temp * m_tint;
    float g_wb = g_tint;
    float b_wb = b_temp * m_tint;

    for (int i = 0; i < 256; ++i) {
        float in_v = (float)i / 255.0f;
        for (int ch = 0; ch < 3; ++ch) {
            float wb = (ch == 0 ? r_wb : (ch == 1 ? g_wb : b_wb));
            float val = in_v * expFactor * wb;

            // Contrast & Pivot
            if (p.contrast != 1.0f) {
                float norm = (val > 0.0f ? val / p.pivot : 0.0f);
                val = (norm > 0.0f ? std::pow(norm, p.contrast) * p.pivot : 0.0f);
            }

            // ASC CDL: Out = ((In * Slope) + Offset)^Power
            float s = p.slope[ch];
            float o = p.offset[ch];
            float pw = p.power[ch];

            float cdl = val * s + o;
            if (cdl > 0.0f && pw != 1.0f) {
                cdl = std::pow(cdl, pw);
            } else if (cdl < 0.0f) {
                cdl = 0.0f;
            }

            if (ch == 0) luts.r[i] = cdl;
            else if (ch == 1) luts.g[i] = cdl;
            else luts.b[i] = cdl;
        }
    }
}

static inline float EvaluateCurve(const std::vector<CurvePoint>& pts, float x) {
    if (pts.empty()) return x;
    if (x <= pts.front().x) return pts.front().y;
    if (x >= pts.back().x) return pts.back().y;

    for (size_t i = 0; i < pts.size() - 1; ++i) {
        if (x >= pts[i].x && x <= pts[i + 1].x) {
            float dx = pts[i + 1].x - pts[i].x;
            if (dx <= 0.00001f) return pts[i].y;
            float t = (x - pts[i].x) / dx;
            return pts[i].y + t * (pts[i + 1].y - pts[i].y);
        }
    }
    return x;
}

// ─── Parallel Slice Processing Kernel ─────────────────────────────────────

static void ProcessFrameSlice(const uint8_t* __restrict src, uint8_t* __restrict dst,
                              int width, int start_y, int end_y, int height, bool noFlip,
                              const ColorParams& params, const PrimaryLookupTables& luts,
                              const float* lutData, int lutSize) {
    const int rowBytes = width * 4;
    const bool is_bypass = params.bypass;
    const std::string& mode = params.view_mode;
    const bool is_log = (mode == "log");
    const bool is_fc = (mode == "false_color");
    const bool is_zebra = (mode == "zebra");
    const bool is_mono = (mode == "mono");
    const bool is_blue = (mode == "blue_only");
    const bool has_curves = (!params.curve_master.empty() || !params.curve_r.empty() ||
                             !params.curve_g.empty() || !params.curve_b.empty());
    const bool has_hl_sh = (params.highlights != 0.0f || params.shadows != 0.0f);
    const float hl_fac = params.highlights * 0.5f;
    const float sh_fac = params.shadows * 0.5f;

    for (int y = start_y; y < end_y; ++y) {
        int src_y = noFlip ? y : (height - 1 - y);
        const uint8_t* __restrict sRow = src + src_y * rowBytes;
        uint8_t* __restrict dRow = dst + y * rowBytes;

        for (int x = 0; x < width; ++x) {
            int off = x * 4;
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
                r = luts.r[r_raw];
                g = luts.g[g_raw];
                b = luts.b[b_raw];

                if (has_hl_sh) {
                    float avgLuma = (r + g + b) * 0.33333333f;
                    if (hl_fac != 0.0f && avgLuma > 0.5f) {
                        float w_hl = (avgLuma - 0.5f) * 2.0f;
                        float hl_adj = hl_fac * w_hl;
                        r = std::max(0.0f, r + hl_adj);
                        g = std::max(0.0f, g + hl_adj);
                        b = std::max(0.0f, b + hl_adj);
                    }
                    if (sh_fac != 0.0f && avgLuma < 0.5f) {
                        float w_sh = (0.5f - avgLuma) * 2.0f;
                        float sh_adj = sh_fac * w_sh;
                        r = std::max(0.0f, r + sh_adj);
                        g = std::max(0.0f, g + sh_adj);
                        b = std::max(0.0f, b + sh_adj);
                    }
                }

                if (has_curves) {
                    r = EvaluateCurve(params.curve_master, r);
                    g = EvaluateCurve(params.curve_master, g);
                    b = EvaluateCurve(params.curve_master, b);
                    if (!params.curve_r.empty()) r = EvaluateCurve(params.curve_r, r);
                    if (!params.curve_g.empty()) g = EvaluateCurve(params.curve_g, g);
                    if (!params.curve_b.empty()) b = EvaluateCurve(params.curve_b, b);
                }

                if (params.saturation != 1.0f) {
                    float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                    r = luma + params.saturation * (r - luma);
                    g = luma + params.saturation * (g - luma);
                    b = luma + params.saturation * (b - luma);
                }

                if (lutSize > 0 && lutData != nullptr) {
                    float lr = std::max(0.0f, std::min(1.0f, r)) * (lutSize - 1);
                    float lg = std::max(0.0f, std::min(1.0f, g)) * (lutSize - 1);
                    float lb = std::max(0.0f, std::min(1.0f, b)) * (lutSize - 1);

                    int r0 = (int)lr, r1 = std::min(r0 + 1, lutSize - 1);
                    int g0 = (int)lg, g1 = std::min(g0 + 1, lutSize - 1);
                    int b0 = (int)lb, b1 = std::min(b0 + 1, lutSize - 1);

                    float dr = lr - r0;
                    float dg = lg - g0;
                    float db = lb - b0;

                    const int lutSizeSq = lutSize * lutSize;
                    const float* b0_plane = lutData + (b0 * lutSizeSq) * 3;
                    const float* b1_plane = lutData + (b1 * lutSizeSq) * 3;

                    const float* p00 = b0_plane + (g0 * lutSize + r0) * 3;
                    const float* p10 = b0_plane + (g0 * lutSize + r1) * 3;
                    const float* p01 = b0_plane + (g1 * lutSize + r0) * 3;
                    const float* p11 = b0_plane + (g1 * lutSize + r1) * 3;

                    const float* q00 = b1_plane + (g0 * lutSize + r0) * 3;
                    const float* q10 = b1_plane + (g0 * lutSize + r1) * 3;
                    const float* q01 = b1_plane + (g1 * lutSize + r0) * 3;
                    const float* q11 = b1_plane + (g1 * lutSize + r1) * 3;

                    float c00_r = p00[0] * (1.0f - dr) + p10[0] * dr;
                    float c00_g = p00[1] * (1.0f - dr) + p10[1] * dr;
                    float c00_b = p00[2] * (1.0f - dr) + p10[2] * dr;

                    float c01_r = q00[0] * (1.0f - dr) + q10[0] * dr;
                    float c01_g = q00[1] * (1.0f - dr) + q10[1] * dr;
                    float c01_b = q00[2] * (1.0f - dr) + q10[2] * dr;

                    float c10_r = p01[0] * (1.0f - dr) + p11[0] * dr;
                    float c10_g = p01[1] * (1.0f - dr) + p11[1] * dr;
                    float c10_b = p01[2] * (1.0f - dr) + p11[2] * dr;

                    float c11_r = q01[0] * (1.0f - dr) + q11[0] * dr;
                    float c11_g = q01[1] * (1.0f - dr) + q11[1] * dr;
                    float c11_b = q01[2] * (1.0f - dr) + q11[2] * dr;

                    float c0_r = c00_r * (1.0f - dg) + c10_r * dg;
                    float c0_g = c00_g * (1.0f - dg) + c10_g * dg;
                    float c0_b = c00_b * (1.0f - dg) + c10_b * dg;

                    float c1_r = c01_r * (1.0f - dg) + c11_r * dg;
                    float c1_g = c01_g * (1.0f - dg) + c11_g * dg;
                    float c1_b = c01_b * (1.0f - dg) + c11_b * dg;

                    float lut_out_r = c0_r * (1.0f - db) + c1_r * db;
                    float lut_out_g = c0_g * (1.0f - db) + c1_g * db;
                    float lut_out_b = c0_b * (1.0f - db) + c1_b * db;

                    if (params.lut_mix >= 1.0f) {
                        r = lut_out_r; g = lut_out_g; b = lut_out_b;
                    } else if (params.lut_mix > 0.0f) {
                        r = r * (1.0f - params.lut_mix) + lut_out_r * params.lut_mix;
                        g = g * (1.0f - params.lut_mix) + lut_out_g * params.lut_mix;
                        b = b * (1.0f - params.lut_mix) + lut_out_b * params.lut_mix;
                    }
                }
            }

            if (is_mono) {
                float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                r = luma; g = luma; b = luma;
            } else if (is_blue) {
                r = 0.0f; g = 0.0f;
            } else if (is_fc) {
                float rawLuma = (0.2126f * r_raw + 0.7152f * g_raw + 0.0722f * b_raw) * (1.0f / 255.0f);
                float lin = DecodeLogLuma(rawLuma, params.log_format_idx);
                float ev = (lin > 0.0001f ? std::log2(lin / 0.18f) : -10.0f);
                GetFalseColorRGB(ev, r, g, b);
            } else if (is_zebra) {
                float luma = (0.2126f * r + 0.7152f * g + 0.0722f * b);
                bool stripe = (((x + y) / 10) % 2 == 0);
                bool hit = false;
                if (params.zebra_mode == "skin") {
                    hit = (luma >= 0.65f && luma <= 0.75f);
                } else if (params.zebra_mode == "gray") {
                    hit = (luma >= 0.38f && luma <= 0.44f);
                } else {
                    hit = (luma >= 0.90f);
                }
                if (hit && stripe) {
                    r = 1.0f; g = 0.0f; b = 0.0f;
                }
            }

            dRow[off + 0] = (uint8_t)(std::max(0.0f, std::min(1.0f, b)) * 255.0f + 0.5f);
            dRow[off + 1] = (uint8_t)(std::max(0.0f, std::min(1.0f, g)) * 255.0f + 0.5f);
            dRow[off + 2] = (uint8_t)(std::max(0.0f, std::min(1.0f, r)) * 255.0f + 0.5f);
            dRow[off + 3] = 255;
        }
    }
}

// ─── Fast UDP JSON Parser ──────────────────────────────────────────────────

static void ParseJSONColorPayload(const std::string& json, ColorParams& p, std::string& out_new_lut_path) {
    auto get_float = [&](const std::string& key, float defaultVal) -> float {
        size_t pos = json.find("\"" + key + "\"");
        if (pos == std::string::npos) return defaultVal;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return defaultVal;
        try {
            return std::stof(json.substr(colon + 1));
        } catch (...) {
            return defaultVal;
        }
    };

    auto get_bool = [&](const std::string& key, bool defaultVal) -> bool {
        size_t pos = json.find("\"" + key + "\"");
        if (pos == std::string::npos) return defaultVal;
        size_t colon = json.find(":", pos);
        if (colon == std::string::npos) return defaultVal;
        size_t val_start = json.find_first_not_of(" \t\n\r", colon + 1);
        if (val_start != std::string::npos) {
            if (json.substr(val_start, 4) == "true") return true;
            if (json.substr(val_start, 5) == "false") return false;
        }
        return defaultVal;
    };

    auto get_string = [&](const std::string& key) -> std::string {
        size_t pos = json.find("\"" + key + "\"");
        if (pos == std::string::npos) return "";
        size_t q1 = json.find("\"", json.find(":", pos));
        if (q1 == std::string::npos) return "";
        size_t q2 = json.find("\"", q1 + 1);
        if (q2 == std::string::npos) return "";
        return json.substr(q1 + 1, q2 - q1 - 1);
    };

    auto get_vec3 = [&](const std::string& key, float arr[3]) {
        size_t pos = json.find("\"" + key + "\"");
        if (pos == std::string::npos) return;
        size_t b1 = json.find("[", pos);
        if (b1 == std::string::npos) return;
        size_t b2 = json.find("]", b1);
        if (b2 == std::string::npos) return;
        std::string inner = json.substr(b1 + 1, b2 - b1 - 1);
        std::stringstream ss(inner);
        std::string item;
        int idx = 0;
        while (std::getline(ss, item, ',') && idx < 3) {
            try { arr[idx++] = std::stof(item); } catch (...) {}
        }
    };

    if (json.find("\"exposure\"") != std::string::npos) p.exposure = get_float("exposure", p.exposure);
    if (json.find("\"contrast\"") != std::string::npos) p.contrast = get_float("contrast", p.contrast);
    if (json.find("\"pivot\"") != std::string::npos) p.pivot = get_float("pivot", p.pivot);
    if (json.find("\"temperature\"") != std::string::npos) p.temperature = get_float("temperature", p.temperature);
    if (json.find("\"tint\"") != std::string::npos) p.tint = get_float("tint", p.tint);
    if (json.find("\"highlights\"") != std::string::npos) p.highlights = get_float("highlights", p.highlights);
    if (json.find("\"shadows\"") != std::string::npos) p.shadows = get_float("shadows", p.shadows);
    if (json.find("\"cdl_saturation\"") != std::string::npos) p.saturation = get_float("cdl_saturation", p.saturation);
    if (json.find("\"lut_mix\"") != std::string::npos) p.lut_mix = get_float("lut_mix", p.lut_mix);

    get_vec3("cdl_slope", p.slope);
    get_vec3("cdl_offset", p.offset);
    get_vec3("cdl_power", p.power);

    if (json.find("\"view_mode\"") != std::string::npos) {
        std::string vm = get_string("view_mode");
        if (!vm.empty()) p.view_mode = vm;
    }
    if (json.find("\"bypass\"") != std::string::npos) p.bypass = get_bool("bypass", p.bypass);
    if (json.find("\"zebra_mode\"") != std::string::npos) {
        std::string zm = get_string("zebra_mode");
        if (!zm.empty()) p.zebra_mode = zm;
    }
    if (json.find("\"log_format\"") != std::string::npos) {
        std::string lf = get_string("log_format");
        if (lf == "arri_logc3") p.log_format_idx = 0;
        else if (lf == "arri_logc4") p.log_format_idx = 1;
        else if (lf == "red_log3g10") p.log_format_idx = 2;
        else if (lf == "sony_slog3") p.log_format_idx = 3;
        else if (lf == "bmd_gen5") p.log_format_idx = 4;
        else if (lf == "canon_clog2") p.log_format_idx = 5;
        else if (lf == "canon_clog3") p.log_format_idx = 6;
        else if (lf == "dji_dlog") p.log_format_idx = 7;
        else if (lf == "dji_dlog_m") p.log_format_idx = 8;
        else if (lf == "panasonic_vlog") p.log_format_idx = 9;
        else if (lf == "fuji_flog") p.log_format_idx = 10;
    }

    auto get_curve_pts = [&](const std::string& channel_name, std::vector<CurvePoint>& out_pts) {
        size_t pos = json.find("\"" + channel_name + "\"");
        if (pos == std::string::npos) return;
        size_t b1 = json.find("[", pos);
        if (b1 == std::string::npos) return;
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
        std::cout << "{\"error\": \"Desktop Video driver or DeckLinkAPI not found.\"}" << std::endl;
        return 1;
    }

    std::cout << "[" << std::endl;
    IDeckLink* deckLink = nullptr;
    int idx = 0;
    bool first = true;

    while (iterator->Next(&deckLink) == S_OK) {
        const char* modelNameStr = nullptr;
        const char* displayNameStr = nullptr;
        std::string modelName = "Unknown DeckLink", displayName = "DeckLink Device";

        if (deckLink->GetModelName(&modelNameStr) == S_OK && modelNameStr) {
            modelName = modelNameStr;
            free((void*)modelNameStr);
        }
        if (deckLink->GetDisplayName(&displayNameStr) == S_OK && displayNameStr) {
            displayName = displayNameStr;
            free((void*)displayNameStr);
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

// ─── RunStream (Scheduled Output with In-Memory Color Pipeline, Direct Decoder & WebSocket 8765) ───

static int RunStream(int targetDeviceIndex, const std::string& modeStr, bool noFlip = false, int udpPort = 9099, const std::string& initialVideoPath = "", double initialTime = 0.0) {
    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);
    signal(SIGHUP, signal_handler);
#ifdef SIGPIPE
    signal(SIGPIPE, SIG_IGN);
#endif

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

    // ─── Pre-allocate responsive low-latency 16-buffer pool (butter-smooth broadcast playback) ───
    constexpr int NUM_BUFFERS = 16;
    IDeckLinkMutableVideoFrame_v14_2_1* videoFrames[NUM_BUFFERS] = {nullptr};
    uint8_t* frameDataPtrs[NUM_BUFFERS] = {nullptr};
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

    // ─── WebSocket Telemetry & Transport (Lightweight JSON on port 8765) ───
    // Option B: raw pre-grade BGRA frames are downscaled to RGBA and streamed to the
    // GUI so the WebGL preview never has to seek the HTML5 <video> in native mode.
    std::mutex wsMutex;
    std::deque<std::string> wsFrameQueue;
    std::condition_variable wsCv;
    std::string lastPreviewPacket;            // last header+payload, replayed on request_frame / client-open
    constexpr int PREVIEW_MAX_DIM = 640;      // lower to 480 if WebKit GC pressure is high
    int previewW = 0, previewH = 0;
    std::vector<uint8_t> previewRGBA;
    SwsContext* previewSws = nullptr;
    std::mutex previewMutex;
    std::atomic<bool> wsSenderStop{false};
    std::atomic<int> wsClientCount{0};
    std::atomic<bool> isPlaying{false};
    std::atomic<double> playbackSpeed{1.0};
    std::atomic<double> mediaFrameAccumulator{0.0};
    std::atomic<double> reverseFrameAccumulator{0.0};
    double slotPts[NUM_BUFFERS] = {0.0};
    for (int i = 0; i < NUM_BUFFERS; ++i) slotPts[i] = (initialTime >= 0.0) ? initialTime : 0.0;
    std::atomic<double> markInTime{-1.0};
    std::atomic<double> markOutTime{-1.0};
    std::atomic<int64_t> lastFramePtsSentMs{-1};
    std::atomic<int64_t> lastTimeUpdateSentEpochMs{0};
    ix::WebSocketServer* pWsServer = nullptr;

    // Build a preview packet from a RAW, top-down BGRA frame (pre-grade), so the GUI can
    // apply its own grade exactly once (sending graded frames would double-grade).
    auto PrepareWsFrame = [&](int /*slot*/, const uint8_t* rawTopDownBGRA, double pts) {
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

        std::string pkt;
        pkt.resize(16);
        pkt[0] = 'L'; pkt[1] = 'F'; pkt[2] = 'P'; pkt[3] = 'V';
        pkt[4] = 1; pkt[5] = 0; pkt[6] = 0; pkt[7] = 0;   // version=1, fmt=RGBA, flags=0
        uint16_t w16 = (uint16_t)previewW, h16 = (uint16_t)previewH;
        std::memcpy(&pkt[8],  &w16, 2);
        std::memcpy(&pkt[10], &h16, 2);
        int32_t ptsMs = (int32_t)std::llround(pts * 1000.0);
        std::memcpy(&pkt[12], &ptsMs, 4);
        pkt.append(reinterpret_cast<const char*>(previewRGBA.data()), previewRGBA.size());

        {
            std::lock_guard<std::mutex> qlk(wsMutex);
            lastPreviewPacket = pkt;
            wsFrameQueue.clear();
            wsFrameQueue.push_back(std::move(pkt));
        }
        wsCv.notify_one();
    };

    // Re-broadcast the last prepared packet (used by request_frame and client-open).
    auto ReplayLastPreview = [&]() {
        std::lock_guard<std::mutex> qlk(wsMutex);
        if (lastPreviewPacket.empty()) return;
        wsFrameQueue.clear();
        wsFrameQueue.push_back(lastPreviewPacket);
        wsCv.notify_one();
    };

    std::function<void(int)> frameScheduledHandler = [&](int slot) {
        if (slot >= 0 && slot < NUM_BUFFERS) {

            if (isPlaying.load(std::memory_order_relaxed)) {
                // Hardware VSync Timeline Sync: Dispatch timeupdate JSON to GUI at smooth frame-accurate cadence
                if (pWsServer && wsClientCount.load(std::memory_order_relaxed) > 0) {
                    auto nowMs = std::chrono::duration_cast<std::chrono::milliseconds>(
                        std::chrono::steady_clock::now().time_since_epoch()
                    ).count();
                    int minIntervalMs = 15;
                    if (nowMs - lastTimeUpdateSentEpochMs.load(std::memory_order_relaxed) >= minIntervalMs) {
                        lastTimeUpdateSentEpochMs.store(nowMs, std::memory_order_relaxed);
                        double t = slotPts[slot];
                        int64_t ptsMs = (int64_t)(t * 1000.0);
                        if (ptsMs != lastFramePtsSentMs.load(std::memory_order_relaxed)) {
                            lastFramePtsSentMs.store(ptsMs, std::memory_order_relaxed);
                            std::string tuMsg = "{\"event\":\"timeupdate\",\"time\":" + std::to_string(t) + "}";
                            for (auto client : pWsServer->getClients()) {
                                if (client->getReadyState() == ix::ReadyState::Open) {
                                    client->sendUtf8Text(tuMsg);
                                }
                            }
                        }
                    }
                }
            }
        }
    };

    // ─── Thread-Safe FIFO Frame Queue with Hardware Ref-Counting ──────────
    std::mutex queueMutex;
    std::condition_variable queueCv;
    std::queue<int> readyQueue;       // slots containing freshly rendered frames ready to output
    bool isQueued[NUM_BUFFERS] = {false};
    bool isWriting[NUM_BUFFERS] = {false};
    int inFlight[NUM_BUFFERS] = {0};

    // Pre-roll: slot 0 is scheduled 4 times for instant startup
    inFlight[0] = 4;
    std::atomic<int>     displayedIndex{0}; // currently/most recently displayed slot (for hold/pause)
    std::atomic<bool>    callbackActive{true};
    std::atomic<int64_t> nextScheduleTime{0};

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

    auto hasFreeSlot = [&]() -> bool {
        for (int i = 0; i < NUM_BUFFERS; ++i) {
            if (inFlight[i] == 0 && !isQueued[i] && !isWriting[i]) return true;
        }
        return false;
    };

    auto drainReadyQueue = [&]() {
        while (!readyQueue.empty()) {
            int s = readyQueue.front();
            readyQueue.pop();
            if (s >= 0 && s < NUM_BUFFERS) {
                isQueued[s] = false;
            }
        }
    };

    std::atomic<int64_t> hardwarePlayoutTicks{0};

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
        std::function<void(int)>*            onFrameScheduled = nullptr;
        std::atomic<int64_t>*                hardwareTicks = nullptr;
        BMDTimeValue                         fd           = 0;
        BMDTimeScale                         ts           = 0;
        int                                  numBufs      = 0;

        HRESULT ScheduledFrameCompleted(IDeckLinkVideoFrame_v14_2_1* completedFrame,
                                         BMDOutputFrameCompletionResult) override {
            if (!active->load(std::memory_order_relaxed)) return S_OK;
            if (hardwareTicks) hardwareTicks->fetch_add(1, std::memory_order_relaxed);

            int slotToDisplay = -1;
            bool isNewSlot = false;
            int completedSlot = -1;

            {
                std::lock_guard<std::mutex> lock(*qMutex);

                // 1. Decrement in-flight count for completedFrame
                if (completedFrame) {
                    for (int i = 0; i < numBufs; ++i) {
                        if (frames[i] == completedFrame) {
                            completedSlot = i;
                            if (inFlightArr[i] > 0) inFlightArr[i]--;
                            break;
                        }
                    }
                } else if (!output) {
                    for (int i = 0; i < numBufs; ++i) inFlightArr[i] = 0;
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
                    isNewSlot = true;
                } else {
                    slotToDisplay = prevHeld;
                }

                // 3. Mark newly scheduled slot as in-flight
                if (output && slotToDisplay >= 0 && slotToDisplay < numBufs) {
                    inFlightArr[slotToDisplay]++;
                }
                qCv->notify_all();
            }

            // 4. Schedule next frame with hardware runway clamping (butter-smooth broadcast parity)
            if (slotToDisplay >= 0) {
                BMDTimeValue streamTime = 0;
                if (output->GetScheduledStreamTime(ts, &streamTime, nullptr) == S_OK) {
                    int64_t sTime = (int64_t)streamTime;
                    int64_t curNext = nextTime->load(std::memory_order_relaxed);
                    int64_t minRunway = sTime + (int64_t)fd;
                    int64_t maxRunway = sTime + 4 * (int64_t)fd;
                    if (curNext < minRunway || curNext > maxRunway) {
                        nextTime->store(sTime + 2 * (int64_t)fd, std::memory_order_relaxed);
                    }
                }
                int64_t t = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
                output->ScheduleVideoFrame(frames[slotToDisplay], (BMDTimeValue)t, fd, ts);

                // Hardware Clock Pacing: Dispatch frame to GUI WebSocket at exact DeckLink VSync tick!
                // Report the completedSlot (physically displayed on SDI) to eliminate hardware buffer lead!
                if (onFrameScheduled && *onFrameScheduled) {
                    int slotToReport = (completedSlot >= 0) ? completedSlot : slotToDisplay;
                    (*onFrameScheduled)(slotToReport);
                }
            }
            return S_OK;
        }

        std::atomic<bool> isRestartingPlayout{false};
        // M2: owned restart thread — a raw .detach() captures `this` (stack
        // ScheduledCallback) and can outlive RunStream. joinRestartThread()
        // runs at cleanup after callbackActive=false.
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
            if (!active->load(std::memory_order_relaxed)) return S_OK;
            if (isRestartingPlayout.exchange(true, std::memory_order_acq_rel)) {
                return S_OK;
            }
            std::cerr << "[DeckLink Engine] Warning: Scheduled playback stopped. Restarting scheduled playout..." << std::endl;
            std::thread prev;
            {
                std::lock_guard<std::mutex> lk(restartMx);
                prev = std::move(restartThread);
                restartThread = std::thread([this]() {
                    std::this_thread::sleep_for(std::chrono::milliseconds(20));
                    if (!active->load(std::memory_order_relaxed)) {
                        isRestartingPlayout.store(false, std::memory_order_release);
                        return;
                    }
                    int held = displayedIdx->load(std::memory_order_relaxed);
                    if (held < 0 || held >= numBufs) held = 0;
                    {
                        std::lock_guard<std::mutex> lock(*qMutex);
                        for (int i = 0; i < numBufs; ++i) inFlightArr[i] = 0;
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
            if (prev.joinable()) prev.join();
            return S_OK;
        }
        HRESULT QueryInterface(REFIID, void**) override { return E_NOINTERFACE; }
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
    callback.onFrameScheduled = &frameScheduledHandler;
    callback.hardwareTicks = &hardwarePlayoutTicks;

    deckLinkOutput->SetScheduledFrameCompletionCallback(&callback);

    // ─── Pre-roll (4 frames for rock-solid 160ms runway) ───────────────────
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
        targetDevice->Release();
        return 1;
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

    // Helper: Execute parallel grading on src -> dst
    auto RenderFrameParallel = [&](const uint8_t* srcBuf, uint8_t* dstBuf, const ColorParams& params) {
        std::lock_guard<std::mutex> renderLock(renderMutex);

        // M3: Hold lutMutex until the end of the render (port of the Windows UAF fix —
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

        // Fast-path: Identity / Bypass check skips expensive multithreaded float math entirely
        bool isIdentity = params.bypass || (
            params.view_mode == "bypass" ||
            (params.exposure == 0.0f && params.contrast == 1.0f && params.temperature == 0.0f &&
             params.tint == 0.0f && params.highlights == 0.0f && params.shadows == 0.0f &&
             params.slope[0] == 1.0f && params.slope[1] == 1.0f && params.slope[2] == 1.0f &&
             params.offset[0] == 0.0f && params.offset[1] == 0.0f && params.offset[2] == 0.0f &&
             params.power[0] == 1.0f && params.power[1] == 1.0f && params.power[2] == 1.0f &&
             params.saturation == 1.0f && params.curve_master.empty() && params.curve_r.empty() &&
             params.curve_g.empty() && params.curve_b.empty() && (lutSize == 0 || params.lut_mix == 0.0f) &&
             params.view_mode != "false_color" && params.view_mode != "zebra" &&
             params.view_mode != "mono" && params.view_mode != "blue_only")
        );

        if (isIdentity) {
            if (noFlip) {
                std::memcpy(dstBuf, srcBuf, width * height * 4);
            } else {
                const int rowBytes = width * 4;
                for (int y = 0; y < height; ++y) {
                    std::memcpy(dstBuf + y * rowBytes, srcBuf + (height - 1 - y) * rowBytes, rowBytes);
                }
            }
            return;
        }

        PrimaryLookupTables luts;
        BuildPrimaryTables(params, luts);

        const size_t totalThreads = workerPool.GetNumThreads();
        const int sliceHeight = height / (int)totalThreads;

        workerPool.RunParallel([&](size_t s, size_t count) {
            int start_y = (int)s * sliceHeight;
            int end_y = (s == count - 1) ? height : (int)(s + 1) * sliceHeight;
            ProcessFrameSlice(srcBuf, dstBuf, width, start_y, end_y, height, noFlip, params, luts, lutData, lutSize);
        });
    };

    // ─── Video Decoder Transport State (The Bridge 3.0) ───────────────────
    std::mutex decoderMutex;
    DecoderCache decoderCache(12);
    std::shared_ptr<VideoDecoder> activeDecoder = nullptr;
    RamFrameCache ramCache(600, frameSize, 6ULL << 30); // M4: 600-frame depth + 6GB byte cap (4K guard)

    std::vector<uint8_t> cmdRawBuf(frameSize, 0);
    std::atomic<uint64_t> playoutGeneration{0};
    std::atomic<int64_t> playStartHardwareTick{0};
    std::atomic<double> playStartMediaPts{0.0};
    std::atomic<bool> playTrackingActive{false};

    // Dedicated background thread for pre-filling ramCache with GOPs below current reverse position.
    // Epoch is a launch counter so each relaunch invalidates the previous thread; we always
    // JOIN (never detach) — detached threads capture & of RunStream locals and would UAF, and
    // an un-joined joinable std::thread at scope exit calls std::terminate.
    std::atomic<uint64_t> reversePreCacheGen{0};
    std::atomic<uint64_t> reversePreCacheEpoch{0};
    std::thread reversePreCacheThread;

    auto launchReversePreCache = [&](const std::string& filePath, double targetT,
                                     int outW, int outH, double fileFps,
                                     uint64_t curGen) {
        const uint64_t myEpoch =
            reversePreCacheEpoch.fetch_add(1, std::memory_order_acq_rel) + 1;
        reversePreCacheGen.store(curGen, std::memory_order_release);

        if (reversePreCacheThread.joinable())
            reversePreCacheThread.join(); // exits on epoch/gen mismatch

        reversePreCacheThread = std::thread([&, filePath, targetT, outW, outH, fileFps, curGen, myEpoch]() {
            auto stillValid = [&]() {
                return g_running &&
                       reversePreCacheEpoch.load(std::memory_order_acquire) == myEpoch &&
                       reversePreCacheGen.load(std::memory_order_acquire) == curGen &&
                       playoutGeneration.load(std::memory_order_acquire) == curGen;
            };
            auto bgDecoder = std::make_shared<VideoDecoder>();
            if (!bgDecoder->open(filePath, outW, outH)) return;

            std::vector<uint8_t> bgBuf(outW * outH * 4, 0);
            double segEnd = targetT;

            while (segEnd > 0.001) {
                if (!stillValid()) return;

                bgDecoder->seekKeyframeOnly(segEnd);

                if (!stillValid()) return;

                if (!bgDecoder->decodeNextFrame(bgBuf.data())) break;
                double gopStart = bgDecoder->current_pts_sec;

                {
                    int64_t kfIdx = (int64_t)std::round(gopStart * fileFps);
                    ramCache.put(filePath, kfIdx, gopStart, bgBuf.data());
                }

                while (true) {
                    if (!stillValid()) return;
                    if (!bgDecoder->decodeNextFrame(bgBuf.data())) break;
                    int64_t idx = (int64_t)std::round(bgDecoder->current_pts_sec * fileFps);
                    ramCache.put(filePath, idx, bgDecoder->current_pts_sec, bgBuf.data());
                    if (bgDecoder->current_pts_sec >= segEnd) break;
                }

                if (gopStart <= 0.001) break;
                if (gopStart >= segEnd) {
                    segEnd -= (1.0 / fileFps);
                } else {
                    segEnd = gopStart - (1.0 / fileFps);
                }
            }
        });
    };

    std::atomic<bool> isLooping{false};
    std::atomic<bool> shouldSeek{false};
    std::atomic<double> targetSeekTime{0.0};
    std::atomic<double> syncOffsetFrames{3.0}; // Default 3 frames playout pipeline lead compensation (~120ms at 25p). Active during playback only.
    // Frames of lead already baked into the decoder position by a seek (macOS parity: seek applies lead, 2b nudge applies the rest).
    std::atomic<double> currentAppliedOffsetFrames{0.0};
    std::atomic<bool> hasDecoderVideo{false};
    std::string activeVideoPath = initialVideoPath;

    std::condition_variable playbackCv;
    std::mutex playbackCvMutex;

    // Buffer for reading raw frames
    std::vector<uint8_t> rawVideoBuf(frameSize, 0);

    auto flushHardwareQueue = [&]() {
        std::lock_guard<std::mutex> lock(queueMutex);
        drainReadyQueue();
        queueCv.notify_all();
    };

    if (!activeVideoPath.empty()) {
        std::lock_guard<std::mutex> lk(decoderMutex);
        activeDecoder = decoderCache.getOrOpen(activeVideoPath, width, height);
        if (activeDecoder) {
            hasDecoderVideo.store(true, std::memory_order_release);
            if (initialTime > 0.0) {
                activeDecoder->seek(initialTime, nullptr);
            }
            if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                std::lock_guard<std::mutex> hlk(heldRawMutex);
                std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                hasHeldRawFrame.store(true, std::memory_order_release);
                for (int i = 0; i < NUM_BUFFERS; ++i) {
                    RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[i], currentParams);
                    slotPts[i] = activeDecoder->current_pts_sec;
                }
                lastFramePtsSentMs.store((int64_t)(activeDecoder->current_pts_sec * 1000.0), std::memory_order_relaxed);
                int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * activeDecoder->getFramerate());
                ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                std::cerr << "[DeckLink Engine Linux] Initial frame decoded and rendered to SDI output at t=" << initialTime << "s" << std::endl;
            }
        }
    }

    // ─── WebSocket Frame Server (GUI Integration) ──────────────────────────
    ix::initNetSystem();
    std::unique_ptr<ix::WebSocketServer> wsServer = std::make_unique<ix::WebSocketServer>(8765, "0.0.0.0");
    pWsServer = wsServer.get();

    auto BroadcastFrameToWS = [&](const uint8_t*, double playbackTime, int = 0) {
        if (pWsServer && wsClientCount.load(std::memory_order_relaxed) > 0) {
            std::string timeJson = "{\"event\":\"timeupdate\",\"time\":" + std::to_string(playbackTime) + "}";
            for (auto client : pWsServer->getClients()) {
                if (client->getReadyState() == ix::ReadyState::Open) {
                    client->sendText(timeJson);
                }
            }
        }
    };

    // ─── Unified JSON Command Handler (for both WebSocket and UDP) ─────────
    // H2: WS callback thread and udpThread both enter handleCommandJson concurrently.
    // Serialize command processing so compound updates never interleave from two sources.
    std::mutex commandMutex;

    auto handleCommandJson = [&](const std::string& jsonStr) {
        if (jsonStr.empty()) return;
        std::lock_guard<std::mutex> cmdLock(commandMutex);

        auto extract_string = [&](const std::string& key, const std::string& defVal = "") -> std::string {
            std::string pattern = "\"" + key + "\"";
            size_t pos = jsonStr.find(pattern);
            if (pos == std::string::npos) return defVal;
            size_t colon = jsonStr.find(":", pos + pattern.length());
            if (colon == std::string::npos) return defVal;
            size_t q1 = jsonStr.find("\"", colon);
            if (q1 == std::string::npos) return defVal;
            size_t q2 = jsonStr.find("\"", q1 + 1);
            if (q2 == std::string::npos) return defVal;
            return jsonStr.substr(q1 + 1, q2 - q1 - 1);
        };

        auto extract_double = [&](const std::string& key, double defVal = 0.0) -> double {
            std::string pattern = "\"" + key + "\"";
            size_t pos = jsonStr.find(pattern);
            if (pos == std::string::npos) return defVal;
            size_t colon = jsonStr.find(":", pos + pattern.length());
            if (colon == std::string::npos) return defVal;
            size_t start = jsonStr.find_first_not_of(" \t\r\n", colon + 1);
            if (start == std::string::npos) return defVal;
            try {
                return std::stod(jsonStr.substr(start));
            } catch (...) {
                return defVal;
            }
        };

        auto extract_bool = [&](const std::string& key, bool defVal = false) -> bool {
            std::string pattern = "\"" + key + "\"";
            size_t pos = jsonStr.find(pattern);
            if (pos == std::string::npos) return defVal;
            size_t colon = jsonStr.find(":", pos + pattern.length());
            if (colon == std::string::npos) return defVal;
            size_t start = jsonStr.find_first_not_of(" \t\r\n", colon + 1);
            if (start == std::string::npos) return defVal;
            if (jsonStr.compare(start, 4, "true") == 0) return true;
            if (jsonStr.compare(start, 5, "false") == 0) return false;
            return defVal;
        };

        if (jsonStr.find("\"action\":\"flush_pipe\"") != std::string::npos ||
            jsonStr.find("\"action\": \"flush_pipe\"") != std::string::npos) {
            flushHardwareQueue();
            return;
        }

        // Live Calibration Offset: "sync_offset_frames" (macOS parity: fallback 0.0 + clamp ±30)
        if (jsonStr.find("\"sync_offset_frames\"") != std::string::npos) {
            double offVal = extract_double("sync_offset_frames", 0.0);
            if (offVal < -30.0) offVal = -30.0;
            if (offVal > 30.0) offVal = 30.0;
            syncOffsetFrames.store(offVal, std::memory_order_release);
        }

        // Dynamic Video Path switching
        std::string newVPath = extract_string("video_path");
        if (!newVPath.empty() && newVPath != activeVideoPath) {
            std::lock_guard<std::mutex> lk(decoderMutex);
            auto dec = decoderCache.getOrOpen(newVPath, width, height);
            if (dec) {
                activeDecoder = dec;
                activeVideoPath = newVPath;
                hasDecoderVideo.store(true, std::memory_order_release);
                // New clip primed at its own position — no lead baked in yet (2b re-applies on play)
                currentAppliedOffsetFrames.store(0.0, std::memory_order_release);
                flushHardwareQueue();
                std::cerr << "[DeckLink Engine Linux] Switched video to: " << newVPath << std::endl;
            }
        }

        // 9. Sync & Calibration Actions (macOS parity: action:sync drift handler, decklink_output_engine.cpp :4591-4640)
        // Accepts both "action":"sync" (POST /api/decklink/sync phase-lock heartbeat, decklink_manager.py :1331)
        // and the legacy "action":"sync_time". Live playback drift correction:
        //   - reverse: steer reverseFrameAccumulator (macOS :4618-4623)
        //   - forward ahead: bounded micro-hold (<=0.8 frames) so the GUI master clock catches up
        //   - forward behind: bounded frame skip (macOS uses a mediaFrameAccumulator nudge at :4632,
        //     which has no hardware-clock equivalent in this queue-paced pipeline)
        //   - |drift| > 40 frames: deferred soft-seek through playout step 1 (Linux equivalent of the
        //     macOS inline seek at :4628; step 1 flushes the queue and re-anchors playTrackingActive)
        // Not ported: macOS trans_type heartbeat (no transition compositor on Linux) and the vestigial
        // masterSyncTime/hasMasterSync atomics (their consumer was reverted in 32391a9e).
        if (jsonStr.find("\"action\":\"sync\"") != std::string::npos ||
            jsonStr.find("\"action\": \"sync\"") != std::string::npos ||
            jsonStr.find("\"action\":\"sync_time\"") != std::string::npos ||
            jsonStr.find("\"action\": \"sync_time\"") != std::string::npos) {
            double syncT = extract_double("time", -1.0);
            std::string syncPath = extract_string("video_path");
            if (syncT >= 0.0 && isPlaying.load(std::memory_order_relaxed) &&
                (syncPath.empty() || syncPath == activeVideoPath)) {
                std::lock_guard<std::mutex> lk(decoderMutex);
                if (activeDecoder) {
                    double fFps = activeDecoder->getFramerate();
                    if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                    double curSpdVal = playbackSpeed.load(std::memory_order_relaxed);
                    bool isRevPlayout = (curSpdVal < 0.0);
                    // Lead applies to forward playout only (macOS :4611-4613)
                    double leadFrames = isRevPlayout ? 0.0 : syncOffsetFrames.load(std::memory_order_acquire);
                    double effectiveSyncT = syncT + leadFrames * (1.0 / fFps);
                    double driftFrames = (activeDecoder->current_pts_sec - effectiveSyncT) * fFps;
                    if (std::fabs(driftFrames) > 2.0) {
                        if (isRevPlayout) {
                            double nudge = std::max(-0.8, std::min(0.8, driftFrames * 0.15));
                            reverseFrameAccumulator.store(reverseFrameAccumulator.load(std::memory_order_relaxed) + nudge,
                                                          std::memory_order_relaxed);
                        } else if (std::fabs(driftFrames) > 40.0) {
                            // Lead is already baked into effectiveSyncT — record it as applied so the
                            // 2b nudge in the next loop iteration does not double-apply it.
                            targetSeekTime.store(effectiveSyncT, std::memory_order_release);
                            shouldSeek.store(true, std::memory_order_release);
                            currentAppliedOffsetFrames.store(leadFrames, std::memory_order_release);
                            flushHardwareQueue();
                            playbackCv.notify_all();
                            queueCv.notify_all();
                        } else if (driftFrames > 2.0) {
                            // Ahead: hold decode briefly (bounded 0.8 frames). Holding decoderMutex
                            // also pauses the playout loop; queued frames absorb the stall.
                            double holdSec = std::min(0.8, driftFrames * 0.15) / fFps;
                            std::this_thread::sleep_for(std::chrono::duration<double>(holdSec));
                        } else {
                            // Behind: skip frames to catch up (bounded 4 frames per sync message)
                            int skipFrames = (int)std::min(4.0, std::fabs(driftFrames) * 0.15);
                            for (int i = 0; i < skipFrames; ++i) {
                                if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) break;
                            }
                        }
                    }
                }
            }
            return;
        }

        // Loop setting
        if (jsonStr.find("\"loop\"") != std::string::npos) {
            bool loopVal = extract_bool("loop", isLooping.load(std::memory_order_relaxed));
            isLooping.store(loopVal, std::memory_order_release);
        }

        // Mark In / Mark Out bounds
        if (jsonStr.find("\"mark_in\"") != std::string::npos) {
            double mIn = extract_double("mark_in", -1.0);
            markInTime.store(mIn, std::memory_order_release);
        }
        if (jsonStr.find("\"mark_out\"") != std::string::npos) {
            double mOut = extract_double("mark_out", -1.0);
            markOutTime.store(mOut, std::memory_order_release);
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
                              jsonStr.find("\"cmd\": \"speed\"") != std::string::npos ||
                              jsonStr.find("\"action\":\"transport\"") != std::string::npos ||
                              jsonStr.find("\"action\": \"transport\"") != std::string::npos);

        double spd = extract_double("speed", 1.0);

        if (isSpeedAction) {
            double prevS = playbackSpeed.load(std::memory_order_relaxed);
            playbackSpeed.store(spd, std::memory_order_release);
            if (spd < 0.0 && activeDecoder) {
                // If transitioning from forward/pause to reverse, launch reverse pre-cache runway.
                // If already reversing (e.g. -1x -> -2x -> -4x), keep existing pre-cache runway alive!
                if (prevS >= 0.0) {
                    uint64_t curGen = playoutGeneration.fetch_add(1, std::memory_order_acq_rel) + 1;
                    double curT = activeDecoder->current_pts_sec;
                    launchReversePreCache(activeVideoPath, curT, width, height, activeDecoder->getFramerate(), curGen);
                }
            }
            return;
        }

        // Color Grading / LUT Updates
        bool hasColorUpdates = (jsonStr.find("\"lut_path\"") != std::string::npos ||
                                jsonStr.find("\"view_mode\"") != std::string::npos ||
                                jsonStr.find("\"exposure\"") != std::string::npos ||
                                jsonStr.find("\"contrast\"") != std::string::npos ||
                                jsonStr.find("\"temperature\"") != std::string::npos);
        if (hasColorUpdates) {
            ColorParams newParams;
            std::string newLutPath;
            {
                std::lock_guard<std::mutex> lock(paramsMutex);
                newParams = currentParams;
                newLutPath = currentParams.lut_path;
                ParseJSONColorPayload(jsonStr, newParams, newLutPath);
                currentParams = newParams;
            }
            if (jsonStr.find("\"lut_path\"") != std::string::npos && !newLutPath.empty()) {
                std::lock_guard<std::mutex> lock(lutMutex);
                currentLUT.load(newLutPath);
            }
        }

        double seekT = -1.0;
        if (jsonStr.find("\"time\"") != std::string::npos) {
            seekT = extract_double("time", -1.0);
        }
        if (seekT < 0.0 && jsonStr.find("\"frame\"") != std::string::npos) {
            double fNum = extract_double("frame", -1.0);
            if (fNum >= 0.0) {
                double fFps = 25.0;
                if (activeDecoder) fFps = activeDecoder->getFramerate();
                if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                seekT = fNum / fFps;
            }
        }

        if (isPlayAction) {
            // Seek/play lead (macOS parity :4306-4309): forward play targets syncOffsetFrames ahead of
            // the requested time so the frame reaches the output in phase with the GUI master clock.
            double leadOffsetSec = 0.0;
            if (seekT >= 0.0 && spd > 0.0) {
                std::lock_guard<std::mutex> dlk(decoderMutex);
                if (activeDecoder) {
                    double leadFps = activeDecoder->getFramerate();
                    if (leadFps <= 1.0 || std::isnan(leadFps)) leadFps = 25.0;
                    leadOffsetSec = syncOffsetFrames.load(std::memory_order_acquire) * (1.0 / leadFps);
                }
            }
            bool wasPlaying = isPlaying.load(std::memory_order_relaxed);
            double curSpd = playbackSpeed.load(std::memory_order_relaxed);
            playbackSpeed.store(spd, std::memory_order_release);
            isPlaying.store(true, std::memory_order_release);

            // Guard against redundant play commands (e.g. duplicate WebSocket + UDP signals) wiping pre-buffered runway
            // Compare against the lead-adjusted target so a repeated play+time after a lead seek stays redundant.
            bool isRedundant = wasPlaying && (std::abs(curSpd - spd) < 0.001) &&
                               (seekT < 0.0 || (activeDecoder && std::abs(seekT + leadOffsetSec - activeDecoder->current_pts_sec) < 0.2));

            if (!isRedundant) {
                playTrackingActive.store(false, std::memory_order_release);
                playoutGeneration.fetch_add(1, std::memory_order_acq_rel);
                mediaFrameAccumulator = 0.0;
                reverseFrameAccumulator = 0.0;

                double targetSeekPos = (seekT >= 0.0) ? std::max(0.0, seekT + leadOffsetSec)
                                                      : (activeDecoder ? activeDecoder->current_pts_sec : 0.0);
                if (seekT >= 0.0 || spd < 0.0) {
                    {
                        std::lock_guard<std::mutex> lock(wsMutex);
                        wsFrameQueue.clear();
                    }
                    flushHardwareQueue();

                    bool gotSeekFrame = false;
                    double actualPts = targetSeekPos;

                    {
                        std::lock_guard<std::mutex> dlk(decoderMutex);
                        if (activeDecoder) {
                            double fFps = activeDecoder->getFramerate();
                            if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                            bool isFastShuttle = (std::fabs(spd) >= 3.5);

                            if (isFastShuttle) {
                                activeDecoder->seekKeyframeOnly(targetSeekPos);
                                if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                                    gotSeekFrame = true;
                                    actualPts = targetSeekPos;
                                    activeDecoder->current_pts_sec = targetSeekPos;
                                }
                            } else if (spd < 0.0) {
                                // ─── Flame-Style Single-Pass Reverse Prime ───
                                // Seek directly to keyframe once, decode forward to targetSeekPos,
                                // caching EVERY intermediate frame into ramCache so reverse playout
                                // starts with 100% immediate cache hits!
                                activeDecoder->seekKeyframeOnly(targetSeekPos);
                                uint64_t curGen = playoutGeneration.load(std::memory_order_relaxed);
                                double firstGopKeyframePts = -1.0;
                                int framesCached = 0;
                                while (!shouldSeek.load(std::memory_order_relaxed) && curGen == playoutGeneration.load(std::memory_order_relaxed)) {
                                    if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) break;
                                    gotSeekFrame = true;
                                    if (firstGopKeyframePts < 0.0) {
                                        firstGopKeyframePts = activeDecoder->current_pts_sec;
                                    }
                                    int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * fFps);
                                    ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                                    framesCached++;
                                    if (activeDecoder->current_pts_sec >= targetSeekPos) break;
                                }

                                // If this GOP has fewer than 25 frames backward from targetSeekPos,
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

                                double cachedPts = targetSeekPos;
                                int64_t tIdx = (int64_t)std::round(targetSeekPos * fFps);
                                if (ramCache.getClosest(activeVideoPath, tIdx, 0, rawVideoBuf.data(), &cachedPts)) {
                                    actualPts = cachedPts;
                                    activeDecoder->current_pts_sec = cachedPts;
                                } else {
                                    actualPts = targetSeekPos;
                                    activeDecoder->current_pts_sec = targetSeekPos;
                                }

                                // Async: background thread fills earlier GOPs beyond what was primed
                                if (firstGopKeyframePts > 0.05) {
                                    double nextSegEnd = firstGopKeyframePts - (1.0 / fFps);
                                    launchReversePreCache(activeVideoPath, nextSegEnd, width, height, fFps, curGen);
                                }
                            } else {
                                activeDecoder->seek(targetSeekPos, nullptr);
                                if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                                    gotSeekFrame = true;
                                    actualPts = activeDecoder->current_pts_sec;
                                    double fFps = activeDecoder->getFramerate();
                                    if (fFps > 1.0 && !std::isnan(fFps)) {
                                        int64_t idx = (int64_t)std::round(actualPts * fFps);
                                        ramCache.put(activeVideoPath, idx, actualPts, rawVideoBuf.data());
                                    }
                                }
                            }
                        }
                    }

                    if (gotSeekFrame) {
                        {
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                            hasHeldRawFrame.store(true, std::memory_order_release);
                        }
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
                            RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                            slotPts[writeSlot] = actualPts;
                            PrepareWsFrame(writeSlot, rawVideoBuf.data(), actualPts);
                            displayedIndex.store(writeSlot, std::memory_order_release);
                            frameScheduledHandler(writeSlot);
                            {
                                std::lock_guard<std::mutex> qlk(queueMutex);
                                isWriting[writeSlot] = false;
                                isQueued[writeSlot] = true;
                                readyQueue.push(writeSlot);
                                queueCv.notify_all();
                            }
                        }
                    }

                    // Anchor playback clock to the decoded PTS so playback starts seamlessly
                    playStartHardwareTick.store(hardwarePlayoutTicks.load(std::memory_order_relaxed), std::memory_order_relaxed);
                    playStartMediaPts.store(actualPts, std::memory_order_relaxed);
                    playTrackingActive.store(true, std::memory_order_release);
                    if (seekT >= 0.0) {
                        // Position re-primed: record the lead baked into the seek target (0 when the
                        // seek ran without lead) so the 2b nudge never double-applies it (macOS :4574).
                        currentAppliedOffsetFrames.store(leadOffsetSec > 0.0 ? syncOffsetFrames.load(std::memory_order_acquire) : 0.0,
                                                          std::memory_order_release);
                    }
                }

                flushHardwareQueue();
            }
            playbackCv.notify_all();
            queueCv.notify_all();
            return;
        }

        if (isPauseAction) {
            playbackSpeed.store(0.0, std::memory_order_release);
            isPlaying.store(false, std::memory_order_release);
            playTrackingActive.store(false, std::memory_order_release);
            flushHardwareQueue();
            if (seekT >= 0.0) {
                // Synchronous pause+seek: decode inline instead of setting shouldSeek flag
                playoutGeneration.fetch_add(1, std::memory_order_acq_rel);
                mediaFrameAccumulator = 0.0;
                reverseFrameAccumulator = 0.0;
                // Paused seek targets seekT exactly (no lead) — nothing baked in yet
                currentAppliedOffsetFrames.store(0.0, std::memory_order_release);

                {
                    std::lock_guard<std::mutex> lock(wsMutex);
                    wsFrameQueue.clear();
                }

                bool gotSeekFrame = false;
                double actualPts = seekT;

                {
                    std::lock_guard<std::mutex> dlk(decoderMutex);
                    if (activeDecoder) {
                        activeDecoder->seek(seekT, nullptr);
                        if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                            gotSeekFrame = true;
                            actualPts = activeDecoder->current_pts_sec;
                            double fFps = activeDecoder->getFramerate();
                            if (fFps > 1.0 && !std::isnan(fFps)) {
                                int64_t idx = (int64_t)std::round(actualPts * fFps);
                                ramCache.put(activeVideoPath, idx, actualPts, rawVideoBuf.data());
                            }
                        }
                    }
                }

                if (gotSeekFrame) {
                    {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }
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
                        RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                        slotPts[writeSlot] = actualPts;
                        PrepareWsFrame(writeSlot, rawVideoBuf.data(), actualPts);
                        displayedIndex.store(writeSlot, std::memory_order_release);
                        frameScheduledHandler(writeSlot);
                        {
                            std::lock_guard<std::mutex> qlk(queueMutex);
                            isWriting[writeSlot] = false;
                            isQueued[writeSlot] = true;
                            readyQueue.push(writeSlot);
                            queueCv.notify_all();
                        }
                    }
                }

                if (wsServer) {
                    std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(actualPts) + "}";
                    for (auto client : wsServer->getClients()) {
                        if (client->getReadyState() == ix::ReadyState::Open) {
                            client->sendUtf8Text(ackMsg);
                        }
                    }
                }
            }
            playbackCv.notify_all();
            queueCv.notify_all();
            return;
        }

        if (isSeekAction && seekT >= 0.0) {
            playbackSpeed.store(0.0, std::memory_order_release);
            isPlaying.store(false, std::memory_order_release);
            shouldSeek.store(false, std::memory_order_release);
            playTrackingActive.store(false, std::memory_order_release);

            playoutGeneration.fetch_add(1, std::memory_order_acq_rel);
            mediaFrameAccumulator = 0.0;
            reverseFrameAccumulator = 0.0;
            // Scrub seek targets seekT exactly (no lead) — nothing baked in yet
            currentAppliedOffsetFrames.store(0.0, std::memory_order_release);

            {
                std::lock_guard<std::mutex> lock(wsMutex);
                wsFrameQueue.clear();
            }

            flushHardwareQueue();

            bool gotSeekFrame = false;
            double actualPts = seekT;

            {
                std::lock_guard<std::mutex> dlk(decoderMutex);
                if (activeDecoder) {
                    double fileFps = activeDecoder->getFramerate();
                    if (fileFps <= 1.0 || std::isnan(fileFps)) fileFps = 25.0;

                    activeDecoder->seek(seekT, nullptr);

                    if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                        gotSeekFrame = true;
                        actualPts = activeDecoder->current_pts_sec;
                        int64_t targetFrameIdx = (int64_t)std::round(activeDecoder->current_pts_sec * fileFps);
                        ramCache.put(activeVideoPath, targetFrameIdx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                    }
                }
            }

            if (gotSeekFrame) {
                {
                    std::lock_guard<std::mutex> hlk(heldRawMutex);
                    std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                    hasHeldRawFrame.store(true, std::memory_order_release);
                }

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
                    RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                    slotPts[writeSlot] = actualPts;

                    PrepareWsFrame(writeSlot, rawVideoBuf.data(), actualPts);
                    displayedIndex.store(writeSlot, std::memory_order_release);
                    frameScheduledHandler(writeSlot);

                    {
                        std::lock_guard<std::mutex> qlk(queueMutex);
                        isWriting[writeSlot] = false;
                        isQueued[writeSlot] = true;
                        readyQueue.push(writeSlot);
                        queueCv.notify_all();
                    }
                }
            }

            if (wsServer) {
                std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(actualPts) + "}";
                for (auto client : wsServer->getClients()) {
                    if (client->getReadyState() == ix::ReadyState::Open) {
                        client->sendUtf8Text(ackMsg);
                    }
                }
            }
            playbackCv.notify_all();
            queueCv.notify_all();
            return;
        }

        if (isReqFrame) {
            int held = displayedIndex.load(std::memory_order_relaxed);
            if (held < 0 || held >= NUM_BUFFERS) held = 0;
            if (frameDataPtrs[held]) {
                ReplayLastPreview();
            }
            return;
        }

        // Re-render instant frame if stream is PAUSED and color grading changed
        if (!isPlaying.load(std::memory_order_acquire) && hasHeldRawFrame.load(std::memory_order_acquire)) {
            int writeSlot = -1;
            {
                std::unique_lock<std::mutex> lock(queueMutex);
                int held = displayedIndex.load(std::memory_order_relaxed);
                if (held >= 0 && held < NUM_BUFFERS) writeSlot = held;
            }
            if (writeSlot >= 0) {
                ColorParams actParams;
                {
                    std::lock_guard<std::mutex> lk(paramsMutex);
                    actParams = currentParams;
                }
                {
                    std::lock_guard<std::mutex> lk(heldRawMutex);
                    RenderFrameParallel(heldRawFrame.data(), frameDataPtrs[writeSlot], actParams);
                }
                double pts = activeDecoder ? activeDecoder->current_pts_sec : 0.0;
                PrepareWsFrame(writeSlot, heldRawFrame.data(), pts);
                frameScheduledHandler(writeSlot);
            }
        }
    };

    wsServer->setOnClientMessageCallback([&](std::shared_ptr<ix::ConnectionState>, ix::WebSocket& clientWs, const ix::WebSocketMessagePtr& msg) {
        if (msg->type == ix::WebSocketMessageType::Open) {
            wsClientCount.fetch_add(1, std::memory_order_relaxed);
            std::cout << "[DeckLink Engine] WebSocket GUI Client connected on 8765." << std::endl;
            double curTime = 0.0;
            int held = 0;
            {
                // H2: snapshot under commandMutex so Open cannot tear-read while a command mutates state
                std::lock_guard<std::mutex> cmdLock(commandMutex);
                held = displayedIndex.load(std::memory_order_relaxed);
                if (held < 0 || held >= NUM_BUFFERS) held = 0;
                curTime = slotPts[held];
                if (curTime <= 0.0 && activeDecoder) curTime = activeDecoder->current_pts_sec;
            }
            std::string initStream = "{\"event\":\"timeupdate\",\"type\":\"timeupdate\",\"time\":" + std::to_string(curTime) + "}";
            clientWs.sendUtf8Text(initStream);
            if (frameDataPtrs[held]) {
                ReplayLastPreview();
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
        std::cout << "[DeckLink Engine] WebSocket Frame Server started on ws://0.0.0.0:8765" << std::endl;
    }

    // ─── Option B: dedicated frame sender thread (latest-only, drop-to-latest) ───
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
                        client->sendBinary(pkt);
                    }
                }
            }
        }
    });

    struct WsSenderGuard {
        std::thread& t;
        std::atomic<bool>& stop;
        std::condition_variable& cv;
        SwsContext*& sws;
        ~WsSenderGuard() {
            stop.store(true, std::memory_order_release);
            cv.notify_all();
            if (t.joinable()) t.join();
            if (sws) { sws_freeContext(sws); sws = nullptr; }
        }
    } wsSenderGuard{wsSenderThread, wsSenderStop, wsCv, previewSws};

    // ─── UDP IPC Listener Thread ───────────────────────────────────────────
    int udpSock = socket(AF_INET, SOCK_DGRAM, 0);
    if (udpSock >= 0) {
        int opt = 1;
        setsockopt(udpSock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

        // 4MB UDP Receive Buffer to prevent packet dropping during rapid timeline scrubbing & JKL shuttle
        int rcvBuf = 4 * 1024 * 1024;
        setsockopt(udpSock, SOL_SOCKET, SO_RCVBUF, &rcvBuf, sizeof(rcvBuf));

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
            tv.tv_usec = 50000;
            setsockopt(udpSock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        }
    }

    std::atomic<bool> flushPipeRequested{false};
    std::atomic<bool> isStreamIngesting{false};

    std::thread udpThread([&]() {
        if (udpSock < 0) return;
        char rxBuf[8192];

        while (g_running) {
            ssize_t n = recvfrom(udpSock, rxBuf, sizeof(rxBuf) - 1, 0, nullptr, nullptr);
            if (n > 0) {
                rxBuf[n] = '\0';
                std::string jsonStr(rxBuf);

                // Drain and coalesce rapid seek requests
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
                            recvfrom(udpSock, peekBuf, sizeof(peekBuf) - 1, MSG_DONTWAIT, nullptr, nullptr);
                            jsonStr = std::move(peekStr);
                        } else {
                            break;
                        }
                    }
                }

                handleCommandJson(jsonStr);
            }
        }
        close(udpSock);
    });

    // Unix Domain Socket Ingest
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
    std::cerr << "[DeckLink Engine Linux] Scheduled SDI Output ACTIVE — The Bridge 3.0 (Native FFmpeg C API + RAM Cache + WS 8765 + UDP Port "
              << udpPort << ") | Device " << targetDeviceIndex << " (" << modeStr << " " << width << "x" << height << ")" << std::endl;

    // ─── Dedicated Thread for Direct C++ Video Playback (Hardware-Queue Backpressure Paced) ───
    std::thread videoPlaybackThread([&]() {
        while (g_running) {
            // 1. Check if seeking requested (Coalesce rapid scrub inputs so decoder never lags behind cursor)
            if (shouldSeek.exchange(false, std::memory_order_acq_rel)) {
                double sTime = targetSeekTime.load(std::memory_order_acquire);
                while (shouldSeek.exchange(false, std::memory_order_acq_rel)) {
                    sTime = targetSeekTime.load(std::memory_order_acquire);
                }

                uint64_t curGen = playoutGeneration.fetch_add(1, std::memory_order_acq_rel) + 1;
                mediaFrameAccumulator.store(0.0);
                reverseFrameAccumulator.store(0.0);
                playTrackingActive.store(false, std::memory_order_release);

                std::lock_guard<std::mutex> lk(decoderMutex);
                if (hasDecoderVideo.load(std::memory_order_acquire) && activeDecoder) {
                    double fileFps = activeDecoder->getFramerate();
                    if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) fileFps = 25.0;
                    double curSpd = playbackSpeed.load(std::memory_order_relaxed);
                    bool isFastShuttle = (std::fabs(curSpd) >= 3.5);
                    bool gotSeekFrame = false;

                    if (isFastShuttle) {
                        activeDecoder->seekKeyframeOnly(sTime);
                        if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                            gotSeekFrame = true;
                        }
                        activeDecoder->current_pts_sec = sTime;
                    } else if (curSpd < 0.0) {
                        // Reverse prime: decode forward to sTime and populate ramCache
                        activeDecoder->seekKeyframeOnly(sTime);
                        double firstGopKeyframePts = -1.0;
                        int framesCached = 0;
                        while (!shouldSeek.load(std::memory_order_relaxed) && curGen == playoutGeneration.load(std::memory_order_relaxed)) {
                            if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) break;
                            gotSeekFrame = true;
                            if (firstGopKeyframePts < 0.0) firstGopKeyframePts = activeDecoder->current_pts_sec;
                            int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * fileFps);
                            ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                            framesCached++;
                            if (activeDecoder->current_pts_sec >= sTime) break;
                        }

                        double cachedPts = sTime;
                        int64_t tIdx = (int64_t)std::round(sTime * fileFps);
                        if (ramCache.getClosest(activeVideoPath, tIdx, 0, rawVideoBuf.data(), &cachedPts)) {
                            activeDecoder->current_pts_sec = cachedPts;
                        } else {
                            activeDecoder->current_pts_sec = sTime;
                        }

                        if (firstGopKeyframePts > 0.05) {
                            double nextSegEnd = firstGopKeyframePts - (1.0 / fileFps);
                            launchReversePreCache(activeVideoPath, nextSegEnd, width, height, fileFps, curGen);
                        }
                    } else {
                        // Forward or paused seek: instantaneous in-memory seek
                        activeDecoder->seek(sTime, &shouldSeek);
                        if (!shouldSeek.load(std::memory_order_relaxed)) {
                            if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                                gotSeekFrame = true;
                                int64_t idx = (int64_t)std::round(activeDecoder->current_pts_sec * fileFps);
                                ramCache.put(activeVideoPath, idx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                            }
                        }
                    }

                    if (gotSeekFrame) {
                        {
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                            hasHeldRawFrame.store(true, std::memory_order_release);
                        }

                        int writeSlot = -1;
                        {
                            std::lock_guard<std::mutex> lock(queueMutex);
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
                                std::lock_guard<std::mutex> lock(wsMutex);
                                wsFrameQueue.clear();
                            }

                            PrepareWsFrame(writeSlot, rawVideoBuf.data(), activeDecoder->current_pts_sec);
                            displayedIndex.store(writeSlot, std::memory_order_release);
                            frameScheduledHandler(writeSlot);

                            if (wsServer) {
                                std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(activeDecoder->current_pts_sec) + "}";
                                for (auto client : wsServer->getClients()) {
                                    if (client->getReadyState() == ix::ReadyState::Open) {
                                        client->sendUtf8Text(ackMsg);
                                    }
                                }
                            }

                            {
                                std::lock_guard<std::mutex> qlk(queueMutex);
                                isWriting[writeSlot] = false;
                                isQueued[writeSlot] = true;
                                readyQueue.push(writeSlot);
                                queueCv.notify_all();
                            }
                        } else {
                            if (wsServer) {
                                std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(activeDecoder->current_pts_sec) + "}";
                                for (auto client : wsServer->getClients()) {
                                    if (client->getReadyState() == ix::ReadyState::Open) {
                                        client->sendUtf8Text(ackMsg);
                                    }
                                }
                            }
                        }
                    } else {
                        if (wsServer) {
                            std::string ackMsg = "{\"event\":\"seek_ack\",\"type\":\"seek_ack\",\"time\":" + std::to_string(sTime) + "}";
                            for (auto client : wsServer->getClients()) {
                                if (client->getReadyState() == ix::ReadyState::Open) {
                                    client->sendUtf8Text(ackMsg);
                                }
                            }
                        }
                    }
                }
            }

            // 2. Wait when paused or idle
            if (!isPlaying.load(std::memory_order_acquire) || !hasDecoderVideo.load(std::memory_order_acquire)) {
                mediaFrameAccumulator.store(0.0);
                reverseFrameAccumulator.store(0.0);
                playTrackingActive.store(false, std::memory_order_release);
                std::unique_lock<std::mutex> lk(playbackCvMutex);
                playbackCv.wait_for(lk, std::chrono::milliseconds(20), [&]() {
                    return !g_running || isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                });
                continue;
            }

            // 2b. Live Dynamic Frame Nudge when the SYNC slider is adjusted during active playback
            // (macOS parity: decklink_output_engine.cpp :5124-5144). Advances/discards up to 4 frames
            // per iteration so the baked-in lead converges on syncOffsetFrames without a hard seek.
            {
                double targetOffset = syncOffsetFrames.load(std::memory_order_acquire);
                double appliedOffset = currentAppliedOffsetFrames.load(std::memory_order_relaxed);
                double delta = targetOffset - appliedOffset;
                if (delta >= 1.0) {
                    int advanceCount = std::min(4, (int)delta);
                    {
                        std::lock_guard<std::mutex> lk(decoderMutex);
                        if (activeDecoder) {
                            for (int i = 0; i < advanceCount; ++i) {
                                if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) break;
                            }
                        }
                    }
                    currentAppliedOffsetFrames.store(appliedOffset + (double)advanceCount, std::memory_order_relaxed);
                } else if (delta <= -1.0) {
                    // Negative delta: hardware is behind GUI — skip waiting, hardware will catch up
                    // by consuming backpressure frames immediately.
                    int delayCount = std::min(4, (int)(-delta));
                    currentAppliedOffsetFrames.store(appliedOffset - (double)delayCount, std::memory_order_relaxed);
                }
            }

            // 3. Hardware Backpressure Pacing: wait if readyQueue has >= 8 frames or no free slots
            {
                std::unique_lock<std::mutex> lock(queueMutex);
                queueCv.wait(lock, [&]() {
                    return !g_running || (hasFreeSlot() && readyQueue.size() < 8) || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                });
            }
            if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed)) continue;

            // 4. Decode Next Video Frame into rawVideoBuf
            bool gotFrame = false;
            double framePts = 0.0;
            double fileFps = 25.0;
            double outputFps = (double)timeScale / (double)frameDuration;
            if (outputFps <= 1.0 || std::isnan(outputFps)) outputFps = 25.0;
            double curSpd = playbackSpeed.load(std::memory_order_relaxed);
            if (std::abs(curSpd) < 0.001) curSpd = 1.0;

            {
                std::lock_guard<std::mutex> lk(decoderMutex);
                if (!activeDecoder) continue;

                fileFps = activeDecoder->getFramerate();
                if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) {
                    fileFps = outputFps;
                }

                bool isFastShuttle = (std::fabs(curSpd) >= 3.5);

                if (isFastShuttle) {
                    // ─── Broadcast I-Frame Fast Shuttle Playout (±4x, ±8x) ───
                    reverseFrameAccumulator.store(0.0);
                    mediaFrameAccumulator.store(0.0);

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
                    // ─── Flame-Style RAM Cache Reverse Playout (J key) ───
                    double rAcc = reverseFrameAccumulator.load(std::memory_order_relaxed);
                    rAcc += (fileFps / outputFps) * (-curSpd);
                    if (rAcc >= 1.0) {
                        int steps = (int)rAcc;
                        rAcc -= (double)steps;
                        reverseFrameAccumulator.store(rAcc, std::memory_order_relaxed);

                        double targetT = activeDecoder->current_pts_sec - (steps / fileFps);
                        if (targetT < 0.0) targetT = 0.0;

                        double effectiveMarkIn = markInTime.load(std::memory_order_relaxed);
                        double effectiveMarkOut = markOutTime.load(std::memory_order_relaxed);
                        if (effectiveMarkIn < 0.0) effectiveMarkIn = 0.0;
                        if (effectiveMarkOut <= 0.0 && activeDecoder->duration_sec > 0.0) {
                            effectiveMarkOut = activeDecoder->duration_sec;
                        }

                        // Reverse Mark In / Boundary Loop Check
                        if (targetT <= (effectiveMarkIn + (0.5 / fileFps))) {
                            if (isLooping.load(std::memory_order_relaxed)) {
                                double loopTarget = (effectiveMarkOut > 0.0) ? (effectiveMarkOut - (1.0 / fileFps)) : (activeDecoder->duration_sec - (1.0 / fileFps));
                                if (loopTarget < 0.0) loopTarget = 0.0;
                                targetT = loopTarget;

                                // Prime cache at the loop target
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
                                activeDecoder->current_pts_sec = targetT;
                                uint64_t curGen = playoutGeneration.fetch_add(1, std::memory_order_acq_rel) + 1;
                                launchReversePreCache(activeVideoPath, targetT, width, height, fileFps, curGen);
                            } else {
                                isPlaying.store(false, std::memory_order_release);
                                if (pWsServer) {
                                    std::string endMsg = "{\"event\":\"ended\",\"time\":" + std::to_string(effectiveMarkIn) + "}";
                                    for (auto client : pWsServer->getClients()) {
                                        if (client->getReadyState() == ix::ReadyState::Open) {
                                            client->sendUtf8Text(endMsg);
                                        }
                                    }
                                }
                                gotFrame = false;
                            }
                        }

                        if (!gotFrame && isPlaying.load(std::memory_order_relaxed)) {
                            int64_t targetFrameIdx = (int64_t)std::round(targetT * fileFps);
                            double cachedPts = targetT;

                            // 1. Try RAM Cache
                            if (ramCache.getClosest(activeVideoPath, targetFrameIdx, 1, rawVideoBuf.data(), &cachedPts, nullptr, false)) {
                                activeDecoder->current_pts_sec = cachedPts;
                                gotFrame = true;
                            } else {
                                // 2. Brief 8ms wait for background pre-cache thread
                                for (int retry = 0; retry < 4; ++retry) {
                                    std::this_thread::sleep_for(std::chrono::milliseconds(2));
                                    if (ramCache.getClosest(activeVideoPath, targetFrameIdx, 1, rawVideoBuf.data(), &cachedPts, nullptr, false)) {
                                        activeDecoder->current_pts_sec = cachedPts;
                                        gotFrame = true;
                                        break;
                                    }
                                }

                                // 3. Self-Healing Inline GOP Decode Fallback:
                                // If RAM Cache missed, decode from keyframe to targetT synchronously!
                                // Caches every intermediate frame so all remaining frames in this GOP are instant hits.
                                if (!gotFrame) {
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
                                        if (hasHeldRawFrame.load(std::memory_order_acquire)) {
                                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                                            std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                                        }
                                        gotFrame = true;
                                    }
                                }
                            }
                        }
                    } else {
                        reverseFrameAccumulator.store(rAcc, std::memory_order_relaxed);
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                        gotFrame = true;
                    }
                } else {
                    // ─── Real-Time Broadcast Timeline-Conformed Forward Decoding (1.0x, 2.0x) ───
                    if (!playTrackingActive.load(std::memory_order_relaxed)) {
                        playStartHardwareTick.store(hardwarePlayoutTicks.load(std::memory_order_relaxed), std::memory_order_relaxed);
                        playStartMediaPts.store(activeDecoder->current_pts_sec, std::memory_order_relaxed);
                        playTrackingActive.store(true, std::memory_order_release);
                    }

                    int64_t curHwTick = hardwarePlayoutTicks.load(std::memory_order_relaxed);
                    int64_t elapsedHwTicks = curHwTick - playStartHardwareTick.load(std::memory_order_relaxed);
                    if (elapsedHwTicks < 0) elapsedHwTicks = 0;
                    // Use fileFps (source rate) instead of outputFps (hardware rate) for clock equation.
                    // When BRAW is 23.976fps but DeckLink mode is 1080p24 (24.0Hz), using outputFps
                    // causes the target to advance too fast, leading to periodic frame-skip stutters.
                    // Using fileFps ensures target PTS matches source decode rate; DeckLink hardware
                    // handles frame repetition/skip for the rate conversion transparently.
                    double clockFps = (std::fabs(fileFps - outputFps) > 0.01) ? fileFps : outputFps;
                    double targetMediaPts = playStartMediaPts.load(std::memory_order_relaxed) + ((double)elapsedHwTicks / clockFps) * curSpd;

                    // Clock-lock catchup: if decoder has fallen behind the hardware playout tick (underflow)
                    double ptsLag = targetMediaPts - activeDecoder->current_pts_sec;
                    if (ptsLag > (1.5 / fileFps)) {
                        int lagFrames = (int)(ptsLag * fileFps);
                        if (lagFrames > 1 && lagFrames < (int)(fileFps * 2.0)) {
                            // Fast catch-up: step decoder forward without executing expensive color grading
                            for (int skip = 0; skip < lagFrames - 1; ++skip) {
                                if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) break;
                            }
                        } else if (lagFrames >= (int)(fileFps * 2.0)) {
                            // Large stall/gap: re-anchor master clock to current PTS
                            playStartHardwareTick.store(curHwTick, std::memory_order_relaxed);
                            playStartMediaPts.store(activeDecoder->current_pts_sec, std::memory_order_relaxed);
                        }
                    }

                    double effectiveMarkIn = markInTime.load(std::memory_order_relaxed);
                    double effectiveMarkOut = markOutTime.load(std::memory_order_relaxed);
                    if (effectiveMarkIn < 0.0) effectiveMarkIn = 0.0;

                    // Forward Mark Out boundary check
                    if (effectiveMarkOut > 0.0 && activeDecoder->current_pts_sec >= (effectiveMarkOut - (0.5 / fileFps))) {
                        if (isLooping.load(std::memory_order_relaxed)) {
                            activeDecoder->seek(effectiveMarkIn);
                            playStartHardwareTick.store(hardwarePlayoutTicks.load(std::memory_order_relaxed), std::memory_order_relaxed);
                            playStartMediaPts.store(effectiveMarkIn, std::memory_order_relaxed);
                            gotFrame = activeDecoder->decodeNextFrame(rawVideoBuf.data());
                        } else {
                            isPlaying.store(false, std::memory_order_release);
                            if (pWsServer) {
                                std::string endMsg = "{\"event\":\"ended\",\"time\":" + std::to_string(activeDecoder->current_pts_sec) + "}";
                                for (auto client : pWsServer->getClients()) {
                                    if (client->getReadyState() == ix::ReadyState::Open) {
                                        client->sendUtf8Text(endMsg);
                                    }
                                }
                            }
                            gotFrame = false;
                        }
                    } else if (!activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                        if (isLooping.load(std::memory_order_relaxed)) {
                            activeDecoder->seek(effectiveMarkIn);
                            playStartHardwareTick.store(hardwarePlayoutTicks.load(std::memory_order_relaxed), std::memory_order_relaxed);
                            playStartMediaPts.store(effectiveMarkIn, std::memory_order_relaxed);
                            gotFrame = activeDecoder->decodeNextFrame(rawVideoBuf.data());
                        } else {
                            isPlaying.store(false, std::memory_order_release);
                            if (pWsServer) {
                                std::string endMsg = "{\"event\":\"ended\",\"time\":" + std::to_string(activeDecoder->current_pts_sec) + "}";
                                for (auto client : pWsServer->getClients()) {
                                    if (client->getReadyState() == ix::ReadyState::Open) {
                                        client->sendUtf8Text(endMsg);
                                    }
                                }
                            }
                            gotFrame = false;
                        }
                    } else {
                        gotFrame = true;
                    }

                    if (!gotFrame && hasHeldRawFrame.load(std::memory_order_acquire)) {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(rawVideoBuf.data(), heldRawFrame.data(), frameSize);
                        gotFrame = true;
                    }

                    if (gotFrame) {
                        int64_t cIdx = (int64_t)std::round(activeDecoder->current_pts_sec * fileFps);
                        ramCache.put(activeVideoPath, cIdx, activeDecoder->current_pts_sec, rawVideoBuf.data());
                    }
                }
                framePts = activeDecoder->current_pts_sec;
            }

            // 5. Post-decode rendering and queuing
            if (gotFrame) {
                {
                    std::lock_guard<std::mutex> hlk(heldRawMutex);
                    std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                    hasHeldRawFrame.store(true, std::memory_order_release);
                }

                int writeSlot = -1;
                {
                    std::lock_guard<std::mutex> lock(queueMutex);
                    writeSlot = acquireFreeSlot();
                }

                if (writeSlot >= 0) {
                    ColorParams activeParams;
                    {
                        std::lock_guard<std::mutex> plk(paramsMutex);
                        activeParams = currentParams;
                    }

                    RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                    slotPts[writeSlot] = framePts;

                    // Prepare binary frame in buffer for WebSocket broadcast (dispatched by onFrameScheduled at exact SDI hardware VSync)
                    PrepareWsFrame(writeSlot, rawVideoBuf.data(), framePts);

                    {
                        std::lock_guard<std::mutex> lock(queueMutex);
                        isWriting[writeSlot] = false;
                        isQueued[writeSlot] = true;
                        readyQueue.push(writeSlot);
                        queueCv.notify_all();
                    }
                }
            } else {
                // EOF reached
                if (isLooping.load(std::memory_order_acquire)) {
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    if (activeDecoder) {
                        double loopT = (curSpd < 0.0 && activeDecoder->duration_sec > 0.0) ? activeDecoder->duration_sec : 0.0;
                        activeDecoder->seek(loopT, nullptr);
                        mediaFrameAccumulator.store(0.0);
                        reverseFrameAccumulator.store(0.0);
                        if (activeDecoder->decodeNextFrame(rawVideoBuf.data())) {
                            int writeSlot = -1;
                            {
                                std::lock_guard<std::mutex> lock(queueMutex);
                                writeSlot = acquireFreeSlot();
                            }
                            if (writeSlot >= 0) {
                                ColorParams activeParams;
                                {
                                    std::lock_guard<std::mutex> plk(paramsMutex);
                                    activeParams = currentParams;
                                }
                                RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                                slotPts[writeSlot] = activeDecoder->current_pts_sec;

                                // Prepare binary frame in buffer for WebSocket broadcast (dispatched by onFrameScheduled at exact SDI hardware VSync)
                                PrepareWsFrame(writeSlot, rawVideoBuf.data(), activeDecoder->current_pts_sec);

                                {
                                    std::lock_guard<std::mutex> lock(queueMutex);
                                    isWriting[writeSlot] = false;
                                    isQueued[writeSlot] = true;
                                    readyQueue.push(writeSlot);
                                    queueCv.notify_all();
                                }
                            }
                        }
                    }
                } else {
                    // M5: never stop reverse silently — match Windows REVERSE STOPPED.
                    if (curSpd < 0.0) {
                        std::cerr << "[DeckLink Engine] REVERSE STOPPED: hit start of clip (t="
                                  << framePts << ", speed=" << curSpd << ")" << std::endl;
                    }
                    isPlaying.store(false, std::memory_order_release);
                    mediaFrameAccumulator.store(0.0);
                    reverseFrameAccumulator.store(0.0);
                    if (wsServer) {
                        std::string endedMsg = "{\"event\":\"ended\"}";
                        for (auto client : wsServer->getClients()) {
                            if (client->getReadyState() == ix::ReadyState::Open) {
                                client->sendUtf8Text(endedMsg);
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
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            continue;
        }

        isStreamIngesting.store(true, std::memory_order_release);
        while (g_running) {
            size_t bytesRead = 0;
            bool streamEnded = false;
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
            if (writeSlot < 0) continue;

            ColorParams activeParams;
            {
                std::lock_guard<std::mutex> lock(paramsMutex);
                activeParams = currentParams;
            }

            RenderFrameParallel(rawReadBuf.data(), frameDataPtrs[writeSlot], activeParams);
            double curPts = activeDecoder ? activeDecoder->current_pts_sec : 0.0;
            slotPts[writeSlot] = curPts;
            PrepareWsFrame(writeSlot, rawReadBuf.data(), curPts);

            {
                std::lock_guard<std::mutex> lock(queueMutex);
                isWriting[writeSlot] = false;
                isQueued[writeSlot] = true;
                readyQueue.push(writeSlot);
                queueCv.notify_all();
            }
        }
        isStreamIngesting.store(false, std::memory_order_release);

        if (clientFd >= 0 && clientFd != STDIN_FILENO) {
            close(clientFd);
        }
    }

    if (serverSock >= 0) {
        close(serverSock);
        unlink(sockPath);
    }

    // ─── Cleanup ───────────────────────────────────────────────────────────
    g_running = false;
    queueCv.notify_all();
    playbackCv.notify_all();
    if (wsServer) wsServer->stop();
    if (videoPlaybackThread.joinable()) videoPlaybackThread.join();
    if (udpThread.joinable()) udpThread.join();

    // Abort + join reverse pre-cache before scope exit (std::terminate if left joinable).
    reversePreCacheEpoch.fetch_add(1, std::memory_order_acq_rel);
    reversePreCacheGen.store(~0ULL, std::memory_order_release);
    if (reversePreCacheThread.joinable()) reversePreCacheThread.join();

    callbackActive.store(false, std::memory_order_release);
    // M2: join ScheduledPlaybackHasStopped restart thread before callback dies.
    callback.joinRestartThread();
    deckLinkOutput->StopScheduledPlayback(0, nullptr, timeScale);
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
                  << "       decklink_output_engine --stream <device_index> <mode_name> [--noflip] [--udp-port <port>] [--video <path>] [--time <sec>]\n"
                  << "       decklink_output_engine --test <device_index> <mode_name>\n";
        return 1;
    }

    std::string arg1 = argv[1];

    if (arg1 == "--list") {
        return ListDevices();
    } else if (arg1 == "--stream") {
        int devIdx  = (argc > 2) ? std::stoi(argv[2]) : 0;
        std::string mode = (argc > 3) ? argv[3] : "1080p25";
        bool noFlip = true; // Default to true: right-side up & correct RGB/BGR channel mapping for broadcast video
        int udpPort = 9099;
        std::string videoPath = "";
        double initialTime = 0.0;
        for (int i = 4; i < argc; ++i) {
            std::string flag(argv[i]);
            if (flag == "--noflip") noFlip = true;
            if (flag == "--flip") noFlip = false;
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

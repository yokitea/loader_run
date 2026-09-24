/*
 * decklink_output_engine_win.cpp — LoaderFlow Studio (Windows Edition)
 * ====================================================================
 * Ultra-Low-Latency, High-Performance SDI Output Engine for Windows.
 *
 * Windows COM Architecture (The Bridge v3):
 *   - Microsoft COM: CoCreateInstance(CLSID_CDeckLinkIterator, ...)
 *   - Hardware Playout: IDeckLinkOutput::ScheduleVideoFrame + ScheduledFrameCompleted callback
 *   - Fast In-Memory Multithreaded Color Pipeline (SIMD/Multithreaded CPU):
 *       * White Balance (Temperature & Tint)
 *       * Exposure (EV Stops multiplier)
 *       * ASC CDL (Slope, Offset, Power, Saturation) with Contrast & Pivot
 *       * 3D LUT (.cube) Trilinear Interpolation with fast caching & blending
 *       * View Assists: Log (pure flat), Bypass, Mono, Blue-Only, False Color (15-zone), Zebra (45-degree)
 *   - WinSock2 TCP Socket Server (127.0.0.1:9098) & Stdin Ingest
 *   - WinSock2 UDP IPC Receiver (127.0.0.1:9099) for live CDL/LUT/parameter updates (< 0.05ms)
 *   - 16-slot lock-free hardware output queue for jitter-free 24/25/30/50/60 fps
 */

#ifndef NOMINMAX
#define NOMINMAX
#endif

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>
#include <winsock2.h>
#include <ws2tcpip.h>
#include <objbase.h>
#include <comdef.h>
#include <io.h>
#include <fcntl.h>

#pragma comment(lib, "ws2_32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "oleaut32.lib")

#include "include_win/DeckLinkAPI_h.h"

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
#include <functional>
#include <thread>
#include <mutex>
#include <atomic>
#include <condition_variable>
#include <chrono>
#include <list>
#include <unordered_map>

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libswscale/swscale.h>
#include <libavutil/avutil.h>
#include <libavutil/imgutils.h>
}

#pragma comment(lib, "avformat.lib")
#pragma comment(lib, "avcodec.lib")
#pragma comment(lib, "avutil.lib")
#pragma comment(lib, "swscale.lib")

// ─── High-Speed RAM Frame Cache (LRU for Butter-Smooth Scrubbing & Reverse JKL) ───
struct CachedFrame {
    int64_t frame_index = -1;
    double pts_sec = 0.0;
    std::vector<uint8_t> bgra;
};

class RamFrameCache {
public:
    // max_frames = shallow cap (binds first for small outputs); max_bytes = hard
    // RAM budget (binds first for 4K, where one BGRA frame is ~33MB). Reverse
    // playback needs a window of at least a full GOP + the 64-frame walk window,
    // otherwise every backward step re-walks the keyframe chain and the DeckLink
    // ready queue starves (judder → held/still frame).
    explicit RamFrameCache(size_t max_frames = 64, size_t max_bytes = 2304ULL << 20)
        : max_capacity(max_frames), max_byte_capacity(max_bytes) {}

    void put(int64_t frame_idx, double pts, const uint8_t* data, size_t size) {
        if (!data || size == 0) return;
        std::lock_guard<std::mutex> lk(mtx);
        auto it = map.find(frame_idx);
        if (it != map.end()) {
            it->second->pts_sec = pts;
            if (it->second->bgra.size() != size) {
                total_bytes -= it->second->bgra.size();
                it->second->bgra.resize(size);
                total_bytes += size;
            }
            std::memcpy(it->second->bgra.data(), data, size);
            lru_list.splice(lru_list.begin(), lru_list, it->second);
            return;
        }

        // Evict LRU until BOTH budgets fit: frame count AND total bytes. The byte
        // guard keeps a 4K session from ballooning (128 x 33MB = 4.2GB); at 1080p
        // the frame cap binds first (128 x 7.9MB ~ 1.0GB), deep enough for a full
        // GOP walk window so high-rate reverse steps serve from RAM.
        while (!lru_list.empty() &&
               (lru_list.size() >= max_capacity || (total_bytes + size) > max_byte_capacity)) {
            auto last = lru_list.end();
            --last;
            total_bytes -= last->bgra.size();
            map.erase(last->frame_index);
            lru_list.pop_back();
        }

        CachedFrame cf;
        cf.frame_index = frame_idx;
        cf.pts_sec = pts;
        cf.bgra.resize(size);
        std::memcpy(cf.bgra.data(), data, size);
        total_bytes += size;
        lru_list.push_front(std::move(cf));
        map[frame_idx] = lru_list.begin();
    }

    bool get(int64_t frame_idx, uint8_t* dst, double* out_pts = nullptr) {
        if (!dst) return false;
        std::lock_guard<std::mutex> lk(mtx);
        auto it = map.find(frame_idx);
        if (it == map.end()) return false;
        std::memcpy(dst, it->second->bgra.data(), it->second->bgra.size());
        if (out_pts) *out_pts = it->second->pts_sec;
        lru_list.splice(lru_list.begin(), lru_list, it->second);
        return true;
    }

    bool getClosest(double target_sec, double tolerance_sec, uint8_t* dst, double* out_pts = nullptr, int64_t* out_frame_idx = nullptr) {
        if (!dst) return false;
        std::lock_guard<std::mutex> lk(mtx);
        auto best_it = lru_list.end();
        double min_diff = 1e9;
        for (auto it = lru_list.begin(); it != lru_list.end(); ++it) {
            double diff = std::abs(it->pts_sec - target_sec);
            if (diff < min_diff) {
                min_diff = diff;
                best_it = it;
            }
        }
        if (best_it != lru_list.end() && min_diff <= tolerance_sec) {
            std::memcpy(dst, best_it->bgra.data(), best_it->bgra.size());
            if (out_pts) *out_pts = best_it->pts_sec;
            if (out_frame_idx) *out_frame_idx = best_it->frame_index;
            lru_list.splice(lru_list.begin(), lru_list, best_it);
            return true;
        }
        return false;
    }

    void clear() {
        std::lock_guard<std::mutex> lk(mtx);
        lru_list.clear();
        map.clear();
        total_bytes = 0;
    }

private:
    size_t max_capacity;
    size_t max_byte_capacity;
    size_t total_bytes = 0;
    std::list<CachedFrame> lru_list;
    std::unordered_map<int64_t, std::list<CachedFrame>::iterator> map;
    std::mutex mtx;
};

// ─── Direct In-Memory Video Decoder (FFmpeg C API) ──────────────────────────

// VideoDecoder::seekAccurate() out_reason codes. A `true` return always means SEEK_OK.
enum SeekReason {
    SEEK_OK = 0,         // frame landed on (or nearest to) the target
    SEEK_EOF = 1,        // decoder/file truly reached end of stream
    SEEK_INTERRUPTED = 2, // superseded by a newer seek/pause while decoding
    SEEK_INCOMPLETE = 3,  // decode budget/time cap hit before target (NOT eof)
};

struct VideoDecoder {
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

    bool open(const std::string& path, int outW = 1920, int outH = 1080) {
        if (path.empty()) return false;
        if (opened_path == path && fmt_ctx != nullptr) return true;
        close();

        target_width = outW;
        target_height = outH;

        if (avformat_open_input(&fmt_ctx, path.c_str(), nullptr, nullptr) < 0) {
            std::cerr << "[VideoDecoder] Failed to open: " << path << std::endl;
            return false;
        }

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

        // Enable multithreaded slice/frame decoding for high throughput
        codec_ctx->thread_count = 0; // auto detect CPU cores
        if (codec->capabilities & AV_CODEC_CAP_FRAME_THREADS) {
            codec_ctx->thread_type = FF_THREAD_FRAME | FF_THREAD_SLICE;
        } else if (codec->capabilities & AV_CODEC_CAP_SLICE_THREADS) {
            codec_ctx->thread_type = FF_THREAD_SLICE;
        }

        if (avcodec_open2(codec_ctx, codec, nullptr) < 0) {
            std::cerr << "[VideoDecoder] Failed to open codec: " << codec->name << std::endl;
            close();
            return false;
        }

        // Setup SwsContext with SWS_BILINEAR for high quality fast scaling to target_width x target_height BGRA
        sws_ctx = sws_getContext(
            codec_ctx->width, codec_ctx->height, codec_ctx->pix_fmt,
            target_width, target_height, AV_PIX_FMT_BGRA,
            SWS_BILINEAR, nullptr, nullptr, nullptr
        );

        if (sws_ctx) {
            int in_full = (codec_ctx->color_range == AVCOL_RANGE_JPEG) ? 1 : 0;
            int out_full = 1; // BGRA for DeckLink hardware is full range [0..255]
            int brightness = 0, contrast = 1 << 16, saturation = 1 << 16;
            bool isBt709 = (codec_ctx->colorspace == AVCOL_SPC_BT709 || codec_ctx->height >= 720);
            const int* inv_table = sws_getCoefficients(isBt709 ? SWS_CS_ITU709 : SWS_CS_ITU601);
            const int* table = sws_getCoefficients(SWS_CS_DEFAULT);
            sws_setColorspaceDetails(sws_ctx, inv_table, in_full, table, out_full, brightness, contrast, saturation);
        }

        packet = av_packet_alloc();
        raw_frame = av_frame_alloc();
        opened_path = path;

        if (fmt_ctx->duration > 0) {
            duration_sec = (double)fmt_ctx->duration / (double)AV_TIME_BASE;
        } else if (stream->duration > 0) {
            duration_sec = (double)stream->duration * av_q2d(stream->time_base);
        } else {
            duration_sec = 0.0;
        }

        std::cerr << "[VideoDecoder] Opened " << path << " (" << codec_ctx->width << "x" << codec_ctx->height 
                  << " -> " << target_width << "x" << target_height << " BGRA, dur=" << duration_sec << "s)" << std::endl;
        return true;
    }

    bool decodeNextFrame(uint8_t* dst_bgra) {
        if (!fmt_ctx || !codec_ctx || !raw_frame || !packet || !sws_ctx || !dst_bgra) return false;

        while (true) {
            // Check if decoder already has frames ready to output
            int ret = avcodec_receive_frame(codec_ctx, raw_frame);
            if (ret == 0) {
                uint8_t* dst_data[4] = { dst_bgra, nullptr, nullptr, nullptr };
                int dst_linesize[4] = { target_width * 4, 0, 0, 0 };
                sws_scale(sws_ctx, raw_frame->data, raw_frame->linesize, 0,
                          codec_ctx->height, dst_data, dst_linesize);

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
                // Flush decoder at EOF
                avcodec_send_packet(codec_ctx, nullptr);
                ret = avcodec_receive_frame(codec_ctx, raw_frame);
                if (ret == 0) {
                    uint8_t* dst_data[4] = { dst_bgra, nullptr, nullptr, nullptr };
                    int dst_linesize[4] = { target_width * 4, 0, 0, 0 };
                    sws_scale(sws_ctx, raw_frame->data, raw_frame->linesize, 0,
                              codec_ctx->height, dst_data, dst_linesize);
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

    double getFramerate() const {
        if (stream) {
            if (stream->avg_frame_rate.num > 0 && stream->avg_frame_rate.den > 0) {
                double fps = av_q2d(stream->avg_frame_rate);
                if (fps > 1.0 && fps < 240.0) return fps;
            }
            if (stream->r_frame_rate.num > 0 && stream->r_frame_rate.den > 0) {
                double fps = av_q2d(stream->r_frame_rate);
                if (fps > 1.0 && fps < 240.0) return fps;
            }
        }
        return 25.0;
    }

    void seek(double seconds) {
        if (!fmt_ctx || video_stream_index < 0) return;
        int64_t target_ts = 0;
        if (stream) {
            target_ts = (int64_t)(seconds / av_q2d(stream->time_base));
        } else {
            target_ts = (int64_t)(seconds * AV_TIME_BASE);
        }

        av_seek_frame(fmt_ctx, video_stream_index, target_ts, AVSEEK_FLAG_BACKWARD);
        if (codec_ctx) {
            avcodec_flush_buffers(codec_ctx);
        }
        current_pts_sec = seconds;
    }

    // Returns true when a frame for `target_sec` is in dst_bgra.
    // `cancel` (optional): checked every decode step so a newer seek/pause can
    //   preempt a long walk instead of stalling the transport thread behind it.
    // `out_reason` (optional): on a false return distinguishes true EOF from an
    //   interrupted seek from a budget/time-capped (incomplete) walk. Legacy
    //   callers that ignore it keep the old "false ≈ EOF" behavior.
    bool seekAccurate(double target_sec, uint8_t* dst_bgra, RamFrameCache* cache = nullptr,
                      const std::atomic<bool>* cancel = nullptr, int* out_reason = nullptr) {
        if (out_reason) *out_reason = SEEK_OK;
        if (!fmt_ctx || video_stream_index < 0 || !codec_ctx || !stream || !raw_frame || !packet || !sws_ctx || !dst_bgra) {
            if (out_reason) *out_reason = SEEK_EOF;
            return false;
        }
        double fps = getFramerate();
        if (target_sec < 0.0) target_sec = 0.0;
        if (duration_sec > 0.0 && target_sec > duration_sec) target_sec = duration_sec;

        double frame_dur = 1.0 / fps;
        if (cache && cache->getClosest(target_sec, 0.45 * frame_dur, dst_bgra, &current_pts_sec)) {
            return true;
        }

        int64_t target_ts = 0;
        if (stream->time_base.num > 0 && stream->time_base.den > 0) {
            target_ts = (int64_t)(target_sec / av_q2d(stream->time_base));
        } else {
            target_ts = (int64_t)(target_sec * AV_TIME_BASE);
        }

        bool need_av_seek = true;
        if (current_pts_sec >= 0.0 && current_pts_sec <= target_sec && (target_sec - current_pts_sec) < 2.5) {
            need_av_seek = false;
        }

        if (need_av_seek) {
            int ret = av_seek_frame(fmt_ctx, video_stream_index, target_ts, AVSEEK_FLAG_BACKWARD);
            if (ret < 0) {
                av_seek_frame(fmt_ctx, video_stream_index, 0, AVSEEK_FLAG_BACKWARD);
            }
            if (codec_ctx) {
                avcodec_flush_buffers(codec_ctx);
            }
            current_pts_sec = -1.0;
        }

        // Decode budget for the frame walk. A long-GOP proxy can legitimately need
        // thousands of packets between the keyframe and the target, so the old 300-step
        // cap would give up mid-file and report a false EOF (playback "ends" early or
        // reverse stalls at a GOP boundary). Combine a generous step budget with a
        // wall-clock cap so a pathological file can never wedge the transport thread.
        int max_decode_steps = 4000;
        // 450ms (was 120ms): a 64-frame cache-window walk on a long-GOP proxy can
        // legitimately take ~200-300ms. Cutting it at 120ms returned SEEK_INCOMPLETE
        // on every retry — reverse retries re-seek from the keyframe (current_pts is
        // always > target going backward, so the forward-continue shortcut never
        // applies) — which livelocked into the 3-streak stop and left DeckLink
        // holding a still frame. Responsiveness is preserved: `cancel` (= shouldSeek)
        // is polled every packet, so pause/seek still preempt within ~1ms.
        const auto seek_deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(450);
        while (max_decode_steps-- > 0) {
            if (cancel && cancel->load(std::memory_order_acquire)) {
                if (out_reason) *out_reason = SEEK_INTERRUPTED;
                return false;
            }
            if (std::chrono::steady_clock::now() >= seek_deadline) {
                if (out_reason) *out_reason = SEEK_INCOMPLETE;
                return false;
            }
            int ret = avcodec_receive_frame(codec_ctx, raw_frame);
            if (ret == 0) {
                double pts = current_pts_sec;
                if (raw_frame->best_effort_timestamp != AV_NOPTS_VALUE) {
                    pts = (double)raw_frame->best_effort_timestamp * av_q2d(stream->time_base);
                } else {
                    pts = (current_pts_sec >= 0.0 ? current_pts_sec + frame_dur : target_sec);
                }
                current_pts_sec = pts;
                int64_t f_idx = (int64_t)std::round(pts * fps);

                if (pts >= target_sec - (0.45 * frame_dur)) {
                    uint8_t* dst_data[4] = { dst_bgra, nullptr, nullptr, nullptr };
                    int dst_linesize[4] = { target_width * 4, 0, 0, 0 };
                    sws_scale(sws_ctx, raw_frame->data, raw_frame->linesize, 0,
                              codec_ctx->height, dst_data, dst_linesize);
                    if (cache) {
                        cache->put(f_idx, pts, dst_bgra, (size_t)target_width * target_height * 4);
                    }
                    return true;
                } else {
                    // Walk window 64 frames (was 16): reverse steps advance absSpd
                    // frames per output frame, so a 16-frame window forced a full
                    // keyframe re-walk every 16/absSpd output frames — at -8x that
                    // demanded ~GOP/4 frames of decode PER output frame and the
                    // ready queue starved (SDI judder, then a held still). 64 covers
                    // a typical proxy GOP: each GOP is walked once, then served RAM.
                    if (need_av_seek && cache && (target_sec - pts) < (64 * frame_dur)) {
                        uint8_t* dst_data[4] = { dst_bgra, nullptr, nullptr, nullptr };
                        int dst_linesize[4] = { target_width * 4, 0, 0, 0 };
                        sws_scale(sws_ctx, raw_frame->data, raw_frame->linesize, 0,
                                  codec_ctx->height, dst_data, dst_linesize);
                        cache->put(f_idx, pts, dst_bgra, (size_t)target_width * target_height * 4);
                    }
                }
                continue;
            } else if (ret == AVERROR_EOF) {
                if (out_reason) *out_reason = SEEK_EOF;
                return false;
            }

            int r = av_read_frame(fmt_ctx, packet);
            if (r < 0) {
                avcodec_send_packet(codec_ctx, nullptr);
                ret = avcodec_receive_frame(codec_ctx, raw_frame);
                if (ret == 0) {
                    uint8_t* dst_data[4] = { dst_bgra, nullptr, nullptr, nullptr };
                    int dst_linesize[4] = { target_width * 4, 0, 0, 0 };
                    sws_scale(sws_ctx, raw_frame->data, raw_frame->linesize, 0,
                              codec_ctx->height, dst_data, dst_linesize);
                    if (raw_frame->best_effort_timestamp != AV_NOPTS_VALUE) {
                        current_pts_sec = (double)raw_frame->best_effort_timestamp * av_q2d(stream->time_base);
                    }
                    if (cache) {
                        int64_t f_idx = (int64_t)std::round(current_pts_sec * fps);
                        cache->put(f_idx, current_pts_sec, dst_bgra, (size_t)target_width * target_height * 4);
                    }
                    return true;
                }
                // Demuxer hit end of stream and the drain produced no frame: true EOF.
                if (out_reason) *out_reason = SEEK_EOF;
                return false;
            }

            if (packet->stream_index == video_stream_index) {
                avcodec_send_packet(codec_ctx, packet);
            }
            av_packet_unref(packet);
        }
        // Budget/time cap reached without landing on the target: the file is NOT
        // finished — a later call can continue from current_pts_sec.
        if (out_reason) *out_reason = SEEK_INCOMPLETE;
        return false;
    }

    void close() {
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
    }

    ~VideoDecoder() {
        close();
    }
};

static volatile bool g_running = true;

BOOL WINAPI ConsoleCtrlHandler(DWORD dwCtrlType) {
    switch (dwCtrlType) {
        case CTRL_C_EVENT:
        case CTRL_BREAK_EVENT:
        case CTRL_CLOSE_EVENT:
        case CTRL_LOGOFF_EVENT:
        case CTRL_SHUTDOWN_EVENT:
            g_running = false;
            return TRUE;
        default:
            return FALSE;
    }
}

void signal_handler(int signum) {
    (void)signum;
    g_running = false;
}

static std::string BstrToStdString(BSTR bstr) {
    if (!bstr) return "";
    int len = WideCharToMultiByte(CP_UTF8, 0, bstr, -1, NULL, 0, NULL, NULL);
    if (len <= 0) return "";
    std::string str(len - 1, 0);
    WideCharToMultiByte(CP_UTF8, 0, bstr, -1, &str[0], len, NULL, NULL);
    return str;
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
    std::string view_mode = "lut1";        // "lut1", "log", "false_color", "zebra", "blue_only", "mono"
    bool bypass = false;
    std::string zebra_mode = "highlights"; // "highlights", "skin", "gray"
    std::string log_format = "sony_slog3";
    int log_format_idx = 3;                 // 0=LogC3, 1=LogC4, 2=Log3G10, 3=S-Log3, 4=BMD Gen5, etc.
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
            size_t first = line.find_first_not_of(" \t\r\n");
            if (first == std::string::npos) continue;
            size_t last = line.find_last_not_of(" \t\r\n");
            std::string s = line.substr(first, (last - first + 1));

            if (s.empty() || s[0] == '#') continue;

            // Header keyword lines (starts with an alpha letter)
            char c0 = s[0];
            if ((c0 >= 'A' && c0 <= 'Z') || (c0 >= 'a' && c0 <= 'z')) {
                std::string upper_s = s;
                std::transform(upper_s.begin(), upper_s.end(), upper_s.begin(), [](unsigned char c){ return (char)std::toupper(c); });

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
            bool is_dat = (path.size() >= 4 && (_stricmp(path.c_str() + path.size() - 4, ".dat") == 0));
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
        return std::max(0.0f, (std::exp((v - 0.6300586f) * 8.2836059f)));
    }
    if (fmt == 5 || fmt == 6) { // Canon C-Log2 / C-Log3
        if (v < 0.09286f) return std::max(0.0f, -(std::pow(10.0f, (0.09286f - v) / 0.24136f)) * 0.135529f + 0.135529f);
        return std::max(0.0f, (std::pow(10.0f, (v - 0.24136f)) * 0.135529f - 0.135529f));
    }
    if (fmt == 7) { // DJI D-Log
        if (v <= 0.14f) return std::max(0.0f, (v - 0.0929f) / 6.025f);
        return std::max(0.0f, (std::pow(10.0f, (v - 0.398f) / 0.261f) - 0.0054f) / 0.9946f);
    }
    if (fmt == 8) { // DJI D-Log M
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
    if (ev >= 5.0f)       { r = 1.000f; g = 1.000f; b = 1.000f; } // Clip White (+5 EV)
    else if (ev >= 3.0f)  { r = 0.902f; g = 0.000f; b = 0.000f; } // Over Danger Red (+3 to +5 EV)
    else if (ev >= 1.5f)  { r = 1.000f; g = 0.647f; b = 0.000f; } // Skin Highlight Orange (+1.5 to +3 EV)
    else if (ev >= 0.5f)  { r = 0.950f; g = 0.550f; b = 0.650f; } // Skin Pink (+0.5 to +1.5 EV)
    else if (ev >= -0.5f) { r = 0.200f; g = 0.800f; b = 0.200f; } // 18% Middle Gray Green (-0.5 to +0.5 EV)
    else if (ev >= -1.5f) { r = 0.200f; g = 0.700f; b = 0.900f; } // Lower Mid Light Cyan (-1.5 to -0.5 EV)
    else if (ev >= -3.0f) { r = 0.100f; g = 0.300f; b = 0.800f; } // Shadow Blue (-3.0 to -1.5 EV)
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

    for (int i = 0; i < 256; ++i) {
        float in_val = (float)i * (1.0f / 255.0f);

        // R
        float r = std::max(0.0f, in_val * final_sr + final_or);
        if (pow_r != 1.0f && r > 0.0f) r = std::pow(r, pow_r);
        if (!params.curve_r.empty()) r = EvaluateCurve1D(r, params.curve_r);
        if (!params.curve_master.empty()) r = EvaluateCurve1D(r, params.curve_master);
        luts.r[i] = r;

        // G
        float g = std::max(0.0f, in_val * final_sg + final_og);
        if (pow_g != 1.0f && g > 0.0f) g = std::pow(g, pow_g);
        if (!params.curve_g.empty()) g = EvaluateCurve1D(g, params.curve_g);
        if (!params.curve_master.empty()) g = EvaluateCurve1D(g, params.curve_master);
        luts.g[i] = g;

        // B
        float b = std::max(0.0f, in_val * final_sb + final_ob);
        if (pow_b != 1.0f && b > 0.0f) b = std::pow(b, pow_b);
        if (!params.curve_b.empty()) b = EvaluateCurve1D(b, params.curve_b);
        if (!params.curve_master.empty()) b = EvaluateCurve1D(b, params.curve_master);
        luts.b[i] = b;
    }
}

// ─── Parallel Generation-Barrier Worker Pool for Image Processing ────────────

class FrameThreadPool {
public:
    explicit FrameThreadPool(size_t numThreads = 0) {
        if (numThreads == 0) {
            numThreads = std::thread::hardware_concurrency();
            if (numThreads < 4) numThreads = 4;
            if (numThreads > 16) numThreads = 16;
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
        std::lock_guard<std::mutex> run_lock(run_mutex_);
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
    std::mutex run_mutex_;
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
                r = luts.r[r_raw];
                g = luts.g[g_raw];
                b = luts.b[b_raw];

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

                if (has_sat && !is_false_color) {
                    float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                    r = std::max(0.0f, std::min(1.0f, luma + params.saturation * (r - luma)));
                    g = std::max(0.0f, std::min(1.0f, luma + params.saturation * (g - luma)));
                    b = std::max(0.0f, std::min(1.0f, luma + params.saturation * (b - luma)));
                }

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
                        r *= 0.85f; g *= 0.85f; b *= 0.85f;
                    }
                } else if (is_blue_only) {
                    r = b; g = b;
                } else if (is_mono) {
                    float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                    r = luma; g = luma; b = luma;
                }
            }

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
    CoInitializeEx(NULL, COINIT_MULTITHREADED);

    IDeckLinkIterator* iterator = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_CDeckLinkIterator, NULL, CLSCTX_ALL, IID_IDeckLinkIterator, (void**)&iterator);
    if (FAILED(hr) || !iterator) {
        std::cout << "[]" << std::endl;
        CoUninitialize();
        return 0;
    }

    std::cout << "[" << std::endl;
    IDeckLink* deckLink = nullptr;
    int idx = 0;
    bool first = true;

    while (iterator->Next(&deckLink) == S_OK && deckLink) {
        BSTR modelNameBstr = nullptr, displayNameBstr = nullptr;
        std::string modelName = "Unknown DeckLink", displayName = "DeckLink Device";

        if (deckLink->GetModelName(&modelNameBstr) == S_OK && modelNameBstr) {
            modelName = BstrToStdString(modelNameBstr);
            SysFreeString(modelNameBstr);
        }
        if (deckLink->GetDisplayName(&displayNameBstr) == S_OK && displayNameBstr) {
            displayName = BstrToStdString(displayNameBstr);
            SysFreeString(displayNameBstr);
        }

        bool canOutput = false, canInput = false;

        // 1. Check Profile Manager (for multi-profile cards like DeckLink Quad 2, Duo 2, 8K Pro)
        IDeckLinkProfileManager* profileMgr = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkProfileManager, (void**)&profileMgr) == S_OK && profileMgr) {
            IDeckLinkProfileIterator* profIt = nullptr;
            if (profileMgr->GetProfiles(&profIt) == S_OK && profIt) {
                IDeckLinkProfile* prof = nullptr;
                while (profIt->Next(&prof) == S_OK && prof) {
                    BOOL isActive = FALSE;
                    if (prof->IsActive(&isActive) == S_OK && isActive) {
                        IDeckLinkProfileAttributes* pattr = nullptr;
                        if (prof->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&pattr) == S_OK && pattr) {
                            int64_t ioSupport = 0, outConn = 0, inConn = 0;
                            if (pattr->GetInt(BMDDeckLinkVideoIOSupport, &ioSupport) == S_OK) {
                                if (ioSupport & bmdDeviceSupportsPlayback) canOutput = true;
                                if (ioSupport & bmdDeviceSupportsCapture) canInput = true;
                            }
                            if (pattr->GetInt(BMDDeckLinkVideoOutputConnections, &outConn) == S_OK && outConn != 0) {
                                canOutput = true;
                            }
                            if (pattr->GetInt(BMDDeckLinkVideoInputConnections, &inConn) == S_OK && inConn != 0) {
                                canInput = true;
                            }
                            pattr->Release();
                        }
                    }
                    prof->Release();
                }
                profIt->Release();
            }
            profileMgr->Release();
        }

        // 2. Direct Profile Attributes
        if (!canOutput || !canInput) {
            IDeckLinkProfileAttributes* attr = nullptr;
            if (deckLink->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&attr) == S_OK && attr) {
                int64_t ioSupport = 0, outConn = 0, inConn = 0;
                if (attr->GetInt(BMDDeckLinkVideoIOSupport, &ioSupport) == S_OK) {
                    if (ioSupport & bmdDeviceSupportsPlayback) canOutput = true;
                    if (ioSupport & bmdDeviceSupportsCapture) canInput = true;
                }
                if (attr->GetInt(BMDDeckLinkVideoOutputConnections, &outConn) == S_OK && outConn != 0) {
                    canOutput = true;
                }
                if (attr->GetInt(BMDDeckLinkVideoInputConnections, &inConn) == S_OK && inConn != 0) {
                    canInput = true;
                }
                attr->Release();
            }
        }

        // 3. Fallback: Query Interface directly (with multi-version IID support)
        if (!canOutput) {
            IDeckLinkOutput* out = nullptr;
            if (deckLink->QueryInterface(IID_IDeckLinkOutput, (void**)&out) == S_OK && out) {
                canOutput = true; out->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkOutput_v15_3_1, (void**)&out) == S_OK && out) {
                canOutput = true; out->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&out) == S_OK && out) {
                canOutput = true; out->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkOutput_v11_4, (void**)&out) == S_OK && out) {
                canOutput = true; out->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkOutput_v10_11, (void**)&out) == S_OK && out) {
                canOutput = true; out->Release();
            }
        }
        if (!canInput) {
            IDeckLinkInput* in = nullptr;
            if (deckLink->QueryInterface(IID_IDeckLinkInput, (void**)&in) == S_OK && in) {
                canInput = true; in->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkInput_v15_3_1, (void**)&in) == S_OK && in) {
                canInput = true; in->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkInput_v14_2_1, (void**)&in) == S_OK && in) {
                canInput = true; in->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkInput_v11_4, (void**)&in) == S_OK && in) {
                canInput = true; in->Release();
            } else if (deckLink->QueryInterface(IID_IDeckLinkInput_v10_11, (void**)&in) == S_OK && in) {
                canInput = true; in->Release();
            }
        }

        // 4. Default for known playback cards if driver reports basic device
        if (!canOutput && !canInput) {
            canOutput = true; // DeckLink SDI devices are capable of playout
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
    CoUninitialize();
    return 0;
}

// ─── Direct Frame Buffer Pointer Resolver ─────────────────────────────────

static uint8_t* GetVideoFrameBufferPointer(IDeckLinkMutableVideoFrame* frame) {
    if (!frame) return nullptr;
    void* fb = nullptr;

    IDeckLinkVideoBuffer* buffer16 = nullptr;
    if (frame->QueryInterface(IID_IDeckLinkVideoBuffer, (void**)&buffer16) == S_OK && buffer16) {
        buffer16->StartAccess(bmdBufferAccessReadAndWrite);
        buffer16->GetBytes(&fb);
        buffer16->EndAccess(bmdBufferAccessReadAndWrite);
        buffer16->Release();
        if (fb) return static_cast<uint8_t*>(fb);
    }

    IDeckLinkVideoBuffer_v15_3_1* buffer15 = nullptr;
    if (frame->QueryInterface(IID_IDeckLinkVideoBuffer_v15_3_1, (void**)&buffer15) == S_OK && buffer15) {
        buffer15->StartAccess(bmdBufferAccessReadAndWrite);
        buffer15->GetBytes(&fb);
        buffer15->EndAccess(bmdBufferAccessReadAndWrite);
        buffer15->Release();
        if (fb) return static_cast<uint8_t*>(fb);
    }

    IDeckLinkVideoFrame_v14_2_1* frame14 = nullptr;
    if (frame->QueryInterface(IID_IDeckLinkVideoFrame_v14_2_1, (void**)&frame14) == S_OK && frame14) {
        frame14->GetBytes(&fb);
        frame14->Release();
        if (fb) return static_cast<uint8_t*>(fb);
    }

    return nullptr;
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

// ─── Scheduled Callback COM Interface Implementation ────────────────────────

struct ScheduledCallback : public IDeckLinkVideoOutputCallback {
    std::atomic<ULONG>                   m_refCount{1};
    IDeckLinkOutput*                     output       = nullptr;
    IDeckLinkMutableVideoFrame**         frames       = nullptr;
    std::mutex*                          qMutex       = nullptr;
    std::condition_variable*             qCv          = nullptr;
    std::queue<int>*                     readyQ       = nullptr;
    std::queue<int>*                     freeQ        = nullptr;
    int*                                 inFlightArr  = nullptr;
    std::atomic<int>*                    displayedIdx = nullptr;
    std::atomic<bool>*                   active       = nullptr;
    std::atomic<int64_t>*                nextTime     = nullptr;
    BMDTimeValue                         fd           = 0;
    BMDTimeScale                         ts           = 0;
    int                                  numBufs      = 0;

    // M2: re-entrancy guard + owned restart thread — a raw .detach() captures
    // `this` (this stack/member ScheduledCallback) and can outlive RunStream.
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

    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID iid, LPVOID* ppv) override {
        if (!ppv) return E_POINTER;
        if (iid == IID_IUnknown || iid == IID_IDeckLinkVideoOutputCallback) {
            *ppv = static_cast<IDeckLinkVideoOutputCallback*>(this);
            AddRef();
            return S_OK;
        } else if (iid == IID_IDeckLinkVideoOutputCallback_v14_2_1) {
            *ppv = static_cast<IDeckLinkVideoOutputCallback*>(this);
            AddRef();
            return S_OK;
        }
        *ppv = nullptr;
        return E_NOINTERFACE;
    }

    ULONG STDMETHODCALLTYPE AddRef() override {
        return ++m_refCount;
    }

    ULONG STDMETHODCALLTYPE Release() override {
        ULONG count = --m_refCount;
        return count;
    }

    HRESULT STDMETHODCALLTYPE ScheduledFrameCompleted(IDeckLinkVideoFrame* completedFrame,
                                                     BMDOutputFrameCompletionResult) override {
        if (!active->load(std::memory_order_relaxed)) return S_OK;

        int slotToDisplay = -1;

        {
            std::lock_guard<std::mutex> lock(*qMutex);

            if (completedFrame) {
                for (int i = 0; i < numBufs; ++i) {
                    if (frames[i] == completedFrame) {
                        if (inFlightArr[i] > 0) inFlightArr[i]--;
                        int held = displayedIdx->load(std::memory_order_relaxed);
                        if (inFlightArr[i] == 0 && i != held) {
                            freeQ->push(i);
                            qCv->notify_all();
                        }
                        break;
                    }
                }
            }
            int prevHeld = displayedIdx->load(std::memory_order_relaxed);
            if (!readyQ->empty()) {
                slotToDisplay = readyQ->front();
                readyQ->pop();
                displayedIdx->store(slotToDisplay, std::memory_order_release);
                if (prevHeld >= 0 && prevHeld != slotToDisplay && inFlightArr[prevHeld] == 0) {
                    freeQ->push(prevHeld);
                    qCv->notify_all();
                }
            } else {
                slotToDisplay = (prevHeld >= 0 && prevHeld < numBufs) ? prevHeld : 0;
            }

            if (slotToDisplay >= 0 && slotToDisplay < numBufs) {
                inFlightArr[slotToDisplay]++;
            }
        }

        if (slotToDisplay >= 0 && slotToDisplay < numBufs) {
            int64_t t = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
            output->ScheduleVideoFrame(frames[slotToDisplay], (BMDTimeValue)t, fd, ts);
        }
        return S_OK;
    }

    HRESULT STDMETHODCALLTYPE ScheduledPlaybackHasStopped() override {
        if (!active->load(std::memory_order_relaxed)) return S_OK;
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
};

// ─── RunStream (Scheduled Output with In-Memory Color Pipeline) ────────────

static int RunStream(int targetDeviceIndex, const std::string& modeStr, bool noFlip = false, int udpPort = 9099, const std::string& initialVideoPath = "") {
    SetConsoleCtrlHandler(ConsoleCtrlHandler, TRUE);
    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);

    CoInitializeEx(NULL, COINIT_MULTITHREADED);

    WSADATA wsaData;
    if (WSAStartup(MAKEWORD(2, 2), &wsaData) != 0) {
        std::cerr << "[DeckLink Engine] Error: WSAStartup failed." << std::endl;
        CoUninitialize();
        return 1;
    }

    IDeckLinkIterator* iterator = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_CDeckLinkIterator, NULL, CLSCTX_ALL, IID_IDeckLinkIterator, (void**)&iterator);
    if (FAILED(hr) || !iterator) {
        std::cerr << "[DeckLink Engine] Error: Cannot create DeckLink Iterator." << std::endl;
        WSACleanup();
        CoUninitialize();
        return 1;
    }

    IDeckLink* deckLink = nullptr;
    int currentIdx = 0;
    IDeckLink* targetDevice = nullptr;

    while (iterator->Next(&deckLink) == S_OK && deckLink) {
        if (currentIdx == targetDeviceIndex) { targetDevice = deckLink; break; }
        deckLink->Release();
        currentIdx++;
    }
    iterator->Release();

    if (!targetDevice) {
        std::cerr << "[DeckLink Engine] Error: Device index " << targetDeviceIndex << " not found." << std::endl;
        WSACleanup();
        CoUninitialize();
        return 1;
    }

    IDeckLinkOutput* deckLinkOutput = nullptr;
    if (targetDevice->QueryInterface(IID_IDeckLinkOutput, (void**)&deckLinkOutput) != S_OK || !deckLinkOutput) {
        targetDevice->QueryInterface(IID_IDeckLinkOutput_v15_3_1, (void**)&deckLinkOutput);
    }
    if (!deckLinkOutput) {
        targetDevice->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&deckLinkOutput);
    }
    if (!deckLinkOutput) {
        targetDevice->QueryInterface(IID_IDeckLinkOutput_v11_4, (void**)&deckLinkOutput);
    }
    if (!deckLinkOutput) {
        targetDevice->QueryInterface(IID_IDeckLinkOutput_v10_11, (void**)&deckLinkOutput);
    }
    if (!deckLinkOutput) {
        std::cerr << "[DeckLink Engine] Error: Device does not support video output." << std::endl;
        targetDevice->Release();
        WSACleanup();
        CoUninitialize();
        return 1;
    }

    int width = 1920, height = 1080;
    BMDTimeValue frameDuration;
    BMDTimeScale timeScale;
    BMDDisplayMode displayMode = GetDisplayModeFromString(modeStr, width, height, frameDuration, timeScale);

    if (deckLinkOutput->EnableVideoOutput(displayMode, bmdVideoOutputFlagDefault) != S_OK) {
        std::cerr << "[DeckLink Engine] Error: Failed to enable video output for mode " << modeStr << std::endl;
        deckLinkOutput->Release();
        targetDevice->Release();
        WSACleanup();
        CoUninitialize();
        return 1;
    }

    const int NUM_BUFFERS = 16;
    IDeckLinkMutableVideoFrame* videoFrames[NUM_BUFFERS] = { nullptr };
    uint8_t* frameDataPtrs[NUM_BUFFERS] = { nullptr };
    const size_t frameSize = (size_t)width * height * 4;

    for (int i = 0; i < NUM_BUFFERS; ++i) {
        HRESULT hrF = deckLinkOutput->CreateVideoFrame(width, height, width * 4, bmdFormat8BitBGRA, bmdFrameFlagDefault, &videoFrames[i]);
        if (hrF != S_OK || !videoFrames[i]) {
            std::cerr << "[DeckLink Engine] Error: Failed to allocate hardware frame buffer " << i << std::endl;
            for (int j = 0; j < i; ++j) if (videoFrames[j]) videoFrames[j]->Release();
            deckLinkOutput->DisableVideoOutput();
            deckLinkOutput->Release();
            targetDevice->Release();
            WSACleanup();
            CoUninitialize();
            return 1;
        }
        frameDataPtrs[i] = GetVideoFrameBufferPointer(videoFrames[i]);
        if (!frameDataPtrs[i]) {
            std::cerr << "[DeckLink Engine] Error: Failed to get frame buffer pointer for buffer " << i << std::endl;
            for (int j = 0; j <= i; ++j) if (videoFrames[j]) videoFrames[j]->Release();
            deckLinkOutput->DisableVideoOutput();
            deckLinkOutput->Release();
            targetDevice->Release();
            WSACleanup();
            CoUninitialize();
            return 1;
        }
        std::memset(frameDataPtrs[i], 0, frameSize);
    }

    std::queue<int> readyQueue;
    std::queue<int> freeSlots;
    std::mutex queueMutex;
    std::condition_variable queueCv;
    int inFlight[NUM_BUFFERS] = {0};

    std::atomic<int> displayedIndex{0};
    std::atomic<int64_t> nextScheduleTime{0};
    std::atomic<bool> callbackActive{true};

    inFlight[0] = 4;
    for (int i = 1; i < NUM_BUFFERS; ++i) {
        freeSlots.push(i);
    }

    ScheduledCallback callback;
    callback.output      = deckLinkOutput;
    callback.frames      = videoFrames;
    callback.qMutex      = &queueMutex;
    callback.qCv         = &queueCv;
    callback.readyQ      = &readyQueue;
    callback.freeQ       = &freeSlots;
    callback.inFlightArr = inFlight;
    callback.displayedIdx= &displayedIndex;
    callback.active      = &callbackActive;
    callback.nextTime    = &nextScheduleTime;
    callback.fd          = frameDuration;
    callback.ts          = timeScale;
    callback.numBufs     = NUM_BUFFERS;

    deckLinkOutput->SetScheduledFrameCompletionCallback(&callback);

    // Pre-roll (4 frames for rock-solid stability)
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
        WSACleanup();
        CoUninitialize();
        return 1;
    }

    ColorParams currentParams;
    std::atomic<double> syncOffsetFrames{1.0};
    std::mutex paramsMutex;
    LUTCube currentLUT;
    std::mutex lutMutex;
    std::mutex renderMutex;

    FrameThreadPool workerPool;

    std::vector<uint8_t> heldRawFrame(frameSize, 0);
    std::atomic<bool> hasHeldRawFrame{false};
    std::mutex heldRawMutex;

    auto RenderFrameParallel = [&](const uint8_t* srcBuf, uint8_t* dstBuf, const ColorParams& params) {
        std::lock_guard<std::mutex> renderLock(renderMutex);
        PrimaryLookupTables luts;
        BuildPrimaryTables(params, luts);

        // Hold lutMutex for the WHOLE render. The UDP writer thread swaps/frees
        // currentLUT under this mutex; the old code only sampled the pointer under
        // the lock and released it before workerPool.RunParallel, so a LUT change
        // during playback could free the table mid-slice (use-after-free crash).
        // Lock order is renderMutex -> lutMutex; the LUT writers only ever hold
        // lutMutex alone (their heldRawMutex scope closes before RenderFrameParallel
        // is called), so no lock-order inversion is possible.
        std::lock_guard<std::mutex> lutLock(lutMutex);
        const float* lutData = nullptr;
        int lutSize = 0;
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
    VideoDecoder videoDecoder;
    std::atomic<bool> isPlaying{false};
    std::atomic<bool> isLooping{false};
    std::atomic<bool> shouldSeek{false};
    std::atomic<double> targetSeekTime{0.0};
    std::atomic<double> playbackSpeed{1.0};
    std::atomic<bool> needClockReset{true};
    std::atomic<bool> hasDecoderVideo{false};
    std::atomic<uint64_t> lastFrameReceivedTimeMs{0};
    std::string activeVideoPath = initialVideoPath;
    // 128-frame window (~1.0GB at 1080p): deep enough to hold a full GOP walk
    // window (64) plus recently-played forward frames, so -2x/-4x/-8x reverse
    // steps hit RAM instead of re-walking the keyframe chain. Byte guard 2.25GB
    // clamps 4K sessions (frameSize x 128 would be 4.2GB).
    RamFrameCache ramCache(128, 2304ULL << 20);

    std::condition_variable playbackCv;
    std::mutex playbackCvMutex;

    if (!activeVideoPath.empty()) {
        std::lock_guard<std::mutex> lk(decoderMutex);
        if (videoDecoder.open(activeVideoPath, width, height)) {
            hasDecoderVideo.store(true, std::memory_order_release);
            std::vector<uint8_t> initRaw(frameSize, 0);
            if (videoDecoder.decodeNextFrame(initRaw.data())) {
                ramCache.put(0, videoDecoder.current_pts_sec, initRaw.data(), frameSize);
                {
                    std::lock_guard<std::mutex> hlk(heldRawMutex);
                    std::memcpy(heldRawFrame.data(), initRaw.data(), frameSize);
                    hasHeldRawFrame.store(true, std::memory_order_release);
                }
                RenderFrameParallel(initRaw.data(), frameDataPtrs[0], currentParams);
            }
        }
    }

    // ─── UDP IPC Listener Thread ───────────────────────────────────────────
    SOCKET udpSock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (udpSock != INVALID_SOCKET) {
        BOOL opt = TRUE;
        setsockopt(udpSock, SOL_SOCKET, SO_REUSEADDR, (const char*)&opt, sizeof(opt));

        sockaddr_in addr;
        std::memset(&addr, 0, sizeof(addr));
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = inet_addr("127.0.0.1");
        addr.sin_port = htons((u_short)udpPort);

        if (bind(udpSock, (sockaddr*)&addr, sizeof(addr)) == SOCKET_ERROR) {
            std::cerr << "[DeckLink Engine] Warning: Failed to bind UDP IPC port " << udpPort << std::endl;
            closesocket(udpSock);
            udpSock = INVALID_SOCKET;
        } else {
            DWORD timeoutMs = 50;
            setsockopt(udpSock, SOL_SOCKET, SO_RCVTIMEO, (const char*)&timeoutMs, sizeof(timeoutMs));
        }
    }

    std::atomic<bool> flushPipeRequested{false};

    std::thread udpThread([&]() {
        if (udpSock == INVALID_SOCKET) return;
        char rxBuf[8192];
        while (g_running) {
            int n = recvfrom(udpSock, rxBuf, sizeof(rxBuf) - 1, 0, nullptr, nullptr);
            if (n > 0) {
                rxBuf[n] = '\0';
                std::string jsonStr(rxBuf);

                // 1. Pipeline Flush
                if (jsonStr.find("\"action\":\"flush_pipe\"") != std::string::npos ||
                    jsonStr.find("\"action\": \"flush_pipe\"") != std::string::npos) {
                    {
                        std::lock_guard<std::mutex> lock(queueMutex);
                        int held = displayedIndex.load(std::memory_order_relaxed);
                        while (!readyQueue.empty()) {
                            int s = readyQueue.front();
                            readyQueue.pop();
                            if (s >= 0 && s != held && inFlight[s] == 0) {
                                freeSlots.push(s);
                            }
                        }
                        queueCv.notify_all();
                    }
                    playbackCv.notify_all();
                    flushPipeRequested.store(true, std::memory_order_release);
                    continue;
                }

                // 2. Helper lambdas for extracting JSON fields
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
                    size_t q1 = jsonStr.find("\"", colon);
                    if (q1 == std::string::npos) return "";
                    size_t q2 = jsonStr.find("\"", q1 + 1);
                    if (q2 == std::string::npos) return "";
                    return jsonStr.substr(q1 + 1, q2 - q1 - 1);
                };

                std::string newVPath = extract_string("video_path");
                if (!newVPath.empty()) {
                    std::string cleanVPath = "";
                    for (size_t i = 0; i < newVPath.size(); ++i) {
                        if (newVPath[i] == '\\' && i + 1 < newVPath.size() && newVPath[i + 1] == '\\') {
                            cleanVPath += '/';
                            i++;
                        } else if (newVPath[i] == '\\') {
                            cleanVPath += '/';
                        } else {
                            cleanVPath += newVPath[i];
                        }
                    }
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    if (videoDecoder.opened_path != cleanVPath) {
                        ramCache.clear();
                        if (videoDecoder.open(cleanVPath, width, height)) {
                            hasDecoderVideo.store(true, std::memory_order_release);
                            activeVideoPath = cleanVPath;
                            shouldSeek.store(true, std::memory_order_release);
                            playbackCv.notify_all();
                        }
                    }
                }

                if (jsonStr.find("\"action\":\"stop\"") != std::string::npos ||
                    jsonStr.find("\"action\": \"stop\"") != std::string::npos) {
                    g_running = false;
                    isPlaying.store(false, std::memory_order_release);
                    needClockReset.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                    break;
                } else if (jsonStr.find("\"action\":\"play\"") != std::string::npos ||
                    jsonStr.find("\"action\": \"play\"") != std::string::npos) {
                    bool loopVal = extract_bool("loop", false);
                    isLooping.store(loopVal, std::memory_order_release);
                    double spdVal = extract_double("speed", 1.0);
                    playbackSpeed.store(spdVal, std::memory_order_release);
                    needClockReset.store(true, std::memory_order_release);
                    double seekT = extract_double("time", -1.0);
                    if (seekT >= 0.0) {
                        targetSeekTime.store(seekT, std::memory_order_release);
                        shouldSeek.store(true, std::memory_order_release);
                    }
                    isPlaying.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                } else if (jsonStr.find("\"action\":\"pause\"") != std::string::npos ||
                           jsonStr.find("\"action\": \"pause\"") != std::string::npos) {
                    double seekT = extract_double("time", -1.0);
                    if (seekT >= 0.0) {
                        targetSeekTime.store(seekT, std::memory_order_release);
                        shouldSeek.store(true, std::memory_order_release);
                    }
                    isPlaying.store(false, std::memory_order_release);
                    needClockReset.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                } else if (jsonStr.find("\"action\":\"seek\"") != std::string::npos ||
                           jsonStr.find("\"action\": \"seek\"") != std::string::npos) {
                    double seekT = extract_double("time", 0.0);
                    targetSeekTime.store(seekT, std::memory_order_release);
                    shouldSeek.store(true, std::memory_order_release);
                    needClockReset.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                } else if (jsonStr.find("\"action\":\"speed\"") != std::string::npos ||
                           jsonStr.find("\"action\": \"speed\"") != std::string::npos) {
                    double spdVal = extract_double("speed", 1.0);
                    playbackSpeed.store(spdVal, std::memory_order_release);
                    needClockReset.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                }

                // Hot-Reload sync offset — enables live slider calibration (0–16 frames)
                if (jsonStr.find("\"sync_offset_frames\"") != std::string::npos) {
                    double newOffset = extract_double("sync_offset_frames", 1.0);
                    if (newOffset < 0.0) newOffset = 0.0;
                    if (newOffset > 16.0) newOffset = 16.0;
                    syncOffsetFrames.store(newOffset, std::memory_order_release);
                }

                ColorParams newParams;
                std::string newLutPath;
                bool hasLutField = (jsonStr.find("\"lut_path\"") != std::string::npos);
                {
                    std::lock_guard<std::mutex> lock(paramsMutex);
                    newParams = currentParams;
                    newLutPath = currentParams.lut_path;
                    ParseColorParamsJson(jsonStr, newParams, newLutPath);
                    currentParams = newParams;
                }

                if (hasLutField) {
                    bool needLoad = false;
                    {
                        std::lock_guard<std::mutex> lk(lutMutex);
                        needLoad = (!newLutPath.empty() && currentLUT.loaded_path != newLutPath);
                    }
                    if (needLoad) {
                        LUTCube tempLut;
                        if (tempLut.load(newLutPath)) {
                            std::lock_guard<std::mutex> lk(lutMutex);
                            currentLUT = std::move(tempLut);
                        }
                    } else if (newLutPath.empty() && newParams.view_mode == "lut1") {
                        std::lock_guard<std::mutex> lk(lutMutex);
                        if (!currentLUT.loaded_path.empty()) {
                            currentLUT.clear();
                        }
                    }
                }

                // Re-render instant frame if stream is PAUSED / IDLE
                if (!isPlaying.load(std::memory_order_acquire) && hasHeldRawFrame.load(std::memory_order_acquire)) {
                    int currentlyDisplayed = displayedIndex.load(std::memory_order_acquire);
                    if (currentlyDisplayed >= 0 && currentlyDisplayed < NUM_BUFFERS) {
                        std::lock_guard<std::mutex> lk(heldRawMutex);
                        RenderFrameParallel(heldRawFrame.data(), frameDataPtrs[currentlyDisplayed], newParams);
                    }
                }
            }
        }
        closesocket(udpSock);
    });

    // ─── Main Ingest Loop: TCP Socket Server (127.0.0.1:9098) + stdin fallback ────
    SOCKET tcpServerSock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (tcpServerSock != INVALID_SOCKET) {
        BOOL opt = TRUE;
        setsockopt(tcpServerSock, SOL_SOCKET, SO_REUSEADDR, (const char*)&opt, sizeof(opt));

        sockaddr_in saddr;
        std::memset(&saddr, 0, sizeof(saddr));
        saddr.sin_family = AF_INET;
        saddr.sin_addr.s_addr = inet_addr("127.0.0.1");
        saddr.sin_port = htons(9098);

        if (bind(tcpServerSock, (sockaddr*)&saddr, sizeof(saddr)) == 0) {
            listen(tcpServerSock, 5);
        } else {
            std::cerr << "[DeckLink Engine] Warning: Failed to bind TCP socket 9098 (WSAGetLastError: " 
                      << WSAGetLastError() << ")" << std::endl;
            closesocket(tcpServerSock);
            tcpServerSock = INVALID_SOCKET;
        }
    }

    // Handshake line expected by api/decklink_manager.py (stdout parity with
    // the macOS engine). Reaching here means EnableVideoOutput() above
    // succeeded — a failure exits early with code 1.
    std::cout << "SDI Hardware Output ENABLED" << std::endl;

    // Signal Python: Engine is ready
    std::cout << "READY" << std::endl;
    fflush(stdout);
    std::cerr << "[DeckLink Engine] Scheduled SDI Output ACTIVE (Windows COM) — The Bridge 2.0 (Direct C++ Decoder + UDP Port "
              << udpPort << ") | Device " << targetDeviceIndex << " (" << modeStr << " " << width << "x" << height << ")" << std::endl;

    // Dedicated Thread for Direct C++ Video Playback (The Bridge 2.0)
    std::vector<uint8_t> rawVideoBuf(frameSize, 0);

    std::thread videoPlaybackThread([&]() {
        using clock = std::chrono::steady_clock;
        clock::time_point playStartTime = clock::now();
        double playStartPts = 0.0;
        int64_t framesPlayed = 0;
        // seekAccurate() INCOMPLETE (decode budget/time cap) progress tracking:
        // give up only after 3 consecutive ticks where the decoder made no progress.
        double lastWalkPts = -1.0;
        int incompleteStreak = 0;

        auto pushHardwareFrame = [&]() {
            int writeSlot = -1;
            {
                std::unique_lock<std::mutex> lock(queueMutex);
                // Bounded wait (~2 frame periods). The old untimed wait could wedge
                // the transport thread forever if the DeckLink completion callback
                // stopped consuming (output stopped / driver hiccup): the thread
                // would sleep with isPlaying still true and no wakeup ever coming.
                // On timeout the frame is simply dropped — the SDI output holds the
                // last picture while the decoder keeps running.
                queueCv.wait_for(lock, std::chrono::milliseconds(40), [&]() {
                    return !g_running || (!freeSlots.empty() && readyQueue.size() < 2) || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                });
                if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed)) return;
                if (!freeSlots.empty() && readyQueue.size() < 2) {
                    writeSlot = freeSlots.front();
                    freeSlots.pop();
                }
            }

            if (writeSlot >= 0) {
                ColorParams activeParams;
                {
                    std::lock_guard<std::mutex> plk(paramsMutex);
                    activeParams = currentParams;
                }

                RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);

                {
                    std::lock_guard<std::mutex> lock(queueMutex);
                    readyQueue.push(writeSlot);
                    queueCv.notify_all();
                }
            }
        };

        // seekAccurate() budget-cap (SEEK_INCOMPLETE) bookkeeping: only give up after
        // 3 consecutive attempts where the decoder position did not advance at all.
        auto noteIncomplete = [&](double pts) -> bool {
            if (lastWalkPts >= 0.0 && std::abs(pts - lastWalkPts) < 1e-9) {
                incompleteStreak++;
            } else {
                incompleteStreak = 0;
            }
            lastWalkPts = pts;
            if (incompleteStreak < 3) return false;
            incompleteStreak = 0;
            lastWalkPts = -1.0;
            return true;
        };

        while (g_running) {
            // 1. Check if seeking requested
            if (shouldSeek.exchange(false, std::memory_order_acq_rel)) {
                double sTime = targetSeekTime.load(std::memory_order_acquire);
                std::lock_guard<std::mutex> lk(decoderMutex);
                if (hasDecoderVideo.load(std::memory_order_acquire)) {
                    int seekReason = SEEK_OK;
                    if (videoDecoder.seekAccurate(sTime, rawVideoBuf.data(), &ramCache, &shouldSeek, &seekReason)) {
                        {
                            std::lock_guard<std::mutex> hlk(heldRawMutex);
                            std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                            hasHeldRawFrame.store(true, std::memory_order_release);
                        }

                        // Grab free slot to push frame immediately to SDI
                        int writeSlot = -1;
                        {
                            std::unique_lock<std::mutex> lock(queueMutex);
                            int held = displayedIndex.load(std::memory_order_relaxed);
                            while (!readyQueue.empty()) {
                                int s = readyQueue.front();
                                readyQueue.pop();
                                if (s >= 0 && s != held && inFlight[s] == 0) {
                                    freeSlots.push(s);
                                }
                            }
                            if (!freeSlots.empty()) {
                                writeSlot = freeSlots.front();
                                freeSlots.pop();
                            }
                        }
                        if (writeSlot < 0) {
                            std::unique_lock<std::mutex> lock(queueMutex);
                            queueCv.wait_for(lock, std::chrono::milliseconds(40), [&]() {
                                return !freeSlots.empty();
                            });
                            if (!freeSlots.empty()) {
                                writeSlot = freeSlots.front();
                                freeSlots.pop();
                            }
                        }
                        if (writeSlot >= 0) {
                            ColorParams activeParams;
                            {
                                std::lock_guard<std::mutex> plk(paramsMutex);
                                activeParams = currentParams;
                            }
                            RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                            {
                                std::lock_guard<std::mutex> qlk(queueMutex);
                                readyQueue.push(writeSlot);
                                queueCv.notify_all();
                            }
                        } else {
                            int currentlyDisplayed = displayedIndex.load(std::memory_order_acquire);
                            if (currentlyDisplayed >= 0 && currentlyDisplayed < NUM_BUFFERS) {
                                ColorParams activeParams;
                                {
                                    std::lock_guard<std::mutex> plk(paramsMutex);
                                    activeParams = currentParams;
                                }
                                RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[currentlyDisplayed], activeParams);
                            }
                        }

                        playStartTime = clock::now();
                        playStartPts = videoDecoder.current_pts_sec;
                        framesPlayed = 0;
                        lastWalkPts = -1.0;
                        incompleteStreak = 0;
                        needClockReset.store(false, std::memory_order_release);
                    } else if (seekReason == SEEK_INTERRUPTED) {
                        // A newer seek/pause superseded this walk while decoding:
                        // restart so the top of the loop re-reads shouldSeek.
                        continue;
                    } else if (seekReason == SEEK_INCOMPLETE && !shouldSeek.load(std::memory_order_acquire)) {
                        // Budget/time cap mid-seek (long GOP), NOT EOF: retry the same
                        // target while the decoder still makes progress. If it is wedged,
                        // noteIncomplete() returns true and we fall through (legacy
                        // behavior: the held frame stays on the previous picture).
                        if (!noteIncomplete(videoDecoder.current_pts_sec)) {
                            shouldSeek.store(true, std::memory_order_release);
                            continue;
                        }
                    }
                }
            }

            // 2. Wait when paused or idle
            if (!isPlaying.load(std::memory_order_acquire) || !hasDecoderVideo.load(std::memory_order_acquire)) {
                needClockReset.store(true, std::memory_order_release);
                std::unique_lock<std::mutex> lk(playbackCvMutex);
                playbackCv.wait_for(lk, std::chrono::milliseconds(20), [&]() {
                    return !g_running || isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                });
                continue;
            }

            double curSpd = playbackSpeed.load(std::memory_order_acquire);
            if (std::abs(curSpd) < 0.001) {
                std::unique_lock<std::mutex> lk(playbackCvMutex);
                playbackCv.wait_for(lk, std::chrono::milliseconds(20));
                continue;
            }

            if (curSpd > 0.0) {
                // ─── 3A. FORWARD PLAYBACK (1x, 2x, 4x, 8x shuttle) ───
                if (needClockReset.exchange(false, std::memory_order_acq_rel)) {
                    playStartTime = clock::now();
                    playStartPts = videoDecoder.current_pts_sec;
                    framesPlayed = 0;
                    lastWalkPts = -1.0;
                    incompleteStreak = 0;
                }

                bool gotFrame = false;
                double framePts = 0.0;
                double fileFps = 25.0;
                int seekReason = SEEK_OK;
                {
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    fileFps = videoDecoder.getFramerate();
                    if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) {
                        fileFps = (double)timeScale / (double)frameDuration;
                    }
                    if (curSpd > 1.05) {
                        double frameStep = (1.0 / fileFps) * curSpd;
                        double targetFwdSec = videoDecoder.current_pts_sec + frameStep;

                        if (videoDecoder.duration_sec > 0.0 && targetFwdSec >= videoDecoder.duration_sec) {
                            if (isLooping.load(std::memory_order_acquire)) {
                                targetFwdSec = 0.0;
                                needClockReset.store(true, std::memory_order_release);
                            } else {
                                targetFwdSec = videoDecoder.duration_sec;
                                isPlaying.store(false, std::memory_order_release);
                                needClockReset.store(true, std::memory_order_release);
                            }
                        }

                        gotFrame = videoDecoder.seekAccurate(targetFwdSec, rawVideoBuf.data(), &ramCache, &shouldSeek, &seekReason);
                        framePts = videoDecoder.current_pts_sec;
                    } else {
                        gotFrame = videoDecoder.decodeNextFrame(rawVideoBuf.data());
                        framePts = videoDecoder.current_pts_sec;
                        if (gotFrame) {
                            int64_t f_idx = (int64_t)std::round(framePts * fileFps);
                            ramCache.put(f_idx, framePts, rawVideoBuf.data(), frameSize);
                        }
                    }
                }

                if (gotFrame) {
                    framesPlayed++;
                    {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }

                    // Precise Framerate Clock Pacing (Wall-Clock Synchronization)
                    // The display rate to the DeckLink output is 1 display frame per hardware VSYNC (1.0 / fileFps).
                    double frameDur = 1.0 / fileFps;
                    double expectedElapsed = (double)framesPlayed * frameDur;
                    double syncOffsetSec = syncOffsetFrames.load(std::memory_order_relaxed) * (1.0 / fileFps);
                    auto targetWallClock = playStartTime + std::chrono::duration<double>(expectedElapsed + syncOffsetSec);
                    auto now = clock::now();

                    if (targetWallClock > now) {
                        std::unique_lock<std::mutex> plk(playbackCvMutex);
                        playbackCv.wait_until(plk, targetWallClock, [&]() {
                            return !g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                        });
                    }

                    if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed)) {
                        continue;
                    }

                    pushHardwareFrame();
                } else if (seekReason == SEEK_INTERRUPTED) {
                    // Superseded by a newer seek/pause: restart so the top of the loop
                    // re-reads shouldSeek instead of treating this as end-of-stream.
                    continue;
                } else if (seekReason == SEEK_INCOMPLETE) {
                    // Decode budget/time cap (long GOP) — NOT end of file. Keep the
                    // transport alive as long as the decoder still makes progress
                    // toward the target; only after 3 no-progress ticks fall back to
                    // the legacy terminal handling instead of livelocking.
                    if (noteIncomplete(framePts)) {
                        if (isLooping.load(std::memory_order_acquire)) {
                            std::lock_guard<std::mutex> lk(decoderMutex);
                            videoDecoder.seekAccurate(0.0, rawVideoBuf.data(), &ramCache);
                            needClockReset.store(true, std::memory_order_release);
                        } else {
                            isPlaying.store(false, std::memory_order_release);
                            needClockReset.store(true, std::memory_order_release);
                        }
                    } else {
                        // Brief interruptible pause so a seek/pause can preempt the retry.
                        std::unique_lock<std::mutex> plk(playbackCvMutex);
                        playbackCv.wait_for(plk, std::chrono::milliseconds(5), [&]() {
                            return !g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                        });
                    }
                } else {
                    // True EOF (seekReason == SEEK_EOF, or decodeNextFrame ran out).
                    if (isLooping.load(std::memory_order_acquire)) {
                        std::lock_guard<std::mutex> lk(decoderMutex);
                        videoDecoder.seekAccurate(0.0, rawVideoBuf.data(), &ramCache);
                        needClockReset.store(true, std::memory_order_release);
                    } else {
                        isPlaying.store(false, std::memory_order_release);
                        needClockReset.store(true, std::memory_order_release);
                    }
                }
            } else {
                // ─── 3B. REVERSE PLAYBACK (-1x, -2x, -4x, -8x shuttle) ───
                if (needClockReset.exchange(false, std::memory_order_acq_rel)) {
                    playStartTime = clock::now();
                    playStartPts = videoDecoder.current_pts_sec;
                    framesPlayed = 0;
                    lastWalkPts = -1.0;
                    incompleteStreak = 0;
                }

                double absSpd = std::abs(curSpd);
                double fileFps = 25.0;
                bool gotFrame = false;
                double framePts = 0.0;
                int seekReason = SEEK_OK;
                {
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    fileFps = videoDecoder.getFramerate();
                    if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) {
                        fileFps = (double)timeScale / (double)frameDuration;
                    }
                    double frameStep = (1.0 / fileFps) * absSpd;
                    double targetRevSec = videoDecoder.current_pts_sec - frameStep;

                    if (targetRevSec < 0.0) {
                        if (isLooping.load(std::memory_order_acquire)) {
                            targetRevSec = (videoDecoder.duration_sec > frameStep) ? (videoDecoder.duration_sec - frameStep) : 0.0;
                            needClockReset.store(true, std::memory_order_release);
                        } else {
                            targetRevSec = 0.0;
                            isPlaying.store(false, std::memory_order_release);
                            needClockReset.store(true, std::memory_order_release);
                        }
                    }

                    gotFrame = videoDecoder.seekAccurate(targetRevSec, rawVideoBuf.data(), &ramCache, &shouldSeek, &seekReason);
                    framePts = videoDecoder.current_pts_sec;
                }

                if (gotFrame) {
                    framesPlayed++;
                    {
                        std::lock_guard<std::mutex> hlk(heldRawMutex);
                        std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                        hasHeldRawFrame.store(true, std::memory_order_release);
                    }

                    // Precise Framerate Clock Pacing for reverse
                    double frameDur = 1.0 / fileFps;
                    double expectedElapsed = (double)framesPlayed * frameDur;
                    auto targetWallClock = playStartTime + std::chrono::duration<double>(expectedElapsed);
                    auto now = clock::now();

                    if (targetWallClock > now) {
                        std::unique_lock<std::mutex> plk(playbackCvMutex);
                        playbackCv.wait_until(plk, targetWallClock, [&]() {
                            return !g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                        });
                    }

                    if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed)) {
                        continue;
                    }

                    pushHardwareFrame();
                } else if (seekReason == SEEK_INTERRUPTED) {
                    // Superseded by a newer seek/pause: re-read shouldSeek at loop top.
                    continue;
                } else if (seekReason == SEEK_INCOMPLETE) {
                    // Budget/time cap mid-reverse (long-GOP keyframe walk) — NOT EOF.
                    // Keep stepping as long as the decoder makes progress toward the
                    // target; 3 no-progress ticks fall back to the legacy stop instead
                    // of livelocking the thread.
                    if (noteIncomplete(framePts)) {
                        // Diagnostic: this stop is silent otherwise — the GUI keeps
                        // its reverse mirror running while SDI holds the last frame
                        // ("reverse rate naik → kadang jadi still"). stdout (flushed)
                        // so the backend log-forwarder captures it, like the READY line.
                        std::cout << "[DeckLink Engine] REVERSE STOPPED: seek-incomplete streak at t="
                                  << framePts << "s (speed=" << curSpd << ")" << std::endl;
                        isPlaying.store(false, std::memory_order_release);
                        needClockReset.store(true, std::memory_order_release);
                    } else {
                        std::unique_lock<std::mutex> plk(playbackCvMutex);
                        playbackCv.wait_for(plk, std::chrono::milliseconds(5), [&]() {
                            return !g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                        });
                    }
                } else {
                    std::cout << "[DeckLink Engine] REVERSE STOPPED: seek failed (reason="
                              << seekReason << ") at t=" << framePts << "s (speed="
                              << curSpd << ")" << std::endl;
                    isPlaying.store(false, std::memory_order_release);
                    needClockReset.store(true, std::memory_order_release);
                }
            }
        }
    });

    _setmode(_fileno(stdin), _O_BINARY);
    std::vector<uint8_t> rawReadBuf(frameSize);

    while (g_running) {
        SOCKET clientSock = INVALID_SOCKET;
        if (tcpServerSock != INVALID_SOCKET) {
            fd_set readFds;
            FD_ZERO(&readFds);
            FD_SET(tcpServerSock, &readFds);
            timeval tv;
            tv.tv_sec = 0;
            tv.tv_usec = 50000; // 50ms timeout
            int sel = select(0, &readFds, nullptr, nullptr, &tv);
            if (sel > 0 && FD_ISSET(tcpServerSock, &readFds)) {
                clientSock = accept(tcpServerSock, nullptr, nullptr);
            }
            if (clientSock == INVALID_SOCKET) {
                if (!g_running) break;
                DWORD bytesAvail = 0;
                HANDLE hStdin = GetStdHandle(STD_INPUT_HANDLE);
                if (PeekNamedPipe(hStdin, NULL, 0, NULL, &bytesAvail, NULL) && bytesAvail >= frameSize) {
                    // stdin has frame data
                } else {
                    std::this_thread::sleep_for(std::chrono::milliseconds(20));
                    continue;
                }
            } else {
                DWORD zeroTimeout = 0;
                setsockopt(clientSock, SOL_SOCKET, SO_RCVTIMEO, (const char*)&zeroTimeout, sizeof(zeroTimeout));
                int rcvBufSize = 16 * 1024 * 1024;
                setsockopt(clientSock, SOL_SOCKET, SO_RCVBUF, (const char*)&rcvBufSize, sizeof(rcvBufSize));
            }
        }

        while (g_running) {
            size_t bytesRead = 0;
            while (bytesRead < frameSize && g_running) {
                if (clientSock != INVALID_SOCKET) {
                    int r = recv(clientSock, (char*)rawReadBuf.data() + bytesRead, (int)(frameSize - bytesRead), 0);
                    if (r < 0) {
                        int err = WSAGetLastError();
                        if (err == WSAEINTR || err == WSAEWOULDBLOCK) continue;
                        break;
                    } else if (r == 0) {
                        break;
                    }
                    bytesRead += r;
                } else {
                    int r = _read(_fileno(stdin), rawReadBuf.data() + bytesRead, (unsigned int)(frameSize - bytesRead));
                    if (r <= 0) break;
                    bytesRead += r;
                }
            }

            if (bytesRead != frameSize) {
                break;
            }

            {
                auto nowMs = (uint64_t)std::chrono::duration_cast<std::chrono::milliseconds>(
                    std::chrono::steady_clock::now().time_since_epoch()).count();
                lastFrameReceivedTimeMs.store(nowMs, std::memory_order_release);
                std::lock_guard<std::mutex> lk(heldRawMutex);
                std::memcpy(heldRawFrame.data(), rawReadBuf.data(), frameSize);
                hasHeldRawFrame.store(true, std::memory_order_release);
            }

            int writeSlot = -1;
            {
                std::unique_lock<std::mutex> lock(queueMutex);
                // Bounded wait: a stalled completion callback must not wedge the
                // feeder (and with it the upstream pipeline) forever — drop this
                // frame after 100 ms instead and keep draining the feed.
                queueCv.wait_for(lock, std::chrono::milliseconds(100), [&]() {
                    return !g_running || !freeSlots.empty();
                });
                if (!g_running) break;
                if (freeSlots.empty()) continue;
                writeSlot = freeSlots.front();
                freeSlots.pop();
            }

            ColorParams activeParams;
            {
                std::lock_guard<std::mutex> lock(paramsMutex);
                activeParams = currentParams;
            }

            RenderFrameParallel(rawReadBuf.data(), frameDataPtrs[writeSlot], activeParams);

            {
                std::lock_guard<std::mutex> lock(queueMutex);
                readyQueue.push(writeSlot);
            }
        }

        if (clientSock != INVALID_SOCKET) {
            closesocket(clientSock);
            clientSock = INVALID_SOCKET;
        }
    }

    if (tcpServerSock != INVALID_SOCKET) {
        closesocket(tcpServerSock);
    }

    // ─── Cleanup ───────────────────────────────────────────────────────────
    g_running = false;
    playbackCv.notify_all();
    queueCv.notify_all();
    if (videoPlaybackThread.joinable()) videoPlaybackThread.join();
    if (udpThread.joinable()) udpThread.join();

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
    WSACleanup();
    CoUninitialize();
    std::cerr << "[DeckLink Engine] SDI Output RELEASED cleanly." << std::endl;

    return 0;
}

// ─── main ─────────────────────────────────────────────────────────────────

int main(int argc, char** argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stdin, NULL, _IONBF, 0);

    if (argc < 2) {
        std::cerr << "Usage: decklink_output_engine.exe --list\n"
                  << "       decklink_output_engine.exe --stream <device_index> <mode_name> [--noflip] [--udp-port <port>] [--video <path>]\n"
                  << "       decklink_output_engine.exe --test <device_index> <mode_name>\n";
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
        std::string initialVideoPath = "";
        for (int i = 4; i < argc; ++i) {
            std::string flag(argv[i]);
            if (flag == "--noflip") noFlip = true;
            if (flag == "--udp-port" && i + 1 < argc) {
                udpPort = std::stoi(argv[++i]);
            }
            if (flag == "--video" && i + 1 < argc) {
                initialVideoPath = argv[++i];
            }
        }
        return RunStream(devIdx, mode, noFlip, udpPort, initialVideoPath);
    } else if (arg1 == "--test") {
        int devIdx  = (argc > 2) ? std::stoi(argv[2]) : 0;
        std::string mode = (argc > 3) ? argv[3] : "1080p25";

        CoInitializeEx(NULL, COINIT_MULTITHREADED);
        IDeckLinkIterator* iterator = nullptr;
        HRESULT hr = CoCreateInstance(CLSID_CDeckLinkIterator, NULL, CLSCTX_ALL, IID_IDeckLinkIterator, (void**)&iterator);
        if (FAILED(hr) || !iterator) {
            CoUninitialize();
            return 1;
        }

        IDeckLink* deckLink = nullptr;
        int currentIdx = 0;
        IDeckLink* targetDevice = nullptr;

        while (iterator->Next(&deckLink) == S_OK && deckLink) {
            if (currentIdx == devIdx) { targetDevice = deckLink; break; }
            deckLink->Release();
            currentIdx++;
        }
        iterator->Release();
        if (!targetDevice) {
            CoUninitialize();
            return 1;
        }

        IDeckLinkOutput* out = nullptr;
        HRESULT hrOut = targetDevice->QueryInterface(IID_IDeckLinkOutput, (void**)&out);
        if (FAILED(hrOut) || !out) {
            hrOut = targetDevice->QueryInterface(IID_IDeckLinkOutput_v15_3_1, (void**)&out);
        }
        if (FAILED(hrOut) || !out) {
            hrOut = targetDevice->QueryInterface(IID_IDeckLinkOutput_v14_2_1, (void**)&out);
        }
        if (FAILED(hrOut) || !out) {
            hrOut = targetDevice->QueryInterface(IID_IDeckLinkOutput_v11_4, (void**)&out);
        }
        if (FAILED(hrOut) || !out) {
            hrOut = targetDevice->QueryInterface(IID_IDeckLinkOutput_v10_11, (void**)&out);
        }
        if (FAILED(hrOut) || !out) {
            std::cerr << "[DeckLink Engine] Error: Device index " << devIdx
                      << " does not support IDeckLinkOutput (is connector configured as SDI Output in Desktop Video Setup?). HRESULT: 0x"
                      << std::hex << hrOut << std::dec << std::endl;
            targetDevice->Release();
            CoUninitialize();
            return 1;
        }

        int w = 1920, h = 1080;
        BMDTimeValue fd; BMDTimeScale ts;
        BMDDisplayMode dm = GetDisplayModeFromString(mode, w, h, fd, ts);

        out->EnableVideoOutput(dm, bmdVideoOutputFlagDefault);
        IDeckLinkMutableVideoFrame* vf = nullptr;
        out->CreateVideoFrame(w, h, w * 4, bmdFormat8BitBGRA, bmdFrameFlagDefault, &vf);
        uint8_t* fb = GetVideoFrameBufferPointer(vf);
        if (fb) {
            GenerateColorBars(fb, w, h);
        } else {
            std::cerr << "[DeckLink Engine] Error: GetVideoFrameBufferPointer failed in --test" << std::endl;
        }

        out->DisplayVideoFrameSync(vf);
        std::cout << "{\"status\": \"ok\", \"device\": " << devIdx << ", \"mode\": \"" << mode << "\"}" << std::endl;
        std::this_thread::sleep_for(std::chrono::seconds(2));

        vf->Release();
        out->DisableVideoOutput();
        out->Release();
        targetDevice->Release();
        CoUninitialize();
        return 0;
    }

    return 0;
}

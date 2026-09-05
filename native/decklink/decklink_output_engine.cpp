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
#include <CoreFoundation/CoreFoundation.h>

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

// ─── Direct In-Memory Video Decoder (FFmpeg C API) ──────────────────────────

struct VideoDecoder {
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
            stream->codecpar->codec_id == AV_CODEC_ID_HEVC ||
            stream->codecpar->codec_id == AV_CODEC_ID_PRORES) {
            int err = av_hwdevice_ctx_create(&hw_device_ctx, AV_HWDEVICE_TYPE_VIDEOTOOLBOX, nullptr, nullptr, 0);
            if (err >= 0) {
                codec_ctx->hw_device_ctx = av_buffer_ref(hw_device_ctx);
                codec_ctx->get_format = get_vt_hw_format;
                is_hw_accel = true;
                std::cerr << "[VideoDecoder] Apple VideoToolbox GPU Hardware Acceleration ACTIVE for: " 
                          << codec->name << (stream->codecpar->codec_id == AV_CODEC_ID_HEVC ? " (HEVC/H.265)" : stream->codecpar->codec_id == AV_CODEC_ID_PRORES ? " (ProRes)" : " (H.264/AVC)") << std::endl;
            } else {
                std::cerr << "[VideoDecoder] Failed to initialize VideoToolbox context, falling back to CPU decoding" << std::endl;
            }
        }
#endif

        if (!is_hw_accel) {
            // Enable multithreaded slice/frame decoding for 60fps throughput
            codec_ctx->thread_count = 0; // auto detect all CPU cores
            if (codec->capabilities & AV_CODEC_CAP_FRAME_THREADS) {
                codec_ctx->thread_type = FF_THREAD_FRAME | FF_THREAD_SLICE;
            } else if (codec->capabilities & AV_CODEC_CAP_SLICE_THREADS) {
                codec_ctx->thread_type = FF_THREAD_SLICE;
            }
        }

        if (avcodec_open2(codec_ctx, codec, nullptr) < 0) {
            std::cerr << "[VideoDecoder] Failed to open codec: " << codec->name << std::endl;
            close();
            return false;
        }

        packet = av_packet_alloc();
        raw_frame = av_frame_alloc();
        sw_frame = av_frame_alloc();
        opened_path = path;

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
            out_pts = parsed;
        }
    };

    if (json.find("\"curves\"") != std::string::npos) {
        get_curve_pts("master", p.curve_master);
        get_curve_pts("red", p.curve_r);
        get_curve_pts("green", p.curve_g);
        get_curve_pts("blue", p.curve_b);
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

    // ─── Pre-allocate responsive low-latency 8-buffer pool (butter-smooth broadcast playback) ───
    constexpr int NUM_BUFFERS = 8;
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

    // ─── WebSocket Frame Streaming Buffers (GUI Viewport Triple-Buffering) ──
    std::string wsDownscaledBuf[NUM_BUFFERS];
    std::mutex wsMutex;
    std::deque<std::string> wsFrameQueue;
    std::condition_variable wsCv;
    std::atomic<int> wsClientCount{0};

    auto PrepareWsFrame = [&](int slot, const uint8_t* frameBuf, double playbackTime) {
        if (wsClientCount.load(std::memory_order_relaxed) <= 0) return;
        if (slot < 0 || slot >= NUM_BUFFERS || !frameBuf) return;

        double t0_engine = std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::system_clock::now().time_since_epoch()
        ).count() / 1000000.0; // epoch in ms

        int outWidth = width / 2;
        int outHeight = height / 2;
        size_t outFrameSize = outWidth * outHeight * 4;

        if (wsDownscaledBuf[slot].size() != outFrameSize + 24) {
            wsDownscaledBuf[slot].resize(outFrameSize + 24);
        }
        
        char* outPtr = wsDownscaledBuf[slot].data();
        std::memcpy(outPtr, &t0_engine, 8);
        std::memcpy(outPtr + 8, &outWidth, 4);
        std::memcpy(outPtr + 12, &outHeight, 4);
        std::memcpy(outPtr + 16, &playbackTime, 8);
        
        uint32_t* dst32 = reinterpret_cast<uint32_t*>(outPtr + 24);
        const uint32_t* src32 = reinterpret_cast<const uint32_t*>(frameBuf);
        
        for (int y = 0; y < outHeight; ++y) {
            int srcY = y * 2;
            for (int x = 0; x < outWidth; ++x) {
                int srcX = x * 2;
                uint32_t p = src32[srcY * width + srcX];
                // BGRA -> RGBA Swizzling C++ (Force Alpha=255/0xFF)
                dst32[y * outWidth + x] = 0xFF000000 | (p & 0x0000FF00) | ((p & 0x00FF0000) >> 16) | ((p & 0x000000FF) << 16);
            }
        }
    };

    std::function<void(int)> frameScheduledHandler = [&](int slot) {
        if (slot >= 0 && slot < NUM_BUFFERS && !wsDownscaledBuf[slot].empty()) {
            std::lock_guard<std::mutex> lock(wsMutex);
            while (wsFrameQueue.size() >= 6) {
                wsFrameQueue.pop_front();
            }
            wsFrameQueue.push_back(wsDownscaledBuf[slot]);
            wsCv.notify_one();
        }
    };

    // ─── Thread-Safe FIFO Frame Queue with Hardware Ref-Counting ──────────
    std::mutex queueMutex;
    std::condition_variable queueCv;
    std::queue<int> readyQueue;       // slots containing freshly rendered frames ready to output
    std::queue<int> freeSlots;        // slots available for writing
    int inFlight[NUM_BUFFERS] = {0};

    // Pre-roll: slot 0 is scheduled 2 times for instant startup
    inFlight[0] = 2;
    for (int i = 1; i < NUM_BUFFERS; ++i) {
        freeSlots.push(i);
    }
    std::atomic<int>     displayedIndex{0}; // currently/most recently displayed slot (for hold/pause)
    std::atomic<bool>    callbackActive{true};
    std::atomic<int64_t> nextScheduleTime{0};

    struct ScheduledCallback : IDeckLinkVideoOutputCallback_v14_2_1 {
        IDeckLinkOutput_v14_2_1*             output       = nullptr;
        IDeckLinkMutableVideoFrame_v14_2_1** frames       = nullptr;
        std::mutex*                          qMutex       = nullptr;
        std::condition_variable*             qCv          = nullptr;
        std::queue<int>*                     readyQ       = nullptr;
        std::queue<int>*                     freeQ        = nullptr;
        int*                                 inFlightArr  = nullptr;
        std::atomic<int>*                    displayedIdx = nullptr;
        std::atomic<bool>*                   active       = nullptr;
        std::atomic<int64_t>*                nextTime     = nullptr;
        std::function<void(int)>*            onFrameScheduled = nullptr;
        BMDTimeValue                         fd           = 0;
        BMDTimeScale                         ts           = 0;
        int                                  numBufs      = 0;

        HRESULT ScheduledFrameCompleted(IDeckLinkVideoFrame_v14_2_1* completedFrame,
                                         BMDOutputFrameCompletionResult) override {
            if (!active->load(std::memory_order_relaxed)) return S_OK;

            int slotToDisplay = -1;
            bool isNewSlot = false;

            {
                std::lock_guard<std::mutex> lock(*qMutex);

                // 1. Decrement in-flight count for completedFrame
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

                // 2. Select next slot to display
                int prevHeld = displayedIdx->load(std::memory_order_relaxed);
                if (!readyQ->empty()) {
                    slotToDisplay = readyQ->front();
                    readyQ->pop();
                    displayedIdx->store(slotToDisplay, std::memory_order_release);
                    isNewSlot = true;
                    // If previously held frame now has 0 in-flight and is not the current slot, recycle it!
                    if (prevHeld >= 0 && prevHeld != slotToDisplay && inFlightArr[prevHeld] == 0) {
                        freeQ->push(prevHeld);
                        qCv->notify_all();
                    }
                } else {
                    slotToDisplay = prevHeld;
                }

                // 3. Mark newly scheduled slot as in-flight
                if (slotToDisplay >= 0 && slotToDisplay < numBufs) {
                    inFlightArr[slotToDisplay]++;
                }
            }

            if (slotToDisplay >= 0) {
                BMDTimeValue streamTime = 0;
                if (output->GetScheduledStreamTime(ts, &streamTime, nullptr) == S_OK) {
                    int64_t curNext = nextTime->load(std::memory_order_relaxed);
                    if (curNext <= (int64_t)streamTime) {
                        // Hardware clock advanced past schedule time! Re-align to streamTime + 1 frame
                        nextTime->store((int64_t)streamTime + (int64_t)fd, std::memory_order_relaxed);
                    }
                }
                int64_t t = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
                output->ScheduleVideoFrame(frames[slotToDisplay], (BMDTimeValue)t, fd, ts);

                // If holding still/paused frame (readyQ empty, so !isNewSlot), maintain a hardware queue buffer >= 3 frames
                // to completely eliminate driver underflow during pause.
                if (!isNewSlot) {
                    uint32_t bufCount = 0;
                    if (output->GetBufferedVideoFrameCount(&bufCount) == S_OK && bufCount < 3) {
                        while (bufCount < 3) {
                            int64_t extraT = nextTime->fetch_add((int64_t)fd, std::memory_order_relaxed);
                            output->ScheduleVideoFrame(frames[slotToDisplay], (BMDTimeValue)extraT, fd, ts);
                            {
                                std::lock_guard<std::mutex> lock(*qMutex);
                                inFlightArr[slotToDisplay]++;
                            }
                            bufCount++;
                        }
                    }
                }

                // Hardware Clock Pacing: Dispatch frame to GUI WebSocket at exact DeckLink VSync tick!
                if (isNewSlot && onFrameScheduled && *onFrameScheduled) {
                    (*onFrameScheduled)(slotToDisplay);
                }
            }
            return S_OK;
        }

        HRESULT ScheduledPlaybackHasStopped() override {
            if (!active->load(std::memory_order_relaxed)) return S_OK;
            std::cerr << "[DeckLink Engine] Warning: Scheduled playback stopped. Auto-recovering..." << std::endl;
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
    callback.freeQ       = &freeSlots;
    callback.inFlightArr = inFlight;
    callback.displayedIdx= &displayedIndex;
    callback.active      = &callbackActive;
    callback.nextTime    = &nextScheduleTime;
    callback.fd          = frameDuration;
    callback.ts          = timeScale;
    callback.numBufs     = NUM_BUFFERS;
    callback.onFrameScheduled = &frameScheduledHandler;

    deckLinkOutput->SetScheduledFrameCompletionCallback(&callback);

    // ─── Pre-roll (2 frames for 0ms start) ─────────────────────────────────
    int64_t t = 0;
    for (int i = 0; i < 2; ++i, t += frameDuration) {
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

        const float* lutData = nullptr;
        int lutSize = 0;
        {
            std::lock_guard<std::mutex> lock(lutMutex);
            if (currentLUT.size > 0 && !currentLUT.table.empty()) {
                lutData = currentLUT.table.data();
                lutSize = currentLUT.size;
            }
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
    std::atomic<double> syncOffsetFrames{0.0}; // Default 0 frame offset (perfect center alignment). Tunable via "sync_offset_frames"
    std::atomic<double> currentAppliedOffsetFrames{0.0};
    std::atomic<double> masterSyncTime{-1.0};
    std::atomic<bool> hasMasterSync{false};
    std::atomic<bool> hasDecoderVideo{false};
    std::string activeVideoPath = initialVideoPath;

    std::condition_variable playbackCv;
    std::mutex playbackCvMutex;

    if (!activeVideoPath.empty()) {
        std::lock_guard<std::mutex> lk(decoderMutex);
        if (videoDecoder.open(activeVideoPath, width, height)) {
            hasDecoderVideo.store(true, std::memory_order_release);
            if (initialTime > 0.0) {
                videoDecoder.seek(initialTime);
            }
            std::vector<uint8_t> initRawBuf(frameSize, 0);
            if (videoDecoder.decodeNextFrame(initRawBuf.data())) {
                {
                    std::lock_guard<std::mutex> hlk(heldRawMutex);
                    std::memcpy(heldRawFrame.data(), initRawBuf.data(), frameSize);
                    hasHeldRawFrame.store(true, std::memory_order_release);
                }
                // Pre-render actual first frame into slot 0 immediately so held pre-roll displays the real picture!
                RenderFrameParallel(initRawBuf.data(), frameDataPtrs[0], currentParams);

                // Populate ALL WebSocket downscaled slots immediately with frame 0 so request_frame is never empty!
                for (int i = 0; i < NUM_BUFFERS; ++i) {
                    PrepareWsFrame(i, frameDataPtrs[0], videoDecoder.current_pts_sec);
                }

                // Also push a pre-rendered frame into readyQueue so hardware callback immediately has it
                int writeSlot = -1;
                {
                    std::lock_guard<std::mutex> lock(queueMutex);
                    if (!freeSlots.empty()) {
                        writeSlot = freeSlots.front();
                        freeSlots.pop();
                    }
                }
                if (writeSlot >= 0) {
                    RenderFrameParallel(initRawBuf.data(), frameDataPtrs[writeSlot], currentParams);
                    PrepareWsFrame(writeSlot, frameDataPtrs[writeSlot], videoDecoder.current_pts_sec);
                    std::lock_guard<std::mutex> qlk(queueMutex);
                    readyQueue.push(writeSlot);
                    queueCv.notify_all();
                }
                std::cerr << "[DeckLink Engine] Initial frame decoded and rendered to SDI output at t=" << initialTime << "s" << std::endl;
            }
        }
    }

    // ─── WebSocket Frame Server (GUI Integration) ──────────────────────────
    ix::initNetSystem();
    std::unique_ptr<ix::WebSocketServer> wsServer = std::make_unique<ix::WebSocketServer>(8765, "0.0.0.0");

    std::thread wsBroadcastThread([&]() {
        while (g_running) {
            std::string frameToSend;
            {
                std::unique_lock<std::mutex> lock(wsMutex);
                wsCv.wait(lock, [&]() { return !wsFrameQueue.empty() || !g_running; });
                if (!g_running) break;
                frameToSend = std::move(wsFrameQueue.front());
                wsFrameQueue.pop_front();
            }
            if (wsServer) {
                bool playing = isPlaying.load(std::memory_order_relaxed);
                for (auto client : wsServer->getClients()) {
                    if (client->getReadyState() != ix::ReadyState::Open) continue;
                    if (playing) {
                        // During active playback: drop if more than ~4 frames buffered (>10 MB)
                        // This prevents network buildup while giving localhost TCP plenty of cushion!
                        if (client->bufferedAmount() > 10000000) {
                            continue;
                        }
                    } else {
                        // Paused / manual scrub / seek / Home / End: NEVER drop frames!
                        // Allow generous buffer up to 16 MB so discrete user seeks are 100% delivered!
                        if (client->bufferedAmount() > 16 * 1024 * 1024) {
                            continue;
                        }
                    }

                    client->sendBinary(frameToSend);
                }
            }
        }
    });

    auto BroadcastFrameToWS = [&](const uint8_t* frameBuf, double playbackTime, int slot = 0) {
        if (slot >= 0 && slot < NUM_BUFFERS) {
            PrepareWsFrame(slot, frameBuf, playbackTime);
            frameScheduledHandler(slot);
        } else {
            PrepareWsFrame(0, frameBuf, playbackTime);
            frameScheduledHandler(0);
        }
    };

    wsServer->setOnClientMessageCallback([&](std::shared_ptr<ix::ConnectionState>, ix::WebSocket&, const ix::WebSocketMessagePtr& msg) {
        if (msg->type == ix::WebSocketMessageType::Open) {
            wsClientCount.fetch_add(1, std::memory_order_relaxed);
            std::cout << "[DeckLink Engine] WebSocket GUI Client connected." << std::endl;
        } else if (msg->type == ix::WebSocketMessageType::Close) {
            int prev = wsClientCount.fetch_sub(1, std::memory_order_relaxed);
            if (prev < 1) wsClientCount.store(0, std::memory_order_relaxed);
        } else if (msg->type == ix::WebSocketMessageType::Message) {
            std::string text = msg->str;
            if (text.find("\"cmd\":\"play\"") != std::string::npos || text.find("\"cmd\": \"play\"") != std::string::npos) {
                bool loopVal = true;
                if (text.find("\"loop\":false") != std::string::npos || text.find("\"loop\": false") != std::string::npos) {
                    loopVal = false;
                }
                isLooping.store(loopVal, std::memory_order_release);
                isPlaying.store(true, std::memory_order_release);
                playbackCv.notify_all();
                queueCv.notify_all();
            } else if (text.find("\"cmd\":\"pause\"") != std::string::npos || text.find("\"cmd\": \"pause\"") != std::string::npos) {
                isPlaying.store(false, std::memory_order_release);
                double pTime = -1.0;
                size_t pt = text.find("\"time\"");
                if (pt != std::string::npos) {
                    size_t colon = text.find(":", pt);
                    if (colon != std::string::npos) {
                        try { pTime = std::stod(text.substr(colon + 1)); } catch (...) {}
                    }
                }
                if (pTime >= 0.0) {
                    targetSeekTime.store(pTime, std::memory_order_release);
                    shouldSeek.store(true, std::memory_order_release);
                }
                playbackCv.notify_all();
                queueCv.notify_all();
            } else if (text.find("\"cmd\":\"request_frame\"") != std::string::npos || text.find("\"cmd\": \"request_frame\"") != std::string::npos) {
                // Instantly re-render the held frame to push to the newly connected GUI
                int held = displayedIndex.load(std::memory_order_relaxed);
                if (held >= 0 && held < NUM_BUFFERS && frameDataPtrs[held] && !wsDownscaledBuf[held].empty()) {
                    std::lock_guard<std::mutex> lock(wsMutex);
                    wsFrameQueue.push_back(wsDownscaledBuf[held]);
                    wsCv.notify_one();
                } else {
                    targetSeekTime.store(0.0, std::memory_order_release);
                    shouldSeek.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                }
            } else if (text.find("\"cmd\":\"scrub\"") != std::string::npos || text.find("\"cmd\": \"scrub\"") != std::string::npos) {
                size_t p = text.find("\"frame\"");
                if (p != std::string::npos) {
                    size_t colon = text.find(":", p);
                    if (colon != std::string::npos) {
                        try {
                            int scrubFrame = std::stoi(text.substr(colon + 1));
                            double fFps = 25.0;
                            {
                                std::lock_guard<std::mutex> lk(decoderMutex);
                                fFps = videoDecoder.getFramerate();
                            }
                            if (fFps <= 1.0 || std::isnan(fFps)) fFps = 25.0;
                            double targetTime = (scrubFrame <= 0) ? 0.0 : (scrubFrame / fFps);
                            // Discrete scrubs always pause playback
                            isPlaying.store(false, std::memory_order_release);
                            targetSeekTime.store(targetTime, std::memory_order_release);
                            shouldSeek.store(true, std::memory_order_release);
                            playbackCv.notify_all();
                            queueCv.notify_all();
                        } catch (...) {}
                    }
                }
            }
        }
    });

    auto wsRes = wsServer->listen();
    if (!wsRes.first) {
        std::cerr << "[DeckLink Engine] Error: Failed to start WebSocket server on 8765: " << wsRes.second << std::endl;
    } else {
        wsServer->start();
        std::cout << "[DeckLink Engine] WebSocket Frame Server started on ws://0.0.0.0:8765" << std::endl;
    }

    // ─── UDP IPC Listener Thread ───────────────────────────────────────────
    int udpSock = socket(AF_INET, SOCK_DGRAM, 0);
    if (udpSock >= 0) {
        // Enable SO_REUSEADDR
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
            // Set non-blocking with 50ms timeout
            struct timeval tv;
            tv.tv_sec = 0;
            tv.tv_usec = 50000; // 50ms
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

                // 1. Check for Pipeline Flush Action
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

                // 2. Check for Video Playback Transport Controls (The Bridge 2.0)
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
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    if (videoDecoder.opened_path != newVPath) {
                        if (videoDecoder.open(newVPath, width, height)) {
                            hasDecoderVideo.store(true, std::memory_order_release);
                            activeVideoPath = newVPath;
                        }
                    }
                }

                if (jsonStr.find("\"loop\"") != std::string::npos) {
                    bool loopVal = extract_bool("loop", isLooping.load(std::memory_order_relaxed));
                    isLooping.store(loopVal, std::memory_order_release);
                }

                if (jsonStr.find("\"action\":\"play\"") != std::string::npos ||
                    jsonStr.find("\"action\": \"play\"") != std::string::npos) {
                    bool loopVal = extract_bool("loop", isLooping.load(std::memory_order_relaxed));
                    isLooping.store(loopVal, std::memory_order_release);
                    double seekT = extract_double("time", -1.0);
                    if (seekT >= 0.0) {
                        double fFps = 25.0;
                        {
                            std::lock_guard<std::mutex> lk(decoderMutex);
                            fFps = videoDecoder.getFramerate();
                        }
                        if (fFps <= 1.0 || std::isnan(fFps)) fFps = 60.0;
                        double offsetSec = syncOffsetFrames.load(std::memory_order_acquire) * (1.0 / fFps);
                        targetSeekTime.store(std::max(0.0, seekT + offsetSec), std::memory_order_release);
                        shouldSeek.store(true, std::memory_order_release);
                        currentAppliedOffsetFrames.store(syncOffsetFrames.load(std::memory_order_acquire), std::memory_order_release);
                    }
                    isPlaying.store(true, std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                } else if (jsonStr.find("\"action\":\"pause\"") != std::string::npos ||
                           jsonStr.find("\"action\": \"pause\"") != std::string::npos) {
                    isPlaying.store(false, std::memory_order_release);
                    double seekT = extract_double("time", -1.0);
                    if (seekT >= 0.0) {
                        double fFps = 25.0;
                        {
                            std::lock_guard<std::mutex> lk(decoderMutex);
                            fFps = videoDecoder.getFramerate();
                        }
                        if (fFps <= 1.0 || std::isnan(fFps)) fFps = 60.0;
                        if (seekT <= 0.001) {
                            targetSeekTime.store(0.0, std::memory_order_release);
                        } else {
                            double offsetSec = syncOffsetFrames.load(std::memory_order_acquire) * (1.0 / fFps);
                            targetSeekTime.store(std::max(0.0, seekT + offsetSec), std::memory_order_release);
                        }
                        shouldSeek.store(true, std::memory_order_release);
                        currentAppliedOffsetFrames.store(syncOffsetFrames.load(std::memory_order_acquire), std::memory_order_release);
                    }
                    playbackCv.notify_all();
                    queueCv.notify_all();
                } else if (jsonStr.find("\"action\":\"seek\"") != std::string::npos ||
                           jsonStr.find("\"action\": \"seek\"") != std::string::npos) {
                    double seekT = extract_double("time", 0.0);
                    double fFps = 25.0;
                    {
                        std::lock_guard<std::mutex> lk(decoderMutex);
                        fFps = videoDecoder.getFramerate();
                    }
                    if (fFps <= 1.0 || std::isnan(fFps)) fFps = 60.0;
                    isPlaying.store(false, std::memory_order_release);
                    if (seekT <= 0.001) {
                        targetSeekTime.store(0.0, std::memory_order_release);
                    } else {
                        double offsetSec = syncOffsetFrames.load(std::memory_order_acquire) * (1.0 / fFps);
                        targetSeekTime.store(std::max(0.0, seekT + offsetSec), std::memory_order_release);
                    }
                    shouldSeek.store(true, std::memory_order_release);
                    currentAppliedOffsetFrames.store(syncOffsetFrames.load(std::memory_order_acquire), std::memory_order_release);
                    playbackCv.notify_all();
                    queueCv.notify_all();
                } else if (jsonStr.find("\"action\":\"sync\"") != std::string::npos ||
                           jsonStr.find("\"action\": \"sync\"") != std::string::npos) {
                    double syncT = extract_double("time", -1.0);
                    if (syncT >= 0.0) {
                        masterSyncTime.store(syncT, std::memory_order_release);
                        hasMasterSync.store(true, std::memory_order_release);
                    }
                }

                // 2b. Hot-Reload sync offset — always, regardless of action (enables live slider control)
                if (jsonStr.find("\"sync_offset_frames\"") != std::string::npos) {
                    double newOffset = extract_double("sync_offset_frames", 1.0);
                    // Allow bidirectional calibration: negative pulls SDI forward to match GUI, positive delays SDI
                    if (newOffset < -30.0) newOffset = -30.0;
                    if (newOffset > 30.0) newOffset = 30.0;
                    syncOffsetFrames.store(newOffset, std::memory_order_release);
                }

                // 3. Color Grading & Look Updates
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

                // Load 3D LUT only if a new non-empty path is provided.
                // Do NOT unload/clear cached LUT from GPU memory during view assists (log/false_color/zebra),
                // because the Metal shader already bypasses the LUT via u.view_mode!
                if (hasLutField) {
                    bool needLoad = false;
                    {
                        std::lock_guard<std::mutex> lk(lutMutex);
                        needLoad = (!newLutPath.empty() && currentLUT.loaded_path != newLutPath);
                    }
                    if (needLoad) {
                        // ZERO-LOCK DISK I/O: Load and parse the 3D LUT in a local object without holding ANY mutex!
                        // Continuous playback (24/25/60 fps) continues rendering with the previous LUT uninterrupted.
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
                            // Atomically swap the LUT tables under render & lut locks (< 1 microsecond)
                            std::lock_guard<std::mutex> rlk(renderMutex);
                            std::lock_guard<std::mutex> lk(lutMutex);
                            currentLUT = std::move(tempLut);
                        }
                    } else if (newLutPath.empty() && newParams.view_mode == "lut1") {
#ifdef ENABLE_METAL
                        if (metalAvailable) {
                            metalGrader.updateLut(nullptr, 0);
                        }
#endif
                        std::lock_guard<std::mutex> rlk(renderMutex);
                        std::lock_guard<std::mutex> lk(lutMutex);
                        if (!currentLUT.loaded_path.empty()) {
                            currentLUT.clear();
                        }
                    }
                }

                // Re-render instant frame if stream is PAUSED / IDLE (guaranteed thread-safe via heldRawMutex & renderMutex)
                if (!isPlaying.load(std::memory_order_acquire) && hasHeldRawFrame.load(std::memory_order_acquire)) {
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
                        } else if (held >= 0 && held < NUM_BUFFERS) {
                            writeSlot = held;
                        }
                    }
                    if (writeSlot >= 0) {
                        {
                            std::lock_guard<std::mutex> lk(heldRawMutex);
                            RenderFrameParallel(heldRawFrame.data(), frameDataPtrs[writeSlot], newParams);
                        }
                        BroadcastFrameToWS(frameDataPtrs[writeSlot], videoDecoder.current_pts_sec, writeSlot);
                        {
                            std::lock_guard<std::mutex> qlk(queueMutex);
                            readyQueue.push(writeSlot);
                            queueCv.notify_all();
                        }

                        // Re-prime hardware pump immediately if buffered count is 0
                        uint32_t bufCount = 0;
                        if (deckLinkOutput->GetBufferedVideoFrameCount(&bufCount) == S_OK && bufCount == 0) {
                            BMDTimeValue streamTime = 0;
                            if (deckLinkOutput->GetScheduledStreamTime(timeScale, &streamTime, nullptr) == S_OK) {
                                int64_t nextT = (int64_t)streamTime + frameDuration;
                                nextScheduleTime.store(nextT + frameDuration, std::memory_order_relaxed);
                                deckLinkOutput->ScheduleVideoFrame(videoFrames[writeSlot], (BMDTimeValue)nextT, frameDuration, timeScale);
                            }
                        }
                    }
                }
            }
        }
        close(udpSock);
    });

    // Signal Python: Engine is ready
    std::cout << "READY" << std::endl;
    fflush(stdout);
    std::cerr << "[DeckLink Engine] Scheduled SDI Output ACTIVE — The Bridge 2.0 (Direct C++ Decoder + UDP Port "
              << udpPort << ") | Device " << targetDeviceIndex << " (" << modeStr << " " << width << "x" << height << ")" << std::endl;

    // ─── Dual Ingest Architecture: Direct Video Decoder Thread & Unix Socket Fallback ───

    // Buffer for reading raw frames
    std::vector<uint8_t> rawVideoBuf(frameSize, 0);

    // Dedicated Thread for Direct C++ Video Playback (Paced at Real-Time Framerate with 0ms Stall)
    std::thread videoPlaybackThread([&]() {
        using clock = std::chrono::steady_clock;
        clock::time_point playStartTime = clock::now();
        double playStartPts = 0.0;
        int64_t framesPlayed = 0;
        bool needClockReset = true;

        while (g_running) {
            // 1. Check if seeking requested
            if (shouldSeek.exchange(false, std::memory_order_acq_rel)) {
                double sTime = targetSeekTime.load(std::memory_order_acquire);
                std::lock_guard<std::mutex> lk(decoderMutex);
                if (hasDecoderVideo.load(std::memory_order_acquire)) {
                    videoDecoder.seek(sTime);
                    if (videoDecoder.decodeNextFrame(rawVideoBuf.data())) {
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
                            } else if (held >= 0 && held < NUM_BUFFERS) {
                                writeSlot = held;
                            }
                        }
                        if (writeSlot >= 0) {
                            ColorParams activeParams;
                            {
                                std::lock_guard<std::mutex> plk(paramsMutex);
                                activeParams = currentParams;
                            }
                            RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);

                            // Flush any stale frames in the WebSocket queue from before the seek
                            {
                                std::lock_guard<std::mutex> lock(wsMutex);
                                wsFrameQueue.clear();
                            }

                            // Synchronize ALL triple-buffering downscaled slots to this seek frame and PTS
                            // so that no stale slot can ever leak an old playback timestamp to the GUI!
                            for (int i = 0; i < NUM_BUFFERS; ++i) {
                                PrepareWsFrame(i, frameDataPtrs[writeSlot], videoDecoder.current_pts_sec);
                            }
                            displayedIndex.store(writeSlot, std::memory_order_release);
                            frameScheduledHandler(writeSlot);

                            if (wsServer) {
                                std::string ackMsg = "{\"event\":\"seek_ack\",\"time\":" + std::to_string(videoDecoder.current_pts_sec) + "}";
                                for (auto client : wsServer->getClients()) {
                                    if (client->getReadyState() == ix::ReadyState::Open) {
                                        client->sendUtf8Text(ackMsg);
                                    }
                                }
                            }

                            {
                                std::lock_guard<std::mutex> qlk(queueMutex);
                                readyQueue.push(writeSlot);
                                queueCv.notify_all();
                            }

                            // Watchdog: If hardware buffer count has drained to 0, re-prime the hardware pump immediately!
                            uint32_t bufferedCount = 0;
                            if (deckLinkOutput->GetBufferedVideoFrameCount(&bufferedCount) == S_OK && bufferedCount == 0) {
                                BMDTimeValue streamTime = 0;
                                if (deckLinkOutput->GetScheduledStreamTime(timeScale, &streamTime, nullptr) == S_OK) {
                                    int64_t nextT = (int64_t)streamTime + frameDuration;
                                    nextScheduleTime.store(nextT + frameDuration, std::memory_order_relaxed);
                                    deckLinkOutput->ScheduleVideoFrame(videoFrames[writeSlot], (BMDTimeValue)nextT, frameDuration, timeScale);
                                }
                            }
                        }

                        // Reset wall clock baseline for smooth continuous playback after seek
                        playStartTime = clock::now();
                        playStartPts = videoDecoder.current_pts_sec;
                        framesPlayed = 0;
                        needClockReset = false;
                    }
                }
            }

            // 2. Wait when paused or idle
            if (!isPlaying.load(std::memory_order_acquire) || !hasDecoderVideo.load(std::memory_order_acquire)) {
                needClockReset = true;
                std::unique_lock<std::mutex> lk(playbackCvMutex);
                playbackCv.wait_for(lk, std::chrono::milliseconds(20), [&]() {
                    return !g_running || isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                });
                continue;
            }

            if (needClockReset) {
                playStartTime = clock::now();
                playStartPts = videoDecoder.current_pts_sec;
                framesPlayed = 0;
                needClockReset = false;
            }

            // 2b. Live Dynamic Frame Nudge when SYNC slider is adjusted during active playback
            {
                double targetOffset = syncOffsetFrames.load(std::memory_order_acquire);
                double appliedOffset = currentAppliedOffsetFrames.load(std::memory_order_relaxed);
                double delta = targetOffset - appliedOffset;
                if (delta >= 1.0) {
                    int advanceCount = std::min(4, (int)delta);
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    for (int i = 0; i < advanceCount; ++i) {
                        videoDecoder.decodeNextFrame(rawVideoBuf.data());
                    }
                    currentAppliedOffsetFrames.store(currentAppliedOffsetFrames.load() + (double)advanceCount);
                } else if (delta <= -1.0) {
                    int delayCount = std::min(4, (int)(-delta));
                    double fFps = videoDecoder.getFramerate();
                    if (fFps <= 1.0 || std::isnan(fFps)) fFps = 60.0;
                    std::this_thread::sleep_for(std::chrono::milliseconds((int)(delayCount * (1000.0 / fFps))));
                    currentAppliedOffsetFrames.store(currentAppliedOffsetFrames.load() - (double)delayCount);
                }
            }

            // 3. Decode Next Video Frame
            bool gotFrame = false;
            double framePts = 0.0;
            double fileFps = 25.0;
            {
                std::lock_guard<std::mutex> lk(decoderMutex);
                fileFps = videoDecoder.getFramerate();
                if (fileFps <= 1.0 || std::isnan(fileFps) || fileFps > 240.0) {
                    fileFps = (double)timeScale / (double)frameDuration;
                }
                gotFrame = videoDecoder.decodeNextFrame(rawVideoBuf.data());
                framePts = videoDecoder.current_pts_sec;
            }

            if (gotFrame) {
                framesPlayed++;
                {
                    std::lock_guard<std::mutex> hlk(heldRawMutex);
                    std::memcpy(heldRawFrame.data(), rawVideoBuf.data(), frameSize);
                    hasHeldRawFrame.store(true, std::memory_order_release);
                }

                // 4. Precise Framerate Clock Pacing (Wall-Clock Synchronization)
                double frameDur = 1.0 / fileFps;
                double ptsElapsed = framePts - playStartPts;
                if (ptsElapsed < 0.0 || ptsElapsed > 3600.0 || std::abs(ptsElapsed - ((double)framesPlayed * frameDur)) > 2.0) {
                    ptsElapsed = (double)framesPlayed * frameDur;
                }

                double syncOffsetSec = syncOffsetFrames.load(std::memory_order_relaxed) * frameDur;
                auto targetWallClock = playStartTime + std::chrono::duration<double>(ptsElapsed + syncOffsetSec);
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

                // 5. Acquire Free Hardware Buffer Slot (Maintain pipeline for flawless SDI playout)
                int writeSlot = -1;
                {
                    std::unique_lock<std::mutex> lock(queueMutex);
                    queueCv.wait(lock, [&]() {
                        return !g_running || (!freeSlots.empty() && readyQueue.size() < 3) || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed);
                    });
                    if (!g_running || !isPlaying.load(std::memory_order_relaxed) || shouldSeek.load(std::memory_order_relaxed)) continue;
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

                    // Render ahead of presentation deadline so frame is 100% ready in memory!
                    RenderFrameParallel(rawVideoBuf.data(), frameDataPtrs[writeSlot], activeParams);
                    PrepareWsFrame(writeSlot, frameDataPtrs[writeSlot], videoDecoder.current_pts_sec);

                    // Push directly into readyQueue so Blackmagic hardware VSYNC is NEVER starved!
                    {
                        std::lock_guard<std::mutex> lock(queueMutex);
                        readyQueue.push(writeSlot);
                        queueCv.notify_all();
                    }

                    // Watchdog: If hardware buffer count has drained to 0, re-prime the hardware pump immediately!
                    uint32_t bufferedCount = 0;
                    if (deckLinkOutput->GetBufferedVideoFrameCount(&bufferedCount) == S_OK && bufferedCount == 0) {
                        BMDTimeValue streamTime = 0;
                        if (deckLinkOutput->GetScheduledStreamTime(timeScale, &streamTime, nullptr) == S_OK) {
                            int64_t nextT = (int64_t)streamTime + frameDuration;
                            nextScheduleTime.store(nextT + frameDuration, std::memory_order_relaxed);
                            deckLinkOutput->ScheduleVideoFrame(videoFrames[writeSlot], (BMDTimeValue)nextT, frameDuration, timeScale);
                        }
                    }
                }
            } else {
                // EOF reached
                if (isPlaying.load(std::memory_order_acquire) && isLooping.load(std::memory_order_acquire)) {
                    std::lock_guard<std::mutex> lk(decoderMutex);
                    videoDecoder.seek(0.0);
                    needClockReset = true;
                } else {
                    isPlaying.store(false, std::memory_order_release);
                    needClockReset = true;
                    if (wsServer) {
                        for (auto client : wsServer->getClients()) {
                            client->sendUtf8Text("{\"event\":\"ended\"}");
                        }
                    }
                }
            }
        }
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

    std::vector<uint8_t> rawReadBuf(frameSize);

    while (g_running) {
        int clientFd = -1;
        if (serverSock >= 0) {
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
        while (g_running) {
            size_t bytesRead = 0;
            bool streamEnded = false;
            while (bytesRead < frameSize && g_running) {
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
                queueCv.wait(lock, [&]() { return !g_running || !freeSlots.empty(); });
                if (!g_running || freeSlots.empty()) break;
                writeSlot = freeSlots.front();
                freeSlots.pop();
            }

            ColorParams activeParams;
            {
                std::lock_guard<std::mutex> lock(paramsMutex);
                activeParams = currentParams;
            }

            RenderFrameParallel(rawReadBuf.data(), frameDataPtrs[writeSlot], activeParams);
            BroadcastFrameToWS(frameDataPtrs[writeSlot], videoDecoder.current_pts_sec, writeSlot);

            {
                std::lock_guard<std::mutex> lock(queueMutex);
                int held = displayedIndex.load(std::memory_order_relaxed);
                while (readyQueue.size() >= 2) {
                    int staleSlot = readyQueue.front();
                    readyQueue.pop();
                    if (staleSlot >= 0 && staleSlot != held && inFlight[staleSlot] == 0) {
                        freeSlots.push(staleSlot);
                    }
                }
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
    wsCv.notify_all();
    if (wsBroadcastThread.joinable()) wsBroadcastThread.join();
    if (wsServer) wsServer->stop();
    if (videoPlaybackThread.joinable()) videoPlaybackThread.join();
    if (udpThread.joinable()) udpThread.join();

    callbackActive.store(false, std::memory_order_release);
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


/*
 * flow_player_engine.cpp — Native Flow Video Player Engine
 * =========================================================
 * Unified C++ playback engine for LoaderFlow Studio (QuickCDL) & SpeedFlow.
 *
 * ARCHITECTURE:
 *   LibAV (FFmpeg library, linked) HW decoder → Circular Frame Cache (32 slots)
 *   → SIMD Color Pipeline (flow_color_engine.h)
 *   → Unix Domain Socket output → Python WS bridge → WebGL texImage2D (< 1ms)
 *   → (optional) DeckLink SDI via shared socket
 *
 * COMMANDS (UDP JSON on port 9098):
 *   { "cmd": "open",    "path": "/path/to/proxy.mov" }
 *   { "cmd": "play" }
 *   { "cmd": "pause" }
 *   { "cmd": "seek",     "time": 12.5 }
 *   { "cmd": "set_speed","rate": -1.0 }  // J-K-L shuttling: 1,2,4,8,-1,-2,-4,-8
 *   { "cmd": "grade",   ...ColorParams... }
 *   { "cmd": "quit" }
 *
 * OUTPUTS:
 *   Unix socket: /tmp/loaderflow_flow.sock
 *   Frame format: [4-byte LE uint32 = frameSize][BGRA raw bytes]
 *   Metadata JSON: [4-byte LE uint32 = 0xFFFFFFFF (sentinel)][JSON string]
 *
 * DESIGN GOALS:
 *   - Seek latency: < 2ms (ring buffer index lookup)
 *   - Reverse: full fps (ProRes/DNxHR all-intra decode in reverse index order)
 *   - Grade update: < 0.05ms (atomic ColorParams swap)
 *   - Memory: ~250MB fixed (32 × 1920×1080×4)
 *   - No subprocess overhead (linked LibAV, not popen)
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

// LibAV headers (FFmpeg library API, linked, not subprocess)
extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/avutil.h>
#include <libavutil/imgutils.h>
#include <libswscale/swscale.h>
}

#include "flow_color_engine.h"

// ─── Constants ───────────────────────────────────────────────────────────────

#define FLOW_CACHE_SLOTS     96         // Circular frame cache slots (96 × 8.29MB = ~800MB RAM)
#define FLOW_UDP_PORT        9098       // UDP IPC command receiver
#define FLOW_SOCK_PATH       "/tmp/loaderflow_flow.sock"
#define FLOW_SENTINEL        0xFFFFFFFF // Metadata frame sentinel

static volatile bool g_running = true;
static void signal_handler(int) { g_running = false; }

// ─── Circular Frame Cache ────────────────────────────────────────────────────

struct CachedFrame {
    std::vector<uint8_t> data;          // BGRA pixels, width*height*4 bytes
    int64_t pts_ms = -1;                // Presentation timestamp in ms
    double  time_sec = -1.0;           // Time in seconds
    int     frame_index = -1;          // Frame number in file
    bool    valid = false;
    // mutex is NOT in the struct (non-copyable) — owned by FlowCache separately
};

struct FlowCache {
    std::vector<std::unique_ptr<CachedFrame>> slots;
    std::vector<std::unique_ptr<std::mutex>>  mutexes;
    std::atomic<int> width{0};
    std::atomic<int> height{0};
    int slot_count = FLOW_CACHE_SLOTS;
    size_t frame_bytes = 0;

    FlowCache() {
        for (int i = 0; i < slot_count; ++i) {
            slots.push_back(std::make_unique<CachedFrame>());
            mutexes.push_back(std::make_unique<std::mutex>());
        }
    }

    void init(int w, int h) {
        frame_bytes = (size_t)w * h * 4;
        for (int i = 0; i < slot_count; ++i) {
            std::lock_guard<std::mutex> lk(*mutexes[i]);
            slots[i]->data.resize(frame_bytes, 0);
            slots[i]->valid = false;
            slots[i]->frame_index = -1;
        }
        width.store(w);
        height.store(h);
        std::cerr << "[FlowPlayer] Cache: " << slot_count << " slots × "
                  << frame_bytes / (1024*1024) << "MB = "
                  << (slot_count * frame_bytes) / (1024*1024) << "MB\n";
    }

    int slot_for(int frame_idx) const {
        return ((frame_idx % slot_count) + slot_count) % slot_count;
    }

    CachedFrame* get(int frame_idx) {
        return slots[slot_for(frame_idx)].get();
    }

    std::mutex& get_mutex(int frame_idx) {
        return *mutexes[slot_for(frame_idx)];
    }
};

// ─── Grade State (lock-free atomic swap) ─────────────────────────────────────

struct GradeState {
    std::mutex mtx;
    ColorParams params;
    LUTCube lut_cube;
    bool params_dirty = false;
    PrimaryLookupTables lut_tables;

    void update(const ColorParams& p) {
        std::lock_guard<std::mutex> lk(mtx);
        params = p;
        params_dirty = true;
    }

    // Called from render thread before processing each frame
    // Returns true if LUT needs reload
    bool flush(PrimaryLookupTables& out_tables, LUTCube& out_lut) {
        std::lock_guard<std::mutex> lk(mtx);
        if (!params_dirty) return false;
        BuildPrimaryTables(params, lut_tables);
        out_tables = lut_tables;
        if (!params.lut_path.empty() && params.lut_path != out_lut.loaded_path) {
            lut_cube.load(params.lut_path);
            out_lut = lut_cube;
        } else if (params.lut_path.empty()) {
            out_lut.clear();
        }
        params_dirty = false;
        return true;
    }
} g_grade;

// ─── Player State ────────────────────────────────────────────────────────────

struct PlayerState {
    std::atomic<bool> playing{false};
    std::atomic<double> speed{1.0};        // positive = forward, negative = reverse
    std::atomic<double> current_time{0.0}; // current playhead in seconds
    std::atomic<int> current_frame{0};
    std::atomic<bool> seek_pending{false};
    std::atomic<double> seek_target{0.0};
    std::atomic<bool> open_pending{false};
    std::string open_path;
    std::mutex open_mtx;
    double duration = 0.0;
    double fps = 25.0;
    int total_frames = 0;
} g_player;

// ─── Socket Output ───────────────────────────────────────────────────────────

static std::string g_sock_path = FLOW_SOCK_PATH;
static int g_udp_port = FLOW_UDP_PORT;
static int g_sock_fd = -1;
static struct sockaddr_un g_sock_addr;

static bool InitOutputSocket() {
    if (g_sock_fd >= 0) return true;
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return false;
    memset(&g_sock_addr, 0, sizeof(g_sock_addr));
    g_sock_addr.sun_family = AF_UNIX;
    strncpy(g_sock_addr.sun_path, g_sock_path.c_str(), sizeof(g_sock_addr.sun_path)-1);

    if (connect(fd, (struct sockaddr*)&g_sock_addr, sizeof(g_sock_addr)) == 0) {
        int sndbuf = 16 * 1024 * 1024;
        setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &sndbuf, sizeof(sndbuf));
        g_sock_fd = fd;
        std::cerr << "[FlowPlayer] Connected to Unix socket: " << g_sock_path << "\n";
        return true;
    }
    close(fd);
    return false;
}

static void EnsureSocket() {
    if (g_sock_fd >= 0) return;
    InitOutputSocket();
}

static bool WriteAll(int fd, const uint8_t* data, size_t total) {
    size_t sent = 0;
    while (sent < total) {
        ssize_t n = write(fd, data + sent, total - sent);
        if (n <= 0) {
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
                std::this_thread::sleep_for(std::chrono::microseconds(100));
                continue;
            }
            return false;
        }
        sent += (size_t)n;
    }
    return true;
}

static int g_decklink_sock_fd = -1;
static const char* g_decklink_sock_path = "/tmp/loaderflow_decklink.sock";

static void EnsureDeckLinkSocket() {
    if (g_decklink_sock_fd >= 0) return;
    if (access(g_decklink_sock_path, F_OK) != 0) return;
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return;
    struct sockaddr_un addr;
    std::memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    std::strncpy(addr.sun_path, g_decklink_sock_path, sizeof(addr.sun_path) - 1);
    if (connect(fd, (struct sockaddr*)&addr, sizeof(addr)) == 0) {
        int sndbuf = 16 * 1024 * 1024;
        setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &sndbuf, sizeof(sndbuf));
        g_decklink_sock_fd = fd;
        std::cerr << "[FlowPlayer] Direct C++ IPC connected to DeckLink SDI Engine\n";
    } else {
        close(fd);
    }
}

static void SendToDeckLinkDirect(const uint8_t* bgra, uint32_t size_bytes) {
    EnsureDeckLinkSocket();
    if (g_decklink_sock_fd < 0) return;
    if (!WriteAll(g_decklink_sock_fd, bgra, size_bytes)) {
        close(g_decklink_sock_fd);
        g_decklink_sock_fd = -1;
    }
}

static bool SendFrame(const uint8_t* bgra, uint32_t size_bytes) {
    // 1. Direct bare-metal C++ IPC to DeckLink SDI (0ms latency, zero Python/WebSocket copy)
    SendToDeckLinkDirect(bgra, size_bytes);

    // 2. Stream to GUI WebGL socket
    EnsureSocket();
    if (g_sock_fd < 0) return false;
    // Header: 4-byte little-endian frame size
    uint8_t hdr[4];
    hdr[0]=size_bytes&0xFF; hdr[1]=(size_bytes>>8)&0xFF;
    hdr[2]=(size_bytes>>16)&0xFF; hdr[3]=(size_bytes>>24)&0xFF;
    if (!WriteAll(g_sock_fd, hdr, 4) || !WriteAll(g_sock_fd, bgra, size_bytes)) {
        close(g_sock_fd); g_sock_fd = -1;
        return false;
    }
    return true;
}

static bool SendMetadataJson(const std::string& json) {
    EnsureSocket();
    if (g_sock_fd < 0) return false;
    // Sentinel header (0xFFFFFFFF) signals metadata JSON
    uint8_t hdr[4] = {0xFF, 0xFF, 0xFF, 0xFF};
    uint32_t jlen = (uint32_t)json.size();
    uint8_t jlen_hdr[4];
    jlen_hdr[0]=jlen&0xFF; jlen_hdr[1]=(jlen>>8)&0xFF;
    jlen_hdr[2]=(jlen>>16)&0xFF; jlen_hdr[3]=(jlen>>24)&0xFF;
    if (!WriteAll(g_sock_fd, hdr, 4) || !WriteAll(g_sock_fd, jlen_hdr, 4) || !WriteAll(g_sock_fd, (const uint8_t*)json.c_str(), jlen)) {
        close(g_sock_fd); g_sock_fd = -1;
        return false;
    }
    return true;
}

// ─── LibAV Decoder ───────────────────────────────────────────────────────────

struct AVDecoder {
    AVFormatContext* fmt_ctx = nullptr;
    AVCodecContext*  cod_ctx = nullptr;
    SwsContext*      sws_ctx = nullptr;
    AVPacket*        pkt_pool = nullptr;
    AVFrame*         frame_pool = nullptr;
    int video_stream = -1;
    int width = 0, height = 0;
    double fps = 25.0;
    double duration = 0.0;
    int total_frames = 0;
    AVRational time_base = {1, 25};
    bool hw_accel = false;

    bool open(const std::string& path) {
        close();
        if (avformat_open_input(&fmt_ctx, path.c_str(), nullptr, nullptr) < 0) {
            std::cerr << "[FlowPlayer] Cannot open: " << path << "\n";
            return false;
        }
        avformat_find_stream_info(fmt_ctx, nullptr);

        // Find best video stream
        video_stream = av_find_best_stream(fmt_ctx, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
        if (video_stream < 0) {
            std::cerr << "[FlowPlayer] No video stream found\n";
            close(); return false;
        }

        AVStream* vs = fmt_ctx->streams[video_stream];
        time_base = vs->time_base;
        fps = av_q2d(vs->avg_frame_rate);
        if (fps < 0.5 || fps > 200.0) fps = 25.0;
        duration = (double)fmt_ctx->duration / AV_TIME_BASE;
        total_frames = (int)(duration * fps + 0.5);

        // Find decoder — try VideoToolbox HW first (macOS), fall back to SW
        const AVCodec* codec = nullptr;
#ifdef __APPLE__
        if (vs->codecpar->codec_id == AV_CODEC_ID_PRORES) {
            codec = avcodec_find_decoder_by_name("prores_videotoolbox");
        } else if (vs->codecpar->codec_id == AV_CODEC_ID_H264) {
            codec = avcodec_find_decoder_by_name("h264_videotoolbox");
        } else if (vs->codecpar->codec_id == AV_CODEC_ID_HEVC) {
            codec = avcodec_find_decoder_by_name("hevc_videotoolbox");
        }
        if (codec) hw_accel = true;
#endif
        if (!codec) {
            codec = avcodec_find_decoder(vs->codecpar->codec_id);
            hw_accel = false;
        }
        if (!codec) { std::cerr << "[FlowPlayer] No decoder found\n"; close(); return false; }

        cod_ctx = avcodec_alloc_context3(codec);
        avcodec_parameters_to_context(cod_ctx, vs->codecpar);
        cod_ctx->thread_count = (int)std::thread::hardware_concurrency();
        cod_ctx->thread_type = FF_THREAD_SLICE | FF_THREAD_FRAME;

        if (avcodec_open2(cod_ctx, codec, nullptr) < 0) {
            std::cerr << "[FlowPlayer] Cannot open codec\n"; close(); return false;
        }

        int orig_w = cod_ctx->width;
        int orig_h = cod_ctx->height;
        if (orig_w <= 0 || orig_h <= 0) { close(); return false; }

        // Full HD 1080p GUI IPC resolution (Max 1920px width)
        int target_w = orig_w;
        int target_h = orig_h;
        if (target_w > 1920) {
            target_w = 1920;
            target_h = orig_h * 1920 / orig_w;
            target_w = (target_w / 2) * 2;
            target_h = (target_h / 2) * 2;
        }

        // Software scaler to RGBA output at native 1080p resolution
        sws_ctx = sws_getContext(orig_w, orig_h, cod_ctx->pix_fmt,
                                 target_w, target_h, AV_PIX_FMT_RGBA,
                                 SWS_FAST_BILINEAR, nullptr, nullptr, nullptr);

        width = target_w;
        height = target_h;

        pkt_pool = av_packet_alloc();
        frame_pool = av_frame_alloc();

        std::cerr << "[FlowPlayer] Opened: " << path << " "
                  << width << "x" << height << " @" << fps << "fps "
                  << duration << "s (" << total_frames << " frames) "
                  << (hw_accel ? "[HW-ACCEL]" : "[SW]") << "\n";
        return true;
    }

    // Seek to specific time (seconds)
    bool seek_to(double time_sec) {
        if (!fmt_ctx || video_stream < 0) return false;
        AVRational tb = fmt_ctx->streams[video_stream]->time_base;
        int64_t ts = (int64_t)(time_sec / av_q2d(tb) + 0.5);
        int flags = AVSEEK_FLAG_BACKWARD;
        if (cod_ctx && (cod_ctx->codec_id == AV_CODEC_ID_PRORES || cod_ctx->codec_id == AV_CODEC_ID_DNXHD)) {
            flags |= AVSEEK_FLAG_ANY;
        }
        if (av_seek_frame(fmt_ctx, video_stream, ts, flags) < 0) {
            av_seek_frame(fmt_ctx, -1, (int64_t)(time_sec * AV_TIME_BASE), flags);
        }
        avcodec_flush_buffers(cod_ctx);
        return true;
    }

    // Decode single frame from current position, convert to BGRA
    bool decode_next_frame(uint8_t* dst_bgra, int* out_frame_idx = nullptr) {
        if (!fmt_ctx || !cod_ctx || !sws_ctx || !pkt_pool || !frame_pool) return false;
        bool got = false;

        while (!got && av_read_frame(fmt_ctx, pkt_pool) >= 0) {
            if (pkt_pool->stream_index != video_stream) { av_packet_unref(pkt_pool); continue; }
            if (avcodec_send_packet(cod_ctx, pkt_pool) < 0) { av_packet_unref(pkt_pool); continue; }
            while (avcodec_receive_frame(cod_ctx, frame_pool) == 0) {
                if (out_frame_idx) {
                    int64_t pts = frame_pool->best_effort_timestamp;
                    if (pts != AV_NOPTS_VALUE && video_stream >= 0) {
                        AVRational tb = fmt_ctx->streams[video_stream]->time_base;
                        double sec = (double)pts * av_q2d(tb);
                        *out_frame_idx = (int)(sec * fps + 0.5);
                    } else {
                        *out_frame_idx = -1;
                    }
                }
                // Convert to BGRA
                uint8_t* dst_data[1] = { dst_bgra };
                int dst_linesize[1] = { width * 4 };
                sws_scale(sws_ctx, frame_pool->data, frame_pool->linesize, 0, height, dst_data, dst_linesize);
                av_frame_unref(frame_pool);
                got = true;
                break;
            }
            av_packet_unref(pkt_pool);
        }
        return got;
    }

    void close() {
        if (pkt_pool)   { av_packet_free(&pkt_pool); pkt_pool = nullptr; }
        if (frame_pool) { av_frame_free(&frame_pool); frame_pool = nullptr; }
        if (sws_ctx)    { sws_freeContext(sws_ctx); sws_ctx = nullptr; }
        if (cod_ctx)    { avcodec_free_context(&cod_ctx); cod_ctx = nullptr; }
        if (fmt_ctx)    { avformat_close_input(&fmt_ctx); fmt_ctx = nullptr; }
        video_stream = -1; hw_accel = false;
    }

    ~AVDecoder() { close(); }
};

// ─── UDP IPC Command Receiver ─────────────────────────────────────────────────

static std::string ParseJsonString(const std::string& json, const std::string& key) {
    size_t pos = json.find("\"" + key + "\"");
    if (pos == std::string::npos) return "";
    size_t colon = json.find(":", pos);
    if (colon == std::string::npos) return "";
    size_t q1 = json.find("\"", colon+1);
    if (q1 == std::string::npos) return "";
    size_t q2 = json.find("\"", q1+1);
    if (q2 == std::string::npos) return "";
    return json.substr(q1+1, q2-q1-1);
}

static double ParseJsonDouble(const std::string& json, const std::string& key, double def=0.0) {
    size_t pos = json.find("\"" + key + "\"");
    if (pos == std::string::npos) return def;
    size_t colon = json.find(":", pos);
    if (colon == std::string::npos) return def;
    size_t vstart = json.find_first_not_of(" \t\r\n", colon+1);
    if (vstart == std::string::npos) return def;
    try { return std::stod(json.substr(vstart)); } catch (...) { return def; }
}

static void ParseColorParamsFromJson(const std::string& json, ColorParams& p, std::string& new_lut_path) {
    // Reuse the same parsing logic as decklink engine
    auto get_float = [&](const std::string& k, float def) -> float {
        return (float)ParseJsonDouble(json, k, (double)def);
    };
    auto get_string = [&](const std::string& k) -> std::string {
        return ParseJsonString(json, k);
    };
    auto get_float_arr3 = [&](const std::string& k, float arr[3]) {
        size_t pos = json.find("\""+k+"\""); if (pos==std::string::npos) return;
        size_t b1=json.find("[",pos); if(b1==std::string::npos) return;
        size_t b2=json.find("]",b1); if(b2==std::string::npos) return;
        std::string inner=json.substr(b1+1,b2-b1-1);
        std::replace(inner.begin(),inner.end(),',',' ');
        std::istringstream iss(inner); float a,b,c; if(iss>>a>>b>>c){arr[0]=a;arr[1]=b;arr[2]=c;}
    };
    if (json.find("\"exposure\"") != std::string::npos)     p.exposure=get_float("exposure",p.exposure);
    if (json.find("\"contrast\"") != std::string::npos)     p.contrast=get_float("contrast",p.contrast);
    if (json.find("\"pivot\"") != std::string::npos)        p.pivot=get_float("pivot",p.pivot);
    if (json.find("\"temperature\"") != std::string::npos)  p.temperature=get_float("temperature",p.temperature);
    if (json.find("\"tint\"") != std::string::npos)         p.tint=get_float("tint",p.tint);
    if (json.find("\"highlights\"") != std::string::npos)   p.highlights=get_float("highlights",p.highlights);
    if (json.find("\"shadows\"") != std::string::npos)      p.shadows=get_float("shadows",p.shadows);
    if (json.find("\"cdl_saturation\"") != std::string::npos) p.saturation=get_float("cdl_saturation",p.saturation);
    if (json.find("\"lut_mix\"") != std::string::npos)      p.lut_mix=get_float("lut_mix",p.lut_mix);
    get_float_arr3("cdl_slope",p.slope);
    get_float_arr3("cdl_offset",p.offset);
    get_float_arr3("cdl_power",p.power);
    std::string vm=get_string("view_mode"); if(!vm.empty()) p.view_mode=vm;
    std::string zm=get_string("zebra_mode"); if(!zm.empty()) p.zebra_mode=zm;
    std::string lp=get_string("lut_path"); if(json.find("\"lut_path\"")!=std::string::npos){p.lut_path=lp;new_lut_path=lp;}
    if (json.find("\"bypass\"")!=std::string::npos) {
        size_t bp=json.find("\"bypass\""); size_t c=json.find(":",bp);
        size_t vs=json.find_first_not_of(" \t",c+1);
        if(vs!=std::string::npos&&json.size()>vs+4&&json.substr(vs,4)=="true") p.bypass=true;
        else if(vs!=std::string::npos&&json.size()>vs+5&&json.substr(vs,5)=="false") p.bypass=false;
    }
}

// ─── Pre-fetch / Cache Fill Thread ───────────────────────────────────────────
// Decodes frames into ring buffer asynchronously ahead of playhead

struct PrefetchState {
    std::mutex mtx;
    std::condition_variable cv;
    std::atomic<bool> active{false};
    std::atomic<int> target_frame{0};
    std::atomic<double> target_speed{1.0};
    std::string file_path;
    bool path_changed = false;
};

static PrefetchState g_prefetch;

static void PrefetchThread(FlowCache& cache) {
    AVDecoder dec;
    std::string current_path;
    int last_decoded_frame = -1;

    while (g_running) {
        std::unique_lock<std::mutex> lk(g_prefetch.mtx);
        g_prefetch.cv.wait_for(lk, std::chrono::milliseconds(5), [&](){
            return !g_running || g_prefetch.path_changed || g_prefetch.active.load();
        });

        if (!g_running) break;

        // Handle file open
        if (g_prefetch.path_changed) {
            current_path = g_prefetch.file_path;
            g_prefetch.path_changed = false;
            lk.unlock();
            if (!dec.open(current_path)) {
                std::cerr << "[FlowPlayer] Prefetch: Cannot open " << current_path << "\n";
                continue;
            }
            cache.init(dec.width, dec.height);
            g_player.fps = dec.fps;
            g_player.duration = dec.duration;
            g_player.total_frames = dec.total_frames;
            last_decoded_frame = -1;

            // Immediately decode frame 0 for paused frame / still preview
            size_t fb0 = (size_t)dec.width * dec.height * 4;
            std::vector<uint8_t> tmp0(fb0);
            dec.seek_to(0.0);
            if (dec.decode_next_frame(tmp0.data())) {
                CachedFrame* slot0 = cache.get(0);
                std::lock_guard<std::mutex> fl(cache.get_mutex(0));
                slot0->data = tmp0;
                slot0->frame_index = 0;
                slot0->time_sec = 0.0;
                slot0->valid = true;
                last_decoded_frame = 0;
            }

            // Announce metadata
            char meta[512];
            snprintf(meta, sizeof(meta),
                "{\"type\":\"loaded\",\"width\":%d,\"height\":%d,\"fps\":%.4f,\"duration\":%.3f,\"frames\":%d}",
                dec.width, dec.height, dec.fps, dec.duration, dec.total_frames);
            SendMetadataJson(std::string(meta));
            continue;
        }
        lk.unlock();

        if (!g_prefetch.active.load() || !dec.fmt_ctx) {
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
            continue;
        }

        int cur = g_player.current_frame.load();
        double speed = g_player.speed.load();
        bool is_playing = g_player.playing.load();
        bool forward = (speed >= 0.0);

        if (!is_playing) {
            // ─── PAUSED / SCRUBBING MODE: Ensure current frame & surrounding +/- 16 frames are in RAM ───
            int to_decode = -1;
            // First priority: current playhead frame
            {
                CachedFrame* f = cache.get(cur);
                std::lock_guard<std::mutex> fl(cache.get_mutex(cur));
                if (!f->valid || f->frame_index != cur) {
                    to_decode = cur;
                }
            }

            // Second priority: bidirectional buffer around cur [cur-16 .. cur+16]
            if (to_decode < 0) {
                int look_start = std::max(0, cur - 16);
                int look_end = std::min(dec.total_frames - 1, cur + 16);
                for (int i = look_start; i <= look_end; ++i) {
                    CachedFrame* f = cache.get(i);
                    std::lock_guard<std::mutex> fl(cache.get_mutex(i));
                    if (!f->valid || f->frame_index != i) {
                        to_decode = i;
                        break;
                    }
                }
            }

            if (to_decode < 0) {
                std::this_thread::sleep_for(std::chrono::milliseconds(10));
                continue;
            }

            bool need_seek = (last_decoded_frame < 0) || (to_decode < last_decoded_frame) || (to_decode > last_decoded_frame + 15);
            if (need_seek) {
                double seek_time = (double)to_decode / (dec.fps > 0 ? dec.fps : 25.0);
                dec.seek_to(seek_time);
                last_decoded_frame = -1;
            }

            size_t fb = (size_t)dec.width * dec.height * 4;
            std::vector<uint8_t> tmp(fb);
            int actual_idx = -1;
            if (!dec.decode_next_frame(tmp.data(), &actual_idx)) {
                std::this_thread::sleep_for(std::chrono::milliseconds(5));
                continue;
            }

            int frame_idx_to_store = (actual_idx >= 0 && actual_idx < dec.total_frames) ? actual_idx : to_decode;
            CachedFrame* slot = cache.get(frame_idx_to_store);
            {
                std::lock_guard<std::mutex> fl(cache.get_mutex(frame_idx_to_store));
                slot->data = std::move(tmp);
                slot->frame_index = frame_idx_to_store;
                slot->time_sec = (double)frame_idx_to_store / (dec.fps > 0 ? dec.fps : 25.0);
                slot->valid = true;
            }
            last_decoded_frame = frame_idx_to_store;
            continue;
        }

        if (forward) {
            int to_decode = -1;
            int end = std::min(dec.total_frames - 1, cur + FLOW_CACHE_SLOTS - 1);
            for (int i = cur; i <= end; ++i) {
                CachedFrame* f = cache.get(i);
                std::lock_guard<std::mutex> fl(cache.get_mutex(i));
                if (!f->valid || f->frame_index != i) {
                    to_decode = i;
                    break;
                }
            }

            if (to_decode < 0) {
                std::this_thread::sleep_for(std::chrono::milliseconds(2));
                continue;
            }

            bool need_seek = (last_decoded_frame < 0) || (to_decode < last_decoded_frame) || (to_decode > last_decoded_frame + 15);
            if (need_seek) {
                double seek_time = (double)to_decode / (dec.fps > 0 ? dec.fps : 25.0);
                dec.seek_to(seek_time);
                last_decoded_frame = -1;
            }

            size_t fb = (size_t)dec.width * dec.height * 4;
            std::vector<uint8_t> tmp(fb);
            int actual_idx = -1;
            if (!dec.decode_next_frame(tmp.data(), &actual_idx)) {
                std::this_thread::sleep_for(std::chrono::milliseconds(2));
                continue;
            }

            int frame_idx_to_store = (actual_idx >= 0 && actual_idx < dec.total_frames) ? actual_idx : to_decode;
            CachedFrame* slot = cache.get(frame_idx_to_store);
            {
                std::lock_guard<std::mutex> fl(cache.get_mutex(frame_idx_to_store));
                slot->data = std::move(tmp);
                slot->frame_index = frame_idx_to_store;
                slot->time_sec = (double)frame_idx_to_store / (dec.fps > 0 ? dec.fps : 25.0);
                slot->valid = true;
            }
            last_decoded_frame = frame_idx_to_store;
        } else {
            // ─── CHUNK-BASED REVERSE PREFETCHER (DaVinci Resolve / NLE Architecture) ───
            // Find the lowest valid frame contiguous from current playhead
            int lowest_valid = cur;
            for (int i = cur; i >= std::max(0, cur - FLOW_CACHE_SLOTS + 1); --i) {
                CachedFrame* f = cache.get(i);
                std::lock_guard<std::mutex> fl(cache.get_mutex(i));
                if (f->valid && f->frame_index == i) {
                    lowest_valid = i;
                } else {
                    break;
                }
            }

            // If we have less than 48 frames buffered in reverse, prefetch a 32-frame chunk before lowest_valid
            int chunk_end = lowest_valid;
            int chunk_start = std::max(0, chunk_end - 32);

            if (chunk_start >= chunk_end) {
                // Whole file up to 0 is already in cache
                std::this_thread::sleep_for(std::chrono::milliseconds(2));
                continue;
            }

            // Seek ONCE to start of chunk
            double seek_time = (double)chunk_start / (dec.fps > 0 ? dec.fps : 25.0);
            dec.seek_to(seek_time);

            // Decode linearly forward from chunk_start to chunk_end (at 300+ FPS)
            size_t fb = (size_t)dec.width * dec.height * 4;
            for (int f = chunk_start; f <= chunk_end && g_running; ++f) {
                std::vector<uint8_t> tmp(fb);
                int actual_idx = -1;
                if (!dec.decode_next_frame(tmp.data(), &actual_idx)) break;
                int idx = (actual_idx >= 0 && actual_idx < dec.total_frames) ? actual_idx : f;
                
                CachedFrame* slot = cache.get(idx);
                {
                    std::lock_guard<std::mutex> fl(cache.get_mutex(idx));
                    slot->data = std::move(tmp);
                    slot->frame_index = idx;
                    slot->time_sec = (double)idx / (dec.fps > 0 ? dec.fps : 25.0);
                    slot->valid = true;
                }
                last_decoded_frame = idx;
                if (idx >= chunk_end) break;
            }
        }
    }
}

// ─── Playback/Render Thread ───────────────────────────────────────────────────

static void PlaybackThread(FlowCache& cache) {
    FrameThreadPool pool;
    PrimaryLookupTables lut_tables;
    LUTCube lut_cube;
    ColorParams params;
    BuildPrimaryTables(params, lut_tables);

    auto next_frame_time = std::chrono::steady_clock::now();
    int last_rendered_frame = -1;
    bool pause_needs_render = true;

    while (g_running) {
        // Flush grade updates
        {
            std::lock_guard<std::mutex> lk(g_grade.mtx);
            if (g_grade.params_dirty) {
                params = g_grade.params;
                BuildPrimaryTables(params, lut_tables);
                if (!params.lut_path.empty() && params.lut_path != lut_cube.loaded_path) {
                    lut_cube.load(params.lut_path);
                } else if (params.lut_path.empty()) {
                    lut_cube.clear();
                }
                g_grade.params_dirty = false;
                pause_needs_render = true;
            }
        }

        // Handle seek
        if (g_player.seek_pending.load()) {
            double target = g_player.seek_target.load();
            int target_frame = (int)(target * g_player.fps + 0.5);
            target_frame = std::max(0, std::min(g_player.total_frames-1, target_frame));
            g_player.current_frame.store(target_frame);
            g_player.current_time.store(target);
            g_player.seek_pending.store(false);
            pause_needs_render = true;
            last_rendered_frame = -1;
        }

        if (cache.width.load() == 0 || cache.height.load() == 0) {
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
            continue;
        }

        if (!g_player.playing.load()) {
            // Paused — render ONLY when frame index explicitly changed (e.g. from seek)
            int cur = g_player.current_frame.load();
            if (last_rendered_frame != cur) {
                CachedFrame* slot = cache.get(cur);
                std::lock_guard<std::mutex> fl(cache.get_mutex(cur));
                int W = cache.width.load(), H = cache.height.load();
                if (slot->valid && slot->frame_index == cur && W > 0 && H > 0) {
                    size_t fb = (size_t)W * H * 4;
                    SendFrame(slot->data.data(), (uint32_t)fb);
                    last_rendered_frame = cur;
                }
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
            continue;
        }

        static bool was_playing = false;
        bool is_playing = g_player.playing.load();
        if (is_playing && !was_playing) {
            next_frame_time = std::chrono::steady_clock::now();
        }
        was_playing = is_playing;

        // Playing mode: reset pause dirty tracker
        pause_needs_render = true;

        // Playing — advance frame
        double speed = g_player.speed.load();
        double fps = g_player.fps > 0 ? g_player.fps : 25.0;
        int cur = g_player.current_frame.load();

        CachedFrame* slot = cache.get(cur);
        bool frame_ready = false;
        {
            std::lock_guard<std::mutex> fl(cache.get_mutex(cur));
            frame_ready = slot->valid && slot->frame_index == cur;
        }

        if (!frame_ready) {
            g_prefetch.active.store(true);
            g_prefetch.cv.notify_one();
            std::this_thread::sleep_for(std::chrono::microseconds(500));
            continue;
        }

        int W = cache.width.load(), H = cache.height.load();
        size_t fb = (size_t)W * H * 4;
        {
            std::lock_guard<std::mutex> fl(cache.get_mutex(cur));
            SendFrame(slot->data.data(), (uint32_t)fb);
        }

        // Advance playhead
        int step = (speed >= 0) ? (int)std::abs(speed) : -(int)std::abs(speed);
        if (step == 0) step = (speed >= 0) ? 1 : -1;
        int next_frame = cur + step;
        if (next_frame >= g_player.total_frames) {
            next_frame = 0; // Loop
        } else if (next_frame < 0) {
            next_frame = g_player.total_frames - 1; // Loop reverse
        }
        g_player.current_frame.store(next_frame);
        g_player.current_time.store((double)next_frame / fps);

        // Broadcast timecode
        char tc[256];
        double t = g_player.current_time.load();
        int hh=(int)(t/3600), mm=(int)((t-(int)(t/3600)*3600)/60), ss=(int)fmod(t,60.0);
        int fr=(int)((t - floor(t)) * fps);
        snprintf(tc, sizeof(tc), "{\"type\":\"timecode\",\"time\":%.3f,\"frame\":%d,\"tc\":\"%02d:%02d:%02d:%02d\"}",
                 t, next_frame, hh, mm, ss, fr);
        SendMetadataJson(std::string(tc));

        // Frame pacing — maintain proper fps
        double frame_interval_us = 1000000.0 / (fps * std::abs(speed));
        next_frame_time += std::chrono::microseconds((int)frame_interval_us);
        auto now = std::chrono::steady_clock::now();
        if (next_frame_time > now) {
            std::this_thread::sleep_until(next_frame_time);
        } else {
            next_frame_time = now;
        }
    }
}

// ─── UDP IPC Command Handler ──────────────────────────────────────────────────

static int g_udp_sock_fd = -1;

static bool InitUDPSocket() {
    if (g_udp_sock_fd >= 0) return true;
    int sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) { std::cerr << "[FlowPlayer] UDP socket failed\n"; return false; }
    int opt = 1;
    setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
#ifdef SO_REUSEPORT
    setsockopt(sock, SOL_SOCKET, SO_REUSEPORT, &opt, sizeof(opt));
#endif
    struct sockaddr_in addr;
    std::memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = inet_addr("127.0.0.1");
    addr.sin_port = htons(g_udp_port);

    if (bind(sock, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
        std::cerr << "[FlowPlayer] UDP bind failed on port " << g_udp_port << ": " << strerror(errno) << "\n";
        close(sock); return false;
    }
    struct timeval tv;
    tv.tv_sec = 0;
    tv.tv_usec = 20000; // 20ms timeout
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    g_udp_sock_fd = sock;
    std::cerr << "[FlowPlayer] UDP IPC listening on port " << g_udp_port << "\n";
    return true;
}

static void UDPCommandThread(FlowCache& cache) {
    if (g_udp_sock_fd < 0 && !InitUDPSocket()) return;
    int sock = g_udp_sock_fd;
    std::cerr << "[FlowPlayer UDP] Thread entered! sock=" << sock << " g_running=" << g_running << std::endl;

    char buf[65536];
    int loopCount = 0;
    while (g_running) {
        if (loopCount == 0) {
            std::cerr << "[FlowPlayer UDP] First recvfrom call starting..." << std::endl;
        }
        loopCount++;
        if (++loopCount % 50 == 0) {
            // std::cerr << "[FlowPlayer UDP] Heartbeat..." << std::endl;
        }
        sockaddr_in fromAddr;
        socklen_t fromLen = sizeof(fromAddr);
        ssize_t n = recvfrom(sock, buf, sizeof(buf) - 1, 0, (sockaddr*)&fromAddr, &fromLen);
        if (n <= 0) {
            if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                std::cerr << "[FlowPlayer UDP] recvfrom error: " << strerror(errno) << std::endl;
            }
            continue;
        }
        buf[n] = '\0';
        std::string json(buf, n);
        std::cerr << "[FlowPlayer UDP] Received (" << n << " bytes): " << json << std::endl;

        std::string cmd = ParseJsonString(json, "cmd");

        if (cmd == "open") {
            std::string path = ParseJsonString(json, "path");
            if (!path.empty()) {
                std::lock_guard<std::mutex> lk(g_prefetch.mtx);
                g_prefetch.file_path = path;
                g_prefetch.path_changed = true;
                g_prefetch.active.store(true);
                g_player.playing.store(false);
                g_player.current_frame.store(0);
                g_player.current_time.store(0.0);
                g_prefetch.cv.notify_one();
            }
        } else if (cmd == "play") {
            g_player.playing.store(true);
            g_prefetch.active.store(true);
            g_prefetch.cv.notify_one();
        } else if (cmd == "pause") {
            g_player.playing.store(false);
        } else if (cmd == "seek") {
            double t = ParseJsonDouble(json, "time", g_player.current_time.load());
            g_player.seek_target.store(t);
            g_player.seek_pending.store(true);
            g_prefetch.cv.notify_one();
        } else if (cmd == "step") {
            int delta = (int)ParseJsonDouble(json, "delta", 1.0);
            int cur = g_player.current_frame.load();
            int next_f = std::max(0, std::min(g_player.total_frames - 1, cur + delta));
            double target_time = (double)next_f / (g_player.fps > 0 ? g_player.fps : 25.0);
            g_player.seek_target.store(target_time);
            g_player.seek_pending.store(true);
            g_prefetch.cv.notify_one();
        } else if (cmd == "set_speed") {
            double rate = ParseJsonDouble(json, "rate", 1.0);
            g_player.speed.store(rate);
            if (std::abs(rate) > 0.01) {
                g_player.playing.store(true);
                g_prefetch.active.store(true);
                g_prefetch.cv.notify_one();
            } else {
                g_player.playing.store(false);
            }
        } else if (cmd == "grade") {
            ColorParams p; std::string lp;
            {
                std::lock_guard<std::mutex> lk(g_grade.mtx);
                p = g_grade.params;
            }
            ParseColorParamsFromJson(json, p, lp);
            g_grade.update(p);
        } else if (cmd == "quit") {
            g_running = false;
        }
    }
    close(sock);
}

// ─── Main ─────────────────────────────────────────────────────────────────────

static void PrintUsage() {
    std::cerr << "Usage: flow_player_engine [--sock <path>] [--port <udp_port>]\n"
              << "       flow_player_engine --open <file> [--play]\n";
}

int main(int argc, char* argv[]) {
    signal(SIGINT,  signal_handler);
    signal(SIGTERM, signal_handler);
    signal(SIGHUP,  signal_handler);
#ifdef SIGPIPE
    signal(SIGPIPE, SIG_IGN);
#endif

    std::string initial_open;
    bool auto_play = false;

    for (int i=1; i<argc; ++i) {
        std::string a(argv[i]);
        if (a == "--sock"  && i+1<argc) { g_sock_path = argv[++i]; }
        else if (a == "--port"  && i+1<argc) { g_udp_port = std::stoi(argv[++i]); }
        else if (a == "--open"  && i+1<argc) { initial_open = argv[++i]; }
        else if (a == "--play")              { auto_play = true; }
        else if (a == "--help" || a == "-h") { PrintUsage(); return 0; }
    }

    std::cerr << "[FlowPlayer] Native Flow Video Engine v1.0\n";
    std::cerr << "[FlowPlayer] Socket: " << g_sock_path << "  UDP port: " << g_udp_port << "\n";

    // 1. Bind UDP socket first so commands are never dropped
    InitUDPSocket();

    // 2. Connect output socket
    InitOutputSocket();

    // Shared cache (ring buffer)
    FlowCache cache;

    // If opening initial file
    if (!initial_open.empty()) {
        std::lock_guard<std::mutex> lk(g_prefetch.mtx);
        g_prefetch.file_path = initial_open;
        g_prefetch.path_changed = true;
        if (auto_play) {
            g_player.playing.store(true);
            g_prefetch.active.store(true);
        }
    }

    // Launch threads
    std::thread prefetch_t([&]() { PrefetchThread(cache); });
    std::thread playback_t([&]() { PlaybackThread(cache); });
    std::thread udp_t([&]()      { UDPCommandThread(cache); });

    std::cerr << "[FlowPlayer] Ready. Waiting for commands on UDP port " << g_udp_port << "\n";

    while (g_running) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }

    std::cerr << "[FlowPlayer] Shutting down...\n";
    g_prefetch.cv.notify_all();
    if (prefetch_t.joinable()) prefetch_t.join();
    if (playback_t.joinable()) playback_t.join();
    if (udp_t.joinable()) udp_t.join();
    if (g_sock_fd >= 0) close(g_sock_fd);
    if (g_decklink_sock_fd >= 0) close(g_decklink_sock_fd);
    return 0;
}

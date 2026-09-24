import os
import sys
import re
import wave
import struct
import subprocess
import time
import queue
import threading

if os.name == "nt":
    _CREATE_NO_WINDOW = 0x08000000

    def _hidden_startupinfo():
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return si

    _NO_WINDOW = {
        "creationflags": _CREATE_NO_WINDOW,
        "startupinfo": _hidden_startupinfo(),
    }
else:
    _CREATE_NO_WINDOW = 0
    _NO_WINDOW = {}

def get_ffmpeg_path() -> str:
    """Resolve the bundled or system ffmpeg binary."""
    try:
        from api.config_manager import get_ffmpeg_path as _get
        return _get()
    except Exception:
        pass
    return "ffmpeg.exe" if os.name == "nt" else "ffmpeg"

def get_font_file():
    """Detects OS and returns a path to a common TTF font file for FFmpeg drawtext."""
    if sys.platform.startswith("win"):
        paths = [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/consolas.ttf",
            "C:/Windows/Fonts/tahoma.ttf"
        ]
    elif sys.platform.startswith("darwin"):
        paths = [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial.ttf",
            "/System/Library/Fonts/Helvetica.dfont"
        ]
    else:
        paths = [
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
            "/usr/share/fonts/cantarell/Cantarell-Regular.otf",
            "/usr/share/fonts/cantarell/Cantarell-VF.otf"
        ]
    for p in paths:
        if os.path.exists(p):
            return p

    # Dynamic fallback scan on Linux
    if not sys.platform.startswith("win") and not sys.platform.startswith("darwin"):
        for root_dir in ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts")]:
            if os.path.isdir(root_dir):
                for root, _, files in os.walk(root_dir):
                    for f in files:
                        if f.lower().endswith((".ttf", ".otf")):
                            return os.path.join(root, f)
    return None

def escape_ffmpeg_path(path):
    """Escapes paths for use in FFmpeg filter graphs (escapes colons, backslashes, and single quotes)."""
    p = path.replace("\\", "/")
    p = p.replace(":", "\\:")
    p = p.replace("'", "'\\''")
    return p

def get_audio_channel_and_duration(audio_path: str):
    """
    Bulletproof parser for standard WAV, 24-bit / 32-bit BWF (WAVE_FORMAT_EXTENSIBLE 0xFFFE),
    RF64 (>2GB/4GB multitrack), and other audio formats via binary header inspection and ffprobe fallback.
    """
    channels = 2
    duration = 0.0
    if not audio_path or not os.path.exists(audio_path):
        return channels, duration
        
    # 1. Try binary RIFF / RF64 header parsing (instant, zero subprocess overhead, supports BWF/extensible 24/32-bit)
    try:
        with open(audio_path, "rb") as f:
            riff = f.read(12)
            if riff[:4] in (b"RIFF", b"RF64") and riff[8:12] == b"WAVE":
                sample_rate = 48000
                avg_bytes_sec = 0
                while True:
                    chunk_hdr = f.read(8)
                    if len(chunk_hdr) < 8:
                        break
                    chunk_id, chunk_sz = struct.unpack("<4sI", chunk_hdr)
                    pad = chunk_sz % 2
                    if chunk_id == b"fmt ":
                        fmt_data = f.read(chunk_sz)
                        if len(fmt_data) >= 16:
                            _, n_ch, sr, avg_b, _, _ = struct.unpack("<HHIIHH", fmt_data[:16])
                            channels = n_ch
                            sample_rate = sr
                            avg_bytes_sec = avg_b
                        if pad:
                            f.seek(pad, 1)
                    elif chunk_id == b"data":
                        if avg_bytes_sec > 0:
                            duration = chunk_sz / avg_bytes_sec
                        f.seek(chunk_sz + pad, 1)
                    else:
                        f.seek(chunk_sz + pad, 1)
                if channels > 0 and duration > 0:
                    return channels, duration
    except Exception:
        pass

    # 2. Try standard python wave module
    try:
        with wave.open(audio_path, "rb") as wf:
            channels = wf.getnchannels()
            fr = wf.getframerate()
            if fr > 0:
                duration = wf.getnframes() / fr
            return channels, duration
    except Exception:
        pass

    # 3. Fallback to ffprobe
    try:
        from api.config_manager import get_ffprobe_path
        ffprobe = get_ffprobe_path()
        probe_cmd = [ffprobe, "-v", "error", "-show_entries", "stream=channels,codec_type:format=duration", "-of", "json", audio_path]
        res = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=5, **_NO_WINDOW)
        if res.returncode == 0:
            import json
            pdata = json.loads(res.stdout)
            streams = pdata.get("streams", [])
            audio_streams = [s for s in streams if s.get("codec_type") == "audio" or "channels" in s]
            if audio_streams:
                if len(audio_streams) > 1 and all(int(s.get("channels", 1)) == 1 for s in audio_streams):
                    channels = len(audio_streams)
                else:
                    channels = int(audio_streams[0].get("channels", 2))
            if pdata.get("format", {}).get("duration"):
                duration = float(pdata["format"]["duration"])
    except Exception:
        pass

    return channels, duration

_has_drawtext_cache = None
def has_drawtext():
    global _has_drawtext_cache
    if _has_drawtext_cache is None:
        try:
            res = subprocess.run([get_ffmpeg_path(), "-filters"], capture_output=True, text=True, **_NO_WINDOW)
            _has_drawtext_cache = "drawtext" in res.stdout
            if not _has_drawtext_cache:
                print("WARNING: FFMPEG build does not support 'drawtext'. Text overlays will be skipped.", file=sys.stderr)
        except:
            _has_drawtext_cache = False
    return _has_drawtext_cache

def transcode_video(input_path, output_path, quality="proxy", resolution="same", thermal_safe=False, lut_path=None, auto_cst=False, clip_info=None, progress_callback=None, sync_audio_path=None, sync_offset=0.0, cancel_event=None, burn_in_metadata=False):
    """
    Transcodes a video file safely with .tmp temporary file writing.
    If it's an R3D file, it uses red_transcoder to decode raw frames
    and pipes them to ffmpeg for ProRes/DNxHR encoding.
    """
    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    base_p, ext_p = os.path.splitext(output_path)
    temp_output_path = f"{base_p}.tmp{ext_p}"
    
    # Clean up any leftover .tmp from prior interrupted runs
    for p in [temp_output_path, output_path + ".tmp"]:
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass

    # Resolve the built-in 'proxy'/default quality to a concrete codec per platform:
    #   - Linux/Windows: H.264 MP4 — Chromium/WebKitGTK CANNOT decode ProRes/DNxHD natively, so
    #     the default proxy is browser-playable to avoid an on-open web-cache transcode.
    #   - macOS: ProRes Proxy — AVFoundation decodes ProRes natively (previous behaviour).
    if quality in (None, "") or str(quality).strip().lower() in ("proxy", "default", "none"):
        quality = "h264_proxy" if not sys.platform.startswith("darwin") else "prores_proxy"
            
    cmd = [get_ffmpeg_path(), "-y"]
    
    from cli.transcoders.arri_wrapper import is_arri_file, transcode_arri
    from cli.transcoders.braw_wrapper import is_braw_file, transcode_braw
    
    # RAW Handling
    is_r3d = input_path.lower().endswith('.r3d')
    is_arri = is_arri_file(input_path, manufacturer=clip_info.get("camera_brand") if clip_info else None)
    is_braw = is_braw_file(input_path)
    
    raw_decoder = None
    arri_intermediate = None
    
    if is_braw:
        try:
            from cli.transcoders.braw_wrapper import get_braw_info, get_braw_decode_command, get_braw_spawn_env
            braw_info = clip_info if (clip_info and clip_info.get("width")) else get_braw_info(input_path)
            
            dec_w = braw_info["width"]
            dec_h = braw_info["height"]
            fps = braw_info.get("framerate", 24)
            
            # When a 3D LUT (Show LUT / Technical LUT) is applied by FFmpeg, decode BRAW in pure Log (BMDFilm)
            # so the 3D LUT operates on the original Log signal without double-CST gamma distortion.
            braw_cst = False if lut_path else auto_cst
            decode_cmd = get_braw_decode_command(input_path, auto_cst=braw_cst)
            raw_decoder = subprocess.Popen(decode_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=get_braw_spawn_env(), **_NO_WINDOW)
            
            cmd.extend([
                "-f", "rawvideo",
                "-pix_fmt", "rgba",
                "-s", f"{dec_w}x{dec_h}",
                "-r", str(fps),
                "-i", "pipe:0"
            ])
        except Exception as e:
            print(f"Failed to start BRAW transcoder for {input_path}: {e}", file=sys.stderr)
            return False
            
    elif is_r3d:
        try:
            from cli.transcoders.red_wrapper import get_r3d_info, RedTranscoderUnavailable
            try:
                r3d_info = get_r3d_info(input_path)
            except RedTranscoderUnavailable as e:
                print(f"RED raw decode unavailable on this platform: {e}", file=sys.stderr)
                return False
            
            # Optimize RED decoding resolution for proxies based on source width & target resolution
            w = r3d_info["width"]
            h = r3d_info["height"]
            
            q_lower = quality.lower()
            is_proxy_quality = (
                "proxy" in q_lower or "lt" in q_lower or "lb" in q_lower or "sq" in q_lower
                or "h264" in q_lower or "h265" in q_lower or "web" in q_lower
                or resolution in ["1080p", "720p", "half"]
            )
            
            if is_proxy_quality:
                if w >= 7000:       # 8K (8192x4320 V-RAPTOR-X / HELIUM) -> quarter (2048x1080, 16x faster)
                    res_str = "quarter"
                    dec_w, dec_h = w // 4, h // 4
                elif w >= 5000:     # 6K (6144x3240 KOMODO / DRAGON 6K) -> quarter (1536x810)
                    res_str = "quarter"
                    dec_w, dec_h = w // 4, h // 4
                elif w >= 3500:     # 4K / 4.5K (4096x2160 RAVEN / SCARLET) -> half (2048x1080)
                    res_str = "half"
                    dec_w, dec_h = w // 2, h // 2
                else:
                    res_str = "half"
                    dec_w, dec_h = w // 2, h // 2
            else:
                if w >= 7000 and resolution in ["1080p", "2k"]:
                    res_str = "quarter"
                    dec_w, dec_h = w // 4, h // 4
                elif w >= 5000 and resolution in ["1080p", "2k"]:
                    res_str = "half"
                    dec_w, dec_h = w // 2, h // 2
                else:
                    res_str = "full"
                    dec_w, dec_h = w, h
            fps = r3d_info["framerate"]
            
            from cli.transcoders.red_wrapper import get_red_transcoder_path, _find_r3d_lib_path
            transcoder_path = str(get_red_transcoder_path())
            from pathlib import Path
            lib_path = str(_find_r3d_lib_path(Path(transcoder_path)))
            decode_cmd = [transcoder_path, "--decode", input_path, "--res", res_str, "--libpath", lib_path]
            # When a 3D LUT is applied by FFmpeg, decode RED in pure Log3G10 without CST
            r3d_cst = False if lut_path else auto_cst
            if r3d_cst:
                decode_cmd.append("--cst")
                
            env = os.environ.copy()
            lib_env_key = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
            env[lib_env_key] = lib_path + ":" + env.get(lib_env_key, "")

            
            raw_decoder = subprocess.Popen(decode_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, **_NO_WINDOW)
            
            cmd.extend([
                "-f", "rawvideo",
                "-pix_fmt", "rgb48le",
                "-s", f"{dec_w}x{dec_h}",
                "-r", str(fps),
                "-i", "pipe:0"
            ])
        except Exception as e:
            print(f"Failed to start RED transcoder for {input_path}: {e}", file=sys.stderr)
            return False
    elif is_arri:
        if not lut_path and auto_cst:
            try:
                from api.main import find_auto_cst_lut
                lut_path = find_auto_cst_lut("ARRI", clip_info.get("log_profile") if clip_info else "LOGC4")
            except Exception:
                pass
        try:
            arri_intermediate = transcode_arri(input_path, output_path, quality, auto_cst=auto_cst, lut_path=lut_path, progress_callback=progress_callback)
            cmd.extend(["-i", arri_intermediate])
        except Exception as e:
            print(f"Failed to transcode ARRIRAW for {input_path}: {e}", file=sys.stderr)
            if arri_intermediate and os.path.exists(arri_intermediate):
                os.remove(arri_intermediate)
            return False
    else:
        if input_path.lower().endswith('.mxf') and clip_info and clip_info.get("resolution") == "Unknown":
            print(f"Skipping MXF file {input_path} with unknown video resolution (likely Sony RAW/X-OCN). Use DaVinci Engine for X-OCN.", file=sys.stderr)
            return False
        # Detect codec and pixel format to enable hwaccel selectively and safely.
        _input_codec = ""
        _input_pix_fmt = ""
        try:
            import json as _json
            # H6: resolve ffprobe properly — string-replace on ffmpeg path breaks
            # when ffmpeg path contains "ffmpeg" in directory names or arch suffixes.
            from api.config_manager import get_ffprobe_path as _get_ffprobe
            _probe_cmd = [_get_ffprobe(), "-v", "quiet", "-select_streams", "v:0",
                          "-show_entries", "stream=codec_name,pix_fmt", "-of", "json", input_path]
            _probe_result = subprocess.run(_probe_cmd, capture_output=True, text=True, timeout=5, **_NO_WINDOW)
            _probe_data = _json.loads(_probe_result.stdout)
            _streams = _probe_data.get("streams", [{}])
            if _streams:
                _input_codec = _streams[0].get("codec_name", "").lower()
                _input_pix_fmt = _streams[0].get("pix_fmt", "").lower()
        except Exception:
            pass

        # VideoToolbox Hardware Decode Logic on macOS:
        # 1. HEVC/H.265 (8-bit and 10-bit FX3 XAVC HS), VP9, AV1 are always hardware-accelerated.
        # 2. H.264 is hardware-accelerated for 8-bit. 10-bit H.264 (drone D-Log M) uses multi-threaded CPU decode to avoid chroma distortion.
        if sys.platform.startswith("darwin"):
            if _input_codec in ("hevc", "h265", "vp9", "av1"):
                cmd.extend(["-hwaccel", "videotoolbox"])
            elif _input_codec in ("h264", "avc1") and "10" not in _input_pix_fmt:
                cmd.extend(["-hwaccel", "videotoolbox"])

        cmd.extend(["-threads", "0"])
        if input_path.lower().endswith(('.mp4', '.mov', '.m4v')):
            cmd.extend(['-ignore_editlist', '1'])
        cmd.extend(["-i", input_path])
        
    has_sync = bool(sync_audio_path and os.path.exists(sync_audio_path) and os.path.getsize(sync_audio_path) > 0)
    if has_sync:
        # Validate audio duration and channels to prevent atrim trimming past end of file
        num_sync_channels, audio_dur = get_audio_channel_and_duration(sync_audio_path)

        if audio_dur > 0 and sync_offset < 0 and abs(sync_offset) >= audio_dur:
            print(f"[Warning] Sync audio offset {sync_offset:.2f}s exceeds audio duration {audio_dur:.2f}s for {input_path}. Falling back to source audio.", file=sys.stderr)
            has_sync = False
        else:
            cmd.extend(["-i", sync_audio_path])
    
    vf_filters = []
    
    # 1. Reset video PTS to 0 to fix HTML5 playback black screen issues on Safari
    vf_filters.append("setpts=PTS-STARTPTS")

    # 2. SCALE FIRST! (Massive 4x performance boost: downscaling 4K -> 1080p proxy BEFORE LUT/effects means 75% fewer pixels to grade/process)
    if resolution != "same":
        scale_map = {
            "720p": "scale=w=1280:h=720:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1280:720:(ow-iw)/2:(oh-ih)/2:black",
            "1080p": "scale=w=1920:h=1080:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black",
            "2k": "scale=w=2048:h=1080:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=2048:1080:(ow-iw)/2:(oh-ih)/2:black",
            "4k": "scale=w=3840:h=2160:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=3840:2160:(ow-iw)/2:(oh-ih)/2:black"
        }
        if resolution in scale_map:
            vf_filters.append(scale_map[resolution])

    # 3. Apply 1D/3D LUT / Color Conversion curve on scaled proxy frames
    if lut_path and os.path.exists(lut_path):
        escaped_lut = escape_ffmpeg_path(lut_path)
        from cli.utils import is_1d_lut
        lut_filter_name = "lut1d" if is_1d_lut(lut_path) else "lut3d"
        vf_filters.append(f"{lut_filter_name}='{escaped_lut}'")
    elif auto_cst and not (is_r3d or is_braw or is_arri):
        brand = clip_info.get("camera_brand", "") if clip_info else ""
        if not brand and input_path:
            try:
                from cli.ingest import detect_camera_brand_and_log
                detected_brand, _ = detect_camera_brand_and_log(input_path)
                if detected_brand:
                    brand = detected_brand
            except Exception:
                pass
        print(f"WARNING: No official LUT found for {brand or 'Generic'}. Using inaccurate generic curve fallback. Please add official LUTs to LoaderFlow_LUTs folder.", file=sys.stderr)
        # Fallback pseudo-log to rec709 curve (use curves=m which correctly forces RGB conversion and avoids YUV chroma distortion that curves=all or eq causes on 10-bit DJI footage)
        vf_filters.append("curves=m='0/0.05 0.2/0.1 0.4/0.3 0.6/0.6 0.8/0.85 1/1'")

    # 4. Burn-in metadata (if requested)
    if burn_in_metadata and clip_info and has_drawtext():
        font_path = get_font_file()
        font_prefix = f"fontfile='{escape_ffmpeg_path(font_path)}':" if font_path else ""
        
        clip_name = str(clip_info.get("name", "")).replace("'", "").replace(":", "")
        scene = str(clip_info.get("scene", "")).replace("'", "").replace(":", "") or "-"
        take = str(clip_info.get("take", "")).replace("'", "").replace(":", "") or "-"
        rating = str(clip_info.get("rating", "")).upper() or "NO RATING"
        start_tc = clip_info.get("start_tc", "00:00:00:00")
        fps_str = clip_info.get("fps_str", str(clip_info.get("fps", "25")))
        
        rating_colors = {
            "OK": "green",
            "ALT": "yellow",
            "NG": "red"
        }
        r_color = rating_colors.get(rating, "white")
        
        start_tc_escaped = start_tc.replace(':', '\\:')
        fontsize = "36"
        
        drawtext_filters = [
            f"drawtext={font_prefix}text='{clip_name}':x=20:y=20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
            f"drawtext={font_prefix}timecode='{start_tc_escaped}':rate={fps_str}:x=w-tw-20:y=20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4"
        ]
        vf_filters.extend(drawtext_filters)
        
    if has_sync:
        map_args = ["-map", "0:v:0"]
        offset_ms = int(sync_offset * 1000)
        complex_filters = []
        if vf_filters:
            complex_filters.append(f"[0:v]{','.join(vf_filters)}[vout]")
            map_args[1] = "[vout]"
            
        # Audio delay and trim
        if offset_ms > 0:
            audio_base_filter = f"[1:a]adelay=delays={offset_ms}:all=1,asetpts=PTS-STARTPTS[aout]"
        elif offset_ms < 0:
            audio_base_filter = f"[1:a]atrim=start={abs(sync_offset)},asetpts=PTS-STARTPTS[aout]"
        else:
            audio_base_filter = f"[1:a]asetpts=PTS-STARTPTS[aout]"
        complex_filters.append(audio_base_filter)

        if num_sync_channels > 1:
            # Split the multichannel audio stream into N discrete mono streams to preserve 1:1 track layout for NLEs
            split_labels = "".join([f"[a{i}]" for i in range(num_sync_channels)])
            complex_filters.append(f"[aout]asplit={num_sync_channels}{split_labels}")
            for i in range(num_sync_channels):
                complex_filters.append(f"[a{i}]pan=mono|c0=c{i}[out{i}]")
                map_args.extend(["-map", f"[out{i}]"])
        else:
            map_args.extend(["-map", "[aout]"])
            
        cmd.extend(["-filter_complex", ";".join(complex_filters)])
        # Ensure encoding ends when video finishes (prevents audio tail overhang and progress jumping)
        cmd.extend(["-shortest"])
    else:
        # If raw_decoder is active, video comes from pipe:0.
        # Standard video containers (mov/mp4/mxf) can supply audio tracks via input_path.
        # Proprietary RAW containers (R3D, BRAW) cannot be demuxed directly by FFmpeg as file inputs.
        if raw_decoder and not (is_r3d or is_braw):
            cmd.extend(["-i", input_path])
            audio_src = "1:a?"
            map_args = ["-map", "0:v:0", "-map", audio_src]
        elif raw_decoder:
            map_args = ["-map", "0:v:0"]
        else:
            map_args = ["-map", "0:v:0", "-map", "0:a?"]

        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        # Reset audio PTS when not syncing
        if not raw_decoder or not (is_r3d or is_braw):
            cmd.extend(["-af", "asetpts=PTS-STARTPTS"])

    # Force CFR to prevent audio drift for variable frame rate sources (like drones/action cams)
    if clip_info and clip_info.get("fps_str"):
        cmd.extend(["-r", str(clip_info.get("fps_str"))])
    elif clip_info and clip_info.get("fps"):
        cmd.extend(["-r", str(clip_info.get("fps"))])
        

    if quality.startswith("h264"):
        # H.264 proxy — natively browser-playable on Linux/Windows (no on-open web-cache build)
        cmd.extend([
            *map_args,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            "-threads", "0",
            "-f", "mp4",
            temp_output_path
        ])
    elif quality.startswith("dnxhr"):
        # DNxHR Profiles
        profile = quality  # e.g., 'dnxhr_lb'
        if clip_info and clip_info.get("start_tc") and not is_arri:
            cmd.extend(["-timecode", clip_info.get("start_tc")])
        cmd.extend([
            *map_args,
            "-c:v", "dnxhd",
            "-profile:v", profile,
            "-pix_fmt", "yuv422p" if profile != "dnxhr_444" else "yuv444p10le",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            "-c:a", "pcm_s16le",
            "-movflags", "+faststart",
            "-threads", "0",
            "-f", "mov",
            temp_output_path
        ])
    else:
        # ProRes Profiles
        prores_map = {
            "prores_proxy": "0",
            "prores_lt": "1",
            "prores_sq": "2",
            "prores_hq": "3",
            "prores_4444": "4"
        }
        profile = prores_map.get(quality, "0")
        if clip_info and clip_info.get("start_tc") and not is_arri:
            cmd.extend(["-timecode", clip_info.get("start_tc")])
            
        is_mac = sys.platform.startswith("darwin")
        if is_mac and not is_arri:
            cmd.extend([
                *map_args,
                "-c:v", "prores_videotoolbox",
                "-allow_sw", "1",
                "-profile:v", profile,
                "-pix_fmt", "p210le" if profile != "4" else "p410le",
                "-color_primaries", "bt709",
                "-color_trc", "bt709",
                "-colorspace", "bt709",
                "-c:a", "pcm_s16le",
                "-movflags", "+faststart",
                "-threads", "0",
                "-f", "mov",
                temp_output_path
            ])
        else:
            cmd.extend([
                *map_args,
                "-c:v", "prores_ks",
                "-profile:v", profile,
                "-vendor", "apl0",
                "-pix_fmt", "yuv422p10le" if profile != "4" else "yuva444p10le",
                "-color_primaries", "bt709",
                "-color_trc", "bt709",
                "-colorspace", "bt709",
                "-c:a", "pcm_s16le",
                "-movflags", "+faststart",
                "-f", "mov",
                temp_output_path
            ])
    
    try:
        preexec_fn = None
        creationflags = _CREATE_NO_WINDOW
        
        stdin = raw_decoder.stdout if raw_decoder else None
        
        if thermal_safe:
            if sys.platform.startswith("win"):
                creationflags |= 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
            else:
                preexec_fn = lambda: os.nice(15)
                
        # If we have a progress callback, we need to read stderr, otherwise pipe it to DEVNULL
        stderr_target = subprocess.PIPE if progress_callback else subprocess.DEVNULL
        startupinfo = _hidden_startupinfo() if os.name == "nt" else None
                
        proc = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.DEVNULL, stderr=stderr_target, preexec_fn=preexec_fn, creationflags=creationflags, startupinfo=startupinfo, text=True, bufsize=1)
        
        if raw_decoder and raw_decoder.stdout:
            raw_decoder.stdout.close()
            
        if progress_callback and proc.stderr:
            import re
            time_regex = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")
            
            base_sec = 0.0
            if clip_info and "start_tc" in clip_info:
                parts = clip_info["start_tc"].replace(';', ':').split(':')
                if len(parts) >= 3:
                    try:
                        base_sec = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
                    except:
                        pass
            
            if cancel_event:
                import threading
                def killer():
                    cancel_event.wait()
                    if cancel_event.is_set():
                        if proc and proc.poll() is None:
                            proc.terminate()
                        if raw_decoder and raw_decoder.poll() is None:
                            raw_decoder.terminate()
                threading.Thread(target=killer, daemon=True).start()
            
            import queue
            import threading
            import collections
            
            q = queue.Queue()
            recent_lines = collections.deque(maxlen=40)
            
            def reader(stream, q):
                try:
                    for line in iter(stream.readline, ''):
                        q.put(line)
                except:
                    pass
                finally:
                    try:
                        stream.close()
                    except:
                        pass
                        
            stderr_thread = threading.Thread(target=reader, args=(proc.stderr, q), daemon=True)
            stderr_thread.start()
            
            last_progress_time = time.time()
            timeout_seconds = 180.0  # 180 seconds of no output from ffmpeg = timeout (prevents premature kill on heavy 4K/6K/8K 60fps files)
            
            while True:
                try:
                    line = q.get(timeout=0.1)
                    if not line:
                        if proc.poll() is not None:
                            break
                        continue
                    
                    recent_lines.append(line)
                    
                    # Update progress timer since we received output
                    last_progress_time = time.time()
                    
                    match = time_regex.search(line)
                    if match:
                        h, m, s = match.groups()
                        total_seconds = int(h) * 3600 + int(m) * 60 + float(s)
                        
                        if total_seconds >= base_sec and base_sec > 0:
                            rel_seconds = total_seconds - base_sec
                        else:
                            rel_seconds = total_seconds
                            
                        progress_callback(rel_seconds)
                except queue.Empty:
                    if proc.poll() is not None:
                        break
                    # Check if we have been stuck for too long without progress output
                    if time.time() - last_progress_time > timeout_seconds:
                        print(f"[Timeout] FFmpeg hung on {input_path} (no output for {timeout_seconds}s). Terminating process.", file=sys.stderr)
                        try:
                            proc.terminate()
                        except:
                            pass
                        if raw_decoder:
                            try:
                                raw_decoder.terminate()
                            except:
                                pass
                        break
            
        proc.wait()
        
        if raw_decoder:
            raw_decoder.wait()
            if raw_decoder.returncode != 0:
                err = raw_decoder.stderr.read().decode() if raw_decoder.stderr else "Unknown RAW decoding error"
                print(f"RAW Decoder error: {err}", file=sys.stderr)
                if os.path.exists(temp_output_path):
                    try:
                        os.remove(temp_output_path)
                    except:
                        pass
                return False
                
        if cancel_event and cancel_event.is_set():
            if os.path.exists(temp_output_path):
                try:
                    os.remove(temp_output_path) # cleanup partial file
                except:
                    pass
            return False
            
        if proc.returncode != 0:
            err_msg = "".join(list(recent_lines)) if 'recent_lines' in locals() else ""
            print(f"Error transcoding {input_path}: ffmpeg exit code {proc.returncode}. Details: {err_msg}", file=sys.stderr)
            if os.path.exists(temp_output_path):
                try:
                    os.remove(temp_output_path)
                except:
                    pass
            return False
            
        if arri_intermediate and os.path.exists(arri_intermediate):
            os.remove(arri_intermediate)

        # Atomic Rename: only upon 100% exit code 0 success, rename .tmp to actual destination!
        if os.path.exists(temp_output_path):
            try:
                os.replace(temp_output_path, output_path)
            except Exception as rename_err:
                print(f"Error renaming temp proxy {temp_output_path} to {output_path}: {rename_err}", file=sys.stderr)
                if os.path.exists(temp_output_path):
                    try:
                        os.remove(temp_output_path)
                    except:
                        pass
                return False

        return True

    except (subprocess.CalledProcessError, FileNotFoundError, Exception) as e:
        print(f"Error transcoding {input_path}: {e}", file=sys.stderr)
        if 'temp_output_path' in locals() and os.path.exists(temp_output_path):
            try:
                os.remove(temp_output_path)
            except:
                pass
        if 'arri_intermediate' in locals() and arri_intermediate and os.path.exists(arri_intermediate):
            try:
                os.remove(arri_intermediate)
            except:
                pass
        return False

def grab_still_from_proxy(proxy_path, still_path, duration_seconds, start_tc, fps, clip_name, scene, take, rating, notes=None, lut_path=None, output_suffix=None, is_image=False):
    """Extracts a still frame from the middle of the proxy (or an image) and saves as lossless PNG with metadata overlays."""
    base, ext = os.path.splitext(still_path)
    if output_suffix:
        still_path = f"{base}_{output_suffix}.jpg"
    else:
        still_path = f"{base}.jpg"

    os.makedirs(os.path.dirname(still_path), exist_ok=True)
    
    middle_time = duration_seconds / 2.0
    
    from cli.ingest import calculate_end_tc
    middle_tc = calculate_end_tc(start_tc, middle_time, fps)
    
    font_path = get_font_file()
    font_prefix = f"fontfile='{escape_ffmpeg_path(font_path)}':" if font_path else ""
    
    clip_name = clip_name.replace("'", "").replace(":", "")
    scene = str(scene).replace("'", "").replace(":", "") or "-"
    take = str(take).replace("'", "").replace(":", "") or "-"
    rating = str(rating).upper() or "NO RATING"
    
    rating_colors = {
        "OK": "green",
        "ALT": "yellow",
        "NG": "red"
    }
    r_color = rating_colors.get(rating, "white")
    
    lut_filter = None
    if lut_path and os.path.exists(lut_path):
        escaped_lut = escape_ffmpeg_path(lut_path)
        from cli.utils import is_1d_lut
        lut_filter_name = "lut1d" if is_1d_lut(lut_path) else "lut3d"
        lut_filter = f"{lut_filter_name}='{escaped_lut}'"
    
    middle_tc_escaped = middle_tc.replace(':', '\\:')
    drawtext_filters = [
        f"drawtext={font_prefix}text='{clip_name}':x=20:y=20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        f"drawtext={font_prefix}text='{middle_tc_escaped}':x=w-tw-20:y=20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4"
    ]
    
    base_cmd = [
        get_ffmpeg_path(),
        "-y"
    ]
    if not is_image:
        base_cmd.extend(["-ss", str(middle_time)])
    base_cmd.extend(["-i", proxy_path, "-vframes", "1"])
    quality_args = ["-q:v", "2"]
    
    # --- Attempt 1: Full filter chain (LUT + drawtext overlays) ---
    all_filters = []
    if lut_filter:
        all_filters.append(lut_filter)
        all_filters.append("scale=in_color_matrix=bt709:out_color_matrix=bt709")
    if has_drawtext():
        all_filters.extend(drawtext_filters)
    
    def _finish_still(st_path):
        if st_path and os.path.exists(st_path) and os.path.exists(proxy_path):
            from cli.utils import set_finder_file_icon
            set_finder_file_icon(proxy_path, st_path)
        return st_path

    if all_filters:
        cmd_full = base_cmd + ["-vf", ",".join(all_filters)] + quality_args + [still_path]
        try:
            subprocess.run(cmd_full, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
            return _finish_still(still_path)
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    
    # --- Attempt 2: LUT only ---
    if lut_filter:
        lut_and_scale = f"{lut_filter},scale=in_color_matrix=bt709:out_color_matrix=bt709"
        cmd_lut_only = base_cmd + ["-vf", lut_and_scale] + quality_args + [still_path]
        try:
            subprocess.run(cmd_lut_only, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
            return _finish_still(still_path)
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
            
    # --- Attempt 3: Drawtext only ---
    if has_drawtext():
        cmd_text_only = base_cmd + ["-vf", ",".join(drawtext_filters)] + quality_args + [still_path]
        try:
            subprocess.run(cmd_text_only, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
            return _finish_still(still_path)
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
            
    # --- Attempt 4: Plain grab with -ss ---
    cmd_plain = base_cmd + quality_args + [still_path]
    try:
        subprocess.run(cmd_plain, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
        return _finish_still(still_path)
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass

    # --- Attempt 5: Fallback to first frame without -ss (in case seeking failed) ---
    cmd_first_frame = [get_ffmpeg_path(), "-y", "-i", proxy_path, "-vframes", "1"] + quality_args + [still_path]
    try:
        subprocess.run(cmd_first_frame, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
        return _finish_still(still_path)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


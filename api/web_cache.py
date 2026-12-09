"""Browser-compatible web proxies, and the cache that keeps them from being rebuilt.

The frontend plays proxies through a webview, and not every codec survives that.
These helpers decide, build and cache a browser-safe file. They were inside
api/main.py; they touch no application state, which is why they could leave first.
"""

import json
import logging
import os
import subprocess
import sys
import threading
import time
from typing import Optional

logger = logging.getLogger(__name__)

def _resolve_web_cache_dir() -> str:
    """Persistent web-compatible cache directory (survives across app launches).

    On Flatpak this resolves to ~/.var/app/com.loaderflow.studio/cache/loaderflow/web_proxy_cache
    (writable + persistent), unlike the sandbox /tmp which is wiped on every launch — which
    previously forced a full re-transcode of every ProRes proxy at each app start.
    """
    cache_home = os.environ.get("XDG_CACHE_HOME")
    if not cache_home:
        cache_home = os.path.join(os.path.expanduser("~"), ".cache")
    cache_dir = os.path.join(cache_home, "loaderflow", "web_proxy_cache")
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except Exception:
        pass
    return cache_dir

def web_compat_cache_key(fpath: str) -> str:
    import hashlib
    mtime = os.path.getmtime(fpath) if os.path.exists(fpath) else 0
    # faststart (non-fragmented) outputs only — WebKit's media loader does not play the
    # earlier empty_moov / fragmented outputs, which caused the player to fall back to raw.
    return hashlib.md5(f"webcompat_fast_v1|{fpath}_{mtime}".encode("utf-8")).hexdigest()

def web_compat_cache_path(fpath: str):
    """Returns the cached H.264 MP4 path for fpath if it exists and is valid, else None."""
    out_mp4 = os.path.join(_resolve_web_cache_dir(), f"{web_compat_cache_key(fpath)}.mp4")
    if os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 1024:
        return out_mp4
    return None

def get_cached_web_compatible_video(fpath: str) -> str:
    """Fast-transcodes unplayable video (ProRes, DNxHD, HEVC on non-macOS, MXF, etc.) to a web-compatible H.264 MP4.

    Output is a non-fragmented MP4 with the moov box moved to the front (+faststart) so the
    WebKit media loader can play it on first byte. The full transcode runs first (a few seconds
    with the fast 720p profile), then the file is served from the persistent cache — instant on
    every subsequent request, including across app launches.
    """
    cached = web_compat_cache_path(fpath)
    if cached:
        return cached

    from cli.transcoder import get_ffmpeg_path
    cache_dir = _resolve_web_cache_dir()
    base_h = f"{web_compat_cache_key(fpath)}.batch"
    tmp_mp4 = os.path.join(cache_dir, f"{base_h}.tmp.mp4")
    out_mp4 = os.path.join(cache_dir, f"{web_compat_cache_key(fpath)}.mp4")

    with _web_video_cache_lock:
        cached = web_compat_cache_path(fpath)
        if cached:
            return cached
        cmd = build_web_compatible_cmd(fpath, tmp_mp4, ["-movflags", "+faststart"])
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            if os.path.exists(tmp_mp4) and os.path.getsize(tmp_mp4) > 1024:
                os.replace(tmp_mp4, out_mp4)
                return out_mp4
        except Exception as e:
            logger.warning(f"[WebVideoCache] Fast-transcode fallback for {fpath}: {e}")
        finally:
            if os.path.exists(tmp_mp4):
                try: os.remove(tmp_mp4)
                except: pass
        return out_mp4 if os.path.exists(out_mp4) else fpath

def build_web_compatible_cmd(fpath: str, out_path: str, extra_flags: Optional[list] = None) -> list:
    from cli.transcoder import get_ffmpeg_path
    cmd = [
        get_ffmpeg_path(), "-y", "-i", fpath,
        # Downscale to ~1280 before encode: 2-4x faster + much smaller cache than full-res.
        "-vf", "scale='min(1280,iw)':-2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "25",
        # Short GOP (24) + no B-frames + fastdecode tune: reverse-shuttle friendly seeks
        "-g", "24", "-bf", "0", "-tune", "fastdecode",
        "-c:a", "aac", "-b:a", "128k",
        "-dn", "-sn",
    ]
    if extra_flags:
        cmd.extend(extra_flags)
    cmd.append(out_path)
    return cmd

def is_video_browser_compatible(fpath: str) -> bool:
    """Checks whether a video container/codec can be decoded natively by WebKit/AVFoundation/Browsers."""
    if not os.path.exists(fpath):
        return True
    ext = os.path.splitext(fpath)[1].lower()
    if ext not in ('.mov', '.mp4', '.m4v', '.webm', '.mxf', '.mkv', '.avi', '.ts'):
        return False
    if ext in ('.mxf', '.mkv', '.avi', '.ts'):
        return False

    mtime = os.path.getmtime(fpath)
    cache_key = (fpath, mtime)
    if cache_key in _browser_compatibility_cache:
        return _browser_compatibility_cache[cache_key]

    try:
        from cli.ingest import get_ffprobe_path
        ffprobe = get_ffprobe_path()
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1", fpath],
            capture_output=True, text=True, timeout=3
        )
        codec = r.stdout.strip().lower()
        if not codec:
            _browser_compatibility_cache[cache_key] = False
            return False

        # Formats that browsers cannot decode
        if any(unsupported in codec for unsupported in ('dnxhd', 'dnxhr', 'rawvideo', 'v210', 'cfhd')):
            _browser_compatibility_cache[cache_key] = False
            return False

        # HEVC / H.265 and ProRes are not supported by Chromium / WebKit on Linux or Windows HTML5 video
        if not sys.platform.startswith("darwin"):
            if 'hevc' in codec or 'h265' in codec or 'prores' in codec:
                _browser_compatibility_cache[cache_key] = False
                return False
        else:
            if 'prores' not in codec and 'h264' not in codec and 'hevc' not in codec and 'avc' not in codec:
                _browser_compatibility_cache[cache_key] = False
                return False

        # Standard H.264 / AVC or VP8/VP9/AV1
        if any(c in codec for c in ('h264', 'avc', 'vp8', 'vp9', 'av01', 'av1')):
            _browser_compatibility_cache[cache_key] = True
            return True

        res = (ext in ('.mp4', '.m4v') and sys.platform.startswith("darwin"))
        _browser_compatibility_cache[cache_key] = res
        return res
    except Exception as e:
        logger.warning(f"[is_video_browser_compatible] ffprobe check fallback for {fpath}: {e}")
        if not sys.platform.startswith("darwin") and ext in ('.mov', '.mxf', '.mp4', '.m4v'):
            _browser_compatibility_cache[cache_key] = False
            return False
        _browser_compatibility_cache[cache_key] = True
        return True

def stream_prores_on_the_fly(path: str):
    import subprocess
    from fastapi.responses import StreamingResponse
    from cli.transcoder import get_ffmpeg_path
    
    def stream_generator():
        cmd = [
            get_ffmpeg_path(), "-i", path,
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-crf", "35", "-b:v", "0",
            "-vf", "scale=-2:540",
            "-c:a", "libvorbis",
            "-f", "webm",
            "pipe:1"
        ]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                data = process.stdout.read(8192)
                if not data:
                    break
                yield data
        finally:
            process.stdout.close()
            try:
                process.kill()
                process.wait()
            except:
                pass
                
    return StreamingResponse(stream_generator(), media_type="video/webm")

def _prewarm_web_cache(proxy_path: Optional[str]) -> None:
    """Build the H.264 web-playback cache in the same pass so the GUI never transcodes on open.

    Only codecs browsers cannot decode natively (ProRes/DNxHD/HEVC) are pre-warmed. H.264
    output is browser-compatible and served directly, so no cache is needed there.
    """
    if not proxy_path or not os.path.exists(proxy_path):
        return
    try:
        if not is_video_browser_compatible(proxy_path):
            get_cached_web_compatible_video(proxy_path)
    except Exception as e:
        logger.warning(f"[WebCachePrewarm] pre-warm failed for {proxy_path}: {e}")

_browser_compatibility_cache = {}

_web_video_cache_lock = threading.Lock()

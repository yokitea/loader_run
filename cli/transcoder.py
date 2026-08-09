import os
import sys
import subprocess
import time
import queue
import threading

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
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/usr/share/fonts/liberation/LiberationSans-Regular.ttf"
        ]
    for p in paths:
        if os.path.exists(p):
            return p
    return None

def escape_ffmpeg_path(path):
    """Escapes paths for use in FFmpeg filter graphs (escapes colons, backslashes, and single quotes)."""
    p = path.replace("\\", "/")
    p = p.replace(":", "\\:")
    p = p.replace("'", "'\\''")
    return p

_has_drawtext_cache = None
def has_drawtext():
    global _has_drawtext_cache
    if _has_drawtext_cache is None:
        try:
            res = subprocess.run([get_ffmpeg_path(), "-filters"], capture_output=True, text=True)
            _has_drawtext_cache = "drawtext" in res.stdout
            if not _has_drawtext_cache:
                print("WARNING: FFMPEG build does not support 'drawtext'. Text overlays will be skipped.", file=sys.stderr)
        except:
            _has_drawtext_cache = False
    return _has_drawtext_cache

def transcode_video(input_path, output_path, quality="proxy", resolution="same", thermal_safe=False, lut_path=None, auto_cst=False, clip_info=None, progress_callback=None, sync_audio_path=None, sync_offset=0.0, cancel_event=None):
    """
    Transcodes a video file. If it's an R3D file, it uses red_transcoder to decode raw frames
    and pipes them to ffmpeg for ProRes/DNxHR encoding.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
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
            from cli.transcoders.braw_wrapper import get_braw_info, get_braw_decode_command
            braw_info = clip_info if (clip_info and clip_info.get("width")) else get_braw_info(input_path)
            
            dec_w = braw_info["width"]
            dec_h = braw_info["height"]
            fps = braw_info.get("framerate", 24)
            
            decode_cmd = get_braw_decode_command(input_path, auto_cst=auto_cst)
            raw_decoder = subprocess.Popen(decode_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            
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
            from cli.transcoders.red_wrapper import get_r3d_info
            r3d_info = get_r3d_info(input_path)
            
            # Optimize RED decoding resolution for proxies based on source width
            if quality in ["proxy", "lt"]:
                w = r3d_info["width"]
                if w > 6000:
                    res_str = "eighth"
                    dec_w, dec_h = w // 8, r3d_info["height"] // 8
                elif w > 3000:
                    res_str = "quarter"
                    dec_w, dec_h = w // 4, r3d_info["height"] // 4
                else:
                    res_str = "half"
                    dec_w, dec_h = w // 2, r3d_info["height"] // 2
            else:
                res_str = "full"
                dec_w, dec_h = r3d_info["width"], r3d_info["height"]
            fps = r3d_info["framerate"]
            
            from cli.transcoders.red_wrapper import get_red_transcoder_path, _find_r3d_lib_path
            transcoder_path = str(get_red_transcoder_path())
            from pathlib import Path
            lib_path = str(_find_r3d_lib_path(Path(transcoder_path)))
            decode_cmd = [transcoder_path, "--decode", input_path, "--res", res_str, "--libpath", lib_path]
            if auto_cst:
                decode_cmd.append("--cst")
                
            env = os.environ.copy()
            env["DYLD_LIBRARY_PATH"] = lib_path + ":" + env.get("DYLD_LIBRARY_PATH", "")

            
            raw_decoder = subprocess.Popen(decode_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            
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
        try:
            arri_intermediate = transcode_arri(input_path, output_path, quality, auto_cst=auto_cst, progress_callback=progress_callback)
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
        if sys.platform.startswith("darwin"):
            cmd.extend(["-hwaccel", "videotoolbox"])
        if input_path.lower().endswith(('.mp4', '.mov', '.m4v')):
            cmd.extend(['-ignore_editlist', '1'])
        cmd.extend(["-i", input_path])
        
    has_sync = bool(sync_audio_path and os.path.exists(sync_audio_path))
    if has_sync:
        cmd.extend(["-i", sync_audio_path])
    
    vf_filters = []
    
    if lut_path and os.path.exists(lut_path):
        escaped_lut = escape_ffmpeg_path(lut_path)
        vf_filters.append(f"lut3d='{escaped_lut}'")
    elif auto_cst and not (is_r3d or is_braw or is_arri):
        brand = clip_info.get("camera_brand", "") if clip_info else ""
        print(f"WARNING: No official LUT found for {brand}. Using inaccurate generic curve fallback. Please add official LUTs to LoaderFlow_LUTs folder.", file=sys.stderr)
        # Fallback pseudo-log to rec709 curve
        vf_filters.append("curves=all='0/0.05 0.2/0.1 0.4/0.3 0.6/0.6 0.8/0.85 1/1'")
            
    if resolution != "same":
        scale_map = {
            "720p": "scale=-2:720",
            "1080p": "scale=-2:1080",
            "2k": "scale=-2:1152",
            "4k": "scale=-2:2160"
        }
        if resolution in scale_map:
            vf_filters.append(scale_map[resolution])

    # (lut_path handled above)
    if clip_info and has_drawtext():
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
            f"drawtext={font_prefix}timecode='{start_tc_escaped}':rate={fps_str}:x=w-tw-20:y=20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
            f"drawtext={font_prefix}text='SCENE\\: {scene} | TAKE\\: {take}':x=20:y=h-th-20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
            f"drawtext={font_prefix}text='RATING\\: {rating}':x=w-tw-20:y=h-th-20:fontsize={fontsize}:fontcolor={r_color}:box=1:boxcolor=black@0.6:boxborderw=4"
        ]
        vf_filters.extend(drawtext_filters)
        
    # Reset video PTS to 0 to fix HTML5 playback black screen issues on Safari
    vf_filters.insert(0, "setpts=PTS-STARTPTS")
        
    if has_sync:
        map_args = ["-map", "0:v:0"]
        offset_ms = int(sync_offset * 1000)
        complex_filters = []
        if vf_filters:
            complex_filters.append(f"[0:v]{','.join(vf_filters)}[vout]")
            map_args[1] = "[vout]"
            
        if offset_ms > 0:
            complex_filters.append(f"[1:a]adelay=delays={offset_ms}:all=1,asetpts=PTS-STARTPTS[aout]")
        elif offset_ms < 0:
            complex_filters.append(f"[1:a]atrim=start={abs(sync_offset)},asetpts=PTS-STARTPTS[aout]")
        else:
            complex_filters.append(f"[1:a]asetpts=PTS-STARTPTS[aout]")
            
        cmd.extend(["-filter_complex", ";".join(complex_filters)])
        map_args.extend(["-map", "[aout]"])
    else:
        map_args = ["-map", "0:v:0", "-map", "0:a?"]
        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        # Reset audio PTS when not syncing
        cmd.extend(["-af", "asetpts=PTS-STARTPTS"])

    # Force CFR to prevent audio drift for variable frame rate sources (like drones/action cams)
    if clip_info and clip_info.get("fps_str"):
        cmd.extend(["-r", str(clip_info.get("fps_str"))])
    elif clip_info and clip_info.get("fps"):
        cmd.extend(["-r", str(clip_info.get("fps"))])
        

    if quality.startswith("dnxhr"):
        # DNxHR Profiles
        profile = quality  # e.g., 'dnxhr_lb'
        if clip_info and clip_info.get("start_tc"):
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
            "-ac", "2",
            "-movflags", "+faststart",
            output_path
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
        if clip_info and clip_info.get("start_tc"):
            cmd.extend(["-timecode", clip_info.get("start_tc")])
            
        is_mac = sys.platform.startswith("darwin")
        if is_mac:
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
                "-ac", "2",
                "-movflags", "+faststart",
                output_path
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
                "-ac", "2",
                "-movflags", "+faststart",
                output_path
            ])
    
    try:
        preexec_fn = None
        creationflags = 0
        
        stdin = raw_decoder.stdout if raw_decoder else None
        
        if thermal_safe:
            if sys.platform.startswith("win"):
                creationflags = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
            else:
                preexec_fn = lambda: os.nice(15)
                
        # If we have a progress callback, we need to read stderr, otherwise pipe it to DEVNULL
        stderr_target = subprocess.PIPE if progress_callback else subprocess.DEVNULL
                
        proc = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.DEVNULL, stderr=stderr_target, preexec_fn=preexec_fn, creationflags=creationflags, text=True, bufsize=1)
        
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
            
            q = queue.Queue()
            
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
            timeout_seconds = 30.0  # 30 seconds of no output from ffmpeg = timeout
            
            while True:
                try:
                    line = q.get(timeout=0.1)
                    if not line:
                        if proc.poll() is not None:
                            break
                        continue
                    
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
                if os.path.exists(output_path):
                    try:
                        os.remove(output_path)
                    except:
                        pass
                return False
                
        if cancel_event and cancel_event.is_set():
            if os.path.exists(output_path):
                try:
                    os.remove(output_path) # cleanup partial file
                except:
                    pass
            return False
            
        if proc.returncode != 0:
            print(f"Error transcoding {input_path}: ffmpeg exit code {proc.returncode}", file=sys.stderr)
            if os.path.exists(output_path):
                try:
                    os.remove(output_path)
                except:
                    pass
            return False
            
        if arri_intermediate and os.path.exists(arri_intermediate):
            os.remove(arri_intermediate)

        if output_path.lower().endswith(('.mov', '.mxf')):
            web_proxy_path = os.path.splitext(output_path)[0] + '_web.mp4'
            # Skip if web proxy already exists and is valid (non-empty)
            if os.path.exists(web_proxy_path) and os.path.getsize(web_proxy_path) > 0:
                print(f'Web proxy already exists, skipping: {web_proxy_path}', file=sys.stderr)
            else:
                # Run web proxy generation in a background thread so it doesn't
                # block the main transcode queue (next clip starts immediately).
                def _generate_web_proxy(src, dst, _cancel_event=cancel_event):
                    if _cancel_event and _cancel_event.is_set():
                        return
                    print(f'[BG] Generating web proxy: {dst}', file=sys.stderr)
                    is_mac = sys.platform.startswith("darwin")
                    if is_mac:
                        web_cmd = [
                            get_ffmpeg_path(), '-y', '-i', src,
                            "-c:v", "h264_videotoolbox",
                            "-allow_sw", "1",
                            "-b:v", "2000k",
                            "-vf", "scale=-2:540",
                            "-pix_fmt", "yuv420p",
                            "-color_primaries", "bt709",
                            "-color_trc", "bt709",
                            "-colorspace", "bt709",
                            "-color_range", "tv",
                            "-c:a", "aac", "-b:a", "128k",
                            "-movflags", "+faststart",
                            dst
                        ]
                    else:
                        web_cmd = [
                            get_ffmpeg_path(), '-y', '-i', src,
                            "-c:v", "libx264",
                            "-preset", "ultrafast",
                            "-crf", "28",
                            "-vf", "scale=-2:540",
                            "-pix_fmt", "yuv420p",
                            "-color_primaries", "bt709",
                            "-color_trc", "bt709",
                            "-colorspace", "bt709",
                            "-color_range", "tv",
                            "-c:a", "aac", "-b:a", "128k",
                            "-movflags", "+faststart",
                            dst
                        ]
                    try:
                        proc = subprocess.Popen(web_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        # Poll cancel_event so we can kill FFmpeg if user cancels
                        while proc.poll() is None:
                            if _cancel_event and _cancel_event.is_set():
                                proc.kill()
                                proc.wait()
                                if os.path.exists(dst):
                                    try: os.remove(dst)
                                    except: pass
                                print(f'[BG] Web proxy cancelled: {dst}', file=sys.stderr)
                                return
                            time.sleep(0.5)
                        if proc.returncode == 0:
                            print(f'[BG] Web proxy done: {dst}', file=sys.stderr)
                        else:
                            print(f'[BG] Web proxy failed (code {proc.returncode}): {dst}', file=sys.stderr)
                    except Exception as e:
                        print(f'[BG] Web proxy error: {e}', file=sys.stderr)

                t = threading.Thread(target=_generate_web_proxy, args=(output_path, web_proxy_path), daemon=True)
                t.start()

        return True

    except (subprocess.CalledProcessError, FileNotFoundError, Exception) as e:
        print(f"Error transcoding {input_path}: {e}", file=sys.stderr)
        if 'output_path' in locals() and os.path.exists(output_path):
            try:
                os.remove(output_path)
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
        lut_filter = f"lut3d='{escaped_lut}'"
    
    middle_tc_escaped = middle_tc.replace(':', '\\:')
    drawtext_filters = [
        f"drawtext={font_prefix}text='{clip_name}':x=20:y=20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        f"drawtext={font_prefix}text='{middle_tc_escaped}':x=w-tw-20:y=20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        f"drawtext={font_prefix}text='SCENE\\: {scene} | TAKE\\: {take}':x=20:y=h-th-20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        f"drawtext={font_prefix}text='RATING\\: {rating}':x=w-tw-20:y=h-th-20:fontsize=18:fontcolor={r_color}:box=1:boxcolor=black@0.6:boxborderw=4"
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
    
    if all_filters:
        cmd_full = base_cmd + ["-vf", ",".join(all_filters)] + quality_args + [still_path]
        try:
            subprocess.run(cmd_full, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            return still_path
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    
    # --- Attempt 2: LUT only ---
    if lut_filter:
        lut_and_scale = f"{lut_filter},scale=in_color_matrix=bt709:out_color_matrix=bt709"
        cmd_lut_only = base_cmd + ["-vf", lut_and_scale] + quality_args + [still_path]
        try:
            subprocess.run(cmd_lut_only, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            return still_path
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
            
    # --- Attempt 3: Drawtext only ---
    if has_drawtext():
        cmd_text_only = base_cmd + ["-vf", ",".join(drawtext_filters)] + quality_args + [still_path]
        try:
            subprocess.run(cmd_text_only, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            return still_path
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
            
    # --- Attempt 4: Plain grab ---
    cmd_plain = base_cmd + quality_args + [still_path]
    try:
        subprocess.run(cmd_plain, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return still_path
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


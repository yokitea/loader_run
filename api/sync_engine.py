import os
import sys
import struct
import subprocess
import json
import wave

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

# ─────────────────────────────────────────────────────────────────────────────
# TIMECODE UTILITIES
# ─────────────────────────────────────────────────────────────────────────────

def tc_string_to_seconds(tc_str, fps):
    """Convert HH:MM:SS:FF timecode string to total seconds (float)."""
    try:
        parts = tc_str.replace(';', ':').split(':')
        if len(parts) != 4:
            return None
        h, m, s, f = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
        return h * 3600 + m * 60 + s + (f / fps if fps > 0 else 0)
    except Exception:
        return None


def read_bwav_timecode(wav_path):
    """
    Reads the start timecode from a Broadcast WAV (BWAV) file's bext chunk.
    TimeReference field = sample count from midnight at the recorder's sample rate.

    Returns (tc_string, total_seconds_from_midnight) or (None, None).
    """
    try:
        with open(wav_path, 'rb') as f:
            if f.read(4) != b'RIFF':
                return None, None
            f.read(4)  # file size
            if f.read(4) != b'WAVE':
                return None, None

            sample_rate = None
            time_ref_samples = None

            while True:
                chunk_id = f.read(4)
                if len(chunk_id) < 4:
                    break
                sz_bytes = f.read(4)
                if len(sz_bytes) < 4:
                    break
                chunk_size = struct.unpack('<I', sz_bytes)[0]

                if chunk_id == b'fmt ':
                    fmt_data = f.read(chunk_size)
                    if len(fmt_data) >= 8:
                        sample_rate = struct.unpack('<I', fmt_data[4:8])[0]
                    if chunk_size % 2:
                        f.read(1)

                elif chunk_id == b'bext':
                    bext_data = f.read(chunk_size)
                    # TimeReference is at byte offset 338 in bext payload
                    # (256 Desc + 32 Originator + 32 OriginRef + 10 Date + 8 Time = 338)
                    if len(bext_data) >= 346:
                        time_ref_samples = struct.unpack('<Q', bext_data[338:346])[0]
                    if chunk_size % 2:
                        f.read(1)
                else:
                    f.seek(chunk_size + (chunk_size % 2), 1)

                if sample_rate and time_ref_samples is not None:
                    break

            if sample_rate and sample_rate > 0 and time_ref_samples is not None:
                total_seconds = time_ref_samples / sample_rate
                h = int(total_seconds // 3600)
                m = int((total_seconds % 3600) // 60)
                s = int(total_seconds % 60)
                fr = int((total_seconds - int(total_seconds)) * 25)
                tc_str = f"{h:02d}:{m:02d}:{s:02d}:{fr:02d}"
                return tc_str, total_seconds

    except Exception as e:
        print(f"BWAV TC read error [{wav_path}]: {e}")

    return None, None


def get_wav_duration(wav_path):
    """Quickly read WAV duration from header without decoding."""
    try:
        with wave.open(wav_path, 'rb') as wf:
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            if framerate > 0:
                return nframes / framerate
    except Exception:
        pass
    return 0.0


def read_video_timecode(video_path):
    """
    Uses ffprobe to extract start timecode, fps, and duration from a video file.
    Returns (timecode_string, fps, duration_seconds) or (None, None, 0.0).
    """
    try:
        from api.config_manager import get_ffprobe_path
        ffprobe_bin = get_ffprobe_path()
        cmd = [
            ffprobe_bin, "-v", "quiet", "-print_format", "json",
            "-show_streams", "-show_format", video_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=20, **_NO_WINDOW)
        if result.returncode != 0:
            return None, None, 0.0

        data = json.loads(result.stdout)

        duration = float(data.get("format", {}).get("duration", 0.0))
        fps = 25.0
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                r = stream.get("r_frame_rate", "")
                if r and "/" in r:
                    num, den = r.split("/")
                    if int(den) > 0:
                        fps = int(num) / int(den)
                if duration == 0.0 and stream.get("duration"):
                    duration = float(stream.get("duration", 0.0))
                break

        tc_str = None
        tags_sources = [data.get("format", {}).get("tags", {})]
        for stream in data.get("streams", []):
            tags_sources.append(stream.get("tags", {}))

        for tags in tags_sources:
            for key in ["timecode", "TIMECODE", "start_timecode"]:
                if key in tags:
                    tc_str = tags[key]
                    break
            if tc_str:
                break

        return tc_str, fps, duration

    except Exception as e:
        print(f"Video TC read error [{video_path}]: {e}")

    return None, None, 0.0


# ─────────────────────────────────────────────────────────────────────────────
# WAVEFORM CORRELATION (FALLBACK)
# ─────────────────────────────────────────────────────────────────────────────

def extract_audio_for_sync(video_path, output_wav_path, sample_rate=8000):
    """Extracts a mono, downsampled wav for fast cross-correlation."""
    from api.config_manager import get_ffmpeg_path
    cmd = [
        get_ffmpeg_path(), "-y", "-i", video_path,
        "-ac", "1", "-ar", str(sample_rate),
        "-vn", "-c:a", "pcm_s16le",
        output_wav_path
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError, Exception) as e:
        print(f"Audio extract error [{video_path}]: {e}")
        return False


def read_wav(file_path):
    try:
        import numpy as np
    except Exception as e:
        raise RuntimeError(f"NumPy loading failed: {e}")

    with wave.open(file_path, 'rb') as wf:
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        data = wf.readframes(n_frames)

        if sampwidth == 2:
            dtype = np.int16
        elif sampwidth == 1:
            dtype = np.uint8
        elif sampwidth == 4:
            dtype = np.int32
        else:
            raise ValueError(f"Unsupported sample width: {sampwidth}")

        signal_array = np.frombuffer(data, dtype=dtype).astype(np.float32)
        if len(signal_array) > 0 and np.max(np.abs(signal_array)) > 0:
            signal_array /= np.max(np.abs(signal_array))
        return signal_array, framerate


def _np_fftconvolve(in1, in2):
    """Fast 1D convolution using NumPy FFT without scipy C-extension decompression dependencies."""
    import numpy as np
    n = len(in1) + len(in2) - 1
    # Next power of 2 for fast FFT computation
    n_fft = 1 << (n - 1).bit_length()
    f1 = np.fft.rfft(in1, n_fft)
    f2 = np.fft.rfft(in2, n_fft)
    res = np.fft.irfft(f1 * f2, n_fft)
    return res[:n]


def find_audio_offset(ref_wav_path, target_wav_path):
    """FFT cross-correlation between two WAV files using NumPy. Returns (offset_seconds, confidence)."""
    try:
        import numpy as np
    except Exception as e:
        raise RuntimeError(f"NumPy library not available: {e}")

    ref_sig, sr1 = read_wav(ref_wav_path)
    tgt_sig, sr2 = read_wav(target_wav_path)

    if len(ref_sig) == 0 or len(tgt_sig) == 0:
        return 0.0, 0.0

    if sr1 != sr2:
        raise ValueError("Sample rates do not match")

    correlation = _np_fftconvolve(ref_sig, tgt_sig[::-1])
    lag = np.argmax(correlation)
    confidence = float(np.max(correlation))
    offset_seconds = (lag - (len(tgt_sig) - 1)) / sr1

    return offset_seconds, confidence


# ─────────────────────────────────────────────────────────────────────────────
# MAIN: Timecode-First, Correlation-Fallback
# ─────────────────────────────────────────────────────────────────────────────

def sync_clip(video_path, audio_path, tmp_dir):
    """
    Sync a video clip against an audio WAV file.

    Strategy:
      1. Timecode Match  — reads BWAV bext chunk (TC) vs video ffprobe TC with overlap verification.
                           Frame-accurate, near-instant. No audio extraction needed.
      2. Correlation     — FFT waveform cross-correlation (fallback for non-TC setups).

    Returns:
      (offset_seconds, confidence, method)
      method: 'timecode' | 'correlation' | None (failed)
    """
    os.makedirs(tmp_dir, exist_ok=True)

    # ── Strategy 1: Timecode ────────────────────────────────────────────────
    _, wav_tc_seconds = read_bwav_timecode(audio_path)
    vid_tc_str, vid_fps, vid_dur = read_video_timecode(video_path)
    wav_dur = get_wav_duration(audio_path)

    if wav_tc_seconds is not None and vid_tc_str is not None and vid_fps:
        vid_tc_seconds = tc_string_to_seconds(vid_tc_str, vid_fps)
        if vid_tc_seconds is not None:
            # Check overlap between [vid_tc_seconds, vid_tc_seconds + vid_dur] and [wav_tc_seconds, wav_tc_seconds + wav_dur]
            vid_end = vid_tc_seconds + (vid_dur if vid_dur > 0 else 1.0)
            wav_end = wav_tc_seconds + (wav_dur if wav_dur > 0 else 1.0)
            
            overlap_start = max(vid_tc_seconds, wav_tc_seconds)
            overlap_end = min(vid_end, wav_end)
            overlap_duration = overlap_end - overlap_start

            # Valid TC match requires actual temporal overlap
            if overlap_duration > 0.05:
                offset = wav_tc_seconds - vid_tc_seconds
                if abs(offset) <= 600:
                    print(f"[TC] {os.path.basename(video_path)} ↔ {os.path.basename(audio_path)} | "
                          f"Offset={offset:.4f}s | Overlap={overlap_duration:.2f}s")
                    return offset, 1.0, "timecode"
                else:
                    print(f"[TC] {os.path.basename(video_path)} ↔ {os.path.basename(audio_path)} | "
                          f"Offset={offset:.4f}s (REJECTED: Offset > 10 mins)")
            else:
                print(f"[TC] {os.path.basename(video_path)} ↔ {os.path.basename(audio_path)} | "
                      f"No TC overlap (Video dur={vid_dur:.1f}s, Audio dur={wav_dur:.1f}s)")

    # ── Strategy 2: Waveform Correlation ────────────────────────────────────
    vname = os.path.splitext(os.path.basename(video_path))[0]
    aname = os.path.splitext(os.path.basename(audio_path))[0]
    ref_wav = os.path.join(tmp_dir, f"ref_{vname}.wav")
    tgt_wav = os.path.join(tmp_dir, f"tgt_{aname}.wav")

    try:
        if not extract_audio_for_sync(video_path, ref_wav):
            return None, 0, None
        if not extract_audio_for_sync(audio_path, tgt_wav):
            return None, 0, None

        offset, confidence = find_audio_offset(ref_wav, tgt_wav)
        print(f"[CORR] {os.path.basename(video_path)} ↔ {os.path.basename(audio_path)} | "
              f"Offset={offset:.4f}s | Conf={confidence:.3f}")
        return offset, confidence, "correlation"

    finally:
        for f in [ref_wav, tgt_wav]:
            if os.path.exists(f):
                os.remove(f)

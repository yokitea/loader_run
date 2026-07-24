import os
import subprocess
import numpy as np
from scipy import signal
import json
import wave

def extract_audio_for_sync(video_path, output_wav_path, sample_rate=8000):
    """
    Extracts a mono, downsampled wav file from a video or audio file for fast correlation.
    """
    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-ac", "1", "-ar", str(sample_rate),
        "-vn", "-c:a", "pcm_s16le",
        output_wav_path
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return True
    except subprocess.CalledProcessError:
        return False

def read_wav(file_path):
    with wave.open(file_path, 'rb') as wf:
        n_channels = wf.getnchannels()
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
            
        signal_array = np.frombuffer(data, dtype=dtype)
        # Normalize to float
        signal_array = signal_array.astype(np.float32)
        if np.max(np.abs(signal_array)) > 0:
            signal_array /= np.max(np.abs(signal_array))
            
        return signal_array, framerate

def find_audio_offset(ref_wav_path, target_wav_path):
    """
    Finds the time offset (in seconds) of target_wav_path relative to ref_wav_path.
    Positive offset means target starts AFTER ref.
    """
    ref_sig, sr1 = read_wav(ref_wav_path)
    tgt_sig, sr2 = read_wav(target_wav_path)
    
    if sr1 != sr2:
        raise ValueError("Sample rates do not match")
        
    # Use fftconvolve for fast cross-correlation
    correlation = signal.fftconvolve(ref_sig, tgt_sig[::-1], mode='full')
    
    # Find the peak
    lag = np.argmax(correlation)
    confidence = np.max(correlation)
    
    # Lag represents how much tgt needs to be shifted to match ref
    # If lag is len(tgt_sig) - 1, they are perfectly aligned.
    offset_samples = lag - (len(tgt_sig) - 1)
    offset_seconds = offset_samples / sr1
    
    return offset_seconds, confidence

def sync_clip(video_path, audio_path, tmp_dir):
    """
    High-level function to sync a video and audio file.
    Returns (offset_in_seconds, confidence).
    """
    os.makedirs(tmp_dir, exist_ok=True)
    ref_wav = os.path.join(tmp_dir, "ref_sync.wav")
    tgt_wav = os.path.join(tmp_dir, "tgt_sync.wav")
    
    if not extract_audio_for_sync(video_path, ref_wav):
        return None, 0
        
    if not extract_audio_for_sync(audio_path, tgt_wav):
        return None, 0
        
    try:
        offset, confidence = find_audio_offset(ref_wav, tgt_wav)
    finally:
        if os.path.exists(ref_wav):
            os.remove(ref_wav)
        if os.path.exists(tgt_wav):
            os.remove(tgt_wav)
            
    return offset, confidence

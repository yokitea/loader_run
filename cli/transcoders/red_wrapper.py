import os
import sys
import json
import subprocess
from pathlib import Path

def get_r3d_info(r3d_path: str):
    """
    Get metadata from an R3D file using red_transcoder.
    Returns a dictionary with width, height, framerate, and frame_count.
    """
    # Assuming red_transcoder is built in the red/ directory
    transcoder_path = Path(__file__).parent / "red" / "red_transcoder"
    lib_path = Path(__file__).parent.parent.parent / "RED" / "R3DSDK" / "R3DSDKv9_2_1" / "Redistributable" / "mac"
    
    if not transcoder_path.exists():
        raise FileNotFoundError(f"RED Transcoder not found at {transcoder_path}. Please build it first.")
        
    # Execute the transcoder in info mode
    result = subprocess.run(
        [str(transcoder_path), "--info", "--libpath", str(lib_path), r3d_path],
        capture_output=True,
        text=True,
        check=True
    )
    
    # Parse JSON output
    try:
        info = json.loads(result.stdout)
        return info
    except json.JSONDecodeError as e:
        raise ValueError(f"Failed to parse red_transcoder output: {result.stdout}\nError: {e}")

def transcode_r3d_to_prores(r3d_path: str, output_path: str, resolution="half"):
    """
    Transcode an R3D file to ProRes using red_transcoder piped into ffmpeg.
    resolution options: full, half, quarter, eighth
    """
    transcoder_path = Path(__file__).parent / "red" / "red_transcoder"
    
    # Get metadata first to know the dimensions
    info = get_r3d_info(r3d_path)
    
    # Calculate decoded dimensions based on resolution
    width = info["width"]
    height = info["height"]
    fps = info["framerate"]
    
    if resolution == "full":
        dec_w, dec_h = width, height
    elif resolution == "half":
        dec_w, dec_h = width // 2, height // 2
    elif resolution == "quarter":
        dec_w, dec_h = width // 4, height // 4
    elif resolution == "eighth":
        dec_w, dec_h = width // 8, height // 8
    else:
        raise ValueError("Invalid resolution. Use full, half, quarter, or eighth.")
        
    print(f"Decoding R3D at {resolution} resolution: {dec_w}x{dec_h} @ {fps}fps")
    
    # Subprocess for decoding (outputs raw frames to stdout)
    decode_cmd = [
        str(transcoder_path), 
        "--decode", r3d_path, 
        "--res", resolution
    ]
    
    decoder = subprocess.Popen(
        decode_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )
    
    # Subprocess for ffmpeg encoding (reads raw frames from stdin)
    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo",
        "-pix_fmt", "rgb48le",  # 16-bit RGB Interleaved maps to rgb48le
        "-s", f"{dec_w}x{dec_h}",
        "-r", str(fps),
        "-i", "pipe:0",
        "-c:v", "prores_ks",
        "-profile:v", "3",      # ProRes 422 HQ
        "-pix_fmt", "yuv422p10le", # Standard ProRes pixel format
        output_path
    ]
    
    encoder = subprocess.Popen(
        ffmpeg_cmd,
        stdin=decoder.stdout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    
    # Allow decoder to receive a SIGPIPE if encoder exits
    if decoder.stdout:
        decoder.stdout.close()
        
    # Read ffmpeg output in real-time (can be used for progress parsing later)
    for line in encoder.stderr:
        print(line, end="")
        
    encoder.wait()
    decoder.wait()
    
    if encoder.returncode != 0:
        raise RuntimeError(f"FFmpeg encoding failed with code {encoder.returncode}")
        
    if decoder.returncode != 0:
        # Check stderr of decoder
        err = decoder.stderr.read().decode("utf-8") if decoder.stderr else "Unknown error"
        raise RuntimeError(f"RED transcoder decoding failed with code {decoder.returncode}: {err}")
        
    print(f"Successfully transcoded {r3d_path} to {output_path}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python red_wrapper.py <input.r3d> <output.mov> [resolution]")
        sys.exit(1)
        
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    res = sys.argv[3] if len(sys.argv) > 3 else "half"
    
    transcode_r3d_to_prores(in_path, out_path, resolution=res)

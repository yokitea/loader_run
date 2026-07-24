import sys
sys.path.append('.')
from cli.transcoders.red_wrapper import get_r3d_info
def calculate_end_tc(start, dur, fps):
    return "00:00:00:00"

meta = {
    "duration_seconds": 0.0,
    "resolution": "Unknown",
    "fps": 24.0,
    "fps_str": "24/1",
    "start_tc": "00:00:00:00",
    "end_tc": "00:00:00:00"
}

try:
    r_info = get_r3d_info('/Volumes/krupuk/ARRI/Target/Pendekar_Bebek/ingested_raw/RED001/C003_C007_0211U9_001.R3D')
    meta["resolution"] = f"{r_info['width']}x{r_info['height']}"
    meta["fps"] = float(r_info['framerate'])
    if r_info.get('frame_count', 0) > 0 and meta["fps"] > 0:
        meta["duration_seconds"] = r_info['frame_count'] / meta["fps"]
        meta["end_tc"] = calculate_end_tc(meta["start_tc"], meta["duration_seconds"], meta["fps"])
except Exception as e:
    print("EXCEPTION:", e)

print(meta)

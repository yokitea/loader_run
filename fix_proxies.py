import os
import json

metadata_file = "/Volumes/krupuk/ARRI/Target/Diag/DIAN_Eps007/metadata.json"
with open(metadata_file, "r") as f:
    data = json.load(f)

for clip in data.get("clips", []):
    offset = clip.get("sync_offset")
    if offset is not None and abs(offset) > 300: # greater than 5 minutes
        print(f"Fixing clip {clip['name']}: removing huge sync offset {offset}")
        clip["sync_offset"] = None
        clip["sync_audio_path"] = None
        
        # Delete broken proxy
        proxy_path = clip.get("proxy_path")
        if proxy_path and os.path.exists(proxy_path):
            print(f"  Deleting broken 10-hour proxy: {proxy_path}")
            os.remove(proxy_path)

with open(metadata_file, "w") as f:
    json.dump(data, f, indent=4)
print("Done! You can now re-transcode.")

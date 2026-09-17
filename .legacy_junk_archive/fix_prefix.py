import os
import json
import shutil

project_dir = "/Volumes/krupuk/ARRI/Target/Diag/DIAN_Eps007"
metadata_path = os.path.join(project_dir, "metadata.json")

with open(metadata_path, 'r') as f:
    data = json.load(f)

prefix = "DIAN_"
double_prefix = "DIAN_DIAN_"

# 1. Rename directories on disk
folders = ["ingested_raw", "ingested_audio", "proxies", "stills"]
for f in folders:
    base = os.path.join(project_dir, f)
    if os.path.exists(base):
        for item in os.listdir(base):
            if item.startswith(double_prefix):
                old_path = os.path.join(base, item)
                new_item = item.replace(double_prefix, prefix)
                new_path = os.path.join(base, new_item)
                print(f"Renaming {old_path} to {new_path}")
                if os.path.exists(new_path):
                    # merge contents if new_path already exists
                    for sub in os.listdir(old_path):
                        shutil.move(os.path.join(old_path, sub), os.path.join(new_path, sub))
                    os.rmdir(old_path)
                else:
                    os.rename(old_path, new_path)

# 2. Fix metadata paths
def fix_path(p):
    if not p: return p
    if "/DIAN_DIAN_" in p:
        return p.replace("/DIAN_DIAN_", "/DIAN_")
    if "\\DIAN_DIAN_" in p:
        return p.replace("\\DIAN_DIAN_", "\\DIAN_")
    return p

for c in data.get("clips", []):
    c["original_path"] = fix_path(c.get("original_path"))
    c["ingested_path"] = fix_path(c.get("ingested_path"))
    c["proxy_path"] = fix_path(c.get("proxy_path"))
    c["still_path"] = fix_path(c.get("still_path"))
    c["sync_audio_path"] = fix_path(c.get("sync_audio_path"))
    
    if "still_paths" in c:
        for k in c["still_paths"]:
            c["still_paths"][k] = fix_path(c["still_paths"][k])

with open(metadata_path, 'w') as f:
    json.dump(data, f, indent=4)

print("Double prefix fixed in metadata and folders!")

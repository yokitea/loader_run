import requests
import json
res = requests.get("http://127.0.0.1:8000/api/metadata?dest_dir=/Volumes/krupuk/ARRI/Target/Diag/DIAN_Eps007")
data = res.json()
clips = data.get("clips", [])
if clips:
    print(clips[0].get("name"))
    print(clips[0].get("proxy_path"))
    print(clips[0].get("proxy_path_symlink"))

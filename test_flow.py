import requests

init_req = {
    "target_dir": "/tmp/test_project",
    "project_metadata": {
        "project_type": "movie",
        "project_title": "Test Title"
    }
}
res1 = requests.post("http://127.0.0.1:8000/api/project/init", json=init_req)
print("Init:", res1.status_code, res1.text)

# We need a source metadata to test move_clips
import json
import os
os.makedirs("/tmp/test_src", exist_ok=True)
with open("/tmp/test_src/metadata.json", "w") as f:
    json.dump({
        "project_metadata": {"project_title": "Src Title"},
        "clips": [{"card": "CAM_A", "name": "C001.MP4"}, {"card": "CAM_A", "name": "C002.MP4"}]
    }, f)

move_req = {
    "source_dir": "/tmp/test_src",
    "target_dir": "/tmp/test_project",
    "clip_names": ["CAM_A|C001.MP4"]
}
res2 = requests.post("http://127.0.0.1:8000/api/clips/move", json=move_req)
print("Move:", res2.status_code, res2.text)


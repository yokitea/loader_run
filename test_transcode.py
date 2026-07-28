import requests
import json
import time

dest_dir = "/Volumes/krupuk/loader_run/Target_Baru/MISTERI_AYAM_KATE/MAKG_Eps_001"
payload = {
    "dest_dir": dest_dir,
    "lut": None,
    "lut2": None,
    "project_type": "series",
    "stills_structure": "by_card",
    "selected_cards": ["CAM_A", "CAM_B"],
    "card_lut_map": {
        "CAM_A": {"mode": "selected", "path": "/Volumes/krupuk/ARRI/LUT/[SONY] SLog3SGamut3.CineToLC-709TypeA.cube"},
        "CAM_B": {"mode": "selected", "path": "/Volumes/krupuk/ARRI/LUT/[SONY] SLog3SGamut3.CineToLC-709TypeA.cube"}
    },
    "skip_existing": False
}

print("Testing Preview Stills...")
r1 = requests.post("http://127.0.0.1:8000/api/transcode/preview_stills", json=payload)
print(r1.status_code, r1.text)

if r1.status_code == 200:
    job_id = r1.json()["job_id"]
    print("Job ID:", job_id)
    while True:
        status_r = requests.get(f"http://127.0.0.1:8000/api/status/{job_id}")
        data = status_r.json()
        print(data["status"], data["progress"], data.get("description"))
        if data["status"] in ["completed", "error"]:
            break
        time.sleep(1)


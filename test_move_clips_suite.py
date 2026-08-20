import os
import shutil
import tempfile
import json
from api.main import move_clips, MoveClipRequest

def run_test():
    temp_dir = tempfile.mkdtemp(prefix="lf_test_move_")
    try:
        proj_a = os.path.join(temp_dir, "Project_A")
        proj_b = os.path.join(temp_dir, "Project_B")
        os.makedirs(proj_a, exist_ok=True)
        os.makedirs(proj_b, exist_ok=True)
        
        # Setup Project A files
        card_a = "PKM_R3D01"
        raw_dir_a = os.path.join(proj_a, "ingested_raw", card_a)
        proxy_dir_a = os.path.join(proj_a, "proxies", card_a, "_inbox")
        stills_dir_a = os.path.join(proj_a, "stills", card_a, "_inbox")
        os.makedirs(raw_dir_a, exist_ok=True)
        os.makedirs(proxy_dir_a, exist_ok=True)
        os.makedirs(stills_dir_a, exist_ok=True)
        
        # Standard Clip 1 (stays in A)
        c1_raw = os.path.join(raw_dir_a, "A001_C001.mov")
        c1_proxy = os.path.join(proxy_dir_a, "A001_C001_Proxy.mov")
        c1_still = os.path.join(stills_dir_a, "A001_C001_Still_LUT1.jpg")
        with open(c1_raw, "wb") as f: f.write(b"RAW1")
        with open(c1_proxy, "wb") as f: f.write(b"PROXY1")
        with open(c1_still, "wb") as f: f.write(b"STILL1")
        
        # RED R3D Clip 2 with .RDC folder (will move to B)
        rdc_dir_a = os.path.join(raw_dir_a, "A007_A039_1108RZ_001.RDC")
        os.makedirs(rdc_dir_a, exist_ok=True)
        c2_raw = os.path.join(rdc_dir_a, "A007_A039_1108RZ_001.R3D")
        c2_proxy = os.path.join(proxy_dir_a, "A007_A039_1108RZ_001_Proxy.mov")
        c2_still = os.path.join(stills_dir_a, "A007_A039_1108RZ_001_Still_LUT1.jpg")
        with open(c2_raw, "wb") as f: f.write(b"R3D_RAW2")
        with open(c2_proxy, "wb") as f: f.write(b"PROXY2")
        with open(c2_still, "wb") as f: f.write(b"STILL2")
        
        meta_a = {
            "project_metadata": {
                "project_title": "Project Alpha",
                "project_type": "movie"
            },
            "clips": [
                {
                    "id": "clip_1",
                    "name": "A001_C001.mov",
                    "card": card_a,
                    "ingested_path": c1_raw,
                    "proxy_path": c1_proxy,
                    "still_path": c1_still,
                    "still_paths": {"lut1": c1_still},
                    "scene": "1",
                    "take": "1",
                    "rating": "good"
                },
                {
                    "id": "clip_2",
                    "name": "A007_A039_1108RZ_001.R3D",
                    "card": card_a,
                    "ingested_path": c2_raw,
                    "proxy_path": c2_proxy,
                    "still_path": c2_still,
                    "still_paths": {"lut1": c2_still},
                    "scene": "12",
                    "take": "3",
                    "rating": "circle"
                }
            ]
        }
        with open(os.path.join(proj_a, "metadata.json"), "w") as f:
            json.dump(meta_a, f)
            
        # Setup Project B metadata
        meta_b = {
            "project_metadata": {
                "project_title": "Project Beta",
                "project_type": "movie"
            },
            "clips": []
        }
        with open(os.path.join(proj_b, "metadata.json"), "w") as f:
            json.dump(meta_b, f)
            
        print("=== RUNNING MOVE CLIPS PIPELINE SUITE (WITH RED R3D) ===")
        req = MoveClipRequest(
            source_dir=proj_a,
            target_dir=proj_b,
            clip_ids=["clip_2"]
        )
        res = move_clips(req)
        assert res["status"] == "success", f"Move clips failed: {res}"
        assert res["moved_count"] == 1, f"Expected 1 moved clip, got {res['moved_count']}"
        
        # Verify Source Project A
        with open(os.path.join(proj_a, "metadata.json"), "r") as f:
            updated_meta_a = json.load(f)
            
        clips_a = updated_meta_a.get("clips", [])
        assert len(clips_a) == 1, f"Project A should have exactly 1 clip left, found {len(clips_a)}"
        assert clips_a[0]["id"] == "clip_1", f"Remaining clip in A should be clip_1, got {clips_a[0]['id']}"
        assert not os.path.exists(c2_raw), "Moved RAW file should not exist in Project A"
        assert not os.path.exists(rdc_dir_a), "Moved .RDC folder should not exist in Project A"
        assert not os.path.exists(c2_proxy), "Moved Proxy file should not exist in Project A"
        assert not os.path.exists(c2_still), "Moved Still file should not exist in Project A"
        print("✅ Test 1: Source Project A Purged Completely (0 Ghost Clips): PASS")
        
        # Verify Target Project B
        with open(os.path.join(proj_b, "metadata.json"), "r") as f:
            updated_meta_b = json.load(f)
            
        clips_b = updated_meta_b.get("clips", [])
        assert len(clips_b) == 1, f"Project B should have exactly 1 clip, found {len(clips_b)}"
        moved_c = clips_b[0]
        assert moved_c["id"] == "clip_2", f"Project B clip ID mismatch: {moved_c['id']}"
        assert moved_c["project_title"] == "Project Beta", f"Project title mismatch: {moved_c['project_title']}"
        assert moved_c["transferred_from"] == "Project Alpha", f"Transfer origin mismatch: {moved_c['transferred_from']}"
        assert moved_c["scene"] == "12" and moved_c["take"] == "3" and moved_c["rating"] == "circle", "Metadata fields lost during transfer!"
        
        # Verify Canonical Paths in Project B (RED R3D Structure)
        expected_raw_b = os.path.join(proj_b, "ingested_raw", card_a, "A007_A039_1108RZ_001.RDC", "A007_A039_1108RZ_001.R3D")
        expected_proxy_b = os.path.join(proj_b, "proxies", card_a, "_inbox", "A007_A039_1108RZ_001_Proxy.mov")
        expected_still_b = os.path.join(proj_b, "stills", card_a, "_inbox", "A007_A039_1108RZ_001_Still_LUT1.jpg")
        
        assert os.path.exists(expected_raw_b), f"Canonical RAW not found at {expected_raw_b}"
        assert os.path.exists(expected_proxy_b), f"Canonical Proxy not found at {expected_proxy_b}"
        assert os.path.exists(expected_still_b), f"Canonical Still not found at {expected_still_b}"
        
        # Verify zero orphan folders in Project B
        for root, dirs, files in os.walk(os.path.join(proj_b, "ingested_raw")):
            rel = os.path.relpath(root, os.path.join(proj_b, "ingested_raw"))
            if rel == ".": continue
            parts = rel.split(os.sep)
            # Level 1: Card folder (PKM_R3D01), Level 2: .RDC folder (A007_...RDC)
            assert len(parts) <= 2, f"Orphan subfolder nesting detected in target: {rel}"
            
        print("✅ Test 2: Target Project B Canonical RED R3D Storage & Zero Orphan: PASS")
        print("✅ Test 3: Metadata & Asset Preservation (Scene/Take/Rating/Proxy/Still): PASS")
        print("\n🎉 ALL MOVE CLIPS TEST SUITE ASSERTIONS PASSED 100%!")
        
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

if __name__ == "__main__":
    run_test()

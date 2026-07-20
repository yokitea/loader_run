#!/usr/bin/env python3
"""Diagnostic: find all metadata.json, check still_paths, and compare actual file contents."""
import os, sys, json, hashlib, glob

def md5_file(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()

def scan():
    # Find all metadata.json files recursively
    root = os.path.dirname(os.path.abspath(__file__))
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Skip .venv, node_modules, dist, build, .git
        dirnames[:] = [d for d in dirnames if d not in {'.venv', 'node_modules', 'dist', 'build', '.git', '__pycache__'}]
        if 'metadata.json' in filenames:
            found.append(os.path.join(dirpath, 'metadata.json'))
    
    if not found:
        print("No metadata.json found!")
        return
    
    for meta_path in found:
        print(f"\n{'='*80}")
        print(f"METADATA: {meta_path}")
        print(f"{'='*80}")
        
        with open(meta_path, 'r') as f:
            data = json.load(f)
        
        clips = data.get("clips", [])
        print(f"Total clips: {len(clips)}")
        
        dest_dir = os.path.dirname(meta_path)
        stills_dir = os.path.join(dest_dir, "stills")
        
        # List all stills
        if os.path.exists(stills_dir):
            all_stills = sorted(os.listdir(stills_dir))
            print(f"\nStills directory ({stills_dir}):")
            for s in all_stills:
                sp = os.path.join(stills_dir, s)
                sz = os.path.getsize(sp)
                md5 = md5_file(sp)
                print(f"  {s}: {sz} bytes, md5={md5}")
        else:
            print(f"\nNo stills directory at {stills_dir}")
        
        print(f"\nPer-clip still_paths analysis:")
        for i, c in enumerate(clips):
            clip_name = c.get("name", "?")
            print(f"\n  [{i}] {clip_name}")
            
            # Check still_paths dict
            sp = c.get("still_paths")
            if sp:
                print(f"      still_paths keys: {list(sp.keys())}")
                for k, v in sp.items():
                    exists = os.path.exists(v) if v else False
                    if exists:
                        sz = os.path.getsize(v)
                        md5 = md5_file(v)
                        print(f"        {k}: {os.path.basename(v)} ({sz} bytes, md5={md5})")
                    else:
                        print(f"        {k}: {v} [FILE NOT FOUND!]")
            else:
                print(f"      still_paths: NOT SET")
            
            # Check legacy still_path
            legacy = c.get("still_path")
            if legacy:
                print(f"      still_path (legacy): {os.path.basename(legacy)}")

if __name__ == "__main__":
    scan()

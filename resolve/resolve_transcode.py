import os
import sys
import json
import time

# Auto-configure environment variables for DaVinci Resolve scripting
if "RESOLVE_SCRIPT_API" not in os.environ:
    if sys.platform.startswith("win"):
        path = r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"
        if os.path.exists(path):
            os.environ["RESOLVE_SCRIPT_API"] = path
    elif sys.platform.startswith("darwin"):
        path = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
        if os.path.exists(path):
            os.environ["RESOLVE_SCRIPT_API"] = path

if "RESOLVE_SCRIPT_LIB" not in os.environ:
    if sys.platform.startswith("win"):
        lib_path = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
        if os.path.exists(lib_path):
            os.environ["RESOLVE_SCRIPT_LIB"] = lib_path
    elif sys.platform.startswith("darwin"):
        lib_path = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/libfusionscript.dylib"
        if os.path.exists(lib_path):
            os.environ["RESOLVE_SCRIPT_LIB"] = lib_path

if "RESOLVE_SCRIPT_API" in os.environ:
    modules_path = os.path.join(os.environ["RESOLVE_SCRIPT_API"], "Modules")
    if os.path.exists(modules_path) and modules_path not in sys.path:
        sys.path.append(modules_path)

def get_resolve():
    try:
        import __main__
        if hasattr(__main__, "resolve"): return __main__.resolve
    except ImportError: pass
    try:
        import DaVinciResolveScript as dvr_script
        res = dvr_script.scriptapp("Resolve")
        if res: return res
    except ImportError: pass
    
    resolve_paths = []
    if sys.platform.startswith("win"):
        resolve_paths.append(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Developer\Scripting\Modules")
    elif sys.platform.startswith("darwin"):
        resolve_paths.append("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules")
        
    for p in resolve_paths:
        if os.path.exists(p) and p not in sys.path:
            sys.path.append(p)
            try:
                import DaVinciResolveScript as dvr_script
                res = dvr_script.scriptapp("Resolve")
                if res: return res
            except ImportError: pass
    return None

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("dest_dir")
    parser.add_argument("--rename", action="store_true")
    parser.add_argument("--rename-template", default="{prefix}_{basename}_SC{scene}_SH{shot}")
    parser.add_argument("--quality", default="proxy")
    parser.add_argument("--resolution", default="same")
    parser.add_argument("--auto-cst", action="store_true")
    
    args, unknown = parser.parse_known_args()
    dest_dir = args.dest_dir
    rename = args.rename
    rename_template = getattr(args, "rename_template", "{prefix}_{basename}_SC{scene}_SH{shot}")
    quality = args.quality
    resolution = args.resolution
    auto_cst = args.auto_cst
    metadata_path = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        print(f"ERROR: metadata.json not found in {dest_dir}")
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        print("ERROR: No clips to transcode.")
        sys.exit(1)

    resolve = get_resolve()
    if not resolve:
        print("ERROR: Could not connect to DaVinci Resolve. Please make sure it is running and External Scripting is set to Local.")
        sys.exit(1)
        
    project_manager = resolve.GetProjectManager()
    project = project_manager.GetCurrentProject()
    
    if not project:
        project = project_manager.CreateProject("LoaderFlow_Transcode")
        
    if auto_cst:
        project.SetSetting("colorScienceMode", "davinciYRGBColorManaged")
        project.SetSetting("rcmPresetMode", "Custom")
        project.SetSetting("rcmOutputColorSpace", "Rec.709")
        project.SetSetting("rcmOutputGamma", "Gamma 2.4")
        
    media_pool = project.GetMediaPool()
    root_folder = media_pool.GetRootFolder()
    
    session_id = str(int(time.time()))
    transcode_bin = media_pool.AddSubFolder(root_folder, f"Transcode_{session_id}")
    media_pool.SetCurrentFolder(transcode_bin)
    
    project.DeleteAllRenderJobs()
    
    proxy_dir = os.path.join(dest_dir, "proxies")
    os.makedirs(proxy_dir, exist_ok=True)
        
    def safe_flush():
        try:
            sys.stdout.flush()
        except AttributeError:
            pass
            
    print(f"PROGRESS: 0 | Initializing render jobs...")
    safe_flush()
    
    job_ids = []
    
    for i, c in enumerate(clips):
        ingested_path = os.path.abspath(c["ingested_path"])
        if not os.path.exists(ingested_path):
            print(f"Warning: {ingested_path} does not exist.")
            continue
            
        imported = media_pool.ImportMedia([ingested_path])
        if not imported:
            print(f"Warning: Failed to import {ingested_path} into Resolve.")
            continue
            
        clip_item = imported[0]
        
        # Inject project tags for generate_proxy_filename
        pm = data.get("project_metadata", {})
        c["_project_title"] = pm.get("project_title", "")
        c["_episode"] = c.get("episode") or pm.get("episode", "")
        c["_project_prefix"] = pm.get("project_prefix") or pm.get("project_code", "")
        
        try:
            from cli.utils import generate_proxy_filename
        except ImportError:
            sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from cli.utils import generate_proxy_filename
            
        proxy_filename = generate_proxy_filename(c, rename, suffix="", template=rename_template)
        
        timeline_name = f"TL_{session_id}_{proxy_filename}"
        timeline = media_pool.CreateTimelineFromClips(timeline_name, [clip_item])
        if not timeline:
            print(f"Warning: Failed to create timeline {timeline_name}")
            continue
            
        project.SetCurrentTimeline(timeline)
        
        if quality.startswith("dnxhr"):
            win_map = {
                "dnxhr_lb": "DNxHR LB",
                "dnxhr_sq": "DNxHR SQ",
                "dnxhr_hq": "DNxHR HQ",
                "dnxhr_hqx": "DNxHR HQX",
                "dnxhr_444": "DNxHR 444"
            }
            codec = win_map.get(quality, "DNxHR SQ")
        else:
            mac_map = {
                "prores_proxy": "Apple ProRes 422 Proxy",
                "prores_lt": "Apple ProRes 422 LT",
                "prores_sq": "Apple ProRes 422",
                "prores_hq": "Apple ProRes 422 HQ",
                "prores_4444": "Apple ProRes 4444"
            }
            codec = mac_map.get(quality, "Apple ProRes 422 Proxy")

        settings = {
            "SelectAllFrames": True,
            "TargetDir": proxy_dir,
            "CustomName": proxy_filename,
            "Format": "mov",
            "Codec": codec
        }
        
        if resolution != "same":
            res_map = {
                "720p": (1280, 720),
                "1080p": (1920, 1080),
                "2k": (2048, 1080),
                "4k": (3840, 2160)
            }
            if resolution in res_map:
                w, h = res_map[resolution]
                settings["FormatWidth"] = w
                settings["FormatHeight"] = h
        
        project.SetRenderSettings(settings)
            
        job_id = project.AddRenderJob()
        job_ids.append(job_id)
        
    if not job_ids:
        print("ERROR: No valid render jobs could be created.")
        sys.exit(1)
        
    print(f"PROGRESS: 5 | Starting render in DaVinci Resolve...")
    safe_flush()
    
    if not project.StartRendering():
        print("ERROR: Failed to start rendering in DaVinci Resolve.")
        sys.exit(1)
        
    while project.IsRenderingInProgress():
        time.sleep(1)
        statuses = project.GetRenderJobList()
        total_percent = 0
        valid_jobs = 0
        for job in statuses:
            try:
                # Some API versions return dict directly, some return inside a property
                if "PercentageDone" in job:
                    total_percent += float(job["PercentageDone"])
                    valid_jobs += 1
            except Exception:
                pass
                
        if valid_jobs > 0:
            avg_percent = total_percent / valid_jobs
            mapped_progress = 5 + (avg_percent * 0.95)
            print(f"PROGRESS: {mapped_progress:.1f} | Rendering in DaVinci Resolve: {avg_percent:.1f}%")
            safe_flush()
            
    print("PROGRESS: 100 | Render Complete")
    safe_flush()
    
if __name__ == "__main__":
    main()

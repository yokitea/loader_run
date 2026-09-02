import os
import sys
import json

# Auto-configure environment variables for DaVinci Resolve scripting on Windows/macOS if missing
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

# Add Modules directory to sys.path so we can import DaVinciResolveScript
if "RESOLVE_SCRIPT_API" in os.environ:
    modules_path = os.path.join(os.environ["RESOLVE_SCRIPT_API"], "Modules")
    if os.path.exists(modules_path) and modules_path not in sys.path:
        sys.path.append(modules_path)

def get_resolve():
    """Attempts to connect to a running DaVinci Resolve instance."""
    # 1. Try to load using the global resolve object (when running inside Resolve console)
    try:
        import __main__
        if hasattr(__main__, "resolve"):
            return __main__.resolve
    except ImportError:
        pass

    # 2. Try to load using the external scripting module
    try:
        import DaVinciResolveScript as dvr_script
        resolve_obj = dvr_script.scriptapp("Resolve")
        if resolve_obj:
            return resolve_obj
    except ImportError:
        pass

    # 3. Fallback check for environment variables
    # Resolve scripting requires either the module to be in python path or loaded dynamically
    # Look in common install paths
    resolve_paths = []
    if sys.platform.startswith("win"):
        resolve_paths.append(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Developer\Scripting\Modules")
    elif sys.platform.startswith("darwin"):
        resolve_paths.append("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules")
        
    for path in resolve_paths:
        if os.path.exists(path) and path not in sys.path:
            sys.path.append(path)
            try:
                import DaVinciResolveScript as dvr_script
                resolve_obj = dvr_script.scriptapp("Resolve")
                if resolve_obj:
                    return resolve_obj
            except ImportError:
                pass
                
    return None

def import_metadata_to_resolve(metadata_folder):
    """Loads metadata.json and imports proxies into organized bins in DaVinci Resolve."""
    metadata_path = os.path.join(metadata_folder, "metadata.json")
    if not os.path.exists(metadata_path):
        print(f"Error: metadata.json not found in '{metadata_folder}'", file=sys.stderr)
        return False
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        print("No clips found in metadata.json to import.", file=sys.stderr)
        return False
        
    print("Connecting to DaVinci Resolve...")
    def safe_flush():
        try:
            sys.stdout.flush()
        except AttributeError:
            pass
            
    safe_flush()
    resolve = get_resolve()
    print("Connected:", resolve)
    safe_flush()
    if not resolve:
        print("="*60, file=sys.stderr)
        print("ERROR: Could not connect to DaVinci Resolve.", file=sys.stderr)
        print("Please check that:", file=sys.stderr)
        print("  1. DaVinci Resolve is running.", file=sys.stderr)
        print("  2. External scripting is enabled in DaVinci Resolve Preferences:", file=sys.stderr)
        print("     System -> General -> External scripting using: Local", file=sys.stderr)
        print("="*60, file=sys.stderr)
        return False
        
    project_manager = resolve.GetProjectManager()
    project = project_manager.GetCurrentProject()
    if not project:
        print("Creating a new project 'LoaderFlow Ingest'...", file=sys.stderr)
        project = project_manager.CreateProject("LoaderFlow Ingest")
        if not project:
            print("Error: Could not create or open a project in Resolve.", file=sys.stderr)
            return False
            
    media_pool = project.GetMediaPool()
    root_folder = media_pool.GetRootFolder()
    
    # 1. Create structure folders (Bins)
    # We will put OK/ALT clips into "Scene X" folders, and NG clips into a central "NG_Shots" folder
    scene_folders = {}
    ng_folder = None
    
    # Helper to find or create a subfolder in a folder
    def find_or_create_subfolder(parent, folder_name):
        for sub in parent.GetSubFolderList():
            if sub.GetName() == folder_name:
                return sub
        return media_pool.AddSubFolder(parent, folder_name)
        
    # Helper to import clip and assign metadata
    imported_clips_map = {} # mapping proxy_path -> MediaPoolItem
    
    print(f"Importing {len(clips)} clips into DaVinci Resolve Media Pool...")
    
    for c in clips:
        proxy_path = c.get("proxy_path")
        if not proxy_path:
            continue
            
        # Make proxy path absolute so Resolve can locate it
        proxy_path = os.path.abspath(proxy_path)
        
        if not os.path.exists(proxy_path):
            print(f"Warning: Proxy file '{proxy_path}' does not exist. Skipping...", file=sys.stderr)
            continue
            
        rating = c.get("rating", "").upper()
        scene = c.get("scene", "")
        take = c.get("take", "")
        notes = c.get("notes", "")
        
        # Decide which Bin this clip goes to
        if rating == "NG":
            if not ng_folder:
                ng_folder = find_or_create_subfolder(root_folder, "NG_Shots")
            target_folder = ng_folder
        elif scene:
            folder_name = f"Scene {scene}"
            if folder_name not in scene_folders:
                scene_folders[folder_name] = find_or_create_subfolder(root_folder, folder_name)
            target_folder = scene_folders[folder_name]
        else:
            target_folder = find_or_create_subfolder(root_folder, "Unsorted")
            
        # Set active folder to target folder before importing
        media_pool.SetCurrentFolder(target_folder)
        
        # Import proxy file
        imported = media_pool.ImportMedia([proxy_path])
        if not imported:
            print(f"Error: Failed to import '{proxy_path}' into Resolve.", file=sys.stderr)
            continue
            
        clip_item = imported[0]
        imported_clips_map[proxy_path] = clip_item
        
        # Set Metadata
        if scene:
            clip_item.SetMetadata("Scene", str(scene))
        if take:
            clip_item.SetMetadata("Take", str(take))
        if notes:
            clip_item.SetMetadata("Description", str(notes))
        if c.get("shot"):
            clip_item.SetMetadata("Shot", str(c["shot"]))
        if c.get("camera") or c.get("cam_label"):
            clip_item.SetMetadata("Camera", str(c.get("camera") or c.get("cam_label")))
        if c.get("card"):
            clip_item.SetMetadata("Reel", str(c["card"]))
            
        # CDL / Look Metadata
        if c.get("cdl_slope") or c.get("cdl_offset") or c.get("cdl_power"):
            slope_str = " ".join(f"{v:.4f}" for v in c.get("cdl_slope", [1.0, 1.0, 1.0]))
            offset_str = " ".join(f"{v:.4f}" for v in c.get("cdl_offset", [0.0, 0.0, 0.0]))
            power_str = " ".join(f"{v:.4f}" for v in c.get("cdl_power", [1.0, 1.0, 1.0]))
            sat_str = f"{c.get('cdl_sat', 1.0):.4f}"
            cdl_desc = f"ASC_SOP: ({slope_str}) ({offset_str}) ({power_str}) | ASC_SAT: {sat_str}"
            try:
                clip_item.SetMetadata("Comments", cdl_desc)
            except Exception:
                pass
            
        # Set Clip Colors and Good Take boolean
        if rating == "OK":
            clip_item.SetMetadata("Good Take", "1")
            clip_item.SetClipColor("Green")
        elif rating == "ALT":
            clip_item.SetMetadata("Good Take", "0")
            clip_item.SetClipColor("Yellow")
        elif rating == "NG":
            clip_item.SetMetadata("Good Take", "0")
            clip_item.SetClipColor("Red")
        else:
            clip_item.SetClipColor("White")
            
        print(f"  Imported: {c['name']} -> Bin: {target_folder.GetName()} (Rating: {rating or 'None'})")

    # 2. Build Rough Cut Timeline for "OK" clips
    ok_clips = []
    for c in clips:
        if c.get("rating") == "OK" and c.get("proxy_path"):
            p_abs = os.path.abspath(c["proxy_path"])
            if p_abs in imported_clips_map:
                ok_clips.append(c)
                
    if ok_clips:
        # Sort clips by Scene and Take for a logical sequence
        def sort_key(c):
            # Parse scene to string/int for sorting
            scene_val = str(c.get("scene") or "")
            take_val = 0
            try:
                take_val = int(c.get("take") or 0)
            except ValueError:
                pass
            return (scene_val, take_val, c.get("start_tc", ""))
            
        ok_clips.sort(key=sort_key)
        timeline_items = [imported_clips_map[os.path.abspath(c["proxy_path"])] for c in ok_clips if os.path.abspath(c["proxy_path"]) in imported_clips_map]
        
        print(f"Creating a Rough Cut Timeline with {len(timeline_items)} OK takes...")
        media_pool.SetCurrentFolder(root_folder)
        
        # Native multi-track channel preservation in DaVinci Resolve
        timeline = None
        try:
            timeline = media_pool.CreateTimelineFromClips("Rough_Cut_Timeline", timeline_items)
            if timeline:
                print("Successfully created 'Rough_Cut_Timeline' with native multi-track layout!")
        except Exception as e:
            print(f"CreateTimelineFromClips fallback: {e}")
            
        if not timeline:
            timeline = media_pool.CreateEmptyTimeline("Rough_Cut_Timeline")
            if timeline:
                # Calculate max audio channels to add discrete tracks
                max_ch = 1
                for c in ok_clips:
                    num_ch = c.get("audio_channels") or c.get("channels")
                    if isinstance(num_ch, int) and num_ch > max_ch:
                        max_ch = num_ch
                curr_ch = timeline.GetTrackCount("audio")
                for t in range(curr_ch + 1, max_ch + 1):
                    timeline.AddTrack("audio", "mono")
                media_pool.AppendToTimeline(timeline_items)
                print("Successfully created 'Rough_Cut_Timeline' via AppendToTimeline!")
            else:
                print("Error: Failed to create Rough Cut Timeline.", file=sys.stderr)
    else:
        print("No OK clips available to assemble a timeline.", file=sys.stderr)
        
    print("\nSync completed successfully.")
    return True

if __name__ == "__main__":
    # If folder is passed as argument, use it; otherwise default to test folder
    folder = sys.argv[1] if len(sys.argv) > 1 else r"E:\ARRI\Target"
    import_metadata_to_resolve(folder)

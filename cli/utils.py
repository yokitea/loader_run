import os
import sys
import re
import shutil
import subprocess

def add_ffmpeg_to_path():
    """Adds standard WinGet install locations of FFmpeg or PyInstaller MEIPASS to PATH if not already present."""
    
    # Check MEIPASS first (Portable Mode)
    if getattr(sys, 'frozen', False):
        meipass_ffmpeg = os.path.join(sys._MEIPASS, "ffmpeg", "bin")
        if os.path.exists(meipass_ffmpeg):
            os.environ["PATH"] = meipass_ffmpeg + os.pathsep + os.environ["PATH"]
    else:
        # Development mode: check project directory
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        dev_ffmpeg = os.path.join(base_dir, "ffmpeg", "bin")
        if os.path.exists(dev_ffmpeg):
            os.environ["PATH"] = dev_ffmpeg + os.pathsep + os.environ["PATH"]
            
    # Check if ffmpeg is already callable
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Also check ffprobe
        subprocess.run(["ffprobe", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    except (FileNotFoundError, OSError):
        pass

    # Look for WinGet Gyan.FFmpeg or other winget ffmpeg packages
    local_appdata = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
    winget_packages_dir = os.path.join(local_appdata, "Microsoft", "WinGet", "Packages")
    if os.path.exists(winget_packages_dir):
        for root, dirs, files in os.walk(winget_packages_dir):
            if "ffmpeg.exe" in files:
                bin_dir = root
                os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]
                break

def sanitize_filename(name, replacement="-"):
    r"""Sanitizes a string to be a safe filename across macOS, Windows, and Linux.
    Replaces illegal characters: / \ : * ? " < > | and control chars with replacement (default '-').
    """
    if name is None:
        return ""
    import re
    # Replace illegal filesystem chars with replacement
    clean = re.sub(r'[\\/*?:"<>|\x00-\x1f]', replacement, str(name))
    # Replace multiple consecutive replacement chars with a single one (e.g. '--' -> '-')
    clean = re.sub(f'{re.escape(replacement)}+', replacement, clean)
    return clean.strip()

def set_finder_file_icon(target_file, image_path):
    """On macOS, sets a custom Finder icon for target_file using image_path.
    Overrides Apple AVFoundation / QuickLook 10-bit H.264 (e.g. DJI D-Log MOV) magenta/pink thumbnail bug.
    """
    if not sys.platform.startswith("darwin"):
        return False
    if not target_file or not image_path:
        return False
    if not os.path.exists(target_file) or not os.path.exists(image_path):
        return False
    try:
        from AppKit import NSWorkspace, NSImage
        img = NSImage.alloc().initWithContentsOfFile_(image_path)
        if img:
            ws = NSWorkspace.sharedWorkspace()
            return bool(ws.setIcon_forFile_options_(img, target_file, 0))
    except Exception:
        pass
    return False

def prune_empty_directories(base_dir: str, protected_names: set = None):
    """
    Recursively removes empty directories bottom-up.
    Ignores and safely deletes stray .DS_Store, AppleDouble (._*), Thumbs.db files before checking emptiness.
    Never removes base_dir itself or any name in protected_names.
    """
    if not base_dir or not os.path.exists(base_dir):
        return
    protected = protected_names or set()
    JUNK_NAMES = {'.DS_Store', 'Thumbs.db', 'desktop.ini'}
    
    for root, dirs, _ in os.walk(base_dir, topdown=False):
        for d in dirs:
            d_path = os.path.join(root, d)
            if d in protected or d_path == base_dir:
                continue
            try:
                if os.path.isdir(d_path):
                    entries = os.listdir(d_path)
                    # Filter out stray junk (macOS AppleDouble resource forks, hidden indexing files)
                    real_entries = [
                        e for e in entries 
                        if e not in JUNK_NAMES and not e.startswith('._')
                    ]
                    if not real_entries:
                        # Directory has only junk/hidden files or is empty — clean up junk files first
                        for e in entries:
                            junk_path = os.path.join(d_path, e)
                            try:
                                if os.path.isfile(junk_path) or os.path.islink(junk_path):
                                    os.remove(junk_path)
                            except Exception:
                                pass
                        os.rmdir(d_path)
                        print(f"[Prune] Cleaned up empty orphan directory: {d_path}")
            except Exception as e:
                print(f"[Prune] Warning skipping {d_path}: {e}")

def generate_proxy_filename(clip, rename=False, suffix="_Proxy", template=None):
    """Generates the proxy filename based on metadata if rename is True.
    
    Supported tags:
      {basename} - original filename without extension
      {card}     - card name (e.g. TSTH_DRONE or DRONE)
      {scene}    - scene number
      {shot}     - shot number
      {take}     - take number
      {camera}   - camera name
      {title}    - project title (must be injected into clip dict as _project_title)
      {episode}  - episode number, for series (must be injected as _episode)
      {prefix}   - project prefix/code (must be injected as _project_prefix)
    """
    if isinstance(clip, str):
        clip = {"name": clip}
    
    raw_base, _ = os.path.splitext(clip.get("name", ""))
    base_name = sanitize_filename(raw_base)
    if not rename:
        return f"{base_name}{suffix}"
    
    val_ep     = sanitize_filename(clip.get("_episode") or clip.get("episode"))
    if not template or template in ("{prefix}_{basename}_SC{scene}_SH{shot}", "{basename}_SC{scene}_SH{shot}_TK{take}"):
        if val_ep:
            template = "{prefix}_{card}_Eps{episode}_{basename}_SC{scene}_SH{shot}_TK{take}"
        else:
            template = "{prefix}_{card}_{basename}_SC{scene}_SH{shot}_TK{take}"
        
    val_scene  = sanitize_filename(clip.get("scene"))
    val_shot   = sanitize_filename(clip.get("shot"))
    val_take   = sanitize_filename(clip.get("take"))
    val_prefix = sanitize_filename(clip.get("_project_prefix") or clip.get("original_prefix") or clip.get("project_prefix") or clip.get("project_code"))
    
    val_card_raw = clip.get("card")
    if not val_card_raw:
        ing_path = (clip.get("ingested_path") or clip.get("path") or "").replace("\\", "/")
        parts_p = [p for p in ing_path.split("/") if p]
        for p in parts_p:
            if p not in ("ingest_raw", "RAW", "proxy", "PROXY", "stills", "reports") and not os.path.splitext(p)[1]:
                if any(k in p for k in ("CAM", "CARD", "FX", "A0", "B0", "C0", "D0", "TSTS")):
                    val_card_raw = p
                    break
    val_card = sanitize_filename(val_card_raw)
    # If val_card already contains the prefix (e.g. DBSB_CAM_A with prefix DBSB), avoid DBSB_DBSB_CAM_A
    if val_prefix and val_card and val_card.startswith(f"{val_prefix}_"):
        val_card = val_card[len(val_prefix) + 1:]
        
    val_cam    = sanitize_filename(clip.get("camera"))
    val_title  = sanitize_filename(clip.get("_project_title") or clip.get("project_title"))
    
    # Process tokens separated by '_'
    parts = template.split('_')
    final_parts = []
    
    for part in parts:
        token = part
        # If token contains a tag whose value is empty, discard this entire token segment!
        if "{scene}" in token and not val_scene:
            continue
        if "{shot}" in token and not val_shot:
            continue
        if "{take}" in token and not val_take:
            continue
        if "{episode}" in token and not val_ep:
            continue
        if "{prefix}" in token and not val_prefix:
            continue
        if "{card}" in token and not val_card:
            continue
        if "{camera}" in token and not val_cam:
            continue
        if "{title}" in token and not val_title:
            continue
            
        token = token.replace("{basename}", base_name)
        token = token.replace("{scene}", val_scene)
        token = token.replace("{shot}", val_shot)
        token = token.replace("{take}", val_take)
        token = token.replace("{episode}", val_ep)
        token = token.replace("{prefix}", val_prefix)
        token = token.replace("{card}", val_card)
        token = token.replace("{camera}", val_cam)
        token = token.replace("{title}", val_title)
        
        # Cleanup any dangling brackets or symbols
        token = re.sub(r'\{[a-zA-Z0-9_]+\}', '', token).strip()
        token = sanitize_filename(token)
        if token:
            final_parts.append(token)
            
    result = "_".join(final_parts)
    result = re.sub(r'_+', '_', result).strip('_')
    result = sanitize_filename(result)
    
    if not result:
        res = base_name
    else:
        res = result

    if suffix and not res.endswith(suffix):
        res = f"{res}{suffix}"
    return res


def format_custom_rename(template, clip, project_prefix="", basename=""):
    """Apply a user-defined rename template to a clip and return the formatted basename.

    Thin adapter over :func:`generate_proxy_filename` for the proxy-rename flow used by
    the transcode router: injects the caller's ``basename`` and ``project_prefix`` into a
    copy of the clip dict, then runs the shared template engine with no suffix.
    """
    c = dict(clip) if isinstance(clip, dict) else {"name": str(clip or "")}
    if basename:
        c["name"] = basename
    if project_prefix:
        c["_project_prefix"] = project_prefix
    return generate_proxy_filename(c, rename=True, suffix="", template=template)


def is_1d_lut(lut_path):
    """
    Detects if a given LUT file is a 1D LUT (e.g. LUT_1D_SIZE in .cube).
    """
    if not lut_path or not os.path.exists(lut_path):
        return False
    try:
        with open(lut_path, 'r', encoding='utf-8', errors='ignore') as f:
            for _ in range(50):
                line = f.readline()
                if not line:
                    break
                stripped = line.strip().upper()
                if stripped.startswith("LUT_1D_SIZE"):
                    return True
                if stripped.startswith("LUT_3D_SIZE"):
                    return False
    except Exception:
        pass
    return False


def clean_ffmpeg_lut(lut_path, dest_dir=None):
    if not lut_path or str(lut_path).strip() in ("", "none", "null", "undefined"):
        return None
        
    p = str(lut_path).strip()
    resolved_path = None
    
    # 1. Absolute path check
    if os.path.isabs(p) and os.path.exists(p):
        resolved_path = p
        
    # 2. Check dest_dir / project folder
    if not resolved_path and dest_dir:
        for cand in [
            os.path.join(dest_dir, p),
            os.path.join(dest_dir, f"{p}.cube"),
            os.path.join(dest_dir, "LUTs", p),
            os.path.join(dest_dir, "LUTs", f"{p}.cube"),
            os.path.join(dest_dir, "cdl_exports", p),
            os.path.join(dest_dir, "cdl_exports", f"{p}.cube"),
        ]:
            if os.path.exists(cand):
                resolved_path = cand
                break
                
    # 3. Check LoaderFlow_LUTs library dir
    if not resolved_path:
        luts_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs") if sys.platform.startswith("darwin") else os.path.expanduser("~/Videos/LoaderFlow_LUTs")
        for cand in [
            os.path.join(luts_dir, p),
            os.path.join(luts_dir, f"{p}.cube"),
            os.path.join(luts_dir, "Custom", p),
            os.path.join(luts_dir, "Custom", f"{p}.cube"),
            os.path.join(luts_dir, "Custom", "User_Graded", p),
            os.path.join(luts_dir, "Custom", "User_Graded", f"{p}.cube"),
        ]:
            if os.path.exists(cand):
                resolved_path = cand
                break
                
        # 4. Search recursively by filename or basename with .cube
        if not resolved_path and os.path.exists(luts_dir):
            base = os.path.basename(p)
            base_cube = base if base.lower().endswith(".cube") else f"{base}.cube"
            for root, _, files in os.walk(luts_dir):
                if base in files:
                    resolved_path = os.path.join(root, base)
                    break
                elif base_cube in files:
                    resolved_path = os.path.join(root, base_cube)
                    break

    # 5. Check bundled luts in app bundle / repo
    if not resolved_path:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        base = os.path.basename(p)
        base_cube = base if base.lower().endswith(".cube") else f"{base}.cube"
        for bundled_root in [
            os.path.join(repo_root, "frontend", "public", "luts"),
            getattr(sys, "_MEIPASS", "") and os.path.join(sys._MEIPASS, "frontend", "dist", "luts"),
            os.path.join(os.path.dirname(sys.executable), "frontend", "dist", "luts"),
            os.path.join(os.path.dirname(sys.executable), "..", "Resources", "frontend", "dist", "luts"),
        ]:
            if bundled_root and os.path.exists(bundled_root):
                for root, _, files in os.walk(bundled_root):
                    if base in files:
                        resolved_path = os.path.join(root, base)
                        break
                    elif base_cube in files:
                        resolved_path = os.path.join(root, base_cube)
                        break
                if resolved_path:
                    break

    if not resolved_path or not os.path.exists(resolved_path):
        return None

    try:
        import uuid
        import tempfile
        base_name, ext = os.path.splitext(os.path.basename(resolved_path))
        if not ext:
            ext = ".cube"
        clean_path = os.path.join(tempfile.gettempdir(), f"{base_name}_cleaned_{uuid.uuid4().hex[:6]}{ext}")
        with open(resolved_path, 'r', encoding='utf-8', errors='ignore') as f_in:
            with open(clean_path, 'w', encoding='utf-8') as f_out:
                for line in f_in:
                    stripped = line.strip()
                    if ext == ".cube" and (stripped.startswith("LUT_3D_INPUT_RANGE") or stripped.startswith("LUT_1D_INPUT_RANGE") or stripped.startswith("TITLE")):
                        f_out.write(f"# {line}")
                    else:
                        f_out.write(line)
        return clean_path
    except Exception as e:
        print(f"Warning: Failed to clean LUT {resolved_path}: {e}")
        return resolved_path


def setup_uuid_for_clips(clips):
    import uuid
    for clip in clips:
        if not clip.get('id'):
            clip['id'] = str(uuid.uuid4())


def native_choose_file(prompt="Select File", allowed_extensions=None):
    """
    Opens a native OS file dialog safely from any thread.
    On macOS: uses osascript (AppleScript) which runs out-of-process and never crashes Cocoa main loop.
    On Windows: uses PowerShell OpenFileDialog.
    On Linux: uses zenity (GTK), kdialog (KDE), or tkinter filedialog.
    Fallback: pywebview create_file_dialog or None.
    """
    if sys.platform.startswith("darwin"):
        try:
            type_clause = ""
            if allowed_extensions:
                types_str = ", ".join([f'"{ext.lstrip(".")}"' for ext in allowed_extensions])
                type_clause = f'of type {{{types_str}}}'
            script = f'''
            tell application "System Events"
                activate
                try
                    set chosenFile to choose file with prompt "{prompt}" {type_clause}
                    return POSIX path of chosenFile
                on error number -128
                    return ""
                end try
            end tell
            '''
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=180)
            if res.returncode == 0:
                out = res.stdout.strip()
                if out:
                    return out
                return None  # User cancelled
        except Exception as e:
            print(f"[native_choose_file] osascript error: {e}")

    elif sys.platform.startswith("win"):
        try:
            filter_str = "All files (*.*)|*.*"
            if allowed_extensions:
                ext_patterns = ";".join([f"*.{ext.lstrip('.')}" for ext in allowed_extensions])
                filter_str = f"Supported Files ({ext_patterns})|{ext_patterns}|All files (*.*)|*.*"
            ps_cmd = (
                '[System.Reflection.Assembly]::LoadWithPartialName("System.Windows.Forms") | Out-Null; '
                '$f = New-Object System.Windows.Forms.OpenFileDialog; '
                f'$f.Title = "{prompt}"; '
                f'$f.Filter = "{filter_str}"; '
                '$f.RestoreDirectory = $true; '
                'if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.FileName }'
            )
            res = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps_cmd], capture_output=True, text=True, timeout=180)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            return None
        except Exception as e:
            print(f"[native_choose_file] powershell error: {e}")

    elif sys.platform.startswith("linux"):
        # 1. Try zenity (standard on GNOME / GTK / Fedora / Nobara / Ubuntu)
        zenity = shutil.which("zenity")
        if zenity:
            try:
                cmd = [zenity, "--file-selection", f"--title={prompt}"]
                if allowed_extensions:
                    patterns = " ".join([f"*.{ext.lstrip('.')}" for ext in allowed_extensions])
                    cmd.append(f"--file-filter=Supported Files ({patterns}) | {patterns}")
                    cmd.append("--file-filter=All files | *")
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
                if res.returncode == 1:
                    return None  # User cancelled
            except Exception as e:
                print(f"[native_choose_file] zenity error: {e}")

        # 2. Try kdialog (standard on KDE Plasma)
        kdialog = shutil.which("kdialog")
        if kdialog:
            try:
                filter_str = "*.*"
                if allowed_extensions:
                    patterns = " ".join([f"*.{ext.lstrip('.')}" for ext in allowed_extensions])
                    filter_str = f"{patterns}|Supported Files\n*.*|All Files"
                cmd = [kdialog, "--title", prompt, "--getopenfilename", os.path.expanduser("~"), filter_str]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
                return None
            except Exception as e:
                print(f"[native_choose_file] kdialog error: {e}")

        # 3. Fallback to tkinter filedialog in a separate Python process to avoid main thread GUI locks
        try:
            filter_arg = ""
            if allowed_extensions:
                filter_arg = ",".join([f"*.{ext.lstrip('.')}" for ext in allowed_extensions])
            py_code = (
                "import tkinter as tk, tkinter.filedialog as fd; "
                "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
                f"types = [('Supported', '{filter_arg}'), ('All', '*.*')] if '{filter_arg}' else [('All', '*.*')]; "
                f"res = fd.askopenfilename(title='{prompt}', filetypes=types); "
                "print(res if res else ''); root.destroy()"
            )
            res = subprocess.run([sys.executable, "-c", py_code], capture_output=True, text=True, timeout=180)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            return None
        except Exception as e:
            print(f"[native_choose_file] tkinter error: {e}")

    # Fallback to pywebview if available
    try:
        import webview
        if webview.windows:
            win = webview.windows[0]
            res = win.create_file_dialog(webview.OPEN_DIALOG)
            if res and len(res) > 0:
                return res[0]
    except Exception:
        pass
    return None


def native_choose_folder(prompt="Select Folder"):
    """
    Opens a native OS folder dialog safely from any thread.
    """
    if sys.platform.startswith("darwin"):
        try:
            script = f'''
            tell application "System Events"
                activate
                try
                    set chosenFolder to choose folder with prompt "{prompt}"
                    return POSIX path of chosenFolder
                on error number -128
                    return ""
                end try
            end tell
            '''
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=180)
            if res.returncode == 0:
                out = res.stdout.strip()
                if out:
                    return out
                return None
        except Exception as e:
            print(f"[native_choose_folder] osascript error: {e}")

    elif sys.platform.startswith("win"):
        try:
            ps_cmd = f'[System.Reflection.Assembly]::LoadWithPartialName("System.windows.forms") | Out-Null; $f = New-Object System.Windows.Forms.FolderBrowserDialog; $f.Description = "{prompt}"; if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {{ $f.SelectedPath }}'
            res = subprocess.run(["powershell", "-Command", ps_cmd], capture_output=True, text=True, timeout=180)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            return None
        except Exception as e:
            print(f"[native_choose_folder] powershell error: {e}")

    elif sys.platform.startswith("linux"):
        # 1. Try zenity
        zenity = shutil.which("zenity")
        if zenity:
            try:
                cmd = [zenity, "--file-selection", "--directory", f"--title={prompt}"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
                if res.returncode == 1:
                    return None
            except Exception as e:
                print(f"[native_choose_folder] zenity error: {e}")

        # 2. Try kdialog
        kdialog = shutil.which("kdialog")
        if kdialog:
            try:
                cmd = [kdialog, "--title", prompt, "--getexistingdirectory", os.path.expanduser("~")]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
                return None
            except Exception as e:
                print(f"[native_choose_folder] kdialog error: {e}")

        # 3. Fallback to tkinter askdirectory
        try:
            py_code = (
                "import tkinter as tk, tkinter.filedialog as fd; "
                "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
                f"res = fd.askdirectory(title='{prompt}'); "
                "print(res if res else ''); root.destroy()"
            )
            res = subprocess.run([sys.executable, "-c", py_code], capture_output=True, text=True, timeout=180)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            return None
        except Exception as e:
            print(f"[native_choose_folder] tkinter error: {e}")

    try:
        import webview
        if webview.windows:
            win = webview.windows[0]
            res = win.create_file_dialog(webview.FOLDER_DIALOG)
            if res and len(res) > 0:
                return res[0]
    except Exception:
        pass
    return None

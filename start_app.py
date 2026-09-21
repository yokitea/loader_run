import os
import sys

if sys.platform.startswith("linux"):
    if "GDK_BACKEND" not in os.environ:
        os.environ["GDK_BACKEND"] = "x11,wayland"
    os.environ["WEBKIT_FORCE_COMPOSITING_MODE"] = "1"
    os.environ["WEBKIT_GST_DMABUF_SINK_DISABLED"] = "1"
    os.environ["__NV_DISABLE_EXPLICIT_SYNC"] = "1"
    os.environ["GST_PLUGIN_FEATURE_RANK"] = "vah264dec:NONE,vah265dec:NONE,vaav1dec:NONE,vavp8dec:NONE,vavp9dec:NONE,vampeg2dec:NONE,vulkanh264dec:NONE,vulkanh265dec:NONE,vadeinterlace:NONE,vacompositor:NONE"
    os.environ["GST_VAAPI_ALL_DRIVERS"] = "0"

import subprocess
import time
import threading
import multiprocessing
import uvicorn
import webview

try:
    import tkinter as tk
    from PIL import Image, ImageTk
    import PIL._tkinter_finder
except ImportError:
    pass

# ─────────────────────────────────────────────
# Splash Screen (tkinter + Pillow, cross-platform)
# ─────────────────────────────────────────────
_splash_window = None
_splash_done = threading.Event()
SPLASH_HOLD_SECONDS = 4.0   # hold time (seconds) at full opacity between fade-in and fade-out
_splash_start_time = 0.0   # recorded when splash starts showing
_splash_hold_start_time = 0.0 # recorded once fade-in completes at full opacity


def show_splash():
    """Display a borderless splash screen image with a cinematic fade-in, 4-second hold, and fade-out.
    Supports tkinter (macOS / Windows) and PyQt6 QPainter (Linux / cross-platform fallback).
    Blocks until the splash fully fades out.
    """
    global _splash_window, _splash_start_time, _splash_hold_start_time
    base = get_base_path()
    # Pick edition-specific splash inline (safe, no forward-reference to detect_edition_at_launch)
    _cli_args = [a.lower() for a in sys.argv[1:]]
    _is_studio = (
        any(a in ('--studio', 'studio', '-studio', '-s') for a in _cli_args)
        or os.environ.get('LOADERFLOW_EDITION', '').upper() == 'STUDIO'
        or os.path.exists(os.path.join(base, 'EDITION_STUDIO'))
        or (getattr(sys, 'frozen', False) and ('studio' in (os.path.basename(sys.executable) or '').lower()))
    )
    if _is_studio:
        img_path = os.path.join(base, "Splash_Screen_Studio.png")
    else:
        img_path = os.path.join(base, "Splash_Screen_Pro.jpg")
    if not os.path.exists(img_path):
        img_path = os.path.join(base, "Splash_Screen.png")   # legacy fallback
    if not os.path.exists(img_path):
        _splash_done.set()
        return

    # 1. Try Tkinter first (macOS / Windows)
    try:
        import tkinter as tk
        from PIL import Image, ImageTk

        img = Image.open(img_path).convert("RGBA")
        sw, sh = img.size

        root = tk.Tk()
        root.overrideredirect(True)
        try: root.attributes("-topmost", True)
        except Exception: pass
        root.configure(bg="black")
        try:
            root.attributes("-transparent", True)
            root.configure(bg="systemTransparent")
        except Exception: pass

        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        x = (screen_w - sw) // 2
        y = (screen_h - sh) // 2
        root.geometry(f"{sw}x{sh}+{x}+{y}")

        tk_img = ImageTk.PhotoImage(img)
        label = tk.Label(root, image=tk_img, bg="black", bd=0)
        label.pack()

        _splash_window = root
        _alpha = [0.0] # start invisible for smooth cinematic fade-in
        _splash_start_time = time.time()
        _splash_hold_start_time = 0.0

        try: root.attributes("-alpha", 0.0)
        except Exception: pass

        def _fade_in_step():
            _alpha[0] += 1.0 / 20 # ~500ms fade-in
            if _alpha[0] >= 1.0:
                _alpha[0] = 1.0
                try: root.attributes("-alpha", 1.0)
                except Exception: pass
                global _splash_hold_start_time
                _splash_hold_start_time = time.time()
                root.after(50, _poll_done)
                return
            try: root.attributes("-alpha", _alpha[0])
            except Exception: pass
            root.after(25, _fade_in_step)

        def _fade_out_step():
            _alpha[0] -= 1.0 / 25 # ~750ms smooth fade-out
            if _alpha[0] <= 0:
                root.destroy()
                return
            try: root.attributes("-alpha", max(0.0, _alpha[0]))
            except Exception:
                root.destroy()
                return
            root.after(30, _fade_out_step)

        def _poll_done():
            if _splash_done.is_set():
                _fade_out_step()
            else:
                root.after(50, _poll_done)

        root.after(20, _fade_in_step)
        root.mainloop()
        return
    except Exception:
        pass

    # 2. Native GTK3 Splash (Linux standard - rock solid, uses installed GTK3 / GdkPixbuf)
    try:
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk, Gdk, GdkPixbuf

        pixbuf = GdkPixbuf.Pixbuf.new_from_file(img_path)
        sw = pixbuf.get_width()
        sh = pixbuf.get_height()

        win = Gtk.Window(type=Gtk.WindowType.POPUP)
        win.set_decorated(False)
        win.set_resizable(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_keep_above(True)
        win.set_app_paintable(True)
        win.set_default_size(sw, sh)

        screen = Gdk.Screen.get_default()
        if screen:
            visual = screen.get_rgba_visual()
            if visual and screen.is_composited():
                win.set_visual(visual)
            try:
                geom = screen.get_monitor_geometry(0)
                x = geom.x + (geom.width - sw) // 2
                y = geom.y + (geom.height - sh) // 2
                win.move(x, y)
            except Exception:
                win.set_position(Gtk.WindowPosition.CENTER)
        else:
            win.set_position(Gtk.WindowPosition.CENTER)

        css_provider = Gtk.CssProvider()
        css_provider.load_from_data(b"window { background-color: transparent; border: none; box-shadow: none; padding: 0; margin: 0; } decoration { border: none; box-shadow: none; }")
        if screen:
            Gtk.StyleContext.add_provider_for_screen(screen, css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        image = Gtk.Image.new_from_pixbuf(pixbuf)
        win.add(image)

        win.realize()
        gdk_win = win.get_window()
        if gdk_win:
            try:
                gdk_win.set_override_redirect(True)
            except Exception:
                pass

        win.set_opacity(0.0)
        win.show_all()

        _splash_window = win
        _splash_start_time = time.time()

        # Smooth fade-in
        for i in range(1, 21):
            alpha = i / 20.0
            win.set_opacity(alpha)
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            time.sleep(0.02)
        win.set_opacity(1.0)
        _splash_hold_start_time = time.time()

        while not _splash_done.is_set():
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            time.sleep(0.02)

        # Smooth fade-out
        for i in range(1, 26):
            alpha = max(0.0, 1.0 - (i / 25.0))
            win.set_opacity(alpha)
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            time.sleep(0.02)

        win.destroy()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        return
    except Exception:
        pass

    # 3. Native PyQt6 QPainter Fallback
    try:
        from PyQt6 import QtWidgets, QtGui, QtCore
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        
        class SmoothSplash(QtWidgets.QWidget):
            def __init__(self, path):
                super().__init__()
                self.setWindowFlags(
                    QtCore.Qt.WindowType.WindowStaysOnTopHint |
                    QtCore.Qt.WindowType.FramelessWindowHint |
                    QtCore.Qt.WindowType.Tool
                )
                self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
                self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
                self.setStyleSheet("background: transparent;")
                self.pixmap = QtGui.QPixmap(path)
                self.resize(self.pixmap.size())
                screen = QtGui.QGuiApplication.primaryScreen().geometry()
                self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)
                self.opacity = 0.0

            def set_opacity(self, op):
                self.opacity = max(0.0, min(1.0, op))
                self.update()

            def paintEvent(self, event):
                painter = QtGui.QPainter(self)
                painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Source)
                painter.fillRect(self.rect(), QtCore.Qt.GlobalColor.transparent)
                if self.opacity > 0.0:
                    painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceOver)
                    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                    painter.setOpacity(self.opacity)
                    painter.drawPixmap(0, 0, self.pixmap)
                painter.end()

        splash = SmoothSplash(img_path)
        splash.show()
        _splash_window = splash
        _splash_start_time = time.time()

        steps_in = 25
        for i in range(1, steps_in + 1):
            t = i / steps_in
            op = 1.0 - (1.0 - t)**3
            splash.set_opacity(op)
            app.processEvents()
            time.sleep(0.024)
        splash.set_opacity(1.0)
        _splash_hold_start_time = time.time()

        while not _splash_done.is_set():
            app.processEvents()
            time.sleep(0.03)

        steps_out = 30
        for i in range(1, steps_out + 1):
            t = i / steps_out
            op = (1.0 - t)**2
            splash.set_opacity(op)
            app.processEvents()
            time.sleep(0.025)

        splash.close()
        return
    except Exception as e:
        try:
            with open(os.path.expanduser("~/.loaderflow_splash_error.log"), "w") as f:
                import traceback
                f.write(f"Splash screen error: {e}\n{traceback.format_exc()}")
        except Exception:
            pass
        _splash_done.set()

if sys.platform.startswith("win"):
    _original_popen = subprocess.Popen
    def _patched_popen(*args, **kwargs):
        if 'creationflags' not in kwargs:
            kwargs['creationflags'] = 0
        kwargs['creationflags'] |= subprocess.CREATE_NO_WINDOW
        return _original_popen(*args, **kwargs)
    subprocess.Popen = _patched_popen

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

def setup_luts_folder():
    if sys.platform == "darwin":
        user_movies = os.path.expanduser("~/Movies")
    else:
        user_movies = os.path.expanduser("~/Videos")
    luts_base = os.path.join(user_movies, "LoaderFlow_LUTs")
    
    folders = {
        "Sony": """LoaderFlow - Auto-CST LUT for Sony Cameras
==========================================
Download official Sony S-Log3 LUTs from:
  https://pro.sony/en_GB/products/luts

Expected filenames (case-insensitive):
  For S-Log3/S-Gamut3.Cine: must contain "slog3" AND "sgamut3cine" (or "sgamut3.cine")
  For S-Log3/S-Gamut3:      must contain "slog3" AND "sgamut3" (without cine)
  For S-Log2:               must contain "slog2"
  
Examples of valid filenames:
  SLog3_SGamut3Cine_to_Rec709.cube
  Sony_SLog3_SGamut3.Cine_709_v1.1.cube
""",
        "Canon": """LoaderFlow - Auto-CST LUT for Canon Cameras
===========================================
Expected filenames (case-insensitive):
  For C-Log2: must contain "clog2" or "clog-2"
  For C-Log3: must contain "clog3" or "clog-3"
""",
        "Panasonic": """LoaderFlow - Auto-CST LUT for Panasonic Cameras
===============================================
Expected filenames (case-insensitive):
  For V-Log: must contain "vlog" or "v-log"
""",
        "ARRI": """LoaderFlow - Auto-CST LUT for ARRI Cameras
========================================
Expected filenames (case-insensitive):
  For LogC3/LogC4: must contain "logc" or "arrilogc"
""",
        "Nikon": """LoaderFlow - Auto-CST LUT for Nikon Cameras
=========================================
Expected filenames (case-insensitive):
  For N-Log: must contain "nlog" or "n-log"
""",
        "DJI": """LoaderFlow - Auto-CST LUT for DJI Cameras
========================================
Download official DJI LUTs from:
  https://www.dji.com/downloads/softwares

Expected filenames (case-insensitive):
  For D-Log:   must contain "dji" AND "dlog" (or "d-log") AND "709"
  For D-Log M: must contain "dji" AND ("d-log m" or "dlog-m" or "dlogm") AND "709"

Examples of valid filenames:
  DJI_DLog_to_Rec709.cube
  DJI_DLog_M_to_Rec709.cube
""",
        "Custom": """LoaderFlow - Custom LUTs
========================
Place any other LUTs here. These won't be auto-detected by camera brand, but can be manually selected in the UI if implemented in the future.
"""
    }
    
    os.makedirs(luts_base, exist_ok=True)
    for folder, readme_content in folders.items():
        folder_path = os.path.join(luts_base, folder)
        os.makedirs(folder_path, exist_ok=True)
        readme_path = os.path.join(folder_path, "README.txt")
        if not os.path.exists(readme_path):
            try:
                with open(readme_path, "w") as f:
                    f.write(readme_content)
            except Exception:
                pass

    # ─── Auto-Seed Factory Preset IDTs on Launch (Safe Non-Overwrite) ───────────
    import shutil
    base_presets = None
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = os.path.join(sys._MEIPASS, "presets", "LoaderFlow_LUTs")
        if os.path.exists(candidate):
            base_presets = candidate
    if not base_presets:
        candidate = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets", "LoaderFlow_LUTs")
        if os.path.exists(candidate):
            base_presets = candidate

    if base_presets and os.path.exists(base_presets):
        for root, _, files in os.walk(base_presets):
            rel_dir = os.path.relpath(root, base_presets)
            dest_dir = os.path.join(luts_base, rel_dir) if rel_dir != "." else luts_base
            os.makedirs(dest_dir, exist_ok=True)
            for f in files:
                if f.lower().endswith((".cube", ".dat", ".3dl")) and not f.startswith("._"):
                    src_file = os.path.join(root, f)
                    dest_file = os.path.join(dest_dir, f)
                    if not os.path.exists(dest_file) or os.path.getmtime(src_file) > os.path.getmtime(dest_file):
                        try:
                            shutil.copy2(src_file, dest_file)
                        except Exception:
                            pass


def check_beta_license():
    try:
        from cli.license_manager import get_license_status
        status = get_license_status()
        if status.get("is_licensed"):
            # Fully licensed (PRO / STUDIO lifetime)
            return True, 999
        if not status.get("trial_expired"):
            return True, status.get("days_left", 30)
        return False, 0
    except Exception as e:
        print(f"License check fallback: {e}")
        return True, 30

def show_expired_message():
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        # Ensure it pops up on top
        root.attributes("-topmost", True)
        messagebox.showerror("Beta Expired", "Masa berlaku versi Beta 1 ini (30 hari) sudah habis.\n\nSilakan hubungi tim developer untuk mendapatkan versi rilis terbaru.")
        root.destroy()
    except Exception:
        print("BETA EXPIRED: Masa berlaku 30 hari habis.")

def run_server():
    uvicorn.run("api.main:app", host="0.0.0.0", port=8000, reload=False, access_log=False)

def detect_edition_at_launch() -> str:
    """
    Single source of truth for edition detection at app launch.
    Priority order:
    0. CLI argument: --studio / studio or --pro / pro
    1. LOADERFLOW_EDITION env var already set (explicit override)
    2. Frozen exe: executable name contains 'Studio'
    3. Frozen exe: native/decklink sub-dir present in _MEIPASS
    4. Dev mode: presence of native/decklink in project root (Studio dev)
       BUT only if we are running start_app.py that was explicitly started as Studio
       → use a sentinel file EDITION_STUDIO in project root
    5. Default: PRO
    """
    # 0) CLI Argument override (e.g. python3 start_app.py --studio or python3 start_app.py studio)
    args = [a.lower().strip() for a in sys.argv[1:]]
    if any(a in ('--studio', 'studio', '-studio', '-s') for a in args):
        os.environ['LOADERFLOW_EDITION'] = 'STUDIO'
        return 'STUDIO'
    elif any(a in ('--pro', 'pro', '-pro', '-p') for a in args):
        os.environ['LOADERFLOW_EDITION'] = 'PRO'
        return 'PRO'

    # 1) Explicit env override (set before launch)
    env_ed = os.environ.get('LOADERFLOW_EDITION', '').upper().strip()
    if env_ed in ('STUDIO', 'PRO'):
        return env_ed

    # 2) Frozen PyInstaller: check executable name
    if getattr(sys, 'frozen', False):
        exe = os.path.basename(sys.executable) or ''
        # PyInstaller exe name mirrors spec 'name' field: 'LoaderFlow Studio' vs 'LoaderFlow'
        if 'Studio' in exe or 'studio' in exe:
            return 'STUDIO'
        # Double-check _MEIPASS for decklink sub-dir (Studio-only native engine)
        meipass = getattr(sys, '_MEIPASS', '')
        if meipass and os.path.isdir(os.path.join(meipass, 'native', 'decklink')):
            return 'STUDIO'
        # If exe is just 'LoaderFlow' (no Studio in name) and no decklink → PRO
        return 'PRO'

    # 3) Dev mode: check for sentinel file EDITION_STUDIO placed by build script
    base = os.path.dirname(os.path.abspath(__file__))
    sentinel = os.path.join(base, 'EDITION_STUDIO')
    if os.path.exists(sentinel):
        return 'STUDIO'

    # 3b) Dev mode auto-detect: if native/decklink engine folder exists → Studio dev
    decklink_native = os.path.join(base, 'native', 'decklink')
    if os.path.isdir(decklink_native):
        print(f"[Edition] Auto-detected Studio dev mode via native/decklink engine at: {decklink_native}")
        return 'STUDIO'

    # 4) Default dev mode = PRO (Studio dev: pass --studio or set LOADERFLOW_EDITION=STUDIO)
    return 'PRO'


def main():
    multiprocessing.freeze_support()

    # --- Detect & lock in edition FIRST, before anything else ---
    _edition = detect_edition_at_launch()
    os.environ['LOADERFLOW_EDITION'] = _edition
    _is_studio = (_edition == 'STUDIO')
    _app_name  = 'LoaderFlow Studio' if _is_studio else 'LoaderFlow Pro'
    print(f"[Edition] Detected: {_edition}")

    # --- Check Beta License ---
    # Only check if running as frozen executable so devs can still run the script
    if getattr(sys, 'frozen', False):
        is_valid, days_left = check_beta_license()
        if not is_valid:
            show_expired_message()
            sys.exit(1)
        print(f"Beta version valid. {days_left} days remaining.")
    
    # --- Single-Instance Check & Port 8000 Guard ---
    import socket
    def _is_port_in_use(port=8000):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(('127.0.0.1', port)) == 0

    if _is_port_in_use(8000):
        import urllib.request as _ur
        try:
            with _ur.urlopen("http://127.0.0.1:8000/", timeout=1) as resp:
                if resp.status == 200:
                    print(f"[{_app_name}] Another instance is already active and running on port 8000.")
                    sys.exit(0)
        except Exception:
            pass
    if len(sys.argv) > 1:
        if sys.argv[1] == "--resolve-import":
            from resolve.resolve_import import import_metadata_to_resolve
            import_metadata_to_resolve(sys.argv[2])
            sys.exit(0)
        elif sys.argv[1] == "--resolve-transcode":
            from resolve.resolve_transcode import main as resolve_transcode_main
            sys.argv.pop(1)
            resolve_transcode_main()
            sys.exit(0)

    root_dir = get_base_path()
    frontend_dist = os.path.join(root_dir, "frontend", "dist")
    
    if getattr(sys, 'frozen', False):
        # We are running as PyInstaller executable
        print("Starting LoaderFlow Portable...")
    else:
        # Check if dist exists, if not build it
        if not os.path.exists(frontend_dist):
            print("Frontend dist not found. Building Vite app first...")
            subprocess.run("npm install", cwd=os.path.join(root_dir, "frontend"), shell=True)
            subprocess.run("npm run build", cwd=os.path.join(root_dir, "frontend"), shell=True)
            
    print("Setting up LUT folders...")
    setup_luts_folder()
    
    print("Starting LoaderFlow API server...")
    
    # Start server in a background thread
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()

    # Wait for server to be ready IN A BACKGROUND THREAD
    # so the main thread is free to run the tkinter splash screen.
    def _wait_for_server():
        import urllib.request as _req
        print("Waiting for server to start...")
        for _ in range(60):
            try:
                _req.urlopen("http://127.0.0.1:8000/", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        # Enforce exact 4.0s hold time after fade-in completes before signalling fade-out
        while _splash_hold_start_time <= 0.0 and not _splash_done.is_set():
            time.sleep(0.05)

        if _splash_hold_start_time > 0.0:
            elapsed = time.time() - _splash_hold_start_time
            remaining = SPLASH_HOLD_SECONDS - elapsed
            if remaining > 0:
                time.sleep(remaining)
        # Server is ready & 4-second hold completed — signal the splash to begin fading out
        _splash_done.set()

    server_wait_thread = threading.Thread(target=_wait_for_server, daemon=True)
    server_wait_thread.start()

    # Run splash on the MAIN THREAD (mandatory on macOS).
    # This blocks until the splash has fully faded out.
    show_splash()

    # Wait for server_wait_thread to finish (already done if splash was long enough)
    server_wait_thread.join(timeout=5)

    print("Opening native window...")
    # Create the pywebview window with a dark background to match the theme seamlessly
    # Use versioned URL so WebKit must fetch fresh content on every dev restart
    import time as _time
    _v = int(_time.time())
    class AppAPI:
        def __init__(self):
            self.ext_window = None
            
        def quit_app(self):
            import webview
            self.force_quit = True
            
            try:
                from api.main import job_cancel_events
                for event in job_cancel_events.values():
                    event.set()
            except Exception:
                pass
                
            try:
                for w in webview.windows:
                    w.destroy()
            except Exception:
                pass
                
            def hard_exit():
                import time, os
                time.sleep(1.0)
                os._exit(0)
            import threading
            threading.Thread(target=hard_exit, daemon=True).start()
            
        def confirm_dialog(self, title, message):
            import webview
            try:
                window = [w for w in webview.windows if 'External Monitor' not in w.title][0]
                return window.create_confirmation_dialog(title, message)
            except Exception:
                return False
            
        def set_title(self, title):
            import webview
            for w in webview.windows:
                if 'External Monitor' not in w.title:
                    w.set_title(title)
            
        def open_external_monitor(self, video_path):
            import urllib.parse
            v = int(_time.time())
            
            api_url = f"http://localhost:8000/api/file?path={urllib.parse.quote(video_path)}"
            enc_url = urllib.parse.quote(api_url)
            url = f"http://localhost:8000/?player=true&videoUrl={enc_url}&v={v}"
            
            if self.ext_window is not None:
                try:
                    self.ext_window.load_url(url)
                    self.ext_window.show()
                    return
                except Exception:
                    self.ext_window = None

            screens = webview.screens
            target_screen = screens[1] if len(screens) > 1 else screens[0]
            
            self.ext_window = webview.create_window(
                "LoaderFlow - External Monitor", 
                url, 
                screen=target_screen, 
                fullscreen=True,
                background_color='#000000',
                frameless=True
            )

        def open_live_broadcast_monitor(self):
            import webview
            v = int(_time.time())
            url = f"http://localhost:8000/?live_monitor=true&v={v}"
            
            if self.ext_window is not None:
                try:
                    self.ext_window.load_url(url)
                    self.ext_window.show()
                    return
                except Exception:
                    self.ext_window = None

            screens = webview.screens
            target_screen = screens[1] if len(screens) > 1 else screens[0]
            
            self.ext_window = webview.create_window(
                "LoaderFlow Studio — External Monitor", 
                url, 
                screen=target_screen, 
                width=1280,
                height=720,
                min_size=(640, 360),
                resizable=True,
                fullscreen=False,
                background_color='#000000',
                js_api=self
            )

        def toggle_live_broadcast_fullscreen(self):
            if self.ext_window is not None:
                try:
                    self.ext_window.toggle_fullscreen()
                except Exception:
                    pass

        def close_live_broadcast_monitor(self):
            if self.ext_window is not None:
                try:
                    self.ext_window.destroy()
                except Exception:
                    pass
                self.ext_window = None

        def open_gallery_external(self, url):
            import webview
            
            if self.ext_window is not None:
                try:
                    self.ext_window.load_url(url)
                    self.ext_window.show()
                    return
                except Exception:
                    self.ext_window = None

            screens = webview.screens
            target_screen = screens[1] if len(screens) > 1 else screens[0]
            
            self.ext_window = webview.create_window(
                "LoaderFlow - External Gallery", 
                url, 
                screen=target_screen, 
                width=1280,
                height=720,
                background_color='#111111',
                js_api=self
            )

        def open_scopes_external(self):
            import webview
            
            if hasattr(self, 'scopes_window') and self.scopes_window is not None:
                try:
                    self.scopes_window.show()
                    return
                except Exception:
                    self.scopes_window = None

            try:
                screens = webview.screens
                target_screen = screens[1] if len(screens) > 1 else screens[0]
                
                url = "http://localhost:8000/scopes.html"
                self.scopes_window = webview.create_window(
                    "LoaderFlow Studio — Broadcast Scopes Suite", 
                    url, 
                    screen=target_screen, 
                    width=1100,
                    height=750,
                    background_color='#07090e'
                )
            except Exception as e:
                print(f"[LoaderFlow] open_scopes_external error: {e}")

        def close_scopes_external(self):
            if hasattr(self, 'scopes_window') and self.scopes_window is not None:
                try:
                    self.scopes_window.destroy()
                except Exception:
                    pass
                self.scopes_window = None

        def close_gallery_external(self):
            if self.ext_window is not None:
                try:
                    self.ext_window.destroy()
                except Exception:
                    pass
                self.ext_window = None

            # Sync button state in main window
            import webview
            for w in webview.windows:
                if 'External Monitor' not in w.title and 'External Gallery' not in w.title:
                    try:
                        w.evaluate_js("""
                            const btn = document.getElementById('btn-ext-monitor');
                            if(btn) {
                                btn.classList.remove('active-ext');
                                btn.innerHTML = '🖥️ External Monitor';
                                btn.style.backgroundColor = '';
                                btn.style.color = '';
                            }
                        """)
                    except Exception:
                        pass

    # ── CRITICAL: Inject NSCameraUsageDescription into runtime Info.plist ─────────────────
    # macOS TCC requires NSCameraUsageDescription in the app's Info.plist before it will
    # grant camera access to WKWebView (WebContent XPC process). When running as python3
    # (development mode), Python.app's Info.plist does NOT include this key.
    # pywebview already injects NSAppTransportSecurity this way — we do the same.
    if sys.platform == "darwin":
        try:
            import AppKit, Foundation
            bundle = AppKit.NSBundle.mainBundle()
            info = bundle.localizedInfoDictionary() or bundle.infoDictionary()
            if 'NSCameraUsageDescription' not in info:
                info['NSCameraUsageDescription'] = (
                    'LoaderFlow needs camera access for the Live Camera Feed '
                    'and Live Grade Inspector (QuickCDL).'
                )
                print("[MediaCapture] NSCameraUsageDescription injected into NSBundle ✓")
            else:
                print("[MediaCapture] NSCameraUsageDescription already present ✓")
        except Exception as e:
            print(f"[MediaCapture] NSCameraUsageDescription injection note: {e}")

    # Enable camera and media capture in Cocoa WKWebView (macOS)
    if sys.platform == "darwin":
        try:
            from webview.platforms import cocoa
            import WebKit
            import objc

            # Patch WKUIDelegate to auto-grant camera/mic capture requests
            try:
                @objc.typedSelector(b'v@:@@@q@?')
                def webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_(
                    self, webview, origin, frame, capture_type, decision_handler
                ):
                    if decision_handler:
                        try:
                            decision_handler(1)  # WKPermissionDecisionGrant = 1
                        except Exception:
                            pass

                cocoa.BrowserView.BrowserDelegate.webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_ = (
                    webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_
                )
                print("[MediaCapture] Cocoa BrowserDelegate media capture permission handler registered ✓")
            except Exception as ex_del:
                print(f"[MediaCapture] Cocoa delegate method note: {ex_del}")
            
            orig_init = cocoa.BrowserView.__init__
            def patched_init(self, window):
                orig_init(self, window)
                try:
                    cfg = self.webview.configuration()
                    if hasattr(cfg, '_setMediaCaptureEnabled_'):
                        try: cfg._setMediaCaptureEnabled_(True)
                        except Exception: pass
                    if hasattr(cfg, 'setAllowsInlineMediaPlayback_'):
                        try: cfg.setAllowsInlineMediaPlayback_(True)
                        except Exception: pass
                    if hasattr(cfg, 'setMediaTypesRequiringUserActionForPlayback_'):
                        try: cfg.setMediaTypesRequiringUserActionForPlayback_(0)
                        except Exception: pass
                    prefs = cfg.preferences()
                    if hasattr(prefs, '_setMediaDevicesEnabled_'):
                        try: prefs._setMediaDevicesEnabled_(True)
                        except Exception: pass
                    if hasattr(prefs, '_setMediaStreamEnabled_'):
                        try: prefs._setMediaStreamEnabled_(True)
                        except Exception: pass
                    if hasattr(prefs, '_setMediaCaptureRequiresSecureConnection_'):
                        try: prefs._setMediaCaptureRequiresSecureConnection_(False)
                        except Exception: pass
                    if hasattr(prefs, '_setGetUserMediaRequiresFocus_'):
                        try: prefs._setGetUserMediaRequiresFocus_(False)
                        except Exception: pass
                    if hasattr(prefs, '_setMediaCapabilityGrantsEnabled_'):
                        try: prefs._setMediaCapabilityGrantsEnabled_(True)
                        except Exception: pass
                    if hasattr(prefs, '_setInvisibleMediaAutoplayNotPermitted_'):
                        try: prefs._setInvisibleMediaAutoplayNotPermitted_(False)
                        except Exception: pass
                    print("[MediaCapture] WKWebView media prefs: configured ✓")
                except Exception as ex:
                    print(f"[MediaCapture] Preferences setup note: {ex}")
            cocoa.BrowserView.__init__ = patched_init
            print("[MediaCapture] macOS Cocoa WKWebView Camera Media Capture ACTIVE")
        except Exception as e:
            print(f"[MediaCapture] Cocoa delegate patch note: {e}")



    api = AppAPI()
    is_linux = sys.platform.startswith("linux")
    window = webview.create_window(
        _app_name,
        f'http://localhost:8000?v={_v}', 
        width=1920, 
        height=1080,
        hidden=False if is_linux else True, # On Linux, keep hidden=False so GTK window manager maps it reliably
        background_color='#12151b',
        text_select=False,
        js_api=api
    )

    def on_loaded():
        # Once WebEngine has finished loading the DOM and React is painted, reveal the window
        def _reveal():
            time.sleep(0.15)
            try:
                window.show()
            except Exception:
                pass
        threading.Thread(target=_reveal, daemon=True).start()

    if not is_linux:
        window.events.loaded += on_loaded
    
    def prevent_system_quit():
        if getattr(api, 'force_quit', False):
            return True 
        
        # We removed the native confirmation dialog because calling NSAlert during 
        # a macOS Dock Quit (applicationShouldTerminate) deadlocks the Cocoa runloop.
        api.force_quit = True
        
        # Cancel all running jobs to stop FFmpeg subprocesses
        try:
            from api.main import job_cancel_events
            for event in job_cancel_events.values():
                event.set()
        except Exception:
            pass

        # Stop DeckLink hardware output & kill engine process cleanly
        try:
            from api.decklink_manager import stop_decklink_stream, cleanup_orphaned_decklink_engines
            stop_decklink_stream()
            cleanup_orphaned_decklink_engines()
        except Exception:
            pass
            
        # Close any other windows (External Monitor/Gallery) so webview.start() can return
        import webview
        for w in webview.windows:
            if w != window:
                try:
                    w.destroy()
                except Exception:
                    pass
        
        # Fallback hard-exit in case pywebview Cocoa runloop hangs after window destruction
        def hard_exit():
            import time, os
            time.sleep(0.5)
            os._exit(0)
        import threading
        threading.Thread(target=hard_exit, daemon=True).start()
        
        return True



    window.events.closing += prevent_system_quit

    # Nuke the macOS Quit menu item (and Cmd+Q shortcut) entirely
    def remove_quit_menu_loop():
        import sys
        if not sys.platform.startswith("darwin"): return
        import time
        from AppKit import NSApplication
        
        for _ in range(20):
            time.sleep(0.5)
            try:
                app = NSApplication.sharedApplication()
                main_menu = app.mainMenu()
                if main_menu:
                    # Remove Quit & About from App Menu (Index 0)
                    app_menu = main_menu.itemAtIndex_(0).submenu()
                    if app_menu:
                        for i in range(app_menu.numberOfItems() - 1, -1, -1):
                            item = app_menu.itemAtIndex_(i)
                            if item:
                                action_str = str(item.action())
                                if item.keyEquivalent().lower() == 'q' or 'terminate:' in action_str or 'orderFrontStandardAboutPanel:' in action_str:
                                    app_menu.removeItemAtIndex_(i)
                                    
                    # Remove "Show Tab Bar" from View Menu or any menu
                    for m_idx in range(main_menu.numberOfItems()):
                        submenu = main_menu.itemAtIndex_(m_idx).submenu()
                        if submenu:
                            for i in range(submenu.numberOfItems() - 1, -1, -1):
                                item = submenu.itemAtIndex_(i)
                                if item:
                                    action_str = str(item.action())
                                    title_str = str(item.title()).lower()
                                    if 'toggletabbar' in action_str.lower() or 'tab bar' in title_str:
                                        submenu.removeItemAtIndex_(i)
                                        
                # Enforce dark background on native macOS NSWindow and WKWebView
                try:
                    from AppKit import NSColor
                    dark_ns_color = NSColor.colorWithCalibratedRed_green_blue_alpha_(18/255.0, 18/255.0, 20/255.0, 1.0)
                    for win in app.windows():
                        if hasattr(win, 'setBackgroundColor_'):
                            win.setBackgroundColor_(dark_ns_color)
                        if hasattr(win, 'setTabbingMode_'):
                            win.setTabbingMode_(2) # NSWindowTabbingModeDisallowed = 2
                        c_view = win.contentView() if hasattr(win, 'contentView') else None
                        if c_view:
                            if hasattr(c_view, 'setValue_forKey_'):
                                c_view.setValue_forKey_(False, "drawsBackground")
                            if hasattr(c_view, 'setUnderPageBackgroundColor_'):
                                c_view.setUnderPageBackgroundColor_(dark_ns_color)
                except Exception:
                    pass
                        
                # We do not return immediately, we keep looping a few more times 
                # to catch lazy-loaded menus injected by macOS WindowServer
                # (but we can stop early if we did at least 5 iterations)
                if _ > 5:
                    return

            except Exception:
                pass

    threading.Thread(target=remove_quit_menu_loop, daemon=True).start()

    # Pywebview handles window closing natively. When all windows
    # are closed, webview.start() returns and the finally block will safely call os._exit(0)

    # Note: Cmd+Q and Dock quit are handled natively by pywebview's own Cocoa delegate.
    # We do NOT hook NSApplicationWillTerminateNotification because interfering with
    # the macOS termination sequence causes WKWebView to leak its WindowServer connection,
    # which makes Finder freeze (requires Relaunch). Let macOS handle it cleanly.

    # Define native menu items
    import webview.menu as wm
    
    def open_settings():
        window.evaluate_js("document.getElementById('btn-settings').click()")
        
    def open_about():
        try:
            window.evaluate_js("const b = document.getElementById('btn-about'); if (b) b.click();")
        except Exception as e:
            print(f"open_about error: {e}")
        
    def open_tutorial():
        try:
            window.evaluate_js("alert('Tutorial documentation is currently in progress. Stay tuned!')")
        except Exception:
            pass
            
    menu_items = [
        wm.Menu(
            'Help',
            [
                wm.MenuAction('About LoaderFlow...', open_about),
                wm.MenuSeparator(),
                wm.MenuAction('Tutorial...', open_tutorial),
            ]
        )
    ]
    
    # Clear pywebview cache to force fresh JS load after rebuilds
    import shutil
    is_dev = not getattr(sys, 'frozen', False)
    
    # macOS cache
    pywebview_cache_mac = os.path.expanduser("~/Library/Caches/pywebview")
    if os.path.exists(pywebview_cache_mac) and is_dev:
        try:
            shutil.rmtree(pywebview_cache_mac)
        except Exception:
            pass

    # Windows cache
    if sys.platform == "win32" and is_dev:
        for appdata_var in ["APPDATA", "LOCALAPPDATA"]:
            p = os.path.join(os.environ.get(appdata_var, ""), "pywebview")
            if os.path.exists(p):
                try:
                    shutil.rmtree(p)
                except Exception:
                    pass
    
    enable_debug = "--debug" in sys.argv
    try:
        # On macOS, pywebview must run in the main thread
        # Set window icon dynamically for Windows/Linux only, and only if it exists
        start_kwargs = {'debug': enable_debug, 'private_mode': False}
        if sys.platform.startswith("darwin"):
            start_kwargs['menu'] = menu_items
        elif sys.platform.startswith("linux"):
            start_kwargs['gui'] = 'gtk'
        else:
            icon_path = os.path.join(get_base_path(), 'Icon', 'loaderflow_pro.ico')
            if os.path.exists(icon_path):
                start_kwargs['icon'] = icon_path
                
        webview.start(**start_kwargs)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import traceback
        traceback.print_exc()
    finally:
        print("Shutting down...")
        # Stop DeckLink hardware output & kill engine process cleanly
        try:
            from api.decklink_manager import stop_decklink_stream, cleanup_orphaned_decklink_engines
            stop_decklink_stream()
            cleanup_orphaned_decklink_engines()
        except Exception:
            pass
        os._exit(0)

if __name__ == "__main__":
    main()

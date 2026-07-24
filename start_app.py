import os
import sys
import subprocess
import time
import threading
import multiprocessing
import uvicorn
import webview

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

def check_beta_license():
    import json
    import base64
    from datetime import datetime, timedelta
    
    app_data = os.getenv("APPDATA")
    if not app_data:
        app_data = os.path.expanduser("~")
        
    license_dir = os.path.join(app_data, "LoaderFlow")
    os.makedirs(license_dir, exist_ok=True)
    license_file = os.path.join(license_dir, "beta_license.dat")
    
    current_time = datetime.now()
    
    if not os.path.exists(license_file):
        # First run! Save the current timestamp
        expiry_date = current_time + timedelta(days=30)
        data = {"first_run": current_time.timestamp(), "expiry": expiry_date.timestamp()}
        # Simple obfuscation
        b64_data = base64.b64encode(json.dumps(data).encode()).decode()
        with open(license_file, "w") as f:
            f.write(b64_data)
        return True, 30
    
    try:
        with open(license_file, "r") as f:
            b64_data = f.read()
        data = json.loads(base64.b64decode(b64_data.encode()).decode())
        expiry_time = datetime.fromtimestamp(data["expiry"])
        
        days_left = (expiry_time - current_time).days
        
        if current_time > expiry_time:
            return False, 0
        return True, max(0, days_left)
    except Exception:
        # If file is tampered, assume expired
        return False, 0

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
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=False)

def main():
    multiprocessing.freeze_support()
    
    # --- Check Beta License ---
    # Only check if running as frozen executable so devs can still run the script
    if getattr(sys, 'frozen', False):
        is_valid, days_left = check_beta_license()
        if not is_valid:
            show_expired_message()
            sys.exit(1)
        print(f"Beta version valid. {days_left} days remaining.")
    
    # --- Intercept Resolve CLI ---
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
            
    print("Starting LoaderFlow API server...")
    
    # Start server in a background thread
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    
    # Wait for server to start
    import urllib.request
    print("Waiting for server to start...")
    for _ in range(30):
        try:
            urllib.request.urlopen("http://127.0.0.1:8000/", timeout=1)
            break
        except Exception:
            time.sleep(0.5)

    print("Opening native window...")
    # Create the pywebview window with a dark background to match the theme seamlessly
    # Use versioned URL so WebKit must fetch fresh content on every dev restart
    import time as _time
    _v = int(_time.time())
    class AppAPI:
        def __init__(self):
            self.ext_window = None
            
        def quit_app(self):
            import os
            os._exit(0)
            
        def open_external_monitor(self, video_path):
            import urllib.parse
            v = int(_time.time())
            
            api_url = f"http://127.0.0.1:8000/api/file?path={urllib.parse.quote(video_path)}"
            enc_url = urllib.parse.quote(api_url)
            url = f"http://127.0.0.1:8000/?player=true&videoUrl={enc_url}&v={v}"
            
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

    api = AppAPI()
    window = webview.create_window(
        'LoaderFlow', 
        f'http://127.0.0.1:8000?v={_v}', 
        width=1920, 
        height=1080,
        background_color='#161616',
        text_select=False,
        js_api=api
    )
    
    # Define native menu items
    import webview.menu as wm
    
    def open_settings():
        window.evaluate_js("document.getElementById('btn-settings').click()")
        
    def open_about():
        window.evaluate_js("document.getElementById('btn-about').click()")
        
    menu_items = [
        wm.Menu(
            'LoaderFlow',
            [
                wm.MenuAction('About LoaderFlow', open_about),
                wm.MenuSeparator(),
                wm.MenuAction('Preferences...', open_settings),
            ]
        )
    ]
    
    # Clear pywebview WebKit cache to force fresh JS load after rebuilds
    import shutil
    pywebview_cache = os.path.expanduser("~/Library/Caches/pywebview")
    if os.path.exists(pywebview_cache) and not getattr(sys, 'frozen', False):
        try:
            shutil.rmtree(pywebview_cache)
        except Exception:
            pass  # Non-critical, proceed anyway
    
    try:
        # On macOS, pywebview must run in the main thread
        webview.start(menu=menu_items, debug=False)
    except KeyboardInterrupt:
        pass
    finally:
        print("Shutting down...")
        os._exit(0)

if __name__ == "__main__":
    main()

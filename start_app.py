import os
import sys
import subprocess
import time
import webbrowser
import threading
import multiprocessing
import uvicorn

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

def open_browser():
    import urllib.request
    import urllib.error
    print("Waiting for server to start before opening browser...")
    for _ in range(30):
        try:
            urllib.request.urlopen("http://127.0.0.1:8000/", timeout=1)
            break
        except Exception:
            time.sleep(0.5)
    print("Opening browser...")
    url = "http://127.0.0.1:8000"
    
    # Try to open in Chrome / Edge App Mode for a standalone feel
    opened_app_mode = False
    
    import subprocess
    import shutil
    import sys
    
    # List of common executables for chromium-based browsers
    browser_names = []
    if sys.platform.startswith("win"):
        browser_names = [
            "chrome", 
            "msedge", 
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        ]
    elif sys.platform.startswith("darwin"):
        browser_names = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
        ]
        
    for b in browser_names:
        executable = shutil.which(b) if not os.path.isabs(b) else b
        if executable and os.path.exists(executable):
            try:
                subprocess.Popen([executable, f"--app={url}"])
                opened_app_mode = True
                break
            except Exception:
                pass
                
    if not opened_app_mode:
        webbrowser.open(url)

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
    
    # Start browser in a background thread so it opens after uvicorn starts
    threading.Thread(target=open_browser, daemon=True).start()
    
    # Use the import string for auto-reloading if not frozen, but directly run if frozen
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=not getattr(sys, 'frozen', False))

if __name__ == "__main__":
    main()

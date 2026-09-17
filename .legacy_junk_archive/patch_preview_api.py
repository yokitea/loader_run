with open("api/main.py", "r") as f:
    content = f.read()

preview_endpoint = """
class PreviewRequest(BaseModel):
    clip_path: str
    mode: str = "fullscreen"

@app.post("/api/preview")
def preview_clip(req: PreviewRequest):
    if not os.path.exists(req.clip_path):
        raise HTTPException(status_code=404, detail="File not found")
        
    import subprocess
    import sys
    if req.mode == "decklink":
        raise HTTPException(status_code=501, detail="Decklink preview is pending hardware installation.")
    else:
        try:
            try:
                subprocess.run(["ffplay", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                has_ffplay = True
            except (subprocess.CalledProcessError, FileNotFoundError):
                has_ffplay = False
                
            if has_ffplay:
                subprocess.Popen(["ffplay", "-fs", "-autoexit", req.clip_path])
            else:
                if sys.platform.startswith("darwin"):
                    subprocess.Popen(["open", "-a", "QuickTime Player", req.clip_path])
                    def full_screen_applescript():
                        import time
                        time.sleep(1.5)
                        subprocess.run(["osascript", "-e", 'tell application "QuickTime Player" to present document 1'])
                        subprocess.run(["osascript", "-e", 'tell application "QuickTime Player" to play document 1'])
                    import threading
                    threading.Thread(target=full_screen_applescript).start()
                elif sys.platform.startswith("win"):
                    os.startfile(req.clip_path)
                else:
                    subprocess.Popen(["xdg-open", req.clip_path])
            return {"status": "success"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

"""
content = content.replace("@app.post(\"/api/exit\")", preview_endpoint + "\n@app.post(\"/api/exit\")")

with open("api/main.py", "w") as f:
    f.write(content)

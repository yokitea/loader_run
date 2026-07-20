with open("cli/exporters.py", "r") as f:
    content = f.read()

# Add Fullscreen button to HTML
controls_old = """        <div class="view-controls" id="view-controls" style="display: none;">
            <button class="view-btn active" data-view="lut1">LUT 1</button>
            <button class="view-btn" data-view="log">Log</button>
            <button class="view-btn" data-view="lut2">LUT 2</button>
            <button class="view-btn" data-view="split">Compare (Split)</button>
        </div>"""

controls_new = """        <div class="view-controls" id="view-controls" style="display: none;">
            <button class="view-btn active" data-view="lut1">LUT 1</button>
            <button class="view-btn" data-view="log">Log</button>
            <button class="view-btn" data-view="lut2">LUT 2</button>
            <button class="view-btn" data-view="split">Compare (Split)</button>
            <button class="view-btn" id="btn-fullscreen" style="background: var(--accent-gold); color: var(--bg-dark); font-weight: bold; margin-left: 10px;">⛶ Fullscreen</button>
        </div>"""

if controls_old in content:
    content = content.replace(controls_old, controls_new)
else:
    print("Could not find view controls in exporters.py")

script_old = """        const viewBtns = document.querySelectorAll('.view-btn');"""
script_new = """        const viewBtns = document.querySelectorAll('.view-btn:not(#btn-fullscreen)');
        const btnFullscreen = document.getElementById('btn-fullscreen');
        
        btnFullscreen.onclick = () => {
            if (!document.fullscreenElement) {
                document.documentElement.requestFullscreen().catch(err => {
                    console.log(`Error attempting to enable fullscreen: ${err.message}`);
                });
            } else {
                document.exitFullscreen();
            }
        };"""

if script_old in content:
    content = content.replace(script_old, script_new)
else:
    print("Could not find script initialization in exporters.py")

with open("cli/exporters.py", "w") as f:
    f.write(content)
print("Added Fullscreen button to Gallery Report HTML.")

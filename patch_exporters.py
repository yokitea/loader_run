import os
import json
import re

exporters_path = "cli/exporters.py"

with open(exporters_path, "r", encoding="utf-8") as f:
    content = f.read()

# We need to replace export_gallery_report completely.
# Let's find it.
start_str = "def export_gallery_report(clips_data, output_path):"
start_idx = content.find(start_str)

new_func = """def export_gallery_report(clips_data, output_path):
    html = '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>LoaderFlow Gallery Report</title>
    <style>
        :root {
            --bg-dark: #121214;
            --panel-bg: #202024;
            --border-color: #323238;
            --text-main: #e1e1e6;
            --text-muted: #a8a8b3;
            --accent-gold: #fba84a;
        }
        body {
            background-color: var(--bg-dark);
            color: var(--text-main);
            font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            margin: 0;
            display: flex;
            flex-direction: column;
            height: 100vh;
        }
        
        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 20px 40px;
            background-color: var(--panel-bg);
            border-bottom: 1px solid var(--border-color);
        }
        .header h1 {
            margin: 0;
            font-size: 24px;
            color: var(--text-main);
            font-weight: 600;
        }
        .header h1 span { color: var(--accent-gold); }
        .meta-tags {
            display: flex;
            gap: 20px;
            color: var(--text-muted);
            font-size: 13px;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .meta-tags span strong { color: var(--text-main); }
        
        .main-stage {
            flex-grow: 1;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 20px;
            overflow: hidden;
        }
        
        .view-controls {
            margin-bottom: 15px;
            display: flex;
            gap: 10px;
            background: var(--panel-bg);
            padding: 6px;
            border-radius: 8px;
            border: 1px solid var(--border-color);
        }
        
        .view-btn {
            background: transparent;
            border: none;
            color: var(--text-muted);
            padding: 6px 16px;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
            font-weight: 600;
            transition: all 0.2s;
        }
        .view-btn:hover { color: var(--text-main); }
        .view-btn.active {
            background: #323238;
            color: var(--accent-gold);
        }
        
        .image-container {
            width: 100%;
            max-width: 1400px;
            height: 65vh;
            display: flex;
            justify-content: center;
            align-items: center;
            background: #000;
            border-radius: 12px;
            border: 1px solid var(--border-color);
            overflow: hidden;
            box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);
            position: relative;
        }
        
        .image-layer {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: contain;
            display: none;
        }
        .image-layer.active { display: block; }
        
        .split-container {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            display: none;
        }
        .split-container.active { display: block; }
        
        .split-image {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: contain;
        }
        .split-overlay {
            position: absolute;
            top: 0;
            left: 0;
            width: 50%;
            height: 100%;
            overflow: hidden;
            border-right: 2px solid var(--accent-gold);
        }
        .split-overlay img {
            width: 100%;
            height: 100%;
            object-fit: contain;
            /* Object-position required to keep left-aligned or center when parent width changes */
            object-position: left center;
        }
        
        .slider-handle {
            position: absolute;
            top: 0;
            bottom: 0;
            left: 50%;
            width: 4px;
            background: var(--accent-gold);
            cursor: ew-resize;
            transform: translateX(-50%);
            z-index: 10;
        }
        .slider-handle::after {
            content: "⇦ ⇨";
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            background: var(--accent-gold);
            color: #000;
            padding: 4px 8px;
            border-radius: 12px;
            font-size: 10px;
            font-weight: bold;
            letter-spacing: 2px;
        }
        
        .no-image {
            color: var(--text-muted);
            font-size: 14px;
            display: none;
        }
        
        .active-meta {
            margin-top: 15px;
            display: flex;
            gap: 24px;
            font-size: 14px;
            color: var(--text-muted);
            background: var(--panel-bg);
            padding: 12px 24px;
            border-radius: 100px;
            border: 1px solid var(--border-color);
        }
        .active-meta strong { color: var(--accent-gold); margin-left: 6px; }
        
        .thumbnail-strip {
            height: 160px;
            background-color: var(--panel-bg);
            border-top: 1px solid var(--border-color);
            padding: 20px 40px;
            display: flex;
            gap: 16px;
            overflow-x: auto;
            align-items: center;
        }
        
        .thumbnail {
            min-width: 180px;
            height: 100px;
            border-radius: 8px;
            overflow: hidden;
            border: 2px solid transparent;
            cursor: pointer;
            opacity: 0.6;
            transition: all 0.2s;
            background: #000;
            display: flex;
            justify-content: center;
            align-items: center;
            position: relative;
        }
        .thumbnail img {
            width: 100%;
            height: 100%;
            object-fit: cover;
        }
        
        .thumbnail:hover { opacity: 0.8; }
        
        .thumbnail.active {
            opacity: 1;
            border-color: var(--accent-gold);
            transform: scale(1.05);
        }
        
        .thumbnail .clip-label {
            position: absolute;
            bottom: 0;
            left: 0;
            right: 0;
            background: rgba(0,0,0,0.7);
            color: white;
            font-size: 10px;
            padding: 4px;
            text-align: center;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: var(--bg-dark); }
        ::-webkit-scrollbar-thumb { background: #3f3f46; border-radius: 4px; }
        ::-webkit-scrollbar-thumb:hover { background: #52525b; }
    </style>
</head>
<body>
    <div class="header">
        <h1>LoaderFlow <span>Camera Test Catalog</span></h1>
        <div class="meta-tags">
            <span>Total Clips: <strong>{total_clips}</strong></span>
            <span>Generated: <strong>{gen_date}</strong></span>
        </div>
    </div>
    
    <div class="main-stage">
        <div class="view-controls" id="view-controls" style="display: none;">
            <button class="view-btn active" data-view="lut1">LUT 1</button>
            <button class="view-btn" data-view="log">Log</button>
            <button class="view-btn" data-view="lut2">LUT 2</button>
            <button class="view-btn" data-view="split">Compare (Split)</button>
        </div>
        
        <div class="image-container" id="img-container">
            <img id="img-log" class="image-layer" src="" alt="Log">
            <img id="img-lut1" class="image-layer active" src="" alt="LUT 1">
            <img id="img-lut2" class="image-layer" src="" alt="LUT 2">
            
            <div class="split-container" id="split-container">
                <!-- Background Image (LUT 2 or Log) -->
                <img class="split-image" id="split-bg" src="">
                <!-- Foreground Image (LUT 1) -->
                <div class="split-overlay" id="split-overlay">
                    <img id="split-fg" src="">
                </div>
                <div class="slider-handle" id="slider-handle"></div>
            </div>
            
            <div id="no-image-text" class="no-image">No Image Available</div>
        </div>
        
        <div class="active-meta">
            <span id="meta-name">Clip: <strong>-</strong></span>
            <span id="meta-scenetake">Scene/Take: <strong>-</strong></span>
            <span id="meta-res">Res: <strong>-</strong></span>
        </div>
    </div>
    
    <div class="thumbnail-strip" id="thumb-strip">
    </div>

    <script>
        const clips = {clips_json};
        
        const viewControls = document.getElementById('view-controls');
        const viewBtns = document.querySelectorAll('.view-btn');
        
        const imgLog = document.getElementById('img-log');
        const imgLut1 = document.getElementById('img-lut1');
        const imgLut2 = document.getElementById('img-lut2');
        const splitContainer = document.getElementById('split-container');
        const splitBg = document.getElementById('split-bg');
        const splitFg = document.getElementById('split-fg');
        const splitOverlay = document.getElementById('split-overlay');
        const sliderHandle = document.getElementById('slider-handle');
        const imgContainer = document.getElementById('img-container');
        
        const noImageText = document.getElementById('no-image-text');
        const metaName = document.getElementById('meta-name');
        const metaSceneTake = document.getElementById('meta-scenetake');
        const metaRes = document.getElementById('meta-res');
        const thumbStrip = document.getElementById('thumb-strip');
        
        let currentClip = null;
        let currentView = 'lut1';
        let isDragging = false;
        
        function updateView() {
            if(!currentClip) return;
            
            imgLog.classList.remove('active');
            imgLut1.classList.remove('active');
            imgLut2.classList.remove('active');
            splitContainer.classList.remove('active');
            
            if(!currentClip.stills || Object.keys(currentClip.stills).length === 0) {
                noImageText.style.display = 'block';
                viewControls.style.display = 'none';
                return;
            }
            
            noImageText.style.display = 'none';
            viewControls.style.display = 'flex';
            
            // Check availability for buttons
            document.querySelector('[data-view="log"]').style.display = currentClip.stills.log ? 'block' : 'none';
            document.querySelector('[data-view="lut1"]').style.display = currentClip.stills.lut1 ? 'block' : 'none';
            document.querySelector('[data-view="lut2"]').style.display = currentClip.stills.lut2 ? 'block' : 'none';
            
            // Determine fallback if current view is not available for this clip
            if(!currentClip.stills[currentView] && currentView !== 'split') {
                if(currentClip.stills.lut1) currentView = 'lut1';
                else if(currentClip.stills.log) currentView = 'log';
                else if(currentClip.stills.lut2) currentView = 'lut2';
                
                viewBtns.forEach(btn => {
                    if(btn.dataset.view === currentView) btn.classList.add('active');
                    else btn.classList.remove('active');
                });
            }
            
            if(currentView === 'log') {
                imgLog.src = currentClip.stills.log;
                imgLog.classList.add('active');
            } else if(currentView === 'lut1') {
                imgLut1.src = currentClip.stills.lut1;
                imgLut1.classList.add('active');
            } else if(currentView === 'lut2') {
                imgLut2.src = currentClip.stills.lut2;
                imgLut2.classList.add('active');
            } else if(currentView === 'split') {
                splitContainer.classList.add('active');
                // Compare LUT1 with LUT2 if available, else LUT1 with Log
                if(currentClip.stills.lut1 && currentClip.stills.lut2) {
                    splitFg.src = currentClip.stills.lut1;
                    splitBg.src = currentClip.stills.lut2;
                } else if(currentClip.stills.lut1 && currentClip.stills.log) {
                    splitFg.src = currentClip.stills.lut1;
                    splitBg.src = currentClip.stills.log;
                } else {
                    // Fallback
                    splitFg.src = currentClip.stills.lut1 || currentClip.stills.log;
                    splitBg.src = currentClip.stills.lut1 || currentClip.stills.log;
                }
                
                // Hack for object-positioning in overlay
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
        }
        
        // Window resize handler to keep split screen aligned
        window.addEventListener('resize', () => {
            if(currentView === 'split') {
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
        });
        
        viewBtns.forEach(btn => {
            btn.onclick = () => {
                viewBtns.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                currentView = btn.dataset.view;
                updateView();
            };
        });
        
        function setActiveClip(index) {
            currentClip = clips[index];
            
            document.querySelectorAll('.thumbnail').forEach((el, i) => {
                if(i === index) el.classList.add('active');
                else el.classList.remove('active');
            });
            
            metaName.innerHTML = `Clip: <strong>${currentClip.name}</strong>`;
            metaSceneTake.innerHTML = `Scene/Take: <strong>${currentClip.scene || '-'} / ${currentClip.take || '-'}</strong>`;
            metaRes.innerHTML = `Res: <strong>${currentClip.resolution} (${currentClip.fps} fps)</strong>`;
            
            updateView();
        }
        
        clips.forEach((clip, index) => {
            const thumb = document.createElement('div');
            thumb.className = 'thumbnail';
            thumb.onclick = () => setActiveClip(index);
            
            let thumbPath = '';
            if(clip.stills && clip.stills.lut1) thumbPath = clip.stills.lut1;
            else if(clip.stills && clip.stills.log) thumbPath = clip.stills.log;
            
            if(thumbPath) {
                const img = document.createElement('img');
                img.src = thumbPath;
                thumb.appendChild(img);
            } else {
                thumb.innerHTML = '<span style="color:#7c7c8a; font-size:10px;">No Image</span>';
            }
            
            const label = document.createElement('div');
            label.className = 'clip-label';
            label.innerText = clip.name;
            thumb.appendChild(label);
            
            thumbStrip.appendChild(thumb);
        });
        
        // Split Slider Logic
        function onDrag(e) {
            if(!isDragging) return;
            const rect = imgContainer.getBoundingClientRect();
            let x = (e.clientX || e.touches[0].clientX) - rect.left;
            x = Math.max(0, Math.min(x, rect.width));
            const percentage = (x / rect.width) * 100;
            
            sliderHandle.style.left = `${percentage}%`;
            splitOverlay.style.width = `${percentage}%`;
        }
        
        sliderHandle.addEventListener('mousedown', () => isDragging = true);
        sliderHandle.addEventListener('touchstart', () => isDragging = true, {passive: true});
        window.addEventListener('mouseup', () => isDragging = false);
        window.addEventListener('touchend', () => isDragging = false);
        window.addEventListener('mousemove', onDrag);
        window.addEventListener('touchmove', onDrag, {passive: true});
        
        if(clips.length > 0) setActiveClip(0);
    </script>
</body>
</html>
'''
    import datetime
    import os
    import json
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    js_clips = []
    for c in clips_data:
        stills = {}
        # Parse new still_paths dict
        if "still_paths" in c and isinstance(c["still_paths"], dict):
            for k, p in c["still_paths"].items():
                if os.path.exists(p):
                    stills[k] = f"stills/{os.path.basename(p)}"
        # Fallback to old still_path format
        elif "still_path" in c and c["still_path"] and os.path.exists(c["still_path"]):
            stills["lut1"] = f"stills/{os.path.basename(c['still_path'])}"
            
        js_clips.append({
            "name": c.get("name", "Unknown"),
            "scene": c.get("scene", ""),
            "take": c.get("take", ""),
            "resolution": c.get("resolution", "Unknown"),
            "fps": c.get("fps_str", "24"),
            "stills": stills
        })
        
    html = html.replace("{total_clips}", str(len(clips_data)))
    html = html.replace("{gen_date}", now_str)
    html = html.replace("{clips_json}", json.dumps(js_clips))
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Exported HTML Gallery Report to: {output_path}")
"""

new_content = content[:start_idx] + new_func

with open(exporters_path, "w", encoding="utf-8") as f:
    f.write(new_content)

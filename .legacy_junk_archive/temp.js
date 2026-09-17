
        const clips = [];
        
        const viewControls = document.getElementById('view-controls');
        const viewBtns = document.querySelectorAll('.view-btn:not(#btn-fullscreen):not(#btn-external)');
        const btnFullscreen = document.getElementById('btn-fullscreen');
        const btnExternal = document.getElementById('btn-external');
        let externalWindow = null;
        
        btnExternal.onclick = async () => {
            if(externalWindow && !externalWindow.closed) {
                externalWindow.focus();
                return;
            }
            
            // Open synchronously to bypass popup blockers
            const features = `width=1920,height=1080,menubar=no,toolbar=no,location=no,status=no`;
            externalWindow = window.open('', 'LoaderFlowExternalView', features);
            
            if(!externalWindow) {
                alert("Please allow popups to use External View.");
                return;
            }
            
            // Now that the window is opened, we can safely await
            if ('getScreenDetails' in window) {
                try {
                    const screenDetails = await window.getScreenDetails();
                    const currentScreen = screenDetails.currentScreen;
                    const externalScreen = screenDetails.screens.find(s => s !== currentScreen) || screenDetails.screens[0];
                    
                    if (externalScreen) {
                        externalWindow.moveTo(externalScreen.availLeft, externalScreen.availTop);
                        externalWindow.resizeTo(externalScreen.width, externalScreen.height);
                    }
                } catch (e) {
                    console.log("Window Management API permission denied:", e);
                }
            }
            
            const extDoc = externalWindow.document;
            extDoc.write(`
                <!DOCTYPE html>
                <html>
                <head>
                    <title>External View</title>
                    <style>
                        body { margin: 0; background: #000; overflow: hidden; display: flex; align-items: center; justify-content: center; height: 100vh; }
                        .image-layer { width: 100%; height: 100%; object-fit: contain; position: absolute; top:0; left:0; display: none; }
                        .image-layer.active { display: block; }
                        .split-container { width: 100%; height: 100%; position: absolute; top:0; left:0; display: none; }
                        .split-container.active { display: block; }
                        .split-image { width: 100%; height: 100%; object-fit: contain; position: absolute; top:0; left:0; }
                        .split-overlay { position: absolute; top:0; left:0; width: 50%; height: 100%; overflow: hidden; }
                        .split-overlay img { width: 100vw; height: 100vh; object-fit: contain; position: absolute; top:0; left:0; }
                        .slider-handle { position: absolute; top: 0; bottom: 0; width: 4px; background: #fba84a; left: 50%; transform: translateX(-50%); z-index: 10; }
                        .no-image { color: #a8a8b3; font-size: 24px; font-family: sans-serif; display: none; z-index: 20;}
                    </style>
                </head>
                <body>
                    <img id="ext-log" class="image-layer" src="">
                    <img id="ext-lut1" class="image-layer active" src="">
                    <img id="ext-lut2" class="image-layer" src="">
                    <div class="split-container" id="ext-split-container">
                        <img class="split-image" id="ext-split-bg" src="">
                        <div class="split-overlay" id="ext-split-overlay">
                            <img id="ext-split-fg" src="">
                        </div>
                        <div class="slider-handle" id="ext-slider-handle"></div>
                    </div>
                    <div id="ext-no-image" class="no-image">No Image Available</div>
                    <script>
                        window.addEventListener('resize', () => {
                            if(document.getElementById('ext-split-container').classList.contains('active')) {
                                const w = window.innerWidth + 'px';
                                const h = window.innerHeight + 'px';
                                document.getElementById('ext-split-fg').style.width = w;
                                document.getElementById('ext-split-fg').style.height = h;
                                document.getElementById('ext-split-bg').style.width = w;
                                document.getElementById('ext-split-bg').style.height = h;
                            }
                        });
                        // Remove double click native fullscreen to avoid mac black screen issue
                    <\/script>
                </body>
                </html>
            `);
            extDoc.close();
            
            setTimeout(syncExternal, 100);
        };
        
        function getAbsUrl(relPath) {
            if(!relPath) return '';
            const a = document.createElement('a');
            a.href = relPath;
            return a.href;
        }
        
        function syncExternal() {
            if(!externalWindow || externalWindow.closed) return;
            const doc = externalWindow.document;
            if(!doc.getElementById('ext-log')) return;
            
            if(!currentClip || !currentClip.stills || Object.keys(currentClip.stills).length === 0) {
                doc.getElementById('ext-no-image').style.display = 'block';
                doc.getElementById('ext-log').className = 'image-layer';
                doc.getElementById('ext-lut1').className = 'image-layer';
                doc.getElementById('ext-lut2').className = 'image-layer';
                doc.getElementById('ext-split-container').className = 'split-container';
            if(!doc.getElementById('ext-log')) return; // Not loaded yet
            
            doc.getElementById('ext-log').src = getAbsUrl(currentClip.stills.log);
            if(currentClip.stills.lut1) doc.getElementById('ext-lut1').src = getAbsUrl(currentClip.stills.lut1);
            if(currentClip.stills.lut2) doc.getElementById('ext-lut2').src = getAbsUrl(currentClip.stills.lut2);
            
            if (currentView === 'split') {
                let fgSrc, bgSrc;
                if (currentSplitMode === 'lut1-lut2') {
                    fgSrc = currentClip.stills.lut1;
                    bgSrc = currentClip.stills.lut2;
                } else if (currentSplitMode === 'lut1-log') {
                    fgSrc = currentClip.stills.lut1;
                    bgSrc = currentClip.stills.log;
                } else if (currentSplitMode === 'log-lut2') {
                    fgSrc = currentClip.stills.log;
                    bgSrc = currentClip.stills.lut2;
                }
                doc.getElementById('ext-split-fg').src = getAbsUrl(fgSrc || currentClip.stills.lut1 || currentClip.stills.log);
                doc.getElementById('ext-split-bg').src = getAbsUrl(bgSrc || currentClip.stills.lut2 || currentClip.stills.log);
            }
            
            doc.getElementById('ext-log').className = imgLog.className;
            doc.getElementById('ext-lut1').className = imgLut1.className;
            doc.getElementById('ext-lut2').className = imgLut2.className;
            doc.getElementById('ext-split-container').className = splitContainer.className;
            
            if(currentView === 'split') {
                doc.getElementById('ext-split-overlay').style.width = splitOverlay.style.width;
                doc.getElementById('ext-slider-handle').style.left = sliderHandle.style.left;
                
                const w = externalWindow.innerWidth + 'px';
                const h = externalWindow.innerHeight + 'px';
                doc.getElementById('ext-split-fg').style.width = w;
                doc.getElementById('ext-split-fg').style.height = h;
                doc.getElementById('ext-split-bg').style.width = w;
                doc.getElementById('ext-split-bg').style.height = h;
            }
        }
        
        btnFullscreen.onclick = () => {
            document.body.classList.toggle('css-fullscreen');
            if (currentView === 'split') {
                setTimeout(() => {
                    splitFg.style.width = imgContainer.clientWidth + 'px';
                    syncExternal();
                }, 50);
            }
        };
        
        const imgLog = document.getElementById('img-log');
        const imgLut1 = document.getElementById('img-lut1');
        const imgLut2 = document.getElementById('img-lut2');
        const videoProxy = document.getElementById('video-proxy');
        const splitContainer = document.getElementById('split-container');
        const splitBg = document.getElementById('split-bg');
        const splitFg = document.getElementById('split-fg');
        const splitOverlay = document.getElementById('split-overlay');
        const sliderHandle = document.getElementById('slider-handle');
        const imgContainer = document.getElementById('img-container');
        
        const noImageText = document.getElementById('no-image-text');
        const metaName = document.getElementById('meta-name');
        const metaSceneTake = document.getElementById('meta-scene-take');
        const metaRes = document.getElementById('meta-res');
        const thumbStrip = document.getElementById('thumb-strip');
        
        let currentClip = null;
        let currentView = 'lut1';
        let currentSplitMode = 'lut1-lut2';
        let isDragging = false;
        
        // Add click handlers for split options
        const splitOpts = document.querySelectorAll('.split-opt');
        splitOpts.forEach(btn => {
            btn.onclick = (e) => {
                e.stopPropagation();
                splitOpts.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                currentSplitMode = btn.dataset.split;
                if(currentView === 'split') updateView();
            };
        });
        
        function updateView() {
            if(!currentClip) return;
            
            imgLog.classList.remove('active');
            imgLut1.classList.remove('active');
            imgLut2.classList.remove('active');
            videoProxy.classList.remove('active');
            splitContainer.classList.remove('active');
            
            // Show/hide split options container based on view mode
            document.getElementById('split-options').style.display = (currentView === 'split') ? 'flex' : 'none';
            
            // Auto pause video if switching views
            if (currentView !== 'play' && !videoProxy.paused) {
                videoProxy.pause();
            }
            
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
            document.querySelector('[data-view="play"]').style.display = currentClip.proxy_rel ? 'block' : 'none';
            
            // Determine fallback if current view is not available for this clip
            if(!currentClip.stills[currentView] && currentView !== 'split' && currentView !== 'play') {
                if(currentClip.stills.lut1) currentView = 'lut1';
                else if(currentClip.stills.log) currentView = 'log';
                else if(currentClip.stills.lut2) currentView = 'lut2';
                
                viewBtns.forEach(btn => {
                    if(btn.dataset.view === currentView) btn.classList.add('active');
                    else btn.classList.remove('active');
                });
            }
            
            // Check play availability separately
            if (currentView === 'play' && !currentClip.proxy_rel) {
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
            } else if(currentView === 'play' && currentClip.proxy_rel) {
                if (videoProxy.src !== getAbsUrl(currentClip.proxy_rel)) {
                    videoProxy.src = currentClip.proxy_rel;
                }
                videoProxy.classList.add('active');
                videoProxy.play().catch(e => console.log('Autoplay prevented', e));
            } else if(currentView === 'split') {
                splitContainer.classList.add('active');
                
                let fgSrc, bgSrc;
                if (currentSplitMode === 'lut1-lut2') {
                    fgSrc = currentClip.stills.lut1;
                    bgSrc = currentClip.stills.lut2;
                } else if (currentSplitMode === 'lut1-log') {
                    fgSrc = currentClip.stills.lut1;
                    bgSrc = currentClip.stills.log;
                } else if (currentSplitMode === 'log-lut2') {
                    fgSrc = currentClip.stills.log;
                    bgSrc = currentClip.stills.lut2;
                }
                
                splitFg.src = fgSrc || currentClip.stills.lut1 || currentClip.stills.log;
                splitBg.src = bgSrc || currentClip.stills.lut2 || currentClip.stills.log;
                
                // Hack for object-positioning in overlay
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
            
            syncExternal();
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
            
            const metaCard = document.getElementById('meta-card');
            if(currentClip.card) {
                metaCard.style.display = 'inline';
                metaCard.innerHTML = `Card: <strong style="color: var(--accent-gold);">${currentClip.card}</strong>`;
            } else {
                metaCard.style.display = 'none';
            }
            
            metaName.innerHTML = `Clip: <strong>${currentClip.name}</strong>`;
            metaSceneTake.innerHTML = `Scene/Take: <strong>${currentClip.scene || '-'} / ${currentClip.take || '-'}</strong>`;
            metaRes.innerHTML = `Source Res: <strong>${currentClip.resolution} (${currentClip.fps} fps)</strong>`;
            
            const metaProxyRes = document.getElementById('meta-proxy-res');
            if (metaProxyRes) {
                if (currentClip.proxy_resolution) {
                    metaProxyRes.style.display = 'inline';
                    metaProxyRes.innerHTML = `Proxy Res: <strong>${currentClip.proxy_resolution}</strong>`;
                } else {
                    metaProxyRes.style.display = 'none';
                }
            }
            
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
            
            syncExternal();
        }
        
        sliderHandle.addEventListener('mousedown', () => isDragging = true);
        sliderHandle.addEventListener('touchstart', () => isDragging = true, {passive: true});
        window.addEventListener('mouseup', () => isDragging = false);
        window.addEventListener('touchend', () => isDragging = false);
        window.addEventListener('mousemove', onDrag);
        window.addEventListener('touchmove', onDrag, {passive: true});
        
        if(clips.length > 0) setActiveClip(0);
    
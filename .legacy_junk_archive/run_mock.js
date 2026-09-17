const jsdom = require('jsdom');
const { JSDOM } = jsdom;
const html = `
<!DOCTYPE html>
<html>
<body>
    <div class="view-controls" id="view-controls">
        <button class="view-btn active" data-view="lut1">LUT 1</button>
        <button class="view-btn" data-view="log">Log</button>
        <button class="view-btn" data-view="lut2">LUT 2</button>
        <button class="view-btn" data-view="split">Compare (Split)</button>
        <button class="view-btn" data-view="play">▶ Play Proxy</button>
    </div>
    
    <div id="img-container" style="width: 1000px;">
        <video id="video-proxy"></video>
        <img id="img-log">
        <img id="img-lut1">
        <img id="img-lut2">
        <div id="split-container">
            <img id="split-bg">
            <div id="split-overlay">
                <img id="split-fg">
            </div>
            <div id="slider-handle"></div>
        </div>
        <div id="no-image-text"></div>
    </div>
</body>
</html>
`;
const dom = new JSDOM(html);
const document = dom.window.document;
const window = dom.window;

const viewBtns = document.querySelectorAll('.view-btn');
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
const viewControls = document.getElementById('view-controls');

let externalWindow = null;
function getAbsUrl(p) { return p; }
function syncExternal() {}

let currentClip = {
    stills: { lut1: 'lut1.jpg', log: 'log.jpg', lut2: 'lut2.jpg' }
};

let activeViews = ['log'];
let splitModeActive = false;
let isDragging = false;

viewBtns.forEach(btn => {
    btn.onclick = () => {
        const view = btn.dataset.view;
        console.log('Clicked', view);
        
        if (view === 'split') {
            splitModeActive = !splitModeActive;
            if (splitModeActive) {
                activeViews = ['lut1', 'log'];
                if (currentClip && currentClip.stills) {
                    if (!currentClip.stills.lut1) activeViews[0] = 'log';
                    if (!currentClip.stills.log) activeViews[1] = 'lut2';
                }
            } else {
                activeViews = ['log'];
                if (currentClip && currentClip.stills && !currentClip.stills.log) activeViews = ['lut1'];
            }
        } else if (view === 'play') {
            activeViews = ['play'];
            splitModeActive = false;
        } else {
            if (splitModeActive) {
                if (!activeViews.includes(view)) {
                    activeViews.push(view);
                    if (activeViews.length > 2) activeViews.shift();
                }
            } else {
                activeViews = [view];
            }
        }
        updateView();
    };
});

function updateView() {
    if(!currentClip) return;
    
    imgLog.classList.remove('active');
    imgLut1.classList.remove('active');
    imgLut2.classList.remove('active');
    videoProxy.classList.remove('active');
    splitContainer.classList.remove('active');
    
    if (!activeViews.includes('play') && !videoProxy.paused) {
        videoProxy.pause();
    }
    
    if(!currentClip.stills || Object.keys(currentClip.stills).length === 0) {
        noImageText.style.display = 'block';
        viewControls.style.display = 'none';
        return;
    }
    
    noImageText.style.display = 'none';
    viewControls.style.display = 'flex';
    
    document.querySelector('[data-view="log"]').style.display = currentClip.stills.log ? 'block' : 'none';
    document.querySelector('[data-view="lut1"]').style.display = currentClip.stills.lut1 ? 'block' : 'none';
    document.querySelector('[data-view="lut2"]').style.display = currentClip.stills.lut2 ? 'block' : 'none';
    document.querySelector('[data-view="play"]').style.display = currentClip.proxy_rel ? 'block' : 'none';
    
    const numStills = ['log', 'lut1', 'lut2'].filter(v => currentClip.stills[v]).length;
    const splitBtn = document.querySelector('[data-view="split"]');
    if (splitBtn) splitBtn.style.display = (numStills >= 2) ? 'block' : 'none';
    
    activeViews = activeViews.filter(v => (v === 'play' && currentClip.proxy_rel) || currentClip.stills[v]);
    
    if (splitModeActive && activeViews.length < 2) {
        ['lut1', 'log', 'lut2'].forEach(v => {
            if (activeViews.length < 2 && currentClip.stills[v] && !activeViews.includes(v)) {
                activeViews.push(v);
            }
        });
        if (activeViews.length < 2) splitModeActive = false;
    }
    
    if (!splitModeActive && activeViews.length === 0) {
        if(currentClip.stills.log) activeViews = ['log'];
        else if(currentClip.stills.lut1) activeViews = ['lut1'];
        else if(currentClip.stills.lut2) activeViews = ['lut2'];
    }
    
    viewBtns.forEach(btn => {
        const view = btn.dataset.view;
        if (view === 'split') {
            if (splitModeActive) btn.classList.add('active');
            else btn.classList.remove('active');
        } else if(activeViews.includes(view)) {
            btn.classList.add('active');
        } else {
            btn.classList.remove('active');
        }
    });
    
    if(activeViews.length === 1) {
        const view = activeViews[0];
        if(view === 'log') {
            imgLog.src = currentClip.stills.log;
            imgLog.classList.add('active');
        } else if(view === 'lut1') {
            imgLut1.src = currentClip.stills.lut1;
            imgLut1.classList.add('active');
        } else if(view === 'lut2') {
            imgLut2.src = currentClip.stills.lut2;
            imgLut2.classList.add('active');
        }
    } else if(activeViews.length === 2) {
        splitContainer.classList.add('active');
        const leftView = activeViews[0];
        const rightView = activeViews[1];
        splitFg.src = currentClip.stills[leftView];
        splitBg.src = currentClip.stills[rightView];
        splitFg.style.width = '1000px';
    }
    
    console.log('UpdateView SUCCESS! Active:', activeViews, 'Split:', splitModeActive);
    console.log('Classes:', Array.from(viewBtns).map(b => b.dataset.view + (b.classList.contains('active') ? ':active' : ':off')));
}

updateView();
try {
    document.querySelector('[data-view="split"]').click();
} catch(e) {
    console.error(e);
}

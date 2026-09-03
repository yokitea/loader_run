const { app, BrowserWindow, ipcMain, dialog, screen, shell } = require('electron');
const path = require('path');
const http = require('http');
const { spawn } = require('child_process');

// ─── Hardware-Accelerated GPU & Video Decoding Flags ───
app.commandLine.appendSwitch('enable-gpu-rasterization');
app.commandLine.appendSwitch('enable-zero-copy');
app.commandLine.appendSwitch('ignore-gpu-blocklist');
app.commandLine.appendSwitch('enable-accelerated-video-decode');
app.commandLine.appendSwitch('enable-accelerated-2d-canvas');
app.commandLine.appendSwitch('enable-features', 'VaapiVideoDecoder,PlatformHEVCDecoderSupport');

let pythonProcess = null;
let splashWindow = null;
let mainWindow = null;
let scopesWindow = null;
let galleryWindow = null;
let monitorWindow = null;

const SPLASH_MIN_SECONDS = 3.2;
const PORT = 8000;
const HOST = '127.0.0.1';

// ─── Check Backend Readiness ───
function checkBackendReady() {
  return new Promise((resolve) => {
    const req = http.get(`http://${HOST}:${PORT}/api/system/edition`, (res) => {
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.setTimeout(500, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitForBackend(timeoutMs = 30000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const isReady = await checkBackendReady();
    if (isReady) return true;
    await new Promise((r) => setTimeout(r, 200));
  }
  return false;
}

// ─── Spawn Python Backend Subprocess ───
function startPythonBackend() {
  const rootDir = path.resolve(__dirname, '..');
  const isDev = !app.isPackaged;

  console.log('[Electron] Checking if Python backend is already running on port 8000...');
  
  checkBackendReady().then((alreadyRunning) => {
    if (alreadyRunning) {
      console.log('[Electron] Python backend already active on port 8000 ✓');
      return;
    }

    const edition = process.argv.includes('--pro') ? 'PRO' : (process.env.LOADERFLOW_EDITION || 'STUDIO');
    console.log(`[Electron] Launching Python FastAPI backend on port 8000 (Edition: ${edition})...`);
    const pythonExe = process.platform === 'win32' ? 'python' : 'python3';
    
    pythonProcess = spawn(pythonExe, ['-m', 'uvicorn', 'api.main:app', '--host', HOST, '--port', String(PORT), '--no-access-log'], {
      cwd: rootDir,
      stdio: ['ignore', 'pipe', 'pipe'],
      env: { ...process.env, PYTHONUNBUFFERED: '1', LOADERFLOW_EDITION: edition }
    });

    pythonProcess.stdout.on('data', (data) => {
      const msg = data.toString().trim();
      if (msg) console.log(`[Python] ${msg}`);
    });

    pythonProcess.stderr.on('data', (data) => {
      const msg = data.toString().trim();
      if (msg) console.error(`[Python Err] ${msg}`);
    });

    pythonProcess.on('exit', (code) => {
      console.log(`[Python] Process exited with code ${code}`);
      pythonProcess = null;
    });
  });
}

// ─── Create Native Cinema Splash Window ───
function createSplashWindow() {
  const rootDir = path.resolve(__dirname, '..');
  const splashImgPath = path.join(rootDir, 'Splash_Screen.png');

  splashWindow = new BrowserWindow({
    width: 960,
    height: 540,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
    resizable: false,
    center: true,
    show: false,
    backgroundColor: '#00000000',
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true
    }
  });

  const splashHtml = `
    <!DOCTYPE html>
    <html>
      <head>
        <style>
          * { margin: 0; padding: 0; box-sizing: border-box; }
          body {
            background: transparent;
            overflow: hidden;
            display: flex;
            align-items: center;
            justify-content: center;
            height: 100vh;
            width: 100vw;
          }
          img {
            width: 100%;
            height: 100%;
            object-fit: contain;
            border-radius: 8px;
            box-shadow: 0 20px 50px rgba(0,0,0,0.9);
            animation: fadeIn 0.6s cubic-bezier(0.16, 1, 0.3, 1) forwards;
          }
          @keyframes fadeIn {
            from { opacity: 0; transform: scale(0.97); }
            to { opacity: 1; transform: scale(1.0); }
          }
        </style>
      </head>
      <body>
        <img src="file://${splashImgPath}" />
      </body>
    </html>
  `;

  splashWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(splashHtml)}`);
  splashWindow.once('ready-to-show', () => {
    splashWindow.show();
  });
}

// ─── Create Main Studio Window ───
function createMainWindow() {
  const primaryDisplay = screen.getPrimaryDisplay();
  const { width: screenW, height: screenH } = primaryDisplay.workAreaSize;

  const winW = Math.min(1600, Math.max(1280, Math.round(screenW * 0.9)));
  const winH = Math.min(1000, Math.max(800, Math.round(screenH * 0.9)));

  mainWindow = new BrowserWindow({
    width: winW,
    height: winH,
    minWidth: 1100,
    minHeight: 700,
    center: true,
    backgroundColor: '#0a0d14',
    title: 'LoaderFlow Studio',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      contextIsolation: true,
      webSecurity: false,
      backgroundThrottling: false,
    }
  });

  mainWindow.loadURL(`http://${HOST}:${PORT}/`);

  mainWindow.once('ready-to-show', () => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.destroy();
      splashWindow = null;
    }
    mainWindow.show();
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
    if (scopesWindow && !scopesWindow.isDestroyed()) scopesWindow.close();
    if (galleryWindow && !galleryWindow.isDestroyed()) galleryWindow.close();
    if (monitorWindow && !monitorWindow.isDestroyed()) monitorWindow.close();
  });
}

// ─── Multi-Monitor Scopes Window (2nd Screen Broadcast) ───
function openScopesExternal() {
  if (scopesWindow && !scopesWindow.isDestroyed()) {
    scopesWindow.show();
    scopesWindow.focus();
    return;
  }

  const displays = screen.getAllDisplays();
  const targetDisplay = displays.length > 1 ? displays[1] : displays[0];
  const { x, y, width, height } = targetDisplay.bounds;

  scopesWindow = new BrowserWindow({
    x: x + Math.round((width - 1100) / 2),
    y: y + Math.round((height - 750) / 2),
    width: 1100,
    height: 750,
    minWidth: 800,
    minHeight: 500,
    backgroundColor: '#07090e',
    title: 'LoaderFlow Studio — Broadcast Scopes Suite',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      contextIsolation: true,
      backgroundThrottling: false,
    }
  });

  scopesWindow.loadURL(`http://${HOST}:${PORT}/scopes.html`);

  scopesWindow.on('closed', () => {
    scopesWindow = null;
  });
}

function closeScopesExternal() {
  if (scopesWindow && !scopesWindow.isDestroyed()) {
    scopesWindow.close();
    scopesWindow = null;
  }
}

// ─── External Gallery Window ───
function openGalleryExternal(url) {
  if (galleryWindow && !galleryWindow.isDestroyed()) {
    galleryWindow.loadURL(url);
    galleryWindow.show();
    galleryWindow.focus();
    return;
  }

  const displays = screen.getAllDisplays();
  const targetDisplay = displays.length > 1 ? displays[1] : displays[0];
  const { x, y, width, height } = targetDisplay.bounds;

  galleryWindow = new BrowserWindow({
    x: x + Math.round((width - 1280) / 2),
    y: y + Math.round((height - 720) / 2),
    width: 1280,
    height: 720,
    backgroundColor: '#111111',
    title: 'LoaderFlow - External Gallery',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      contextIsolation: true,
    }
  });

  galleryWindow.loadURL(url);

  galleryWindow.on('closed', () => {
    galleryWindow = null;
  });
}

function closeGalleryExternal() {
  if (galleryWindow && !galleryWindow.isDestroyed()) {
    galleryWindow.close();
    galleryWindow = null;
  }
}

// ─── External Video Monitor Window ───
function openExternalMonitor(videoPath) {
  const encUrl = encodeURIComponent(`http://${HOST}:${PORT}/api/file?path=${encodeURIComponent(videoPath)}`);
  const url = `http://${HOST}:${PORT}/?player=true&videoUrl=${encUrl}&v=${Date.now()}`;

  if (monitorWindow && !monitorWindow.isDestroyed()) {
    monitorWindow.loadURL(url);
    monitorWindow.show();
    return;
  }

  const displays = screen.getAllDisplays();
  const targetDisplay = displays.length > 1 ? displays[1] : displays[0];
  const { x, y, width, height } = targetDisplay.bounds;

  monitorWindow = new BrowserWindow({
    x,
    y,
    width,
    height,
    fullscreen: true,
    frame: false,
    backgroundColor: '#000000',
    title: 'LoaderFlow - External Monitor',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      contextIsolation: true,
      backgroundThrottling: false,
    }
  });

  monitorWindow.loadURL(url);

  monitorWindow.on('closed', () => {
    monitorWindow = null;
  });
}

// ─── IPC Handlers for window.pywebview.api ───
ipcMain.handle('set-title', (event, title) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  if (win) win.setTitle(title);
  return true;
});

ipcMain.handle('confirm-dialog', (event, title, message) => {
  const win = BrowserWindow.fromWebContents(event.sender) || mainWindow;
  const choice = dialog.showMessageBoxSync(win, {
    type: 'question',
    buttons: ['Cancel', 'OK'],
    defaultId: 1,
    cancelId: 0,
    title: title || 'Confirmation',
    message: message || 'Are you sure?'
  });
  return choice === 1;
});

ipcMain.handle('quit-app', () => {
  app.quit();
});

ipcMain.handle('open-scopes-external', () => {
  openScopesExternal();
  return true;
});

ipcMain.handle('close-scopes-external', () => {
  closeScopesExternal();
  return true;
});

ipcMain.handle('open-gallery-external', (event, url) => {
  openGalleryExternal(url);
  return true;
});

ipcMain.handle('close-gallery-external', () => {
  closeGalleryExternal();
  return true;
});

ipcMain.handle('open-external-monitor', (event, videoPath) => {
  openExternalMonitor(videoPath);
  return true;
});

ipcMain.handle('close-live-broadcast-monitor', () => {
  if (monitorWindow && !monitorWindow.isDestroyed()) {
    monitorWindow.close();
    monitorWindow = null;
  }
  return true;
});

ipcMain.handle('toggle-live-broadcast-fullscreen', () => {
  if (monitorWindow && !monitorWindow.isDestroyed()) {
    monitorWindow.setFullScreen(!monitorWindow.isFullScreen());
  }
  return true;
});

// ─── App Lifecycle ───
app.whenReady().then(async () => {
  const splashStartTime = Date.now();
  createSplashWindow();
  startPythonBackend();

  console.log('[Electron] Waiting for backend and splash minimum duration...');
  await waitForBackend(30000);

  const elapsedSec = (Date.now() - splashStartTime) / 1000;
  if (elapsedSec < SPLASH_MIN_SECONDS) {
    const remainMs = Math.round((SPLASH_MIN_SECONDS - elapsedSec) * 1000);
    await new Promise((r) => setTimeout(r, remainMs));
  }

  createMainWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createMainWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('before-quit', () => {
  if (pythonProcess) {
    console.log('[Electron] Terminating Python backend process...');
    try {
      pythonProcess.kill('SIGTERM');
    } catch (e) {}
  }
});

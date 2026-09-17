let _invoke = null;
let _convertFileSrc = null;

export function isTauri() {
  return typeof window !== 'undefined' && window.__TAURI_INTERNALS__ !== undefined;
}

async function getInvoke() {
  if (_invoke) return _invoke;
  if (!isTauri()) return null;
  try {
    const mod = await import('@tauri-apps/api/core');
    _invoke = mod.invoke;
    _convertFileSrc = mod.convertFileSrc;
    return _invoke;
  } catch (err) {
    console.error('[Tauri] Failed to import @tauri-apps/api/core:', err);
    return null;
  }
}

export async function tauriInvoke(cmd, args) {
  if (!isTauri()) return null;
  const invoke = await getInvoke();
  if (invoke) {
    return await invoke(cmd, args);
  }
  return null;
}

/**
 * pywebview adapter — drop-in replacement for window.pywebview.api.*
 * In Tauri mode: calls native Tauri APIs.
 * In Electron / Python Webview / Browser mode: delegates to window.pywebview.api or falls back cleanly.
 */
export const pywebview = {
  set_title: async (title) => {
    if (isTauri()) {
      try {
        const { getCurrentWindow } = await import('@tauri-apps/api/window');
        await getCurrentWindow().setTitle(title);
      } catch (e) {
        console.warn('[Tauri] setTitle failed:', e);
      }
    } else if (window.pywebview?.api?.set_title) {
      window.pywebview.api.set_title(title);
    }
  },

  confirm_dialog: async (title, message) => {
    if (isTauri()) {
      return window.confirm(`${title}\n\n${message}`);
    } else if (window.pywebview?.api?.confirm_dialog) {
      return await window.pywebview.api.confirm_dialog(title, message);
    }
    return window.confirm(`${title}\n\n${message}`);
  },

  quit_app: async () => {
    if (isTauri()) {
      try {
        const { exit } = await import('@tauri-apps/plugin-process');
        await exit(0);
        return;
      } catch {
        // Fallback to window close
      }
      try {
        const { getCurrentWindow } = await import('@tauri-apps/api/window');
        await getCurrentWindow().close();
      } catch (e) {
        console.warn('[Tauri] quit_app failed:', e);
      }
    } else if (window.pywebview?.api?.quit_app) {
      window.pywebview.api.quit_app();
    }
  },

  open_external_monitor: async (clipPath) => {
    if (isTauri()) {
      try {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
        const label = 'external-monitor-' + Date.now();
        new WebviewWindow(label, {
          url: clipPath,
          title: 'External Monitor',
          width: 1920,
          height: 1080,
        });
      } catch (e) {
        console.error('[Tauri] open_external_monitor failed:', e);
      }
    } else if (window.pywebview?.api?.open_external_monitor) {
      window.pywebview.api.open_external_monitor(clipPath);
    }
  },

  open_gallery_external: async (url) => {
    if (isTauri()) {
      try {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
        new WebviewWindow('gallery', {
          url,
          title: 'Gallery',
          width: 1200,
          height: 800,
        });
      } catch (e) {
        console.error('[Tauri] open_gallery_external failed:', e);
      }
    } else if (window.pywebview?.api?.open_gallery_external) {
      window.pywebview.api.open_gallery_external(url);
    }
  },

  close_gallery_external: async () => {
    if (isTauri()) {
      try {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
        const wins = await WebviewWindow.getByLabel('gallery');
        if (wins) await wins.close();
      } catch (e) {
        console.error('[Tauri] close_gallery_external failed:', e);
      }
    } else if (window.pywebview?.api?.close_gallery_external) {
      window.pywebview.api.close_gallery_external();
    }
  },

  open_scopes_external: async (url) => {
    if (isTauri()) {
      try {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
        new WebviewWindow('scopes', {
          url: url || 'http://localhost:8000/scopes.html',
          title: 'Scopes',
          width: 1280,
          height: 720,
        });
      } catch (e) {
        console.error('[Tauri] open_scopes_external failed:', e);
      }
    } else if (window.pywebview?.api?.open_scopes_external) {
      window.pywebview.api.open_scopes_external();
    } else {
      window.open(url || 'http://localhost:8000/scopes.html', 'LoaderFlowScopes', 'width=1100,height=750,left=1920,top=0');
    }
  },

  close_scopes_external: async () => {
    if (isTauri()) {
      try {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
        const wins = await WebviewWindow.getByLabel('scopes');
        if (wins) await wins.close();
      } catch (e) {
        console.error('[Tauri] close_scopes_external failed:', e);
      }
    } else if (window.pywebview?.api?.close_scopes_external) {
      window.pywebview.api.close_scopes_external();
    }
  },

  close_live_broadcast_monitor: async () => {
    if (isTauri()) {
      try {
        const { emit } = await import('@tauri-apps/api/event');
        await emit('close-live-broadcast');
      } catch (e) {
        console.error('[Tauri] close_live_broadcast_monitor failed:', e);
      }
    } else if (window.pywebview?.api?.close_live_broadcast_monitor) {
      window.pywebview.api.close_live_broadcast_monitor();
    } else {
      window.close();
    }
  },

  toggle_live_broadcast_fullscreen: async () => {
    if (isTauri()) {
      try {
        const { emit } = await import('@tauri-apps/api/event');
        await emit('toggle-live-broadcast-fullscreen');
      } catch (e) {
        console.error('[Tauri] toggle_live_broadcast_fullscreen failed:', e);
      }
    } else if (window.pywebview?.api?.toggle_live_broadcast_fullscreen) {
      window.pywebview.api.toggle_live_broadcast_fullscreen();
    } else {
      if (!document.fullscreenElement) {
        document.documentElement.requestFullscreen().catch(() => {});
      } else {
        document.exitFullscreen().catch(() => {});
      }
    }
  },
};

const VIDEO_EXTENSIONS = new Set([
  '.mov', '.mp4', '.m4v', '.webm', '.mxf', '.qt', '.avi', '.mkv', '.ts'
]);

export function isVideoPath(filePath) {
  if (!filePath || typeof filePath !== 'string') return false;
  const clean = filePath.split('?')[0].toLowerCase();
  const lastDot = clean.lastIndexOf('.');
  if (lastDot === -1) return false;
  return VIDEO_EXTENSIONS.has(clean.substring(lastDot));
}

/**
 * Dedicated video URL resolver ensuring HTTP 206 byte-range streaming.
 * macOS WKWebView drops frames and stutters/slomos when playing video over asset://.
 */
export function videoFileUrl(filePath, extraParams) {
  if (!filePath) return '';
  const params = extraParams ? `&${extraParams}` : '';
  return `http://127.0.0.1:8000/api/file?path=${encodeURIComponent(filePath)}${params}`;
}

/**
 * Convert a local file path to a URL that the webview can load.
 * - Video files (.mov, .mp4, .m4v, .mxf, etc.): Always routed through HTTP /api/file
 *   to support HTTP 206 Partial Content (Range requests) and native macOS AVFoundation
 *   hardware-accelerated decoding without slomo/stutter.
 * - Image/still files (.jpg, .png, .webp): Loaded via Tauri asset:// protocol for
 *   instant zero-copy disk access, with HTTP /api/file fallback.
 */
export function fileUrl(filePath, extraParams) {
  if (!filePath) return '';

  const params = extraParams ? `&${extraParams}` : '';
  const httpUrl = `http://127.0.0.1:8000/api/file?path=${encodeURIComponent(filePath)}${params}`;

  // Video files require HTTP 206 Byte-Range streaming for smooth hardware playback in WKWebView
  if (isVideoPath(filePath)) {
    return httpUrl;
  }

  if (isTauri()) {
    const fn = _convertFileSrc || window.__TAURI_INTERNALS__?.convertFileSrc;
    if (typeof fn === 'function') {
      const base = fn(filePath);
      return extraParams ? `${base}?${extraParams}` : base;
    }
  }

  // HTTP fallback
  return httpUrl;
}

export async function loadMetadata(dir) {
  if (!dir) return null;

  if (isTauri()) {
    try {
      const invoke = await getInvoke();
      if (invoke) {
        return await invoke('load_metadata', { destDir: dir });
      }
    } catch (e) {
      console.error('[Tauri] load_metadata failed:', e);
      return null;
    }
  }

  // HTTP fallback
  const res = await fetch(`http://127.0.0.1:8000/api/metadata?dest_dir=${encodeURIComponent(dir)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.json();
}

export async function saveMetadata(dir, project) {
  if (!dir || !project) return false;

  if (isTauri()) {
    try {
      const invoke = await getInvoke();
      if (invoke) {
        await invoke('save_metadata', { destDir: dir, project });
        return true;
      }
    } catch (e) {
      console.error('[Tauri] save_metadata failed:', e);
      return false;
    }
  }

  // HTTP fallback
  const res = await fetch('http://127.0.0.1:8000/api/metadata/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dest_dir: dir, data: project })
  });
  return res.ok;
}

export async function getCdl(dir, clipId) {
  if (isTauri()) {
    try {
      const invoke = await getInvoke();
      if (invoke) {
        return await invoke('get_clip_cdl', { destDir: dir, clipId });
      }
    } catch (e) {
      console.error('[Tauri] get_clip_cdl failed:', e);
    }
  }

  // HTTP fallback
  const project = await loadMetadata(dir);
  if (!project) return { slope: [1, 1, 1], offset: [0, 0, 0], power: [1, 1, 1], saturation: 1 };
  const clips = project.clips || project.timeline || [];
  const clip = clips.find(c => {
    const id = c.id || c.clip_id;
    return id === clipId;
  });
  return clip?.cdl || clip?.cdl_data || { slope: [1, 1, 1], offset: [0, 0, 0], power: [1, 1, 1], saturation: 1 };
}

export async function updateCdl(dir, clipId, cdl) {
  if (isTauri()) {
    try {
      const invoke = await getInvoke();
      if (invoke) {
        await invoke('update_clip_cdl', { destDir: dir, clipId, cdl });
        return true;
      }
    } catch (e) {
      console.error('[Tauri] update_clip_cdl failed:', e);
      return false;
    }
  }

  // HTTP fallback
  const project = await loadMetadata(dir);
  if (!project) return false;
  const clips = project.clips || project.timeline || [];
  const clip = clips.find(c => {
    const id = c.id || c.clip_id;
    return id === clipId;
  });
  if (clip) {
    clip.cdl = cdl;
    if (clip.cdl_data) clip.cdl_data = cdl;
    return await saveMetadata(dir, project);
  }
  return false;
}

export async function startTranscode(params) {
  const tauriResult = await tauriInvoke('start_transcode', { transcodeParams: params });
  if (tauriResult) return tauriResult;

  try {
    const res = await fetch('http://127.0.0.1:8000/api/transcode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params)
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    console.error('Transcode failed to start:', e);
    return null;
  }
}

export async function cancelTranscode(jobId) {
  const tauriResult = await tauriInvoke('cancel_transcode', { jobId });
  if (tauriResult) return tauriResult;

  try {
    const res = await fetch(`http://127.0.0.1:8000/api/transcode/cancel/${jobId}`, {
      method: 'POST'
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    console.error('Cancel transcode failed:', e);
    return null;
  }
}

export async function exportReport(dir, type, projectData = {}) {
  const tauriResult = await tauriInvoke('export_report', { destDir: dir, reportType: type, projectData });
  if (tauriResult) return tauriResult;

  try {
    const res = await fetch('http://127.0.0.1:8000/api/reports/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        dest_dir: dir,
        report_type: type,
        ...projectData
      })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    console.error('Export report failed:', e);
    return null;
  }
}

// ─── vf-color LUT & Color Grading Bridge ───

export async function listLuts(customDir) {
  if (isTauri()) {
    try {
      return await tauriInvoke('list_luts', { customDir: customDir || null });
    } catch (e) {
      console.error('[Tauri] list_luts failed:', e);
    }
  }

  try {
    const url = customDir 
      ? `http://127.0.0.1:8000/api/luts?dir=${encodeURIComponent(customDir)}`
      : 'http://127.0.0.1:8000/api/luts';
    const res = await fetch(url);
    if (res.ok) return await res.json();
  } catch (e) {
    console.warn('[HTTP] listLuts failed:', e);
  }
  return { base_dir: '', categories: [] };
}

export async function openLutFolder(customDir) {
  if (isTauri()) {
    try {
      await tauriInvoke('open_lut_folder', { customDir: customDir || null });
      return true;
    } catch (e) {
      console.error('[Tauri] open_lut_folder failed:', e);
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/luts/open_folder', { method: 'POST' });
    return res.ok;
  } catch {
    return false;
  }
}

export async function applyCdlPreview(rgb, cdl) {
  if (isTauri()) {
    try {
      return await tauriInvoke('apply_cdl_preview', { rgb, cdl });
    } catch (e) {
      console.error('[Tauri] apply_cdl_preview failed:', e);
    }
  }
  return rgb;
}

export async function parseLutInfo(path) {
  if (isTauri()) {
    try {
      return await tauriInvoke('parse_lut_info', { path });
    } catch (e) {
      console.error('[Tauri] parse_lut_info failed:', e);
    }
  }
  return null;
}

// ─── vf-decklink SDI Hardware Bridge ───

export async function decklinkListDevices() {
  if (isTauri()) {
    try {
      return await tauriInvoke('decklink_list_devices', {});
    } catch (e) {
      console.error('[Tauri] decklink_list_devices failed:', e);
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/decklink/devices');
    if (res.ok) return await res.json();
  } catch (e) {
    console.warn('[HTTP] decklinkListDevices failed:', e);
  }
  return [];
}

export async function decklinkStart(deviceIndex = 0, displayMode = '1080p25', videoPath = null, time = 0.0) {
  if (isTauri()) {
    try {
      await tauriInvoke('decklink_start', {
        deviceIndex,
        displayMode,
        videoPath: videoPath || null,
        time: typeof time === 'number' ? time : 0.0,
      });
      return true;
    } catch (e) {
      console.error('[Tauri] decklink_start failed:', e);
      return false;
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/decklink/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_index: deviceIndex, display_mode: displayMode, video_path: videoPath, time }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function decklinkStop() {
  if (isTauri()) {
    try {
      await tauriInvoke('decklink_stop', {});
      return true;
    } catch (e) {
      console.error('[Tauri] decklink_stop failed:', e);
      return false;
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/decklink/stop', { method: 'POST' });
    return res.ok;
  } catch {
    return false;
  }
}

export async function decklinkUpdateGrade(gradePayload) {
  if (isTauri()) {
    try {
      await tauriInvoke('decklink_update_grade', { gradePayload });
      return true;
    } catch (e) {
      console.error('[Tauri] decklink_update_grade failed:', e);
      return false;
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/decklink/grade', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(gradePayload),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function decklinkSendTransport(payload) {
  if (isTauri()) {
    try {
      await tauriInvoke('decklink_send_transport', { payload });
      return true;
    } catch (e) {
      console.error('[Tauri] decklink_send_transport failed:', e);
      return false;
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/decklink/transport', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function decklinkGetStatus() {
  if (isTauri()) {
    try {
      return await tauriInvoke('decklink_get_status', {});
    } catch (e) {
      console.error('[Tauri] decklink_get_status failed:', e);
    }
  }

  try {
    const res = await fetch('http://127.0.0.1:8000/api/decklink/status');
    if (res.ok) return await res.json();
  } catch (e) {
    console.warn('[HTTP] decklinkGetStatus failed:', e);
  }
  return { is_running: false };
}

// ─── vf-io File Checksum & MHL Bridge ───

export async function hashFileChecksum(path) {
  if (isTauri()) {
    try {
      return await tauriInvoke('hash_file_checksum', { path });
    } catch (e) {
      console.error('[Tauri] hash_file_checksum failed:', e);
    }
  }

  try {
    const res = await fetch(`http://127.0.0.1:8000/api/checksum?path=${encodeURIComponent(path)}`);
    if (res.ok) return await res.json();
  } catch (e) {
    console.warn('[HTTP] hashFileChecksum failed:', e);
  }
  return null;
}

export async function generateMhl(entries, creatorName = 'LoaderFlow Studio') {
  if (isTauri()) {
    try {
      return await tauriInvoke('generate_mhl', { entries, creatorName });
    } catch (e) {
      console.error('[Tauri] generate_mhl failed:', e);
    }
  }
  return null;
}

// ─── Native Metal Viewport (CAMetalLayer) Bridge ───

export { syncNativeViewportRect, hideNativeViewport, getActiveTelemetryFrame } from './nativeViewportService.js';


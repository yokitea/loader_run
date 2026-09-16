/**
 * Tauri Metadata Service
 * Dual-mode: Tauri invoke() with HTTP API fallback
 */

let invoke = null;

async function getInvoke() {
  if (invoke) return invoke;
  try {
    const mod = await import('@tauri-apps/api/core');
    invoke = mod.invoke;
    return invoke;
  } catch (e) {
    console.warn('[Tauri] Not available, using HTTP fallback');
    return null;
  }
}

export function isTauri() {
  return window.__TAURI_INTERNALS__ !== undefined;
}

export async function loadMetadata(dir) {
  if (!dir) return null;

  const tauriInvoke = await getInvoke();

  if (tauriInvoke && isTauri()) {
    try {
      const project = await tauriInvoke('load_metadata', { destDir: dir });
      return project;
    } catch (e) {
      console.error('[Tauri] load_metadata failed:', e);
      throw e;
    }
  }

  // HTTP fallback
  const res = await fetch(`http://127.0.0.1:8000/api/metadata?dest_dir=${encodeURIComponent(dir)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.json();
}

export async function saveMetadata(dir, project) {
  if (!dir || !project) return false;

  const tauriInvoke = await getInvoke();

  if (tauriInvoke && isTauri()) {
    try {
      await tauriInvoke('save_metadata', { destDir: dir, project });
      return true;
    } catch (e) {
      console.error('[Tauri] save_metadata failed:', e);
      throw e;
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
  const tauriInvoke = await getInvoke();

  if (tauriInvoke && isTauri()) {
    return await tauriInvoke('get_clip_cdl', { destDir: dir, clipId });
  }

  // HTTP fallback - get full metadata and extract CDL
  const project = await loadMetadata(dir);
  const clip = project.timeline?.find(c => {
    if (typeof c.id === 'string') return c.id === clipId;
    if (typeof c.id === 'number') return String(c.id) === clipId;
    return false;
  });
  return clip?.cdl || { slope: [1,1,1], offset: [0,0,0], power: [1,1,1], saturation: 1 };
}

export async function updateCdl(dir, clipId, cdl) {
  const tauriInvoke = await getInvoke();

  if (tauriInvoke && isTauri()) {
    return await tauriInvoke('update_clip_cdl', { destDir: dir, clipId, cdl });
  }

  // HTTP fallback
  const project = await loadMetadata(dir);
  const clip = project.timeline?.find(c => {
    if (typeof c.id === 'string') return c.id === clipId;
    if (typeof c.id === 'number') return String(c.id) === clipId;
    return false;
  });
  if (clip) {
    clip.cdl = cdl;
    return await saveMetadata(dir, project);
  }
  return false;
}

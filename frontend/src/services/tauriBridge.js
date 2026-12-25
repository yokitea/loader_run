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

export async function tauriListen(event, callback) {
  if (!isTauri()) return () => {};
  try {
    const { listen } = await import('@tauri-apps/api/event');
    return await listen(event, callback);
  } catch (err) {
    console.error(`[Tauri] Failed to listen to ${event}:`, err);
    return () => {};
  }
}

/**
 * Central API transport for the FastAPI sidecar.
 *
 * Tauri (default webview) permits fetch() to the local loopback sidecar, so the
 * native seam keeps the exact same transport as the browser fallback. Centralising
 * the base URL here removes the hardcoded `http://127.0.0.1:8000` from ~90 call
 * sites, and is the single seam the future full-Rust port will override with
 * per-endpoint `tauriInvoke` calls.
 *
 * Usage mirrors `fetch`:
 *   await apiFetch('/api/status/123', { method: 'POST', headers: {...}, body });
 */
export const API_BASE = 'http://127.0.0.1:8000';

/**
 * Central API transport for the FastAPI sidecar.
 *
 * Native Tauri route: a single `invoke_backend` Rust command performs the
 * loopback HTTP call, so the base URL lives in exactly one place. Fully ported
 * endpoints bypass the proxy via dedicated native commands and never retry
 * over HTTP. For proxied calls, a *failed* native attempt is only retried over
 * HTTP for idempotent methods (GET/HEAD) — retrying a mutating request could
 * execute it twice. Bodies the JSON IPC bridge cannot represent (FormData,
 * Blob, streams) and requests with an AbortSignal keep exact fetch semantics
 * via direct HTTP without attempting the proxy.
 *
 * Returns a Response-like object ({ ok, status, json(), text() }) so existing
 * `await res.json()` / `res.ok` call-sites stay unchanged.
 */
const IDEMPOTENT_PROXY_METHODS = new Set(['GET', 'HEAD']);

/** Reason phrases for the proxy Response-like object (P1-7). The Rust
 * `invoke_backend` command returns only a numeric status, so callers reading
 * `res.statusText` used to get undefined; derive a faithful phrase here. */
const HTTP_STATUS_TEXT = {
  400: 'Bad Request',
  401: 'Unauthorized',
  403: 'Forbidden',
  404: 'Not Found',
  405: 'Method Not Allowed',
  409: 'Conflict',
  422: 'Unprocessable Entity',
  429: 'Too Many Requests',
  500: 'Internal Server Error',
  501: 'Not Implemented',
  502: 'Bad Gateway',
  503: 'Service Unavailable',
  504: 'Gateway Timeout',
};

/** Convert Headers/array/object init.headers into a plain IPC-safe record. */
function normalizeProxyHeaders(headers) {
  if (!headers) return null;
  if (typeof Headers !== 'undefined' && headers instanceof Headers) {
    const out = {};
    headers.forEach((value, key) => { out[key] = value; });
    return out;
  }
  if (Array.isArray(headers)) {
    const out = {};
    for (const [key, value] of headers) out[key] = String(value);
    return out;
  }
  if (typeof headers === 'object') return { ...headers };
  return null;
}

/** Only string (JSON/text) bodies can cross the JSON IPC proxy. */
function canProxyBody(body) {
  return body === null || body === undefined || typeof body === 'string';
}

/**
 * Owners of the single DeckLink SDI session. `rust` runs the native Tauri
 * session manager for any media-capable /start; `python` keeps the FastAPI
 * sidecar behind websocket_push-only sessions (the live-view probe with no
 * media payload). Every media /start hands ownership back to Rust.
 */
const decklinkOwner = { value: 'rust' };

/** POST routes served natively while Rust owns the SDI session. Value is
 * [tauri command, body arg name]; a null arg name ignores the body (e.g. stop).
 * Unlisted decklink routes (push_frame, live/*) always stay on the sidecar. */
const DECKLINK_CONTROL_ROUTES = new Map([
  ['/api/decklink/stop', ['decklink_stop', null]],
  ['/api/decklink/play', ['decklink_play', 'payload']],
  ['/api/decklink/pause', ['decklink_pause', 'payload']],
  ['/api/decklink/seek', ['decklink_seek', 'payload']],
  ['/api/decklink/speed', ['decklink_speed', 'payload']],
  ['/api/decklink/sync', ['decklink_sync', 'payload']],
  ['/api/decklink/transport', ['decklink_send_transport', 'payload']],
  ['/api/decklink/update_grade', ['decklink_update_grade', 'payload']],
  ['/api/decklink/grade', ['decklink_update_grade', 'payload']],
]);

/** A start drives SDI output directly when it carries media; an empty start is
 * the websocket_push probe and belongs to the Python sidecar. */
function decklinkStartHasMedia(parsed) {
  if (parsed.video_path || parsed.still_path) return true;
  return parsed.split_mode && parsed.split_left_path && parsed.split_right_path;
}

/** Normalise any rejection into an Error carrying `.message`. The Rust
 * `invoke_backend` proxy and Tauri commands reject with a plain String
 * (Result<_, String>), so callers doing `err.message` used to render
 * "undefined". One seam, one rejection shape. */
function toError(e) {
  if (e instanceof Error) return e;
  const message =
    typeof e === 'string' && e.trim() ? e : String((e && e.message) || e || '');
  return new Error(message.trim() || 'Backend request failed');
}

/**
 * Central API transport wrapper (P1-7): every rejection leaves as an Error with
 * a readable `.message`. The inner function keeps exact fetch/proxy semantics;
 * this wrapper only normalises the rejection shape so no call-site ever reads
 * `.message` off a bare String/object.
 */
export async function apiFetch(input, init = {}) {
  try {
    return await apiFetchInner(input, init);
  } catch (e) {
    throw toError(e);
  }
}

async function apiFetchInner(input, init = {}) {
  const path = typeof input === 'string' ? input : '';
  const method = (init && init.method) || 'GET';
  const methodUpper = String(method || 'GET').toUpperCase();
  const body = init && init.body !== undefined ? init.body : null;
  const headers = init && init.headers ? init.headers : null;

  // Fully ported GET endpoints: bypass the proxy, surface native errors
  // directly, and never retry over HTTP.
  if (isTauri() && methodUpper === 'GET') {
    const routePath = path.split('?')[0];
    if (decklinkOwner.value === 'rust' && !(init && init.signal)) {
      if (routePath === '/api/decklink/status') {
        const data = await tauriInvoke('decklink_get_status', {});
        return new Response(JSON.stringify(data ?? { ok: false, is_streaming: false }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (routePath === '/api/decklink/devices') {
        const data = await tauriInvoke('decklink_list_devices', {});
        return new Response(JSON.stringify(data ?? { ok: false, devices: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
    }
    if (routePath === '/api/color/formats') {
      const data = await tauriInvoke('color_get_formats');
      if (!data || !Array.isArray(data.formats)) throw new Error('Invalid native color formats response');
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/fs/list_videos') {
      const query = new URLSearchParams(path.includes('?') ? path.slice(path.indexOf('?') + 1) : '');
      // FastAPI uses the last value when a scalar query parameter is repeated.
      const paths = query.getAll('path');
      const reply = await tauriInvoke('fs_list_videos', { path: paths.at(-1) ?? null });
      if (!reply || !Number.isInteger(reply.status) || reply.body === undefined) {
        throw new Error('Invalid native video list response');
      }
      return new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/fs/list') {
      const query = new URLSearchParams(path.includes('?') ? path.slice(path.indexOf('?') + 1) : '');
      // FastAPI declares `path: str = ""`, so a missing key means "" and the
      // last repeated value wins.
      const paths = query.getAll('path');
      try {
        const data = await tauriInvoke('list_directory', { path: paths.at(-1) ?? '' });
        if (!data || typeof data.current_path !== 'string' || !Array.isArray(data.items)) {
          throw new Error('Invalid native directory listing response');
        }
        return new Response(JSON.stringify(data), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      } catch (e) {
        // Rust mirrors the FastAPI 404/403 contract in the error string.
        const message = String((e && e.message) || e || '');
        const status = message === 'Path not found' ? 404 : 403;
        return new Response(JSON.stringify({ detail: message }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });
      }
    }
    if (routePath === '/api/luts') {
      const query = new URLSearchParams(path.includes('?') ? path.slice(path.indexOf('?') + 1) : '');
      const dirs = query.getAll('dir');
      const customDir = dirs.at(-1) ?? null;
      const data = await tauriInvoke('list_luts', { customDir });
      if (!data || !Array.isArray(data.luts)) throw new Error('Invalid native luts response');
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/luts/status') {
      const data = await tauriInvoke('get_lut_status');
      if (!data || typeof data.counts !== 'object') throw new Error('Invalid native lut status response');
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/metadata') {
      const query = new URLSearchParams(path.includes('?') ? path.slice(path.indexOf('?') + 1) : '');
      const dirs = query.getAll('dest_dir');
      const destDir = dirs.at(-1) ?? '';
      const data = await tauriInvoke('load_metadata', { destDir });
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/color/cdl/looks') {
      const query = new URLSearchParams(path.includes('?') ? path.slice(path.indexOf('?') + 1) : '');
      const dirs = query.getAll('dest_dir');
      const destDir = dirs.at(-1) ?? '';
      const data = await tauriInvoke('load_session_looks', { destDir });
      return new Response(JSON.stringify({ ok: true, looks: data }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath.startsWith('/api/status/')) {
      const jobId = routePath.slice('/api/status/'.length);
      try {
        const data = await tauriInvoke('job_get_status', { jobId });
        return new Response(JSON.stringify(data), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      } catch (e) {
        // Rust returns a structured JobStatusError ({kind, detail?, status?})
        // so a dead sidecar (503) never masquerades as a missing job (404).
        // Plain strings and Error objects from older builds are mapped too.
        const kind = e && typeof e === 'object' && typeof e.kind === 'string' ? e.kind : undefined;
        const message = kind
          ? e.detail || (e.status ? `Sidecar returned error status: ${e.status}` : e.kind)
          : String((e && e.message) || e || '');
        let status = 500;
        if (kind === 'job_not_found' || (!kind && /not found/i.test(message))) status = 404;
        else if (kind === 'backend_unavailable') status = 503;
        else if (kind === 'sidecar_error') status = 502;
        return new Response(JSON.stringify({ detail: message }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });
      }
    }
  }

  // Fully ported POST endpoints: same no-retry rule as the native GETs above.
  if (isTauri() && methodUpper === 'POST') {
    const routePath = path.split('?')[0];
    if (decklinkOwner.value === 'rust' && !(init && init.signal)) {
      if (routePath === '/api/decklink/start') {
        let parsed = {};
        try {
          parsed = body ? JSON.parse(String(body)) : {};
        } catch (_) {
          return new Response(
            JSON.stringify({ ok: false, error: 'Invalid native decklink start request body', detail: '' }),
            { status: 400, headers: { 'Content-Type': 'application/json' } }
          );
        }
        if (!decklinkStartHasMedia(parsed)) {
          // Websocket_push probe: normally Rust yields to the Python sidecar — but
          // NEVER kill a live media session for a media-less probe (that left SDI
          // frozen on the still with all transport routed to a sidecar that owns
          // no engine). If Rust is streaming video, keep ownership and no-op.
          let rustHasMedia = false;
          try {
            const st = await tauriInvoke('decklink_get_status', {});
            rustHasMedia = Boolean(st && st.is_streaming && st.video_path);
          } catch (_) { rustHasMedia = false; }
          if (rustHasMedia) {
            return new Response(
              JSON.stringify({ ok: true, status: 'active', mode: 'ffmpeg_native', retained: true }),
              { status: 200, headers: { 'Content-Type': 'application/json' } }
            );
          }
          try {
            await tauriInvoke('decklink_stop', {});
          } catch (_) {}
          decklinkOwner.value = 'python';
          // Fall through: the HTTP proxy below forwards to the FastAPI sidecar.
        } else {
          // Media start: Python hands ownership back to the Rust session manager.
          if (decklinkOwner.value === 'python') {
            try {
              await fetch(`${API_BASE}/api/decklink/stop`, { method: 'POST' });
            } catch (_) {}
            decklinkOwner.value = 'rust';
          }
          try {
            const data = await tauriInvoke('decklink_start', { payload: parsed });
            return new Response(JSON.stringify(data), {
              status: 200,
              headers: { 'Content-Type': 'application/json' },
            });
          } catch (e) {
            const message = String((e && e.message) || e || '');
            return new Response(JSON.stringify({ ok: false, error: message, detail: '' }), {
              status: 500,
              headers: { 'Content-Type': 'application/json' },
            });
          }
        }
      } else {
        const control = DECKLINK_CONTROL_ROUTES.get(routePath);
        if (control) {
          const [command, argName] = control;
          let payload = null;
          if (argName && body) {
            try {
              payload = JSON.parse(String(body));
            } catch (_) {
              payload = null;
            }
          }
          try {
            const data = argName
              ? await tauriInvoke(command, { [argName]: payload })
              : await tauriInvoke(command, {});
            return new Response(JSON.stringify(data ?? { ok: true }), {
              status: 200,
              headers: { 'Content-Type': 'application/json' },
            });
          } catch (e) {
            const message = String((e && e.message) || e || '');
            return new Response(JSON.stringify({ ok: false, error: message, detail: '' }), {
              status: 500,
              headers: { 'Content-Type': 'application/json' },
            });
          }
        }
      }
    }
    if (routePath === '/api/project/scan_root') {
      let targetDir = null;
      try {
        const parsed = body ? JSON.parse(String(body)) : {};
        targetDir = parsed.target_dir ?? parsed.targetDir ?? null;
      } catch (_) {
        throw new Error('Invalid native scan_root request body');
      }
      const data = await tauriInvoke('scan_root', { targetDir });
      if (!data || !Array.isArray(data.projects)) throw new Error('Invalid native scan response');
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/luts/open_folder') {
      let customDir = null;
      try {
        const parsed = body ? JSON.parse(String(body)) : {};
        customDir = parsed.custom_dir ?? parsed.customDir ?? null;
      } catch (_) {}
      const data = await tauriInvoke('open_lut_folder', { customDir });
      return new Response(JSON.stringify(data || { success: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/luts/restore_factory_presets') {
      const data = await tauriInvoke('restore_factory_presets');
      if (!data || typeof data.counts !== 'object') throw new Error('Invalid native restore factory presets response');
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/metadata/save') {
      let parsed = {};
      try {
        parsed = body ? JSON.parse(String(body)) : {};
      } catch (_) {
        throw new Error('Invalid native metadata/save request body');
      }
      const destDir = parsed.dest_dir ?? parsed.destDir ?? '';
      const project = parsed.data ?? parsed.project ?? {};
      await tauriInvoke('save_metadata', { destDir, project });
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath === '/api/color/cdl/save') {
      let parsed = {};
      try {
        parsed = body ? JSON.parse(String(body)) : {};
      } catch (_) {
        throw new Error('Invalid native color/cdl/save request body');
      }
      const data = await tauriInvoke('color_cdl_save', { payload: parsed });
      return new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (routePath.startsWith('/api/ingest/cancel/')) {
      const jobId = routePath.slice('/api/ingest/cancel/'.length);
      try {
        const data = await tauriInvoke('job_cancel', { jobId });
        return new Response(JSON.stringify({ ...data, status: 'Cancellation requested' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      } catch (e) {
        const message = String((e && e.message) || e || '');
        // Rust signals an unreachable sidecar with a BACKEND_UNAVAILABLE
        // prefix; surface it as 503 so callers can tell it from a real failure.
        const status = message.toUpperCase().startsWith('BACKEND_UNAVAILABLE') ? 503 : 500;
        return new Response(JSON.stringify({ detail: message }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });
      }
    }
    if (routePath === '/api/transcode/cancel') {
      let jobId = '';
      try {
        const parsed = body ? JSON.parse(String(body)) : {};
        jobId = parsed.job_id ?? parsed.jobId ?? '';
      } catch (_) {}
      try {
        const data = await tauriInvoke('job_cancel', { jobId });
        return new Response(JSON.stringify({ status: 'cancelled', ...data }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      } catch (e) {
        const message = String((e && e.message) || e || '');
        // Rust signals an unreachable sidecar with a BACKEND_UNAVAILABLE
        // prefix; surface it as 503 so callers can tell it from a real failure.
        const status = message.toUpperCase().startsWith('BACKEND_UNAVAILABLE') ? 503 : 500;
        return new Response(JSON.stringify({ detail: message }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });
      }
    }
  }

  // Non-string bodies (FormData / Blob / streams) cannot cross the JSON IPC
  // bridge, and proxying an aborted request would bypass AbortSignal semantics.
  // Route both cases straight at the sidecar, exactly like plain fetch().
  if (!isTauri() || !canProxyBody(body) || (init && init.signal)) {
    const url = `${API_BASE}${path.startsWith('/') ? '' : '/'}${path}`;
    return fetch(url, init);
  }

  try {
    // Long-running sidecar calls (SDK archive extraction / MSI unpack) can ask
    // for a longer budget than the native default; see BackendRequest::timeout_secs.
    const timeoutSecs = init && init.timeoutSecs != null ? Number(init.timeoutSecs) : NaN;
    const inv = await tauriInvoke('invoke_backend', {
      req: {
        path,
        method,
        body: body ? String(body) : null,
        headers: normalizeProxyHeaders(headers),
        ...(Number.isFinite(timeoutSecs) && timeoutSecs > 0 ? { timeout_secs: timeoutSecs } : {}),
      },
    });
    if (inv && typeof inv.status === 'number') {
      const ok = inv.status >= 200 && inv.status < 300;
      return {
        ok,
        status: inv.status,
        statusText: HTTP_STATUS_TEXT[inv.status] || (ok ? 'OK' : ''),
        json: async () => inv.body,
        text: async () => (typeof inv.body === 'string' ? inv.body : JSON.stringify(inv.body)),
      };
    }
  } catch (e) {
    // A failed native proxy attempt must NOT be retried over HTTP for mutating
    // methods: the sidecar may already have executed the request.
    if (!IDEMPOTENT_PROXY_METHODS.has(methodUpper)) throw e;
    console.warn('[Tauri] invoke_backend unavailable, falling back to fetch:', e);
  }

  const url = `${API_BASE}${path.startsWith('/') ? '' : '/'}${path}`;
  return fetch(url, init);
}

/**
 * Pure Tauri Native Desktop Windowing & System Controller.
 * Replaces all legacy pywebview and Electron window controls.
 *
 * Tauri migration note: this controller used to be exported as `pywebview`.
 * Every call-site now imports `appShell`. Do NOT reintroduce the legacy alias -
 * the pywebview and Electron runtimes no longer exist in this build.
 */

/** Window label of the external / live broadcast monitor webview. */
export const LIVE_MONITOR_LABEL = 'live-monitor';

/** Same-origin control channel shared by every LoaderFlow webview. */
export const LIVE_CONTROL_CHANNEL = 'loaderflow_live_control';

/**
 * Fan a control action out to every LoaderFlow webview.
 * - BroadcastChannel reaches all same-origin webviews (every Tauri window shares one origin).
 * - The DOM event keeps the contract observable for tests / non-Tauri hosts.
 * The Tauri event bus is emitted by broadcastLiveControl() below.
 */
function broadcastControl(action) {
  try {
    const bc = new BroadcastChannel(LIVE_CONTROL_CHANNEL);
    bc.postMessage({ type: action });
    bc.close();
  } catch (_) { /* BroadcastChannel unavailable - the DOM event below still fires */ }
  try {
    window.dispatchEvent(new CustomEvent(`loaderflow:${action}`));
  } catch (_) { /* non-DOM host */ }
}

async function broadcastLiveControl(action) {
  broadcastControl(action);
  try {
    const { emit } = await import('@tauri-apps/api/event');
    await emit('loaderflow://live-control', { action });
  } catch (_) { /* not running inside Tauri - BroadcastChannel already notified the peers */ }
}

export const appShell = {
  set_title: async (title) => {
    try {
      const { getCurrentWindow } = await import('@tauri-apps/api/window');
      await getCurrentWindow().setTitle(title);
    } catch (e) {
      if (typeof document !== 'undefined') document.title = title;
    }
  },

  quit_app: async () => {
    try {
      const { exit } = await import('@tauri-apps/plugin-process');
      await exit(0);
      return;
    } catch (_) {
      try {
        const { getCurrentWindow } = await import('@tauri-apps/api/window');
        await getCurrentWindow().close();
      } catch (e) {
        window.close();
      }
    }
  },

  open_external_monitor: async (clipPath) => {
    try {
      const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
      // The media URL (asset:// URL in Tauri, HTTP fallback in a browser) can
      const playable = await resolvePlayableMedia(clipPath);
      const mediaUrl = playable.url || videoFileUrl(clipPath);
      const label = 'external-monitor-' + Date.now();
      new WebviewWindow(label, {
        url: `index.html?player=true&videoUrl=${encodeURIComponent(mediaUrl)}`,
        title: 'External Monitor',
        width: 1920,
        height: 1080,
        center: true,
      });
    } catch (e) {
      console.error('[Tauri] open_external_monitor failed:', e);
    }
  },

  open_gallery_external: async (url) => {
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
  },

  close_gallery_external: async () => {
    try {
      const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
      const wins = await WebviewWindow.getByLabel('gallery');
      if (wins) await wins.close();
    } catch (e) {
      console.error('[Tauri] close_gallery_external failed:', e);
    }
  },

  open_scopes_external: async (url) => {
    try {
      const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
      const { availableMonitors, currentMonitor } = await import('@tauri-apps/api/window');
      const { LogicalPosition } = await import('@tauri-apps/api/dpi');

      let targetX = undefined;
      let targetY = undefined;
      let targetW = 1280;
      let targetH = 720;

      try {
        const monitors = await availableMonitors();
        const current = await currentMonitor();
        if (monitors && monitors.length > 1) {
          // Select secondary / external monitor (one that is NOT the current window's monitor)
          let targetMonitor = monitors.find(m => m.name && current?.name && m.name !== current.name);
          if (!targetMonitor) {
            targetMonitor = monitors.find(m => m.position?.x !== current?.position?.x || m.position?.y !== current?.position?.y) || monitors[1];
          }

          if (targetMonitor && targetMonitor.position && targetMonitor.size) {
            const scale = targetMonitor.scaleFactor || 1;
            const areaX = Math.round((targetMonitor.workArea?.position?.x ?? targetMonitor.position.x) / scale);
            const areaY = Math.round((targetMonitor.workArea?.position?.y ?? targetMonitor.position.y) / scale);
            const areaW = Math.round((targetMonitor.workArea?.size?.width ?? targetMonitor.size.width) / scale);
            const areaH = Math.round((targetMonitor.workArea?.size?.height ?? targetMonitor.size.height) / scale);

            targetW = Math.min(1280, Math.max(800, areaW - 40));
            targetH = Math.min(750, Math.max(600, areaH - 60));
            targetX = areaX + Math.max(0, Math.round((areaW - targetW) / 2));
            targetY = areaY + Math.max(0, Math.round((areaH - targetH) / 2));
          }
        }
      } catch (err) {
        console.warn('[Tauri] Multi-monitor detection error, falling back to primary:', err);
      }

      const existing = await WebviewWindow.getByLabel('scopes');
      if (existing) {
        if (targetX !== undefined && targetY !== undefined) {
          try {
            await existing.setPosition(new LogicalPosition(targetX, targetY));
          } catch {}
        }
        await existing.show();
        await existing.setFocus();
        return existing;
      }

      const winOpts = {
        // App-relative: shipped in frontend/public, served from dist in prod or Vite dev
        url: url || 'scopes.html',
        title: 'LoaderFlow — Broadcast Scopes Suite',
        width: targetW,
        height: targetH,
        minWidth: 640,
        minHeight: 480,
        backgroundColor: '#07090e',
      };
      if (targetX !== undefined && targetY !== undefined) {
        winOpts.x = targetX;
        winOpts.y = targetY;
      }

      const win = new WebviewWindow('scopes', winOpts);

      win.once('tauri://destroyed', () => {
        window.dispatchEvent(new CustomEvent('scopes_external_closed'));
      });
      win.once('tauri://close-requested', () => {
        window.dispatchEvent(new CustomEvent('scopes_external_closed'));
      });

      return win;
    } catch (e) {
      console.error('[Tauri] open_scopes_external failed:', e);
      return null;
    }
  },

  close_scopes_external: async () => {
    try {
      // 1. BroadcastChannel — same-process fast path only (does NOT cross
      //    separate WKWebView processes on macOS dual-monitor setups).
      try {
        const bc = new BroadcastChannel('loaderflow_scopes_channel');
        bc.postMessage({ type: 'close', cmd: 'close' });
        bc.close();
      } catch (_) {}

      // 2. WS hub broadcast — reliable inter-process path for scopes.html
      try {
        fetch(`${API_BASE}/api/scopes/close`, { method: 'POST' }).catch(() => {});
      } catch (_) {}

      // 3. Force-destroy native window. close() only emits CloseRequested and
      //    can resolve without tearing the webview down; destroy() always does.
      try {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
        const win = await WebviewWindow.getByLabel('scopes');
        if (win) {
          try {
            await win.destroy();
          } catch (_) {
            try { await win.close(); } catch (_) {}
          }
        }
      } catch (_) {}
    } catch (e) {
      console.error('[Tauri] close_scopes_external failed:', e);
    }
  },

  /**
   * Open (or re-focus) the external broadcast monitor webview.
   * Restores the pywebview-era `open_live_broadcast_monitor` contract that had
   * no Tauri equivalent yet.
   */
  open_live_broadcast_monitor: async () => {
    try {
      const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
      const existing = await WebviewWindow.getByLabel(LIVE_MONITOR_LABEL);
      if (existing) {
        await existing.show();
        await existing.setFocus();
        return existing;
      }
      // `index.html` is resolved by Tauri against the webview origin, so the same
      // call works on the Vite dev server and on the bundled dist.
      return new WebviewWindow(LIVE_MONITOR_LABEL, {
        url: `index.html?live_monitor=true&v=${Date.now()}`,
        title: 'LoaderFlow — External Monitor',
        width: 1280,
        height: 720,
        minWidth: 640,
        minHeight: 360,
        backgroundColor: '#000000',
      });
    } catch (e) {
      console.error('[Tauri] open_live_broadcast_monitor failed:', e);
      return null;
    }
  },

  close_live_broadcast_monitor: async () => {
    // 1. Ask the monitor webview to shut itself down cleanly (stops the live feed).
    await broadcastLiveControl('close-live-broadcast');
    // 2. Fallback: close the dedicated webview even if it missed the control message.
    try {
      const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow');
      const win = await WebviewWindow.getByLabel(LIVE_MONITOR_LABEL);
      if (win) await win.close();
    } catch (e) {
      console.error('[Tauri] close_live_broadcast_monitor failed:', e);
    }
  },

  toggle_live_broadcast_fullscreen: async () => {
    // Single owner: the monitor webview flips its own fullscreen state, so the
    // flag can never be toggled twice from two different places.
    await broadcastLiveControl('toggle-live-broadcast-fullscreen');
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
 * Dedicated video URL resolver ensuring HTTP 206 byte-range streaming
 * and native AVFoundation hardware acceleration in macOS WebKit.
 */
export function videoFileUrl(filePath, extraParams, destDir) {
  if (!filePath) return '';
  let clean = String(filePath).replace(/\\/g, '/');

  let effectiveDestDir = destDir;
  if (!effectiveDestDir && extraParams && typeof extraParams === 'string' && extraParams.includes('dest_dir=')) {
    try {
      const match = extraParams.match(/dest_dir=([^&]+)/);
      if (match) effectiveDestDir = decodeURIComponent(match[1]);
    } catch (_) {}
  }

  if (effectiveDestDir && !clean.startsWith('http')) {
    const cleanDest = String(effectiveDestDir).replace(/\\/g, '/').replace(/\/$/, '');
    if (!clean.startsWith('/') && !clean.match(/^[a-zA-Z]:/)) {
      clean = `${cleanDest}/${clean.replace(/^\//, '')}`;
    } else if (!clean.startsWith(cleanDest)) {
      const knownFolders = ['/proxies/', '/ingested_raw/', '/ingested_audio/'];
      for (const folder of knownFolders) {
        const idx = clean.lastIndexOf(folder);
        if (idx !== -1) {
          const relPart = clean.substring(idx + 1);
          clean = `${cleanDest}/${relPart}`;
          break;
        }
      }
    }
  }

  if (isTauri()) {
    const fn = _convertFileSrc || window.__TAURI_INTERNALS__?.convertFileSrc;
    if (typeof fn === 'function') {
      const base = fn(clean);
      return extraParams ? `${base}?${extraParams}` : base;
    }
  }

  const params = extraParams ? `&${extraParams}` : '';
  const destParam = effectiveDestDir ? `&dest_dir=${encodeURIComponent(effectiveDestDir)}` : '';
  return `http://127.0.0.1:8000/api/file?path=${encodeURIComponent(clean)}${params}${destParam}`;
}

/**
 * Probes whether a video is browser-compatible (not unplayable Avid DNxHD/MXF/ProRes on Windows)
 * and resolves either the native zero-copy local path or the ultrafast transcoded web MP4 path.
 */
export async function resolvePlayableMedia(filePath, destDir) {
  if (!filePath) return { url: '', localPath: '', isFallback: false };
  try {
    const cleanPath = String(filePath).replace(/\\/g, '/');
    const destParam = destDir ? `&dest_dir=${encodeURIComponent(destDir)}` : '';
    const res = await apiFetch(`/api/video/resolve_playable?path=${encodeURIComponent(cleanPath)}${destParam}`);
    if (res.ok) {
      const data = await res.json();
      if (data.compatible) {
        return { url: videoFileUrl(data.local_path), localPath: data.local_path, isFallback: false };
      } else {
        const isLocalMp4 = Boolean(data.local_path && String(data.local_path).toLowerCase().endsWith('.mp4'));
        const fallbackUrl = (isLocalMp4 && isTauri())
          ? videoFileUrl(data.local_path)
          : (data.web_url || `http://127.0.0.1:8000/api/file/web_video?path=${encodeURIComponent(cleanPath)}${destParam}`);
        return {
          url: fallbackUrl,
          localPath: isLocalMp4 ? data.local_path : filePath,
          isFallback: true
        };
      }
    }
  } catch (_) {}
  return { url: videoFileUrl(filePath), localPath: filePath, isFallback: false };
}

/**
 * Convert a local file path to a URL that the webview can load.
 * - In Tauri: uses convertFileSrc() for native zero-copy disk access.
 * - In Electron / Browser: routes via HTTP /api/file.
 */
export function fileUrl(filePath, extraParams, destDir) {
  if (!filePath) return '';
  let cleanPath = String(filePath).replace(/\\/g, '/');

  // Try extracting dest_dir from extraParams if not explicitly passed
  let effectiveDestDir = destDir;
  if (!effectiveDestDir && extraParams && typeof extraParams === 'string' && extraParams.includes('dest_dir=')) {
    try {
      const match = extraParams.match(/dest_dir=([^&]+)/);
      if (match) effectiveDestDir = decodeURIComponent(match[1]);
    } catch (_) {}
  }

  // If effectiveDestDir is available, ensure cross-platform / cross-drive paths are reanchored
  if (effectiveDestDir && !cleanPath.startsWith('http')) {
    const cleanDest = String(effectiveDestDir).replace(/\\/g, '/').replace(/\/$/, '');
    if (!cleanPath.startsWith('/') && !cleanPath.match(/^[a-zA-Z]:/)) {
      cleanPath = `${cleanDest}/${cleanPath.replace(/^\//, '')}`;
    } else if (!cleanPath.startsWith(cleanDest)) {
      const knownFolders = ['/stills/', '/proxies/', '/ingested_raw/', '/ingested_audio/', '/reports/', '/session_looks/', '/transcoded/'];
      for (const folder of knownFolders) {
        const idx = cleanPath.lastIndexOf(folder);
        if (idx !== -1) {
          const relPart = cleanPath.substring(idx + 1);
          cleanPath = `${cleanDest}/${relPart}`;
          break;
        }
      }
    }
  }

  if (isTauri()) {
    const fn = _convertFileSrc || window.__TAURI_INTERNALS__?.convertFileSrc;
    if (typeof fn === 'function') {
      const base = fn(cleanPath);
      // For local asset URLs in Tauri, do NOT append query parameters that cause file lookup failures
      const sanitizedParams = (extraParams && typeof extraParams === 'string' && !extraParams.startsWith('dest_dir='))
        ? extraParams.replace(/[?&]?dest_dir=[^&]*/g, '').replace(/^[?&]/, '')
        : '';
      return sanitizedParams ? `${base}?${sanitizedParams}` : base;
    }
  }

  const params = extraParams ? `&${extraParams}` : '';
  const destParam = effectiveDestDir ? `&dest_dir=${encodeURIComponent(effectiveDestDir)}` : '';
  return `http://127.0.0.1:8000/api/file?path=${encodeURIComponent(cleanPath)}${params}${destParam}`;
}

/**
 * Build the loopback URL for a workspace report asset (reports / gallery HTML).
 * Iframes and external-monitor windows cannot use invoke()/invoke_backend (they
 * need a URL, not JSON), so they load the sidecar over loopback HTTP directly.
 * The base URL still lives only in API_BASE, and the base64url directory
 * encoding matches the backend /api/workspace/{dir_b64}/ route.
 */
export function workspaceApiUrl(destDir, relPath, query = '') {
  const b64 = btoa(unescape(encodeURIComponent(String(destDir || ''))))
    .replace(/\+/g, '-')
    .replace(/\//g, '_');
  const q = query ? (query.startsWith('?') ? query : `?${query}`) : '';
  return `${API_BASE}/api/workspace/${b64}/${relPath}${q}`;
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
  const res = await apiFetch(`/api/metadata?dest_dir=${encodeURIComponent(dir)}`);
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
  const res = await apiFetch('/api/metadata/save', {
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
  // `start_transcode` is not registered as a native Tauri command; the invoke
  // rejects with "command not found", so guard it and fall through to the
  // sidecar HTTP endpoint (same pattern as cancelTranscode below).
  try {
    const tauriResult = await tauriInvoke('start_transcode', { transcodeParams: params });
    if (tauriResult) return tauriResult;
  } catch (_) {
    // not registered natively — fall back to the sidecar
  }

  try {
    const res = await apiFetch('/api/transcode', {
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
  try {
    const tauriResult = await tauriInvoke('job_cancel', { jobId });
    if (tauriResult) return tauriResult;
  } catch (_) {}

  try {
    const res = await apiFetch('/api/transcode/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    console.error('Cancel transcode failed:', e);
    return null;
  }
}

export async function exportReport(dir, type, projectData = {}) {
  // `export_report` is not registered as a native Tauri command; the invoke
  // rejects with "command not found", so guard it and fall through to the
  // sidecar HTTP endpoint (same pattern as cancelTranscode above).
  try {
    const tauriResult = await tauriInvoke('export_report', { destDir: dir, reportType: type, projectData });
    if (tauriResult) return tauriResult;
  } catch (_) {
    // not registered natively — fall back to the sidecar
  }

  try {
    const res = await apiFetch('/api/reports/export', {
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
    const res = await apiFetch(
      customDir ? `/api/luts?dir=${encodeURIComponent(customDir)}` : '/api/luts'
    );
    if (res.ok) return await res.json();
  } catch (e) {
    console.warn('[HTTP] listLuts failed:', e);
  }
  return { luts: [], path: '' };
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
    const res = await apiFetch('/api/luts/open_folder', { method: 'POST' });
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
  try {
    const res = await apiFetch('/api/decklink/devices');
    if (res && res.ok) {
      const data = await res.json();
      if (Array.isArray(data)) return data;
      if (data && Array.isArray(data.devices)) return data.devices;
    }
  } catch (e) {
    console.warn('[DeckLink] decklinkListDevices failed:', e);
  }
  return [];
}

export async function decklinkStart(payload = {}) {
  try {
    const res = await apiFetch('/api/decklink/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return res ? res.ok : false;
  } catch (e) {
    console.error('[DeckLink] decklink_start failed:', e);
    return false;
  }
}

export async function decklinkStop() {
  try {
    const res = await apiFetch('/api/decklink/stop', { method: 'POST' });
    return res ? res.ok : false;
  } catch (e) {
    console.error('[DeckLink] decklink_stop failed:', e);
    return false;
  }
}

export async function decklinkUpdateGrade(gradePayload) {
  try {
    const res = await apiFetch('/api/decklink/grade', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(gradePayload),
    });
    return res ? res.ok : false;
  } catch (e) {
    console.error('[DeckLink] decklink_update_grade failed:', e);
    return false;
  }
}

export async function decklinkSendTransport(payload) {
  try {
    const res = await apiFetch('/api/decklink/transport', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return res ? res.ok : false;
  } catch (e) {
    console.error('[DeckLink] decklink_send_transport failed:', e);
    return false;
  }
}

export async function decklinkGetStatus() {
  try {
    const res = await apiFetch('/api/decklink/status');
    if (res && res.ok) {
      const data = await res.json();
      if (data && typeof data === 'object') return data;
    }
  } catch (e) {
    console.warn('[DeckLink] decklinkGetStatus failed:', e);
  }
  return { is_streaming: false };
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
    const res = await apiFetch(`/api/checksum?path=${encodeURIComponent(path)}`);
    if (res.ok) return await res.json();
  } catch (e) {
    console.warn('[HTTP] hashFileChecksum failed:', e);
  }
  return null;
}

export async function generateMhl(entries, creatorName = 'LoaderFlow') {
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


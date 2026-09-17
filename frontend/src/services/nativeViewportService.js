/**
 * nativeViewportService.js — LoaderFlow Studio
 * Bridges React DOM coordinates with macOS Native CAMetalLayer viewport
 */
import { isTauri, tauriInvoke } from './tauriBridge.js';

let lastRect = { x: -1, y: -1, width: -1, height: -1 };

export async function syncNativeViewportRect(rect) {
  if (!isTauri() || !rect) return;

  const rx = Math.round(rect.left ?? rect.x ?? 0);
  const ry = Math.round(rect.top ?? rect.y ?? 0);
  const rw = Math.round(rect.width ?? 0);
  const rh = Math.round(rect.height ?? 0);

  if (rw <= 0 || rh <= 0) {
    if (lastRect.width !== 0 || lastRect.height !== 0) {
      lastRect = { x: 0, y: 0, width: 0, height: 0 };
      try {
        await tauriInvoke('update_viewport_rect_command', { x: 0, y: 0, width: 0, height: 0 });
      } catch (_) {}
    }
    return;
  }

  // Prevent spamming IPC if coordinates haven't changed
  if (
    Math.abs(rx - lastRect.x) < 1 &&
    Math.abs(ry - lastRect.y) < 1 &&
    Math.abs(rw - lastRect.width) < 1 &&
    Math.abs(rh - lastRect.height) < 1
  ) {
    return;
  }

  lastRect = { x: rx, y: ry, width: rw, height: rh };

  try {
    await tauriInvoke('update_viewport_rect_command', {
      x: rx,
      y: ry,
      width: rw,
      height: rh
    });
  } catch (err) {
    console.error('[Native Viewport JS] Error updating viewport rect:', err);
  }
}

export async function hideNativeViewport() {
  if (!isTauri()) return;
  lastRect = { x: 0, y: 0, width: 0, height: 0 };
  try {
    await tauriInvoke('update_viewport_rect_command', { x: 0, y: 0, width: 0, height: 0 });
  } catch (_) {}
}

export async function getActiveTelemetryFrame(width = 240, height = 135) {
  if (!isTauri()) return null;
  try {
    return await tauriInvoke('get_active_telemetry_frame_command', { width, height });
  } catch (_) {
    return null;
  }
}

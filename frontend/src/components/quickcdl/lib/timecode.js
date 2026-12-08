// Extracted from QuickCDLModal.jsx (frontend split, phase 1). No React, no state.

export function parseClipDuration(clip, fps = 24) {
  if (!clip) return 0;
  if (clip.duration_seconds !== undefined && clip.duration_seconds !== null) {
    const d = parseFloat(clip.duration_seconds);
    if (!isNaN(d) && isFinite(d) && d > 0) return d;
  }
  if (clip.duration !== undefined && clip.duration !== null) {
    if (typeof clip.duration === 'number' && !isNaN(clip.duration) && isFinite(clip.duration) && clip.duration > 0) {
      return clip.duration;
    }
    if (typeof clip.duration === 'string') {
      if (clip.duration.includes(':')) {
        const parts = clip.duration.split(':').map(Number);
        if (parts.length === 4 && !parts.some(isNaN)) {
          const safeFps = Math.max(1, Math.round(fps) || 24);
          const totalFrames = parts[0] * 3600 * safeFps + parts[1] * 60 * safeFps + parts[2] * safeFps + parts[3];
          return totalFrames / safeFps;
        } else if (parts.length === 3 && !parts.some(isNaN)) {
          return parts[0] * 3600 + parts[1] * 60 + parts[2];
        } else if (parts.length === 2 && !parts.some(isNaN)) {
          return parts[0] * 60 + parts[1];
        }
      }
      const d = parseFloat(clip.duration);
      if (!isNaN(d) && isFinite(d) && d > 0) return d;
    }
  }
  if (clip.start_tc && clip.end_tc && typeof clip.start_tc === 'string' && typeof clip.end_tc === 'string') {
    const sParts = clip.start_tc.split(':').map(Number);
    const eParts = clip.end_tc.split(':').map(Number);
    if (sParts.length === 4 && eParts.length === 4 && !sParts.some(isNaN) && !eParts.some(isNaN)) {
      const safeFps = Math.max(1, Math.round(fps) || 24);
      const sFrames = sParts[0] * 3600 * safeFps + sParts[1] * 60 * safeFps + sParts[2] * safeFps + sParts[3];
      const eFrames = eParts[0] * 3600 * safeFps + eParts[1] * 60 * safeFps + eParts[2] * safeFps + eParts[3];
      if (eFrames > sFrames) {
        return (eFrames - sFrames) / safeFps;
      }
    }
  }
  return 0;
}

export function formatTimecode(seconds, startTc = '00:00:00:00', fps = 24) {
  const safeFps = Math.max(1, Math.round(fps) || 24);
  let baseFrames = 0;
  if (startTc && typeof startTc === 'string' && startTc.includes(':')) {
    const parts = startTc.split(':').map(Number);
    if (parts.length === 4 && !parts.some(isNaN)) {
      baseFrames = parts[0] * 3600 * safeFps + parts[1] * 60 * safeFps + parts[2] * safeFps + parts[3];
    }
  }
  const secNum = (typeof seconds === 'number' && !isNaN(seconds) && isFinite(seconds)) ? Math.max(0, seconds) : 0;
  const currentFrames = Math.round(secNum * safeFps);
  const totalFrames = baseFrames + currentFrames;

  const ff = totalFrames % safeFps;
  const totalSec = Math.floor(totalFrames / safeFps);
  const ss = totalSec % 60;
  const mm = Math.floor(totalSec / 60) % 60;
  const hh = Math.floor(totalSec / 3600);

  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(hh)}:${pad(mm)}:${pad(ss)}:${pad(ff)}`;
}

export function formatDuration(seconds) {
  let num = typeof seconds === 'number' ? seconds : parseFloat(seconds);
  if (typeof seconds === 'string' && seconds.includes(':')) {
    const parts = seconds.split(':').map(Number);
    if (parts.length === 2 && !parts.some(isNaN)) {
      return `${String(parts[0]).padStart(2, '0')}:${String(parts[1]).padStart(2, '0')}`;
    }
    if (parts.length >= 3 && !parts.some(isNaN)) {
      num = parts[0] * 3600 + parts[1] * 60 + parts[2];
    }
  }
  if (isNaN(num) || !isFinite(num) || num < 0) {
    return '00:00';
  }
  const totalSec = Math.floor(num);
  const ss = totalSec % 60;
  const mm = Math.floor(totalSec / 60) % 60;
  const hh = Math.floor(totalSec / 3600);
  const pad = (n) => String(n).padStart(2, '0');
  if (hh > 0) {
    return `${pad(hh)}:${pad(mm)}:${pad(ss)}`;
  }
  return `${pad(mm)}:${pad(ss)}`;
}

export function parseClipFps(c) {
  if (!c) return 24;
  const raw = c.fps ?? c.fps_str ?? c.framerate ?? c.frame_rate ?? c.video_fps ?? 24;
  if (typeof raw === 'number' && !isNaN(raw) && raw > 0) return raw;
  if (typeof raw === 'string') {
    const clean = raw.replace(/[^\d./]/g, '').trim();
    if (clean.includes('/')) {
      const parts = clean.split('/');
      const num = parseFloat(parts[0]);
      const den = parseFloat(parts[1]);
      if (num && den && den !== 0) return num / den;
    }
    const parsed = parseFloat(clean);
    if (!isNaN(parsed) && parsed > 0) return parsed;
  }
  return 24;
}

export function formatDisplayFps(fps) {
  if (!fps || isNaN(fps)) return '24 fps';
  if (Math.abs(fps - 23.976023976) < 0.03 || Math.abs(fps - 23.976) < 0.03 || Math.abs(fps - 23.98) < 0.03) return '23.98 fps';
  if (Math.abs(fps - 24.0) < 0.03) return '24 fps';
  if (Math.abs(fps - 25.0) < 0.03) return '25 fps';
  if (Math.abs(fps - 29.97002997) < 0.03 || Math.abs(fps - 29.97) < 0.03) return '29.97 fps';
  if (Math.abs(fps - 30.0) < 0.03) return '30 fps';
  if (Math.abs(fps - 50.0) < 0.03) return '50 fps';
  if (Math.abs(fps - 59.94005994) < 0.03 || Math.abs(fps - 59.94) < 0.03) return '59.94 fps';
  if (Math.abs(fps - 60.0) < 0.03) return '60 fps';
  return `${fps.toFixed(2)} fps`;
}

/**
 * True when a clip's camera master is a high-resolution source (>1080p).
 *
 * Metadata stores `resolution` as "WIDTHxHEIGHT" (e.g. "3840x2160"), but some camera
 * dumps use textual markers ("4K", "UHD"), so both shapes are handled.
 *
 * Why this matters for playback: on Windows/Linux a soft-decoded 4K+ master still *loads*
 * in the HTML5 player, so `<video onError>` never fires while the picture runs at 1–2 fps.
 * That silently masked a failed proxy chain (the CDL regression) because the RAW master won
 * the candidate race and playback looked "successful".
 */

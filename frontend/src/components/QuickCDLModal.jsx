import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import FilePicker from './FilePicker';
import { useDeckLinkCanvasStream } from '../hooks/useDeckLinkCanvasStream';
import { fileUrl, videoFileUrl, resolvePlayableMedia, appShell, isTauri, syncNativeViewportRect, hideNativeViewport, getActiveTelemetryFrame, decklinkListDevices, apiFetch } from '../services/tauriBridge';
// ─── Option B: stream preview frames directly from the C++ engine (WS 8765) in native mode.
// Set to false to roll back to the legacy HTML5 <video> seek mirror. ───
const ENABLE_ENGINE_PREVIEW = true;
// The minimal Windows DeckLink engine does NOT stream preview frames during
// reverse/shuttle (only macOS does). On Windows, the GUI must keep driving the
// HTML5 <video> seek mirror from the engine clock even while native playback is
// active, otherwise the canvas freezes on the frame where J was first pressed.
const IS_MAC_PLATFORM = typeof navigator !== 'undefined' && (navigator.platform?.toUpperCase().includes('MAC') || navigator.userAgent?.includes('Mac'));
const ENGINE_PUSHES_PREVIEW = Boolean(IS_MAC_PLATFORM);
// ─── Reverse (J) field diagnostics ───
// The packaged GUI has no visible stdout, so reverse-mirror tracing is opt-in from a
// running WebView2 session (F12 → Console), no rebuild required:
//   localStorage.setItem('loaderflow_debug_reverse', '1'); location.reload();
//   … press J … read "[REVDBG …]" lines …
//   localStorage.removeItem('loaderflow_debug_reverse'); location.reload();
const DEBUG_REVERSE = (() => {
  try {
    if (typeof localStorage === 'undefined') return false;
    return localStorage.getItem('loaderflow_debug_reverse') === '1';
  } catch (_) {
    return false;
  }
})();
// A backward seek that never completes on the WebView2 <video> element is treated as a
// wedged pipeline once it has reported seeking === true for longer than this. While the
// DeckLink engine decodes the same proxy for SDI the element can stall this way, and a
// stuck `seeking` gates BOTH the WebGL texture upload and the next reverse seek.
const REVERSE_STUCK_SEEK_MS = 1200;
// ─── Supported log formats (fetched from /api/color/formats) ───
const FALLBACK_FORMATS = [
  { id: 'arri_logc3',  label: 'ARRI LogC3 (AWG3 / Alexa Mini, LF, SXT)' },
  { id: 'arri_logc4',  label: 'ARRI LogC4 (AWG4 / Alexa 35)' },
  { id: 'red_log3g10', label: 'RED Log3G10 (DSMC2, Komodo, Raptor)' },
  { id: 'sony_slog3',  label: 'Sony S-Log3 (Venice, Burano, FX3/FX6/FX9)' },
  { id: 'bmd_gen5',    label: 'Blackmagic Film Gen5 (URSA Mini Pro, Pocket 6K)' },
  { id: 'canon_clog2', label: 'Canon C-Log2 (C300 MkII, C500 MkII)' },
  { id: 'canon_clog3', label: 'Canon C-Log3 (EOS C70, R5C, C300 MkIII)' },
];

const LOG_FORMAT_INDEX = {
  'arri_logc3':     0,
  'arri_logc4':     1,
  'red_log3g10':    2,
  'sony_slog3':     3,
  'bmd_gen5':       4,
  'canon_clog2':    5,
  'canon_clog3':    6,
  'dji_dlog':       7,
  'dji_dlog_m':     8,
  'panasonic_vlog': 9,
  'fuji_flog':      10,
  'rec709':         11,
};

// ─── Camera IDT / Factory Rec.709 LUT Matcher ───
export const findFactoryLutMatch = (fmt, availableLuts = [], clipCam = '') => {
  if (!fmt || !availableLuts || !availableLuts.length) return null;
  const f = (fmt || '').toLowerCase();
  const cam = (clipCam || '').toUpperCase();

  let match = null;

  if (f.includes('arri') || f.includes('logc')) {
    const isC4 = f.includes('logc4') || f.includes('c4') || cam.includes('ALEXA 35');
    if (isC4) {
      match = availableLuts.find(l => {
        const nl = l.name.toLowerCase();
        return nl.endsWith('.cube') && (nl.includes('arri_alexa_logc4_to_rec709') || (nl.includes('logc4') && nl.includes('709')));
      });
    }
    if (!match) {
      match = availableLuts.find(l => {
        const nl = l.name.toLowerCase();
        return nl.endsWith('.cube') && (nl.includes('arri_alexa_logc3_to_rec709') || nl.includes('arri_alexa_logc_to_rec709') || (nl.includes('logc3') && nl.includes('709')) || (nl.includes('logc') && !nl.includes('logc4') && nl.includes('709')));
      });
    }
  } else if (f.includes('sony') || f.includes('slog')) {
    const isSlog2 = f.includes('slog2') || f.includes('s_log2');
    if (!isSlog2) {
      match = availableLuts.find(l => {
        const nl = l.name.toLowerCase();
        return nl.endsWith('.cube') && !nl.includes('slog2') && (
          nl.includes('sony_slog3_sgamut3cine_to_rec709') ||
          nl.includes('lc-709typea') ||
          nl.includes('lc-709') ||
          nl.includes('cine+709') ||
          nl.includes('cineto') ||
          (nl.includes('slog3') && (nl.includes('709') || nl.includes('cine') || nl.includes('sgamut3')))
        );
      });
    } else {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('slog2') && l.name.toLowerCase().includes('709'));
    }
    if (!match) {
      match = availableLuts.find(l => {
        const nl = l.name.toLowerCase();
        return nl.endsWith('.cube') && !nl.includes('slog2') && (
          (nl.includes('sony') && (nl.includes('lc-709') || nl.includes('709'))) ||
          (nl.includes('slog3') && nl.includes('709'))
        );
      });
    }
  } else if (f.includes('red') || f.includes('log3g10')) {
    match = availableLuts.find(l => {
      const nl = l.name.toLowerCase();
      return nl.endsWith('.cube') && (nl.includes('red_ipp2_log3g10_rwg_to_rec709') || (nl.includes('red') && !nl.includes('high_contrast') && nl.includes('rec709')));
    });
    if (!match) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('red') && (l.name.toLowerCase().includes('rec709') || l.name.toLowerCase().includes('rwg') || l.name.toLowerCase().includes('ipp2')));
    }
  } else if (f.includes('bmd') || f.includes('blackmagic')) {
    const isPocket4K = cam.includes('POCKET 4K') || cam.includes('BMPCC 4K') || cam.includes('BMPCC4K') || cam.includes('4K');
    const isPocket6K = cam.includes('POCKET 6K') || cam.includes('BMPCC 6K') || cam.includes('BMPCC6K') || cam.includes('6K');
    if (isPocket4K) {
      match = availableLuts.find(l => {
        const nl = l.name.toLowerCase();
        return nl.endsWith('.cube') && nl.includes('pocket 4k') && (nl.includes('rec709') || nl.includes('video'));
      });
    } else if (isPocket6K) {
      match = availableLuts.find(l => {
        const nl = l.name.toLowerCase();
        return nl.endsWith('.cube') && nl.includes('pocket 6k') && (nl.includes('rec709') || nl.includes('video'));
      });
    }
    if (!match) {
      const isGen5 = f.includes('gen5') || f.includes('gen 5');
      if (isGen5) {
        match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('gen5') && (l.name.toLowerCase().includes('video') || l.name.toLowerCase().includes('709')));
      }
    }
    if (!match) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('blackmagic') && l.name.toLowerCase().includes('rec709'));
    }
    if (!match) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('blackmagic') && (l.name.toLowerCase().includes('extended video') || l.name.toLowerCase().includes('video')));
    }
  } else if (f.includes('canon') || f.includes('clog')) {
    const isClog2 = f.includes('clog2') || f.includes('c_log2');
    if (isClog2) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('canon') && l.name.toLowerCase().includes('clog2') && l.name.toLowerCase().includes('709'));
    }
    if (!match) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('canon') && l.name.toLowerCase().includes('709'));
    }
  } else if (f.includes('dji') || f.includes('dlog')) {
    const isDlogM = f.includes('dlog_m') || f.includes('dlogm') || f.includes('d-log m');
    if (isDlogM) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('dji') && (l.name.toLowerCase().includes('d-log m') || l.name.toLowerCase().includes('dlog-m') || l.name.toLowerCase().includes('dlog_m') || l.name.toLowerCase().includes('dlog m')) && l.name.toLowerCase().includes('709'));
    } else {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('dji') && !l.name.toLowerCase().includes('d-log m') && !l.name.toLowerCase().includes('dlog-m') && !l.name.toLowerCase().includes('dlog_m') && !l.name.toLowerCase().includes('dlog m') && l.name.toLowerCase().includes('dlog') && l.name.toLowerCase().includes('709'));
    }
    if (!match) {
      match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('dji') && l.name.toLowerCase().includes('709'));
    }
  } else if (f.includes('panasonic') || f.includes('vlog')) {
    match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && (l.name.toLowerCase().includes('panasonic') || l.name.toLowerCase().includes('vlog')) && l.name.toLowerCase().includes('709'));
  } else if (f.includes('fuji') || f.includes('flog')) {
    match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('fuji') && l.name.toLowerCase().includes('709'));
  } else if (f.includes('nikon') || f.includes('nlog')) {
    match = availableLuts.find(l => l.name.toLowerCase().endsWith('.cube') && l.name.toLowerCase().includes('nikon') && l.name.toLowerCase().includes('709'));
  }

  return match;
};

// ─── Camera IDT LUT Detector ───
// Detects whether a LUT is a camera manufacturer IDT (Input Device Transform from Log/RAW to Rec.709).
// IDT LUTs must NEVER be applied to clips whose proxy or still is already developed to Rec.709.
export const isCameraIdtLut = (lutPathOrName) => {
  if (!lutPathOrName || typeof lutPathOrName !== 'string') return false;
  const s = lutPathOrName.toLowerCase();

  // 1. Check known camera manufacturer IDT directories
  if (
    s.includes('/loaderflow_luts/arri/') ||
    s.includes('/loaderflow_luts/blackmagic/') ||
    s.includes('/loaderflow_luts/canon/') ||
    s.includes('/loaderflow_luts/dji/') ||
    s.includes('/loaderflow_luts/fujifilm/') ||
    s.includes('/loaderflow_luts/nikon/') ||
    s.includes('/loaderflow_luts/panasonic/') ||
    s.includes('/loaderflow_luts/red/') ||
    s.includes('/loaderflow_luts/sony/')
  ) {
    // Exclude creative film looks or look library subfolders if present in manufacturer paths
    if (!s.includes('look library') && !s.includes('creative') && !s.includes('film look')) {
      return true;
    }
  }

  // 2. Check canonical IDT naming patterns (converting Log/Raw to standard display Rec709/Video)
  const idtPatterns = [
    '_to_rec709',
    '_to_video',
    'to rec709',
    'to video',
    'to_709',
    'to709',
    'film to video',
    'film to extended video',
    'film_to_video',
    'logc3_to',
    'logc4_to',
    'log3g10_to',
    'slog3_to',
    'clog2_to',
    'clog3_to',
    'dlog_to',
    'dlog_m_to',
    'vlog_to',
    'flog_to',
    'nlog_to',
    'lc-709',
    'cine+709',
    'slog2-709',
    'log to rec709',
    'log_to_rec709',
    'log to 709',
    'bt1886'
  ];

  return idtPatterns.some(pat => s.includes(pat));
};

// A LoaderFlow proxy is already developed to a Rec.709 display baseline, and a baked LUT
// name means the same thing for a still/export. A camera IDT on top of that is a double
// transform: the BRAW proxy turns neon blue/yellow when its Gen5 Film-to-Video LUT is applied
// a second time. Keep this decision in one place so the loader guard, the initial bind and the
// Auto IDT button cannot disagree.
export const hasDevelopedSource = (clip) => Boolean(
  clip?.proxy_path ||
  clip?.proxy_path_symlink ||
  clip?.proxy_video_path ||
  clip?.lut1_name ||
  clip?.has_baked_lut ||
  clip?.proxy_lut
);

// ─── Timecode & Duration Math Helpers ───
function parseClipDuration(clip, fps = 24) {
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

function formatTimecode(seconds, startTc = '00:00:00:00', fps = 24) {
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

function formatDuration(seconds) {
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

function parseClipFps(c) {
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

function formatDisplayFps(fps) {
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
function isHighResMaster(clip) {
  if (!clip) return false;
  const raw = String(clip.resolution ?? '').trim().toLowerCase();
  if (!raw) return false;
  const dims = raw.match(/^(\d{2,5})\s*[x*]\s*(\d{2,5})$/);
  if (dims) {
    const h = parseInt(dims[2], 10);
    if (!Number.isFinite(h)) return false;
    // Height is the decode-cost driver, so 4K/6K/8K (2160/3160/4320) are caught while
    // 1080p and DCI 2K (2048x1080) masters keep playing directly — those decode fine.
    return h > 1080;
  }
  return /(^|[^a-z0-9])(4k|6k|8k|uhd)([^a-z0-9]|$)/.test(raw);
}

function getVideoFrameRate(video) {
  if (!video) return null;
  try {
    const track = video.getVideoPlaybackQuality?.();
    return video.videoWidth ? (video.videoHeight ? 25 : 25) : null;
  } catch (e) {
    return null;
  }
}

function getBestDeckLinkMode(fps) {
  if (!fps || isNaN(fps)) return '1080p25';
  const f = parseFloat(fps);
  if (Math.abs(f - 60.0) < 0.05) return '1080p60';
  if (Math.abs(f - 59.94) < 0.05 || Math.abs(f - 59.94005994) < 0.05) return '1080p5994';
  if (Math.abs(f - 50.0) < 0.05) return '1080p50';
  if (Math.abs(f - 30.0) < 0.05) return '1080p30';
  if (Math.abs(f - 29.97) < 0.05 || Math.abs(f - 29.97002997) < 0.05) return '1080p2997';
  if (Math.abs(f - 25.0) < 0.05) return '1080p25';
  if (Math.abs(f - 24.0) < 0.05) return '1080p24';
  if (Math.abs(f - 23.976) < 0.05 || Math.abs(f - 23.98) < 0.05) return '1080p2398';

  if (f >= 59.98) return '1080p60';
  if (f > 55.0) return '1080p5994';
  if (f > 45.0) return '1080p50';
  if (f >= 29.98) return '1080p30';
  if (f > 27.0) return '1080p2997';
  if (f > 24.5) return '1080p25';
  if (f >= 23.99) return '1080p24';
  return '1080p2398';
}

// ─── 3D LUT (.cube & .dat) Parser & Texture Atlas Generator ───
function parseCubeFile(text, filePath = '') {
  const lines = text.split(/\r?\n/);
  let size = 0;
  let is1D = false;
  const rawData = [];
  const isDatFormat = (filePath && filePath.toLowerCase().endsWith('.dat')) || (text.includes('3DLUTSIZE') && !text.includes('LUT_3D_SIZE'));
  
  for (let rawLine of lines) {
    // Strip comments and extra whitespace
    const commentIdx = rawLine.indexOf('#');
    let line = (commentIdx !== -1 ? rawLine.substring(0, commentIdx) : rawLine).trim();
    if (!line) continue;
    
    const upper = line.toUpperCase();
    if (upper.startsWith('TITLE') || upper.startsWith('DOMAIN_') || upper.startsWith('LUT_1D_INPUT_RANGE') || upper.startsWith('LUT_3D_INPUT_RANGE')) {
      continue;
    }
    
    if (upper.startsWith('LUT_3D_SIZE') || upper.startsWith('3DLUTSIZE') || upper.startsWith('3D_LUT_SIZE') || upper.startsWith('LUT3DSIZE')) {
      const parts = line.trim().split(/\s+/);
      size = parseInt(parts[1], 10);
      continue;
    }
    
    if (upper.startsWith('LUT_1D_SIZE') || upper.startsWith('1DLUTSIZE') || upper.startsWith('1D_LUT_SIZE') || upper.startsWith('LUT1DSIZE')) {
      is1D = true;
      const parts = line.trim().split(/\s+/);
      size = parseInt(parts[1], 10);
      continue;
    }
    
    const parts = line.split(/\s+/).map(Number);
    if (parts.length >= 3 && !parts.slice(0, 3).some(isNaN)) {
      rawData.push(parts[0], parts[1], parts[2]);
    } else if (is1D && parts.length === 1 && !isNaN(parts[0])) {
      // 1D monochrome entry (R=G=B)
      rawData.push(parts[0], parts[0], parts[0]);
    }
  }

  if (is1D && size > 1 && rawData.length >= size * 3) {
    // Expand 1D LUT (e.g. 1024 points) into a standard 33x33x33 3D LUT for WebGL2 native 3D texture
    const lut3DSize = 33;
    const raw3DData = new Uint8Array(lut3DSize * lut3DSize * lut3DSize * 4);
    
    const sample1D = (val, ch) => {
      const pos = Math.max(0, Math.min(size - 1, val * (size - 1)));
      const i0 = Math.floor(pos);
      const i1 = Math.min(size - 1, i0 + 1);
      const f = pos - i0;
      const v0 = rawData[i0 * 3 + ch];
      const v1 = rawData[i1 * 3 + ch];
      return v0 + f * (v1 - v0);
    };

    for (let b = 0; b < lut3DSize; b++) {
      for (let g = 0; g < lut3DSize; g++) {
        for (let r = 0; r < lut3DSize; r++) {
          const outIdx = ((b * lut3DSize + g) * lut3DSize + r) * 4;
          const inR = r / (lut3DSize - 1);
          const inG = g / (lut3DSize - 1);
          const inB = b / (lut3DSize - 1);
          
          raw3DData[outIdx + 0] = Math.max(0, Math.min(255, Math.round(sample1D(inR, 0) * 255)));
          raw3DData[outIdx + 1] = Math.max(0, Math.min(255, Math.round(sample1D(inG, 1) * 255)));
          raw3DData[outIdx + 2] = Math.max(0, Math.min(255, Math.round(sample1D(inB, 2) * 255)));
          raw3DData[outIdx + 3] = 255;
        }
      }
    }
    return { size: lut3DSize, raw3DData };
  }

  if (!size || size < 2 || rawData.length < size * size * size * 3) {
    throw new Error('Format file .cube tidak valid (membutuhkan LUT_3D_SIZE dan data point RGB).');
  }

  const raw3DData = new Uint8Array(size * size * size * 4);

  for (let b = 0; b < size; b++) {
    for (let g = 0; g < size; g++) {
      for (let r = 0; r < size; r++) {
        const outIdx = ((b * size + g) * size + r) * 4;

        // In standard .cube (Adobe/Iridas): B is outer, G middle, R inner
        // In DaVinci Resolve .dat: R is outer, G middle, B inner
        const rawPtIdx = isDatFormat
          ? ((r * size + g) * size + b) * 3
          : ((b * size + g) * size + r) * 3;

        const pr = Math.max(0, Math.min(255, Math.round(rawData[rawPtIdx + 0] * 255)));
        const pg = Math.max(0, Math.min(255, Math.round(rawData[rawPtIdx + 1] * 255)));
        const pb = Math.max(0, Math.min(255, Math.round(rawData[rawPtIdx + 2] * 255)));

        raw3DData[outIdx + 0] = pr;
        raw3DData[outIdx + 1] = pg;
        raw3DData[outIdx + 2] = pb;
        raw3DData[outIdx + 3] = 255;
      }
    }
  }

  return { size, raw3DData };
}

// ─── WebGL2 Shaders for 60fps Real-Time ASC CDL, Hardware 3D LUT, Assists & Scopes ───
const VS_SOURCE = `#version 300 es
in vec2 a_position;
in vec2 a_texCoord;
out vec2 v_texCoord;
void main() {
    gl_Position = vec4(a_position, 0.0, 1.0);
    v_texCoord = a_texCoord;
}
`;

const FS_SOURCE = `#version 300 es
precision highp float;
precision highp sampler3D;
in vec2 v_texCoord;
out vec4 fragColor;

uniform sampler2D u_image;

// Native WebGL2 Hardware 3D LUT Texture Layer (0ms Trilinear GPU Silicon Sampling)
uniform sampler3D u_lut3D;
uniform int u_lutEnabled;
uniform float u_lutMix;

// 1D Curves Texture Layer
uniform sampler2D u_curveTexture;
uniform int u_curveEnabled;

// Primary Controls
uniform float u_exposure;     // EV stops (-4.0 to +4.0)
uniform float u_contrast;     // Contrast multiplier (1.0 = normal)
uniform float u_pivot;        // Contrast center (default 0.18)
uniform float u_temperature;  // Kelvin warmth (-1.0 to +1.0)
uniform float u_tint;         // Green/Magenta (-1.0 to +1.0)
uniform float u_highlights;   // Soft rolloff (-1.0 to +1.0)
uniform float u_shadows;      // Shadow lift (-1.0 to +1.0)

// ASC CDL SOP
uniform vec3 u_slope;         // Gain
uniform vec3 u_offset;        // Lift
uniform vec3 u_power;         // Gamma
uniform float u_saturation;   // Global Saturation

// Monitor Assists
uniform int u_viewMode;
uniform int u_logFormat;
uniform int u_bypass;
uniform float u_zebraMin;
uniform float u_zebraMax;

float decodeLog(float v, int fmt) {
    v = clamp(v, 0.0, 1.0);
    if (fmt == 0) { // ARRI LogC3
        if (v < 0.1496582) return max(0.0, (v - 0.0928) / 5.555556);
        return max(0.0, (pow(10.0, (v - 0.385537) / 0.247190) - 0.052272) / 5.555556);
    }
    if (fmt == 1) { // ARRI LogC4
        float a = (262144.0 - 16.0) / 117.45;
        float b = 928.0 / 1023.0;
        float c = 95.0 / 1023.0;
        float lin = (pow(2.0, (v - c) / b * 14.0) - 0.015625) / (a * 0.015625);
        return max(0.0, lin * (0.18 / 0.695612));
    }
    if (fmt == 2) { // RED Log3G10
        if (v < 0.0) return max(0.0, (v / 15.1927) - 0.01);
        return max(0.0, (pow(10.0, v / 0.224282) - 1.0) / 155.975327 - 0.01);
    }
    if (fmt == 3) { // Sony S-Log3
        if (v >= 0.16736) return max(0.0, pow(10.0, (v - 0.410557) / 0.25562) * 0.18 - 0.01);
        return max(0.0, (v - 0.09286) * 0.01 / (0.16736 - 0.09286));
    }
    if (fmt == 4) { // BMD Gen5
        if (v < 0.13388) return max(0.0, (v - 0.005494) / 0.086928);
        return max(0.0, exp((v - 0.6300586) * 8.2836059));
    }
    if (fmt == 5 || fmt == 6) { // Canon C-Log2 / C-Log3
        if (v < 0.09286) return max(0.0, -(pow(10.0, (0.09286 - v) / 0.24136)) * 0.135529 + 0.135529);
        return max(0.0, (pow(10.0, (v - 0.24136)) * 0.135529 - 0.135529));
    }
    if (fmt == 7) { // DJI D-Log
        if (v <= 0.14) return max(0.0, (v - 0.0929) / 6.025);
        return max(0.0, (pow(10.0, (v - 0.398) / 0.261) - 0.0054) / 0.9946);
    }
    if (fmt == 8) { // DJI D-Log M
        if (v < 0.08) return max(0.0, v / 1.5);
        return max(0.0, pow(max(0.0, (v - 0.06) / 0.94), 2.4));
    }
    if (fmt == 9) { // Panasonic V-Log
        if (v < 0.181) return max(0.0, (v - 0.125) / 5.6);
        return max(0.0, pow(10.0, (v - 0.423) / 0.2415) - 0.0087);
    }
    if (fmt == 10) { // Fujifilm F-Log
        if (v < 0.100583) return max(0.0, (v - 0.092864) / 8.799461);
        return max(0.0, (pow(10.0, (v - 0.384316) / 0.245281) - 0.006497) / 0.993503);
    }
    if (fmt == 11) { // Rec.709 / BT.709 Standard Gamma 2.4
        return pow(v, 2.4);
    }
    return v;
}

vec3 getFalseColor(float ev) {
    if (ev >= 5.0) return vec3(1.0, 1.0, 1.0);
    if (ev >= 3.0) return vec3(0.902, 0.0, 0.0);
    if (ev >= 1.5) return vec3(1.0, 0.647, 0.0);
    if (ev >= 0.5) return vec3(0.950, 0.550, 0.650);
    if (ev >= -0.5) return vec3(0.200, 0.800, 0.200);
    if (ev >= -1.5) return vec3(0.200, 0.700, 0.900);
    if (ev >= -3.0) return vec3(0.100, 0.300, 0.800);
    if (ev >= -5.0) return vec3(0.400, 0.100, 0.500);
    return vec3(0.0, 0.0, 0.0);
}

void main() {
    vec2 flipped_uv = vec2(v_texCoord.x, 1.0 - v_texCoord.y);
    vec4 color = texture(u_image, flipped_uv);
    vec3 cdl = color.rgb;

    if (u_bypass == 0 && u_viewMode != 1) {
        // 1. White Balance
        if (u_temperature != 0.0 || u_tint != 0.0) {
            cdl.r *= (1.0 + u_temperature * 0.4 + u_tint * 0.2);
            cdl.g *= (1.0 - u_tint * 0.4);
            cdl.b *= (1.0 - u_temperature * 0.4 + u_tint * 0.2);
            cdl = clamp(cdl, 0.0, 1.0);
        }

        // 2. Exposure
        if (u_exposure != 0.0) {
            cdl *= pow(2.0, u_exposure);
        }

        // 3. Slope & Offset
        cdl = cdl * u_slope + u_offset;
        cdl = max(vec3(0.0), cdl);

        // 4. Contrast around Pivot
        if (u_contrast != 1.0) {
            cdl = (cdl - u_pivot) * u_contrast + u_pivot;
            cdl = max(vec3(0.0), cdl);
        }

        // 5. Power (Gamma)
        if (u_power.r != 1.0 && cdl.r > 0.0) cdl.r = pow(cdl.r, u_power.r);
        if (u_power.g != 1.0 && cdl.g > 0.0) cdl.g = pow(cdl.g, u_power.g);
        if (u_power.b != 1.0 && cdl.b > 0.0) cdl.b = pow(cdl.b, u_power.b);
        cdl = clamp(cdl, 0.0, 1.0);

        // 6. Highlights & Shadows
        float avgLuma = (cdl.r + cdl.g + cdl.b) * 0.33333333;
        if (u_shadows != 0.0) {
            float sToe = clamp(1.0 - avgLuma * 1.6, 0.0, 1.0);
            float sCurve = sToe * sToe * (3.0 - 2.0 * sToe);
            cdl += u_shadows * 0.45 * sCurve * (1.0 - cdl * 0.4);
            cdl = max(vec3(0.0), cdl);
        }
        if (u_highlights != 0.0) {
            float hShoulder = clamp((avgLuma - 0.35) * 1.54, 0.0, 1.0);
            float hCurve = hShoulder * hShoulder * (3.0 - 2.0 * hShoulder);
            cdl -= u_highlights * 0.45 * hCurve * cdl;
            cdl = clamp(cdl, 0.0, 1.0);
        }

        // 7. Saturation
        if (u_saturation != 1.0 && u_viewMode != 2) {
            float lumaVal = 0.2126 * cdl.r + 0.7152 * cdl.g + 0.0722 * cdl.b;
            cdl = clamp(lumaVal + u_saturation * (cdl - lumaVal), 0.0, 1.0);
        }

        // 7.5 RGB & Master Color Curves Layer
        if (u_curveEnabled == 1 && u_viewMode != 1 && u_viewMode != 2) {
            vec3 curved;
            curved.r = texture(u_curveTexture, vec2(cdl.r, 0.5)).r;
            curved.g = texture(u_curveTexture, vec2(cdl.g, 0.5)).g;
            curved.b = texture(u_curveTexture, vec2(cdl.b, 0.5)).b;
            curved.r = texture(u_curveTexture, vec2(curved.r, 0.5)).a;
            curved.g = texture(u_curveTexture, vec2(curved.g, 0.5)).a;
            curved.b = texture(u_curveTexture, vec2(curved.b, 0.5)).a;
            cdl = clamp(curved, 0.0, 1.0);
        }

        // 8. Native Hardware 3D LUT (Zero-cost Hardware Trilinear Sampling in Silicon)
        if (u_lutEnabled == 1 && u_viewMode != 1 && u_viewMode != 2) {
            vec3 lutCol = texture(u_lut3D, cdl).rgb;
            cdl = mix(cdl, lutCol, u_lutMix);
            cdl = clamp(cdl, 0.0, 1.0);
        }
    }

    float luma = 0.2126 * cdl.r + 0.7152 * cdl.g + 0.0722 * cdl.b;

    if (u_viewMode == 2) {
        float lin = decodeLog(luma, u_logFormat);
        float ev = (lin <= 0.00001) ? -12.0 : (log2(lin / 0.18));
        vec3 fc = getFalseColor(ev);
        fragColor = vec4(fc, 1.0);
    } else if (u_viewMode == 3) {
        if (luma >= u_zebraMin && luma <= u_zebraMax && luma > 0.02) {
            float stripe = sin((gl_FragCoord.x + gl_FragCoord.y) * 0.45);
            fragColor = (stripe > 0.0) ? vec4(1.0, 1.0, 1.0, 1.0) : vec4(0.0, 0.0, 0.0, 1.0);
        } else {
            fragColor = vec4(cdl * 0.85, 1.0);
        }
    } else if (u_viewMode == 4) {
        fragColor = vec4(cdl.b, cdl.b, cdl.b, 1.0);
    } else if (u_viewMode == 5) {
        fragColor = vec4(luma, luma, luma, 1.0);
    } else {
        fragColor = vec4(cdl, 1.0);
    }
}
`;

const isValidScopeSource = (src) => {
  if (!src) return false;
  if (src.tagName === 'IMG') {
    return Boolean(src.naturalWidth > 0 && src.naturalHeight > 0);
  }
  if (src.tagName === 'VIDEO') {
    return Boolean(src.readyState >= 2 && src.videoWidth > 0 && src.videoHeight > 0);
  }
  if (src.tagName === 'CANVAS') {
    return Boolean(src.width > 0 && src.height > 0);
  }
  return true;
};

// ─── Real-Time Video Scopes Component (Vectorscope / Waveform / RGB Parade / Histogram) ───
function VideoScopes({ renderSource, fallbackSource, canvasElement, isLiveMode, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, bypass, triggerKey, clip, isPlaying, videoElement, useNativeEngine, updateScopesRef, isScrubbingRef, isDeckLinkActive = false }) {
  const [scopeMode, setScopeMode] = useState('waveform');
  const [scopeZoom, setScopeZoom] = useState(1); // 1 | 2 | 4 (for Vectorscope)
  const [isExpanded, setIsExpanded] = useState(false); // false (140px) | true (260px)
  const [isFloating, setIsFloating] = useState(false); // floating detached window
  const [isExtMonitorOpen, setIsExtMonitorOpen] = useState(false); // external OS window on 2nd monitor
  const isExtMonitorOpenRef = useRef(false);
  const [floatSize, setFloatSize]   = useState({ w: 400, h: 400 }); // float window canvas size
  const [floatPos, setFloatPos]     = useState({ x: null, y: null }); // null = auto-center on first open
  const scopeCanvasRef  = useRef(null);
  const sampleCanvasRef = useRef(null);
  const floatDragRef    = useRef(null); // { startX, startY, origX, origY }
  const floatResizeRef  = useRef(null); // resize drag
  const floatWindowRef  = useRef(null);
  const scopesChannelRef = useRef(null);
  const scopesSocketRef  = useRef(null);
  const lastScopeBroadcastRef = useRef(0);
  const drawRef = useRef(null);
  const gradedRRef = useRef(null);
  const gradedGRef = useRef(null);
  const gradedBRef = useRef(null);

  useEffect(() => {
    isExtMonitorOpenRef.current = isExtMonitorOpen;
  }, [isExtMonitorOpen]);

  // Sync external window closed event (e.g. from Mac traffic light close button)
  useEffect(() => {
    const handleExtClosed = () => {
      setIsExtMonitorOpen(false);
      isExtMonitorOpenRef.current = false;
    };
    window.addEventListener('scopes_external_closed', handleExtClosed);
    return () => window.removeEventListener('scopes_external_closed', handleExtClosed);
  }, []);

  // Initialize WebSocket & BroadcastChannel for 2nd monitor window
  useEffect(() => {
    try {
      scopesChannelRef.current = new BroadcastChannel('loaderflow_scopes_channel');
    } catch (e) {
      scopesChannelRef.current = null;
    }

    let ws = null;
    let reconnectTimer = null;
    let isUnmounted = false;

    const connectWs = () => {
      if (isUnmounted) return;
      try {
        const wsHost = (window.location.hostname === 'localhost' || window.location.hostname.includes('localhost') || !window.location.hostname) ? '127.0.0.1' : window.location.hostname;
        const port = '8000';
        ws = new WebSocket(`ws://${wsHost}:${port}/ws/scopes`);
        scopesSocketRef.current = ws;
        ws.onopen = () => {
          console.log('[QuickCDL] Connected to /ws/scopes WebSocket hub');
          if (drawRef.current) drawRef.current();
        };
        ws.onclose = () => {
          scopesSocketRef.current = null;
          if (!isUnmounted) {
            reconnectTimer = setTimeout(connectWs, 2000);
          }
        };
        ws.onerror = () => {
          try { ws.close(); } catch (e) {}
        };
      } catch (e) {
        if (!isUnmounted) {
          reconnectTimer = setTimeout(connectWs, 2000);
        }
      }
    };
    connectWs();

    return () => {
      isUnmounted = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (scopesChannelRef.current) {
        scopesChannelRef.current.close();
        scopesChannelRef.current = null;
      }
      if (scopesSocketRef.current) {
        try { scopesSocketRef.current.close(); } catch (e) {}
        scopesSocketRef.current = null;
      }
      try {
        appShell.close_scopes_external();
      } catch (e) {}
    };
  }, []);

  const toggleExternalMonitor = () => {
    if (isExtMonitorOpen) {
      appShell.close_scopes_external();
      setIsExtMonitorOpen(false);
      isExtMonitorOpenRef.current = false;
    } else {
      appShell.open_scopes_external();
      setIsExtMonitorOpen(true);
      isExtMonitorOpenRef.current = true;
      setTimeout(() => { if (drawRef.current) drawRef.current(); }, 50);
      setTimeout(() => { if (drawRef.current) drawRef.current(); }, 250);
      setTimeout(() => { if (drawRef.current) drawRef.current(); }, 600);
    }
  };

  // Centre float window on first open
  const openFloat = () => {
    if (floatPos.x === null) {
      const cx = Math.round((window.innerWidth  - floatSize.w - 24) / 2);
      const cy = Math.round((window.innerHeight - floatSize.h - 40) / 2);
      setFloatPos({ x: Math.max(8, cx), y: Math.max(8, cy) });
    }
    setIsFloating(true);
  };

  // Drag title-bar
  const onTitleMouseDown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const el = floatWindowRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    floatDragRef.current = { startX: e.clientX, startY: e.clientY, origX: rect.left, origY: rect.top };
    const onMove = (ev) => {
      const d = floatDragRef.current;
      if (!d) return;
      const nx = Math.max(0, Math.min(window.innerWidth  - 80, d.origX + ev.clientX - d.startX));
      const ny = Math.max(0, Math.min(window.innerHeight - 40, d.origY + ev.clientY - d.startY));
      setFloatPos({ x: nx, y: ny });
    };
    const onUp = () => {
      floatDragRef.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  // Resize handle (bottom-right corner)
  const onResizeMouseDown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const startX = e.clientX, startY = e.clientY;
    const origW = floatSize.w, origH = floatSize.h;
    const onMove = (ev) => {
      const nw = Math.max(220, origW + ev.clientX - startX);
      const nh = Math.max(220, origH + ev.clientY - startY);
      setFloatSize({ w: nw, h: nh });
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  useEffect(() => {
    let animId = null;
    let isDisposed = false;

    let lastDrawTime = 0;
    let isDrawing = false;
    const renderLoop = async () => {
      if (isDisposed) return;

      const now = performance.now();
      // When user is actively dragging the playhead, throttle scopes to ~100ms instead of full freeze
      if (isScrubbingRef && isScrubbingRef.current) {
        if (now - lastDrawTime < 100) {
          animId = requestAnimationFrame(renderLoop);
          return;
        }
      }
      // Decoupled presentation:
      // Active playback: ~80ms (12 FPS) for smooth visual response with <0.1ms overhead
      // Paused / grading / scrubbing: 33ms (30 FPS) for crisp, instantaneous response
      const isActivelyPlaying = Boolean(
        isPlaying ||
        isLiveMode ||
        (videoElement && !videoElement.paused && !videoElement.ended) ||
        (useNativeEngine && isPlaying)
      );
      const scopeInterval = isActivelyPlaying ? 80 : 33;
      if (now - lastDrawTime >= scopeInterval && !isDrawing) {
        lastDrawTime = now;
        isDrawing = true;
        try {
          await draw();
        } catch (_) {
        } finally {
          isDrawing = false;
        }
      }

      animId = requestAnimationFrame(renderLoop);
    };

    const draw = async () => {
      const isActivelyPlaying = Boolean(
        isPlaying ||
        isLiveMode ||
        (videoElement && !videoElement.paused && !videoElement.ended) ||
        (useNativeEngine && isPlaying)
      );
      const isPlayingVideo = isActivelyPlaying;
      // Lightweight during active Playback (48x27), Full-Resolution during Still / Pause / Scrubbing (240x135)
      const sW = isActivelyPlaying ? 48 : 240;
      const sH = isActivelyPlaying ? 27 : 135;
      const w = sW;
      const h = sH;
      const len = w * h;

      if (!gradedRRef.current || gradedRRef.current.length !== len) {
        gradedRRef.current = new Float32Array(len);
        gradedGRef.current = new Float32Array(len);
        gradedBRef.current = new Float32Array(len);
      }
      const gradedR = gradedRRef.current;
      const gradedG = gradedGRef.current;
      const gradedB = gradedBRef.current;

      let hasFrameData = false;

      // 1. Hardware Native Viewport Pipeline (Pull decoded Metal frame from IOSurface shared memory)
      if (useNativeEngine && isTauri()) {
        try {
          const nativeData = await getActiveTelemetryFrame(sW, sH);
          if (nativeData && nativeData.rgb && Array.isArray(nativeData.rgb) && nativeData.rgb.length === len * 3) {
            const rgb = nativeData.rgb;
            for (let i = 0; i < len; i++) {
              gradedR[i] = rgb[i * 3] / 255.0;
              gradedG[i] = rgb[i * 3 + 1] / 255.0;
              gradedB[i] = rgb[i * 3 + 2] / 255.0;
            }
            hasFrameData = true;
          }
        } catch (_) {}
      }

      // 2. WebGL / Canvas / Video / Image Fallback Pipeline
      if (!hasFrameData) {
        let source = null;
        if (canvasElement && isValidScopeSource(canvasElement)) {
          source = canvasElement;
        } else if (videoElement && isValidScopeSource(videoElement)) {
          source = videoElement;
        } else if (renderSource && isValidScopeSource(renderSource)) {
          source = renderSource;
        } else if (fallbackSource && isValidScopeSource(fallbackSource)) {
          source = fallbackSource;
        }
        if (!source) return;

        let sampleCanvas = sampleCanvasRef.current;
        if (!sampleCanvas) {
          sampleCanvas = document.createElement('canvas');
          sampleCanvas.width = sW;
          sampleCanvas.height = sH;
          sampleCanvasRef.current = sampleCanvas;
        } else if (sampleCanvas.width !== sW || sampleCanvas.height !== sH) {
          sampleCanvas.width = sW;
          sampleCanvas.height = sH;
        }

        const sCtx = sampleCanvas.getContext('2d', { willReadFrequently: true });
        if (!sCtx) return;
        let imgData = null;
        try {
          sCtx.drawImage(source, 0, 0, sW, sH);
          imgData = sCtx.getImageData(0, 0, sW, sH);
        } catch (e) {
          if (fallbackSource && fallbackSource !== source && isValidScopeSource(fallbackSource)) {
            try {
              sCtx.drawImage(fallbackSource, 0, 0, sW, sH);
              imgData = sCtx.getImageData(0, 0, sW, sH);
            } catch (err2) {}
          }
        }
        if (!imgData) return;
        let data = imgData.data;

        // Resilience check: if WebGL canvas is sampled before initial frame is rendered, fall back to video/image
        let hasNonZero = false;
        if (data[0] !== 0 || data[1] !== 0 || data[2] !== 0 || data[len * 2] !== 0) {
          hasNonZero = true;
        } else {
          for (let k = 0; k < Math.min(len * 4, 160); k += 4) {
            if (data[k] !== 0 || data[k + 1] !== 0 || data[k + 2] !== 0) {
              hasNonZero = true;
              break;
            }
          }
        }

        let isPostGradedCanvas = (source && source.tagName === 'CANVAS');

        if (!hasNonZero && (videoElement || renderSource || fallbackSource)) {
          const altSource = (videoElement && isValidScopeSource(videoElement)) ? videoElement
            : (renderSource && isValidScopeSource(renderSource)) ? renderSource
            : (fallbackSource && isValidScopeSource(fallbackSource)) ? fallbackSource : null;
          if (altSource && altSource !== source) {
            try {
              sCtx.drawImage(altSource, 0, 0, sW, sH);
              const altData = sCtx.getImageData(0, 0, sW, sH);
              if (altData) {
                imgData = altData;
                data = altData.data;
                isPostGradedCanvas = (altSource.tagName === 'CANVAS');
              }
            } catch (_) {}
          }
        }

        for (let i = 0; i < len; i++) {
          let r = data[i * 4] / 255.0;
          let g = data[i * 4 + 1] / 255.0;
          let b = data[i * 4 + 2] / 255.0;

          // Only perform CPU math approximation if source was NOT the WebGL post-grade canvas
          if (!isPostGradedCanvas && !bypass) {
            if (temperature !== 0 || tint !== 0) {
              r *= (1.0 + temperature * 0.4 + tint * 0.2);
              g *= (1.0 - tint * 0.4);
              b *= (1.0 - temperature * 0.4 + tint * 0.2);
              r = Math.max(0, Math.min(1, r));
              g = Math.max(0, Math.min(1, g));
              b = Math.max(0, Math.min(1, b));
            }

            if (exposure !== 0) {
              const expMult = Math.pow(2.0, exposure);
              r *= expMult;
              g *= expMult;
              b *= expMult;
            }

            r = Math.max(0, r * slope[0] + offset[0]);
            g = Math.max(0, g * slope[1] + offset[1]);
            b = Math.max(0, b * slope[2] + offset[2]);

            if (contrast !== 1.0) {
              r = Math.max(0, (r - pivot) * contrast + pivot);
              g = Math.max(0, (g - pivot) * contrast + pivot);
              b = Math.max(0, (g - pivot) * contrast + pivot);
            }

            if (power[0] !== 1.0 && r > 0) r = Math.pow(r, power[0]);
            if (power[1] !== 1.0 && g > 0) g = Math.pow(g, power[1]);
            if (power[2] !== 1.0 && b > 0) b = Math.pow(b, power[2]);

            const avgLuma = (r + g + b) / 3.0;
            if (shadows !== 0) {
              const sToe = Math.max(0, Math.min(1, 1.0 - avgLuma * 1.6));
              const sCurve = sToe * sToe * (3.0 - 2.0 * sToe);
              const sAdj = shadows * 0.45 * sCurve;
              r += sAdj * (1.0 - r * 0.4);
              g += sAdj * (1.0 - g * 0.4);
              b += sAdj * (1.0 - b * 0.4);
            }
            if (highlights !== 0) {
              const hShoulder = Math.max(0, Math.min(1, (avgLuma - 0.35) * 1.54));
              const hCurve = hShoulder * hShoulder * (3.0 - 2.0 * hShoulder);
              const hAdj = highlights * 0.45 * hCurve;
              r -= hAdj * r;
              g -= hAdj * g;
              b -= hAdj * b;
            }

            r = Math.max(0, Math.min(1, r));
            g = Math.max(0, Math.min(1, g));
            b = Math.max(0, Math.min(1, b));

            if (saturation !== 1.0) {
              const luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
              r = Math.max(0, Math.min(1, luma + saturation * (r - luma)));
              g = Math.max(0, Math.min(1, luma + saturation * (g - luma)));
              b = Math.max(0, Math.min(1, luma + saturation * (b - luma)));
            }
          }

          gradedR[i] = r;
          gradedG[i] = g;
          gradedB[i] = b;
        }
      }

      // Broadcast frame data to external monitor scopes window via BroadcastChannel & WebSocket
      const shouldBroadcast = Boolean(isExtMonitorOpenRef.current || (scopesSocketRef.current && scopesSocketRef.current.readyState === WebSocket.OPEN));
      if (shouldBroadcast) {
        const now = performance.now();
        if (now - lastScopeBroadcastRef.current >= 40) {
          lastScopeBroadcastRef.current = now;

          const isHalf = isActivelyPlaying;
          const sourceLabel = isDeckLinkActive ? 'SDI_HARDWARE' : (useNativeEngine ? 'GPU_METAL' : 'GPU_WEBGL');

          // 1. BroadcastChannel (Ultra-fast structured clone with TypedArray, < 0.05ms overhead)
          if (scopesChannelRef.current) {
            try {
              scopesChannelRef.current.postMessage({
                type: 'FRAME_DATA',
                source: sourceLabel,
                isDeckLink: Boolean(isDeckLinkActive),
                isHalfRes: isHalf,
                clipName: clip?.name || '',
                timecode: clip?.start_tc || '',
                resolution: clip?.resolution || '',
                width: w,
                height: h,
                r: gradedR,
                g: gradedG,
                b: gradedB
              });
            } catch (err) {}
          }

          // 2. WebSocket (Compact binary RGB stream via Base64 for 2nd monitor window)
          if (scopesSocketRef.current && scopesSocketRef.current.readyState === WebSocket.OPEN) {
            try {
              const rgbBytes = new Uint8Array(len * 3);
              for (let i = 0; i < len; i++) {
                rgbBytes[i * 3]     = Math.min(255, Math.max(0, (gradedR[i] * 255) | 0));
                rgbBytes[i * 3 + 1] = Math.min(255, Math.max(0, (gradedG[i] * 255) | 0));
                rgbBytes[i * 3 + 2] = Math.min(255, Math.max(0, (gradedB[i] * 255) | 0));
              }
              let binStr = '';
              const chunk = 8192;
              for (let i = 0; i < rgbBytes.length; i += chunk) {
                binStr += String.fromCharCode.apply(null, rgbBytes.subarray(i, i + chunk));
              }
              scopesSocketRef.current.send(JSON.stringify({
                type: 'FRAME_DATA_COMPACT',
                source: sourceLabel,
                isDeckLink: Boolean(isDeckLinkActive),
                isHalfRes: isHalf,
                clipName: clip?.name || '',
                timecode: clip?.start_tc || '',
                resolution: clip?.resolution || '',
                width: w,
                height: h,
                raw: btoa(binStr)
              }));
            } catch (err) {}
          }
        }
      }

      const canvas = scopeCanvasRef.current;
      if (!canvas) return;
    const ctx = canvas.getContext('2d', { desynchronized: false }) || canvas.getContext('2d');
    const cW = canvas.width;
    const cH = canvas.height;

    ctx.fillStyle = '#06080c';
    ctx.fillRect(0, 0, cW, cH);

    if (scopeMode === 'waveform') {
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      [0, 0.2, 0.4, 0.6, 0.7, 0.8, 1.0].forEach(ire => {
        const y = cH - 10 - ire * (cH - 20);
        ctx.beginPath();
        ctx.moveTo(30, y);
        ctx.lineTo(cW - 10, y);
        ctx.stroke();
      });

      ctx.fillStyle = '#64748b';
      ctx.font = '8px monospace';
      ctx.fillText('100', 6, cH - 10 - 1.0 * (cH - 20) + 3);
      ctx.fillText(' 70', 6, cH - 10 - 0.7 * (cH - 20) + 3);
      ctx.fillText(' 40', 6, cH - 10 - 0.4 * (cH - 20) + 3);
      ctx.fillText('  0', 6, cH - 10 - 0.0 * (cH - 20) + 3);

      ctx.fillStyle = 'rgba(56, 189, 248, 0.4)';
      const plotW = cW - 40;
      const xStep = isPlayingVideo ? 2 : 1;
      const yStep = isPlayingVideo ? 2 : 1;
      const dotW = Math.max(1.5, (plotW / (w / xStep)) * 1.15);
      for (let x = 0; x < w; x += xStep) {
        const screenX = 30 + (x / w) * plotW;
        for (let y = 0; y < h; y += yStep) {
          const idx = y * w + x;
          const luma = 0.2126 * gradedR[idx] + 0.7152 * gradedG[idx] + 0.0722 * gradedB[idx];
          const screenY = cH - 10 - Math.max(0, Math.min(1, luma)) * (cH - 20);
          ctx.fillRect(screenX, screenY, dotW, isExpanded ? 2.0 : 1.5);
        }
      }
    } else if (scopeMode === 'parade') {
      const colW = (cW - 30) / 3;
      const xStep = isPlayingVideo ? 2 : 1;
      const yStep = isPlayingVideo ? 2 : 1;
      const paradeDotW = Math.max(1.2, ((colW - 8) / (w / xStep)) * 1.15);

      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      [0, 0.5, 1.0].forEach(ire => {
        const y = cH - 10 - ire * (cH - 20);
        ctx.beginPath();
        ctx.moveTo(10, y);
        ctx.lineTo(cW - 10, y);
        ctx.stroke();
      });

      ctx.strokeStyle = 'rgba(255,255,255,0.15)';
      [1, 2].forEach(colIdx => {
        ctx.beginPath();
        ctx.moveTo(10 + colIdx * colW, 4);
        ctx.lineTo(10 + colIdx * colW, cH - 4);
        ctx.stroke();
      });

      ctx.font = 'bold 9px monospace';
      ctx.fillStyle = '#f87171';
      ctx.fillText('RED', 10 + colW * 0.4, 14);
      ctx.fillStyle = '#4ade80';
      ctx.fillText('GREEN', 10 + colW * 1.35, 14);
      ctx.fillStyle = '#60a5fa';
      ctx.fillText('BLUE', 10 + colW * 2.4, 14);

      for (let x = 0; x < w; x += xStep) {
        for (let y = 0; y < h; y += yStep) {
          const idx = y * w + x;

          ctx.fillStyle = 'rgba(248, 113, 113, 0.4)';
          const rx = 10 + (x / w) * (colW - 8);
          const ry = cH - 10 - Math.max(0, Math.min(1, gradedR[idx])) * (cH - 24);
          ctx.fillRect(rx, ry, paradeDotW, isExpanded ? 1.8 : 1.4);

          ctx.fillStyle = 'rgba(74, 222, 128, 0.4)';
          const gx = 10 + colW + (x / w) * (colW - 8);
          const gy = cH - 10 - Math.max(0, Math.min(1, gradedG[idx])) * (cH - 24);
          ctx.fillRect(gx, gy, paradeDotW, isExpanded ? 1.8 : 1.4);

          ctx.fillStyle = 'rgba(96, 165, 250, 0.4)';
          const bx = 10 + colW * 2 + (x / w) * (colW - 8);
          const by = cH - 10 - Math.max(0, Math.min(1, gradedB[idx])) * (cH - 24);
          ctx.fillRect(bx, by, paradeDotW, isExpanded ? 1.8 : 1.4);
        }
      }
    } else if (scopeMode === 'vectorscope') {
      const cX = cW / 2;
      const cY = cH / 2;
      const baseRadius = Math.min(cW, cH) * 0.44;
      const radius = baseRadius * scopeZoom;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, cW, cH);
      ctx.clip();

      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      ctx.lineWidth = 1;
      [0.25, 0.5, 0.75, 1.0].forEach(rRatio => {
        ctx.beginPath();
        ctx.arc(cX, cY, radius * rRatio, 0, Math.PI * 2);
        ctx.stroke();
      });

      ctx.beginPath();
      ctx.moveTo(cX - radius, cY); ctx.lineTo(cX + radius, cY);
      ctx.moveTo(cX, cY - radius); ctx.lineTo(cX, cY + radius);
      ctx.stroke();

      const skinAngle = 123 * (Math.PI / 180);
      ctx.strokeStyle = 'rgba(245, 158, 11, 0.6)';
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(cX, cY);
      ctx.lineTo(cX - Math.cos(skinAngle - Math.PI/2) * radius, cY - Math.sin(skinAngle - Math.PI/2) * radius);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = '#f59e0b';
      ctx.font = 'bold 8px monospace';
      const skinLabelX = cX - Math.cos(skinAngle - Math.PI/2) * radius * 0.7;
      const skinLabelY = cY - Math.sin(skinAngle - Math.PI/2) * radius * 0.7;
      if (skinLabelX >= 5 && skinLabelX <= cW - 25 && skinLabelY >= 10 && skinLabelY <= cH - 5) {
        ctx.fillText('SKIN', skinLabelX, skinLabelY);
      }

      const targets = [
        { name: 'R',  angle: 104, col: '#f87171' },
        { name: 'Mg', angle: 61,  col: '#ec4899' },
        { name: 'B',  angle: 347, col: '#60a5fa' },
        { name: 'Cy', angle: 284, col: '#06b6d4' },
        { name: 'G',  angle: 241, col: '#4ade80' },
        { name: 'Yl', angle: 167, col: '#facc15' },
      ];

      targets.forEach(t => {
        const aRad = t.angle * (Math.PI / 180);
        const tx = cX + Math.cos(aRad) * (radius * 0.75);
        const ty = cY - Math.sin(aRad) * (radius * 0.75);

        if (tx >= 6 && tx <= cW - 6 && ty >= 6 && ty <= cH - 6) {
          ctx.strokeStyle = t.col;
          ctx.strokeRect(tx - 3, ty - 3, 6, 6);
          ctx.fillStyle = t.col;
          ctx.fillText(t.name, tx + 5, ty + 3);
        }
      });

      for (let i = 0; i < len; i += 2) {
        const r = gradedR[i];
        const g = gradedG[i];
        const b = gradedB[i];

        const u = -0.14713 * r - 0.28886 * g + 0.436 * b;
        const v =  0.615   * r - 0.51499 * g - 0.10001 * b;

        const px = cX + u * radius * 3.6;
        const py = cY - v * radius * 3.6;

        if (px >= 0 && px < cW && py >= 0 && py < cH) {
          ctx.fillStyle = `rgba(${Math.round(r*255)}, ${Math.round(g*255)}, ${Math.round(b*255)}, 0.45)`;
          ctx.fillRect(px, py, isExpanded ? 1.8 : 1.2, isExpanded ? 1.8 : 1.2);
        }
      }

      if (scopeZoom > 1) {
        ctx.fillStyle = '#38bdf8';
        ctx.font = 'bold 8px monospace';
        ctx.fillText(`ZOOM: ${scopeZoom}X`, 8, 14);
      }

      ctx.restore();
    } else if (scopeMode === 'histogram') {
      const binsR = new Uint32Array(128);
      const binsG = new Uint32Array(128);
      const binsB = new Uint32Array(128);

      for (let i = 0; i < len; i++) {
        binsR[Math.min(127, Math.floor(gradedR[i] * 128))]++;
        binsG[Math.min(127, Math.floor(gradedG[i] * 128))]++;
        binsB[Math.min(127, Math.floor(gradedB[i] * 128))]++;
      }

      let maxCount = 1;
      for (let i = 0; i < 128; i++) {
        maxCount = Math.max(maxCount, binsR[i], binsG[i], binsB[i]);
      }

      const stepX = (cW - 20) / 128;
      const plotH = cH - 24;

      const drawHistChannel = (bins, strokeStyle) => {
        ctx.strokeStyle = strokeStyle;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (let i = 0; i < 128; i++) {
          const x = 10 + i * stepX;
          const y = cH - 10 - (bins[i] / maxCount) * plotH;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      };

      drawHistChannel(binsR, 'rgba(248, 113, 113, 0.85)');
      drawHistChannel(binsG, 'rgba(74, 222, 128, 0.85)');
      drawHistChannel(binsB, 'rgba(96, 165, 250, 0.85)');

      ctx.fillStyle = '#64748b';
      ctx.font = '8px monospace';
      ctx.fillText('0 (Black)', 10, cH - 2);
      ctx.fillText('128 (Mid)', cW / 2 - 18, cH - 2);
      ctx.fillText('255 (White)', cW - 55, cH - 2);
    }
    }; // end draw()

    drawRef.current = draw;
    if (updateScopesRef) {
      updateScopesRef.current = draw;
    }

    // Explicit repaint kick immediately on mount or dependency update (pause, seek, grading, etc.)
    draw();

    animId = requestAnimationFrame(renderLoop);
    return () => {
      isDisposed = true;
      if (animId) cancelAnimationFrame(animId);
    };
  }, [renderSource, fallbackSource, canvasElement, isLiveMode, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, bypass, scopeMode, scopeZoom, isExpanded, isFloating, floatSize, triggerKey, isPlaying, isExtMonitorOpen, clip, useNativeEngine, updateScopesRef, isDeckLinkActive]);

  // ─── Canvas height: float uses floatSize, else compact/expanded ───
  const effectiveH = isFloating ? floatSize.h : (isExpanded ? 260 : 140);
  const effectiveW = isFloating ? floatSize.w : 380;

  // ─── Shared toolbar content ───
  const toolbarJSX = (
    <div style={{ display: 'flex', gap: '3px', background: '#0c0f14', padding: '2px', borderRadius: '4px', border: '1px solid var(--border-color)', alignItems: 'center', flexWrap: 'wrap' }}>
      {[
        { id: 'waveform',    label: '📈 Wave' },
        { id: 'parade',      label: '🚦 Parade' },
        { id: 'vectorscope', label: '🎯 Vector' },
        { id: 'histogram',   label: '📊 Hist' },
      ].map(tab => (
        <button
          key={tab.id}
          onClick={() => setScopeMode(tab.id)}
          style={{
            padding: '2px 6px',
            fontSize: '0.65rem',
            fontWeight: 700,
            borderRadius: '3px',
            border: 'none',
            cursor: 'pointer',
            background: scopeMode === tab.id ? '#38bdf8' : 'transparent',
            color: scopeMode === tab.id ? '#000' : 'var(--text-muted)'
          }}
        >
          {tab.label}
        </button>
      ))}

      {/* Vectorscope Zoom Toggle (1x, 2x, 4x) */}
      {scopeMode === 'vectorscope' && (
        <button
          onClick={() => setScopeZoom(prev => prev === 1 ? 2 : prev === 2 ? 4 : 1)}
          style={{
            marginLeft: '4px',
            padding: '2px 6px',
            fontSize: '0.65rem',
            fontWeight: 800,
            borderRadius: '3px',
            border: '1px solid #38bdf8',
            background: scopeZoom > 1 ? 'rgba(56, 189, 248, 0.25)' : 'transparent',
            color: scopeZoom > 1 ? '#38bdf8' : 'var(--text-muted)',
            cursor: 'pointer'
          }}
          title="Toggle Vectorscope Zoom (1x, 2x, 4x)"
        >
          🔍 {scopeZoom}x
        </button>
      )}

      {/* Expand / Compact (only in docked mode) */}
      {!isFloating && (
        <button
          onClick={() => setIsExpanded(prev => !prev)}
          style={{
            marginLeft: '2px',
            padding: '2px 6px',
            fontSize: '0.65rem',
            fontWeight: 800,
            borderRadius: '3px',
            border: isExpanded ? '1px solid #f59e0b' : '1px solid #334155',
            background: isExpanded ? 'rgba(245, 158, 11, 0.2)' : 'transparent',
            color: isExpanded ? '#fbbf24' : 'var(--text-muted)',
            cursor: 'pointer'
          }}
          title={isExpanded ? 'Switch to Compact Scope (140px)' : 'Expand Scope to Large View (260px)'}
        >
          {isExpanded ? '⤡ Compact' : '⤢ Expand'}
        </button>
      )}

      {/* Pop-out / Dock button */}
      <button
        onClick={() => isFloating ? setIsFloating(false) : openFloat()}
        style={{
          marginLeft: '2px',
          padding: '2px 6px',
          fontSize: '0.65rem',
          fontWeight: 800,
          borderRadius: '3px',
          border: isFloating ? '1px solid #a78bfa' : '1px solid #334155',
          background: isFloating ? 'rgba(167, 139, 250, 0.2)' : 'transparent',
          color: isFloating ? '#a78bfa' : 'var(--text-muted)',
          cursor: 'pointer'
        }}
        title={isFloating ? 'Dock scope back (F)' : 'Pop out as floating window (F)'}
      >
        {isFloating ? '📌 Dock' : '⧉ Float'}
      </button>

      {/* External 2nd Monitor Pop-out Button */}
      <button
        onClick={toggleExternalMonitor}
        style={{
          marginLeft: '2px',
          padding: '2px 6px',
          fontSize: '0.65rem',
          fontWeight: 800,
          borderRadius: '3px',
          border: isExtMonitorOpen ? '1px solid #22c55e' : '1px solid #334155',
          background: isExtMonitorOpen ? 'rgba(34, 197, 94, 0.25)' : 'transparent',
          color: isExtMonitorOpen ? '#22c55e' : 'var(--text-muted)',
          cursor: 'pointer'
        }}
        title="Open Scopes in dedicated window on 2nd / External Monitor"
      >
        {isExtMonitorOpen ? '🖥️ 2nd Screen ON' : '🖥️ 2nd Screen'}
      </button>
    </div>
  );

  const canvasJSX = (
    <canvas
      ref={scopeCanvasRef}
      width={effectiveW}
      height={effectiveH}
      style={{
        width: '100%',
        height: `${effectiveH}px`,
        background: '#06080c',
        borderRadius: '4px',
        border: '1px solid rgba(255,255,255,0.06)',
        display: 'block',
        willChange: 'transform',
        transform: 'translateZ(0)',
        transition: isFloating ? 'none' : 'height 0.2s ease'
      }}
    />
  );

  // ─── Floating window ───
  if (isFloating) {
    return (
      <>
        {/* Docked placeholder (shows label + toolbar only, no canvas) */}
        <div style={{
          background: 'var(--card-bg)',
          padding: '10px 12px',
          borderRadius: '8px',
          border: '1px dashed #334155',
          display: 'flex',
          flexDirection: 'column',
          gap: '8px',
          opacity: 0.6
        }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span style={{ fontSize: '0.7rem', fontWeight: 800, color: '#a78bfa', letterSpacing: '0.08em' }}>
              VIDEO SCOPES ⧉ FLOATING
            </span>
            {toolbarJSX}
          </div>
          <div style={{ textAlign: 'center', color: '#334155', fontSize: '0.68rem', padding: '12px 0', fontStyle: 'italic' }}>
            Scope floating — klik 📌 Dock untuk kembalikan
          </div>
        </div>

        {/* Floating window — rendered via portal-like fixed positioning */}
        <div
          ref={floatWindowRef}
          style={{
            position: 'fixed',
            left: `${floatPos.x}px`,
            top:  `${floatPos.y}px`,
            width: `${floatSize.w + 24}px`,
            zIndex: 99999,
            background: '#0c0f14',
            borderRadius: '10px',
            border: '1px solid #a78bfa',
            boxShadow: '0 8px 40px rgba(0,0,0,0.85), 0 0 0 1px rgba(167,139,250,0.2)',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            userSelect: 'none',
          }}
        >
          {/* Title bar — drag handle */}
          <div
            onMouseDown={onTitleMouseDown}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '6px 10px',
              background: '#161923',
              borderBottom: '1px solid #1e2433',
              cursor: 'grab',
              gap: '8px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ fontSize: '0.65rem', fontWeight: 800, color: '#a78bfa', letterSpacing: '0.1em' }}>⧉ VIDEO SCOPES</span>
              <span style={{ fontSize: '0.6rem', color: '#475569', fontWeight: 600 }}>— {scopeMode.toUpperCase()}</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
              {toolbarJSX}
              <button
                onMouseDown={e => e.stopPropagation()}
                onClick={() => setIsFloating(false)}
                style={{
                  marginLeft: '4px',
                  width: '18px', height: '18px',
                  borderRadius: '50%',
                  border: 'none',
                  background: '#ef4444',
                  color: '#fff',
                  fontSize: '0.6rem',
                  cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  fontWeight: 900,
                  lineHeight: 1,
                  flexShrink: 0,
                }}
                title="Dock scope (ESC)"
              >✕</button>
            </div>
          </div>

          {/* Canvas area */}
          <div style={{ padding: '8px', position: 'relative' }}>
            {canvasJSX}
            {/* Resize grip */}
            <div
              onMouseDown={onResizeMouseDown}
              style={{
                position: 'absolute',
                right: 2,
                bottom: 2,
                width: 16,
                height: 16,
                cursor: 'nwse-resize',
                opacity: 0.5,
                display: 'flex',
                alignItems: 'flex-end',
                justifyContent: 'flex-end',
                fontSize: '12px',
                color: '#a78bfa',
                userSelect: 'none',
              }}
            >⌟</div>
          </div>
        </div>
      </>
    );
  }

  // ─── External 2nd Monitor Mode (Docked placeholder, hides canvas from GUI) ───
  if (isExtMonitorOpen) {
    return (
      <div style={{
        background: 'var(--card-bg)',
        padding: '10px 12px',
        borderRadius: '8px',
        border: '1px dashed rgba(34, 197, 94, 0.4)',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <span style={{ fontSize: '0.7rem', fontWeight: 800, color: '#22c55e', letterSpacing: '0.08em', display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ display: 'inline-block', width: '7px', height: '7px', borderRadius: '50%', background: '#22c55e', boxShadow: '0 0 6px #22c55e' }}></span>
            VIDEO SCOPES 🖥️ 2ND SCREEN ACTIVE
          </span>
          {toolbarJSX}
        </div>
        <div style={{
          textAlign: 'center',
          color: '#94a3b8',
          fontSize: '0.68rem',
          padding: '10px 8px',
          background: 'rgba(34, 197, 94, 0.05)',
          borderRadius: '6px',
          border: '1px solid rgba(34, 197, 94, 0.15)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '6px'
        }}>
          <span>🖥️ Video Scopes Routed to Secondary Display</span>
        </div>
      </div>
    );
  }

  // ─── Docked (normal) mode ───
  return (
    <div style={{
      background: 'var(--card-bg)',
      padding: '10px 12px',
      borderRadius: '8px',
      border: '1px solid var(--border-color)',
      display: 'flex',
      flexDirection: 'column',
      gap: '8px'
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontSize: '0.7rem', fontWeight: 800, color: '#38bdf8', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
          VIDEO SCOPES
        </span>
        {toolbarJSX}
      </div>
      {canvasJSX}
    </div>
  );
}

// ─── Interactive 3-Way Color Wheel Component ───
function ColorWheel({ label, color, rgb, master, minMaster, maxMaster, stepMaster, onRGBChange, onMasterChange, onReset }) {
  const wheelRef = useRef(null);
  const isDragging = useRef(false);

  const r = rgb[0] - 1.0;
  const g = rgb[1] - 1.0;
  const b = rgb[2] - 1.0;

  const posX = Math.max(-1, Math.min(1, (g - r) * 1.8));
  const posY = Math.max(-1, Math.min(1, (b - (r + g) * 0.5) * 1.8));

  const handlePointerDown = (e) => {
    isDragging.current = true;
    updatePuckFromEvent(e);
    window.addEventListener('pointermove', updatePuckFromEvent);
    window.addEventListener('pointerup', handlePointerUp);
  };

  const handlePointerUp = () => {
    isDragging.current = false;
    window.removeEventListener('pointermove', updatePuckFromEvent);
    window.removeEventListener('pointerup', handlePointerUp);
  };

  const updatePuckFromEvent = (e) => {
    if (!wheelRef.current) return;
    const rect = wheelRef.current.getBoundingClientRect();
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    const radius = rect.width / 2;

    let dx = (e.clientX - centerX) / radius;
    let dy = (e.clientY - centerY) / radius;
    const dist = Math.sqrt(dx * dx + dy * dy);

    if (dist > 1.0) {
      dx /= dist;
      dy /= dist;
    }

    const intensity = Math.min(1.0, dist) * 0.35;
    const shiftR = -dx * 0.5 - dy * 0.5;
    const shiftG =  dx * 0.5 - dy * 0.5;
    const shiftB =  dy * 0.8;

    const baseMaster = (rgb[0] + rgb[1] + rgb[2]) / 3.0;
    const newR = Math.max(0, parseFloat((baseMaster + shiftR * intensity).toFixed(3)));
    const newG = Math.max(0, parseFloat((baseMaster + shiftG * intensity).toFixed(3)));
    const newB = Math.max(0, parseFloat((baseMaster + shiftB * intensity).toFixed(3)));

    onRGBChange([newR, newG, newB]);
  };

  return (
    <div style={{
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      background: 'var(--card-bg)',
      padding: '10px 8px',
      borderRadius: '8px',
      border: '1px solid var(--border-color)',
      flex: 1,
      minWidth: '100px'
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', marginBottom: '6px' }}>
        <span style={{ fontSize: '0.72rem', fontWeight: 800, color, letterSpacing: '0.05em', textTransform: 'uppercase' }}>
          {label}
        </span>
        <button
          onClick={onReset}
          style={{ fontSize: '0.65rem', background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', padding: 0 }}
          title="Reset this wheel to default"
        >
          ↺
        </button>
      </div>

      <div
        ref={wheelRef}
        onPointerDown={handlePointerDown}
        onDoubleClick={onReset}
        style={{
          width: '90px',
          height: '90px',
          borderRadius: '50%',
          background: 'radial-gradient(circle at center, #181d26 20%, transparent 68%), conic-gradient(from 90deg, #ff3b30, #ffcc00, #34c759, #00c7be, #007aff, #af52de, #ff2d55, #ff3b30)',
          position: 'relative',
          cursor: 'crosshair',
          border: '1px solid rgba(255,255,255,0.12)',
          boxShadow: 'inset 0 0 12px rgba(0,0,0,0.8), 0 4px 12px rgba(0,0,0,0.5)',
          marginBottom: '8px'
        }}
      >
        <div style={{ position: 'absolute', top: '50%', left: '15%', right: '15%', height: '1px', background: 'rgba(255,255,255,0.15)', pointerEvents: 'none' }} />
        <div style={{ position: 'absolute', left: '50%', top: '15%', bottom: '15%', width: '1px', background: 'rgba(255,255,255,0.15)', pointerEvents: 'none' }} />
        <div style={{ position: 'absolute', top: '50%', left: '50%', width: '4px', height: '4px', background: 'rgba(255,255,255,0.3)', borderRadius: '50%', transform: 'translate(-50%, -50%)', pointerEvents: 'none' }} />

        <div
          style={{
            position: 'absolute',
            top: `${50 + posY * 42}%`,
            left: `${50 + posX * 42}%`,
            width: '10px',
            height: '10px',
            borderRadius: '50%',
            background: color,
            border: '2px solid #ffffff',
            boxShadow: '0 0 6px rgba(0,0,0,0.9), 0 0 4px ' + color,
            transform: 'translate(-50%, -50%)',
            pointerEvents: 'none'
          }}
        />
      </div>

      <div style={{ width: '100%', marginTop: '2px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: '#64748b', marginBottom: '2px' }}>
          <span>Master</span>
          <span style={{ fontFamily: 'monospace', color: '#cbd5e1' }}>{Number(master).toFixed(2)}</span>
        </div>
        <input
          type="range"
          min={minMaster}
          max={maxMaster}
          step={stepMaster}
          value={master}
          onChange={e => onMasterChange(parseFloat(e.target.value))}
          style={{
            width: '100%',
            height: '4px',
            appearance: 'none',
            background: '#2b3342',
            borderRadius: '2px',
            cursor: 'pointer',
            outline: 'none',
            border: 'none'
          }}
        />
      </div>
    </div>
  );
}

function PrimarySlider({ label, value, min, max, step, defaultValue = 0, unit = '', color = 'var(--accent)', trackGradient = null, displayValue = null, onDisplayChange = null, onChange, onReset }) {
  const currentDisplay = displayValue !== null ? displayValue : value;
  const pct = Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100));
  const bgStyle = trackGradient 
    ? trackGradient
    : `linear-gradient(to right, ${color} 0%, ${color} ${pct}%, #2b3342 ${pct}%, #2b3342 100%)`;

  return (
    <div style={{ marginBottom: '8px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>
        <span style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: '4px' }}>
          {label}
          {value !== defaultValue && (
            <button
              onClick={onReset}
              style={{ fontSize: '9px', background: 'none', border: 'none', color: 'var(--accent)', cursor: 'pointer', padding: 0 }}
              title="Reset to default"
            >
              ↺
            </button>
          )}
        </span>
        <div style={{ display: 'flex', alignItems: 'center', gap: '2px' }}>
          <input
            type="number"
            min={displayValue !== null ? undefined : min}
            max={displayValue !== null ? undefined : max}
            step={displayValue !== null ? (unit === 'K' ? 50 : 1) : step}
            value={currentDisplay}
            onChange={e => {
              const v = parseFloat(e.target.value);
              if (!isNaN(v)) {
                if (onDisplayChange) {
                  onDisplayChange(v);
                } else {
                  onChange(v);
                }
              }
            }}
            style={{
              width: unit === 'K' ? '64px' : '56px',
              padding: '1px 4px',
              fontSize: '11px',
              fontFamily: 'monospace',
              textAlign: 'right',
              background: '#12151b',
              border: '1px solid #334155',
              borderRadius: '3px',
              color: '#f8fafc',
              outline: 'none'
            }}
          />
          {unit && <span style={{ fontSize: '10px', color: '#94a3b8', fontWeight: 600 }}>{unit}</span>}
        </div>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={e => onChange(parseFloat(e.target.value))}
        style={{
          width: '100%',
          height: '5px',
          appearance: 'none',
          background: bgStyle,
          borderRadius: '3px',
          cursor: 'pointer',
          outline: 'none',
          border: 'none'
        }}
      />
    </div>
  );
}

// ─── Interactive Hollywood Color Curve Editor Component ───

const DEFAULT_CURVES = {
  master: [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
  red:    [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
  green:  [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
  blue:   [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
};

function evaluateCurveSpline(val, points) {
  if (!points || points.length < 2) return Math.max(0, Math.min(1, val));
  const pts = [...points].sort((a, b) => a.x - b.x);
  if (val <= pts[0].x) return Math.max(0, Math.min(1, pts[0].y));
  if (val >= pts[pts.length - 1].x) return Math.max(0, Math.min(1, pts[pts.length - 1].y));

  const n = pts.length;
  if (n === 2) {
    const dx = pts[1].x - pts[0].x;
    if (dx <= 1e-6) return pts[0].y;
    const t = (val - pts[0].x) / dx;
    return Math.max(0, Math.min(1, pts[0].y + t * (pts[1].y - pts[0].y)));
  }

  // 1. Calculate step sizes (h) and chord slopes (d)
  const h = [];
  const d = [];
  for (let i = 0; i < n - 1; i++) {
    const dx = pts[i + 1].x - pts[i].x;
    h.push(dx);
    d.push(dx > 1e-6 ? (pts[i + 1].y - pts[i].y) / dx : 0.0);
  }

  // 2. Shape-preserving weighted harmonic tangents (Fritsch-Butland / PCHIP)
  const m = new Array(n).fill(0.0);
  m[0] = d[0];
  m[n - 1] = d[n - 2];

  for (let i = 1; i < n - 1; i++) {
    if (d[i - 1] * d[i] <= 0) {
      m[i] = 0.0;
    } else {
      const w1 = 2.0 * h[i] + h[i - 1];
      const w2 = h[i] + 2.0 * h[i - 1];
      m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);
    }
  }

  // 3. Fritsch-Carlson condition to eliminate any overshoot, loops, or spikes
  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(d[i]) < 1e-6) {
      m[i] = 0.0;
      m[i + 1] = 0.0;
    } else {
      let alpha = m[i] / d[i];
      let beta = m[i + 1] / d[i];
      if (alpha < 0) { m[i] = 0.0; alpha = 0.0; }
      if (beta < 0) { m[i + 1] = 0.0; beta = 0.0; }
      const sumSq = alpha * alpha + beta * beta;
      if (sumSq > 9.0) {
        const tau = 3.0 / Math.sqrt(sumSq);
        m[i] = tau * alpha * d[i];
        m[i + 1] = tau * beta * d[i];
      }
    }
  }

  // 4. Find active segment
  let idx = 0;
  for (let i = 0; i < n - 1; i++) {
    if (pts[i].x <= val && val <= pts[i + 1].x) {
      idx = i;
      break;
    }
  }

  const x0 = pts[idx].x, y0 = pts[idx].y;
  const x1 = pts[idx + 1].x, y1 = pts[idx + 1].y;
  const dx = h[idx];
  if (dx <= 1e-6) return Math.max(0, Math.min(1, y0));

  const t = (val - x0) / dx;
  const t2 = t * t;
  const t3 = t2 * t;

  const h00 = 2.0 * t3 - 3.0 * t2 + 1.0;
  const h10 = t3 - 2.0 * t2 + t;
  const h01 = -2.0 * t3 + 3.0 * t2;
  const h11 = t3 - t2;

  const outY = h00 * y0 + h10 * dx * m[idx] + h01 * y1 + h11 * dx * m[idx + 1];
  return Math.max(0, Math.min(1, outY));
}

function hasActiveCurves(curves) {
  if (!curves) return false;
  for (const ch of ['master', 'red', 'green', 'blue']) {
    const pts = curves[ch];
    if (pts && pts.length >= 2) {
      for (const p of pts) {
        if (Math.abs(p.x - p.y) > 1e-3) return true;
      }
    }
  }
  return false;
}

function buildSplineLUT(points) {
  const lut = new Float32Array(256);
  if (!points || points.length < 2) {
    for (let i = 0; i < 256; i++) lut[i] = i / 255.0;
    return lut;
  }
  const pts = [...points].sort((a, b) => a.x - b.x);
  const n = pts.length;
  if (n === 2) {
    const dx = pts[1].x - pts[0].x;
    const dy = pts[1].y - pts[0].y;
    for (let i = 0; i < 256; i++) {
      const x = i / 255.0;
      if (x <= pts[0].x) lut[i] = Math.max(0, Math.min(1, pts[0].y));
      else if (x >= pts[1].x) lut[i] = Math.max(0, Math.min(1, pts[1].y));
      else lut[i] = Math.max(0, Math.min(1, pts[0].y + ((x - pts[0].x) / dx) * dy));
    }
    return lut;
  }

  const h = new Float32Array(n - 1);
  const d = new Float32Array(n - 1);
  for (let i = 0; i < n - 1; i++) {
    const dx = pts[i + 1].x - pts[i].x;
    h[i] = dx;
    d[i] = dx > 1e-6 ? (pts[i + 1].y - pts[i].y) / dx : 0.0;
  }

  const m = new Float32Array(n);
  m[0] = d[0];
  m[n - 1] = d[n - 2];

  for (let i = 1; i < n - 1; i++) {
    if (d[i - 1] * d[i] <= 0) {
      m[i] = 0.0;
    } else {
      const w1 = 2.0 * h[i] + h[i - 1];
      const w2 = h[i] + 2.0 * h[i - 1];
      m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);
    }
  }

  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(d[i]) < 1e-6) {
      m[i] = 0.0;
      m[i + 1] = 0.0;
    } else {
      let alpha = m[i] / d[i];
      let beta = m[i + 1] / d[i];
      if (alpha < 0) { m[i] = 0.0; alpha = 0.0; }
      if (beta < 0) { m[i + 1] = 0.0; beta = 0.0; }
      const sumSq = alpha * alpha + beta * beta;
      if (sumSq > 9.0) {
        const tau = 3.0 / Math.sqrt(sumSq);
        m[i] = tau * alpha * d[i];
        m[i + 1] = tau * beta * d[i];
      }
    }
  }

  let seg = 0;
  for (let i = 0; i < 256; i++) {
    const x = i / 255.0;
    if (x <= pts[0].x) {
      lut[i] = Math.max(0, Math.min(1, pts[0].y));
      continue;
    }
    if (x >= pts[n - 1].x) {
      lut[i] = Math.max(0, Math.min(1, pts[n - 1].y));
      continue;
    }
    while (seg < n - 2 && x > pts[seg + 1].x) {
      seg++;
    }
    const x0 = pts[seg].x;
    const y0 = pts[seg].y;
    const y1 = pts[seg + 1].y;
    const dx = h[seg];
    if (dx <= 1e-6) {
      lut[i] = Math.max(0, Math.min(1, y0));
      continue;
    }
    const t = (x - x0) / dx;
    const t2 = t * t;
    const t3 = t2 * t;
    const h00 = 2.0 * t3 - 3.0 * t2 + 1.0;
    const h10 = t3 - 2.0 * t2 + t;
    const h01 = -2.0 * t3 + 3.0 * t2;
    const h11 = t3 - t2;
    lut[i] = Math.max(0, Math.min(1, h00 * y0 + h10 * dx * m[seg] + h01 * y1 + h11 * dx * m[seg + 1]));
  }
  return lut;
}

function ColorCurveEditor({ curves, onChange }) {
  const [activeChannel, setActiveChannel] = useState('master');
  const [draggingIdx, setDraggingIdx] = useState(null);
  const [hoveredIdx, setHoveredIdx] = useState(null);
  const [localDragPts, setLocalDragPts] = useState(null);
  const rafRef = useRef(null);
  const svgRef = useRef(null);
  // Use refs for values needed inside PointerMove closure to avoid stale state
  const draggingIdxRef = useRef(null);
  const localDragPtsRef = useRef(null);
  const activeChannelRef = useRef('master');
  activeChannelRef.current = activeChannel;
  const curvesPropRef = useRef(curves);
  curvesPropRef.current = curves;

  const channels = {
    master: { label: '⚪ Master (RGB)', color: '#f8fafc', glow: 'rgba(255,255,255,0.4)', bg: '#ffffff15' },
    red:    { label: '🔴 Red', color: '#ef4444', glow: 'rgba(239,68,68,0.5)', bg: '#ef444420' },
    green:  { label: '🟢 Green', color: '#22c55e', glow: 'rgba(34,197,94,0.5)', bg: '#22c55e20' },
    blue:   { label: '🔵 Blue', color: '#3b82f6', glow: 'rgba(59,130,246,0.5)', bg: '#3b82f620' }
  };

  const channelPts = curves?.[activeChannel] || DEFAULT_CURVES[activeChannel];
  const currentPts = (draggingIdx !== null && localDragPts) ? localDragPts : channelPts;

  const generatePath = useCallback((pts, samples = 50) => {
    let d = '';
    for (let i = 0; i <= samples; i++) {
      const xNorm = i / samples;
      const yNorm = evaluateCurveSpline(xNorm, pts);
      const svgX = xNorm * 100;
      const svgY = (1.0 - yNorm) * 100;
      d += (i === 0 ? `M ${svgX.toFixed(2)} ${svgY.toFixed(2)}` : ` L ${svgX.toFixed(2)} ${svgY.toFixed(2)}`);
    }
    return d;
  }, []);

  // Precompute ghost paths for inactive channels so they NEVER recalculate during drag!
  const activePathD = useMemo(() => generatePath(currentPts, 50), [currentPts, generatePath]);

  const ghostCurves = useMemo(() => {
    const list = [];
    for (const [chKey, chMeta] of Object.entries(channels)) {
      if (chKey === activeChannel) continue;
      const pts = curves?.[chKey] || DEFAULT_CURVES[chKey];
      list.push({
        chKey,
        color: chMeta.color,
        d: generatePath(pts, 36)
      });
    }
    return list;
  }, [curves, activeChannel, generatePath]);

  const handlePointerDown = (e, index) => {
    e.preventDefault();
    e.stopPropagation();
    const pts = curves?.[activeChannelRef.current] || DEFAULT_CURVES[activeChannelRef.current];
    draggingIdxRef.current = index;
    localDragPtsRef.current = pts;
    setDraggingIdx(index);
    setLocalDragPts(pts);
    setHoveredIdx(null); // Clear hover immediately — prevents ghost attraction during drag
    // Capture pointer on the SVG container so move events don't leak to other g elements
    if (svgRef.current && svgRef.current.setPointerCapture) {
      try { svgRef.current.setPointerCapture(e.pointerId); } catch (_) {}
    }
  };

  const handlePointerMove = (e) => {
    // Read from refs — NOT from state — to avoid stale closure values during drag
    const dIdx = draggingIdxRef.current;
    if (dIdx === null || !svgRef.current) return;
    const pts = localDragPtsRef.current;
    if (!pts) return;

    const rect = svgRef.current.getBoundingClientRect();
    const rawX = (e.clientX - rect.left) / rect.width;
    const rawY = 1.0 - ((e.clientY - rect.top) / rect.height);

    const clampedY = Math.max(0.0, Math.min(1.0, rawY));
    let clampedX = Math.max(0.0, Math.min(1.0, rawX));

    if (dIdx === 0) clampedX = 0.0;
    else if (dIdx === pts.length - 1) clampedX = 1.0;
    else {
      const minX = (pts[dIdx - 1]?.x ?? 0) + 0.03;
      const maxX = (pts[dIdx + 1]?.x ?? 1) - 0.03;
      clampedX = Math.max(minX, Math.min(maxX, clampedX));
    }

    const updatedPts = pts.map((p, idx) => {
      if (idx === dIdx) {
        return { x: parseFloat(clampedX.toFixed(3)), y: parseFloat(clampedY.toFixed(3)) };
      }
      return p;
    });

    // Update ref immediately — next PointerMove will use fresh data, no stale closure
    localDragPtsRef.current = updatedPts;

    // 1. Instantly update local state for 120Hz/60Hz zero-latency SVG drag response
    setLocalDragPts(updatedPts);

    // 2. Throttle parent state update & WebGL render to screen refresh rate (rAF)
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = requestAnimationFrame(() => {
      const currentCurves = curvesPropRef.current || curves;
      onChange({
        ...currentCurves,
        [activeChannelRef.current]: updatedPts
      });
      rafRef.current = null;
    });
  };

  const handlePointerUp = (e) => {
    const dIdx = draggingIdxRef.current;
    if (dIdx !== null) {
      if (rafRef.current) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      const finalPts = localDragPtsRef.current;
      if (finalPts) {
        const currentCurves = curvesPropRef.current || curves;
        onChange({
          ...currentCurves,
          [activeChannelRef.current]: finalPts
        });
      }
      if (svgRef.current && svgRef.current.releasePointerCapture) {
        try { svgRef.current.releasePointerCapture(e.pointerId); } catch (_) {}
      }
      draggingIdxRef.current = null;
      localDragPtsRef.current = null;
      setDraggingIdx(null);
      setLocalDragPts(null);
    }
  };

  const applyPreset = (presetKey) => {
    let newCurves = { ...curves };
    if (presetKey === 'flat') {
      newCurves[activeChannel] = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }
      ];
    } else if (presetKey === 'scurve') {
      newCurves.master = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.18 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.82 }, { x: 1.0, y: 1.0 }
      ];
    } else if (presetKey === 'strong_scurve') {
      newCurves.master = [
        { x: 0.0, y: 0.04 }, { x: 0.25, y: 0.18 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.82 }, { x: 1.0, y: 0.96 }
      ];
    } else if (presetKey === 'highlight_knee') {
      newCurves.master = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.70 }, { x: 1.0, y: 0.88 }
      ];
    } else if (presetKey === 'shadow_lift') {
      newCurves.master = [
        { x: 0.0, y: 0.08 }, { x: 0.25, y: 0.30 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }
      ];
    } else if (presetKey === 'film_warmth') {
      newCurves.red = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.26 }, { x: 0.50, y: 0.52 }, { x: 0.75, y: 0.77 }, { x: 1.0, y: 1.0 }
      ];
      newCurves.blue = [
        { x: 0.0, y: 0.05 }, { x: 0.25, y: 0.24 }, { x: 0.50, y: 0.48 }, { x: 0.75, y: 0.73 }, { x: 1.0, y: 0.95 }
      ];
    }
    onChange(newCurves);
  };

  const activePt = (draggingIdx !== null) ? currentPts[draggingIdx] : (hoveredIdx !== null ? currentPts[hoveredIdx] : null);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', background: '#0b0e14', padding: '10px', borderRadius: '8px', border: '1px solid #1e293b' }}>
      {/* Header Channel Switcher */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', gap: '4px' }}>
          {Object.entries(channels).map(([chKey, chMeta]) => (
            <button
              key={chKey}
              onClick={() => setActiveChannel(chKey)}
              style={{
                padding: '4px 8px',
                fontSize: '0.68rem',
                fontWeight: 700,
                borderRadius: '4px',
                border: `1px solid ${activeChannel === chKey ? chMeta.color : '#334155'}`,
                background: activeChannel === chKey ? chMeta.bg : 'transparent',
                color: activeChannel === chKey ? chMeta.color : '#94a3b8',
                cursor: 'pointer',
                transition: 'all 0.15s'
              }}
            >
              {chMeta.label}
            </button>
          ))}
        </div>

        {/* Readout Indicator */}
        <div style={{ fontSize: '0.66rem', fontFamily: 'monospace', color: activePt ? channels[activeChannel].color : '#64748b', fontWeight: 600 }}>
          {activePt ? `In: ${(activePt.x * 100).toFixed(0)}% Out: ${(activePt.y * 100).toFixed(0)}%` : 'In: -- Out: --'}
        </div>
      </div>

      {/* Interactive SVG Curve Canvas */}
      <div
        style={{
          position: 'relative',
          width: '100%',
          height: '210px',
          background: '#06080d',
          borderRadius: '6px',
          border: '1px solid #1e2430',
          overflow: 'hidden',
          touchAction: 'none'
        }}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
      >
        <svg
          ref={svgRef}
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          style={{ width: '100%', height: '100%', cursor: draggingIdx !== null ? 'grabbing' : 'default' }}
        >
          {/* Grid lines (25, 50, 75 IRE) */}
          <line x1="0" y1="25" x2="100" y2="25" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />
          <line x1="0" y1="50" x2="100" y2="50" stroke="#334155" strokeWidth="0.6" strokeDasharray="2 2" />
          <line x1="0" y1="75" x2="100" y2="75" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />
          <line x1="25" y1="0" x2="25" y2="100" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />
          <line x1="50" y1="0" x2="50" y2="100" stroke="#334155" strokeWidth="0.6" strokeDasharray="2 2" />
          <line x1="75" y1="0" x2="75" y2="100" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />

          {/* Neutral Diagonal Reference Line */}
          <line x1="0" y1="100" x2="100" y2="0" stroke="#475569" strokeWidth="0.6" strokeDasharray="1.5 1.5" />

          {/* Ghost Curves for Other Inactive Channels (Memoized!) */}
          {ghostCurves.map((gc) => (
            <path
              key={gc.chKey}
              d={gc.d}
              fill="none"
              stroke={gc.color}
              strokeWidth="1"
              opacity="0.35"
            />
          ))}

          {/* Active Channel Glow & Stroke Path */}
          <path
            d={activePathD}
            fill="none"
            stroke={channels[activeChannel].color}
            strokeWidth="2.4"
            style={{
              filter: `drop-shadow(0 0 4px ${channels[activeChannel].glow})`,
              // No laggy d transition
            }}
          />

          {/* Draggable Control Point Handles */}
          {currentPts.map((p, idx) => {
            const cx = p.x * 100;
            const cy = (1.0 - p.y) * 100;
            const isDragging = draggingIdx === idx;
            const isHovered = draggingIdx === null && hoveredIdx === idx;

            return (
              <g
                key={idx}
                onPointerDown={(e) => handlePointerDown(e, idx)}
                onPointerEnter={draggingIdx === null ? () => setHoveredIdx(idx) : undefined}
                onPointerLeave={draggingIdx === null ? () => setHoveredIdx(null) : undefined}
                style={{ cursor: isDragging ? 'grabbing' : 'grab', pointerEvents: (draggingIdx !== null && !isDragging) ? 'none' : 'auto' }}
              >
                {/* Permanent Fixed-Radius Hit Area - Stops Hover Vibration Loop */}
                <circle
                  cx={cx}
                  cy={cy}
                  r={8.5}
                  fill="transparent"
                  pointerEvents="all"
                />
                {/* Outer Glow Ring on Hover / Drag */}
                {(isDragging || isHovered) && (
                  <circle
                    cx={cx}
                    cy={cy}
                    r={5.5}
                    fill="none"
                    stroke={channels[activeChannel].color}
                    strokeWidth="1"
                    opacity="0.85"
                    pointerEvents="none"
                  />
                )}
                {/* Core Control Point */}
                <circle
                  cx={cx}
                  cy={cy}
                  r={isDragging ? 4.0 : 3.2}
                  fill={channels[activeChannel].color}
                  stroke="#0f172a"
                  strokeWidth="1.2"
                  pointerEvents="none"
                />
              </g>
            );
          })}
        </svg>
      </div>

      {/* Presets & Reset Row */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '4px' }}>
        <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
          <button
            onClick={() => applyPreset('flat')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#94a3b8', cursor: 'pointer' }}
            title="Reset current channel to flat linear"
          >
            ⚡ Flat
          </button>
          <button
            onClick={() => applyPreset('scurve')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Punchy S-Curve Contrast"
          >
            🎬 S-Curve
          </button>
          <button
            onClick={() => applyPreset('strong_scurve')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Strong Film Contrast"
          >
            🔥 Film S
          </button>
          <button
            onClick={() => applyPreset('highlight_knee')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Soft Highlight Roll-off Knee"
          >
            ☀️ Roll-Off
          </button>
          <button
            onClick={() => applyPreset('shadow_lift')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Shadow Lift / Matte Blacks"
          >
            🌑 Lift
          </button>
          <button
            onClick={() => applyPreset('film_warmth')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Warm Golden Highlights + Teal Shadows"
          >
            🎨 Warm Teal
          </button>
        </div>

        <div style={{ display: 'flex', gap: '4px' }}>
          <button
            onClick={() => {
              onChange({
                ...curves,
                [activeChannel]: [
                  { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }
                ]
              });
            }}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: 'transparent', border: '1px solid #334155', borderRadius: '3px', color: '#94a3b8', cursor: 'pointer' }}
            title="Reset active channel"
          >
            ↺ Reset {channels[activeChannel].label.split(' ')[1]}
          </button>
          <button
            onClick={() => onChange(DEFAULT_CURVES)}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#3b1c1c', border: '1px solid #ef4444', borderRadius: '3px', color: '#fca5a5', cursor: 'pointer' }}
            title="Reset all 4 curve channels to linear"
          >
            ↺ All Curves
          </button>
        </div>
      </div>
    </div>
  );
}

function ExportCustomNameModal({ isOpen, type, initialName, notes, onClose, onConfirm, isExporting }) {
  const [customName, setCustomName] = useState(initialName || '');

  useEffect(() => {
    if (isOpen) {
      setCustomName(initialName || '');
    }
  }, [isOpen, initialName]);

  if (!isOpen) return null;

  const isCDL = type === 'cdl';
  const size = type === 'cube65' ? 65 : 33;
  const extLabel = isCDL ? '.cdl (ASC CDL v1.2 XML)' : `.cube (${size}x${size}x${size} 3D Lattice)`;

  const handleSubmit = (e) => {
    e.preventDefault();
    if (customName.trim()) {
      onConfirm(customName.trim());
    }
  };

  return (
    <div style={{
      position: 'fixed',
      top: 0,
      left: 0,
      right: 0,
      bottom: 0,
      backgroundColor: 'rgba(0, 0, 0, 0.75)',
      backdropFilter: 'blur(4px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      zIndex: 99999,
    }}>
      <div style={{
        background: '#121620',
        border: '1px solid #334155',
        borderRadius: '10px',
        padding: '20px',
        width: '460px',
        boxShadow: '0 20px 40px rgba(0,0,0,0.8), 0 0 20px rgba(99, 102, 241, 0.2)',
        color: '#f8fafc',
        display: 'flex',
        flexDirection: 'column',
        gap: '14px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #1e293b', paddingBottom: '10px' }}>
          <div style={{ fontWeight: 800, fontSize: '0.95rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span>{isCDL ? '📄 Export ASC CDL' : `🎞️ Export 3D LUT (${size}pt)`}</span>
          </div>
          <button
            onClick={onClose}
            style={{ background: 'none', border: 'none', color: '#94a3b8', fontSize: '1.2rem', cursor: 'pointer' }}
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div>
            <label style={{ fontSize: '0.75rem', color: '#94a3b8', fontWeight: 600, display: 'block', marginBottom: '4px' }}>
              Custom LUT / CDL Name:
            </label>
            <input
              type="text"
              autoFocus
              value={customName}
              onChange={(e) => setCustomName(e.target.value)}
              placeholder="e.g. C0006_Sunset_Warm_Look"
              style={{
                width: '100%',
                padding: '8px 10px',
                fontSize: '0.85rem',
                fontFamily: 'monospace',
                background: '#0a0d14',
                border: '1px solid var(--accent)',
                borderRadius: '6px',
                color: '#fff',
                outline: 'none',
                boxSizing: 'border-box'
              }}
            />
          </div>

          <div style={{ background: '#0a0d14', padding: '8px 10px', borderRadius: '6px', border: '1px solid #1e2430', fontSize: '0.72rem', color: '#94a3b8', display: 'flex', flexDirection: 'column', gap: '4px' }}>
            <div><strong>Format:</strong> <span style={{ color: '#38bdf8' }}>{extLabel}</span></div>
            {notes && <div><strong>DIT Notes:</strong> <span style={{ color: '#e2e8f0' }}>{notes}</span></div>}
            <div><strong>Saved to:</strong> <span style={{ color: '#cbd5e1' }}>Project / cdl_exports &amp; User_Graded Library</span></div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '6px' }}>
            <button
              type="button"
              onClick={onClose}
              disabled={isExporting}
              style={{
                padding: '6px 14px',
                fontSize: '0.8rem',
                fontWeight: 600,
                background: '#1e2430',
                border: '1px solid #334155',
                borderRadius: '6px',
                color: '#cbd5e1',
                cursor: 'pointer'
              }}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isExporting || !customName.trim()}
              style={{
                padding: '6px 16px',
                fontSize: '0.8rem',
                fontWeight: 700,
                background: 'var(--accent)',
                border: 'none',
                borderRadius: '6px',
                color: '#fff',
                cursor: (isExporting || !customName.trim()) ? 'not-allowed' : 'pointer',
                opacity: (isExporting || !customName.trim()) ? 0.6 : 1,
                boxShadow: '0 0 12px var(--studio-glow)'
              }}
            >
              {isExporting ? '⏳ Exporting...' : '💾 Export & Save'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ─── SMPTE Cinema Test Pattern Generator for On-Set Fallback / Demo Mode ───
const drawCinemaTestPattern = (ctx, width, height, slateInfo = {}) => {
  if (!ctx) return;
  const info = slateInfo || {};
  ctx.fillStyle = '#0a0d14';
  ctx.fillRect(0, 0, width, height);

  // SMPTE 75% Color Bars on top 55%
  const barH = height * 0.55;
  const colors = [
    '#c0c0c0', // 75% White
    '#c0c000', // Yellow
    '#00c0c0', // Cyan
    '#00c000', // Green
    '#c000c0', // Magenta
    '#c00000', // Red
    '#0000c0', // Blue
  ];
  const barW = width / colors.length;
  colors.forEach((col, i) => {
    ctx.fillStyle = col;
    ctx.fillRect(i * barW, 0, barW, barH);
  });

  // Middle Strip (Skin Tone reference & gradient)
  const midY = barH;
  const midH = height * 0.15;
  const grad = ctx.createLinearGradient(0, 0, width, 0);
  grad.addColorStop(0, '#000000');
  grad.addColorStop(0.3, '#332018'); // Shadow
  grad.addColorStop(0.5, '#c58c65'); // Caucasian skin
  grad.addColorStop(0.7, '#8d5524'); // Darker skin
  grad.addColorStop(1, '#ffffff'); // White
  ctx.fillStyle = grad;
  ctx.fillRect(0, midY, width, midH);

  // Bottom Area: Grayscale Steps & Slate Info
  const botY = midY + midH;
  const botH = height - botY;
  ctx.fillStyle = '#12151b';
  ctx.fillRect(0, botY, width, botH);

  // 10-step grayscale ramp
  const stepCount = 10;
  const stepW = (width * 0.5) / stepCount;
  for (let s = 0; s < stepCount; s++) {
    const val = Math.round((s / (stepCount - 1)) * 255);
    ctx.fillStyle = `rgb(${val},${val},${val})`;
    ctx.fillRect(s * stepW, botY, stepW, botH * 0.45);
  }

  // Slate Info & Dynamic Running Timecode
  const now = new Date();
  const tcHours = String(now.getHours()).padStart(2, '0');
  const tcMins = String(now.getMinutes()).padStart(2, '0');
  const tcSecs = String(now.getSeconds()).padStart(2, '0');
  const tcFrames = String(Math.floor((now.getMilliseconds() / 1000) * 25)).padStart(2, '0');
  const timecode = `${tcHours}:${tcMins}:${tcSecs}:${tcFrames}`;

  ctx.fillStyle = '#f8fafc';
  ctx.font = 'bold 34px monospace';
  ctx.textAlign = 'right';
  ctx.fillText(`LIVE ${timecode}`, width - 40, botY + 50);

  ctx.fillStyle = '#f97316';
  ctx.font = 'bold 24px sans-serif';
  ctx.textAlign = 'left';
  ctx.fillText(`LIVE CAM FEED [${info.cam || 'CAM A'}] — SC ${info.scene || '1'} / SH ${info.shot || '1'} / TK ${info.take || '1'}`, 40, botY + 48);

  ctx.fillStyle = '#64748b';
  ctx.font = '18px monospace';
  ctx.fillText(`LOADERFLOW STUDIO ON-SET ENGINE • 1920x1080 60FPS • LIVE LOG/LUT CST`, 40, botY + 82);
};

export default function QuickCDLModal({ clip, destDir, onClose, onLookSaved, isLiveFeed = false }) {
  const isLiveMode = Boolean(isLiveFeed || clip?.is_live_feed);
  const safeClip = useMemo(() => {
    return clip || {
      id: 'live_feed',
      name: 'LIVE CAMERA FEED',
      scene: '1',
      shot: '1',
      take: '1',
      camera_brand: 'LIVE',
      camera_model: 'SDI / USB IN',
      card: 'LIVE',
      is_live_feed: true,
      fps: 25.0,
      duration_seconds: 0
    };
  }, [clip]);

  // ─── Live Camera Video In & On-Set Slate State ───
  const [inputDevices, setInputDevices] = useState([]);
  const [selectedInputDeviceId, setSelectedInputDeviceId] = useState('');
  const [slateCam, setSlateCam] = useState(safeClip.camera_label || 'CAM A');
  const [slateScene, setSlateScene] = useState(safeClip.scene || '1');
  const [slateShot, setSlateShot] = useState(safeClip.shot || '1');
  const [slateTake, setSlateTake] = useState(safeClip.take || '1');
  const [slateNotes, setSlateNotes] = useState(safeClip.notes || '');
  const [sessionLooks, setSessionLooks] = useState([]);
  const [isGrabbingStill, setIsGrabbingStill] = useState(false);

  // ─── Primary DOM & Hardware Refs (Declared at top to prevent TDZ ReferenceErrors) ───
  const liveStreamRef = useRef(null);
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const viewportContainerRef = useRef(null);
  const testChartCanvasRef = useRef(null);
  const glContextRef = useRef(null);
  const glProgramRef = useRef(null);
  const glTextureRef = useRef(null);
  const glTextureWidthRef = useRef(0);
  const glTextureHeightRef = useRef(0);
  const isCurrentTextureBGRA = useRef(false);
  const lastNativeFrameSeqRef = useRef(0);
  const posBufferRef = useRef(null);
  const texBufferRef = useRef(null);
  const glLutTextureRef = useRef(null);
  const cachedLutDataRef = useRef(null);
  const glCurveTextureRef = useRef(null);
  const vaoRef = useRef(null);
  const lastSeekStartTimeRef = useRef(0);
  const lastDeckLinkPlayAttemptRef = useRef(0);

  // ─── Canvas Test Chart Pattern Accessor ───
  const getTestChartCanvas = useCallback(() => {
    if (typeof document === 'undefined') return null;
    if (!testChartCanvasRef.current) {
      const c = document.createElement('canvas');
      c.width = 1920;
      c.height = 1080;
      testChartCanvasRef.current = c;
    }
    const c = testChartCanvasRef.current;
    if (c) {
      const ctx = c.getContext('2d');
      if (ctx) {
        drawCinemaTestPattern(ctx, 1920, 1080, { cam: slateCam, scene: slateScene, shot: slateShot, take: slateTake });
      }
    }
    return c;
  }, [slateCam, slateScene, slateShot, slateTake]);

  // ─── View mode: 'lut1' | 'log' | 'false_color' | 'zebra' | 'blue_only' | 'mono' ───
  const [viewMode, setViewMode] = useState('lut1');
  const [bypass, setBypass] = useState(false);

  // Guaranteed cleanup when QuickCDLModal unmounts (closing via Esc, button, hotkey, or clip change)
  useEffect(() => {
    return () => {
      try { appShell.close_scopes_external(); } catch (_) {}
      try { hideNativeViewport(); } catch (_) {}
      apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});
    };
  }, []);

  // ─── Zebra Mode: 'highlights' (>=95%) | 'skin' (68-76%) | 'gray' (38-44%) ───
  const [zebraMode, setZebraMode] = useState('highlights');

  // ─── Batch Apply Active State ───
  const [batchApplying, setBatchApplying] = useState(null); // 'scene' | 'card' | null

  // ─── Grading Panel Sub-Tab: 'wheels' | 'primaries' | 'numbers' | 'curves' ───
  const [gradeTab, setGradeTab] = useState('wheels');

  // ─── Log Format ───
  const [formats, setFormats] = useState(FALLBACK_FORMATS);
  const [logFormat, setLogFormat] = useState('');
  const [logFormatDetected, setLogFormatDetected] = useState(false);

  // ─── Primary Standard Color Correction Controls ───
  const [exposure,    setExposure]    = useState(0.0);   // EV Stops (-4.0 to +4.0)
  const [contrast,    setContrast]    = useState(1.0);   // Contrast (0.0 to 2.0)
  const [pivot,       setPivot]       = useState(0.18);  // Pivot (0.0 to 1.0)
  const [temperature, setTemperature] = useState(0.0);   // Kelvin (-1.0 to 1.0)
  const [tint,        setTint]        = useState(0.0);   // Tint (-1.0 to 1.0)
  const [highlights,  setHighlights]  = useState(0.0);   // Highlights (-1.0 to 1.0)
  const [shadows,     setShadows]     = useState(0.0);   // Shadows (-1.0 to 1.0)
  const [saturation,  setSaturation]  = useState(1.0);   // Saturation (0.0 to 2.0)

  // ─── Color Curves (Master & RGB Curves) ───
  const [curves, setCurves] = useState(DEFAULT_CURVES);
  const curvesRef = useRef(DEFAULT_CURVES);
  curvesRef.current = curves;
  const curveTexDataRef = useRef(new Uint8Array(256 * 4));
  const lastDeckLinkSyncTimeRef = useRef(0);
  const deckLinkSyncPendingTimerRef = useRef(null);

  // ─── Custom Name Export Modal State ───
  const [exportModal, setExportModal] = useState({ open: false, type: 'cube33', initialName: '' });

  // ─── ASC CDL 3-Way Wheels / SOP ───
  const [slope,  setSlope]  = useState([1.0, 1.0, 1.0]); // Gain
  const [offset, setOffset] = useState([0.0, 0.0, 0.0]); // Lift
  const [power,  setPower]  = useState([1.0, 1.0, 1.0]); // Gamma
  const [notes,  setNotes]  = useState('');
  const [isDirty, setIsDirty] = useState(false);

  // ─── 3D LUT (.cube) Import & Blend Layer ───
  const [availableLuts, setAvailableLuts] = useState([]);
  const [lutLibraryDir, setLutLibraryDir] = useState('');
  const [isLutRefreshing, setIsLutRefreshing] = useState(false);
  const [customLutMode, setCustomLutMode] = useState('none'); // 'none' | 'selected' | 'custom'
  const [customLutName, setCustomLutName] = useState(null);
  const [customLutPath, setCustomLutPath] = useState(null);
  const [customLutSize, setCustomLutSize] = useState(0);
  const [customLutMix,  setCustomLutMix]  = useState(1.0);
  const [customLutEnabled, setCustomLutEnabled] = useState(false);
  const [filePickerOpen, setFilePickerOpen] = useState(false);
  const customLutPathRef = useRef(customLutPath);
  useEffect(() => { customLutPathRef.current = customLutPath; }, [customLutPath]);
  const availableLutsRef = useRef(availableLuts);
  useEffect(() => { availableLutsRef.current = availableLuts; }, [availableLuts]);
  const logFormatRef = useRef(logFormat);
  useEffect(() => { logFormatRef.current = logFormat; }, [logFormat]);
  const savedLookLoadedRef = useRef(false);
  const userExplicitlyUnloadedLutRef = useRef(false);

  // ─── EV Analysis ───
  const [analysis,     setAnalysis]     = useState(null);
  const [analyzing,    setAnalyzing]    = useState(false);
  const [analyzeError, setAnalyzeError] = useState(null);

  const [exporting,    setExporting]    = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const [lastExported, setLastExported] = useState(null);
  const [saving,       setSaving]       = useState(false);
  const [saveResult,   setSaveResult]   = useState(null);

  const uniformsDirtyRef = useRef(true);
  const currentMediaTimeRef = useRef(0);

  const markDirty = useCallback(() => {
    setIsDirty(true);
    uniformsDirtyRef.current = true;
    setSaveResult(null);
    setExportResult(null);
  }, []);

  const clipFps = useMemo(() => parseClipFps(safeClip), [safeClip]);
  const displayFps = useMemo(() => formatDisplayFps(clipFps), [clipFps]);
  const clipDuration = useMemo(() => parseClipDuration(safeClip, clipFps), [safeClip, clipFps]);
  const clipMarkIn = safeClip?.mark_in !== undefined && safeClip?.mark_in !== null ? Number(safeClip.mark_in) : null;
  const clipMarkOut = safeClip?.mark_out !== undefined && safeClip?.mark_out !== null ? Number(safeClip.mark_out) : null;
  const initialPos = useMemo(() => (clipMarkIn !== null && clipMarkIn > 0 && isFinite(clipMarkIn)) ? clipMarkIn : 0, [clipMarkIn]);

  // ─── Video & Playback Engine (Silverstack-Style Live 60fps Grading) ───
  const [isPlaying, setIsPlaying] = useState(isLiveMode);
  const [currentTime, setCurrentTime] = useState(initialPos);
  const scrubberInputRef = useRef(null);
  const progressBarFillRef = useRef(null);
  const playheadThumbRef = useRef(null);
  const scrubTrackRef = useRef(null);
  const timecodeDisplayRef = useRef(null);
  const uniformLocsRef = useRef(null);
  const [deckLinkMode, setDeckLinkMode] = useState(null);
  const deckLinkModeRef = useRef(null);
  const playVideoRef = useRef(null);
  useEffect(() => { deckLinkModeRef.current = deckLinkMode; }, [deckLinkMode]);
  const pendingSeekTargetRef = useRef(null);
  const isSeekingRef = useRef(false);
  const seekingTimeoutRef = useRef(null);
  const currentScrubTimeRef = useRef(0);
  const lastDeckLinkScrubSeekRef = useRef(0);
  const [duration, setDuration] = useState(isLiveMode ? 0 : clipDuration);
  const updateProgressBar = useCallback((time) => {
    const vid = videoRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0)
      ? duration
      : ((vid && isFinite(vid.duration) && vid.duration > 0) ? vid.duration : (clipDuration || 100));
    if (maxDur > 0) {
      const activeMarkIn = markInRef.current;
      const activeMarkOut = markOutRef.current;

      // When mark in/out are defined, the blue fill represents position within
      // that range only — starting from effectiveIn and spanning to effectiveOut.
      if (activeMarkIn !== null || activeMarkOut !== null) {
        const effectiveIn = activeMarkIn !== null ? activeMarkIn : 0;
        const effectiveOut = activeMarkOut !== null ? activeMarkOut : maxDur;
        const rangeLen = effectiveOut - effectiveIn;
        if (rangeLen > 0) {
          const leftPct = (effectiveIn / maxDur) * 100;
          const rangePct = (rangeLen / maxDur) * 100;
          const posInRange = Math.min(1, Math.max(0, (time - effectiveIn) / rangeLen));
          const fillWidth = posInRange * rangePct;
          if (progressBarFillRef.current) {
            progressBarFillRef.current.style.left = `${leftPct}%`;
            progressBarFillRef.current.style.width = `${fillWidth}%`;
          }
        }
      } else {
        // No mark in/out — full-clip fill starting from 0
        const pct = Math.min(100, Math.max(0, (time / maxDur) * 100));
        if (progressBarFillRef.current) {
          progressBarFillRef.current.style.left = '0%';
          progressBarFillRef.current.style.width = `${pct}%`;
        }
      }
      // True global playhead thumb across entire track (never clamped to In/Out)
      const globalPct = Math.min(100, Math.max(0, (time / maxDur) * 100));
      if (playheadThumbRef.current) {
        playheadThumbRef.current.style.left = `${globalPct}%`;
      }
      // Only update native <input type=range> value when user is NOT dragging,
      // to prevent WebKit from snapping the thumb back to the programmatic value
      if (!isScrubbingRef.current && scrubberInputRef.current) {
        scrubberInputRef.current.value = time;
      }
    }
  }, [duration, clipDuration]);
  const [isLooping, setIsLooping] = useState(!isLiveMode);
  const [scopeTrigger, setScopeTrigger] = useState(0);
  const [transcodingProxy, setTranscodingProxy] = useState(false);
  const [transcodeProgress, setTranscodeProgress] = useState({ pct: 0, desc: '' });
  const [proxyGenerated, setProxyGenerated] = useState(null);
  // Set when the last-resort proxy generation fails: a high-res RAW master is then allowed
  // back into the candidate list (a slow picture beats no picture). See mainVideoCandidates.
  const [proxyGenFailed, setProxyGenFailed] = useState(false);
  const generatingProxyRef = useRef(false);
  const [playbackToast, setPlaybackToast] = useState(null);
  const animFrameRef = useRef(null);

  // ─── Mark 3-Point State (Mark In, Mark Out, Set Thumbnail Poster) ───
  const [markIn, setMarkIn] = useState(clipMarkIn);
  const [markOut, setMarkOut] = useState(clipMarkOut);
  const [thumbnailTime, setThumbnailTime] = useState(safeClip?.thumbnail_time !== undefined && safeClip?.thumbnail_time !== null ? Number(safeClip.thumbnail_time) : null);
  const [isUpdatingMarks, setIsUpdatingMarks] = useState(false);
  const [isSettingThumb, setIsSettingThumb] = useState(false);
  const [isExtractingSf, setIsExtractingSf] = useState(false);
  // ─── Momentary Visual Feedback for Button Clicks & Keyboard Shortcuts ───
  const [activeFeedbackBtn, setActiveFeedbackBtn] = useState(null); // 'in' | 'out' | 'thumb' | 'sf' | 'loop' | 'play'
  const feedbackTimerRef = useRef(null);

  const triggerFeedback = useCallback((key) => {
    setActiveFeedbackBtn(key);
    if (feedbackTimerRef.current) clearTimeout(feedbackTimerRef.current);
    feedbackTimerRef.current = setTimeout(() => {
      setActiveFeedbackBtn(null);
    }, 450);
  }, []);

  const markInRef = useRef(markIn);
  markInRef.current = markIn;
  const markOutRef = useRef(markOut);
  markOutRef.current = markOut;
  const isLoopingRef = useRef(isLooping);
  isLoopingRef.current = isLooping;
  const isPlayingRef = useRef(isPlaying);
  isPlayingRef.current = isPlaying;

  useEffect(() => {
    const newIn = safeClip?.mark_in !== undefined && safeClip?.mark_in !== null ? Number(safeClip.mark_in) : null;
    const newOut = safeClip?.mark_out !== undefined && safeClip?.mark_out !== null ? Number(safeClip.mark_out) : null;
    markInRef.current = newIn;
    markOutRef.current = newOut;
    setMarkIn(newIn);
    setMarkOut(newOut);
    const initPos = (newIn !== null && newIn > 0 && isFinite(newIn)) ? newIn : 0;
    nativeCurrentTimeRef.current = initPos;
    setCurrentTime(initPos);
    updateProgressBar(initPos);
  }, [safeClip?.id, updateProgressBar]);
  const isScrubbingRef = useRef(false);
  const scrubTrackRectRef = useRef(null);
  const lastScrubberPctRef = useRef(-1);
  const isLoopResettingRef = useRef(false);
  const lastReportedTimeRef = useRef(0);
  const startRVFCRef = useRef(null);

  // ─── Blackmagic DeckLink SDI Broadcast Output State ───
  const [deckLinkDevices, setDeckLinkDevices] = useState([]);
  const [deckLinkActive, setDeckLinkActive] = useState(false);
  const deckLinkWsRef = useRef(null);
  const deckLinkInFlightRef = useRef(0);
  const lastDeckLinkPushTimeRef = useRef(0);
  const [selectedDeckLinkIndex, setSelectedDeckLinkIndex] = useState(() => {
    try {
      const saved = localStorage.getItem('loaderflow_selected_decklink_index');
      if (saved !== null) {
        const parsed = parseInt(saved, 10);
        if (!isNaN(parsed) && parsed >= 0) return parsed;
      }
    } catch (_) {}
    return 0;
  });
  const [selectedDeckLinkMode, setSelectedDeckLinkMode] = useState('1080p25');
  const [deckLinkLoading, setDeckLinkLoading] = useState(false);
  const deckLinkLoadingRef = useRef(false);
  useEffect(() => { deckLinkLoadingRef.current = deckLinkLoading; }, [deckLinkLoading]);
  const [sdiSyncOffset, setSdiSyncOffset] = useState(() => {
    try {
      const saved = localStorage.getItem('loaderflow_sdi_sync_offset');
      const parsed = saved !== null ? parseFloat(saved) : 0.0;
      return (isNaN(parsed) || Math.abs(parsed) > 30.0) ? 0.0 : parsed;
    } catch (_) { return 0.0; }
  });
  const deckLinkBufferRef = useRef(null);
  // Track (videoPath|deviceIndex) keys we already started via toggle/probe,
  // so the auto-start effect doesn't re-fire and clobber with is_paused:true@0.
  const sdiStartedKeyRef = useRef(null);
  const deckLinkPboBuf0Ref = useRef(null);
  const deckLinkPboBuf1Ref = useRef(null);
  const pbo0Ref = useRef(null);
  const pbo1Ref = useRef(null);
  const pboFlipRef = useRef(false);
  const pboReadyRef = useRef(false);
  const gradeDebounceRef = useRef(null);
  const ipCamImgRef = useRef(null);
  // Proxy transcode polling is owned by refs so it can be torn down on unmount.
  const proxyPollIntervalRef = useRef(null);
  const proxyToastTimeoutRef = useRef(null);

  // ─── NLE J - K - L Shuttle Playback State ───
  const shuttleSpeedRef = useRef(0);
  const isReversingRef = useRef(false);
  const reversePlayheadTimeRef = useRef(0);
  const lastReverseTickTimeRef = useRef(0);
  const pendingReverseSeekRef = useRef(null);
  const lastReqReverseFrameRef = useRef(-1);
  // Timestamp of the last reverse preview seek ISSUED to the DOM <video> — opens the
  // throttle window when the native engine owns frame-accurate SDI output.
  const lastPreviewSeekAtRef = useRef(0);
  const isSeekingInFlightRef = useRef(false);
  const seekingInFlightTimeoutRef = useRef(null);
  // Counts consecutive reverse seeks that never completed (no 'seeked' arrived before
  // the watchdog fired). Used to bail out to pause instead of seek-storming forever.
  const reverseStallCountRef = useRef(0);
  const reverseShuttleTimerRef = useRef(null);
  const reverseStepTimeoutRef = useRef(null);
  const isKPressedRef = useRef(false);
  // Throttles OS key auto-repeat for J/K/L shuttle: holding a key still accelerates
  // (~4 actions/s) but can no longer spam the engine/HTTP/toast timers at ~30/s.
  const lastShuttleKeyRef = useRef({});
  // Guard against blank frame caused by GStreamer pipeline flush on playbackRate change
  const isRateChangingRef = useRef(false);
  // Forward PLL playback drift timing guards
  const forwardPlayStartTimeRef = useRef(0);
  const lastForwardHardRealignTimeRef = useRef(0);
  // Dwell gate for PLL playbackRate writes: rewriting the rate on every 33ms
  // timeupdate tick churned the WebView2 decode pipeline (preview judder).
  const lastPllRateWriteRef = useRef(0);
  // ─── Reverse mirror health (SDI ON) ───
  // Timestamp of the start of the CURRENT continuous `video.seeking === true` streak, plus
  // the counters/records used by the wedged-seek recovery and the field diagnostics.
  const seekingSinceRef = useRef(0);
  const wedgedSeekRecoveriesRef = useRef(0);
  const lastVideoErrorRef = useRef(null);
  const revTickRef = useRef(0);
  const revSeekedTickRef = useRef(0);
  const revDbg = useCallback((tag, data) => {
    if (!DEBUG_REVERSE) return;
    try { console.log(`[REVDBG ${Math.round(performance.now())}] ${tag}`, data); } catch (_) {}
  }, []);

  const stopReverseShuttle = useCallback(() => {
    isReversingRef.current = false;
    pendingReverseSeekRef.current = null;
    lastReqReverseFrameRef.current = -1;
    isSeekingInFlightRef.current = false;
    reverseStallCountRef.current = 0;
    reversePlayheadTimeRef.current = null;
    if (seekingInFlightTimeoutRef.current) {
      clearTimeout(seekingInFlightTimeoutRef.current);
      seekingInFlightTimeoutRef.current = null;
    }
    // Always clear rate-change guard so a stale flag can't block texture uploads.
    isRateChangingRef.current = false;
    if (reverseShuttleTimerRef.current) {
      clearInterval(reverseShuttleTimerRef.current);
      reverseShuttleTimerRef.current = null;
    }
    if (reverseStepTimeoutRef.current) {
      clearTimeout(reverseStepTimeoutRef.current);
      reverseStepTimeoutRef.current = null;
    }
    pendingSeekTargetRef.current = null;
    isSeekingRef.current = false;
    seekingSinceRef.current = 0;
    if (seekingTimeoutRef.current) {
      clearTimeout(seekingTimeoutRef.current);
      seekingTimeoutRef.current = null;
    }
  }, []);

  const stopProxyPoll = () => {
    if (proxyPollIntervalRef.current) {
      clearInterval(proxyPollIntervalRef.current);
      proxyPollIntervalRef.current = null;
    }
  };

  // Never leave a transcode poll, reverse timer, or a pending toast timer behind on unmount.
  useEffect(() => {
    return () => {
      stopReverseShuttle();
      if (proxyPollIntervalRef.current) clearInterval(proxyPollIntervalRef.current);
      if (proxyToastTimeoutRef.current) clearTimeout(proxyToastTimeoutRef.current);
    };
  }, [stopReverseShuttle]);

  // ─── Multi-Cam Split Screen & Color Matcher (Dual Video + Session Looks) ───
  const [splitScreenMode, setSplitScreenMode] = useState(false);
  const splitScreenModeRef = useRef(false);
  useEffect(() => { splitScreenModeRef.current = splitScreenMode; }, [splitScreenMode]);
  const [refClip, setRefClip] = useState(null);
  const [refStillUrl, setRefStillUrl] = useState(null);
  const [matchLoading, setMatchLoading] = useState(false);
  const [matchResult, setMatchResult] = useState(null);
  const [allClips, setAllClips] = useState([]);
  const [splitPickerOpen, setSplitPickerOpen] = useState(false);
  const [loadedImageElement, setLoadedImageElement] = useState(null);
  const isImageLoadedRef = useRef(false);

  // Dual-Video Playback & Looks for Reference Panel
  const refCanvasRef = useRef(null);
  const refVideoRef = useRef(null);
  const refGlContextRef = useRef(null);
  const refGlProgramRef = useRef(null);
  const refGlTextureRef = useRef(null);
  const refGlLutTextureRef = useRef(null);
  const refGlCurveTextureRef = useRef(null);
  const refHasTextureRef = useRef(false);
  const ref2DCanvasRef = useRef(null);
  const refUniformLocsRef = useRef(null);
  const refImageElementRef = useRef(null);
  const refTimecodeDisplayRef = useRef(null);
  const refProgressBarFillRef = useRef(null);
  const refPlayheadThumbRef = useRef(null);
  const refScrubTrackRef = useRef(null);
  const refScrubTrackRectRef = useRef(null);
  const isRefScrubbingRef = useRef(false);
  const isRefSeekingRef = useRef(false);
  const pendingRefSeekTargetRef = useRef(null);
  const refDurationRef = useRef(0);
  const lastRefHardSeekTimeRef = useRef(0);
  const lastUploadedRefTimeRef = useRef(-1);
  const [isRefPlaying, setIsRefPlaying] = useState(false);
  const isRefPlayingRef = useRef(false);
  useEffect(() => { isRefPlayingRef.current = isRefPlaying; }, [isRefPlaying]);
  const [isRefLooping, setIsRefLooping] = useState(true);
  const isRefLoopingRef = useRef(true);
  useEffect(() => { isRefLoopingRef.current = isRefLooping; }, [isRefLooping]);
  const [isRefSyncLocked, setIsRefSyncLocked] = useState(true);
  const isRefSyncLockedRef = useRef(true);
  useEffect(() => { isRefSyncLockedRef.current = isRefSyncLocked; }, [isRefSyncLocked]);
  const [refTimeOffset, setRefTimeOffset] = useState(0);
  const refTimeOffsetRef = useRef(0);
  useEffect(() => { refTimeOffsetRef.current = refTimeOffset; }, [refTimeOffset]);
  const refSourceIsVideoRef = useRef(false);
  const [refHasCustomLut, setRefHasCustomLut] = useState(false);
  const [refLutSize, setRefLutSize] = useState(33);
  const [allSessionLooks, setAllSessionLooks] = useState({});

  // ─── Automatic Native C++ Engine Hardware Integration (SpeedFlow CAMetalLayer) ───
  const isMac = typeof navigator !== 'undefined' && (navigator.platform?.toUpperCase().includes('MAC') || navigator.userAgent?.includes('Mac'));
  const isLinux = typeof navigator !== 'undefined' && (navigator.platform?.toUpperCase().includes('LINUX') || navigator.userAgent?.includes('Linux'));
  const [nativeEngineRunning, setNativeEngineRunning] = useState(false);
  // Native CAMetalLayer hardware viewport overlay is macOS-exclusive
  // isNativeActive: true when the C++ DeckLink engine (port 8765) is driving playback.
  // This works on BOTH macOS (Tauri + IOSurface) and Linux (pywebview + DeckLink Quad).
  // isTauri() is NOT required here — the engine communicates via plain WebSocket/HTTP
  // which works identically in pywebview. Removing the isTauri() gate enables the
  // Linux DeckLink path and eliminates HTML5 video as the primary decoder.
  const isDeckLinkNativeMode = Boolean(deckLinkActive && deckLinkMode === 'ffmpeg_native');
  const isNativeActive = Boolean(nativeEngineRunning || isDeckLinkNativeMode);
  // isNativeViewportActive: ONLY macOS — native Metal viewport overlay via IOSurface/CAMetalLayer.
  // Linux uses WebGL canvas directly (no native overlay needed).
  const isNativeViewportActive = Boolean(isMac && isTauri() && (nativeEngineRunning || isDeckLinkNativeMode));
  const nativeStream = useDeckLinkCanvasStream(null, isNativeActive);
  const nativeCurrentTimeRef = useRef(initialPos);
  const isNativeActiveRef = useRef(isNativeActive);
  isNativeActiveRef.current = isNativeActive;
  const isNativeViewportActiveRef = useRef(isNativeViewportActive);
  isNativeViewportActiveRef.current = isNativeViewportActive;
  const nativeStreamRef = useRef(nativeStream);
  nativeStreamRef.current = nativeStream;
  // ── #1: Single-Command Transport Gate ──
  // The engine (Rust GLOBAL_DECKLINK_STATE + C++ SDI output) is the single master
  // clock. The GUI mirrors it via timeupdate/revHIT WS telemetry and must send each
  // transport intent EXACTLY ONCE — over the live WS bridge when it is open, falling
  // back to the /api/decklink/* HTTP path only while the socket is down. This kills
  // the historical double-delivery (WS + HTTP both → same Rust play()) that made the
  // engine re-enter play twice per keypress and patah the SDI output.
  const sendNativeOnce = useCallback((cmd, httpFallback) => {
    if (!isNativeActiveRef.current) return;
    const live = nativeStreamRef.current?.isWsOpen?.();
    if (live) {
      try { nativeStreamRef.current.sendCommand(cmd); } catch (_) {}
    } else if (httpFallback) {
      httpFallback();
    }
  }, []);
  const phonePlay = useCallback((payload) => {
    apiFetch('/api/decklink/play', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).catch(() => {});
  }, []);
  const videoPathRef = useRef(null);
  const phonePause = useCallback((time) => {
    apiFetch('/api/decklink/pause', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ time, video_path: videoPathRef.current, still_path: null }),
    }).catch(() => {});
  }, []);
  const phoneSpeed = useCallback((speed) => {
    apiFetch('/api/decklink/speed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ speed }),
    }).catch(() => {});
  }, []);
  const nativePendingSeekTimeRef = useRef(null);
  const nativeSeekTimeoutRef = useRef(null);

  const setNativePendingSeek = useCallback((targetTime) => {
    nativePendingSeekTimeRef.current = targetTime;
    if (nativeSeekTimeoutRef.current) clearTimeout(nativeSeekTimeoutRef.current);
    nativeSeekTimeoutRef.current = setTimeout(() => {
      nativePendingSeekTimeRef.current = null;
    }, 400);
  }, []);

  // ─── SpeedFlow Native CAMetalLayer Hardware Viewport Sync ───
  useEffect(() => {
    if (!isTauri() || !isMac) return;

    if (!isNativeViewportActive) {
      hideNativeViewport();
      return;
    }

    const el = viewportContainerRef.current;
    if (!el) return;

    const updateRect = () => {
      if (!el) return;
      if (!isNativeViewportActiveRef.current) {
        hideNativeViewport();
        return;
      }
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        syncNativeViewportRect(rect);
      }
    };

    updateRect();
    const raf1 = requestAnimationFrame(updateRect);
    const t1 = setTimeout(updateRect, 80);
    const t2 = setTimeout(updateRect, 300);

    const ro = new ResizeObserver(() => {
      updateRect();
    });
    ro.observe(el);

    window.addEventListener('resize', updateRect);
    return () => {
      cancelAnimationFrame(raf1);
      clearTimeout(t1);
      clearTimeout(t2);
      ro.disconnect();
      window.removeEventListener('resize', updateRect);
      if (!isNativeViewportActiveRef.current) {
        hideNativeViewport();
      }
    };
  }, [isNativeViewportActive, splitScreenMode, isMac]);

  // Hide native Metal viewport when child modal dialogs (such as FilePicker) are open
  useEffect(() => {
    if (!isMac) return;
    if (filePickerOpen) {
      hideNativeViewport();
    } else if (isNativeViewportActiveRef.current && viewportContainerRef.current) {
      const rect = viewportContainerRef.current.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        syncNativeViewportRect(rect);
      }
    }
  }, [filePickerOpen, isMac]);

  // M7: latest-closure bridge for the timeupdate/seek_ack/ended listeners below.
  // hasVideo/syncRefPlayback/handleShuttlePause/seekTo are declared LATER in this
  // component body, so naming them in that effect's deps array would throw a
  // temporal-dead-zone error at render time. This dep-less effect refills the ref
  // after every render; the listeners read the current closures through it — no
  // stale handlers and no listener re-subscription churn.
  const deckLinkLatestRef = useRef(null);
  useEffect(() => {
    deckLinkLatestRef.current = { hasVideo, syncRefPlayback, handleShuttlePause, seekTo };
  });

  // Direct 60fps DOM Sync for Native DeckLink Stream (Zero HTML Video Seek Thrashing)
  useEffect(() => {
    if (!isNativeActive) return;
    let dbgCount = 0;
    const dbgPing = (o) => {
      try { nativeStreamRef.current?.sendCommand({ cmd: '_dbg', ts: Math.round(performance.now()), ...o }); } catch (_) {}
    };
    const handleDeckLinkTime = (e) => {
      const vid = videoRef.current;
      dbgCount += 1;
      if (dbgCount % 10 === 1) {
        dbgPing({ k: 'evt', t: e.detail, dt: typeof e.detail, scr: isScrubbingRef.current, spd: shuttleSpeedRef.current, rev: isReversingRef.current, nat: isNativeActiveRef.current });
      }
      // If user is actively holding and dragging the slider, do NOT override with incoming frame position!
      if (isScrubbingRef.current) return;

      // Reverse playback: the transport owner depends on the backend.
      // - Native Metal Viewport (macOS Tauri): the engine owns backward decode + SDI output
      //   and CAMetalLayer renders directly. The GUI only mirrors timecode + progress bar.
      // - WebGL GUI (Linux pywebview or fallback): the monotonic rAF clock owns GUI reverse
      //   seeking — ignore delayed WebSocket packets so they don't fight the GUI seek.
      if (shuttleSpeedRef.current < 0 || isReversingRef.current) {
        if (isNativeActiveRef.current && !isScrubbingRef.current) {
          const revTime = e.detail;
          dbgPing({ k: 'revHIT', t: revTime, dt: typeof e.detail });
          nativeCurrentTimeRef.current = revTime;
          currentMediaTimeRef.current = revTime;
          const hasNativePreview = Boolean(
            isNativeViewportActiveRef.current ||
            (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
          );

          if (hasNativePreview) {
            if (scrubberInputRef.current) {
              scrubberInputRef.current.value = revTime;
            }
            updateProgressBar(revTime);
            if (timecodeDisplayRef.current) {
              timecodeDisplayRef.current.textContent = formatTimecode(revTime, safeClip?.start_tc, clipFps);
            }
          } else {
            // WebGL GUI with monotonic rAF clock: keep rAF clock aligned to DeckLink SDI time if drift > 200ms
            if (typeof reversePlayheadTimeRef.current === 'number' && Math.abs(reversePlayheadTimeRef.current - revTime) > 0.2) {
              revDbg('engine-reanchor', {
                from: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
                to: Number((revTime ?? -1).toFixed(3)),
                vidT: vid ? Number(vid.currentTime.toFixed(3)) : null,
              });
              reversePlayheadTimeRef.current = revTime;
            }
          }
        }
        return;
      }

      const newTime = e.detail;

      // Discard lingering in-flight playback frames if a seek (Home, End, jump) is pending!
      if (nativePendingSeekTimeRef.current !== null) {
        if (Math.abs(newTime - nativePendingSeekTimeRef.current) > 0.08) {
          return;
        }
        nativePendingSeekTimeRef.current = null;
        if (nativeSeekTimeoutRef.current) clearTimeout(nativeSeekTimeoutRef.current);
      }

      const activeMarkOut = markOutRef.current;
      const activeMarkIn = markInRef.current;
      const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
      const effectiveIn = activeMarkIn !== null ? activeMarkIn : 0;
      const effectiveOut = activeMarkOut !== null ? activeMarkOut : maxDur;

      // Native C++ engine now manages mark_in and mark_out looping internally
      // without requiring React to forcefully hijack and abort playback.
      nativeCurrentTimeRef.current = newTime;

      // Update GUI progress bar from DeckLink time when paused/stopped, or on macOS Metal viewport.
      // During active playback on Linux/WebGL, the master render loop keeps the progress bar in
      // perfect sync with the video frames being rendered.
      if (!isPlayingRef.current || !deckLinkLatestRef.current.hasVideo || isNativeViewportActiveRef.current) {
        if (scrubberInputRef.current && !isScrubbingRef.current) {
          scrubberInputRef.current.value = newTime;
        }
        updateProgressBar(newTime);
        if (timecodeDisplayRef.current) {
          timecodeDisplayRef.current.textContent = formatTimecode(newTime, safeClip?.start_tc, clipFps);
        }
      }

      if (vid && isPlayingRef.current && !isNativeViewportActiveRef.current) {
        const now = performance.now();

        // ── Forward wedged-seek recovery (mirror of the reverse watchdog) ──
        // A seek on the WebView2 pipeline can stay `seeking` indefinitely while the C++
        // engine keeps playing SDI. With the play() guard below (and the PLL's
        // !vid.seeking checks) such a wedge would freeze the GUI picture permanently in
        // FORWARD playback too. Release it with a throttled restart seek (max 1 per 3s,
        // never a storm) so the picture always recovers instead of freezing.
        if (vid.seeking) {
          if (!seekingSinceRef.current) seekingSinceRef.current = now;
        } else {
          seekingSinceRef.current = 0;
        }
        const forwardSeekStuckMs = (vid.seeking && seekingSinceRef.current) ? (now - seekingSinceRef.current) : 0;
        const isForwardSeekWedged = forwardSeekStuckMs > REVERSE_STUCK_SEEK_MS;
        const forwardRealignThrottleOk = (now - (lastForwardHardRealignTimeRef.current || 0)) > 3000;
        if (isForwardSeekWedged && forwardRealignThrottleOk) {
          const rescueFps = (typeof clipFps === 'number' && clipFps > 0) ? clipFps : 24;
          const rescueTarget = (typeof newTime === 'number' && isFinite(newTime))
            ? Math.max(0.001, newTime + (1 / rescueFps))
            : null;
          lastForwardHardRealignTimeRef.current = now;
          seekingSinceRef.current = now;
          wedgedSeekRecoveriesRef.current += 1;
          revDbg('forward-wedged-seek-restart', {
            stuckMs: Math.round(forwardSeekStuckMs),
            target: rescueTarget,
            newTime,
            vidT: vid.currentTime,
            rs: vid.readyState,
            ns: vid.networkState,
            err: vid.error ? vid.error.code : null,
          });
          if (rescueTarget !== null) {
            // A different target guarantees a real new decode; assigning the same value
            // would be a no-op and leave the pipeline wedged.
            try { vid.currentTime = rescueTarget; } catch (_) {}
          }
        }

        // Forward playback: Both engines run freely at native speed with zero pipeline flushes.
        // Throttle vid.play() so an unplayable or loading video doesn't flood the main UI thread with 60fps Promise rejections.
        if (vid.paused && shuttleSpeedRef.current >= 0 && (!vid.seeking || isForwardSeekWedged)) {
          if (now - (lastDeckLinkPlayAttemptRef.current || 0) > 1200) {
            lastDeckLinkPlayAttemptRef.current = now;
            vid.play().catch(() => {});
          }
        }
        // Phase-Locked Loop (PLL) drift sync locks HTML5 video to DeckLink SDI frame-for-frame
        const curSpd = shuttleSpeedRef.current > 0 ? shuttleSpeedRef.current : 1.0;
        const diff = newTime - vid.currentTime; // positive: DeckLink ahead, GUI behind
        const absDiff = Math.abs(diff);
        const elapsedSincePlayStart = now - (forwardPlayStartTimeRef.current || 0);
        const elapsedSinceLastRealign = now - (lastForwardHardRealignTimeRef.current || 0);

        if (absDiff > 1.5 && !vid.seeking && elapsedSincePlayStart > 2000 && elapsedSinceLastRealign > 3000) {
          // Significant desync outside startup buffering grace window: hard realign throttled to at most once per 3s
          lastForwardHardRealignTimeRef.current = now;
          vid.currentTime = newTime;
          vid.playbackRate = curSpd;
          lastPllRateWriteRef.current = now;
        } else if (absDiff > 0.04) {
          // Subtle drift: micro-adjust playbackRate smoothly so they glide into identical
          // phase without seeking. Mid-size offsets steer harder (12% vs 6%) so a
          // startup-buffering or skipped-frame desync converges in a few seconds instead
          // of tens of seconds — still ZERO seeks (no seek storm, no pipeline flush).
          // Dwell: at most ONE rate write per ~120ms — writing on every 33ms tick
          // churned the WebView2 pipeline.
          if (now - (lastPllRateWriteRef.current || 0) >= 120) {
            lastPllRateWriteRef.current = now;
            const steerGain = absDiff > 0.3 ? 0.12 : 0.06;
            if (diff > 0) {
              vid.playbackRate = curSpd * (1 + steerGain);
            } else {
              vid.playbackRate = curSpd * (1 - steerGain);
            }
          }
        } else if (absDiff <= 0.02) {
          // In phase within half a frame (<= 20ms): restore nominal speed (same
          // dwell gate). Between 20 and 40ms the deadband holds the last rate so
          // steer/nominal cannot oscillate on consecutive ticks (hysteresis).
          if (Math.abs(vid.playbackRate - curSpd) > 0.005
              && now - (lastPllRateWriteRef.current || 0) >= 120) {
            lastPllRateWriteRef.current = now;
            vid.playbackRate = curSpd;
          }
        }
      }

      // Dual Playback Reference Clip Sync
      if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
        deckLinkLatestRef.current.syncRefPlayback(newTime, false);
      }

      // Forward Loop / Stop Boundary: trigger only when reaching effectiveOut
      if (isPlayingRef.current && shuttleSpeedRef.current >= 0 && newTime >= (effectiveOut - 0.03)) {
        if (isLoopingRef.current) {
          // Engine-side wrap is owned solely by the Rust transport driver
          // (transport_step_bounds re-issues play at mark_out -> mark_in from its own
          // clock). Sending sendScrub/sendPlay here raced that wrap and double-
          // restarted the SDI output every loop — the GUI only wraps its mirror
          // and reference clip below.
          if (vid) {
            vid.currentTime = effectiveIn;
            forwardPlayStartTimeRef.current = performance.now();
            lastForwardHardRealignTimeRef.current = performance.now();
          }
          if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
            deckLinkLatestRef.current.syncRefPlayback(effectiveIn, true);
            if (refVideoRef.current && refVideoRef.current.paused) {
              refVideoRef.current.play().catch(() => {});
            }
          }
        } else {
          deckLinkLatestRef.current.handleShuttlePause();
          deckLinkLatestRef.current.seekTo(effectiveOut, false);
        }
      }

      // Reverse loop/stop boundary is intentionally NOT handled here: the reverse
      // branch of this handler returns early (the monotonic rAF clock owns the
      // reverse playhead on WebGL/Windows), so the old block below was unreachable
      // dead code that could still double-send engine 'play' commands.
    };

    const handleDeckLinkSeekAck = (e) => {
      // If user is actively dragging the scrubber, ignore delayed seek acks so playhead never jerks backwards!
      if (isScrubbingRef.current) return;
      const ackTime = e.detail;
      if (isReversingRef.current || shuttleSpeedRef.current < 0) {
        revDbg('evt-seek_ack', {
          t: ackTime,
          vidT: videoRef.current ? Number(videoRef.current.currentTime.toFixed(3)) : null,
          rp: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
        });
      }
      nativePendingSeekTimeRef.current = null;
      nativeCurrentTimeRef.current = ackTime;
      if (scrubberInputRef.current && !isScrubbingRef.current) {
        scrubberInputRef.current.value = ackTime;
      }
      updateProgressBar(ackTime);
      if (timecodeDisplayRef.current) {
        timecodeDisplayRef.current.textContent = formatTimecode(ackTime, safeClip?.start_tc, clipFps);
      }
    };

    const handleDeckLinkEnded = () => {
      // Windows/WEBGL: the engine preview is NOT pushed by the engine, so the
      // GUI's monotonic rAF clock owns the reverse transport.
      const hasNativePreview = Boolean(
        isNativeViewportActiveRef.current ||
        (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
      );
      if (isReversingRef.current || shuttleSpeedRef.current < 0) {
        revDbg('evt-ended', {
          spd: shuttleSpeedRef.current,
          rev: isReversingRef.current,
          nativeT: nativeCurrentTimeRef.current,
          rp: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
          vidT: videoRef.current ? Number(videoRef.current.currentTime.toFixed(3)) : null,
        });
        // 'decklink_playback_ended' fires for BOTH 'ended' and 'paused' WS events.
        // While the GUI still owns reverse transport, an engine boundary event must
        // NOT kill isPlayingRef — it gates the reverse rAF clock; the rAF boundary
        // handler stops the shuttle cleanly by itself.
        if (isPlayingRef.current && !hasNativePreview) {
          return;
        }
      }
      // Forward/idle stop (or reverse under engine-owned preview): fully reset the
      // shuttle so the next L starts at 1x instead of resuming a stale speed, and
      // pause the mirror so the GUI picture does not keep running after SDI stops.
      stopReverseShuttle();
      shuttleSpeedRef.current = 0;
      isPlayingRef.current = false;
      setIsPlaying(false);
      const vid = videoRef.current;
      if (vid && !vid.paused) {
        try { vid.pause(); } catch (_) {}
      }
    };

    window.addEventListener('decklink_timeupdate', handleDeckLinkTime);
    window.addEventListener('decklink_seek_ack', handleDeckLinkSeekAck);
    window.addEventListener('decklink_playback_ended', handleDeckLinkEnded);
    return () => {
      window.removeEventListener('decklink_timeupdate', handleDeckLinkTime);
      window.removeEventListener('decklink_seek_ack', handleDeckLinkSeekAck);
      window.removeEventListener('decklink_playback_ended', handleDeckLinkEnded);
    };
    // M7: complete the dep set with every non-ref value these handlers read that
    // is declared ABOVE this effect. The four later-declared values (hasVideo,
    // syncRefPlayback, handleShuttlePause, seekTo) cannot appear here — they would
    // hit the temporal dead zone at render time — so they flow through
    // deckLinkLatestRef instead. Before this, the listeners held stale closures:
    // e.g. toggling split-screen mid-playback was invisible to the ref-sync block
    // until some unrelated dep changed. formatTimecode is module-scope (stable);
    // refs and setState setters are exempt.
  }, [isNativeActive, clipFps, duration, clipDuration, safeClip?.start_tc,
    splitScreenMode, refClip, updateProgressBar, revDbg, stopReverseShuttle]);

  // Request current held frame from Native Engine when activated
  useEffect(() => {
    if (isNativeActive) {
      nativeStreamRef.current?.sendCommand({ cmd: 'request_frame' });
    }
  }, [isNativeActive]);

  // ─── Close handler: stop Camera Stream + DeckLink + close scope monitor ───
  const handleClose = useCallback(() => {
    // 0. Stop live webcam / capture card tracks & IP camera
    if (ipCamImgRef.current) {
      try { ipCamImgRef.current.src = ''; } catch (e) {}
    }
    if (liveStreamRef.current) {
      try {
        liveStreamRef.current.getTracks().forEach(t => t.stop());
      } catch (e) {}
      liveStreamRef.current = null;
    }
    if (videoRef.current) {
      try {
        if (videoRef.current.srcObject) {
          videoRef.current.srcObject.getTracks().forEach(t => t.stop());
          videoRef.current.srcObject = null;
        }
        videoRef.current.pause();
      } catch (e) {}
    }
    if (refVideoRef.current) {
      try {
        refVideoRef.current.pause();
        refVideoRef.current.src = '';
      } catch (e) {}
    }

    // 1. Stop DeckLink engine in background (non-blocking, fire-and-forget)
    apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});

    // 2. Close external scope monitor window (2nd monitor)
    try {
      appShell.close_scopes_external();
    } catch (e) { /* silent */ }

    // 3. Hide Native Metal Viewport
    try {
      hideNativeViewport();
    } catch (e) { /* silent */ }

    // 4. Close modal immediately
    onClose();
  }, [onClose]);

  // ─── Auto-Match DeckLink Output Framerate & Sync Duration to Active Clip ───
  useEffect(() => {
    const fps = parseClipFps(clip);
    if (fps) {
      const bestMode = getBestDeckLinkMode(fps);
      setSelectedDeckLinkMode(bestMode);
    }
    const dur = parseClipDuration(clip, fps || 24);
    if (dur > 0) {
      setDuration(dur);
    }
  }, [clip]);

  // Maintain persistent low-latency WebSocket connection for DeckLink SDI stream
  useEffect(() => {
    if (!deckLinkActive) {
      if (deckLinkWsRef.current) {
        try { deckLinkWsRef.current.close(); } catch (e) {}
        deckLinkWsRef.current = null;
      }
      return;
    }

    let ws = null;
    let isDisposed = false;
    const connectDeckLinkWs = () => {
      if (isDisposed || !deckLinkActive) return;
      try {
        const ws = new WebSocket('ws://127.0.0.1:8000/api/decklink/ws');
        ws.binaryType = 'arraybuffer';
        deckLinkWsRef.current = ws;
        ws.onopen = () => {
          console.log('[DeckLink] WebSocket stream connected');
          deckLinkInFlightRef.current = 0;
        };
        ws.onmessage = (msg) => {
          if (msg.data === 'ACK') {
            deckLinkInFlightRef.current = Math.max(0, deckLinkInFlightRef.current - 1);
          }
        };
        ws.onclose = () => {
          deckLinkWsRef.current = null;
          deckLinkInFlightRef.current = 0;
          if (!isDisposed && deckLinkActive) {
            setTimeout(connectDeckLinkWs, 1000);
          }
        };
        ws.onerror = () => {
          try { ws.close(); } catch (e) {}
        };
      } catch (e) {
        if (!isDisposed && deckLinkActive) {
          setTimeout(connectDeckLinkWs, 1000);
        }
      }
    };
    connectDeckLinkWs();

    return () => {
      isDisposed = true;
      if (deckLinkWsRef.current) {
        try { deckLinkWsRef.current.close(); } catch (e) {}
        deckLinkWsRef.current = null;
      }
    };
  }, [deckLinkActive]);

  // Reset PBO state saat DeckLink nonaktif
  useEffect(() => {
    if (!deckLinkActive) {
      pboReadyRef.current = false;
      pboFlipRef.current = false;
    }
  }, [deckLinkActive]);

  // Probe available DeckLink devices on modal mount
  const probeDeckLink = useCallback(async () => {
    try {
      // 1. Query native Rust IPC for instant hardware listing
      const nativeDevs = await decklinkListDevices();
      if (Array.isArray(nativeDevs) && nativeDevs.length > 0) {
        setDeckLinkDevices(nativeDevs);
      }

      // 2. Query FastAPI for active session telemetry
      const r = await apiFetch('/api/decklink/devices');
      const d = await r.json();
      if (d.ok && Array.isArray(d.devices)) {
        setDeckLinkDevices(d.devices);
        if (d.active_session && d.active_session.is_streaming && typeof d.active_session.device_index === 'number' && d.active_session.device_index >= 0) {
          setDeckLinkActive(true);
          const mode = d.active_session.mode || (d.active_session.video_path ? 'ffmpeg_native' : 'websocket_push');
          setDeckLinkMode(mode);
          setSelectedDeckLinkIndex(d.active_session.device_index);
          try { localStorage.setItem('loaderflow_selected_decklink_index', String(d.active_session.device_index)); } catch (_) {}
          if (d.active_session.display_mode) {
            setSelectedDeckLinkMode(d.active_session.display_mode);
          }
        } else {
          setDeckLinkActive(false);
        }
      }
    } catch (e) {
      console.log('DeckLink probe:', e);
    }
  }, []);

  useEffect(() => {
    probeDeckLink();
  }, [probeDeckLink]);

  // ─── Single Source of Truth Reconciliation (get_status) ───
  // Local engine flags (nativeEngineRunning / deckLinkActive / deckLinkMode) are set
  // optimistically by start/pause handlers and can drift from the Rust engine's real
  // state (a swallowed setState, a cancelled effect, a clip-switch remount). get_status()
  // reads GLOBAL_DECKLINK_STATE — the ONE authoritative "is the engine streaming?" truth.
  // Poll it periodically and rewrite local flags to match, so transport gates and the
  // WS bridge never block on a stale false while the engine is actually running.
  useEffect(() => {
    if (!isTauri()) return;
    let disposed = false;
    let inFlight = false;

    const reconcile = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const res = await apiFetch('/api/decklink/status');
        const d = await res.json();
        if (disposed || !d || !d.ok) return;
        const streaming = Boolean(d.is_streaming);
        const sdiActive = Boolean(d.is_sdi_active);
        const mode = (d.mode && d.mode !== 'idle') ? d.mode : null;

        if (streaming) {
          // Engine is genuinely running → never let a stale false gate block transports.
          setNativeEngineRunning(true);
          // "wantsActive": a start was requested this session (auto-start key) or the user
          // already chose the SDI output. If the user deliberately toggled OFF (key nulled +
          // deckLinkActiveRef false) we must NOT yank the switch back on while the
          // fire-and-forget stop is still tearing the engine down.
          const wantsActive = (sdiStartedKeyRef.current !== null) || Boolean(deckLinkActiveRef.current);
          if (sdiActive && typeof d.device_index === 'number' && d.device_index >= 0) {
            if (wantsActive) {
              setDeckLinkActive(true);
              setSelectedDeckLinkIndex(d.device_index);
              try { localStorage.setItem('loaderflow_selected_decklink_index', String(d.device_index)); } catch (_) {}
            }
          } else {
            // Virtual viewport (macOS, device<0): SDI card is NOT active, but the engine runs.
            setDeckLinkActive(false);
          }
          if (mode) setDeckLinkMode(mode);
        } else if (!deckLinkLoadingRef.current) {
          // Engine stopped (or process reaped) and no start is in flight → converge down.
          setNativeEngineRunning(false);
          setDeckLinkActive(false);
          setDeckLinkMode(null);
        }
      } catch (_) { /* status unavailable → keep last known flags */ } finally {
        inFlight = false;
      }
    };

    reconcile();
    const timer = setInterval(reconcile, 1000);
    return () => { disposed = true; clearInterval(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Load all clips list when split mode opens (filtered strictly to video clips)
  useEffect(() => {
    const AUDIO_EXTS = ['.flac', '.wav', '.mp3', '.m4a', '.aac', '.aiff', '.ogg', '.wma'];
    const isAudioClip = (c) => {
      if (!c) return false;
      if (c.isAudio || c.is_audio || c.media_type === 'audio' || c.audioCategory) return true;
      const n = (c.name || c.file_name || '').toLowerCase();
      return AUDIO_EXTS.some(ext => n.endsWith(ext));
    };

    if (splitScreenMode && allClips.length === 0 && destDir) {
      import('../services/tauriMetadata').then(({ loadMetadata }) =>
        loadMetadata(destDir)
      ).then(d => {
          const all = d?.clips || [];
          // Strict audio exclusion: Split Screen requires video or visual frames
          const videoClips = all.filter(c => !isAudioClip(c));
          const others = videoClips.filter(c => !(c.id === clip?.id && c.name === clip?.name));
          const list = others.length > 0 ? others : videoClips;
          setAllClips(list);
          if (!refClip && list.length > 0) {
            // Pick most relevant adjacent clip in the same scene/sequence
            const curIdx = videoClips.findIndex(c => (c.id === clip?.id && c.name === clip?.name));
            let defaultChoice = list[0];
            if (curIdx > 0 && videoClips[curIdx - 1]) {
              defaultChoice = videoClips[curIdx - 1];
            } else if (curIdx >= 0 && curIdx < videoClips.length - 1 && videoClips[curIdx + 1]) {
              defaultChoice = videoClips[curIdx + 1];
            }
            setRefClip(defaultChoice);
          }
        })
        .catch(() => {});
    }
  }, [splitScreenMode, destDir, clip, refClip]);

  useEffect(() => {
    const AUDIO_EXTS = ['.flac', '.wav', '.mp3', '.m4a', '.aac', '.aiff', '.ogg', '.wma'];
    const isAudioClip = (c) => {
      if (!c) return false;
      if (c.isAudio || c.is_audio || c.media_type === 'audio' || c.audioCategory) return true;
      const n = (c.name || c.file_name || '').toLowerCase();
      return AUDIO_EXTS.some(ext => n.endsWith(ext));
    };
    if (splitScreenMode && !refClip && allClips.length > 0) {
      const validClips = allClips.filter(c => !isAudioClip(c));
      if (validClips.length > 0) {
        const curIdx = validClips.findIndex(c => (c.id === clip?.id && c.name === clip?.name));
        let defaultChoice = validClips[0];
        if (curIdx > 0 && validClips[curIdx - 1]) {
          defaultChoice = validClips[curIdx - 1];
        } else if (curIdx >= 0 && curIdx < validClips.length - 1 && validClips[curIdx + 1]) {
          defaultChoice = validClips[curIdx + 1];
        }
        setRefClip(defaultChoice);
      }
    }
  }, [splitScreenMode, refClip, allClips, clip]);

  // Resolve ref still URL whenever refClip changes
  useEffect(() => {
    refHasTextureRef.current = false;
    if (!refClip) { setRefStillUrl(null); return; }
    const rawCandidate =
      refClip.preview_still_paths?.lut1 ||
      refClip.still_paths?.lut1 ||
      refClip.preview_still_path ||
      refClip.still_path ||
      refClip.proxy_still_path ||
      refClip.stills?.lut1 ||
      refClip.lut1_still ||
      refClip.ingest_still_path ||
      null;
    if (!rawCandidate) { setRefStillUrl(null); return; }
    let s = String(rawCandidate).replace(/\\/g, '/');
    if (s.includes(':/')) {
      const parts = s.split(':/');
      s = '/' + parts[parts.length - 1].replace(/^\/+/, '');
    }
    const absPath = s.startsWith('/') ? s : (destDir ? `${destDir}/${s}` : s);
    setRefStillUrl(fileUrl(absPath, `dest_dir=${encodeURIComponent(destDir || '')}`));
  }, [refClip, destDir]);

  // ─── Absolute path resolution helper ───
  const resolveAbsPath = useCallback((p) => {
    if (!p) return null;
    let clean = String(p).replace(/\\/g, '/');
    if (destDir) {
      const cleanDest = String(destDir).replace(/\\/g, '/').replace(/\/$/, '');
      if (!clean.startsWith('/') && !clean.match(/^[a-zA-Z]:/)) {
        clean = `${cleanDest}/${clean.replace(/^\//, '')}`;
      } else if (!clean.startsWith(cleanDest)) {
        const knownFolders = ['/stills/', '/proxies/', '/ingested_raw/', '/ingested_audio/', '/reports/', '/session_looks/', '/transcoded/'];
        for (const folder of knownFolders) {
          const idx = clean.lastIndexOf(folder);
          if (idx !== -1) {
            clean = `${cleanDest}/${clean.substring(idx + 1)}`;
            break;
          }
        }
      }
    }
    return clean;
  }, [destDir]);

  // Load project session looks for reference playback and matching
  useEffect(() => {
    if (destDir) {
      apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(destDir)}`)
        .then(r => r.json())
        .then(d => {
          if (d.ok && d.looks) {
            setAllSessionLooks(d.looks);
          }
        })
        .catch(() => {});
    }
  }, [destDir]);

  // Multi-tier candidate resolution for Reference Clip playback in WebKit / AVPlayer
  const [refCandidateIdx, setRefCandidateIdx] = useState(0);

  const refVideoCandidates = useMemo(() => {
    if (!refClip) return [];
    const list = [];
    const seen = new Set();

    const pushCand = (rawPath, isWeb = false, label = '') => {
      if (!rawPath) return;
      const abs = resolveAbsPath(rawPath);
      if (!abs) return;
      const key = `${isWeb ? 'web:' : 'raw:'}${abs}`;
      if (seen.has(key)) return;
      seen.add(key);

      let url;
      if (isWeb) {
        url = `http://127.0.0.1:8000/api/file/web_video?path=${encodeURIComponent(abs)}`;
      } else {
        url = videoFileUrl(abs);
      }
      list.push({ path: abs, url, isWeb, label });
    };

    // Candidate 1: Standard proxy paths
    if (refClip.proxy_path_symlink) pushCand(refClip.proxy_path_symlink, false, 'Proxy Symlink');
    if (refClip.proxy_path) pushCand(refClip.proxy_path, false, 'Proxy Video');
    if (refClip.proxy_video_path) pushCand(refClip.proxy_video_path, false, 'Proxy Video Path');

    // Candidate 2: Ingested master file if browser-friendly video format (.mp4, .mov, .m4v, .webm)
    const master = refClip.ingested_path || refClip.path || '';
    if (master) {
      const lower = master.toLowerCase();
      if (['.mp4', '.m4v', '.mov', '.webm'].some(ext => lower.endsWith(ext))) {
        pushCand(master, false, 'Master Video');
      }
    }

    // Candidate 3: Backend web-compatible stream for proxy (fast on-the-fly H.264 MP4 if DNxHD/MXF)
    const primaryProxy = refClip.proxy_path || refClip.proxy_video_path || refClip.proxy_path_symlink;
    if (primaryProxy) {
      pushCand(primaryProxy, true, 'Web Proxy (H.264)');
    }

    // Candidate 4: Backend web-compatible stream for master if any
    if (master) {
      pushCand(master, true, 'Web Master (H.264)');
    }

    return list;
  }, [refClip, resolveAbsPath]);

  const [refPlayableOverrideUrl, setRefPlayableOverrideUrl] = useState(null);

  useEffect(() => {
    setRefCandidateIdx(0);
    setRefPlayableOverrideUrl(null);
    if (!refClip) return;
    const target = refClip.proxy_path || refClip.proxy_video_path || refClip.proxy_path_symlink || refClip.ingested_path;
    if (!target) return;
    const abs = resolveAbsPath(target);
    if (!abs) return;
    let cancelled = false;
    resolvePlayableMedia(abs, destDir).then(res => {
      if (cancelled) return;
      if (res.isFallback && res.url) {
        setRefPlayableOverrideUrl(res.url);
      }
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [refClip?.id, refClip?.name, refClip?.proxy_path, resolveAbsPath, destDir]);

  const activeRefCandidate = refVideoCandidates[refCandidateIdx] || null;
  const refVideoPath = activeRefCandidate?.path || null;
  const refVideoUrl = refPlayableOverrideUrl || activeRefCandidate?.url || null;
  const refHasVideo = Boolean(refVideoUrl);
  const refVideoFallbackNotice = useMemo(() => {
    if (refPlayableOverrideUrl) return 'Using hardware-accelerated web video';
    if (!activeRefCandidate) return null;
    if (refCandidateIdx > 0 || activeRefCandidate.isWeb) {
      return `Using fallback source: ${activeRefCandidate.label || 'Web Compatible Video'}`;
    }
    return null;
  }, [refPlayableOverrideUrl, activeRefCandidate, refCandidateIdx]);

  const refClipFps = useMemo(() => parseClipFps(refClip || {}), [refClip]);
  const refClipDuration = useMemo(() => parseClipDuration(refClip || {}, refClipFps), [refClip, refClipFps]);
  const [refDuration, setRefDuration] = useState(refClipDuration || 0);
  const effectiveRefDuration = (refDuration && refDuration > 0) ? refDuration : (refClipDuration || 0);
  const [refCurrentTime, setRefCurrentTime] = useState(0);

  useEffect(() => {
    refDurationRef.current = refDuration;
  }, [refDuration]);

  useEffect(() => {
    if (refClipDuration && isFinite(refClipDuration) && refClipDuration > 0) {
      setRefDuration(refClipDuration);
      refDurationRef.current = refClipDuration;
    }
  }, [refClipDuration]);

  // Zero-lag 60fps direct DOM updater for reference clip scrubber & thumb
  const updateRefProgressBar = useCallback((time) => {
    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : ((refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0)
        ? refVideoRef.current.duration
        : (refClipDuration || 100));

    if (dur > 0) {
      const pct = Math.min(100, Math.max(0, (time / dur) * 100));
      if (refProgressBarFillRef.current) {
        refProgressBarFillRef.current.style.width = `${pct}%`;
      }
      if (refPlayheadThumbRef.current) {
        refPlayheadThumbRef.current.style.left = `${pct}%`;
      }
    }
  }, [refClipDuration]);

  // Safe reference target calculation with positive modulo wrap-around for seamless looping
  const getSafeRefTargetTime = useCallback((targetTime, dur, fps = 24) => {
    const effectiveDur = (dur && isFinite(dur) && dur > 0)
      ? dur
      : ((refDurationRef.current && isFinite(refDurationRef.current) && refDurationRef.current > 0)
        ? refDurationRef.current
        : ((refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0)
          ? refVideoRef.current.duration
          : 100));
    if (effectiveDur <= 0) return 0;
    const safeMax = Math.max(0, effectiveDur - (0.5 / (fps || 24)));
    // Mathematical positive modulo: seamlessly loops short reference clips & handles negative offsets
    const modTime = ((targetTime % effectiveDur) + effectiveDur) % effectiveDur;
    return Math.min(modTime, safeMax);
  }, []);

  // Synchronize Reference Clip playback with Primary Clip (handling loop wrap-around & offset)
  const syncRefPlayback = useCallback((primaryTime, forceSeek = false) => {
    if (!isRefSyncLockedRef.current || !splitScreenMode || !refClip) return;
    const refVid = refVideoRef.current;
    const refDur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || 100);
    if (refDur <= 0) return;

    const fps = refClipFps || 24;
    const targetRefTime = getSafeRefTargetTime(primaryTime + refTimeOffsetRef.current, refDur, fps);

    // Update scrubber & timecode
    updateRefProgressBar(targetRefTime);
    if (refTimecodeDisplayRef.current) {
      refTimecodeDisplayRef.current.textContent = formatTimecode(targetRefTime, refClip?.start_tc, fps);
    }
    setRefCurrentTime(targetRefTime);

    if (!refVid) return;

    const curRefVidTime = (typeof refVid.currentTime === 'number' && isFinite(refVid.currentTime)) ? refVid.currentTime : 0;
    const diff = Math.abs(curRefVidTime - targetRefTime);

    if (forceSeek || diff > 0.08) {
      if (refVid.seeking || isRefSeekingRef.current) {
        pendingRefSeekTargetRef.current = targetRefTime;
      } else {
        isRefSeekingRef.current = true;
        try {
          refVid.currentTime = targetRefTime;
        } catch (_) {
          isRefSeekingRef.current = false;
        }
      }
    }

    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
  }, [splitScreenMode, refClip, refDuration, refClipFps, getSafeRefTargetTime, updateRefProgressBar]);

  // Initialize reference clip playback state when refClip changes
  useEffect(() => {
    setIsRefPlaying(false);
    isRefPlayingRef.current = false;
    if (refVideoRef.current && !refVideoRef.current.paused) {
      try { refVideoRef.current.pause(); } catch (_) {}
    }

    setRefCandidateIdx(0);
    setRefTimeOffset(0);
    refTimeOffsetRef.current = 0;
    refSourceIsVideoRef.current = false;

    if (refClip) {
      const fps = refClipFps || 24;
      const computedDur = parseClipDuration(refClip, fps) || 0;
      setRefDuration(computedDur);
      refDurationRef.current = computedDur;

      isRefSeekingRef.current = false;
      pendingRefSeekTargetRef.current = null;
      lastUploadedRefTimeRef.current = -1;
      refHasTextureRef.current = false;
      refImageElementRef.current = null;

      const initialTime = 0;
      setRefCurrentTime(initialTime);
      updateRefProgressBar(initialTime);
      if (refTimecodeDisplayRef.current) {
        refTimecodeDisplayRef.current.textContent = formatTimecode(initialTime, refClip?.start_tc, fps);
      }

      if (refVideoRef.current && refVideoRef.current.readyState >= 1) {
        try { refVideoRef.current.currentTime = initialTime; } catch (_) {}
      }

      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
    } else {
      setRefDuration(0);
      refDurationRef.current = 0;
      setRefCurrentTime(0);
      updateRefProgressBar(0);
      isRefSeekingRef.current = false;
      pendingRefSeekTargetRef.current = null;
      lastUploadedRefTimeRef.current = -1;
      refHasTextureRef.current = false;
      refImageElementRef.current = null;
    }
  }, [refClip, refClipFps, updateRefProgressBar]);

  // Parse saved session looks for reference clip
  const refSessionLook = useMemo(() => {
    if (!refClip) return null;
    const cid = refClip.id || refClip.name;
    const cstem = (refClip.name || '').replace(/\.[^/.]+$/, '');
    const saved = allSessionLooks[cid] || allSessionLooks[refClip.name] || allSessionLooks[cstem] || refClip.cdl_data || refClip.cdl_look || {};
    return {
      slope: saved.slope || [1.0, 1.0, 1.0],
      offset: saved.offset || [0.0, 0.0, 0.0],
      power: saved.power || [1.0, 1.0, 1.0],
      saturation: saved.saturation !== undefined ? saved.saturation : 1.0,
      exposure: saved.exposure !== undefined ? saved.exposure : 0.0,
      contrast: saved.contrast !== undefined ? saved.contrast : 1.0,
      pivot: saved.pivot !== undefined ? saved.pivot : 0.18,
      temperature: saved.temperature !== undefined ? saved.temperature : 0.0,
      tint: saved.tint !== undefined ? saved.tint : 0.0,
      highlights: saved.highlights !== undefined ? saved.highlights : 0.0,
      shadows: saved.shadows !== undefined ? saved.shadows : 0.0,
      custom_lut_path: saved.custom_lut_path || null,
      custom_lut_mix: saved.custom_lut_mix !== undefined ? saved.custom_lut_mix : 1.0,
      log_format: saved.log_format || '',
      isGraded: Boolean(
        saved.slope || saved.offset || saved.power || saved.exposure || 
        (saved.contrast !== undefined && saved.contrast !== 1.0) || 
        (saved.saturation !== undefined && saved.saturation !== 1.0) || 
        saved.temperature || saved.tint || saved.custom_lut_path
      )
    };
  }, [refClip, allSessionLooks]);

  // ─── Upload Native 3D LUT Texture Buffer into WebGL2 Pipeline (Hardware Trilinear) ───
  const uploadLutTexture = useCallback((gl, lutData, targetLutTex = null) => {
    if (!gl || !lutData) return;
    try {
      let tex = targetLutTex || glLutTextureRef.current;
      if (!tex) {
        tex = gl.createTexture();
        if (!targetLutTex) glLutTextureRef.current = tex;
      }
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_3D, tex);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage3D(
        gl.TEXTURE_3D,
        0,
        gl.RGBA,
        lutData.size,
        lutData.size,
        lutData.size,
        0,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        lutData.raw3DData
      );
      gl.activeTexture(gl.TEXTURE0);
    } catch (e) {
      console.warn('uploadLutTexture error:', e);
    }
  }, []);

  // ─── Upload 1D Color Curves Texture Buffer into WebGL Pipeline (Zero-alloc, sub-millisecond) ───
  const uploadCurveTexture = useCallback((gl, c = null, targetCurveTex = null) => {
    if (!gl) return;
    try {
      let tex = targetCurveTex || glCurveTextureRef.current;
      if (!tex) {
        tex = gl.createTexture();
        if (!targetCurveTex) glCurveTextureRef.current = tex;
      }
      const targetCurves = c || curvesRef.current || DEFAULT_CURVES;
      const lutR = buildSplineLUT(targetCurves.red);
      const lutG = buildSplineLUT(targetCurves.green);
      const lutB = buildSplineLUT(targetCurves.blue);
      const lutM = buildSplineLUT(targetCurves.master);

      const texData = curveTexDataRef.current || new Uint8Array(256 * 4);
      curveTexDataRef.current = texData;

      for (let i = 0; i < 256; i++) {
        texData[i * 4 + 0] = Math.round(lutR[i] * 255.0);
        texData[i * 4 + 1] = Math.round(lutG[i] * 255.0);
        texData[i * 4 + 2] = Math.round(lutB[i] * 255.0);
        texData[i * 4 + 3] = Math.round(lutM[i] * 255.0);
      }
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, texData);
      gl.activeTexture(gl.TEXTURE0);
    } catch (e) {
      console.warn('uploadCurveTexture error:', e);
    }
  }, []);

  // ─── Dimension-Aware Direct WebGL Texture Uploader (SpeedFlow Zero-Copy texImage2D Pattern) ───
  const uploadSourceTexture = useCallback((gl, source, isPlayback = false, targetTex = null) => {
    const tex = targetTex || glTextureRef.current;
    if (!gl || !source || !tex) return false;
    try {
      // Guard against uploading during seek or pipeline flush (prevents blank/black frames)
      if (source.tagName === 'VIDEO' && ((isPlayback && source.seeking) || source.readyState < 2 || source.videoWidth <= 0)) return false;
      if (source.tagName === 'IMG' && source.naturalWidth === 0 && source.width === 0) return false;
      const w = source.videoWidth || source.naturalWidth || source.width || 0;
      const h = source.videoHeight || source.naturalHeight || source.height || 0;
      if (w <= 0 || h <= 0) return false;

      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      if (!targetTex) {
        isCurrentTextureBGRA.current = false;
      }
      const widthChanged = (targetTex ? false : (glTextureWidthRef.current !== w || glTextureHeightRef.current !== h));
      if (widthChanged || !isPlayback) {
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
        if (!targetTex) {
          glTextureWidthRef.current = w;
          glTextureHeightRef.current = h;
        }
      } else {
        try {
          gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, source);
        } catch (_) {
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
        }
      }
      return true;
    } catch (err) {
      console.warn('uploadSourceTexture error:', err);
      return false;
    }
  }, []);

  // ─── Option B: upload a raw preview frame received from the C++ engine (WS 8765) ───
  const uploadNativeFrameTexture = useCallback((gl, frame) => {
    const tex = glTextureRef.current;
    if (!gl || !tex || !frame || !frame.data) return false;
    const { width: w, height: h, data, flip, format } = frame;
    if (!w || !h) return false;
    try {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, !!flip);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
      glTextureWidthRef.current = w;
      glTextureHeightRef.current = h;
      isCurrentTextureBGRA.current = format === 1;
      return true;
    } catch (err) {
      console.warn('uploadNativeFrameTexture error:', err);
      return false;
    }
  }, []);

  // ─── Unload / Clear Active 3D LUT ───
  const handleUnloadCube = useCallback(() => {
    userExplicitlyUnloadedLutRef.current = true;
    setCustomLutName(null);
    setCustomLutPath(null);
    setCustomLutSize(0);
    setCustomLutEnabled(false);
    setCustomLutMode('none');
    setCustomLutMix(1.0);
    cachedLutDataRef.current = null;
    markDirty();
    setScopeTrigger(prev => prev + 1);
  }, [markDirty]);

  // ─── Load LUT from path (Library / Custom) ───
  const handleSelectLutPath = useCallback(async (lutPath) => {
    if (!lutPath) {
      handleUnloadCube();
      return;
    }
    // A camera IDT maps Log/RAW to Rec.709. LoaderFlow's proxy has already had that transform
    // baked in (and, when lut1_name is present, the selected LUT is already in the proxy).
    // Applying it again is what makes a correctly exposed BRAW shot turn neon.
    if (isCameraIdtLut(lutPath) && hasDevelopedSource(safeClip)) {
      setPlaybackToast('⚠️ Proxy sudah Rec.709 · IDT kamera tidak diterapkan (hindari double transform)');
      setTimeout(() => setPlaybackToast(null), 5000);
      return;
    }
    userExplicitlyUnloadedLutRef.current = false;
    try {
      const res = await apiFetch(`/api/file?path=${encodeURIComponent(lutPath)}`);
      if (!res.ok) throw new Error(`Could not read LUT file: ${res.statusText}`);
      const text = await res.text();
      const parsed = parseCubeFile(text, lutPath);
      const gl = glContextRef.current;
      if (gl) {
        uploadLutTexture(gl, parsed);
      }
      cachedLutDataRef.current = parsed;
      const baseName = lutPath.replace(/\\/g, '/').split('/').pop();
      setCustomLutName(baseName);
      setCustomLutPath(lutPath);
      setCustomLutSize(parsed.size);
      setCustomLutEnabled(true);
      setCustomLutMode('selected');
      markDirty();
      setScopeTrigger(prev => prev + 1);
    } catch (err) {
      setPlaybackToast(`❌ Error loading LUT: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    }
  }, [handleUnloadCube, markDirty, uploadLutTexture]);

  // ─── Media path resolution ───
  const [mainCandidateIdx, setMainCandidateIdx] = useState(0);
  const [mainPlayableOverrideUrl, setMainPlayableOverrideUrl] = useState(null);

  const getVideoPath = useCallback(() => {
    if (isLiveMode) return null;
    if (proxyGenerated) return resolveAbsPath(proxyGenerated);
    if (safeClip.proxy_path_symlink) return resolveAbsPath(safeClip.proxy_path_symlink);
    if (safeClip.proxy_path) return resolveAbsPath(safeClip.proxy_path);
    const master = safeClip.ingested_path || safeClip.path || '';
    const absMaster = resolveAbsPath(master);
    if (absMaster && ['.mov', '.mp4', '.m4v', '.mxf', '.mkv', '.avi', '.ts', '.webm'].some(e => absMaster.toLowerCase().endsWith(e))) {
      return absMaster;
    }
    return null;
  }, [proxyGenerated, safeClip, resolveAbsPath, isLiveMode]);

  const mainVideoCandidates = useMemo(() => {
    if (isLiveMode || !safeClip) return [];
    const list = [];
    const seen = new Set();

    const pushCand = (rawPath, isWeb = false, label = '') => {
      if (!rawPath) return;
      const abs = resolveAbsPath(rawPath);
      if (!abs) return;
      const key = `${isWeb ? 'web:' : 'raw:'}${abs}`;
      if (seen.has(key)) return;
      seen.add(key);

      let url;
      if (isWeb) {
        const destParam = destDir ? `&dest_dir=${encodeURIComponent(destDir)}` : '';
        url = `http://127.0.0.1:8000/api/file/web_video?path=${encodeURIComponent(abs)}${destParam}`;
      } else {
        url = videoFileUrl(abs, '', destDir);
      }
      list.push({ path: abs, url, isWeb, label });
    };

    const primaryProxy = proxyGenerated || safeClip.proxy_path || safeClip.proxy_video_path || safeClip.proxy_path_symlink;

    // On Windows/Linux, Chromium cannot decode ProRes/DNxHD .mov files natively.
    // Prioritize the ultrafast H.264 Web Proxy candidate so playback works out-of-the-box!
    if (!isMac && primaryProxy && (primaryProxy.toLowerCase().endsWith('.mov') || primaryProxy.toLowerCase().endsWith('.mxf'))) {
      pushCand(primaryProxy, true, 'Web Proxy (H.264)');
    }

    if (proxyGenerated) pushCand(proxyGenerated, false, 'Generated Proxy');
    if (safeClip.proxy_path_symlink) pushCand(safeClip.proxy_path_symlink, false, 'Proxy Symlink');
    if (safeClip.proxy_path) pushCand(safeClip.proxy_path, false, 'Proxy Video');
    if (safeClip.proxy_video_path) pushCand(safeClip.proxy_video_path, false, 'Proxy Video Path');

    const master = safeClip.ingested_path || safeClip.path || '';
    if (master) {
      const lower = master.toLowerCase();
      // Only push master if it is a standard natively-decodable web container
      if (['.mp4', '.m4v', '.mov', '.webm'].some(ext => lower.endsWith(ext))) {
        // On Windows/Linux a high-res master loads *without* error (no onError) but only runs
        // at 1–2 fps, so it used to win this race silently and hide a broken proxy. Keeping it
        // out of the list lets the video's onError chain reach handleAutoProxyFallback(), which
        // builds a real 720p H.264 proxy. The RAW only comes back once generation has failed.
        // macOS decodes 4K/ProRes natively (AVFoundation HW), so it keeps the previous order.
        if (isMac) {
          pushCand(master, false, 'Master Video');
          pushCand(master, true, 'Web Master (H.264)');
        } else if (!isHighResMaster(safeClip) || proxyGenFailed) {
          pushCand(master, true, 'Web Master (H.264)');
          pushCand(master, false, 'Master Video');
        }
      }
    }

    if (primaryProxy) {
      pushCand(primaryProxy, true, 'Web Proxy (H.264)');
    }
    return list;
  }, [proxyGenerated, safeClip, resolveAbsPath, isLiveMode, isMac, destDir, proxyGenFailed]);

  // Reset candidate index strictly when clip identity changes
  useEffect(() => {
    setMainCandidateIdx(0);
    setMainPlayableOverrideUrl(null);
    generatingProxyRef.current = false;
    setProxyGenFailed(false);
  }, [safeClip?.id, safeClip?.name]);

  // Clear playable override when advancing candidate so next candidate url can be used
  useEffect(() => {
    setMainPlayableOverrideUrl(null);
  }, [mainCandidateIdx]);

  const activeMainCandidate = mainVideoCandidates[mainCandidateIdx] || null;
  const rawVideoPath = activeMainCandidate?.path || getVideoPath();

  useEffect(() => {
    if (!rawVideoPath || isLiveMode || activeMainCandidate?.isWeb) {
      setMainPlayableOverrideUrl(null);
      return;
    }
    let cancelled = false;
    resolvePlayableMedia(rawVideoPath, destDir).then(res => {
      if (cancelled) return;
      if (res.isFallback && res.url) {
        setMainPlayableOverrideUrl(res.url);
      }
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [rawVideoPath, activeMainCandidate?.isWeb, isLiveMode, destDir]);

  const videoPath = rawVideoPath;
  videoPathRef.current = videoPath;
  const hasVideo = isLiveMode || Boolean(videoPath);
  const videoUrl = (!isLiveMode && hasVideo) ? (mainPlayableOverrideUrl || activeMainCandidate?.url || videoFileUrl(videoPath)) : null;

  // Friendly 'Preparing proxy' notice while the web-compatible transcode streams its first frames.
  const preparingProxyToastRef = useRef(false);
  useEffect(() => {
    if (!hasVideo) return;
    if (activeMainCandidate?.isWeb || (mainPlayableOverrideUrl && !generatingProxyRef.current)) {
      const t = setTimeout(() => {
        if (videoRef.current) {
          if (videoRef.current.readyState >= 2) return;
          preparingProxyToastRef.current = true;
          setPlaybackToast('⏳ Preparing H.264 web proxy (cached)…');
        }
      }, 700);
      return () => clearTimeout(t);
    }
    return undefined;
  }, [mainCandidateIdx, rawVideoPath, activeMainCandidate?.isWeb, mainPlayableOverrideUrl, hasVideo]);

  const stillPath = useMemo(() => {
    if (isLiveMode) return null;
    const p = safeClip.proxy_still_path ||
      safeClip.still_path ||
      safeClip.thumbnail_path ||
      safeClip.thumbnail ||
      (safeClip.still_paths && (safeClip.still_paths.log || safeClip.still_paths.lut1 || safeClip.still_paths.lut2)) ||
      (safeClip.preview_still_paths && (safeClip.preview_still_paths.log || safeClip.preview_still_paths.lut1 || safeClip.preview_still_paths.lut2)) ||
      safeClip.log_still ||
      safeClip.preview_still_path ||
      safeClip.lut1_still ||
      (safeClip.stills && (safeClip.stills.log || safeClip.stills.lut1)) ||
      safeClip.ingest_still_path;
    return p ? resolveAbsPath(p) : null;
  }, [safeClip, resolveAbsPath, isLiveMode]);

  const logStillPath = useMemo(() => {
    if (isLiveMode) return null;
    const p = (safeClip.still_paths && safeClip.still_paths.log) ||
      (safeClip.preview_still_paths && safeClip.preview_still_paths.log) ||
      safeClip.log_still ||
      (safeClip.stills && safeClip.stills.log) ||
      safeClip.ingest_still_path ||
      safeClip.still_path;
    return p ? resolveAbsPath(p) : stillPath;
  }, [safeClip, resolveAbsPath, stillPath, isLiveMode]);

  const isBraw = !isLiveMode && ((safeClip.ingested_path || safeClip.name || '').toLowerCase().endsWith('.braw') || logFormat === 'bmd_gen5' || (safeClip.camera_model && safeClip.camera_model.toUpperCase().includes('BLACKMAGIC')));
  const isRawOrLog = isLiveMode || isBraw || Boolean(logFormat) || (safeClip.camera_model && !['REC709', 'STANDARD'].includes((safeClip.color_space || '').toUpperCase()));
  const activeStillPath = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;

  const getDisplayStillUrl = useCallback(() => {
    if (!activeStillPath) return null;
    return fileUrl(activeStillPath, '', destDir);
  }, [activeStillPath, destDir]);

  // Stable memoized URL used directly as useEffect dependency (Never reload image on viewMode toggle!)
  const displayStillUrl = useMemo(() => {
    if (!activeStillPath) return null;
    return fileUrl(activeStillPath, '', destDir);
  }, [activeStillPath, destDir]);

  const clipId = safeClip.id || safeClip.name;

  // ─── Auto-Start Native Viewport Engine in Tauri (Virtual Viewport / DeckLink SDI) ───
  useEffect(() => {
    if (!isTauri() || !hasVideo || !videoPath) return;

    // On Windows/Linux, there is no CAMetalLayer virtual viewport.
    // Only send decklink/start with video_path if an actual SDI hardware card is confirmed active.
    // NOTE: we intentionally include deckLinkActive + selectedDeckLinkIndex in deps so this
    // effect re-fires once probeDeckLink() finishes its async query and sets deckLinkActive=true.
    // Without this, the effect would fire once (when the modal mounts) before the probe resolves,
    // see deckLinkActive=false, bail out early, and never update st.video_path in the Rust state —
    // leaving the engine permanently stuck showing the initial still thumbnail.
    if (!isMac && (!deckLinkActive || selectedDeckLinkIndex < 0)) return;

    let cancelled = false;

    const startNative = async () => {
      try {
        const resolvedVideo = resolveAbsPath(videoPath) || videoPath;
        const activeStill = activeStillPath ? (resolveAbsPath(activeStillPath) || activeStillPath) : null;
        const targetDevIndex = deckLinkActive ? selectedDeckLinkIndex : -1;

        const startKey = `${resolvedVideo}|${targetDevIndex}`;
        // If toggle already started this exact video+device, skip the re-fire that
        // would clobber with is_paused:true@0 (the original "stuck still" bug).
        if (sdiStartedKeyRef.current === startKey) {
          console.log('[Native Viewport] Skip re-fire; start already issued for:', startKey);
          return;
        }

        // This effect re-fires when deckLinkActive flips true (after probe, or after
        // handleToggleDeckLink already issued its own /start). A blind second /start
        // with is_paused:true + start_time:0.0 forces the engine back onto the still
        // thumbnail — the "SDI stuck after first call" bug. If a live session already
        // serves this same video, adopt it instead of restarting.
        try {
          const stRes = await apiFetch('/api/decklink/status');
          const stData = await stRes.json();
          if (stData && stData.ok && stData.is_streaming && stData.video_path) {
            const norm = (p) => String(p).replace(/\\/g, '/').toLowerCase();
            if (norm(stData.video_path) === norm(resolvedVideo)) {
              sdiStartedKeyRef.current = startKey;
              setNativeEngineRunning(true);
              setDeckLinkMode(stData.mode || 'ffmpeg_native');
              console.log('[Native Viewport] Adopting live SDI session (no restart)');
              return;
            }
          }
        } catch (_) { /* status unavailable → fall through to start */ }

        const payload = {
          device_index: targetDevIndex,
          display_mode: selectedDeckLinkMode || '1080p25',
          video_path: resolvedVideo,
          still_path: activeStill,
          loop: isLooping,
          start_time: 0.0,
          is_paused: true,
          view_mode: viewMode,
          bypass: bypass,
          zebra_mode: zebraMode,
          log_format: logFormat,
          exposure: exposure,
          contrast: contrast,
          pivot: pivot,
          temperature: temperature,
          tint: tint,
          highlights: highlights,
          shadows: shadows,
          cdl_slope: slope,
          cdl_offset: offset,
          cdl_power: power,
          cdl_saturation: saturation,
          lut_path: (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null,
          lut_mix: customLutMix,
          curves: curves,
          bgra_native: true,
          sync_offset_frames: sdiSyncOffset,
        };

        const res = await apiFetch('/api/decklink/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (cancelled) return;

        if (data.ok) {
          setNativeEngineRunning(true);
          setDeckLinkMode(data.mode || 'ffmpeg_native');
          console.log('[Native Viewport] C++ engine active (device_index:', targetDevIndex, ')');
        }
      } catch (err) {
        console.warn('[Native Viewport] Engine auto-start error:', err);
      }
    };

    startNative();

    return () => {
      cancelled = true;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [videoPath, hasVideo, deckLinkActive, selectedDeckLinkIndex]);


  // ─── Enumerate Live Video Inputs (Webcams, Capture Cards & SDI In) ───
  useEffect(() => {
    if (!isLiveMode) return;
    let isDisposed = false;

    const enumerateInputs = async () => {
      let allInputs = [];

      // 1. One-time AVFoundation device label unlock in WebKit
      if (typeof navigator !== 'undefined' && navigator.mediaDevices) {
        try {
          const initialDevs = await navigator.mediaDevices.enumerateDevices();
          const hasHiddenLabels = initialDevs.some(d => d.kind === 'videoinput' && !d.label);
          if (hasHiddenLabels && navigator.mediaDevices.getUserMedia) {
            try {
              const probeStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
              probeStream.getTracks().forEach(t => t.stop());
            } catch (err) {
              console.warn('[LiveFeed] Initial camera permission unlock:', err);
            }
          }
        } catch (e) {
          console.warn('[LiveFeed] Device label unlock check:', e);
        }
      }

      // 2. Discover AVFoundation video devices
      let videoDevs = [];
      if (typeof navigator !== 'undefined' && navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
        try {
          const devices = await navigator.mediaDevices.enumerateDevices();
          videoDevs = devices.filter(d => d.kind === 'videoinput');
        } catch (e) {
          console.error('[LiveFeed] enumerateDevices error', e);
        }
      }

      // 3. Query native DeckLink hardware devices
      let dlDevices = [];
      try {
        const nativeDevs = await decklinkListDevices();
        if (Array.isArray(nativeDevs)) dlDevices = nativeDevs;
      } catch (e) {}

      if (dlDevices.length === 0) {
        try {
          const res = await apiFetch('/api/decklink/devices');
          const data = await res.json();
          if (data.ok && Array.isArray(data.devices)) dlDevices = data.devices;
        } catch (e) {}
      }

      // 4. Map DeckLink channels (0 to 7) to AVFoundation video inputs
      const matchedDeviceIds = new Set();
      if (dlDevices.length > 0) {
        dlDevices.filter(d => d.can_input !== false).forEach(d => {
          const channelNum = d.index + 1;
          const avMatch = videoDevs.find(vd =>
            vd.label && (
              vd.label.includes(`(${channelNum})`) ||
              vd.label.includes(`Quad ${channelNum}`) ||
              vd.label.toLowerCase().includes(d.name.toLowerCase())
            )
          );

          if (avMatch) {
            matchedDeviceIds.add(avMatch.deviceId);
            allInputs.push({
              deviceId: avMatch.deviceId,
              index: d.index,
              name: `🎬 ${d.name} (SDI In)`,
              is_decklink: true
            });
          } else {
            allInputs.push({
              deviceId: `decklink_${d.index}`,
              index: d.index,
              name: `🎬 ${d.name} (SDI In)`,
              is_decklink: true
            });
          }
        });
      }

      // 5. Add any remaining non-DeckLink webcams/virtual cameras
      videoDevs.forEach((d, idx) => {
        if (!matchedDeviceIds.has(d.deviceId)) {
          const isDeckLinkDev = d.label && d.label.toLowerCase().includes('decklink');
          if (isDeckLinkDev) {
            allInputs.push({
              deviceId: d.deviceId || `cam_${idx}`,
              name: `🎬 ${d.label} (SDI In)`,
              is_decklink: true
            });
          } else {
            allInputs.push({
              deviceId: d.deviceId || `cam_${idx}`,
              name: d.label ? `📷 ${d.label}` : `📷 Video Input ${idx + 1}`,
              is_webcam: true
            });
          }
        }
      });

      allInputs.push({
        deviceId: 'default_dummy',
        name: '📺 Cinema SMPTE Color Bars (Test Generator)',
        is_dummy: true
      });

      allInputs.push({
        deviceId: 'ip_camera_dahua_sub',
        name: '📹 Dahua CCTV (Low-Latency Sub Stream 704x576)',
        is_ip_camera: true,
        rtsp_url: 'rtsp://admin:Bond0707@192.168.1.108:554/cam/realmonitor?channel=1&subtype=1'
      });

      allInputs.push({
        deviceId: 'ip_camera_dahua_main',
        name: '📹 Dahua CCTV (HD Main Stream 1080p)',
        is_ip_camera: true,
        rtsp_url: 'rtsp://admin:Bond0707@192.168.1.108:554/cam/realmonitor?channel=1&subtype=0'
      });

      if (!isDisposed) {
        setInputDevices(allInputs);
        setSelectedInputDeviceId(prev => {
          const exists = allInputs.some(d => d.deviceId === prev);
          if (exists && prev) return prev;
          const firstDeckLink = allInputs.find(d => d.is_decklink);
          if (firstDeckLink) return firstDeckLink.deviceId;
          const firstRealWebcam = allInputs.find(d => d.is_webcam && !d.is_ip_camera && !d.is_dummy);
          if (firstRealWebcam) return firstRealWebcam.deviceId;
          return 'default_dummy';
        });
      }
    };

    enumerateInputs();

    return () => {
      isDisposed = true;
    };
  }, [isLiveMode]);

  // ─── Attach Live Camera Stream to videoRef ───
  useEffect(() => {
    if (!isLiveMode) return;
    let isDisposed = false;
    let stream = null;

    const startCamera = async () => {
      if (!selectedInputDeviceId || selectedInputDeviceId === 'default_dummy') {
        if (ipCamImgRef.current) {
          try { ipCamImgRef.current.src = ''; } catch (_) {}
        }
        liveStreamRef.current = null;
        if (videoRef.current) videoRef.current.srcObject = null;
        const tcCanvas = getTestChartCanvas();
        const gl = glContextRef.current;
        if (gl && tcCanvas && glTextureRef.current) {
          uploadSourceTexture(gl, tcCanvas);
        }
        if (renderWebGLRef.current) renderWebGLRef.current();
        setScopeTrigger(prev => prev + 1);
        return;
      }

      // Handle IP Camera / CCTV Stream (Low Latency Sub-Stream & HD Main Stream)
      if (String(selectedInputDeviceId).startsWith('ip_camera_dahua')) {
        const found = inputDevices.find(d => d.deviceId === selectedInputDeviceId);
        const rtspParam = found?.rtsp_url ? `&rtsp_url=${encodeURIComponent(found.rtsp_url)}` : '';
        liveStreamRef.current = null;
        if (videoRef.current) videoRef.current.srcObject = null;
        if (ipCamImgRef.current) {
          ipCamImgRef.current.src = `/api/decklink/live/ip_camera_mjpeg?t=${Date.now()}${rtspParam}`;
        }
        setIsPlaying(true);
        setDuration(0);
        return;
      }

      if (ipCamImgRef.current) {
        try { ipCamImgRef.current.src = ''; } catch (_) {}
      }

      let targetDeviceId = selectedInputDeviceId;

      // If user selected a synthetic decklink_X ID, map to the AVFoundation videoinput device
      if (String(selectedInputDeviceId).startsWith('decklink_')) {
        const dIdx = parseInt(selectedInputDeviceId.replace('decklink_', ''), 10);
        const channelNum = dIdx + 1;
        try {
          const devs = await navigator.mediaDevices.enumerateDevices();
          const vInputs = devs.filter(d => d.kind === 'videoinput');
          const match = vInputs.find(d => d.label && (d.label.includes(`(${channelNum})`) || d.label.includes(`Quad ${channelNum}`)));
          if (match && match.deviceId) {
            targetDeviceId = match.deviceId;
          }
        } catch (e) {}
      }

      if (typeof navigator === 'undefined' || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        console.warn('[LiveFeed] navigator.mediaDevices.getUserMedia not supported in this environment');
        const tcCanvas = getTestChartCanvas();
        const gl = glContextRef.current;
        if (gl && tcCanvas && glTextureRef.current) {
          uploadSourceTexture(gl, tcCanvas);
        }
        if (renderWebGLRef.current) renderWebGLRef.current();
        setScopeTrigger(prev => prev + 1);
        return;
      }

      try {
        const isRealDeviceId = targetDeviceId && !targetDeviceId.startsWith('cam_') && !targetDeviceId.startsWith('decklink_');
        console.log('[LiveFeed] Requesting camera stream for targetDeviceId:', targetDeviceId, 'isRealDeviceId:', isRealDeviceId);
        const constraints = {
          video: isRealDeviceId
            ? { deviceId: { ideal: targetDeviceId }, width: { ideal: 1920 }, height: { ideal: 1080 } }
            : { width: { ideal: 1920 }, height: { ideal: 1080 } },
          audio: false
        };

        try {
          stream = await navigator.mediaDevices.getUserMedia(constraints);
        } catch (e1) {
          console.warn('[LiveFeed] Specific constraint failed, falling back to generic video: true', e1);
          stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
        }

        if (isDisposed) {
          if (stream) stream.getTracks().forEach(t => t.stop());
          return;
        }
        liveStreamRef.current = stream;

        const vTracks = stream.getVideoTracks();
        console.log('[LiveFeed] Live stream acquired! Active tracks:', vTracks.map(t => ({ label: t.label, readyState: t.readyState })));

        // Monitor if WebKit unexpectedly kills the track (capture failure)
        vTracks.forEach(track => {
          track.onended = () => {
            console.warn('[LiveFeed] Track ended. readyState:', track.readyState);
          };
        });

        // With stream actively granted, refresh device labels so hardware names show up accurately in dropdown
        if (!isDisposed) {
          try {
            const devs = await navigator.mediaDevices.enumerateDevices();
            const vInputs = devs.filter(d => d.kind === 'videoinput');
            if (!isDisposed && vInputs.some(d => d.label)) {
              setInputDevices(prev => {
                return prev.map(item => {
                  const isDeckLink = item.is_decklink || (item.name && item.name.toLowerCase().includes('decklink'));
                  const match = vInputs.find(v => v.deviceId === item.deviceId) || vInputs[0];
                  if (match && match.label && (item.is_webcam || isDeckLink)) {
                    return {
                      ...item,
                      deviceId: match.deviceId || item.deviceId,
                      name: match.label.toLowerCase().includes('decklink')
                        ? `🎬 ${match.label} (SDI In)`
                        : `📷 ${match.label}`
                    };
                  }
                  return item;
                });
              });
            }
          } catch (errLabels) {}
        }

        if (isDisposed) return;

        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          videoRef.current.onloadedmetadata = async () => {
            console.log('[LiveFeed] Video metadata loaded! Size:', videoRef.current.videoWidth, 'x', videoRef.current.videoHeight);
            try { await videoRef.current.play(); } catch (e) {}
            if (renderWebGLRef.current) renderWebGLRef.current();
            setScopeTrigger(prev => prev + 1);
          };
          videoRef.current.oncanplay = () => {
            if (renderWebGLRef.current) renderWebGLRef.current();
          };
          videoRef.current.onplaying = () => {
            if (renderWebGLRef.current) renderWebGLRef.current();
          };
          try {
            await videoRef.current.play();
          } catch (e) {}
        }
        setIsPlaying(true);
        setDuration(0);
      } catch (err) {
        console.warn('[LiveFeed] Camera access error:', err);
        setPlaybackToast(`⚠️ Live Camera: ${err.message || 'Displaying Cinema Test Pattern'}`);
        const tcCanvas = getTestChartCanvas();
        const gl = glContextRef.current;
        if (gl && tcCanvas && glTextureRef.current) {
          uploadSourceTexture(gl, tcCanvas);
        }
        if (renderWebGLRef.current) renderWebGLRef.current();
        setScopeTrigger(prev => prev + 1);
      }
    };

    startCamera();

    return () => {
      isDisposed = true;
      // Only stop the stream captured in THIS effect closure.
      // Do NOT stop liveStreamRef.current — it may already point to a newer stream
      // opened by the next effect run (when selectedInputDeviceId changes).
      if (stream) {
        try { stream.getTracks().forEach(t => t.stop()); } catch (e) {}
      }
      if (videoRef.current && videoRef.current.srcObject === stream) {
        videoRef.current.srcObject = null;
      }
    };
  }, [isLiveMode, selectedInputDeviceId]);

  // ─── Session Look Bank Management (Load / Recall / Delete) ───
  const fetchSessionBank = useCallback(async () => {
    if (!destDir) return;
    try {
      const res = await apiFetch(`/api/decklink/live/session_bank?project_path=${encodeURIComponent(destDir)}`);
      const data = await res.json();
      if (data.ok && Array.isArray(data.looks)) {
        setSessionLooks(data.looks);
      }
    } catch (e) {}
  }, [destDir]);

  useEffect(() => {
    fetchSessionBank();
  }, [fetchSessionBank]);

  const handleRecallLook = useCallback((look) => {
    if (!look) return;
    if (look.exposure !== undefined) setExposure(Number(look.exposure));
    if (look.contrast !== undefined) setContrast(Number(look.contrast));
    if (look.pivot !== undefined) setPivot(Number(look.pivot));
    if (look.temperature !== undefined) setTemperature(Number(look.temperature));
    if (look.tint !== undefined) setTint(Number(look.tint));
    if (look.highlights !== undefined) setHighlights(Number(look.highlights));
    if (look.shadows !== undefined) setShadows(Number(look.shadows));
    if (look.saturation !== undefined) setSaturation(Number(look.saturation));

    if (look.slope_r !== undefined || look.slope) {
      const r = look.slope_r !== undefined ? Number(look.slope_r) : (Array.isArray(look.slope) ? look.slope[0] : 1.0);
      const g = look.slope_g !== undefined ? Number(look.slope_g) : (Array.isArray(look.slope) ? look.slope[1] : 1.0);
      const b = look.slope_b !== undefined ? Number(look.slope_b) : (Array.isArray(look.slope) ? look.slope[2] : 1.0);
      setSlope([r, g, b]);
    }
    if (look.offset_r !== undefined || look.offset) {
      const r = look.offset_r !== undefined ? Number(look.offset_r) : (Array.isArray(look.offset) ? look.offset[0] : 0.0);
      const g = look.offset_g !== undefined ? Number(look.offset_g) : (Array.isArray(look.offset) ? look.offset[1] : 0.0);
      const b = look.offset_b !== undefined ? Number(look.offset_b) : (Array.isArray(look.offset) ? look.offset[2] : 0.0);
      setOffset([r, g, b]);
    }
    if (look.power_r !== undefined || look.power) {
      const r = look.power_r !== undefined ? Number(look.power_r) : (Array.isArray(look.power) ? look.power[0] : 1.0);
      const g = look.power_g !== undefined ? Number(look.power_g) : (Array.isArray(look.power) ? look.power[1] : 1.0);
      const b = look.power_b !== undefined ? Number(look.power_b) : (Array.isArray(look.power) ? look.power[2] : 1.0);
      setPower([r, g, b]);
    }

    if (look.lut_path) {
      handleSelectLutPath(look.lut_path);
      if (look.lut_mix !== undefined) setCustomLutMix(Number(look.lut_mix));
    } else {
      handleUnloadCube();
    }

    if (look.log_format) setLogFormat(look.log_format);
    setBypass(false);
    markDirty();
    setPlaybackToast(`🔄 Recalled Look: SC ${look.scene || '-'} / SH ${look.shot || '-'} / TK ${look.take || '-'}`);
    setTimeout(() => setPlaybackToast(null), 3500);
  }, [handleSelectLutPath, handleUnloadCube, markDirty]);

  const handleDeleteLook = useCallback(async (lookId) => {
    if (!destDir || !lookId) return;
    try {
      await apiFetch(`/api/decklink/live/session_bank/${encodeURIComponent(lookId)}?project_path=${encodeURIComponent(destDir)}`, {
        method: 'DELETE'
      });
      fetchSessionBank();
    } catch (e) {}
  }, [destDir, fetchSessionBank]);

  const handleGrabLiveLook = useCallback(async () => {
    setIsGrabbingStill(true);
    try {
      const canvas = canvasRef.current;
      if (!canvas) throw new Error('Canvas not ready');
      const imageBase64 = canvas.toDataURL('image/jpeg', 0.95);

      const res = await apiFetch('/api/decklink/live/grab_still', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_path: destDir,
          scene: slateScene || '1',
          shot: slateShot || '1',
          take: slateTake || '1',
          camera_label: slateCam || 'CAM_A',
          notes: slateNotes || '',
          exposure,
          contrast,
          pivot,
          temperature,
          tint,
          highlights,
          shadows,
          slope_r: slope[0],
          slope_g: slope[1],
          slope_b: slope[2],
          offset_r: offset[0],
          offset_g: offset[1],
          offset_b: offset[2],
          power_r: power[0],
          power_g: power[1],
          power_b: power[2],
          saturation,
          lut_name: customLutName || (customLutPath ? customLutPath.split(/[\\/]/).pop() : null),
          lut_path: customLutPath || null,
          lut_mix: customLutMix,
          log_format: logFormat || 'sony_slog3',
          image_base64: imageBase64
        })
      });
      const data = await res.json();
      if (data.ok) {
        setPlaybackToast(`📸 Look Saved! SC ${slateScene} / SH ${slateShot} (CDL & Still staged)`);
        setTimeout(() => setPlaybackToast(null), 4000);
        fetchSessionBank();
        if (onLookSaved) onLookSaved('live_feed', data.session_bank);
        // Auto-increment take number
        const currentTk = parseInt(slateTake, 10);
        if (!isNaN(currentTk)) {
          setSlateTake(String(currentTk + 1));
        }
      } else {
        setPlaybackToast(`⚠️ Failed to save look: ${data.error || 'Unknown error'}`);
        setTimeout(() => setPlaybackToast(null), 4000);
      }
    } catch (err) {
      setPlaybackToast(`⚠️ Capture error: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    } finally {
      setIsGrabbingStill(false);
    }
  }, [destDir, slateScene, slateShot, slateTake, slateCam, slateNotes, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, customLutName, customLutPath, customLutMix, logFormat, fetchSessionBank, onLookSaved]);

  // ─── Auto Color Match: current clip → reference clip ───
  const handleMatchShot = useCallback(async () => {
    if (!refClip) {
      setPlaybackToast('⚠️ Select a Reference Clip first in Split Screen mode.');
      setTimeout(() => setPlaybackToast(null), 3000);
      return;
    }

    const cleanCandidate = (p) => {
      if (!p) return null;
      let s = String(p).replace(/\\/g, '/');
      if (s.includes(':/')) {
        const parts = s.split(':/');
        s = '/' + parts[parts.length - 1].replace(/^\/+/, '');
      }
      return s;
    };

    // Both source and reference MUST be compared in the same domain (Production Look/LUT1 still):
    const srcRaw = cleanCandidate(
      clip.preview_still_paths?.lut1 ||
      clip.still_paths?.lut1 ||
      clip.preview_still_path ||
      clip.still_path ||
      (clip.stills && (clip.stills.lut1 || clip.stills.lut2)) ||
      clip.lut1_still ||
      clip.proxy_still_path ||
      stillPath
    );
    const srcStill = srcRaw ? (srcRaw.startsWith('/') ? srcRaw : `${destDir}/${srcRaw}`) : (stillPath || logStillPath);

    const refRaw = cleanCandidate(
      refClip.preview_still_paths?.lut1 ||
      refClip.still_paths?.lut1 ||
      refClip.preview_still_path ||
      refClip.still_path ||
      (refClip.stills && (refClip.stills.lut1 || refClip.stills.lut2)) ||
      refClip.lut1_still ||
      refClip.proxy_still_path ||
      refClip.ingest_still_path
    );
    const refStill = refRaw ? (refRaw.startsWith('/') ? refRaw : `${destDir}/${refRaw}`) : null;

    // Capture live video frame snapshots from active viewports if video elements are ready
    const captureVideoSnapshot = (vidEl) => {
      if (!vidEl || vidEl.readyState < 2 || vidEl.videoWidth === 0) return null;
      try {
        const c = document.createElement('canvas');
        c.width = 640;
        c.height = 360;
        const ctx = c.getContext('2d');
        ctx.drawImage(vidEl, 0, 0, 640, 360);
        return c.toDataURL('image/jpeg', 0.85);
      } catch (err) {
        console.warn('[MatchShot] Live frame capture warning:', err);
        return null;
      }
    };

    const srcBase64 = captureVideoSnapshot(videoRef.current);
    const refBase64 = captureVideoSnapshot(refVideoRef.current);

    if ((!srcBase64 && !srcStill) || (!refBase64 && !refStill)) {
      setPlaybackToast('❌ Source or Reference frame/still not found for Color Match.');
      setTimeout(() => setPlaybackToast(null), 4000);
      return;
    }
    setMatchLoading(true);
    setMatchResult(null);
    setPlaybackToast('🎯 Analyzing shots and computing Color Match...');
    try {
      const res = await apiFetch('/api/color/match_shot', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_still: srcStill,
          reference_still: refStill,
          source_base64: srcBase64,
          reference_base64: refBase64,
          log_format: logFormat || 'arri_logc3',
          dest_dir: destDir || null
        })
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Color match failed');
      // Reset extreme tint/temperature and exposure to clean baseline; apply balanced matched CDL values
      setTemperature(0.0);
      setTint(0.0);
      setExposure(0.0);
      if (d.slope) setSlope(d.slope);
      if (d.offset) setOffset(d.offset);
      if (d.power) setPower(d.power);
      if (d.saturation !== undefined) setSaturation(d.saturation);
      markDirty();
      setMatchResult({ ok: true, msg: `✅ Matched! ΔE: ${d.delta_e?.toFixed(2) ?? '—'}` });
      setPlaybackToast(`🎯 Color Match Applied (Balanced CDL)! ΔE ${d.delta_e?.toFixed(2) ?? '—'} → Check result in viewport.`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } catch (err) {
      setMatchResult({ ok: false, msg: `❌ ${err.message}` });
      setPlaybackToast(`❌ Color Match error: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setMatchLoading(false);
    }
  }, [refClip, logFormat, destDir, clip, stillPath, logStillPath, markDirty]);

  // ─── Quick 1-Click Proxy Generator for Live Playback ───
  const handleQuickTranscode = async () => {
    const masterSrc = resolveAbsPath(clip.ingested_path || clip.path);
    if (!masterSrc) {
      setPlaybackToast('❌ Master RAW file path could not be resolved');
      return;
    }

    setTranscodingProxy(true);
    setTranscodeProgress({ pct: 5, desc: 'Initializing camera RAW transcode pipeline...' });
    setPlaybackToast(null);

    try {
      const res = await apiFetch('/api/transcode_single', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          src_file: masterSrc,
          dest_dir: destDir,
          quality: 'proxy',
          resolution: '1080p',
          embed_sync_audio: true
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Transcode failed to start');

      const jobId = data.job_id;
      if (proxyPollIntervalRef.current) clearInterval(proxyPollIntervalRef.current);
      proxyPollIntervalRef.current = setInterval(async () => {
        try {
          const progRes = await apiFetch(`/api/status/${jobId}`);
          const prog = await progRes.json();

          if (prog.status === 'success' || prog.status === 'completed' || prog.progress >= 100) {
            stopProxyPoll();
            setTranscodeProgress({ pct: 100, desc: 'Complete! Linking 60fps live player...' });

            // Authoritative proxy path: run_transcode_single registers the finished proxy in
            // metadata.json, so read it back instead of guessing a file name.
            const metaRes = await apiFetch(`/api/metadata?dest_dir=${encodeURIComponent(destDir)}`);
            const metaData = metaRes.ok ? await metaRes.json() : null;
            const updated = metaData?.clips?.find(c => c.name === clip.name || c.id === clip.id);
            if (updated?.proxy_path) {
              setProxyGenerated(updated.proxy_path);
            }

            if (proxyToastTimeoutRef.current) clearTimeout(proxyToastTimeoutRef.current);
            proxyToastTimeoutRef.current = setTimeout(() => {
              setTranscodingProxy(false);
              setPlaybackToast('✅ Live 60fps Playback Active! Hit Spacebar to Play.');
              proxyToastTimeoutRef.current = setTimeout(() => setPlaybackToast(null), 4000);
            }, 800);
          } else if (prog.status === 'failed' || prog.status === 'error' || prog.status === 'cancelled') {
            stopProxyPoll();
            setTranscodingProxy(false);
            setPlaybackToast(`❌ Transcode error: ${prog.error || prog.description || 'Failed'}`);
          } else {
            setTranscodeProgress({
              pct: Math.max(5, Math.min(99, Math.round(prog.progress || 0))),
              desc: prog.description || 'Decoding RAW bitstream to playback proxy...'
            });
          }
        } catch (e) {
          stopProxyPoll();
          setTranscodingProxy(false);
          // Surface the failure: a swallowed error here is what hid a dead status endpoint.
          setPlaybackToast(`❌ Proxy status check failed: ${e.message}`);
        }
      }, 500);
    } catch (err) {
      setTranscodingProxy(false);
      setPlaybackToast(`❌ ${err.message}`);
    }
  };

  // ─── Fallback for exhausted playable candidates (priority: proxy → ffmpeg-playable raw → generate H.264 proxy) ───
  // Last-resort auto-generation: when neither the project proxy nor the master RAW is playable,
  // transcode a lightweight H.264 proxy directly into the LFS project proxies folder and play it.
  const handleAutoProxyFallback = async () => {
    // Terminal gate: once auto-generation has failed for this clip, never auto-retry —
    // otherwise a broken RAW decoder (e.g. RED red_transcoder missing/unrunnable on
    // Linux) spins the <video> onError -> fallback -> transcode -> fail loop every ~2s
    // ("GUI keeps forcing proxy rendering"). Reset happens on clip change, and the user
    // can always retry deliberately via the ⚡ Generate Proxy button.
    if (isLiveMode || generatingProxyRef.current || proxyGenFailed) return;
    const masterSrc = resolveAbsPath(safeClip.ingested_path || safeClip.path);
    if (!masterSrc) {
      setPlaybackToast('❌ No playable source found. Open the full Transcode panel to build a proxy.');
      return;
    }
    generatingProxyRef.current = true;
    setPlaybackToast('⚙️ No playable proxy: generating H.264 proxy…');
    try {
      const res = await apiFetch('/api/transcode_single', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          src_file: masterSrc,
          dest_dir: destDir,
          lut: null,
          engine: 'ffmpeg',
          quality: 'h264_proxy',
          resolution: '720p',
          rename_proxy: false,
          burn_in_metadata: false,
          embed_sync_audio: true
        })
      });
      const data = await res.json();
      if (!res.ok || !data.job_id) {
        generatingProxyRef.current = false;
        setProxyGenFailed(true);
        setPlaybackToast(`❌ Proxy generation failed: ${data.detail || 'unknown error'}`);
        return;
      }
      const jobId = data.job_id;
      setTranscodingProxy(true);
      setTranscodeProgress({ pct: 5, desc: 'Generating H.264 proxy for playback...' });
      if (proxyPollIntervalRef.current) clearInterval(proxyPollIntervalRef.current);
      proxyPollIntervalRef.current = setInterval(async () => {
        try {
          const progRes = await apiFetch(`/api/status/${jobId}`);
          const prog = await progRes.json();
          if (prog.status === 'success' || prog.status === 'completed' || prog.progress >= 100) {
            stopProxyPoll();
            setTranscodingProxy(false);
            // The backend registers the finished proxy as the clip's proxy_path in
            // metadata.json and keeps that clip's own extension (.mov for most camera
            // proxies), so a derived ".mp4" path usually would not exist on disk.
            let genProxy = null;
            try {
              const metaRes = await apiFetch(`/api/metadata?dest_dir=${encodeURIComponent(destDir)}`);
              if (metaRes.ok) {
                const metaData = await metaRes.json();
                const updated = metaData.clips?.find(c => c.name === safeClip.name || c.id === safeClip.id || c.ingested_path === masterSrc);
                if (updated?.proxy_path) genProxy = updated.proxy_path;
              }
            } catch (metaErr) {
              console.warn('[AutoProxyFallback] Could not read metadata for the proxy path:', metaErr);
            }
            if (!genProxy) {
              // Last-ditch guess for projects with no readable metadata: mirror the backend's
              // LFS layout (ingested_raw → proxies). The h264_proxy profile always writes .mp4.
              genProxy = masterSrc.replace('ingested_raw', 'proxies').replace(/\.[^/.]+$/, '') + '.mp4';
            }
            generatingProxyRef.current = false;
            setProxyGenFailed(false);
            setProxyGenerated(genProxy);
            setMainCandidateIdx(0);
            setMainPlayableOverrideUrl(null);
            setPlaybackToast('✅ H.264 proxy ready');
            setTimeout(() => setPlaybackToast(null), 3500);
          } else if (prog.status === 'failed' || prog.status === 'error' || prog.status === 'cancelled') {
            stopProxyPoll();
            setTranscodingProxy(false);
            generatingProxyRef.current = false;
            setProxyGenFailed(true);
            setPlaybackToast(`❌ Proxy generation failed: ${prog.error || prog.description || prog.status}`);
          } else {
            setTranscodeProgress({
              pct: Math.max(5, Math.min(99, Math.round(prog.progress || 0))),
              desc: prog.description || 'Transcoding to H.264 web proxy...'
            });
          }
        } catch (e) {
          stopProxyPoll();
          setTranscodingProxy(false);
          generatingProxyRef.current = false;
          setProxyGenFailed(true);
          setPlaybackToast(`❌ Proxy generation error: ${e.message}`);
        }
      }, 1000);
    } catch (e) {
      generatingProxyRef.current = false;
      setTranscodingProxy(false);
      setProxyGenFailed(true);
      setPlaybackToast(`❌ Proxy generation error: ${e.message}`);
    }
  };

  const fetchLuts = async (showSpin = false) => {
    if (showSpin) setIsLutRefreshing(true);
    try {
      const r = await apiFetch('/api/luts');
      if (r.ok) {
        const d = await r.json();
        if (d.luts) {
          setAvailableLuts(d.luts);
          // If no custom LUT loaded yet and not saved in look, auto-apply matching IDT LUT.
          // **Never on a proxy.** LoaderFlow already developed it; a camera IDT here is the
          // BRAW double-transform bug (BMD Gen5 Film-to-Video applied to a Rec.709 proxy).
          const hasBakedProxy = hasDevelopedSource(safeClip);
          if (!hasBakedProxy && !customLutPathRef.current && !savedLookLoadedRef.current && !userExplicitlyUnloadedLutRef.current) {
            const curFmt = logFormatRef.current;
            const camStr = `${clip?.camera_brand || ''} ${clip?.camera_model || ''} ${clip?.camera || ''} ${clip?.log_profile || ''} ${clip?.card || ''} ${clip?.name || ''} ${clip?.original_path || ''}`.toUpperCase();
            if (curFmt) {
              const match = findFactoryLutMatch(curFmt, d.luts, camStr);
              if (match) {
                handleSelectLutPath(match.path);
              }
            }
          }
        }
        if (d.path) setLutLibraryDir(d.path);
      }
    } catch (err) {
      console.error("Failed to refresh LUTs in QuickCDLModal", err);
    } finally {
      if (showSpin) setTimeout(() => setIsLutRefreshing(false), 500);
    }
  };

  const handleOpenLutFolder = async () => {
    try {
      await apiFetch('/api/luts/open_folder', { method: "POST" });
      setTimeout(() => fetchLuts(true), 1500);
    } catch (err) {
      console.error("Failed to open LUT folder", err);
    }
  };

  // ─── Initial Load & Auto-Detect ───
  useEffect(() => {
    apiFetch('/api/color/formats')
      .then(r => r.json())
      .then(d => { if (d.formats) setFormats(d.formats); })
      .catch(() => {});

    // Fetch LUT Library & setup window focus listener
    fetchLuts();

    const handleFocus = () => {
      fetchLuts();
    };
    window.addEventListener('focus', handleFocus);
    document.addEventListener('visibilitychange', handleFocus);

    return () => {
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleFocus);
    };
  }, []);

  // ─── Modal Lifecycle: Cleanly release SDI port & background streams ONLY when modal unmounts ───
  useEffect(() => {
    return () => {
      apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});
    };
  }, []);

  useEffect(() => {
    userExplicitlyUnloadedLutRef.current = false;
    // 1. First priority: restore saved CDL / Look from clip if available in metadata
    let hasCustomLut = false;
    const savedLook = clip?.cdl || {};
    if (savedLook.slope) setSlope(savedLook.slope);
    if (savedLook.offset) setOffset(savedLook.offset);
    if (savedLook.power) setPower(savedLook.power);
    if (savedLook.saturation !== undefined) setSaturation(savedLook.saturation);
    if (savedLook.exposure !== undefined) setExposure(savedLook.exposure);
    if (savedLook.contrast !== undefined) setContrast(savedLook.contrast);
    if (savedLook.pivot !== undefined) setPivot(savedLook.pivot);
    if (savedLook.temperature !== undefined) setTemperature(savedLook.temperature);
    if (savedLook.tint !== undefined) setTint(savedLook.tint);
    if (savedLook.highlights !== undefined) setHighlights(savedLook.highlights);
    if (savedLook.shadows !== undefined) setShadows(savedLook.shadows);
    if (savedLook.curves) {
      setCurves(savedLook.curves);
      curvesRef.current = savedLook.curves;
      if (glContextRef.current) {
        uploadCurveTexture(glContextRef.current, savedLook.curves);
      }
    }
    if (savedLook.notes) setNotes(savedLook.notes);
    if (savedLook.custom_lut_path) {
      hasCustomLut = true;
      savedLookLoadedRef.current = true;
      handleSelectLutPath(savedLook.custom_lut_path);
    } else {
      savedLookLoadedRef.current = false;
    }
    if (savedLook.custom_lut_mix !== undefined) {
      setCustomLutMix(savedLook.custom_lut_mix);
    }

    // 2. Camera log format auto-detection
    const fileName = (clip?.ingested_path || clip?.original_path || clip?.name || '').toLowerCase();
    const clipBaseName = (clip?.name || fileName.split('/').pop() || '').toUpperCase();
    const ext = fileName.split('.').pop();
    const camStr = `${clip?.camera_brand || ''} ${clip?.camera_model || ''} ${clip?.camera || ''} ${clip?.log_profile || ''} ${clip?.card || ''} ${clip?.name || ''} ${clip?.original_path || ''} ${clip?.ingested_path || ''} ${clip?.lut1_name || ''} ${clip?.lut2_name || ''} ${savedLook.custom_lut_name || ''} ${savedLook.custom_lut_path || ''}`.toUpperCase();

    let detected = savedLook.log_format || '';
    if (!detected) {
      if (ext === 'r3d' || camStr.includes('RED') || camStr.includes('KOMODO') || camStr.includes('RAPTOR') || camStr.includes('LOG3G10')) detected = 'red_log3g10';
      else if (ext === 'braw' || camStr.includes('BLACKMAGIC') || camStr.includes('BMD') || camStr.includes('BRAW') || camStr.includes('URSA') || camStr.includes('BMPCC') || camStr.includes('POCKET') || camStr.includes('FILMLOG') || camStr.includes('BMDFILM')) detected = 'bmd_gen5';
      else if (['ari', 'arx'].includes(ext) || camStr.includes('ALEXA 35') || camStr.includes('LOGC4')) detected = 'arri_logc4';
      else if (camStr.includes('ALEXA') || camStr.includes('ARRI') || camStr.includes('LOGC3') || camStr.includes('LOGC')) detected = 'arri_logc3';
      else if (
        camStr.includes('SONY') || camStr.includes('FX3') || camStr.includes('FX6') || camStr.includes('FX9') ||
        camStr.includes('FX30') || camStr.includes('A7S') || camStr.includes('VENICE') || camStr.includes('BURANO') ||
        camStr.includes('SLOG') || camStr.includes('S-LOG') || camStr.includes('XAVC') ||
        /^C\d{4,}\.(MP4|MXF)$/i.test(clipBaseName) || /^[A-Z]\d{3}C\d{3}_/i.test(clipBaseName) ||
        /(?:m4root|xdroot|xavc|ilme|ilce)/i.test(fileName)
      ) detected = 'sony_slog3';
      else if (camStr.includes('CANON') || camStr.includes('C300') || camStr.includes('C70') || camStr.includes('C500') || camStr.includes('R5C') || camStr.includes('CLOG') || camStr.includes('C-LOG')) detected = 'canon_clog3';
      else if (camStr.includes('DJI') || camStr.includes('RONIN') || camStr.includes('INSPIRE') || camStr.includes('MAVIC') || camStr.includes('OSMO') || camStr.includes('DLOG') || camStr.includes('D-LOG')) detected = (camStr.includes('D-LOG M') || camStr.includes('DLOG M') || camStr.includes('DLOGM') || camStr.includes('ACTION') || camStr.includes('POCKET') || camStr.includes('AIR')) ? 'dji_dlog_m' : 'dji_dlog';
      else if (camStr.includes('PANASONIC') || camStr.includes('LUMIX') || camStr.includes('GH6') || camStr.includes('GH7') || camStr.includes('S5') || camStr.includes('S1H') || camStr.includes('VLOG') || camStr.includes('V-LOG')) detected = 'panasonic_vlog';
      else if (camStr.includes('FUJI') || camStr.includes('X-T') || camStr.includes('X-H') || camStr.includes('GFX') || camStr.includes('FLOG') || camStr.includes('F-LOG')) detected = 'fuji_flog';
    }

    if (detected) {
      setLogFormat(detected);
      setLogFormatDetected(true);
    } else {
      setLogFormat('');
      setLogFormatDetected(false);
      // Fallback: Query backend /api/color/detect_format asynchronously
      const filePath = clip?.ingested_path || clip?.original_path || clip?.path || '';
      if (filePath || clip?.name) {
        apiFetch('/api/color/detect_format', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            file_path: filePath,
            clip_name: clip?.name || '',
            dest_dir: destDir || '',
            clip_id: clipId || ''
          })
        })
        .then(r => r.json())
        .then(data => {
          if (data.ok && data.log_format) {
            setLogFormat(data.log_format);
            setLogFormatDetected(true);
            if (viewMode === 'false_color') {
              runAnalysis(data.log_format);
            }
          }
        })
        .catch(() => {});
      }
    }

    // Auto-bind factory Rec.709 IDT LUT ONLY if:
    // 1. Clip does NOT already have a proxy (all proxies in LoaderFlow are already developed to Rec.709 baseline)
    // 2. No saved custom look exists and user hasn't explicitly unloaded
    const curLuts = availableLutsRef.current || availableLuts;
    const isAlreadyRec709 = hasDevelopedSource(safeClip);
    if (!isAlreadyRec709 && !hasCustomLut && !userExplicitlyUnloadedLutRef.current && detected && curLuts && curLuts.length > 0) {
      const match = findFactoryLutMatch(detected, curLuts, camStr);
      if (match) {
        handleSelectLutPath(match.path);
      }
    }

    const detectedFps = parseClipFps(clip);
    if (detectedFps) {
      setSelectedDeckLinkMode(getBestDeckLinkMode(detectedFps));
    }

    // 3. Restore session looks from destDir (if user has active session grades)
    if (destDir) {
      apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(destDir)}`)
        .then(r => r.json())
        .then(d => {
          const look = d.looks?.[clipId] || d.looks?.[clip?.name] || d.looks?.[clip?.name?.replace(/\.[^/.]+$/, '')];
          if (look) {
            if (look.slope) setSlope(look.slope);
            if (look.offset) setOffset(look.offset);
            if (look.power) setPower(look.power);
            if (look.saturation !== undefined) setSaturation(look.saturation);
            if (look.exposure !== undefined) setExposure(look.exposure);
            if (look.contrast !== undefined) setContrast(look.contrast);
            if (look.pivot !== undefined) setPivot(look.pivot);
            if (look.temperature !== undefined) setTemperature(look.temperature);
            if (look.tint !== undefined) setTint(look.tint);
            if (look.highlights !== undefined) setHighlights(look.highlights);
            if (look.shadows !== undefined) setShadows(look.shadows);
            if (look.notes) setNotes(look.notes);
            if (look.log_format) setLogFormat(look.log_format);
            if (look.custom_lut_path) {
              savedLookLoadedRef.current = true;
              handleSelectLutPath(look.custom_lut_path);
            }
            if (look.custom_lut_mix !== undefined) {
              setCustomLutMix(look.custom_lut_mix);
            }
          }
        })
        .catch(() => {});
    }
  }, [clipId, destDir]);

  // ─── Initialize WebGL Context ───
  const initWebGL = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return false;

    canvas.width = 1920;
    canvas.height = 1080;

    // WebGL2 Context with high-performance buffer preservation for real-time scopes & poster grab
    const glAttribs = {
      preserveDrawingBuffer: true,
      powerPreference: 'high-performance',
      desynchronized: false,
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false
    };

    let gl = canvas.getContext('webgl2', glAttribs);
    if (!gl) {
      gl = canvas.getContext('webgl', glAttribs);
    }
    if (!gl) {
      gl = canvas.getContext('experimental-webgl', glAttribs);
    }
    if (!gl) return false;

    glContextRef.current = gl;

    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, VS_SOURCE);
    gl.compileShader(vs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS)) {
      console.error('VS compile failed:', gl.getShaderInfoLog(vs));
      return false;
    }

    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, FS_SOURCE);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) {
      console.error('FS compile failed:', gl.getShaderInfoLog(fs));
      return false;
    }

    const program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      console.error('Program link failed:', gl.getProgramInfoLog(program));
      return false;
    }

    gl.useProgram(program);
    glProgramRef.current = program;

    // Fast GPU Vertex Array Object (VAO) to eliminate per-frame driver state parsing
    let vao = null;
    if (gl.createVertexArray) {
      vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      vaoRef.current = vao;
    }

    const positionBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, positionBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1.0, -1.0,
       1.0, -1.0,
      -1.0,  1.0,
      -1.0,  1.0,
       1.0, -1.0,
       1.0,  1.0,
    ]), gl.STATIC_DRAW);
    posBufferRef.current = positionBuffer;

    const aPos = gl.getAttribLocation(program, 'a_position');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    const texCoordBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      0.0, 0.0,
      1.0, 0.0,
      0.0, 1.0,
      0.0, 1.0,
      1.0, 0.0,
      1.0, 1.0,
    ]), gl.STATIC_DRAW);
    texBufferRef.current = texCoordBuffer;

    const aTex = gl.getAttribLocation(program, 'a_texCoord');
    gl.enableVertexAttribArray(aTex);
    gl.vertexAttribPointer(aTex, 2, gl.FLOAT, false, 0, 0);

    if (vao && gl.bindVertexArray) {
      gl.bindVertexArray(null);
    }

    // Texture Unit 0: Video/Still Frame
    const texture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([10, 12, 16, 255]));
    glTextureRef.current = texture;
    glTextureWidthRef.current = 1;
    glTextureHeightRef.current = 1;

    // Texture Unit 1: Native Hardware 3D LUT Texture (3D Trilinear Filtered)
    const lutTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_3D, lutTexture);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA, 1, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0,0,0,255]));
    glLutTextureRef.current = lutTexture;

    // Texture Unit 2: 1D 256x1 RGBA Curves Texture
    const curveTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, curveTexture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    glCurveTextureRef.current = curveTexture;
    uploadCurveTexture(gl, curvesRef.current);
    gl.activeTexture(gl.TEXTURE0);

    // Cache all uniform locations once on compile (eliminates 1500 driver string lookups/sec at 60fps)
    uniformLocsRef.current = {
      image: gl.getUniformLocation(program, 'u_image'),
      lut3D: gl.getUniformLocation(program, 'u_lut3D'),
      lutEnabled: gl.getUniformLocation(program, 'u_lutEnabled'),
      lutMix: gl.getUniformLocation(program, 'u_lutMix'),
      curveTexture: gl.getUniformLocation(program, 'u_curveTexture'),
      curveEnabled: gl.getUniformLocation(program, 'u_curveEnabled'),
      exposure: gl.getUniformLocation(program, 'u_exposure'),
      contrast: gl.getUniformLocation(program, 'u_contrast'),
      pivot: gl.getUniformLocation(program, 'u_pivot'),
      temperature: gl.getUniformLocation(program, 'u_temperature'),
      tint: gl.getUniformLocation(program, 'u_tint'),
      highlights: gl.getUniformLocation(program, 'u_highlights'),
      shadows: gl.getUniformLocation(program, 'u_shadows'),
      slope: gl.getUniformLocation(program, 'u_slope'),
      offset: gl.getUniformLocation(program, 'u_offset'),
      power: gl.getUniformLocation(program, 'u_power'),
      saturation: gl.getUniformLocation(program, 'u_saturation'),
      viewMode: gl.getUniformLocation(program, 'u_viewMode'),
      logFormat: gl.getUniformLocation(program, 'u_logFormat'),
      bypass: gl.getUniformLocation(program, 'u_bypass'),
      zebraMin: gl.getUniformLocation(program, 'u_zebraMin'),
      zebraMax: gl.getUniformLocation(program, 'u_zebraMax'),
      aPos: aPos,
      aTex: aTex
    };

    return true;
  }, [uploadCurveTexture, uploadLutTexture]);

  // ─── Reference Clip Secondary WebGL2 Pipeline (Dual Video Split Screen) ───
  const initRefWebGL = useCallback(() => {
    const canvas = refCanvasRef.current;
    if (!canvas) return false;

    const glAttribs = {
      preserveDrawingBuffer: true,
      powerPreference: 'high-performance',
      desynchronized: false,
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false
    };

    let gl = canvas.getContext('webgl2', glAttribs);
    if (!gl) gl = canvas.getContext('webgl', glAttribs);
    if (!gl) return false;

    refGlContextRef.current = gl;

    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, VS_SOURCE);
    gl.compileShader(vs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS)) return false;

    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, FS_SOURCE);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) return false;

    const program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return false;

    gl.useProgram(program);
    refGlProgramRef.current = program;

    const positionBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, positionBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1.0, -1.0,
       1.0, -1.0,
      -1.0,  1.0,
      -1.0,  1.0,
       1.0, -1.0,
       1.0,  1.0,
    ]), gl.STATIC_DRAW);

    const aPos = gl.getAttribLocation(program, 'a_position');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    const texCoordBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      0.0, 0.0,
      1.0, 0.0,
      0.0, 1.0,
      0.0, 1.0,
      1.0, 0.0,
      1.0, 1.0,
    ]), gl.STATIC_DRAW);

    const aTex = gl.getAttribLocation(program, 'a_texCoord');
    gl.enableVertexAttribArray(aTex);
    gl.vertexAttribPointer(aTex, 2, gl.FLOAT, false, 0, 0);

    const texture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([10, 12, 16, 255]));
    refGlTextureRef.current = texture;

    const lutTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_3D, lutTexture);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA, 1, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0,0,0,255]));
    refGlLutTextureRef.current = lutTexture;

    const curveTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, curveTexture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    uploadCurveTexture(gl, DEFAULT_CURVES, curveTexture);
    gl.activeTexture(gl.TEXTURE0);
    refGlCurveTextureRef.current = curveTexture;

    refUniformLocsRef.current = {
      image: gl.getUniformLocation(program, 'u_image'),
      lut3D: gl.getUniformLocation(program, 'u_lut3D'),
      lutEnabled: gl.getUniformLocation(program, 'u_lutEnabled'),
      lutMix: gl.getUniformLocation(program, 'u_lutMix'),
      curveTexture: gl.getUniformLocation(program, 'u_curveTexture'),
      curveEnabled: gl.getUniformLocation(program, 'u_curveEnabled'),
      exposure: gl.getUniformLocation(program, 'u_exposure'),
      contrast: gl.getUniformLocation(program, 'u_contrast'),
      pivot: gl.getUniformLocation(program, 'u_pivot'),
      temperature: gl.getUniformLocation(program, 'u_temperature'),
      tint: gl.getUniformLocation(program, 'u_tint'),
      highlights: gl.getUniformLocation(program, 'u_highlights'),
      shadows: gl.getUniformLocation(program, 'u_shadows'),
      slope: gl.getUniformLocation(program, 'u_slope'),
      offset: gl.getUniformLocation(program, 'u_offset'),
      power: gl.getUniformLocation(program, 'u_power'),
      saturation: gl.getUniformLocation(program, 'u_saturation'),
      viewMode: gl.getUniformLocation(program, 'u_viewMode'),
      logFormat: gl.getUniformLocation(program, 'u_logFormat'),
      bypass: gl.getUniformLocation(program, 'u_bypass'),
      zebraMin: gl.getUniformLocation(program, 'u_zebraMin'),
      zebraMax: gl.getUniformLocation(program, 'u_zebraMax')
    };

    return true;
  }, [uploadCurveTexture]);

  const renderRefWebGL = useCallback(() => {
    if (!splitScreenMode || !refClip) return;
    let gl = refGlContextRef.current;
    if (!gl) {
      initRefWebGL();
      gl = refGlContextRef.current;
    }
    const prog = refGlProgramRef.current;
    const locs = refUniformLocsRef.current;
    if (!gl || !prog || !locs) return;

    const refVid = refVideoRef.current;
    const refImg = refImageElementRef.current;

    // Multi-tier source upload: Priority 1 is video (if ready and has decoded frames), Priority 2 is still image fallback
    let uploaded = false;
    if (refVid && refVid.readyState >= 2 && refVid.videoWidth > 0 && refVid.videoHeight > 0) {
      const curT = refVid.currentTime;
      if (Math.abs(curT - lastUploadedRefTimeRef.current) > 0.005 || !refHasTextureRef.current || !refSourceIsVideoRef.current) {
        lastUploadedRefTimeRef.current = curT;
        uploaded = uploadSourceTexture(gl, refVid, false, refGlTextureRef.current);
        if (uploaded) {
          refHasTextureRef.current = true;
          refSourceIsVideoRef.current = true;
        }
      } else {
        uploaded = true; // Texture already current for this frame
      }
    }
    if (!uploaded && !refSourceIsVideoRef.current && refImg && (refImg.naturalWidth > 0 || refImg.width > 0)) {
      uploaded = uploadSourceTexture(gl, refImg, false, refGlTextureRef.current);
      if (uploaded) refHasTextureRef.current = true;
    }

    // Absolute Safety: If no valid texture has ever been uploaded yet, DO NOT clear or draw an empty/black rectangle!
    if (!uploaded && !refHasTextureRef.current) {
      return;
    }

    gl.useProgram(prog);
    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);

    const look = refSessionLook || {};
    const slope = look.slope || [1.0, 1.0, 1.0];
    const offset = look.offset || [0.0, 0.0, 0.0];
    const power = look.power || [1.0, 1.0, 1.0];
    const sat = typeof look.saturation === 'number' ? look.saturation : 1.0;
    const exp = typeof look.exposure === 'number' ? look.exposure : 0.0;
    const con = typeof look.contrast === 'number' ? look.contrast : 1.0;
    const piv = typeof look.pivot === 'number' ? look.pivot : 0.18;
    const temp = typeof look.temperature === 'number' ? look.temperature : 0.0;
    const tint = typeof look.tint === 'number' ? look.tint : 0.0;
    const hl = typeof look.highlights === 'number' ? look.highlights : 0.0;
    const sh = typeof look.shadows === 'number' ? look.shadows : 0.0;

    if (locs.image) gl.uniform1i(locs.image, 0);
    if (locs.lut3D) gl.uniform1i(locs.lut3D, 1);
    if (locs.curveTexture) gl.uniform1i(locs.curveTexture, 2);
    if (locs.lutEnabled) gl.uniform1i(locs.lutEnabled, refHasCustomLut ? 1 : 0);
    if (locs.lutMix) gl.uniform1f(locs.lutMix, look.custom_lut_mix !== undefined ? look.custom_lut_mix : 1.0);
    if (locs.curveEnabled) gl.uniform1i(locs.curveEnabled, 0);

    if (locs.exposure) gl.uniform1f(locs.exposure, exp);
    if (locs.contrast) gl.uniform1f(locs.contrast, con);
    if (locs.pivot) gl.uniform1f(locs.pivot, piv);
    if (locs.temperature) gl.uniform1f(locs.temperature, temp);
    if (locs.tint) gl.uniform1f(locs.tint, tint);
    if (locs.highlights) gl.uniform1f(locs.highlights, hl);
    if (locs.shadows) gl.uniform1f(locs.shadows, sh);

    if (locs.slope) gl.uniform3f(locs.slope, slope[0], slope[1], slope[2]);
    if (locs.offset) gl.uniform3f(locs.offset, offset[0], offset[1], offset[2]);
    if (locs.power) gl.uniform3f(locs.power, power[0], power[1], power[2]);
    if (locs.saturation) gl.uniform1f(locs.saturation, sat);

    if (locs.viewMode) gl.uniform1i(locs.viewMode, 0);
    if (locs.logFormat) gl.uniform1i(locs.logFormat, LOG_FORMAT_INDEX[look.log_format] ?? 3);
    if (locs.bypass) gl.uniform1i(locs.bypass, 0);
    if (locs.zebraMin) gl.uniform1f(locs.zebraMin, 0.95);
    if (locs.zebraMax) gl.uniform1f(locs.zebraMax, 1.05);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, refGlTextureRef.current);
    if (refHasCustomLut && refGlLutTextureRef.current) {
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_3D, refGlLutTextureRef.current);
    }
    if (refGlCurveTextureRef.current) {
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, refGlCurveTextureRef.current);
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }, [splitScreenMode, refClip, refSessionLook, initRefWebGL, uploadSourceTexture, refHasCustomLut]);

  const renderRefWebGLRef = useRef(null);
  useEffect(() => {
    renderRefWebGLRef.current = renderRefWebGL;
  }, [renderRefWebGL]);

  useEffect(() => {
    if (!splitScreenMode || !refStillUrl) {
      refImageElementRef.current = null;
      return;
    }
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => {
      refImageElementRef.current = img;
      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
    };
    img.onerror = (e) => {
      console.warn('[RefImg] Error loading still image:', e, refStillUrl);
    };
    img.src = refStillUrl;
  }, [splitScreenMode, refStillUrl]);

  useEffect(() => {
    const lutPath = refSessionLook?.custom_lut_path;
    if (!lutPath || !splitScreenMode) {
      setRefHasCustomLut(false);
      return;
    }

    // Guard against Double IDT on Reference Clip:
    // Reference clip source (proxy video or lut1 still) is ALREADY transcoded to Rec.709.
    // If the saved look specifies an IDT (Camera Log -> Rec.709), applying it here would double-transform the image!
    if (isCameraIdtLut(lutPath)) {
      setRefHasCustomLut(false);
      return;
    }

    // Also guard against double-applying a creative LUT if the proxy was already baked with it
    const isAlreadyBaked = Boolean(
      refClip?.lut1_name && 
      lutPath.toLowerCase().includes(refClip.lut1_name.toLowerCase())
    );
    if (isAlreadyBaked) {
      setRefHasCustomLut(false);
      return;
    }

    const absPath = resolveAbsPath(lutPath);
    apiFetch(`/api/file?path=${encodeURIComponent(absPath)}`)
      .then(res => res.text())
      .then(text => {
        const parsed = parseCubeFile(text, absPath);
        if (parsed) {
          let gl = refGlContextRef.current;
          if (!gl) {
            initRefWebGL();
            gl = refGlContextRef.current;
          }
          if (gl) {
            uploadLutTexture(gl, parsed, refGlLutTextureRef.current);
            setRefHasCustomLut(true);
            setRefLutSize(parsed.size);
            if (renderRefWebGLRef.current) renderRefWebGLRef.current();
          }
        }
      })
      .catch(() => {
        setRefHasCustomLut(false);
      });
  }, [refSessionLook?.custom_lut_path, splitScreenMode, refClip?.lut1_name, resolveAbsPath, initRefWebGL, uploadLutTexture]);

  // Reference Clip Playback, Scrubbing & Offset Slip
  const handleRefScrub = useCallback((targetTime, isDragging = false) => {
    const video = refVideoRef.current;
    const fps = refClipFps || 24;
    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || (refClip ? parseClipDuration(refClip, fps) : 0) || 100);
    const safeT = Math.max(0, Math.min(dur, targetTime));

    // Calculate slip offset relative to primary clip
    const currentPrimary = isNativeActiveRef.current
      ? (nativeCurrentTimeRef.current ?? 0)
      : (videoRef.current ? videoRef.current.currentTime : (currentTime ?? 0));
    const newOffset = safeT - currentPrimary;
    refTimeOffsetRef.current = newOffset;
    setRefTimeOffset(newOffset);

    updateRefProgressBar(safeT);
    if (refTimecodeDisplayRef.current) {
      refTimecodeDisplayRef.current.textContent = formatTimecode(safeT, refClip?.start_tc, fps);
    }

    if (!isDragging) {
      setRefCurrentTime(safeT);
    }

    if (!video) {
      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
      return;
    }

    try {
      video.currentTime = safeT;
    } catch (_) {}

    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
  }, [refClipFps, refDuration, refClip, currentTime, updateRefProgressBar]);

  const toggleRefPlay = useCallback(() => {
    const vid = refVideoRef.current;
    if (!vid) return;
    if (!vid.paused) {
      vid.pause();
      setIsRefPlaying(false);
      isRefPlayingRef.current = false;
    } else {
      const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
        ? refDurationRef.current
        : (vid.duration || 100);
      if (vid.currentTime >= dur - 0.05) {
        vid.currentTime = 0;
      }
      vid.playbackRate = 1.0;
      vid.play().then(() => {
        setIsRefPlaying(true);
        isRefPlayingRef.current = true;
      }).catch((e) => {
        console.warn('[RefVideo] Play error:', e);
        setIsRefPlaying(false);
        isRefPlayingRef.current = false;
      });
    }
  }, []);

  const toggleRefSyncLock = useCallback(() => {
    setIsRefSyncLocked(prev => {
      const next = !prev;
      isRefSyncLockedRef.current = next;
      const refVid = refVideoRef.current;
      if (!next) {
        if (refVid && !refVid.paused) {
          try { refVid.pause(); } catch (_) {}
          setIsRefPlaying(false);
          isRefPlayingRef.current = false;
        }
      } else {
        const primaryCur = isNativeActiveRef.current
          ? (nativeCurrentTimeRef.current ?? 0)
          : (videoRef.current ? videoRef.current.currentTime : (currentTime ?? 0));
        const refCur = (refVid && isFinite(refVid.currentTime)) ? refVid.currentTime : refCurrentTime;
        const newOffset = refCur - primaryCur;
        setRefTimeOffset(newOffset);
        refTimeOffsetRef.current = newOffset;

        if (isPlayingRef.current && refVid) {
          refVid.playbackRate = 1.0;
          refVid.play().catch(() => {});
          setIsRefPlaying(true);
          isRefPlayingRef.current = true;
        }
      }
      return next;
    });
  }, [currentTime, refCurrentTime]);

  const resetRefOffset = useCallback(() => {
    refTimeOffsetRef.current = 0;
    setRefTimeOffset(0);
    const primaryCur = isNativeActiveRef.current
      ? (nativeCurrentTimeRef.current ?? 0)
      : (videoRef.current ? videoRef.current.currentTime : (currentTime ?? 0));
    syncRefPlayback(primaryCur, true);
  }, [syncRefPlayback, currentTime]);

  const stepRefFrame = useCallback((deltaFrames) => {
    const video = refVideoRef.current;
    if (!video) return;
    if (!video.paused) {
      video.pause();
      setIsRefPlaying(false);
      isRefPlayingRef.current = false;
    }
    const fps = refClipFps || 24;
    const curTime = (typeof video.currentTime === 'number' && isFinite(video.currentTime)) ? video.currentTime : refCurrentTime;
    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || 100);
    const safeT = Math.max(0, Math.min(dur, curTime + (deltaFrames / fps)));

    const currentPrimary = isNativeActiveRef.current
      ? (nativeCurrentTimeRef.current ?? 0)
      : (videoRef.current ? videoRef.current.currentTime : (currentTime ?? 0));
    const newOffset = safeT - currentPrimary;
    refTimeOffsetRef.current = newOffset;
    setRefTimeOffset(newOffset);

    try { video.currentTime = safeT; } catch (_) {}
    setRefCurrentTime(safeT);
    updateRefProgressBar(safeT);
    if (refTimecodeDisplayRef.current) {
      refTimecodeDisplayRef.current.textContent = formatTimecode(safeT, refClip?.start_tc, fps);
    }
    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
  }, [refClipFps, refCurrentTime, refDuration, refClip, currentTime, updateRefProgressBar]);

  // Force video reload & muted properties when ref video source URL changes
  useEffect(() => {
    isRefSeekingRef.current = false;
    pendingRefSeekTargetRef.current = null;
    lastUploadedRefTimeRef.current = -1;
    refHasTextureRef.current = false;

    const vid = refVideoRef.current;
    if (vid) {
      vid.muted = true;
      vid.volume = 0;
      vid.playsInline = true;
      vid.loop = true;
      if (refVideoUrl) {
        try { vid.load(); } catch (_) {}
      }
    }
  }, [refVideoUrl]);

  // Reference clip playback handled seamlessly by unified render loop

  // ─── Real-Time Frame Push to DeckLink SDI Broadcast Monitor (Dual Engine) ───
  // - Still Frame (forceSync=true): Direct synchronous gl.readPixels for 0ms instant display on open / grade change
  // - Live Video Playback (forceSync=false): WebGL2 PBO Async DMA for 60fps/25fps silky smooth non-blocking playback
  const pushFrameToDeckLink = useCallback((forceSync = false) => {
    if (!deckLinkActive) return;
    // IN FFMPEG NATIVE MODE: do NOT send raw WebGL frames over WebSocket!
    // The C++ engine is running with --noflip --bgra for FFmpeg. WebGL produces bottom-up RGBA,
    // which would appear upside down and corrupt the pipeline.
    if (deckLinkModeRef.current === 'ffmpeg_native') return;

    const gl = glContextRef.current;
    if (!gl) return;

    const ws = deckLinkWsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;

    // Strict zero-backlog drop policy: If socket has unread buffer data in flight, drop the frame to prevent latency build-up
    if (!forceSync && ws.bufferedAmount > 0) return;

    // Broadcast SDI Rate Pacing (Throttle to target broadcast fps, e.g. 25fps ~38ms, max 30fps)
    const now = performance.now();
    const targetIntervalMs = 1000 / (clipFps || 25) - 3;
    if (!forceSync && (now - lastDeckLinkPushTimeRef.current < targetIntervalMs)) {
      return;
    }
    lastDeckLinkPushTimeRef.current = now;

    const FRAME_BYTES = 1920 * 1080 * 4;

    // Mode 1: Still frame / Force Sync (for instant still on modal open & slider changes)
    if (forceSync || !gl.PIXEL_PACK_BUFFER) {
      if (!deckLinkBufferRef.current) {
        deckLinkBufferRef.current = new Uint8Array(FRAME_BYTES);
      }
      const pixelBuffer = deckLinkBufferRef.current;
      gl.readPixels(0, 0, 1920, 1080, gl.RGBA, gl.UNSIGNED_BYTE, pixelBuffer);
      deckLinkInFlightRef.current++;
      ws.send(pixelBuffer.buffer);
      return;
    }

    // Mode 2: Live Video Playback (WebGL2 Async PBO DMA — 0ms GPU pipeline stall)
    if (!pbo0Ref.current) {
      pbo0Ref.current = gl.createBuffer();
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, pbo0Ref.current);
      gl.bufferData(gl.PIXEL_PACK_BUFFER, FRAME_BYTES, gl.STREAM_READ);

      pbo1Ref.current = gl.createBuffer();
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, pbo1Ref.current);
      gl.bufferData(gl.PIXEL_PACK_BUFFER, FRAME_BYTES, gl.STREAM_READ);

      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
      deckLinkPboBuf0Ref.current = new Uint8Array(FRAME_BYTES);
      deckLinkPboBuf1Ref.current = new Uint8Array(FRAME_BYTES);
    }

    const WRITE_PBO = pboFlipRef.current ? pbo1Ref.current : pbo0Ref.current;
    const READ_PBO  = pboFlipRef.current ? pbo0Ref.current : pbo1Ref.current;
    const TARGET_BUF = pboFlipRef.current ? deckLinkPboBuf0Ref.current : deckLinkPboBuf1Ref.current;
    pboFlipRef.current = !pboFlipRef.current;

    // 1. Asynchronous non-blocking GPU DMA into WRITE_PBO (0.05ms)
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, WRITE_PBO);
    gl.readPixels(0, 0, 1920, 1080, gl.RGBA, gl.UNSIGNED_BYTE, 0);
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);

    // 2. Read previous ready frame from READ_PBO and stream to SDI
    if (pboReadyRef.current && TARGET_BUF) {
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, READ_PBO);
      gl.getBufferSubData(gl.PIXEL_PACK_BUFFER, 0, TARGET_BUF);
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);

      deckLinkInFlightRef.current++;
      ws.send(TARGET_BUF.buffer);
    }
    pboReadyRef.current = true;
  }, [deckLinkActive]);

  // ─── Direct Video Frame Push to DeckLink SDI (Reverse Playback, J-K-L Shuttling & Scrubber) ───
  // Extracts top-to-bottom raw uncompressed 1920x1080 BGRA frames from <video> and pipes directly
  // to /tmp/loaderflow_decklink.sock via WebSocket for instantaneous (<1ms) SDI sync in reverse & paused modes.
  const offscreenCanvasRef = useRef(null);
  const offscreenCtxRef = useRef(null);
  const bgraBufferRef = useRef(null);
  const isPushingFrameRef = useRef(false);

  const pushVideoFrameToDeckLink = useCallback(() => {
    if (!deckLinkActive) return;
    if (deckLinkModeRef.current === 'ffmpeg_native') return;
    const ws = deckLinkWsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (ws.bufferedAmount > 0) return;
    if (isPushingFrameRef.current) return;

    const video = videoRef.current;
    if (!video || video.readyState < 2) return;

    isPushingFrameRef.current = true;
    try {
      if (!offscreenCanvasRef.current) {
        const c = document.createElement('canvas');
        c.width = 1920;
        c.height = 1080;
        offscreenCanvasRef.current = c;
        offscreenCtxRef.current = c.getContext('2d', { willReadFrequently: true });
        bgraBufferRef.current = new Uint8Array(1920 * 1080 * 4);
      }

      const ctx = offscreenCtxRef.current;
      if (!ctx) {
        isPushingFrameRef.current = false;
        return;
      }

      ctx.drawImage(video, 0, 0, 1920, 1080);
      const imgData = ctx.getImageData(0, 0, 1920, 1080);
      const rgba = imgData.data;
      const len = rgba.length;
      if (len !== 1920 * 1080 * 4) {
        isPushingFrameRef.current = false;
        return;
      }

      if (!bgraBufferRef.current || bgraBufferRef.current.length !== len) {
        bgraBufferRef.current = new Uint8Array(len);
      }
      const bgra = bgraBufferRef.current;

      // Fast 32-bit swap RGBA -> BGRA (takes < 0.15ms on CPU)
      const src32 = new Uint32Array(rgba.buffer);
      const dst32 = new Uint32Array(bgra.buffer);
      const totalPixels = 1920 * 1080;
      for (let i = 0; i < totalPixels; i++) {
        const p = src32[i];
        dst32[i] = ((p & 0x00FF0000) >> 16) | ((p & 0x000000FF) << 16) | (p & 0xFF00FF00);
      }

      ws.send(bgra.buffer);
    } catch (err) {
      // Ignore frame grab exceptions during rapid seek
    } finally {
      isPushingFrameRef.current = false;
    }
  }, [deckLinkActive]);

  // ─── Render WebGL Frame (Instant 60fps GPU Shader) ───
  const renderWebGL = useCallback((skipTextureUpload = false) => {
    const gl = glContextRef.current;
    const program = glProgramRef.current;
    if (!gl || !program) return;

    if (!skipTextureUpload) {
      // Sample from IP Camera, live video, or test chart pattern fallback
      const video = videoRef.current;
      const isVideoReady = video && !video.seeking && video.readyState >= 2 && video.videoWidth > 0;

      if (String(selectedInputDeviceId).startsWith('ip_camera_dahua')) {
        const img = ipCamImgRef.current;
        if (img && (img.naturalWidth > 0 || img.width > 0)) {
          uploadSourceTexture(gl, img);
        } else {
          const tcCanvas = getTestChartCanvas();
          if (tcCanvas) uploadSourceTexture(gl, tcCanvas);
        }
      } else if (isVideoReady) {
        if (uploadSourceTexture(gl, video)) {
          hasUploadedVideoRef.current = true;
        }
      } else if (loadedImageElement && !hasVideo) {
        uploadSourceTexture(gl, loadedImageElement);
      } else if (isLiveMode) {
        try {
          const tcCanvas = getTestChartCanvas();
          if (tcCanvas) {
            uploadSourceTexture(gl, tcCanvas);
          }
        } catch (err) {}
      }
    }

    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);
    gl.useProgram(program);

    const locs = uniformLocsRef.current;
    if (locs) {
      gl.uniform1i(locs.bypass, bypass ? 1 : 0);
    }

    if (vaoRef.current && gl.bindVertexArray) {
      gl.bindVertexArray(vaoRef.current);
    } else {
      if (posBufferRef.current) {
        gl.bindBuffer(gl.ARRAY_BUFFER, posBufferRef.current);
        const aPos = uniformLocsRef.current?.aPos ?? gl.getAttribLocation(program, 'a_position');
        gl.enableVertexAttribArray(aPos);
        gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
      }
      if (texBufferRef.current) {
        gl.bindBuffer(gl.ARRAY_BUFFER, texBufferRef.current);
        const aTex = uniformLocsRef.current?.aTex ?? gl.getAttribLocation(program, 'a_texCoord');
        gl.enableVertexAttribArray(aTex);
        gl.vertexAttribPointer(aTex, 2, gl.FLOAT, false, 0, 0);
      }
    }

    if (uniformsDirtyRef.current) {
      if (locs) {
        gl.uniform1i(locs.image, 0);
        gl.uniform1i(locs.lut3D, 1);
        gl.uniform1i(locs.lutEnabled, customLutEnabled ? 1 : 0);
        gl.uniform1f(locs.lutMix, customLutMix);

        // Curves Texture & Uniform
        gl.uniform1i(locs.curveTexture, 2);
        const isCurveActive = hasActiveCurves(curvesRef.current || curves);
        gl.uniform1i(locs.curveEnabled, isCurveActive ? 1 : 0);
        if (isCurveActive && glContextRef.current) {
          uploadCurveTexture(glContextRef.current, curvesRef.current || curves);
        }

        gl.uniform1f(locs.exposure, exposure);
        gl.uniform1f(locs.contrast, contrast);
        gl.uniform1f(locs.pivot, pivot);
        gl.uniform1f(locs.temperature, temperature);
        gl.uniform1f(locs.tint, tint);
        gl.uniform1f(locs.highlights, highlights);
        gl.uniform1f(locs.shadows, shadows);

        gl.uniform3f(locs.slope, slope[0], slope[1], slope[2]);
        gl.uniform3f(locs.offset, offset[0], offset[1], offset[2]);
        gl.uniform3f(locs.power, power[0], power[1], power[2]);
        gl.uniform1f(locs.saturation, saturation);

        let modeCode = 0;
        if (viewMode === 'log') modeCode = 1;
        else if (viewMode === 'false_color') modeCode = 2;
        else if (viewMode === 'zebra') modeCode = 3;
        else if (viewMode === 'blue_only') modeCode = 4;
        else if (viewMode === 'mono') modeCode = 5;

        gl.uniform1i(locs.viewMode, modeCode);
        gl.uniform1i(locs.logFormat, LOG_FORMAT_INDEX[logFormat] ?? 3);

        let zMin = 0.95, zMax = 1.05;
        if (zebraMode === 'skin') {
          zMin = 0.68; zMax = 0.76;
        } else if (zebraMode === 'gray') {
          zMin = 0.38; zMax = 0.44;
        }
        gl.uniform1f(locs.zebraMin, zMin);
        gl.uniform1f(locs.zebraMax, zMax);
      } else {
        gl.uniform1i(gl.getUniformLocation(program, 'u_image'), 0);
        gl.uniform1i(gl.getUniformLocation(program, 'u_lut3D'), 1);
        gl.uniform1i(gl.getUniformLocation(program, 'u_lutEnabled'), (customLutEnabled && customLutSize > 1) ? 1 : 0);
        gl.uniform1f(gl.getUniformLocation(program, 'u_lutMix'), customLutMix);
        gl.uniform1i(gl.getUniformLocation(program, 'u_bypass'), bypass ? 1 : 0);

        gl.uniform1i(gl.getUniformLocation(program, 'u_curveTexture'), 2);
        const isCurveActive = hasActiveCurves(curvesRef.current || curves);
        gl.uniform1i(gl.getUniformLocation(program, 'u_curveEnabled'), isCurveActive ? 1 : 0);
        if (isCurveActive && glContextRef.current) {
          uploadCurveTexture(glContextRef.current, curvesRef.current || curves);
        }

        gl.uniform1f(gl.getUniformLocation(program, 'u_exposure'), exposure);
        gl.uniform1f(gl.getUniformLocation(program, 'u_contrast'), contrast);
        gl.uniform1f(gl.getUniformLocation(program, 'u_pivot'), pivot);
        gl.uniform1f(gl.getUniformLocation(program, 'u_temperature'), temperature);
        gl.uniform1f(gl.getUniformLocation(program, 'u_tint'), tint);
        gl.uniform1f(gl.getUniformLocation(program, 'u_highlights'), highlights);
        gl.uniform1f(gl.getUniformLocation(program, 'u_shadows'), shadows);

        gl.uniform3f(gl.getUniformLocation(program, 'u_slope'), slope[0], slope[1], slope[2]);
        gl.uniform3f(gl.getUniformLocation(program, 'u_offset'), offset[0], offset[1], offset[2]);
        gl.uniform3f(gl.getUniformLocation(program, 'u_power'), power[0], power[1], power[2]);
        gl.uniform1f(gl.getUniformLocation(program, 'u_saturation'), saturation);

        let modeCode = 0;
        if (viewMode === 'log') modeCode = 1;
        else if (viewMode === 'false_color') modeCode = 2;
        else if (viewMode === 'zebra') modeCode = 3;
        else if (viewMode === 'blue_only') modeCode = 4;
        else if (viewMode === 'mono') modeCode = 5;

        gl.uniform1i(gl.getUniformLocation(program, 'u_viewMode'), modeCode);
        gl.uniform1i(gl.getUniformLocation(program, 'u_logFormat'), LOG_FORMAT_INDEX[logFormat] ?? 3);

        let zMin = 0.95, zMax = 1.05;
        if (zebraMode === 'skin') {
          zMin = 0.68; zMax = 0.76;
        } else if (zebraMode === 'gray') {
          zMin = 0.38; zMax = 0.44;
        }
        gl.uniform1f(gl.getUniformLocation(program, 'u_zebraMin'), zMin);
        gl.uniform1f(gl.getUniformLocation(program, 'u_zebraMax'), zMax);
      }
      uniformsDirtyRef.current = false;
    }

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, glTextureRef.current);
    if (customLutEnabled && glLutTextureRef.current) {
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_3D, glLutTextureRef.current);
    }
    if (glCurveTextureRef.current) {
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, glCurveTextureRef.current);
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);

    if (splitScreenMode && renderRefWebGLRef.current) {
      renderRefWebGLRef.current();
    }
  }, [exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, curves, viewMode, zebraMode, logFormat, bypass, customLutEnabled, customLutSize, customLutMix, splitScreenMode]);

  // Kirim still frame awal secara instan saat modal dibuka / clip berganti & DeckLink aktif
  useEffect(() => {
    if (deckLinkActive) {
      renderWebGL();
      const t1 = setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 100);
      const t2 = setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 350);
      const t3 = setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 700);
      return () => { clearTimeout(t1); clearTimeout(t2); clearTimeout(t3); };
    }
  }, [deckLinkActive, clip, renderWebGL, pushFrameToDeckLink]);

  const handleToggleDeckLink = async () => {
    if (deckLinkLoading) return;
    setDeckLinkLoading(true);

    const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
    const resolvedVideo = hasVideo && videoPath ? (resolveAbsPath(videoPath) || videoPath) : null;
    const isCurrentlyPlaying = isPlayingRef.current || (videoRef.current && !videoRef.current.paused);
    const currentPos = isNativeActiveRef.current
      ? (nativeCurrentTimeRef.current ?? 0)
      : (videoRef.current ? videoRef.current.currentTime : 0);

    if (deckLinkActive) {
      try {
        if (isTauri() && isMac && hasVideo && resolvedVideo) {
          const payload = {
            device_index: -1,
            display_mode: selectedDeckLinkMode,
            video_path: resolvedVideo,
            still_path: (activeStill ? (resolveAbsPath(activeStill) || activeStill) : null),
            loop: isLooping,
            start_time: currentPos,
            is_paused: false,
            view_mode: viewMode,
            bypass: bypass,
            zebra_mode: zebraMode,
            log_format: logFormat,
            exposure: exposure,
            contrast: contrast,
            pivot: pivot,
            temperature: temperature,
            tint: tint,
            highlights: highlights,
            shadows: shadows,
            cdl_slope: slope,
            cdl_offset: offset,
            cdl_power: power,
            cdl_saturation: saturation,
            lut_path: (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null,
            lut_mix: customLutMix,
            curves: curves,
            bgra_native: true,
            sync_offset_frames: sdiSyncOffset,
          };
          const res = await apiFetch('/api/decklink/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
          });
          const data = await res.json();
          if (data.ok) {
            setDeckLinkActive(false);
            setNativeEngineRunning(true);
            setDeckLinkMode(data.mode || 'ffmpeg_native');
            setPlaybackToast('📺 DeckLink SDI Output: OFF (Virtual Viewport Active)');
          } else {
            throw new Error(data.detail || data.error);
          }
        } else {
          // Fire-and-forget through the native bridge (never await: UI must not hang
          // on engine teardown). NOTE: do NOT pass an AbortSignal — tauriBridge routes
          // any request carrying a signal straight to the FastAPI sidecar, which would
          // leave the Rust SDI session running and can surface a sidecar 500.
          apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});
          sdiStartedKeyRef.current = null;
          setDeckLinkActive(false);
          setNativeEngineRunning(false);
          setDeckLinkMode(null);
          setPlaybackToast('📺 DeckLink SDI Output: STOPPED');
        }
        setTimeout(() => {
          renderWebGL();
        }, 80);
      } catch (e) {
        setPlaybackToast(`❌ DeckLink error: ${e.message}`);
      } finally {
        setDeckLinkLoading(false);
        setTimeout(() => setPlaybackToast(null), 3000);
      }
    } else {
      try {
        if (deckLinkDevices.length === 0) {
          setPlaybackToast('ℹ️ No Blackmagic DeckLink hardware detected. Running in Apple Metal GPU Virtual Viewport mode.');
          setDeckLinkLoading(false);
          setTimeout(() => setPlaybackToast(null), 3500);
          return;
        }

        const targetDev = (typeof selectedDeckLinkIndex === 'number' && selectedDeckLinkIndex >= 0)
          ? selectedDeckLinkIndex
          : (deckLinkDevices[0]?.index ?? 0);

        setSelectedDeckLinkIndex(targetDev);
        try { localStorage.setItem('loaderflow_selected_decklink_index', String(targetDev)); } catch (_) {}

        const resolvedStill = activeStill ? (resolveAbsPath(activeStill) || activeStill) : null;
        // A start with neither video nor still is the websocket_push probe: the bridge
        // would stop the Rust engine and hand ownership to the Python sidecar, killing
        // SDI. Refuse to issue a media-less start from the toggle.
        if (!resolvedVideo && !resolvedStill) {
          setPlaybackToast('ℹ️ SDI needs a proxy or still — generate proxy first.');
          setDeckLinkLoading(false);
          setTimeout(() => setPlaybackToast(null), 3500);
          return;
        }

        const payload = {
          device_index: targetDev,
          display_mode: selectedDeckLinkMode,
          video_path: resolvedVideo,
          still_path: resolvedStill,
          loop: isLooping,
          start_time: currentPos,
          is_paused: !(isPlayingRef.current || (videoRef.current && !videoRef.current.paused)),
          view_mode: viewMode,
          bypass: bypass,
          zebra_mode: zebraMode,
          log_format: logFormat,
          exposure: exposure,
          contrast: contrast,
          pivot: pivot,
          temperature: temperature,
          tint: tint,
          highlights: highlights,
          shadows: shadows,
          cdl_slope: slope,
          cdl_offset: offset,
          cdl_power: power,
          cdl_saturation: saturation,
          lut_path: (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null,
          lut_mix: customLutMix,
          curves: curves,
          bgra_native: true,
          sync_offset_frames: sdiSyncOffset,
        };

        const res = await apiFetch('/api/decklink/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (data.ok) {
          // Remember this video+device was started so the auto-start effect skips its re-fire.
          sdiStartedKeyRef.current = `${resolvedVideo}|${targetDev}`;
          setDeckLinkActive(true);
          setNativeEngineRunning(true);
          const mode = data.mode || 'ffmpeg_native';
          setDeckLinkMode(mode);
          const dev = deckLinkDevices.find(d => d.index === targetDev);
          const modeLabel = mode === 'ffmpeg_native' ? '🎬 FFmpeg Native' : '🌐 WebSocket Live';
          setPlaybackToast(`📺 DeckLink SDI LIVE: ${dev?.name || 'Port ' + targetDev} • ${selectedDeckLinkMode} • ${modeLabel}`);
          if (mode === 'ffmpeg_native') {
            setTimeout(() => {
              renderWebGL();
              nativeStreamRef.current?.sendCommand({ cmd: 'request_frame' });
            }, 100);
          } else {
            setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 150);
          }
        } else {
          setPlaybackToast(`❌ Failed to start SDI: ${data.detail || data.error}`);
        }
      } catch (e) {
        setPlaybackToast(`❌ DeckLink start error: ${e.message}`);
      } finally {
        setDeckLinkLoading(false);
        setTimeout(() => setPlaybackToast(null), 4000);
      }
    }
  };

  // ─── Initialize WebGL Context on Component Mount ───
  useEffect(() => {
    initWebGL();
  }, [initWebGL]);

  // ─── Initial Image Load (Always load still for instant canvas backdrop before video loads) ───
  useEffect(() => {
    if (!displayStillUrl) return;

    isImageLoadedRef.current = false;
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => {
      setLoadedImageElement(img);
      isImageLoadedRef.current = true;

      const canvas = canvasRef.current;
      if (canvas) {
        canvas.width = 1920;
        canvas.height = 1080;
      }

      if (!glContextRef.current) {
        initWebGL();
      }

      const gl = glContextRef.current;
      if (gl && glTextureRef.current && (!hasVideo || !hasUploadedVideoRef.current)) {
        uploadSourceTexture(gl, img, false);
        renderWebGL();
      }
      setScopeTrigger(prev => prev + 1);
    };
    img.onerror = (e) => {
      console.warn('[QuickCDL] Still image load failed:', displayStillUrl, e);
    };
    img.src = displayStillUrl;
  }, [displayStillUrl, hasVideo, initWebGL]);

  // ─── SpeedFlow Single Master WebGL Render Loop Architecture ───
  const initialVideoFramePaintedRef = useRef(false);
  const lastRenderedVideoTimeRef = useRef(-1);
  const lastRenderedFrameNumRef = useRef(-1);
  const renderWebGLRef = useRef(renderWebGL);
  useEffect(() => {
    renderWebGLRef.current = renderWebGL;
  }, [renderWebGL]);

  // Persistent refs for render loop — eliminates tearing down rAF loop on state changes
  const vDirtyRef = useRef(true);
  const lastUploadedVideoTimeRef = useRef(-1);
  const lastUploadedVideoSrcRef = useRef('');
  const hasUploadedVideoRef = useRef(false);
  const lastRvfcVideoElementRef = useRef(null);

  const refVDirtyRef = useRef(true);
  const lastUploadedRefVideoTimeRef = useRef(-1);
  const lastUploadedRefVideoSrcRef = useRef('');
  const hasUploadedRefVideoRef = useRef(false);
  const lastRvfcRefVideoElementRef = useRef(null);

  const clipFpsRef = useRef(clipFps);
  clipFpsRef.current = clipFps;
  const safeClipRef = useRef(safeClip || clip);
  safeClipRef.current = safeClip || clip;
  const durationRef = useRef(duration);
  durationRef.current = duration;
  const isLiveModeRef = useRef(isLiveMode);
  isLiveModeRef.current = isLiveMode;
  const selectedInputDeviceIdRef = useRef(selectedInputDeviceId);
  selectedInputDeviceIdRef.current = selectedInputDeviceId;
  const deckLinkActiveRef = useRef(deckLinkActive);
  deckLinkActiveRef.current = deckLinkActive;
  splitScreenModeRef.current = splitScreenMode;
  const refClipRef = useRef(refClip);
  refClipRef.current = refClip;
  const refClipFpsRef = useRef(refClipFps);
  refClipFpsRef.current = refClipFps;
  isRefSyncLockedRef.current = isRefSyncLocked;

  useEffect(() => {
    hasUploadedVideoRef.current = false;
    lastUploadedVideoTimeRef.current = -1;
    lastUploadedVideoSrcRef.current = '';
    vDirtyRef.current = true;
    lastRvfcVideoElementRef.current = null;
  }, [videoUrl, videoPath]);

  useEffect(() => {
    hasUploadedRefVideoRef.current = false;
    lastUploadedRefVideoTimeRef.current = -1;
    lastUploadedRefVideoSrcRef.current = '';
    refVDirtyRef.current = true;
    lastRvfcRefVideoElementRef.current = null;
  }, [refVideoUrl]);

  const updateScopesRef = useRef(null);

  const updateScopesImmediate = useCallback(() => {
    const vid = videoRef.current;
    if (vid && glContextRef.current && glTextureRef.current) {
      uploadSourceTexture(glContextRef.current, vid, false);
      if (renderWebGLRef.current) renderWebGLRef.current(true);
    }
    if (scrubberInputRef.current && vid) {
      scrubberInputRef.current.value = vid.currentTime;
    }
    if (vid) {
      updateProgressBar(vid.currentTime);
      if (timecodeDisplayRef.current) {
        timecodeDisplayRef.current.textContent = formatTimecode(vid.currentTime, safeClip?.start_tc, clipFps);
      }
    }
    setScopeTrigger(prev => prev + 1);
    if (updateScopesRef.current) {
      try { updateScopesRef.current(); } catch (e) {}
    }
  }, [uploadSourceTexture, duration, updateProgressBar, safeClip?.start_tc, clipFps]);

  // Explicit repaint kick when video pauses, stops, seeks, or reaches end
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    const handleStopOrSeek = (e) => {
      const isRevOrScrub = isReversingRef.current || shuttleSpeedRef.current < 0 || isScrubbingRef.current;
      if (e?.type === 'seeked' && isRevOrScrub) {
        return;
      }
      vDirtyRef.current = true;
      requestAnimationFrame(() => {
        if (typeof updateScopesImmediate === 'function') {
          updateScopesImmediate();
        }
      });
    };

    video.addEventListener('pause', handleStopOrSeek);
    video.addEventListener('seeked', handleStopOrSeek);
    video.addEventListener('ended', handleStopOrSeek);

    return () => {
      video.removeEventListener('pause', handleStopOrSeek);
      video.removeEventListener('seeked', handleStopOrSeek);
      video.removeEventListener('ended', handleStopOrSeek);
    };
  }, [hasVideo, videoUrl, updateScopesImmediate]);

  useEffect(() => {
    let isRunning = true;
    let animId = null;
    let lastTimecodeUpdate = 0;
    let lastRefTimecodeUpdate = 0;

    const hookVideoRVFC = (video) => {
      if (!video || typeof video.requestVideoFrameCallback !== 'function') return;
      if (lastRvfcVideoElementRef.current === video) return;
      lastRvfcVideoElementRef.current = video;

      const onFrame = () => {
        vDirtyRef.current = true;
        if (lastRvfcVideoElementRef.current === video && typeof video.requestVideoFrameCallback === 'function') {
          video.requestVideoFrameCallback(onFrame);
        }
      };
      video.requestVideoFrameCallback(onFrame);
    };

    const hookRefVideoRVFC = (refVid) => {
      if (!refVid || typeof refVid.requestVideoFrameCallback !== 'function') return;
      if (lastRvfcRefVideoElementRef.current === refVid) return;
      lastRvfcRefVideoElementRef.current = refVid;

      const onRefFrame = () => {
        refVDirtyRef.current = true;
        if (lastRvfcRefVideoElementRef.current === refVid && typeof refVid.requestVideoFrameCallback === 'function') {
          refVid.requestVideoFrameCallback(onRefFrame);
        }
      };
      refVid.requestVideoFrameCallback(onRefFrame);
    };

    const render = () => {
      if (!isRunning) return;
      try {
        let gl = glContextRef.current;
        if (!gl) {
          initWebGL();
          gl = glContextRef.current;
        }

        const video = videoRef.current;
        const refVid = refVideoRef.current;
        const isLive = isLiveModeRef.current;
        const curFps = clipFpsRef.current || 24.0;
        const curClip = safeClipRef.current;

        if (video && typeof video.requestVideoFrameCallback === 'function') {
          hookVideoRVFC(video);
        }
        if (refVid && typeof refVid.requestVideoFrameCallback === 'function' && splitScreenModeRef.current) {
          hookRefVideoRVFC(refVid);
        }

        // ─── Primary Video Texture Upload (SpeedFlow Zero-Copy texImage2D Pattern) ───
        const currentSrc = (video?.src || video?.currentSrc || '');
        const hasMedia = Boolean(video && (video.videoWidth > 0 || video.readyState >= 1) && currentSrc);
        const isSrcChanged = currentSrc !== lastUploadedVideoSrcRef.current;
        const isSeekingWedged = Boolean(
          (seekingSinceRef.current && (performance.now() - seekingSinceRef.current) > REVERSE_STUCK_SEEK_MS) ||
          (isSeekingInFlightRef.current && seekingInFlightTimeoutRef.current === null)
        );
        const isSeeking = !isSeekingWedged && Boolean(video?.seeking || isSeekingRef.current || (isReversingRef.current && isSeekingInFlightRef.current));
        const canUpload = hasMedia && (!isSeeking || isSeekingWedged) && (video.readyState >= 2 || (video.readyState >= 1 && video.videoWidth > 0));
        const isPausedOrSeeking = Boolean(video?.paused || isSeeking || isReversingRef.current);
        const isTimeChanged = video ? (
          (isPausedOrSeeking && Math.abs(video.currentTime - lastUploadedVideoTimeRef.current) > 0.001) ||
          (Math.abs(video.currentTime - lastUploadedVideoTimeRef.current) >= (0.15 / curFps))
        ) : false;
        // Skip upload during the brief GStreamer pipeline flush that follows a playbackRate change or while seeking.
        // This prevents the blank black frame that appears during pipeline flushes and backward seeks.
        const shouldUpload = canUpload && !isRateChangingRef.current && (vDirtyRef.current || isTimeChanged || isSrcChanged || !hasUploadedVideoRef.current);

        // Native (DeckLink) mode: prefer engine-pushed preview frames (LFPV). The Windows
        // engine does not push preview frames, so whenever no new engine frame is available
        // we fall through to the HTML5 video texture path and keep the WebGL GUI alive.
        const engineFrame = (ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW && isNativeActiveRef.current)
          ? (nativeStreamRef.current?.getLatestFrame?.() || null)
          : null;
        const hasNewEngineFrame = Boolean(gl && glTextureRef.current && engineFrame && engineFrame.seq !== lastNativeFrameSeqRef.current);
        if (hasNewEngineFrame) {
          lastNativeFrameSeqRef.current = engineFrame.seq;
          if (uploadNativeFrameTexture(gl, engineFrame)) {
            if (renderWebGLRef.current) renderWebGLRef.current(true);
          }
        } else if (gl && glTextureRef.current) {
          if (shouldUpload) {
            uploadSourceTexture(gl, video, true);
            lastUploadedVideoSrcRef.current = currentSrc;
            lastUploadedVideoTimeRef.current = video.currentTime;
            hasUploadedVideoRef.current = true;
            vDirtyRef.current = false;
            initialVideoFramePaintedRef.current = true;
            lastRenderedVideoTimeRef.current = video.currentTime;
            if (!isReversingRef.current && shuttleSpeedRef.current >= 0) {
              nativeCurrentTimeRef.current = video.currentTime;
              currentMediaTimeRef.current = video.currentTime;
            }

            if (renderWebGLRef.current) renderWebGLRef.current(true);

            if (isRefSyncLockedRef.current && splitScreenModeRef.current && refClipRef.current) {
              syncRefPlayback(video.currentTime, false);
            }
          } else if (isLive) {
            try {
              const devId = selectedInputDeviceIdRef.current;
              if (String(devId).startsWith('ip_camera_dahua') && ipCamImgRef.current && (ipCamImgRef.current.naturalWidth > 0 || ipCamImgRef.current.width > 0)) {
                uploadSourceTexture(gl, ipCamImgRef.current);
                if (renderWebGLRef.current) renderWebGLRef.current(true);
                if (deckLinkActiveRef.current && deckLinkModeRef.current !== 'ffmpeg_native') {
                  pushFrameToDeckLink();
                }
              } else {
                const tcCanvas = getTestChartCanvas();
                if (tcCanvas) {
                  gl.activeTexture(gl.TEXTURE0);
                  gl.bindTexture(gl.TEXTURE_2D, glTextureRef.current);
                  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, tcCanvas);
                  if (renderWebGLRef.current) renderWebGLRef.current(true);
                  if (deckLinkActiveRef.current && deckLinkModeRef.current !== 'ffmpeg_native') {
                    pushFrameToDeckLink();
                  }
                }
              }
            } catch (_) {}
          }
        }

        // ─── Reference Video Texture Upload (Split Screen) ───
        if (splitScreenModeRef.current && refVid && refGlTextureRef.current) {
          const curRefSrc = (refVid?.src || refVid?.currentSrc || '');
          const hasRefMedia = Boolean(refVid && (refVid.videoWidth > 0 || refVid.readyState >= 1) && curRefSrc);
          const isRefSrcChanged = curRefSrc !== lastUploadedRefVideoSrcRef.current;
          const canUploadRef = hasRefMedia && (refVid.readyState >= 2 || (refVid.readyState >= 1 && refVid.videoWidth > 0));
          const isRefPausedOrSeeking = Boolean(refVid?.paused || refVid?.seeking);
          const refFps = refClipFpsRef.current || 24.0;
          const isRefTimeChanged = refVid ? (
            (isRefPausedOrSeeking && Math.abs(refVid.currentTime - lastUploadedRefVideoTimeRef.current) > 0.001) ||
            (Math.abs(refVid.currentTime - lastUploadedRefVideoTimeRef.current) >= (0.15 / refFps))
          ) : false;
          const shouldUploadRef = canUploadRef && (refVDirtyRef.current || isRefTimeChanged || isRefSrcChanged || !hasUploadedRefVideoRef.current);

          if (shouldUploadRef) {
            uploadSourceTexture(refGlContextRef.current || gl, refVid, true, refGlTextureRef.current);
            lastUploadedRefVideoSrcRef.current = curRefSrc;
            lastUploadedRefVideoTimeRef.current = refVid.currentTime;
            hasUploadedRefVideoRef.current = true;
            refVDirtyRef.current = false;
            if (renderRefWebGLRef.current) renderRefWebGLRef.current();
          }

          if (refVid && !refVid.paused && isPlayingRef.current) {
            const nowMs = performance.now();
            if (nowMs - lastRefTimecodeUpdate > 30) {
              lastRefTimecodeUpdate = nowMs;
              if (refTimecodeDisplayRef.current) {
                refTimecodeDisplayRef.current.textContent = formatTimecode(refVid.currentTime, refClipRef.current?.start_tc, refFps);
              }
              updateRefProgressBar(refVid.currentTime);
            }
          }
        }

        // ─── Direct High-Performance DOM Playhead / Scrubber Updates ───
        const isVideoActive = Boolean(video && !video.paused && !video.ended && isPlayingRef.current && shuttleSpeedRef.current >= 0 && !isReversingRef.current);
        const nowMs = performance.now();
        if (isVideoActive && video) {
          const mediaTime = video.currentTime;
          if (nowMs - lastTimecodeUpdate > 30) {
            lastTimecodeUpdate = nowMs;
            if (timecodeDisplayRef.current) {
              timecodeDisplayRef.current.textContent = formatTimecode(mediaTime, curClip?.start_tc, curFps);
            }
            updateProgressBar(mediaTime);
          }

          // Mark In/Out & End-of-Media Loop / Stop Boundary Check
          const activeMarkOut = markOutRef.current;
          const activeMarkIn = markInRef.current;
          const maxDur = (typeof durationRef.current === 'number' && isFinite(durationRef.current) && durationRef.current > 0)
            ? durationRef.current
            : (clipDuration || 100);
          const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
          const effectiveOut = (activeMarkOut !== null) ? activeMarkOut : maxDur;

          // Forward Loop / Stop Boundary: trigger only when reaching effectiveOut
          if (mediaTime >= (effectiveOut - 0.04)) {
            if (isLoopingRef.current) {
              video.currentTime = effectiveIn;
              vDirtyRef.current = true;
              if (video.paused && shuttleSpeedRef.current >= 0) {
                video.play().catch(() => {});
              }
              if (isRefSyncLockedRef.current && splitScreenModeRef.current && refClipRef.current) {
                syncRefPlayback(effectiveIn, true);
                if (refVid && refVid.paused) {
                  refVid.play().catch(() => {});
                }
              }
              // Engine wrap is owned by the Rust transport driver (it re-issues play
              // at mark_in from its own clock) — a second 'play' from here raced that
              // wrap and double-restarted the SDI output every loop. The GUI only
              // wraps its mirror + UI at the boundary.
              updateProgressBar(effectiveIn);
              if (timecodeDisplayRef.current) {
                timecodeDisplayRef.current.textContent = formatTimecode(effectiveIn, curClip?.start_tc, curFps);
              }
            } else {
              handleShuttlePause();
              video.currentTime = effectiveOut;
              seekTo(effectiveOut, false);
            }
          }
        }

        // ─── Reverse Playback Clock (SpeedFlow Monotonic High-Precision Transport) ───
        // When native Metal viewport is active (macOS) OR the engine streams native
        // preview frames (mac/Linux Option B), the native side owns reverse decode
        // and the preview. On WebGL GUI (DeckLink OFF, or Windows where the minimal
        // engine does NOT push preview frames), monotonic rAF drives frame-accurate
        // reverse seeking — the HTML5 reverse seek mirror is the smooth path there.
        const hasNativePreview = Boolean(
          isNativeViewportActiveRef.current ||
          (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
        );
        const isReversingActive = Boolean(
          !hasNativePreview
          && isPlayingRef.current
          && (isReversingRef.current || shuttleSpeedRef.current < 0)
        );
        if (isReversingActive) {
          const deltaSec = lastReverseTickTimeRef.current > 0
            ? Math.min(0.1, Math.max(0.001, (nowMs - lastReverseTickTimeRef.current) / 1000.0))
            : 0.016;
          lastReverseTickTimeRef.current = nowMs;

          const absSpd = Math.abs(shuttleSpeedRef.current || 1.0);
          reversePlayheadTimeRef.current -= deltaSec * absSpd;

          const activeMarkOut = markOutRef.current;
          const activeMarkIn = markInRef.current;
          const maxDur = (typeof durationRef.current === 'number' && isFinite(durationRef.current) && durationRef.current > 0)
            ? durationRef.current
            : (clipDuration || 100);
          const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
          const effectiveOut = (activeMarkOut !== null) ? activeMarkOut : maxDur;

          if (reversePlayheadTimeRef.current <= (effectiveIn + 0.02)) {
            if (isLoopingRef.current) {
              // Engine-side reverse wrap is owned by the Rust transport driver
              // (transport_step_bounds re-issues play at mark_out); the GUI only
              // wraps its monotonic reverse clock here — a second 'play' from rAF
              // raced the driver and double-restarted the SDI output every loop.
              reversePlayheadTimeRef.current = effectiveOut - 0.04;
            } else {
              reversePlayheadTimeRef.current = effectiveIn;
              handleShuttlePause();
              seekTo(effectiveIn, false);
            }
          }

          const curRevTime = Math.max(effectiveIn, Math.min(effectiveOut, reversePlayheadTimeRef.current));
          nativeCurrentTimeRef.current = curRevTime;
          currentMediaTimeRef.current = curRevTime;

          const revFps = (typeof clipFps === 'number' && clipFps > 0) ? clipFps : (curFps || 25);
          if (nowMs - lastTimecodeUpdate > 30) {
            lastTimecodeUpdate = nowMs;
            if (timecodeDisplayRef.current) {
              timecodeDisplayRef.current.textContent = formatTimecode(curRevTime, curClip?.start_tc, revFps);
            }
            updateProgressBar(curRevTime);
          }

          // Frame-quantized single in-flight leaky-bucket seek to video element (SpeedFlow Standard).
          // Backpressure is the REAL pipeline state (video.seeking): a new seek is only
          // issued when the previous decode actually completed.
          const targetFrame = Math.round(curRevTime * revFps);
          const targetSec = Math.max(0.001, targetFrame / revFps);

          // ── Wedged backward-seek detection (Windows + SDI ON) ──
          // The DeckLink engine decodes the same proxy on its own thread, so a burst of
          // WebView2 backward seeks can leave video.seeking stuck true. That ONE flag gates
          // both the texture upload (isSeeking) and the next seek (drain needs !video.seeking),
          // which freezes the GUI picture on the last presented frame while SDI keeps rolling.
          // Treat a seek streak longer than REVERSE_STUCK_SEEK_MS as wedged and re-issue the
          // target anyway (assigning currentTime aborts + restarts the stuck decode).
          if (video) {
            if (video.seeking) {
              if (!seekingSinceRef.current) seekingSinceRef.current = nowMs;
            } else {
              seekingSinceRef.current = 0;
            }
          }
          const seekingStuckMs = (video && video.seeking && seekingSinceRef.current) ? (nowMs - seekingSinceRef.current) : 0;
          const isSeekWedged = Boolean(
            video && video.seeking && isNativeActiveRef.current && seekingStuckMs > REVERSE_STUCK_SEEK_MS
          );

          // Preview-mirror throttle: with the native engine driving frame-accurate
          // SDI, the DOM <video> only mirrors — the rAF clock mints a new target
          // frame 25/50/100/200 times per second at -1x/-2x/-4x/-8x, and a backward
          // seek per target churned the WebView2 pipeline (whole-GUI jank). Issue at
          // most one preview seek per 50ms while native owns the output; the frame
          // check is left untouched while throttled so the NEWEST target is picked
          // up when the window opens (coalesced catch-up, never a stale backlog).
          const previewThrottleOk = !isNativeActiveRef.current
            || (nowMs - (lastPreviewSeekAtRef.current || 0)) >= 50;
          if (video && previewThrottleOk && targetFrame !== lastReqReverseFrameRef.current) {
            lastPreviewSeekAtRef.current = nowMs;
            lastReqReverseFrameRef.current = targetFrame;
            if ((isSeekingInFlightRef.current || video.seeking) && !isSeekWedged) {
              pendingReverseSeekRef.current = targetSec;
            } else if (Math.abs(video.currentTime - targetSec) > 0.01 || isSeekWedged) {
              // Never arm a no-op seek (target == current position): WebKit fires no
              // 'seeked' for it, which would wedge isSeekingInFlightRef forever.
              pendingReverseSeekRef.current = null;
              isSeekingInFlightRef.current = true;
              if (isSeekWedged) {
                // Restart the wedge window so the next rescue is at least one full
                // REVERSE_STUCK_SEEK_MS away (bounded, never a seek storm).
                seekingSinceRef.current = nowMs;
                wedgedSeekRecoveriesRef.current += 1;
                revDbg('wedged-seek-restart', {
                  target: targetSec,
                  vidT: video.currentTime,
                  stuckMs: Math.round(seekingStuckMs),
                  rs: video.readyState,
                  ns: video.networkState,
                  err: video.error ? video.error.code : null,
                  lastErr: lastVideoErrorRef.current,
                  recoveries: wedgedSeekRecoveriesRef.current,
                });
              }
              armReverseSeekWatchdogRef.current?.(video, absSpd);
              try {
                // fastSeek = jump to the nearest keyframe (no full-GOP decode walk).
                // Under native/SDI the engine owns frame accuracy, so the mirror may
                // use it at ANY rate — the precise backward currentTime assignment
                // below 3.5x walks the proxy GOP on the WebView pipeline and is the
                // GUI hitch seen on J-press and slow reverse.
                if ((absSpd >= 3.5 || isNativeActiveRef.current)
                    && typeof video.fastSeek === 'function') {
                  video.fastSeek(targetSec);
                } else {
                  video.currentTime = targetSec;
                }
              } catch (_) {}
            }
          } else if (
            // rAF-owned drain: if pipeline has gone idle but a seek is still queued, fire it now.
            video &&
            pendingReverseSeekRef.current !== null &&
            !isSeekingInFlightRef.current &&
            (!video.seeking || isSeekWedged)
          ) {
            const drainTarget = pendingReverseSeekRef.current;
            pendingReverseSeekRef.current = null;
            isSeekingInFlightRef.current = true;
            armReverseSeekWatchdogRef.current?.(video, absSpd);
            try {
              // Same mirror policy as the direct issue path above: keyframe-granular
              // fastSeek whenever native owns the accurate output.
              if ((absSpd >= 3.5 || isNativeActiveRef.current)
                  && typeof video.fastSeek === 'function') {
                video.fastSeek(drainTarget);
              } else {
                video.currentTime = drainTarget;
              }
            } catch (_) {}
          }

          // ── Field diagnostics (opt-in via localStorage.loaderflow_debug_reverse) ──
          // Sampled ~2x/second so the console stays readable during a 24fps reverse.
          revTickRef.current += 1;
          if (DEBUG_REVERSE && revTickRef.current % 30 === 0) {
            revDbg('reverse-tick', {
              spd: shuttleSpeedRef.current,
              rev: Number(curRevTime.toFixed(3)),
              target: Number(targetSec.toFixed(3)),
              vidT: video ? Number(video.currentTime.toFixed(3)) : null,
              seeking: video ? video.seeking : null,
              stuckMs: Math.round(seekingStuckMs),
              rs: video ? video.readyState : null,
              ns: video ? video.networkState : null,
              err: video && video.error ? video.error.code : null,
              inFlight: isSeekingInFlightRef.current,
              pend: pendingReverseSeekRef.current,
              uploaded: hasUploadedVideoRef.current,
              lastUpT: Number((lastUploadedVideoTimeRef.current ?? -1).toFixed(3)),
              native: isNativeActiveRef.current,
              recoveries: wedgedSeekRecoveriesRef.current,
            });
          }
        }
      } catch (err) {
        console.error('[QuickCDL] Render loop error:', err);
      } finally {
        if (isRunning) {
          animId = requestAnimationFrame(render);
        }
      }
    };

    animId = requestAnimationFrame(render);

    return () => {
      isRunning = false;
      if (animId) cancelAnimationFrame(animId);
      lastRvfcVideoElementRef.current = null;
      lastRvfcRefVideoElementRef.current = null;
    };
  }, []); // Run continuously on mount without re-mounting on every tick

  useEffect(() => {
    uniformsDirtyRef.current = true;
    if (glContextRef.current) {
      uploadCurveTexture(glContextRef.current, curvesRef.current || curves);
    }
    renderWebGL();
    setScopeTrigger(prev => prev + 1);
    if (updateScopesRef.current) {
      try { updateScopesRef.current(); } catch (e) {}
    }
    if (deckLinkActive && deckLinkModeRef.current !== 'ffmpeg_native') {
      pushFrameToDeckLink(true);
    }
  }, [exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, curves, viewMode, zebraMode, logFormat, bypass, customLutEnabled, customLutSize, customLutMix, customLutPath, renderWebGL, deckLinkActive, pushFrameToDeckLink, uploadCurveTexture]);

  // ── Instant WebSocket DeckLink Grade Sync (Throttled to 30fps to avoid UI/network stalls during drag) ──
  useEffect(() => {
    if (!deckLinkActive && !isNativeActiveRef.current) return;
    const absLut = (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null;
    const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
    const video = videoRef.current;
    const currTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (video ? video.currentTime : 0);
    const currFrame = Math.round(currTime * (clipFps || 24));

    const payload = {
      time: currTime,
      frame: currFrame,
      view_mode: viewMode,
      bypass: bypass,
      zebra_mode: zebraMode,
      log_format: logFormat,
      exposure: exposure,
      contrast: contrast,
      pivot: pivot,
      temperature: temperature,
      tint: tint,
      highlights: highlights,
      shadows: shadows,
      cdl_slope: slope,
      cdl_offset: offset,
      cdl_power: power,
      cdl_saturation: saturation,
      lut_path: absLut,
      lut_mix: customLutMix,
      curves: curvesRef.current || curves,
      still_path: (activeStill ? (resolveAbsPath(activeStill) || activeStill) : null),
      video_path: (videoPath ? (resolveAbsPath(videoPath) || videoPath) : null),
      sync_offset_frames: sdiSyncOffset,
      loop: isLooping,
    };

    const now = performance.now();
    const elapsed = now - lastDeckLinkSyncTimeRef.current;

    const doSync = () => {
      lastDeckLinkSyncTimeRef.current = performance.now();
      if (deckLinkSyncPendingTimerRef.current) {
        clearTimeout(deckLinkSyncPendingTimerRef.current);
        deckLinkSyncPendingTimerRef.current = null;
      }
      apiFetch('/api/decklink/update_grade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(() => {});
    };

    if (elapsed >= 33) {
      doSync();
    } else {
      if (deckLinkSyncPendingTimerRef.current) clearTimeout(deckLinkSyncPendingTimerRef.current);
      deckLinkSyncPendingTimerRef.current = setTimeout(doSync, 33 - elapsed);
    }
  }, [viewMode, zebraMode, logFormat, bypass, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, curves, customLutEnabled, customLutPath, customLutMix, deckLinkActive, isNativeActive, videoPath, hasVideo, stillPath, logStillPath, isRawOrLog, resolveAbsPath, clipFps, sdiSyncOffset, isLooping]);

  // ─── Instant, Zero-Jitter ViewMode Switcher (DeckLink + WebGL) ───
  const handleSwitchViewMode = useCallback((newMode) => {
    setViewMode(newMode);
    if (deckLinkSyncPendingTimerRef.current) {
      clearTimeout(deckLinkSyncPendingTimerRef.current);
      deckLinkSyncPendingTimerRef.current = null;
    }
    if (deckLinkActive || isNativeActiveRef.current) {
      lastDeckLinkSyncTimeRef.current = performance.now();
      const absLut = (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null;
      const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
      const video = videoRef.current;
      const currTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (video ? video.currentTime : 0);
      const currFrame = Math.round(currTime * (clipFps || 24));

      const payload = {
        time: currTime,
        frame: currFrame,
        view_mode: newMode,
        bypass: bypass,
        zebra_mode: zebraMode,
        log_format: logFormat,
        exposure: exposure,
        contrast: contrast,
        pivot: pivot,
        temperature: temperature,
        tint: tint,
        highlights: highlights,
        shadows: shadows,
        cdl_slope: slope,
        cdl_offset: offset,
        cdl_power: power,
        cdl_saturation: saturation,
        lut_path: absLut,
        lut_mix: customLutMix,
        curves: curvesRef.current || curves,
        still_path: (activeStill ? (resolveAbsPath(activeStill) || activeStill) : null),
        video_path: (videoPath ? (resolveAbsPath(videoPath) || videoPath) : null),
        sync_offset_frames: sdiSyncOffset,
        loop: isLooping,
      };
      apiFetch('/api/decklink/update_grade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(() => {});
    }
  }, [deckLinkActive, customLutEnabled, customLutPath, resolveAbsPath, isRawOrLog, logStillPath, stillPath, clipFps, bypass, zebraMode, logFormat, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, customLutMix, curves, videoPath, sdiSyncOffset, isLooping]);

  // ─── Transport Controls & Shortcuts (Direct WebGL2 GPU Stream) ───
  const seekTo = useCallback((seconds, isDragging = false) => {
    const vid = videoRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0)
      ? duration
      : ((vid && isFinite(vid.duration) && vid.duration > 0) ? vid.duration : (clipDuration || 100));
    const safeTime = Math.max(0, Math.min(maxDur, seconds));

    // Direct, zero-lag visual update for playhead thumb & progress bar
    updateProgressBar(safeTime);
    if (timecodeDisplayRef.current) {
      timecodeDisplayRef.current.textContent = formatTimecode(safeTime, safeClip?.start_tc, clipFps);
    }

    nativeCurrentTimeRef.current = safeTime;
    currentMediaTimeRef.current = safeTime;
    reversePlayheadTimeRef.current = safeTime;
    lastReqReverseFrameRef.current = Math.round(safeTime * (clipFps || 24));

    if (!isDragging) {
      setNativePendingSeek(safeTime);
      setCurrentTime(safeTime);
    }

    if (isNativeActiveRef.current) {
      const frameIndex = safeTime * (clipFps || 24);
      nativeStreamRef.current?.sendScrub(frameIndex, safeTime, !isDragging);
    }

    // DeckLink SDI Hardware Playout Sync on Seek/Scrub:
    // When native WebSocket stream is NOT available, fallback to throttled HTTP POST to Python.
    // When nativeStreamRef is active, it handles 100% of scrubbing with zero-latency WebSocket leaky-bucket.
    if (!isNativeActiveRef.current && (deckLinkActive && deckLinkModeRef.current === 'ffmpeg_native')) {
      const now = performance.now();
      if (!isDragging || (now - lastDeckLinkScrubSeekRef.current > 80)) {
        lastDeckLinkScrubSeekRef.current = now;
        apiFetch('/api/decklink/seek', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ time: safeTime, video_path: videoPath })
        }).catch(() => {});
      }
    }

    // Dual Playback Reference Clip Sync on Seek/Scrub
    if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
      syncRefPlayback(safeTime, !isDragging);
    }

    const video = videoRef.current;
    if (!hasVideo || !video) return;

    // Canonical Single In-Flight Seek Pattern:
    // If video is currently seeking, hold safeTime as the latest target.
    // As soon as onSeeked fires, it will consume this latest target.
    // This eliminates any seek backlog and allows the hardware decoder to run at full speed!
    if (!isNativeViewportActiveRef.current) {
      if (video.seeking || isSeekingRef.current) {
        pendingSeekTargetRef.current = safeTime;
      } else {
        isSeekingRef.current = true;
        if (seekingTimeoutRef.current) clearTimeout(seekingTimeoutRef.current);
        seekingTimeoutRef.current = setTimeout(() => {
          isSeekingRef.current = false;
        }, 300);
        try {
          video.currentTime = safeTime;
        } catch (err) {}
      }
    }
  }, [hasVideo, deckLinkActive, duration, clipDuration, clipFps, safeClip?.start_tc, setNativePendingSeek, updateProgressBar, splitScreenMode, refClip, syncRefPlayback, videoPath]);

  // ─── Clean Scrubber Pointer Drag Handlers ───
  const handleGlobalPointerMove = useCallback((e) => {
    if (!isScrubbingRef.current) return;
    const rect = scrubTrackRectRef.current;
    if (!rect || rect.width <= 0) return;

    const vid = videoRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0)
      ? duration
      : ((vid && isFinite(vid.duration) && vid.duration > 0) ? vid.duration : (clipDuration || 0));
    if (maxDur <= 0) return;

    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const time = pct * maxDur;
    currentScrubTimeRef.current = time;
    seekTo(time, true);
  }, [duration, clipDuration, seekTo]);

  const handleGlobalPointerUp = useCallback((e) => {
    if (!isScrubbingRef.current) return;
    isScrubbingRef.current = false;

    if (scrubTrackRef.current && e && typeof e.pointerId === 'number') {
      try {
        if (scrubTrackRef.current.hasPointerCapture && scrubTrackRef.current.hasPointerCapture(e.pointerId)) {
          scrubTrackRef.current.releasePointerCapture(e.pointerId);
        }
      } catch (_) {}
    }

    window.removeEventListener('pointermove', handleGlobalPointerMove);
    window.removeEventListener('pointerup', handleGlobalPointerUp);
    window.removeEventListener('pointercancel', handleGlobalPointerUp);

    const vid = videoRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0)
      ? duration
      : ((vid && isFinite(vid.duration) && vid.duration > 0) ? vid.duration : (clipDuration || 0));
    if (maxDur <= 0) return;

    const rect = scrubTrackRectRef.current;
    let finalTime = currentScrubTimeRef.current;
    if (rect && rect.width > 0 && e && typeof e.clientX === 'number') {
      const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      finalTime = pct * maxDur;
    }

    if (vid && !vid.paused) {
      try { vid.pause(); } catch (_) {}
    }

    seekTo(finalTime, false);
  }, [duration, clipDuration, seekTo, handleGlobalPointerMove]);

  const handleScrubPointerDown = useCallback((e) => {
    if (e.button !== undefined && e.button !== 0) return;

    const vid = videoRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0)
      ? duration
      : ((vid && isFinite(vid.duration) && vid.duration > 0) ? vid.duration : (clipDuration || 0));
    if (maxDur <= 0) return;

    if (scrubTrackRef.current) {
      scrubTrackRectRef.current = scrubTrackRef.current.getBoundingClientRect();
      try {
        if (scrubTrackRef.current.setPointerCapture && typeof e.pointerId === 'number') {
          scrubTrackRef.current.setPointerCapture(e.pointerId);
        }
      } catch (_) {}
    }
    const rect = scrubTrackRectRef.current;
    if (!rect || rect.width <= 0) return;

    isScrubbingRef.current = true;

    // Pause immediately if user grabs scrubber during playback
    if (isPlayingRef.current) {
      if (isNativeActiveRef.current) {
        sendNativeOnce({ cmd: 'pause', time: nativeCurrentTimeRef.current }, () => phonePause(nativeCurrentTimeRef.current));
      } else {
        try { videoRef.current?.pause(); } catch (_) {}
        if (deckLinkActive && deckLinkModeRef.current === 'ffmpeg_native') {
          phonePause(currentTime);
        }
      }
      isPlayingRef.current = false;
      setIsPlaying(false);
    }

    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const time = pct * maxDur;
    currentScrubTimeRef.current = time;
    seekTo(time, true);

    window.addEventListener('pointermove', handleGlobalPointerMove, { passive: true });
    window.addEventListener('pointerup', handleGlobalPointerUp);
    window.addEventListener('pointercancel', handleGlobalPointerUp);
  }, [duration, clipDuration, currentTime, deckLinkActive, videoPath, seekTo, handleGlobalPointerMove, handleGlobalPointerUp]);

  // Window blur & unmount safety watchdog
  useEffect(() => {
    const handleBlur = () => {
      if (isScrubbingRef.current) {
        isScrubbingRef.current = false;
        window.removeEventListener('pointermove', handleGlobalPointerMove);
        window.removeEventListener('pointerup', handleGlobalPointerUp);
        window.removeEventListener('pointercancel', handleGlobalPointerUp);
      }
    };
    window.addEventListener('blur', handleBlur);
    return () => {
      window.removeEventListener('blur', handleBlur);
      window.removeEventListener('pointermove', handleGlobalPointerMove);
      window.removeEventListener('pointerup', handleGlobalPointerUp);
      window.removeEventListener('pointercancel', handleGlobalPointerUp);
    };
  }, [handleGlobalPointerMove, handleGlobalPointerUp]);

  // ─── Frame Stepping & Simple Play/Pause ───
  const stepFrame = useCallback((frames) => {
    const video = videoRef.current;
    if (!hasVideo || !video) {
      setPlaybackToast('ℹ️ Frame stepping requires a playable video file.');
      setTimeout(() => setPlaybackToast(null), 3000);
      return;
    }
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (video.duration || 100);

    if (isPlayingRef.current) {
      stopReverseShuttle();
      shuttleSpeedRef.current = 0;
      if (isNativeActiveRef.current) {
        nativeStreamRef.current?.sendPause(nativeCurrentTimeRef.current);
      }
      if (!isNativeViewportActiveRef.current && video) {
        try {
          video.pause();
          video.playbackRate = 1.0;
        } catch (_) {}
      }
      isPlayingRef.current = false;
      setIsPlaying(false);
    }

    const cur = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : ((video && typeof video.currentTime === 'number') ? video.currentTime : 0);
    const newTime = Math.max(0, Math.min(maxDur, cur + (frames / (clipFps || 24))));

    seekTo(newTime, false);

    if (isNativeActiveRef.current) {
      apiFetch('/api/decklink/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: newTime, video_path: videoPath })
      }).catch(() => {});
    }

    const gl = glContextRef.current;
    if (gl && glTextureRef.current) {
      uploadSourceTexture(gl, video, true);
      renderWebGL();
      setScopeTrigger(prev => prev + 1);
    }
    if (deckLinkActive && deckLinkModeRef.current !== 'ffmpeg_native') {
      pushVideoFrameToDeckLink();
    }
  }, [hasVideo, clipFps, deckLinkActive, videoPath, renderWebGL, duration, pushVideoFrameToDeckLink, seekTo, stopReverseShuttle]);

  const playVideo = useCallback(async (startPos = null) => {
    const video = videoRef.current;
    if (!hasVideo || !video) return;

    stopReverseShuttle();
    isSeekingInFlightRef.current = false;
    isSeekingRef.current = false;
    pendingReverseSeekRef.current = null;

    const absLut = (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);

    const activeMarkIn = markInRef.current;
    const activeMarkOut = markOutRef.current;
    const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
    const effectiveOut = (activeMarkOut !== null) ? activeMarkOut : maxDur;

    // Transport position source: when the native C++ engine owns playback (macOS Metal
    // viewport OR Linux DeckLink), the HTML5 video is detached — read the engine clock.
    const fallbackPos = isNativeActiveRef.current
      ? (nativeCurrentTimeRef.current ?? 0)
      : (typeof video.currentTime === 'number' ? video.currentTime : 0);

    let currentPos = (typeof startPos === 'number') ? startPos : fallbackPos;

    // In/Out Playback Range:
    // If playhead is before effectiveIn, or at/past effectiveOut, or at end, start from effectiveIn
    const isBeforeMarkIn = (activeMarkIn !== null && currentPos < (effectiveIn - 0.02));
    const isAtEnd = video.ended || currentPos >= (maxDur - 0.05);
    const isPastMarkOut = currentPos >= (effectiveOut - 0.03);
    if (isBeforeMarkIn || isAtEnd || isPastMarkOut) {
      currentPos = effectiveIn;
    }

    // Only update HTML5 currentTime when native CAMetalLayer is not active
    if (!isNativeViewportActiveRef.current && Math.abs(video.currentTime - currentPos) > 0.01) {
      try { video.currentTime = currentPos; } catch (_) {}
    }
    nativeCurrentTimeRef.current = currentPos;
    video.playbackRate = 1.0;
    forwardPlayStartTimeRef.current = performance.now();
    lastForwardHardRealignTimeRef.current = performance.now();
    isLoopResettingRef.current = false;

    const startDeckLinkPlayback = (exactPos) => {
      const pos = (typeof exactPos === 'number') ? exactPos : currentPos;
      sendNativeOnce(
        { cmd: 'play', loop: isLoopingRef.current, speed: 1.0, time: pos, mark_in: activeMarkIn, mark_out: activeMarkOut },
        () => apiFetch('/api/decklink/play', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            time: pos,
            speed: 1.0,
            video_path: videoPath,
            still_path: null,
            loop: isLoopingRef.current,
            mark_in: activeMarkIn,
            mark_out: activeMarkOut,
            view_mode: viewMode,
            bypass: bypass,
            zebra_mode: zebraMode,
            log_format: logFormat,
            exposure: exposure,
            contrast: contrast,
            pivot: pivot,
            temperature: temperature,
            tint: tint,
            highlights: highlights,
            shadows: shadows,
            cdl_slope: slope,
            cdl_offset: offset,
            cdl_power: power,
            cdl_saturation: saturation,
            lut_path: absLut,
            lut_mix: customLutMix,
            curves: curves,
          })
        }).catch((err) => {
          console.warn('[DeckLink] Play request error:', err);
        })
      );
    };

    // Launch DeckLink SDI playback in parallel with WebKit video.play so both engines start synchronously
    startDeckLinkPlayback(currentPos);

    // Launch HTML5 video playback whenever native CAMetalLayer is not active
    isPlayingRef.current = true;
    setIsPlaying(true);

    // Launch Dual Playback on Reference Clip if sync locked and split screen active
    if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
      const refVid = refVideoRef.current;
      if (refVid) {
        const refDur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
          ? refDurationRef.current
          : (refDuration || 100);
        const fps = refClipFps || 24;
        const targetRefTime = getSafeRefTargetTime(currentPos + refTimeOffsetRef.current, refDur, fps);
        try {
          refVid.currentTime = targetRefTime;
        } catch (_) {}
        refVid.playbackRate = 1.0;
        refVid.play().then(() => {
          setIsRefPlaying(true);
          isRefPlayingRef.current = true;
        }).catch((e) => {
          console.warn('[RefVideo] Dual play error:', e);
        });
      }
    }

    // Launch HTML5 video playback whenever native CAMetalLayer is not active
    if (!isNativeViewportActiveRef.current && video) {
      video.play().then(() => {
        if (startRVFCRef.current) {
          startRVFCRef.current();
        }
      }).catch((e) => {
        // An AbortError is the NORMAL result of calling pause()/loading a new source while
        // play() is still pending (exactly what J does mid-playback). It must NOT clobber
        // transport state, or it kills the reverse clock right after it starts.
        if (e.name === 'AbortError') return;
        // Never let a stale play() rejection stop an in-progress reverse shuttle.
        if (isReversingRef.current || shuttleSpeedRef.current < 0) return;
        if (!isNativeActiveRef.current) {
          isPlayingRef.current = false;
          setIsPlaying(false);
        }
        if (e.name === 'NotSupportedError' || e.message?.toLowerCase().includes('not supported')) {
          console.warn('[QuickCDL] video.play() NotSupportedError on candidate', mainCandidateIdx, ':', activeMainCandidate?.label, '— advancing candidate');
          setMainPlayableOverrideUrl(null);
          if (mainCandidateIdx < mainVideoCandidates.length - 1) {
            setMainCandidateIdx(prev => prev + 1);
            return;
          }
        }
        setPlaybackToast(`⚠️ Video play error: ${e.message}`);
        setTimeout(() => setPlaybackToast(null), 3000);
      });
    }
  }, [hasVideo, customLutEnabled, customLutPath, resolveAbsPath, deckLinkActive, videoPath, viewMode, bypass, zebraMode, logFormat, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, customLutMix, curves, duration, clipDuration, splitScreenMode, refClip, refDuration, refClipFps]);

  useEffect(() => {
    playVideoRef.current = playVideo;
  }, [playVideo]);

  const handleShuttlePause = useCallback(() => {
    const wasReversing = isReversingRef.current || shuttleSpeedRef.current < 0;
    const revTime = reversePlayheadTimeRef.current;
    stopReverseShuttle();
    shuttleSpeedRef.current = 0;
    const video = videoRef.current;
    if (video) {
      video.pause();
      video.playbackRate = 1.0;
    }
    if (refVideoRef.current) {
      refVideoRef.current.pause();
      refVideoRef.current.playbackRate = 1.0;
      setIsRefPlaying(false);
      isRefPlayingRef.current = false;
      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
    }
    // Pause position source: prefer the native engine clock whenever it owns transport
    // (macOS viewport or Linux DeckLink). reversePlayheadTimeRef is kept fresh from
    // decklink_timeupdate events during native reverse, so K-mid-reverse lands accurately.
    const nativeT = (nativeCurrentTimeRef.current ?? 0);
    const cur = isNativeActiveRef.current
      ? (nativeT > 0
        ? nativeT
        : (typeof revTime === 'number' && revTime > 0 ? revTime : (video && typeof video.currentTime === 'number' ? video.currentTime : 0)))
      : (wasReversing && typeof revTime === 'number' && revTime > 0
        ? revTime
        : (video ? video.currentTime : 0));

    nativeCurrentTimeRef.current = cur;
    currentMediaTimeRef.current = cur;

    if (!isNativeViewportActiveRef.current && video && typeof cur === 'number') {
      try {
        video.currentTime = cur;
        vDirtyRef.current = true;
      } catch (_) {}
    }
    sendNativeOnce({ cmd: 'pause', time: cur }, () => phonePause(cur));
    isPlayingRef.current = false;
    setIsPlaying(false);
    setCurrentTime(cur);
    updateProgressBar(cur);
    if (timecodeDisplayRef.current) {
      timecodeDisplayRef.current.textContent = formatTimecode(cur, safeClip?.start_tc, clipFps);
    }
    setScopeTrigger(prev => prev + 1);
    setPlaybackToast('⏸️ Paused (K)');
    setTimeout(() => setPlaybackToast(null), 1200);
  }, [stopReverseShuttle, deckLinkActive, videoPath, updateProgressBar, safeClip?.start_tc, clipFps]);

  // ─── Reverse seek watchdog: stuck-pipeline RECOVERY (never a rate pump) ───
  // Backward exact-seeks on WebKitGTK/GStreamer routinely take far longer than one
  // frame (long-GOP decode from the previous keyframe). The rAF loop is therefore gated
  // on the REAL pipeline state (video.seeking) — this timer only fires when a flagged
  // seek never completes. It then re-issues the latest target once to unstick a wedged
  // decode, and bails out to pause (instead of seek-storming GStreamer forever) after
  // ~6s of consecutive stalls. Reset to 0 on every healthy 'seeked' (see onSeeked).
  const armReverseSeekWatchdogRef = useRef(null);
  armReverseSeekWatchdogRef.current = (vid, spd) => {
    if (seekingInFlightTimeoutRef.current) clearTimeout(seekingInFlightTimeoutRef.current);
    seekingInFlightTimeoutRef.current = setTimeout(() => {
      const v = vid || videoRef.current;
      const stillReversing = Boolean(isReversingRef.current || shuttleSpeedRef.current < 0);
      // A flagless timer (the in-flight lock was already released by a stall bail) keeps
      // recovering ONLY on the native / SDI-ON path, where the engine owns SDI output and
      // the <video> element may still report a wedged seek. Without this the rAF drain
      // (gated on !video.seeking) could never issue another seek: the GUI preview freezes
      // for the whole reverse while the SDI monitor keeps rolling.
      if (!isSeekingInFlightRef.current) {
        if (!(isNativeActiveRef.current && stillReversing && v && v.seeking)) return;
      }
      reverseStallCountRef.current += 1;
      if (reverseStallCountRef.current > 8 || !v) {
        reverseStallCountRef.current = 0;
        // Native engine owns the SDI transport — a slow GUI *preview* seek must
        // never be allowed to pause the whole pipeline. Just release the lock, and
        // KEEP the watchdog armed so a wedged preview seek is still kicked.
        if (isNativeActiveRef.current) {
          isSeekingInFlightRef.current = false;
          if (stillReversing) armReverseSeekWatchdogRef.current?.(v, spd);
          return;
        }
        handleShuttlePause();
        setPlaybackToast('⚠️ Reverse decoder macet — paused (K)');
        setTimeout(() => setPlaybackToast(null), 2500);
        return;
      }
      // Kick: re-issue the latest target to abort + restart the wedged decode.
      const kickTarget = (typeof pendingReverseSeekRef.current === 'number')
        ? pendingReverseSeekRef.current
        : (typeof reversePlayheadTimeRef.current === 'number' ? reversePlayheadTimeRef.current : null);
      pendingReverseSeekRef.current = null;
      if (typeof kickTarget !== 'number' || !(kickTarget > 0)) {
        isSeekingInFlightRef.current = false;
        return;
      }
      isSeekingInFlightRef.current = true;
      wedgedSeekRecoveriesRef.current += 1;
      revDbg('watchdog-kick', {
        target: kickTarget,
        spd,
        stall: reverseStallCountRef.current,
        vidT: v.currentTime,
        rs: v.readyState,
        err: v.error ? v.error.code : null,
      });
      armReverseSeekWatchdogRef.current?.(v, spd);
      try {
        if (spd >= 3.5 && typeof v.fastSeek === 'function') v.fastSeek(kickTarget);
        else v.currentTime = kickTarget;
      } catch (_) {}
    }, 800);
  };

  // ─── Reference Clip Scrubber Pointer Drag Handlers ───
  const handleRefGlobalPointerMove = useCallback((e) => {
    if (!isRefScrubbingRef.current) return;
    const rect = refScrubTrackRectRef.current;
    if (!rect || rect.width <= 0) return;

    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || (refClip ? parseClipDuration(refClip, refClipFps) : 0) || (refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0 ? refVideoRef.current.duration : 0) || 0);
    if (dur <= 0) return;

    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const targetTime = pct * dur;
    handleRefScrub(targetTime, true);
  }, [refDuration, refClip, refClipFps, handleRefScrub]);

  const handleRefGlobalPointerUp = useCallback((e) => {
    if (!isRefScrubbingRef.current) return;
    isRefScrubbingRef.current = false;

    window.removeEventListener('pointermove', handleRefGlobalPointerMove);
    window.removeEventListener('pointerup', handleRefGlobalPointerUp);
    window.removeEventListener('pointercancel', handleRefGlobalPointerUp);

    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || (refClip ? parseClipDuration(refClip, refClipFps) : 0) || (refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0 ? refVideoRef.current.duration : 0) || 0);
    if (dur <= 0) return;

    const rect = refScrubTrackRectRef.current;
    let finalTime = (refVideoRef.current && isFinite(refVideoRef.current.currentTime)) ? refVideoRef.current.currentTime : refCurrentTime;
    if (rect && rect.width > 0 && e && typeof e.clientX === 'number') {
      const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      finalTime = pct * dur;
    }

    handleRefScrub(finalTime, false);
  }, [refDuration, refClip, refClipFps, refCurrentTime, handleRefScrub, handleRefGlobalPointerMove]);

  const handleRefScrubPointerDown = useCallback((e) => {
    if (e.button !== undefined && e.button !== 0) return;

    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || (refClip ? parseClipDuration(refClip, refClipFps) : 0) || (refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0 ? refVideoRef.current.duration : 0) || 0);
    if (dur <= 0) return;

    if (refScrubTrackRef.current) {
      refScrubTrackRectRef.current = refScrubTrackRef.current.getBoundingClientRect();
    }
    const rect = refScrubTrackRectRef.current;
    if (!rect || rect.width <= 0) return;

    isRefScrubbingRef.current = true;

    // Pause transport cleanly if user grabs reference scrubber during playback
    if (isPlayingRef.current) {
      handleShuttlePause();
    }

    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const targetTime = pct * dur;
    handleRefScrub(targetTime, true);

    window.addEventListener('pointermove', handleRefGlobalPointerMove, { passive: true });
    window.addEventListener('pointerup', handleRefGlobalPointerUp);
    window.addEventListener('pointercancel', handleRefGlobalPointerUp);
  }, [refDuration, refClip, refClipFps, handleShuttlePause, handleRefScrub, handleRefGlobalPointerMove, handleRefGlobalPointerUp]);

  useEffect(() => {
    const handleBlur = () => {
      if (isRefScrubbingRef.current) {
        isRefScrubbingRef.current = false;
        window.removeEventListener('pointermove', handleRefGlobalPointerMove);
        window.removeEventListener('pointerup', handleRefGlobalPointerUp);
        window.removeEventListener('pointercancel', handleRefGlobalPointerUp);
      }
    };
    window.addEventListener('blur', handleBlur);
    return () => {
      window.removeEventListener('blur', handleBlur);
      window.removeEventListener('pointermove', handleRefGlobalPointerMove);
      window.removeEventListener('pointerup', handleRefGlobalPointerUp);
      window.removeEventListener('pointercancel', handleRefGlobalPointerUp);
    };
  }, [handleRefGlobalPointerMove, handleRefGlobalPointerUp]);

  const handleShuttleForward = useCallback(async () => {
    const video = videoRef.current;
    if (!hasVideo || !video) {
      setPlaybackToast('ℹ️ Live Playback requires a proxy. Click "⚡ Generate Proxy" to enable live playback for RAW media.');
      setTimeout(() => setPlaybackToast(null), 4000);
      return;
    }
    stopReverseShuttle();
    isSeekingInFlightRef.current = false;
    isSeekingRef.current = false;
    pendingReverseSeekRef.current = null;

    const prevSpeed = shuttleSpeedRef.current;
    let newSpeed = 1;
    if (prevSpeed > 0) {
      if (prevSpeed === 1) newSpeed = 2;
      else if (prevSpeed === 2) newSpeed = 4;
      else if (prevSpeed === 4) newSpeed = 8;
      else newSpeed = 8;
    } else {
      newSpeed = 1;
    }
    shuttleSpeedRef.current = newSpeed;

    if (video) {
      video.playbackRate = newSpeed;
      forwardPlayStartTimeRef.current = performance.now();
      lastForwardHardRealignTimeRef.current = performance.now();
    }

    const isAlreadyPlayingForward = isPlayingRef.current && prevSpeed > 0;

    if (isAlreadyPlayingForward) {
      // Only emit when the speed actually changed (key auto-repeat at max speed
      // must not spam the engine + HTTP, nor re-trigger the rate-change freeze guard).
      if (newSpeed !== prevSpeed) {
        // Freeze texture upload for ~80ms to hide the single blank frame that GStreamer
        // emits when playbackRate changes mid-stream (pipeline flush artifact).
        isRateChangingRef.current = true;
        setTimeout(() => { isRateChangingRef.current = false; }, 80);

        // Smoothly update speed on the fly without restarting playback or jumping playhead!
        sendNativeOnce({ cmd: 'speed', action: 'speed', speed: newSpeed }, () => phoneSpeed(newSpeed));
      }
    } else {
      // Start forward playback from CURRENT playhead position (native engine clock when
      // native owns transport — the detached HTML5 video holds a stale position).
      let curPos = isNativeActiveRef.current
        ? (nativeCurrentTimeRef.current ?? 0)
        : (typeof video.currentTime === 'number' ? video.currentTime : 0);

      const activeMarkIn = markInRef.current;
      const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
      if (activeMarkIn !== null && curPos < (effectiveIn - 0.02)) {
        curPos = effectiveIn;
      }

      await playVideo(curPos);

      if (newSpeed > 1) {
        sendNativeOnce({ cmd: 'speed', action: 'speed', speed: newSpeed }, () => phoneSpeed(newSpeed));
      }
    }

    const label = newSpeed === 1 ? '▶️ Play 1x (L)' : `▶️▶️ Shuttle ${newSpeed}x (L)`;
    setPlaybackToast(label);
    setTimeout(() => setPlaybackToast(null), 1500);
  }, [hasVideo, stopReverseShuttle, playVideo, deckLinkActive]);

  const handleShuttleReverse = useCallback(() => {
    const video = videoRef.current;
    if (!hasVideo || !video) {
      setPlaybackToast('ℹ️ Live Playback requires a proxy. Click "⚡ Generate Proxy" to enable live playback for RAW media.');
      setTimeout(() => setPlaybackToast(null), 4000);
      return;
    }

    const prevSpeed = shuttleSpeedRef.current;
    let newSpeed = -1;
    if (prevSpeed < 0) {
      if (prevSpeed === -1) newSpeed = -2;
      else if (prevSpeed === -2) newSpeed = -4;
      else if (prevSpeed === -4) newSpeed = -8;
      else newSpeed = -8;
    } else {
      newSpeed = -1;
    }
    shuttleSpeedRef.current = newSpeed;

    const isAlreadyReversing = isPlayingRef.current && prevSpeed < 0;

    if (isAlreadyReversing) {
      // Smoothly accelerate reverse speed on the fly without re-seeking or jumping!
      lastReverseTickTimeRef.current = performance.now();
      // Only emit when the speed actually changed (key auto-repeat at max speed
      // must not spam the engine + HTTP on every repeat).
      if (newSpeed !== prevSpeed) {
        sendNativeOnce({ cmd: 'speed', action: 'speed', speed: newSpeed }, () => phoneSpeed(newSpeed));
      }
      revDbg('J-press(accelerate)', {
        prevSpeed,
        newSpeed,
        native: isNativeActiveRef.current,
        mode: deckLinkModeRef.current,
        vidT: video ? Number(video.currentTime.toFixed(3)) : null,
        reversePlayhead: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
        nativeT: nativeCurrentTimeRef.current,
      });
    } else {
      // Initiating reverse playback from current playhead position.
      // Option A: Keep video PAUSED so backward seek stepping is pure reverse with zero forward jitter.
      if (!isNativeViewportActiveRef.current && video) {
        try { video.pause(); } catch (_) {}
      }
      if (refVideoRef.current && !refVideoRef.current.paused) {
        refVideoRef.current.pause();
      }
      stopReverseShuttle();
      isReversingRef.current = true;

      isPlayingRef.current = true;
      setIsPlaying(true);

      const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
      const activeMarkIn = markInRef.current;
      const activeMarkOut = markOutRef.current;
      const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
      const effectiveOut = (activeMarkOut !== null) ? activeMarkOut : maxDur;

      const curPos = isNativeActiveRef.current
        ? (nativeCurrentTimeRef.current ?? 0)
        : (typeof video.currentTime === 'number' ? video.currentTime : 0);

      let startPos = curPos;
      // If playhead is at or before Mark In, wrap to Mark Out so reverse shuttle continues seamlessly
      if (startPos <= effectiveIn + 0.04) {
        startPos = effectiveOut - 0.04;
      } else if (startPos >= effectiveOut) {
        startPos = effectiveOut - 0.04;
      }

      reversePlayheadTimeRef.current = startPos;
      lastReverseTickTimeRef.current = performance.now();
      pendingReverseSeekRef.current = null;
      lastReqReverseFrameRef.current = Math.round(startPos * (clipFps || 24));
      isSeekingInFlightRef.current = false;
      // Fresh shuttle → fresh wedge/diagnostic counters for this J press.
      seekingSinceRef.current = 0;
      wedgedSeekRecoveriesRef.current = 0;
      if (seekingInFlightTimeoutRef.current) {
        clearTimeout(seekingInFlightTimeoutRef.current);
        seekingInFlightTimeoutRef.current = null;
      }
      nativeCurrentTimeRef.current = startPos;

      sendNativeOnce(
        { cmd: 'play', loop: isLoopingRef.current, speed: newSpeed, time: startPos, mark_in: activeMarkIn, mark_out: activeMarkOut },
        () => {
          const absLut = (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null;
          apiFetch('/api/decklink/play', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              time: startPos,
              speed: newSpeed,
              video_path: videoPath,
              still_path: null,
              loop: isLoopingRef.current,
              mark_in: activeMarkIn,
              mark_out: activeMarkOut,
              view_mode: viewMode,
              bypass: bypass,
              zebra_mode: zebraMode,
              log_format: logFormat,
              exposure: exposure,
              contrast: contrast,
              pivot: pivot,
              temperature: temperature,
              tint: tint,
              highlights: highlights,
              shadows: shadows,
              cdl_slope: slope,
              cdl_offset: offset,
              cdl_power: power,
              cdl_saturation: saturation,
              lut_path: absLut,
              lut_mix: customLutMix,
              curves: curves,
            })
          }).catch((err) => {
            console.warn('[DeckLink] Reverse play request error:', err);
          });
        }
      );
      if (video && !video.paused) {
        try { video.pause(); } catch (_) {}
      }

      // GUI Viewport: HTML5 video reverse seek via monotonic rAF clock (when native engine does not push preview frames)
      const hasNativePreview = Boolean(
        isNativeViewportActiveRef.current ||
        (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
      );
      if (!hasNativePreview && video) {
        // Always PRIME with a real backward seek so the decoder starts immediately
        // and the rAF reverse clock continues from a clean pipeline. During playback
        // video.currentTime keeps advancing, so a target that is only sub-frame behind
        // resolves to the SAME decoded frame → WebKit fires NO 'seeked' and the in-flight
        // lock wedges (GUI shows a still frame). Nudging a FULL frame back guarantees a
        // real decode. This is the exact J-during-playback freeze trigger.
        reverseStallCountRef.current = 0;
        const primeFps = clipFps || 24;
        const oneFrame = 1 / primeFps;

        const primeSeek = () => {
          if (!isReversingRef.current) { isSeekingInFlightRef.current = false; return; }
          const live = video.currentTime;
          let primeTarget = startPos;
          if (live - primeTarget < oneFrame) {
            primeTarget = Math.max(0.001, live - oneFrame);
            reversePlayheadTimeRef.current = primeTarget;
            lastReqReverseFrameRef.current = Math.round(primeTarget * primeFps);
          }
          try {
            // Mirror-only path (native owns SDI accuracy): fastSeek even at -1x/-2x.
            // The precise backward prime seek is a full-GOP decode on the WebView
            // pipeline — that was the whole-GUI stutter at the instant J was pressed.
            if ((Math.abs(newSpeed) >= 3.5 || isNativeActiveRef.current)
                && typeof video.fastSeek === 'function') {
              video.fastSeek(primeTarget);
            } else {
              video.currentTime = primeTarget;
            }
          } catch (_) {}
        };

        // pause() is asynchronous: when J is pressed mid-playback the element may still
        // be playing here. Arm the in-flight lock now so the rAF clock cannot race us,
        // then issue the prime seek once the pause has actually taken effect.
        isSeekingInFlightRef.current = true;
        armReverseSeekWatchdogRef.current?.(video, Math.abs(newSpeed));
        if (video.paused) {
          primeSeek();
        } else {
          video.addEventListener('pause', primeSeek, { once: true });
        }
      }
      revDbg('J-press(init)', {
        newSpeed,
        startPos: Number((startPos ?? -1).toFixed(3)),
        hasNativePreview,
        native: isNativeActiveRef.current,
        mode: deckLinkModeRef.current,
        deckLinkActive,
        nativeT: nativeCurrentTimeRef.current,
        reversePlayhead: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
        vidT: video ? Number(video.currentTime.toFixed(3)) : null,
        vidPaused: video ? video.paused : null,
        vidRs: video ? video.readyState : null,
        vidSeeking: video ? video.seeking : null,
        vidErr: video && video.error ? video.error.code : null,
        isLooping: isLoopingRef.current,
        duration,
        clipFps,
        markIn: markInRef.current,
        markOut: markOutRef.current,
        lastErr: lastVideoErrorRef.current,
      });
    }

    const absSpeed = Math.abs(newSpeed);
    const label = absSpeed === 1 ? '◀️ Reverse 1x (J)' : `◀️◀️ Reverse ${absSpeed}x (J)`;
    setPlaybackToast(label);
    setTimeout(() => setPlaybackToast(null), 1500);
  }, [hasVideo, stopReverseShuttle, handleShuttlePause, isNativeActive, videoPath, duration, clipDuration, seekTo, customLutEnabled, customLutPath, resolveAbsPath, viewMode, bypass, zebraMode, logFormat, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, customLutMix, curves]);

  const togglePlayPause = useCallback(async () => {
    triggerFeedback('play');
    stopReverseShuttle();
    shuttleSpeedRef.current = 0;
    const video = videoRef.current;
    if (video) video.playbackRate = 1.0;
    if (!hasVideo || !video) {
      setPlaybackToast('ℹ️ Live Playback requires a proxy. Click "⚡ Generate Proxy" to enable live playback for RAW media.');
      setTimeout(() => setPlaybackToast(null), 4000);
      return;
    }

    if (isPlayingRef.current || (video && !video.paused)) {
      handleShuttlePause();
    } else {
      await playVideo();
      setPlaybackToast('▶️ Play');
      setTimeout(() => setPlaybackToast(null), 1500);
    }
  }, [hasVideo, playVideo, stopReverseShuttle, handleShuttlePause]);

  // ─── Mark 3-Point Functions (In / Out & Thumbnail Poster) ───
  const persistMarks = useCallback(async (newIn, newOut) => {
    try {
      setIsUpdatingMarks(true);
      const inTc = (newIn !== null && newIn !== undefined) ? formatTimecode(newIn, clip?.start_tc, clipFps) : null;
      const outTc = (newOut !== null && newOut !== undefined) ? formatTimecode(newOut, clip?.start_tc, clipFps) : null;
      await apiFetch('/api/clip/update_marks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          clip_id: clipId,
          mark_in: newIn,
          mark_out: newOut,
          mark_in_tc: inTc,
          mark_out_tc: outTc,
        })
      });
      if (clip) {
        clip.mark_in = newIn;
        clip.mark_out = newOut;
        clip.mark_in_tc = inTc;
        clip.mark_out_tc = outTc;
      }
    } catch (err) {
      console.warn('[QuickCDL] Failed persisting marks:', err);
    } finally {
      setIsUpdatingMarks(false);
    }
  }, [destDir, clipId, clip, clipFps]);

  const getPlaybackTime = useCallback(() => {
    if (isReversingRef.current && typeof reversePlayheadTimeRef.current === 'number' && reversePlayheadTimeRef.current >= 0) {
      return reversePlayheadTimeRef.current;
    }
    if (isNativeActiveRef.current) {
      if (typeof nativeCurrentTimeRef.current === 'number' && !isNaN(nativeCurrentTimeRef.current)) {
        return nativeCurrentTimeRef.current;
      }
    }
    if (pendingSeekTargetRef.current !== null && pendingSeekTargetRef.current !== undefined) {
      return pendingSeekTargetRef.current;
    }
    const vid = videoRef.current;
    if (vid) {
      if (!vid.paused && typeof currentMediaTimeRef.current === 'number' && currentMediaTimeRef.current >= 0) {
        return currentMediaTimeRef.current;
      }
      if (typeof vid.currentTime === 'number' && !isNaN(vid.currentTime)) {
        return vid.currentTime;
      }
    }
    if (scrubberInputRef.current && scrubberInputRef.current.value !== undefined) {
      const val = parseFloat(scrubberInputRef.current.value);
      if (!isNaN(val)) return val;
    }
    return currentTime || 0;
  }, [currentTime]);

  // Push updated In/Out to the Rust transport driver while playing. The driver is
  // the sole loop-wrap authority (transport_step_bounds) and only reads marks from
  // play payloads — without this, changing a mark mid-play would keep wrapping at
  // the stale mark until the next shuttle start.
  const pushMarksToTransport = useCallback((newIn, newOut) => {
    if (!isNativeActiveRef.current || !isPlayingRef.current) return;
    const t = getPlaybackTime();
    const speed = shuttleSpeedRef.current || 1.0;
    const loop = isLoopingRef.current;
    sendNativeOnce(
      { cmd: 'play', loop, speed, time: t, mark_in: newIn, mark_out: newOut },
      () => phonePlay({ time: t, speed, video_path: videoPath, loop, mark_in: newIn, mark_out: newOut })
    );
  }, [getPlaybackTime, videoPath]);

  const handleSetMarkIn = useCallback(() => {
    triggerFeedback('in');
    const time = getPlaybackTime();
    const snappedTime = Math.round(time * clipFps) / clipFps;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
    const safeIn = Math.max(0, Math.min(maxDur, snappedTime));
    
    // Always use latest markOutRef to prevent stale closure overwrite
    const currentOut = markOutRef.current;
    let newOut = currentOut;
    if (newOut !== null && safeIn > newOut) {
      newOut = null; // Only clear if strictly greater
    }
    
    markInRef.current = safeIn;
    setMarkIn(safeIn);
    if (newOut !== currentOut) {
      markOutRef.current = newOut;
      setMarkOut(newOut);
    }
    persistMarks(safeIn, newOut);
    pushMarksToTransport(safeIn, newOut);
    updateProgressBar(time);
    setPlaybackToast(`[ IN Point: ${formatTimecode(safeIn, clip?.start_tc, clipFps)}`);
    setTimeout(() => setPlaybackToast(null), 2500);
  }, [getPlaybackTime, clipFps, duration, clipDuration, clip?.start_tc, persistMarks, pushMarksToTransport, updateProgressBar]);

  const handleSetMarkOut = useCallback(() => {
    triggerFeedback('out');
    const time = getPlaybackTime();
    const snappedTime = Math.round(time * clipFps) / clipFps;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
    const safeOut = Math.max(0, Math.min(maxDur, snappedTime));
    
    // Always use latest markInRef to prevent stale closure overwrite
    const currentIn = markInRef.current;
    let newIn = currentIn;
    if (newIn !== null && safeOut < newIn) {
      newIn = null; // Only clear if strictly less
    }
    
    markOutRef.current = safeOut;
    setMarkOut(safeOut);
    if (newIn !== currentIn) {
      markInRef.current = newIn;
      setMarkIn(newIn);
    }
    persistMarks(newIn, safeOut);
    pushMarksToTransport(newIn, safeOut);
    updateProgressBar(time);
    setPlaybackToast(`OUT ] Point: ${formatTimecode(safeOut, clip?.start_tc, clipFps)}`);
    setTimeout(() => setPlaybackToast(null), 2500);
  }, [getPlaybackTime, clipFps, duration, clipDuration, clip?.start_tc, persistMarks, pushMarksToTransport, updateProgressBar]);

  const handleClearMarks = useCallback(() => {
    markInRef.current = null;
    markOutRef.current = null;
    setMarkIn(null);
    setMarkOut(null);
    persistMarks(null, null);
    pushMarksToTransport(null, null);
    updateProgressBar(getPlaybackTime());
    setPlaybackToast('⌧ Cleared In/Out Points');
    setTimeout(() => setPlaybackToast(null), 2500);
  }, [persistMarks, pushMarksToTransport, updateProgressBar, getPlaybackTime]);

  const handleJumpToMarkIn = useCallback(() => {
    const activeMarkIn = markInRef.current;
    if (activeMarkIn !== null) {
      seekTo(activeMarkIn);
      setPlaybackToast(`Go to [ IN (${formatTimecode(activeMarkIn, clip?.start_tc, clipFps)})`);
      setTimeout(() => setPlaybackToast(null), 2000);
    } else {
      seekTo(0);
    }
  }, [seekTo, clip?.start_tc, clipFps]);

  const handleJumpToMarkOut = useCallback(() => {
    const activeMarkOut = markOutRef.current;
    if (activeMarkOut !== null) {
      seekTo(activeMarkOut);
      setPlaybackToast(`Go to OUT ] (${formatTimecode(activeMarkOut, clip?.start_tc, clipFps)})`);
      setTimeout(() => setPlaybackToast(null), 2000);
    } else {
      seekTo(duration || 0);
    }
  }, [duration, seekTo, clip?.start_tc, clipFps]);

  const handleFirstFrame = useCallback(() => {
    // 1. Clear any pending seek targets so onSeeked cannot restore old position
    pendingSeekTargetRef.current = null;

    const activeMarkIn = markInRef.current;
    const targetTime = (activeMarkIn !== null && activeMarkIn > 0) ? activeMarkIn : 0;

    // 2. Immediately halt all playback states
    if (isNativeActiveRef.current) {
      nativeStreamRef.current?.sendPause(targetTime);
    }
    const vid = videoRef.current;
    if (vid) {
      try { vid.pause(); } catch (_) {}
      try { vid.currentTime = targetTime; } catch (_) {}
    }
    isPlayingRef.current = false;
    setIsPlaying(false);

    // 3. Update scrubber slider DOM and Timecode display immediately to targetTime
    updateProgressBar(targetTime);
    if (timecodeDisplayRef.current) {
      timecodeDisplayRef.current.textContent = formatTimecode(targetTime, safeClip?.start_tc, clipFps);
    }
    setCurrentTime(targetTime);
    nativeCurrentTimeRef.current = targetTime;

    // 4. Command DeckLink Engine if active
    if (isNativeActiveRef.current) {
      setNativePendingSeek(targetTime);
      const frameIndex = targetTime * (clipFps || 24);
      nativeStreamRef.current?.sendScrub(frameIndex, true);
    } else if (deckLinkActive && deckLinkModeRef.current === 'ffmpeg_native') {
      apiFetch('/api/decklink/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: targetTime })
      }).catch(() => {});
    }

    // 5. Force WebGL redraw on seeked or immediately
    const gl = glContextRef.current;
    if (gl && vid && glTextureRef.current) {
      uploadSourceTexture(gl, vid, true);
      renderWebGL();
      setScopeTrigger(prev => prev + 1);
    }

    const label = (activeMarkIn !== null && activeMarkIn > 0)
      ? `⏮ Jump to [ IN (${formatTimecode(targetTime, safeClip?.start_tc, clipFps)})`
      : `⏮ First Frame (${formatTimecode(0, safeClip?.start_tc, clipFps)})`;
    setPlaybackToast(label);
    setTimeout(() => setPlaybackToast(null), 1500);
  }, [clipFps, safeClip?.start_tc, deckLinkActive, renderWebGL, uploadSourceTexture, setNativePendingSeek, updateProgressBar]);

  const handleLastFrame = useCallback(() => {
    // 1. Clear any pending seek targets so onSeeked cannot restore old position
    pendingSeekTargetRef.current = null;

    const activeMarkOut = markOutRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 0);
    const targetTime = (activeMarkOut !== null && activeMarkOut > 0)
      ? Math.max(0, activeMarkOut - (1.0 / (clipFps || 24)))
      : Math.max(0, maxDur - (1.0 / (clipFps || 24)));

    // 2. Immediately halt all playback states
    if (isNativeActiveRef.current) {
      nativeStreamRef.current?.sendPause(targetTime);
    }
    const vid = videoRef.current;
    if (vid) {
      try { vid.pause(); } catch (_) {}
      try { vid.currentTime = targetTime; } catch (_) {}
    }
    isPlayingRef.current = false;
    setIsPlaying(false);

    // 3. Update scrubber slider DOM and Timecode display immediately to targetTime
    updateProgressBar(targetTime);
    if (timecodeDisplayRef.current) {
      timecodeDisplayRef.current.textContent = formatTimecode(targetTime, safeClip?.start_tc, clipFps);
    }
    setCurrentTime(targetTime);
    nativeCurrentTimeRef.current = targetTime;

    // 4. Command DeckLink Engine if active
    if (isNativeActiveRef.current) {
      setNativePendingSeek(targetTime);
      const frameIndex = targetTime * (clipFps || 24);
      nativeStreamRef.current?.sendScrub(frameIndex, true);
    } else if (deckLinkActive && deckLinkModeRef.current === 'ffmpeg_native') {
      apiFetch('/api/decklink/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: targetTime })
      }).catch(() => {});
    }

    // 5. Force WebGL redraw on seeked or immediately
    const gl = glContextRef.current;
    if (gl && vid && glTextureRef.current) {
      uploadSourceTexture(gl, vid, true);
      renderWebGL();
      setScopeTrigger(prev => prev + 1);
    }

    const label = (activeMarkOut !== null && activeMarkOut > 0)
      ? `⏭ Jump to OUT ] (${formatTimecode(targetTime, safeClip?.start_tc, clipFps)})`
      : `⏭ Last Frame (${formatTimecode(targetTime, safeClip?.start_tc, clipFps)})`;
    setPlaybackToast(label);
    setTimeout(() => setPlaybackToast(null), 1500);
  }, [clipFps, safeClip?.start_tc, deckLinkActive, renderWebGL, uploadSourceTexture, setNativePendingSeek, updateProgressBar, duration, clipDuration]);

  const handleSetThumbnailPoster = useCallback(async () => {
    triggerFeedback('thumb');
    if (isSettingThumb) return;
    setIsSettingThumb(true);
    const time = getPlaybackTime();
    const snappedTime = Math.round(time * clipFps) / clipFps;
    const timeTc = formatTimecode(snappedTime, clip?.start_tc, clipFps);
    
    // Only capture from canvas if NOT in native playback mode (in native mode, canvas is idle/bypassed)
    let imageBase64 = null;
    if (!isNativeViewportActiveRef.current) {
      if (renderWebGL) {
        renderWebGL();
      }
      const canvas = canvasRef.current;
      if (canvas) {
        try {
          imageBase64 = canvas.toDataURL('image/jpeg', 0.95);
        } catch (err) {
          console.warn('[QuickCDL] Failed capturing canvas image:', err);
        }
      }
    }

    try {
      const res = await apiFetch('/api/clip/set_thumbnail_frame', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          clip_id: clipId,
          time: snappedTime,
          time_pos: snappedTime,
          timecode: timeTc,
          image_base64: imageBase64
        })
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        setThumbnailTime(snappedTime);
        setPlaybackToast(`📌 Cover Thumbnail set to ${timeTc}!`);
        if (onLookSaved) {
          onLookSaved(clipId, {
            thumbnail_time: snappedTime,
            thumbnail_timecode: timeTc,
            thumbnail_poster_path: data.thumbnail_path || (data.updated_paths && data.updated_paths[0]),
            thumbnail_updated_at: data.thumbnail_updated_at
          });
        }
      } else {
        setPlaybackToast(`❌ Failed setting thumbnail: ${data.detail || 'Error'}`);
      }
    } catch (err) {
      setPlaybackToast(`❌ Error: ${err.message}`);
    } finally {
      setIsSettingThumb(false);
      setTimeout(() => setPlaybackToast(null), 2500);
    }
  }, [isSettingThumb, clipId, destDir, currentTime, clipFps, clip?.start_tc, renderWebGL, onLookSaved, getPlaybackTime]);

  const handleExtractSpeedFlowStills = useCallback(async () => {
    triggerFeedback('sf');
    if (isExtractingSf || !destDir) return;
    setIsExtractingSf(true);
    setPlaybackToast('⚡ Extracting SpeedFlow 3-Frame grab (Clapper, In, Out)...');
    try {
      const res = await apiFetch('/api/speedflow/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, extract_stills: true })
      });
      const data = await res.json();
      if (res.ok) {
        setPlaybackToast(`⚡ SpeedFlow 3-Frame Stills & Manifest Ready (${data.total_clips || 1} clips)!`);
      } else {
        setPlaybackToast(`❌ Failed extracting SpeedFlow stills: ${data.detail || 'Error'}`);
      }
    } catch (err) {
      setPlaybackToast(`❌ Error: ${err.message}`);
    } finally {
      setIsExtractingSf(false);
      setTimeout(() => setPlaybackToast(null), 3500);
    }
  }, [isExtractingSf, destDir]);

  // ─── Keyboard Navigation ───
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.target.tagName === 'INPUT' && e.target.type !== 'range') || e.target.tagName === 'TEXTAREA') {
        return;
      }
      if (e.target.tagName === 'SELECT') {
        if ([' ', 'Space', 'i', 'I', 'o', 'O', 'p', 'P', 'q', 'Q', 'w', 'W', 'Home', 'End', 'ArrowLeft', 'ArrowRight', 'Escape'].includes(e.key) || e.code === 'Space') {
          try { e.target.blur(); } catch (_) {}
        } else {
          return;
        }
      }
      if (e.key === 'Escape') {
        handleClose();
      } else if (e.key === ' ' || e.code === 'Space') {
        e.preventDefault();
        togglePlayPause();
      } else if (
        e.key === 'Home' ||
        e.key === 'h' ||
        e.key === 'H' ||
        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowLeft') ||
        e.key === 'ArrowUp'
      ) {
        e.preventDefault();
        handleFirstFrame();
      } else if (
        e.key === 'End' ||
        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowRight') ||
        e.key === 'ArrowDown'
      ) {
        e.preventDefault();
        handleLastFrame();
      } else if (!e.metaKey && !e.ctrlKey && e.key === 'ArrowLeft') {
        e.preventDefault();
        if (e.shiftKey) stepFrame(-Math.round(clipFps || 24));
        else stepFrame(-1);
      } else if (!e.metaKey && !e.ctrlKey && e.key === 'ArrowRight') {
        e.preventDefault();
        if (e.shiftKey) stepFrame(Math.round(clipFps || 24));
        else stepFrame(1);
      } else if (e.key === '1') {
        handleSwitchViewMode('lut1');
      } else if (e.key === '2') {
        handleSwitchViewMode('log');
      } else if (e.key === '3') {
        handleSwitchViewMode('false_color');
      } else if (e.key === '4') {
        handleSwitchViewMode('zebra');
      } else if (e.key === '5') {
        handleSwitchViewMode('blue_only');
      } else if (e.key === '6') {
        handleSwitchViewMode('mono');
      } else if (e.key === 'b' || e.key === 'B') {
        setBypass(prev => !prev);
      } else if ((e.metaKey || e.ctrlKey) && (e.key === 'c' || e.key === 'C')) {
        e.preventDefault();
        handleCopyGrade();
      } else if ((e.metaKey || e.ctrlKey) && (e.key === 'v' || e.key === 'V')) {
        e.preventDefault();
        handlePasteGrade();
      } else if ((e.metaKey || e.ctrlKey) && e.key === 's') {
        e.preventDefault();
        handleSave();
      } else if (e.key === 'm' || e.key === 'M') {
        setSplitScreenMode(prev => !prev);
      } else if (e.altKey && (e.key === 'x' || e.key === 'X')) {
        e.preventDefault();
        handleClearMarks();
      } else if (e.altKey && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        markInRef.current = null;
        setMarkIn(null);
        persistMarks(null, markOutRef.current);
        setPlaybackToast('⌧ Cleared [ IN Point');
        setTimeout(() => setPlaybackToast(null), 2000);
      } else if (e.altKey && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        markOutRef.current = null;
        setMarkOut(null);
        persistMarks(markInRef.current, null);
        setPlaybackToast('⌧ Cleared OUT ] Point');
        setTimeout(() => setPlaybackToast(null), 2000);
      } else if (e.shiftKey && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        handleJumpToMarkIn();
      } else if (e.shiftKey && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        handleJumpToMarkOut();
      } else if (e.shiftKey && (e.key === 't' || e.key === 'T')) {
        e.preventDefault();
        handleSetThumbnailPoster();
      } else if (e.shiftKey && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        handleExtractSpeedFlowStills();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        handleSetMarkIn();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        handleSetMarkOut();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'q' || e.key === 'Q')) {
        e.preventDefault();
        handleJumpToMarkIn();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'w' || e.key === 'W')) {
        e.preventDefault();
        handleJumpToMarkOut();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'p' || e.key === 'P')) {
        e.preventDefault();
        handleSetThumbnailPoster();
      } else if (e.key === 'x' || e.key === 'X') {
        if (splitScreenMode) handleMatchShot();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        // M1: stamp on EVERY press (not only auto-repeats): the first repeat of a
        // new hold must be measured from the real press, not a stale stamp left by
        // the previous hold. The gate still only throttles OS auto-repeat (~4/s).
        const now = performance.now();
        if (e.repeat && now - (lastShuttleKeyRef.current.k || 0) < 250) return;
        lastShuttleKeyRef.current.k = now;
        isKPressedRef.current = true;
        handleShuttlePause();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'j' || e.key === 'J')) {
        e.preventDefault();
        // M1: stamp every press, throttle only auto-repeat — see K branch.
        const now = performance.now();
        if (e.repeat && now - (lastShuttleKeyRef.current.j || 0) < 250) return;
        lastShuttleKeyRef.current.j = now;
        if (isKPressedRef.current) {
          stepFrame(-1);
          setPlaybackToast('|◀ Step -1 frame');
          setTimeout(() => setPlaybackToast(null), 1000);
        } else {
          handleShuttleReverse();
        }
      // M3: exclude Shift — with Shift held e.key is 'L', so this branch used to
      // swallow Shift+L and the loop-toggle branch below was unreachable dead code.
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && (e.key === 'l' || e.key === 'L')) {
        e.preventDefault();
        // M1: stamp every press, throttle only auto-repeat — see K branch.
        const now = performance.now();
        if (e.repeat && now - (lastShuttleKeyRef.current.l || 0) < 250) return;
        lastShuttleKeyRef.current.l = now;
        if (isKPressedRef.current) {
          stepFrame(1);
          setPlaybackToast('▶| Step +1 frame');
          setTimeout(() => setPlaybackToast(null), 1000);
        } else {
          handleShuttleForward();
        }
      } else if (
        (e.key.toLowerCase() === 'l' && e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) ||
        ((e.metaKey || e.ctrlKey) && (e.key.toLowerCase() === 'l')) ||
        e.key === '/' || e.key === '\\'
      ) {
        e.preventDefault();
        setIsLooping(prev => {
          const next = !prev;
          setPlaybackToast(next ? '🔁 Loop: ON' : '➡️ Loop: OFF');
          setTimeout(() => setPlaybackToast(null), 1200);
          if (nativeStreamRef.current && isPlayingRef.current) {
            const curTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
            nativeStreamRef.current.sendPlay(next, curTime, shuttleSpeedRef.current || 1.0);
          }
          return next;
        });
      }
    };

    const handleKeyUp = (e) => {
      if (e.key === 'k' || e.key === 'K') {
        isKPressedRef.current = false;
      }
    };

    // M4: a keyup is lost when the window blurs while K is held (alt-tab /
    // click-away mid-shuttle), leaving isKPressedRef stuck true so J/L degenerate
    // into frame-steps forever. Clear the latch on window blur.
    const handleWindowBlur = () => {
      isKPressedRef.current = false;
    };

    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    window.addEventListener('blur', handleWindowBlur);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
      window.removeEventListener('blur', handleWindowBlur);
    };
  }, [exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, notes, logFormat, destDir, clipId, duration, isPlaying, hasVideo, customLutEnabled, customLutMix, splitScreenMode, handleMatchShot, handleSetMarkIn, handleSetMarkOut, handleClearMarks, handleJumpToMarkIn, handleJumpToMarkOut, handleFirstFrame, handleLastFrame, handleSetThumbnailPoster, handleExtractSpeedFlowStills, markIn, markOut, persistMarks, togglePlayPause, handleShuttlePause, handleShuttleForward, handleShuttleReverse, stepFrame, seekTo, clipFps]);

  // ─── Run EV analysis ───
  const runAnalysis = useCallback(async (forcedLogFormat) => {
    const srcStill = logStillPath || stillPath;
    let targetFormat = forcedLogFormat || logFormat;

    // If format is missing, try auto-detecting via backend first
    if (!targetFormat) {
      setAnalyzing(true);
      try {
        const filePath = clip?.ingested_path || clip?.original_path || clip?.path || '';
        const res = await apiFetch('/api/color/detect_format', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            file_path: filePath,
            clip_name: clip?.name || '',
            dest_dir: destDir || '',
            clip_id: clipId || ''
          })
        });
        const data = await res.json();
        if (data.ok && data.log_format) {
          targetFormat = data.log_format;
          setLogFormat(targetFormat);
          setLogFormatDetected(true);
        }
      } catch (_) {}
    }

    if (!srcStill || !targetFormat) {
      setAnalyzeError(!targetFormat ? 'Please select a Camera Log format.' : 'No still image available for analysis.');
      setAnalyzing(false);
      return;
    }
    setAnalyzing(true);
    setAnalyzeError(null);
    try {
      const res = await apiFetch('/api/color/analyze_still', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ still_path: srcStill, log_format: targetFormat, sample_step: 4 })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Analysis failed');
      setAnalysis(data.analysis);
    } catch (err) {
      setAnalyzeError(err.message);
    } finally {
      setAnalyzing(false);
    }
  }, [logFormat, clip, logStillPath, stillPath, destDir, clipId]);

  useEffect(() => {
    if (viewMode === 'false_color' && logFormat && !analysis && !analyzing) {
      runAnalysis(logFormat);
    }
  }, [viewMode, logFormat]);

  const resetAllNeutral = () => {
    setExposure(0.0);
    setContrast(1.0);
    setPivot(0.18);
    setTemperature(0.0);
    setTint(0.0);
    setHighlights(0.0);
    setShadows(0.0);
    setSaturation(1.0);
    setSlope([1.0, 1.0, 1.0]);
    setOffset([0.0, 0.0, 0.0]);
    setPower([1.0, 1.0, 1.0]);
    setCurves(DEFAULT_CURVES);
    curvesRef.current = DEFAULT_CURVES;
    if (glContextRef.current) {
      uploadCurveTexture(glContextRef.current, DEFAULT_CURVES);
    }
    setBypass(false);
    setViewMode('log');
    handleUnloadCube();
    markDirty();

    // Instant zero-delay sync to DeckLink SDI output
    if (deckLinkActive) {
      const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
      apiFetch('/api/decklink/update_grade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          view_mode: 'log',
          bypass: false,
          zebra_mode: zebraMode,
          log_format: logFormat,
          exposure: 0.0,
          contrast: 1.0,
          pivot: 0.18,
          temperature: 0.0,
          tint: 0.0,
          highlights: 0.0,
          shadows: 0.0,
          cdl_slope: [1.0, 1.0, 1.0],
          cdl_offset: [0.0, 0.0, 0.0],
          cdl_power: [1.0, 1.0, 1.0],
          cdl_saturation: 1.0,
          curves: DEFAULT_CURVES,
          lut_path: "",
          lut_mix: 1.0,
          still_path: hasVideo ? null : activeStill,
          video_path: videoPath,
          refresh_frame: true,
          time: videoRef.current ? videoRef.current.currentTime : 0,
        })
      }).catch(() => {});
    }
  };

  const buildCDLPayload = () => ({
    dest_dir:        destDir,
    clip_id:         clipId,
    clip_name:       clip.name,
    exposure,
    contrast,
    pivot,
    temperature,
    tint,
    highlights,
    shadows,
    slope,
    offset,
    power,
    saturation,
    curves,
    log_format:      logFormat,
    custom_lut_name: customLutName,
    custom_lut_path: customLutPath,
    custom_lut_mix:  customLutMix,
    notes,
  });

  const handleSave = async () => {
    setSaving(true);
    setSaveResult(null);
    try {
      const res = await apiFetch('/api/color/cdl/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildCDLPayload())
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setSaveResult({ ok: true, msg: d.is_neutral ? 'Grade reset & removed from session looks' : 'Grade & CDL saved to session_looks.json' });
      setIsDirty(false);
      if (onLookSaved) onLookSaved(clipId, d.looks);
    } catch (err) {
      setSaveResult({ ok: false, msg: err.message });
    } finally {
      setSaving(false);
    }
  };

  const handleExportCDL = async (customName = null) => {
    setExporting('cdl');
    setExportResult(null);
    try {
      const payload = {
        ...buildCDLPayload(),
        custom_export_name: (typeof customName === 'string' && customName.trim()) ? customName.trim() : undefined
      };
      const res = await apiFetch('/api/color/cdl/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Export failed');
      const fileName = d.filename || (d.path ? d.path.split('/').pop() : 'grade.cdl');
      setExportResult({ ok: true, msg: `CDL XML Exported: ${fileName}` });
      setPlaybackToast(`✅ CDL Exported: ${fileName}`);
      setTimeout(() => setPlaybackToast(null), 5000);
      setLastExported('cdl');
      setTimeout(() => setLastExported(null), 3000);
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
      setPlaybackToast(`❌ Export failed: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setExporting(null);
      setExportModal(prev => ({ ...prev, open: false }));
    }
  };

  const handleExportCube = async (size = 33, customName = null) => {
    setExporting(`cube${size}`);
    setExportResult(null);
    try {
      const payload = {
        ...buildCDLPayload(),
        lut_size: size,
        custom_export_name: (typeof customName === 'string' && customName.trim()) ? customName.trim() : undefined
      };
      const res = await apiFetch('/api/color/lut/export_cube', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Export failed');
      const targetName = d.filename || d.library_name || (d.path ? d.path.split('/').pop() : `LUT_${size}pt.cube`);
      setExportResult({ ok: true, msg: `3D LUT (${size}pt) Exported: ${targetName}` });
      setPlaybackToast(`✅ 3D LUT (${size}pt) Saved to ${targetName}!`);
      setTimeout(() => setPlaybackToast(null), 5000);
      setLastExported(`cube${size}`);
      setTimeout(() => setLastExported(null), 3000);
      try {
        const lutsRes = await apiFetch('/api/luts');
        const lutsData = await lutsRes.json();
        if (lutsData.luts) setAvailableLuts(lutsData.luts);
      } catch (e) {}
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
      setPlaybackToast(`❌ Export failed: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setExporting(null);
      setExportModal(prev => ({ ...prev, open: false }));
    }
  };

  const openExportModal = (type) => {
    const cleanNotes = notes ? notes.trim().replace(/[^a-zA-Z0-9_\-]/g, '_') : '';
    const safeClipName = (clip.name || clipId || 'Clip').replace(/\.[^/.]+$/, '').replace(/[^a-zA-Z0-9_\-]/g, '_');
    const initialName = cleanNotes ? `${safeClipName}_${cleanNotes}` : `${safeClipName}_Grade`;
    setExportModal({ open: true, type, initialName });
  };

  const handleExportSidecar = async () => {
    setExporting('sidecar');
    setExportResult(null);
    try {
      const res = await apiFetch('/api/color/braw/export_sidecar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...buildCDLPayload(),
          ingested_path: resolveAbsPath(clip.ingested_path || clip.path) || '',
          iso: clip.iso || 800,
          kelvin: clip.kelvin || 5600
        })
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Export failed');
      const fileName = d.path ? d.path.split('/').pop() : '.sidecar';
      setExportResult({ ok: true, msg: `BRAW .sidecar Exported: ${fileName}` });
      setPlaybackToast(`✅ BRAW .sidecar Exported: ${fileName}!`);
      setTimeout(() => setPlaybackToast(null), 5000);
      setLastExported('sidecar');
      setTimeout(() => setLastExported(null), 3000);
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
      setPlaybackToast(`❌ Export failed: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setExporting(null);
    }
  };

  // ─── Copy / Paste Grade & Batch Propagation ───
  const handleCopyGrade = () => {
    try {
      const gradeData = buildCDLPayload();
      localStorage.setItem('loaderflow_grade_clipboard', JSON.stringify(gradeData));
      setPlaybackToast('📋 Grade Copied! Press ⌘V / Ctrl+V to paste onto any clip.');
      setTimeout(() => setPlaybackToast(null), 4000);
    } catch (e) {
      setPlaybackToast(`❌ Copy error: ${e.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    }
  };

  const handlePasteGrade = () => {
    try {
      const raw = localStorage.getItem('loaderflow_grade_clipboard');
      if (!raw) {
        setPlaybackToast('⚠️ Clipboard is empty! Copy a grade first (⌘C).');
        setTimeout(() => setPlaybackToast(null), 3000);
        return;
      }
      const g = JSON.parse(raw);
      if (g.exposure !== undefined) setExposure(g.exposure);
      if (g.contrast !== undefined) setContrast(g.contrast);
      if (g.pivot !== undefined) setPivot(g.pivot);
      if (g.temperature !== undefined) setTemperature(g.temperature);
      if (g.tint !== undefined) setTint(g.tint);
      if (g.highlights !== undefined) setHighlights(g.highlights);
      if (g.shadows !== undefined) setShadows(g.shadows);
      if (g.slope) setSlope(g.slope);
      if (g.offset) setOffset(g.offset);
      if (g.power) setPower(g.power);
      if (g.saturation !== undefined) setSaturation(g.saturation);
      if (g.curves) {
        setCurves(g.curves);
        curvesRef.current = g.curves;
        if (glContextRef.current) uploadCurveTexture(glContextRef.current, g.curves);
      }
      if (g.notes !== undefined) setNotes(g.notes);
      if (g.custom_lut_path) {
        handleSelectLutPath(g.custom_lut_path);
      } else if (g.custom_lut_path === null || g.custom_lut_name === null) {
        handleUnloadCube();
      }
      if (g.custom_lut_mix !== undefined) setCustomLutMix(g.custom_lut_mix);
      markDirty();
      setPlaybackToast('📥 Grade Pasted from Clipboard (⌘V)!');
      setTimeout(() => setPlaybackToast(null), 4000);
    } catch (err) {
      setPlaybackToast(`❌ Could not paste grade: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    }
  };

  const handleBatchApply = async (targetType) => {
    try {
      setBatchApplying(targetType);
      const episodeLabel = clip.episode_folder || (clip.episode ? `Episode_${clip.episode}` : '');
      const label = targetType === 'scene'
        ? `${episodeLabel ? `${episodeLabel} · ` : ''}Scene ${clip.scene || '-'}`
        : (targetType === 'card' ? `Card ${clip.card || '-'}` : 'All Clips');
      setPlaybackToast(`⚡ Applying Look to entire ${label}...`);
      const payload = {
        ...buildCDLPayload(),
        target_type: targetType,
        scene: clip.scene || '',
        card: clip.card || '',
        // A scene number is not unique across a series. Scene scope must carry the
        // episode; card/clip/all ignore this field.
        episode: episodeLabel,
      };
      const res = await apiFetch('/api/color/batch_apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Batch apply failed');
      setPlaybackToast(`🎉 Look Applied to ${d.applied_count} clips in ${label}!`);
      setTimeout(() => setPlaybackToast(null), 5000);
      if (onLookSaved) onLookSaved(clipId);
    } catch (err) {
      setPlaybackToast(`❌ Batch apply error: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    } finally {
      setTimeout(() => setBatchApplying(null), 1200);
    }
  };

  const maxTrackDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 99999,
        background: '#080a0e',
        backdropFilter: 'blur(12px)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'stretch',
        justifyContent: 'space-between',
        userSelect: 'none'
      }}
    >
      {/* Built-in FilePicker modal for browsing .cube files */}
      <FilePicker
        isOpen={filePickerOpen}
        onClose={() => setFilePickerOpen(false)}
        onSelect={(selectedPath) => {
          setFilePickerOpen(false);
          handleSelectLutPath(selectedPath);
        }}
        pickFile={true}
      />

      {/* Hidden IP Camera Image Element for MJPEG Stream */}
      {isLiveMode && (
        <img
          ref={ipCamImgRef}
          crossOrigin="anonymous"
          style={{ position: 'fixed', top: 0, left: 0, width: 1, height: 1, opacity: 0.01, pointerEvents: 'none', zIndex: -1000 }}
          onLoad={() => {
            if (glContextRef.current && glTextureRef.current && ipCamImgRef.current) {
              uploadSourceTexture(glContextRef.current, ipCamImgRef.current);
              if (renderWebGLRef.current) renderWebGLRef.current(true);
            }
            setScopeTrigger(prev => prev + 1);
          }}
          onError={() => {
            console.warn('[LiveFeed] CCTV stream error/offline');
            setPlaybackToast('⚠️ CCTV Stream Offline (192.168.1.108)');
            const tcCanvas = getTestChartCanvas();
            const gl = glContextRef.current;
            if (gl && tcCanvas && glTextureRef.current) {
              uploadSourceTexture(gl, tcCanvas);
            }
            if (renderWebGLRef.current) renderWebGLRef.current();
            setScopeTrigger(prev => prev + 1);
          }}
        />
      )}

      {/* Hidden Video element for WebGL Realtime 60fps Texture Pipeline */}
      {hasVideo && (
        <video
          ref={videoRef}
          src={isNativeViewportActive ? undefined : (isLiveMode ? undefined : (videoUrl || undefined))}
          autoPlay={isLiveMode}
          preload="auto"
          crossOrigin="anonymous"
          playsInline
          muted
          loop={Boolean(isLooping && markIn === null && markOut === null)}
          onLoadedData={() => {
            vDirtyRef.current = true;
            if (preparingProxyToastRef.current) {
              preparingProxyToastRef.current = false;
              setPlaybackToast(null);
            }
            if (videoRef.current && glContextRef.current && glTextureRef.current) {
              if (uploadSourceTexture(glContextRef.current, videoRef.current, false)) {
                hasUploadedVideoRef.current = true;
              }
              renderWebGL();
            }
            setScopeTrigger(prev => prev + 1);
          }}
          onCanPlay={() => {
            vDirtyRef.current = true;
            if (!isLiveMode && videoRef.current && (!duration || isNaN(duration) || duration <= 0)) {
              const vDur = videoRef.current.duration;
              if (typeof vDur === 'number' && isFinite(vDur) && !isNaN(vDur) && vDur > 0) {
                setDuration(vDur);
              } else {
                const fallbackDur = parseClipDuration(clip, clipFps);
                if (fallbackDur > 0) setDuration(fallbackDur);
              }
            }
            if (markInRef.current !== null && markInRef.current > 0 && videoRef.current && videoRef.current.currentTime < markInRef.current) {
              try { videoRef.current.currentTime = markInRef.current; } catch (_) {}
            }
            if (videoRef.current && glContextRef.current && glTextureRef.current) {
              if (uploadSourceTexture(glContextRef.current, videoRef.current, false)) {
                hasUploadedVideoRef.current = true;
              }
              renderWebGL();
            }
            setScopeTrigger(prev => prev + 1);
          }}
          onLoadedMetadata={e => {
            vDirtyRef.current = true;
            if (!isLiveMode) {
              const v = e.target;
              const vDur = v.duration;
              if (typeof vDur === 'number' && isFinite(vDur) && !isNaN(vDur) && vDur > 0) {
                setDuration(vDur);
              } else {
                const fallbackDur = parseClipDuration(clip, clipFps);
                if (fallbackDur > 0) setDuration(fallbackDur);
              }
              const targetInitTimeBase = (markInRef.current !== null && markInRef.current > 0) ? markInRef.current : 0.001;
              // ── Mid-transport reload guard (the "GUI snaps to the shootlist still" bug) ──
              // Any reload of this element while the transport is already running (candidate
              // swap after a media error, playable-media override, src change) used to reset the
              // picture to 0.001 — visually identical to the clip's still thumbnail. Re-anchor to
              // the live transport position instead so the GUI resumes where playback already is.
              let targetInitTime = targetInitTimeBase;
              const transportRunning = Boolean(isPlayingRef.current || isReversingRef.current || shuttleSpeedRef.current < 0);
              if (transportRunning) {
                const revT = (typeof reversePlayheadTimeRef.current === 'number') ? reversePlayheadTimeRef.current : null;
                const transportT = (isReversingRef.current && revT !== null && revT > 0)
                  ? revT
                  : (isNativeActiveRef.current ? nativeCurrentTimeRef.current : null);
                const maxT = (typeof v.duration === 'number' && isFinite(v.duration) && v.duration > 0)
                  ? Math.max(0, v.duration - 0.04)
                  : null;
                if (typeof transportT === 'number' && isFinite(transportT) && transportT > targetInitTime) {
                  targetInitTime = (maxT !== null) ? Math.min(transportT, maxT) : transportT;
                  revDbg('reload-resume', {
                    targetInitTime,
                    revT,
                    nativeT: nativeCurrentTimeRef.current,
                    rev: isReversingRef.current,
                    spd: shuttleSpeedRef.current,
                  });
                }
              }
              if (v.currentTime < targetInitTime) {
                try { v.currentTime = targetInitTime; } catch (err) {}
              }
              nativeCurrentTimeRef.current = targetInitTime;
              setCurrentTime(targetInitTime);
              updateProgressBar(targetInitTime);
            }
            setScopeTrigger(prev => prev + 1);
          }}
          onDurationChange={e => {
            if (!isLiveMode) {
              const v = e.target;
              const vDur = v.duration;
              if (typeof vDur === 'number' && isFinite(vDur) && !isNaN(vDur) && vDur > 0) {
                setDuration(vDur);
              }
            }
          }}
          onSeeked={() => {
            const vid = videoRef.current;
            if (!vid) return;
            vDirtyRef.current = true;
            if (seekingInFlightTimeoutRef.current) {
              clearTimeout(seekingInFlightTimeoutRef.current);
              seekingInFlightTimeoutRef.current = null;
            }
            // Healthy seek completed — clear any accumulated stall count
            // and advance the reverse playhead so the rAF loop advances
            // targetFrame and issues the next seek to a newer position.
            reverseStallCountRef.current = 0;
            // Native mode: the engine reverse clock is authoritative — do NOT
            // overwrite it with the (lagging) HTML5 preview seek position.
            if (!isNativeActiveRef.current) {
              nativeCurrentTimeRef.current = vid.currentTime;
              reversePlayheadTimeRef.current = vid.currentTime;
            }
            currentMediaTimeRef.current = vid.currentTime;
            isSeekingRef.current = false;

            // ── WebKit Defense: Spurious play-after-seek prevention ──
            // Option A: During reverse, ensure video stays paused to eliminate forward-backward jitter.
            const isRevMode = isReversingRef.current || shuttleSpeedRef.current < 0;
            if ((!isPlayingRef.current || isRevMode) && !vid.paused) {
              try { vid.pause(); } catch (_) {}
            } else if (isPlayingRef.current && !isRevMode && vid.paused && !isScrubbingRef.current && shuttleSpeedRef.current >= 0) {
              vid.play().catch(() => {});
            }

            if (seekingTimeoutRef.current) {
              clearTimeout(seekingTimeoutRef.current);
              seekingTimeoutRef.current = null;
            }

            // Upload the freshly decoded frame, then consume the queued native reverse
            // seek. MUST run AFTER the frame is actually presented.
            const finalizeSeek = () => {
              isSeekingInFlightRef.current = false;
              seekingSinceRef.current = 0;
              const gl = glContextRef.current;
              let uploadedOk = false;
              if (gl && glTextureRef.current) {
                uploadedOk = uploadSourceTexture(gl, vid, true);
                if (uploadedOk) {
                  hasUploadedVideoRef.current = true;
                }
                renderWebGL(true);
              }
              revSeekedTickRef.current += 1;
              if (DEBUG_REVERSE && revSeekedTickRef.current % 15 === 0) {
                revDbg('seeked', {
                  uploadedOk,
                  vidT: Number(vid.currentTime.toFixed(3)),
                  rp: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
                  seeking: vid.seeking,
                  rs: vid.readyState,
                  err: vid.error ? vid.error.code : null,
                  pend: pendingReverseSeekRef.current,
                });
              }
              if (pendingReverseSeekRef.current !== null) {
                pendingReverseSeekRef.current = null;
              }
            };

            if (isLinux && isRevMode && isNativeActiveRef.current && typeof vid.requestVideoFrameCallback === 'function') {
              // Native reverse preview: WebKitGTK clears to black on seek and fires
              // 'seeked' BEFORE the decoded frame is presented. Wait for the
              // real presented frame (rVFC) and only then upload + advance the queue.
              let finalized = false;
              const onPresented = () => {
                if (finalized) return;
                finalized = true;
                finalizeSeek();
              };
              vid.requestVideoFrameCallback(onPresented);
              setTimeout(onPresented, 250);
            } else {
              finalizeSeek();
            }
            if (pendingSeekTargetRef.current !== null) {
              const nextTarget = pendingSeekTargetRef.current;
              pendingSeekTargetRef.current = null;
              isSeekingRef.current = true;
              lastSeekStartTimeRef.current = performance.now();
              if (seekingTimeoutRef.current) clearTimeout(seekingTimeoutRef.current);
              seekingTimeoutRef.current = setTimeout(() => {
                isSeekingRef.current = false;
              }, 300);
              try {
                vid.currentTime = nextTarget;
              } catch (err) {}
            }

            // Heavy operations (Scopes & DeckLink 8MB readback) are ONLY executed when NOT actively scrubbing or reversing!
            if (!isScrubbingRef.current && !isReversingRef.current && shuttleSpeedRef.current >= 0) {
              setScopeTrigger(prev => prev + 1);
              if (deckLinkActive && !isPlaying && deckLinkModeRef.current !== 'ffmpeg_native') {
                pushVideoFrameToDeckLink();
              }
            }
          }}
          onPlay={(e) => {
            const vid = e.target;
            vDirtyRef.current = true;
            // Intercept spurious WebKit 'play' events fired during scrub, reverse, or when player is paused.
            // Option A: During reverse shuttle, keep video paused to eliminate forward playback between backward seeks.
            const reverseActive = isReversingRef.current || shuttleSpeedRef.current < 0;
            if (isScrubbingRef.current || !isPlayingRef.current || reverseActive) {
              try { vid.pause(); } catch (_) {}
              return;
            }
            isPlayingRef.current = true;
            setIsPlaying(true);
            if (startRVFCRef.current) {
              startRVFCRef.current();
            }
          }}
          onPause={(e) => {
            const vid = e.target;
            // If paused due to reaching ended while loop is ON, preserve isPlaying for seamless onEnded restart
            if (vid && vid.ended && isLoopingRef.current) {
              return;
            }
            if (shuttleSpeedRef.current < 0 || isReversingRef.current) return;
            vDirtyRef.current = true;
            isPlayingRef.current = false;
            setIsPlaying(false);
            if (videoRef.current && glContextRef.current && glTextureRef.current) {
              uploadSourceTexture(glContextRef.current, videoRef.current, false);
              renderWebGL();
            }
            setScopeTrigger(prev => prev + 1);
          }}
          onEnded={() => {
            if (isLiveMode) return;
            // Loop & play if looping is enabled
            if (isLoopingRef.current) {
              const activeMarkIn = markInRef.current;
              const targetIn = activeMarkIn !== null ? activeMarkIn : 0;
              const vid = videoRef.current;
              if (vid) {
                vid.currentTime = targetIn;
                vid.play().then(() => {
                  if (startRVFCRef.current) startRVFCRef.current();
                }).catch(() => {});
              }
              if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
                syncRefPlayback(targetIn, true);
                if (refVideoRef.current && refVideoRef.current.paused) {
                  refVideoRef.current.play().catch(() => {});
                }
              }
            } else {
              handleShuttlePause();
            }
          }}
          onStalled={() => {
            // Diagnostic only: a 'stalled' event while reversing means the WebView2 media
            // pipeline is starving for data/decoder time — the SDI-ON contention signature.
            // Nothing is logged unless the opt-in debug flag is set.
            if (!DEBUG_REVERSE) return;
            const svid = videoRef.current;
            revDbg('video-stalled', {
              rev: isReversingRef.current,
              spd: shuttleSpeedRef.current,
              t: svid ? Number(svid.currentTime.toFixed(3)) : null,
              rs: svid ? svid.readyState : null,
              ns: svid ? svid.networkState : null,
              err: svid && svid.error ? svid.error.code : null,
            });
          }}
          onError={(e) => {
            const vid = e.target;
            const mediaErr = vid.error;
            const errCode = mediaErr ? mediaErr.code : -1;
            const errMsg = (mediaErr && mediaErr.message) ? mediaErr.message : '';
            const revInFlight = Boolean(isReversingRef.current || shuttleSpeedRef.current < 0);
            lastVideoErrorRef.current = {
              code: errCode,
              message: errMsg,
              at: Math.round(performance.now()),
              dir: revInFlight ? 'reverse' : 'forward',
              src: vid.currentSrc || vid.src || '',
              t: Number((vid.currentTime || 0).toFixed(3)),
              rs: vid.readyState,
              ns: vid.networkState,
              native: isNativeActiveRef.current,
              recoveries: wedgedSeekRecoveriesRef.current,
            };
            console.warn('[MainVideo] Element error', errCode, errMsg || '(no message)', 'candidate', mainCandidateIdx, activeMainCandidate?.label, videoUrl, lastVideoErrorRef.current);
            // ── Reverse-safe error handling (J + DeckLink SDI) ──
            // A backward-seek storm on the WebView2 pipeline (the engine decodes the same
            // proxy for SDI at the same time) can abort the media pipeline and fire a
            // transient element error. Swapping the candidate HERE reloads the element, and
            // that reload snaps the picture to frame 0 — i.e. exactly the clip's still
            // thumbnail — while the engine keeps reversing on the SDI monitor. So never
            // escalate mid-shuttle: release the wedge, keep the reverse clock driving the
            // element, and only advance the candidate if it is still dead once the
            // transport has settled (checked again below, 1.2s later).
            if (revInFlight || isScrubbingRef.current) {
              isSeekingInFlightRef.current = false;
              if (seekingInFlightTimeoutRef.current) {
                clearTimeout(seekingInFlightTimeoutRef.current);
                seekingInFlightTimeoutRef.current = null;
              }
              const resumeT = (typeof reversePlayheadTimeRef.current === 'number' && reversePlayheadTimeRef.current > 0)
                ? reversePlayheadTimeRef.current
                : ((typeof nativeCurrentTimeRef.current === 'number' && nativeCurrentTimeRef.current > 0) ? nativeCurrentTimeRef.current : null);
              setTimeout(() => {
                const el = videoRef.current;
                if (!el || el !== vid) return;
                if (isReversingRef.current || shuttleSpeedRef.current < 0) {
                  // Still shuttling: clear the wedge window and let the rAF reverse clock
                  // re-issue the target (it restarts a stuck decode by itself).
                  seekingSinceRef.current = 0;
                  if (typeof resumeT === 'number') {
                    try { el.currentTime = resumeT; } catch (_) {}
                  }
                  vDirtyRef.current = true;
                  revDbg('post-error-reverse-retry', { resumeT, rs: el.readyState, err: el.error ? el.error.code : null });
                  return;
                }
                const stillBroken = Boolean(el.error) || el.readyState === 0;
                if (!stillBroken) return;
                console.warn('[MainVideo] Candidate still dead after reverse shuttle — escalating');
                if (mainCandidateIdx < mainVideoCandidates.length - 1) {
                  setMainCandidateIdx(prev => prev + 1);
                } else {
                  // All candidates unusable (proxy missing/broken AND master RAW undecodable) —
                  // generate a lightweight H.264 proxy into the project proxies folder (last resort).
                  handleAutoProxyFallback();
                }
              }, 1200);
              return;
            }
            if (mainCandidateIdx < mainVideoCandidates.length - 1) {
              setMainCandidateIdx(prev => prev + 1);
            } else {
              // All candidates unusable (proxy missing/broken AND master RAW undecodable) —
              // generate a lightweight H.264 proxy into the project proxies folder (last resort).
              handleAutoProxyFallback();
            }
          }}
          style={{
            position: 'fixed',
            bottom: 0,
            right: 0,
            width: 320,
            height: 180,
            opacity: 0.01,
            pointerEvents: 'none',
            zIndex: -1000
          }}
        />
      )}

      {/* ─── Top Control Bar (Cinema Console Standard) ─── */}
      <div
        style={{
          padding: '0.45rem 1.25rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: '#0d1015',
          borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
          zIndex: 10,
          gap: '0.75rem',
          flexWrap: 'nowrap',
          boxSizing: 'border-box',
          minHeight: '44px'
        }}
      >
        {/* Left: Inspector Brand Badge / Live Feed Controls */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', minWidth: 0, flexWrap: 'nowrap' }}>
          {isLiveMode ? (
            <div style={{
              display: 'inline-flex', alignItems: 'center', gap: '6px',
              height: '26px', padding: '0 8px', borderRadius: '4px',
              background: 'rgba(239, 68, 68, 0.15)',
              border: '1px solid rgba(239, 68, 68, 0.4)',
              color: '#ef4444', fontSize: '0.7rem', fontWeight: 800, letterSpacing: '0.4px',
              boxSizing: 'border-box', flexShrink: 0
            }}>
              <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#ef4444', display: 'inline-block', boxShadow: '0 0 6px #ef4444' }}></span>
              <span>LIVE GRADE</span>
            </div>
          ) : (
            <div style={{
              display: 'inline-flex', alignItems: 'center', gap: '5px',
              height: '26px', padding: '0 8px', borderRadius: '4px',
              background: 'rgba(232, 106, 37, 0.12)',
              border: '1px solid rgba(232, 106, 37, 0.3)',
              color: '#f97316', fontSize: '0.7rem', fontWeight: 700, letterSpacing: '0.4px',
              boxSizing: 'border-box'
            }}>
              <span>🎨</span>
              <span>COLOR GRADE</span>
            </div>
          )}

          {/* Video In Source Switcher (Live Mode Only) */}
          {isLiveMode && inputDevices.length > 0 && (
            <select
              value={selectedInputDeviceId}
              onChange={e => setSelectedInputDeviceId(e.target.value)}
              style={{
                height: '24px',
                maxWidth: '170px',
                fontSize: '0.68rem',
                padding: '0 6px',
                background: '#14171d',
                color: '#cbd5e1',
                border: '1px solid rgba(255, 255, 255, 0.15)',
                borderRadius: '3px',
                outline: 'none',
                cursor: 'pointer'
              }}
              title="Select Live Video Input (Webcam / USB Capture Card / SDI In)"
            >
              {inputDevices.map(d => (
                <option key={d.deviceId || d.index} value={d.deviceId || d.index}>
                  {d.name}
                </option>
              ))}
            </select>
          )}

          {/* On-Set Slate Inputs (Live Mode Only) */}
          {isLiveMode && (
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', background: '#07090c', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(255, 255, 255, 0.08)' }}>
              <input
                type="text"
                value={slateCam}
                onChange={e => setSlateCam(e.target.value)}
                placeholder="CAM"
                style={{ width: '46px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: 'var(--accent)', fontWeight: 800, padding: '0 3px', textAlign: 'center' }}
                title="Camera Label (e.g. CAM A)"
              />
              <span style={{ fontSize: '0.62rem', color: '#64748b' }}>SC</span>
              <input
                type="text"
                value={slateScene}
                onChange={e => setSlateScene(e.target.value)}
                placeholder="1"
                style={{ width: '28px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: '#f8fafc', fontWeight: 700, padding: '0 2px', textAlign: 'center' }}
                title="Scene Number"
              />
              <span style={{ fontSize: '0.62rem', color: '#64748b' }}>SH</span>
              <input
                type="text"
                value={slateShot}
                onChange={e => setSlateShot(e.target.value)}
                placeholder="1"
                style={{ width: '28px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: '#f8fafc', fontWeight: 700, padding: '0 2px', textAlign: 'center' }}
                title="Shot Number"
              />
              <span style={{ fontSize: '0.62rem', color: '#64748b' }}>TK</span>
              <input
                type="text"
                value={slateTake}
                onChange={e => setSlateTake(e.target.value)}
                placeholder="1"
                style={{ width: '28px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: '#f8fafc', fontWeight: 700, padding: '0 2px', textAlign: 'center' }}
                title="Take Number"
              />
            </div>
          )}

          {/* 📸 Grab Look Still Action (Live Mode Only) */}
          {isLiveMode && (
            <button
              onClick={handleGrabLiveLook}
              disabled={isGrabbingStill}
              style={{
                height: '24px',
                padding: '0 8px',
                borderRadius: '4px',
                fontWeight: 800,
                fontSize: '0.68rem',
                cursor: isGrabbingStill ? 'not-allowed' : 'pointer',
                background: 'var(--accent)',
                color: '#000',
                border: 'none',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '3px',
                boxShadow: '0 0 8px rgba(232, 106, 37, 0.4)',
                flexShrink: 0
              }}
              title="Capture Live Still JPG + ASC CDL XML + Staged JSON metadata"
            >
              <span>📸</span>
              <span>{isGrabbingStill ? 'CAPTURING...' : 'GRAB LOOK STILL'}</span>
            </button>
          )}
        </div>

        {/* Center: View Switcher Tabs (Segmented Monitor Controller) */}
        <div style={{
          display: 'inline-flex',
          background: '#07090c',
          padding: '2px',
          borderRadius: '6px',
          border: '1px solid rgba(255, 255, 255, 0.1)',
          gap: '2px',
          alignItems: 'center',
          height: '28px',
          boxSizing: 'border-box'
        }}>
          {[
            { id: 'lut1', label: 'LUT 1', key: '1' },
            { id: 'log', label: 'LOG', key: '2' },
            { id: 'false_color', label: 'FALSE COLOR', key: '3' },
            { id: 'zebra', label: 'ZEBRA', key: '4' },
            { id: 'blue_only', label: 'BLUE ONLY', key: '5' },
            { id: 'mono', label: 'MONO', key: '6' }
          ].map(tab => {
            const isActive = viewMode === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => handleSwitchViewMode(tab.id)}
                style={{
                  height: '24px',
                  padding: '0 8px',
                  fontSize: '0.7rem',
                  fontWeight: isActive ? 700 : 500,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: isActive ? 'rgba(255, 255, 255, 0.12)' : 'transparent',
                  color: isActive ? '#ffffff' : '#64748b',
                  boxShadow: isActive ? '0 1px 2px rgba(0, 0, 0, 0.4)' : 'none',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '3px',
                  transition: 'all 0.12s ease',
                  boxSizing: 'border-box'
                }}
                onMouseEnter={e => { if (!isActive) e.currentTarget.style.color = '#cbd5e1'; }}
                onMouseLeave={e => { if (!isActive) e.currentTarget.style.color = '#64748b'; }}
              >
                <span>{tab.label}</span>
                <span style={{ fontSize: '0.6rem', opacity: isActive ? 0.8 : 0.4 }}>[{tab.key}]</span>
              </button>
            );
          })}
        </div>

        {/* Right: DeckLink SDI Broadcast Output, Grade Tools, Bypass & Close */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>

          {deckLinkDevices.length > 0 ? (
            <div style={{
              display: 'inline-flex',
              alignItems: 'center',
              height: '28px',
              gap: '4px',
              background: '#07090c',
              padding: '2px 4px',
              borderRadius: '6px',
              border: deckLinkActive ? '1px solid rgba(34, 197, 94, 0.4)' : '1px solid rgba(255, 255, 255, 0.08)',
              boxSizing: 'border-box'
            }}>
              <select
                value={typeof selectedDeckLinkIndex === 'number' && selectedDeckLinkIndex >= 0 ? selectedDeckLinkIndex : (deckLinkDevices[0]?.index ?? 0)}
                onChange={e => {
                  const val = parseInt(e.target.value, 10);
                  if (!isNaN(val) && val >= 0) {
                    setSelectedDeckLinkIndex(val);
                    try { localStorage.setItem('loaderflow_selected_decklink_index', String(val)); } catch (_) {}
                  }
                }}
                disabled={deckLinkActive}
                style={{
                  height: '22px',
                  minWidth: '140px',
                  fontSize: '0.68rem',
                  padding: '0 6px',
                  background: '#14171d',
                  color: '#cbd5e1',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  borderRadius: '3px',
                  cursor: deckLinkActive ? 'not-allowed' : 'pointer',
                  boxSizing: 'border-box'
                }}
                title="Select Blackmagic DeckLink SDI Port"
              >
                {deckLinkDevices.map(d => (
                  <option key={d.index} value={d.index}>
                    {d.name}
                  </option>
                ))}
              </select>

              <select
                value={selectedDeckLinkMode}
                onChange={e => setSelectedDeckLinkMode(e.target.value)}
                disabled={deckLinkActive}
                style={{
                  height: '22px',
                  minWidth: '88px',
                  fontSize: '0.68rem',
                  padding: '0 6px',
                  background: '#14171d',
                  color: '#cbd5e1',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  borderRadius: '3px',
                  cursor: deckLinkActive ? 'not-allowed' : 'pointer',
                  boxSizing: 'border-box'
                }}
                title="Select SDI Broadcast Resolution & Framerate (Auto-matches Clip FPS)"
              >
                <optgroup label="HD 1080p (Progressive)">
                  <option value="1080p2398">1080p 23.98</option>
                  <option value="1080p24">1080p 24</option>
                  <option value="1080p25">1080p 25</option>
                  <option value="1080p2997">1080p 29.97</option>
                  <option value="1080p30">1080p 30</option>
                  <option value="1080p50">1080p 50</option>
                  <option value="1080p5994">1080p 59.94</option>
                  <option value="1080p60">1080p 60</option>
                </optgroup>
                <optgroup label="HD 1080i (Interlaced)">
                  <option value="1080i50">1080i 50</option>
                  <option value="1080i5994">1080i 59.94</option>
                  <option value="1080i60">1080i 60</option>
                </optgroup>
                <optgroup label="HD 720p">
                  <option value="720p50">720p 50</option>
                  <option value="720p5994">720p 59.94</option>
                  <option value="720p60">720p 60</option>
                </optgroup>
              </select>

              {/* SDI Frame Sync Calibration Slider */}
              <div style={{
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                background: 'rgba(255, 255, 255, 0.04)',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                borderRadius: '3px',
                padding: '1px 6px',
                height: '22px',
                boxSizing: 'border-box',
                flexShrink: 0
              }} title="SDI Frame Sync Calibration (-30 to +30 frames offset to lock computer display and SDI broadcast monitor)">
                <span style={{ fontSize: '0.6rem', fontWeight: 700, color: '#64748b', flexShrink: 0 }}>SYNC</span>
                <input
                  type="range"
                  min="-30"
                  max="30"
                  step="0.5"
                  value={sdiSyncOffset}
                  onChange={(e) => {
                    const val = parseFloat(e.target.value);
                    setSdiSyncOffset(val);
                    try { localStorage.setItem('loaderflow_sdi_sync_offset', String(val)); } catch (_) {}
                    if (deckLinkActive) {
                      apiFetch('/api/decklink/update_grade', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ sync_offset_frames: val })
                      }).catch(() => {});
                    }
                  }}
                  style={{
                    width: '56px',
                    height: '4px',
                    cursor: 'pointer',
                    accentColor: '#38bdf8',
                    flexShrink: 0
                  }}
                />
                <span style={{
                  width: '40px',
                  minWidth: '40px',
                  textAlign: 'right',
                  fontWeight: 700,
                  color: '#38bdf8',
                  fontSize: '0.62rem',
                  fontVariantNumeric: 'tabular-nums',
                  fontFamily: 'monospace',
                  display: 'inline-block',
                  flexShrink: 0
                }}>
                  {sdiSyncOffset > 0 ? `+${sdiSyncOffset}` : sdiSyncOffset}f
                </span>
              </div>

              <button
                onClick={handleToggleDeckLink}
                disabled={deckLinkLoading}
                style={{
                  height: '22px',
                  padding: '0 6px',
                  fontSize: '0.68rem',
                  fontWeight: 700,
                  borderRadius: '3px',
                  border: deckLinkActive ? '1px solid #16a34a' : '1px solid rgba(255, 255, 255, 0.1)',
                  background: deckLinkActive ? 'rgba(22, 163, 74, 0.2)' : 'transparent',
                  color: deckLinkActive ? '#4ade80' : '#64748b',
                  cursor: 'pointer',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '4px',
                  transition: 'all 0.15s',
                  boxSizing: 'border-box'
                }}
                title="Toggle Live Broadcast SDI Output via Blackmagic DeckLink"
              >
                <span style={{ fontSize: '6px', color: deckLinkActive ? '#22c55e' : '#475569' }}>●</span>
                <span>{deckLinkActive ? 'SDI LIVE' : 'SDI'}</span>
              </button>
            </div>
          ) : (
            <div
              onClick={probeDeckLink}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                height: '28px',
                gap: '4px',
                background: '#07090c',
                padding: '0 8px',
                borderRadius: '6px',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                cursor: 'pointer',
                fontSize: '0.68rem',
                color: '#64748b',
                transition: 'all 0.15s',
                boxSizing: 'border-box'
              }}
              title="Running in GPU WebGL Mode • Click to scan for connected Blackmagic DeckLink cards"
            >
              <span style={{ fontSize: '6px', color: '#38bdf8' }}>●</span>
              <span>GPU MODE (NO SDI ↻)</span>
            </div>
          )}

          {/* Grade Clipboard (Copy / Paste / Batch) */}
          <div style={{
            display: 'inline-flex',
            alignItems: 'center',
            height: '28px',
            gap: '2px',
            background: '#07090c',
            padding: '2px',
            borderRadius: '6px',
            border: '1px solid rgba(255, 255, 255, 0.08)',
            boxSizing: 'border-box'
          }}>
            <button
              onClick={handleCopyGrade}
              style={{
                height: '24px',
                padding: '0 7px',
                fontSize: '0.68rem',
                fontWeight: 600,
                borderRadius: '4px',
                border: 'none',
                background: 'transparent',
                color: '#94a3b8',
                cursor: 'pointer',
                transition: 'all 0.12s',
                display: 'inline-flex', alignItems: 'center', gap: '3px',
                boxSizing: 'border-box'
              }}
              onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; }}
              onMouseLeave={e => { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; }}
              title="Copy Grade (ASC CDL & 3D LUT) to Clipboard [⌘C / Ctrl+C]"
            >
              <span>📋</span> Copy
            </button>
            <button
              onClick={handlePasteGrade}
              style={{
                height: '24px',
                padding: '0 7px',
                fontSize: '0.68rem',
                fontWeight: 600,
                borderRadius: '4px',
                border: 'none',
                background: 'transparent',
                color: '#94a3b8',
                cursor: 'pointer',
                transition: 'all 0.12s',
                display: 'inline-flex', alignItems: 'center', gap: '3px',
                boxSizing: 'border-box'
              }}
              onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; }}
              onMouseLeave={e => { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; }}
              title="Paste Grade from Clipboard [⌘V / Ctrl+V]"
            >
              <span>📥</span> Paste
            </button>
            {!isLiveMode && clip.scene && (
              <button
                onClick={() => handleBatchApply('scene')}
                disabled={batchApplying !== null}
                style={{
                  height: '24px',
                  padding: '0 8px',
                  fontSize: '0.68rem',
                  fontWeight: 600,
                  borderRadius: '4px',
                  border: batchApplying === 'scene' ? '1px solid #6366f1' : '1px solid rgba(255, 255, 255, 0.12)',
                  background: batchApplying === 'scene' ? 'rgba(99, 102, 241, 0.25)' : 'rgba(255, 255, 255, 0.04)',
                  color: batchApplying === 'scene' ? '#818cf8' : '#cbd5e1',
                  cursor: batchApplying !== null ? 'wait' : 'pointer',
                  transition: 'all 0.15s',
                  display: 'inline-flex', alignItems: 'center', gap: '3px',
                  boxSizing: 'border-box'
                }}
                onMouseEnter={e => {
                  if (batchApplying !== 'scene') {
                    e.currentTarget.style.background = 'rgba(255, 255, 255, 0.08)';
                    e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.25)';
                    e.currentTarget.style.color = '#fff';
                  }
                }}
                onMouseLeave={e => {
                  if (batchApplying !== 'scene') {
                    e.currentTarget.style.background = 'rgba(255, 255, 255, 0.04)';
                    e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.12)';
                    e.currentTarget.style.color = '#cbd5e1';
                  }
                }}
                title={`Apply current Look to all clips in Scene ${clip.scene}`}
              >
                {batchApplying === 'scene' ? '⏳' : null} Scene {clip.scene}
              </button>
            )}
            {!isLiveMode && clip.card && (
              <button
                onClick={() => handleBatchApply('card')}
                disabled={batchApplying !== null}
                style={{
                  height: '24px',
                  padding: '0 8px',
                  fontSize: '0.68rem',
                  fontWeight: 600,
                  borderRadius: '4px',
                  border: batchApplying === 'card' ? '1px solid #6366f1' : '1px solid rgba(255, 255, 255, 0.12)',
                  background: batchApplying === 'card' ? 'rgba(99, 102, 241, 0.25)' : 'rgba(255, 255, 255, 0.04)',
                  color: batchApplying === 'card' ? '#818cf8' : '#cbd5e1',
                  cursor: batchApplying !== null ? 'wait' : 'pointer',
                  transition: 'all 0.15s',
                  display: 'inline-flex', alignItems: 'center', gap: '3px',
                  boxSizing: 'border-box'
                }}
                onMouseEnter={e => {
                  if (batchApplying !== 'card') {
                    e.currentTarget.style.background = 'rgba(255, 255, 255, 0.08)';
                    e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.25)';
                    e.currentTarget.style.color = '#fff';
                  }
                }}
                onMouseLeave={e => {
                  if (batchApplying !== 'card') {
                    e.currentTarget.style.background = 'rgba(255, 255, 255, 0.04)';
                    e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.12)';
                    e.currentTarget.style.color = '#cbd5e1';
                  }
                }}
                title={`Apply current Look to all clips in Card ${clip.card}`}
              >
                {batchApplying === 'card' ? '⏳' : null} Card {clip.card}
              </button>
            )}
          </div>

          {/* Split Screen / Color Match Button */}
          <button
            onClick={() => setSplitScreenMode(prev => !prev)}
            style={{
              height: '28px',
              padding: '0 8px',
              fontSize: '0.7rem',
              fontWeight: 600,
              borderRadius: '6px',
              border: splitScreenMode ? '1px solid rgba(255, 255, 255, 0.3)' : '1px solid rgba(255, 255, 255, 0.1)',
              background: splitScreenMode ? 'rgba(255, 255, 255, 0.12)' : 'transparent',
              color: splitScreenMode ? '#ffffff' : '#94a3b8',
              cursor: 'pointer',
              transition: 'all 0.12s',
              display: 'inline-flex', alignItems: 'center', gap: '4px',
              boxSizing: 'border-box'
            }}
            onMouseEnter={e => { if (!splitScreenMode) { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; } }}
            onMouseLeave={e => { if (!splitScreenMode) { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; } }}
            title="Toggle Multi-Cam Split Screen Inspector [M]"
          >
            <span>🔀</span> {splitScreenMode ? 'EXIT SPLIT' : 'SPLIT [M]'}
          </button>

          {splitScreenMode && refClip && (
            <button
              onClick={handleMatchShot}
              disabled={matchLoading}
              style={{
                height: '28px',
                padding: '0 8px',
                fontSize: '0.7rem',
                fontWeight: 600,
                borderRadius: '6px',
                border: '1px solid rgba(245, 158, 11, 0.3)',
                background: matchLoading ? 'rgba(245,158,11,0.05)' : 'rgba(245,158,11,0.12)',
                color: matchLoading ? '#78350f' : '#fbbf24',
                cursor: matchLoading ? 'not-allowed' : 'pointer',
                transition: 'all 0.12s',
                display: 'inline-flex', alignItems: 'center', gap: '4px',
                boxSizing: 'border-box'
              }}
              title="Auto Color Match: Match current clip to reference clip [X]"
            >
              <span>🎯</span> {matchLoading ? 'Matching...' : 'MATCH [X]'}
            </button>
          )}

          <button
            onClick={() => setBypass(prev => !prev)}
            style={{
              height: '28px',
              padding: '0 8px',
              fontSize: '0.7rem',
              fontWeight: 600,
              borderRadius: '6px',
              border: bypass ? '1px solid #d97706' : '1px solid rgba(255, 255, 255, 0.1)',
              background: bypass ? 'rgba(217, 119, 6, 0.15)' : 'transparent',
              color: bypass ? '#fbbf24' : '#94a3b8',
              cursor: 'pointer',
              display: 'inline-flex', alignItems: 'center', gap: '4px',
              transition: 'all 0.12s',
              boxSizing: 'border-box'
            }}
            onMouseEnter={e => { if (!bypass) { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; } }}
            onMouseLeave={e => { if (!bypass) { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; } }}
            title="Toggle Bypass Grading [B]"
          >
            <span>{bypass ? '👁️' : '🚫'}</span> {bypass ? 'BYPASSED' : 'BYPASS [B]'}
          </button>

          <button
            onClick={handleClose}
            style={{
              height: '28px',
              padding: '0 10px',
              fontSize: '0.75rem',
              fontWeight: 600,
              borderRadius: '6px',
              border: '1px solid rgba(239, 68, 68, 0.3)',
              background: 'rgba(239, 68, 68, 0.08)',
              color: '#f87171',
              cursor: 'pointer',
              display: 'inline-flex', alignItems: 'center', gap: '4px',
              transition: 'all 0.15s',
              boxSizing: 'border-box'
            }}
            onMouseEnter={e => { e.currentTarget.style.background = '#dc2626'; e.currentTarget.style.color = '#fff'; e.currentTarget.style.borderColor = '#dc2626'; }}
            onMouseLeave={e => { e.currentTarget.style.background = 'rgba(239, 68, 68, 0.08)'; e.currentTarget.style.color = '#f87171'; e.currentTarget.style.borderColor = 'rgba(239, 68, 68, 0.3)'; }}
            title="Close Live Grade [ESC]"
          >
            <span>✕</span> Close
          </button>
        </div>
      </div>

      {/* ─── Main Content Split (Full Height) ─── */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden', minHeight: 0, background: '#000000' }}>

        {/* ─── Left Canvas Area (~64% Width) ─── */}
        <div style={{
          flex: '1 1 64%',
          display: 'flex',
          flexDirection: 'column',
          background: '#000000',
          borderRight: '1px solid var(--border-color)',
          overflow: 'hidden',
          position: 'relative'
        }}>
          {/* Main Viewport Row (Holds Primary Viewport and Split Reference Panel) */}
          <div
            style={{
              flex: 1,
              display: 'flex',
              flexDirection: 'row',
              alignItems: 'stretch',
              justifyContent: 'flex-start',
              padding: 0,
              overflow: 'hidden',
              position: 'relative',
              background: '#000000'
            }}
          >
            {/* Primary Viewport (WebGL Canvas or Native Metal Layer) */}
            <div
              ref={viewportContainerRef}
              style={{
                width: splitScreenMode ? '50%' : '100%',
                height: '100%',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                padding: 0,
                overflow: 'hidden',
                position: 'relative',
                background: '#000000',
                flexShrink: 0
              }}
            >
              <canvas
                ref={canvasRef}
                width={1920}
                height={1080}
                style={{
                  width: '100%',
                  height: '100%',
                  maxWidth: '100%',
                  maxHeight: '100%',
                  objectFit: 'contain',
                  display: 'block',
                  background: '#000000',
                  boxShadow: 'none',
                  borderRadius: 0,
                  willChange: 'transform',
                  transform: 'translateZ(0)'
                }}
              />

              {/* In-Canvas HUD Badge */}
              <div style={{
                position: 'absolute',
                top: '1.25rem',
                left: '1.25rem',
                background: 'rgba(18, 21, 27, 0.85)',
                border: '1px solid rgba(255,255,255,0.1)',
                backdropFilter: 'blur(8px)',
                borderRadius: '6px',
                padding: '6px 12px',
                fontSize: '0.75rem',
                color: '#cbd5e1',
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                boxShadow: '0 4px 16px rgba(0,0,0,0.6)'
              }}>
                <span style={{
                  fontWeight: 700,
                  color: viewMode === 'false_color' ? '#fbbf24' :
                         viewMode === 'zebra' ? '#f472b6' :
                         viewMode === 'blue_only' ? '#60a5fa' :
                         viewMode === 'mono' ? '#e2e8f0' : '#38bdf8'
                }}>
                  {viewMode === 'lut1' ? `🎬 Production Look (${customLutEnabled ? customLutName : 'LUT 1'} + Live Grade)` :
                   viewMode === 'log' ? '📷 Camera Log RAW Frame' :
                   viewMode === 'false_color' ? '⚡ 15-Zone Stop False Color (Live EV)' :
                   viewMode === 'zebra' ? `🦓 Zebra Stripes (${zebraMode === 'highlights' ? '≥ 95% Highlights' : zebraMode === 'skin' ? '68-76% Skin Tone' : '38-44% 18% Gray'})` :
                   viewMode === 'blue_only' ? '💙 Blue Only Broadcast Chroma Mode' :
                   '⬛ Monochrome / Grayscale Luma Value Mode'}
                </span>
                {bypass && (
                  <span style={{ color: '#f59e0b', fontWeight: 800, fontSize: '0.7rem', background: 'rgba(245, 158, 11, 0.2)', padding: '1px 6px', borderRadius: '3px' }}>
                    BYPASSED
                  </span>
                )}
              </div>

              {/* Bottom-Left: Video Canvas Metadata Info HUD */}
              <div style={{
                position: 'absolute',
                bottom: '1.25rem',
                left: '1.25rem',
                background: 'rgba(18, 21, 27, 0.85)',
                border: '1px solid rgba(255,255,255,0.1)',
                backdropFilter: 'blur(8px)',
                borderRadius: '6px',
                padding: '6px 12px',
                fontSize: '0.75rem',
                color: '#cbd5e1',
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                boxShadow: '0 4px 16px rgba(0,0,0,0.6)',
                zIndex: 10,
                maxWidth: '65%'
              }}>
                {isLiveMode ? (
                  <>
                    <span style={{ fontWeight: 800, color: 'var(--accent)' }}>🔴 LIVE CAMERA FEED</span>
                    <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                    <span style={{ color: '#38bdf8', fontWeight: 700, fontSize: '0.72rem' }}>{slateCam}</span>
                    <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                    <span style={{ color: '#e2e8f0', fontWeight: 600, fontSize: '0.72rem' }}>SC {slateScene} / SH {slateShot} / TK {slateTake}</span>
                    <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                    <span style={{ color: '#4ade80', fontSize: '0.7rem', fontWeight: 700 }}>HARDWARE STREAM</span>
                  </>
                ) : (
                  <>
                    <span style={{ fontWeight: 700, color: '#f8fafc', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={clip?.name || ''}>
                      {clip?.name || ''}
                    </span>
                    {clip?.card && (
                      <>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#38bdf8', fontWeight: 700, fontSize: '0.72rem', whiteSpace: 'nowrap' }}>
                          {clip.card}
                        </span>
                      </>
                    )}
                    {clip?.scene && (
                      <>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#e2e8f0', fontWeight: 600, fontSize: '0.72rem', whiteSpace: 'nowrap' }}>
                          SC {clip.scene}{clip?.take ? ` / TK ${clip.take}` : ''}
                        </span>
                      </>
                    )}
                    {clip?.resolution && (
                      <>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#94a3b8', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>
                          {clip.resolution}
                        </span>
                      </>
                    )}
                    {clip?.camera_model && (
                      <>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#94a3b8', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>
                          {clip.camera_model}
                        </span>
                      </>
                    )}
                  </>
                )}
              </div>

              {/* Bottom-Right: Video Canvas FPS Indicator (non-overlapping) */}
              <div style={{
                position: 'absolute',
                bottom: '1.25rem',
                right: '1.25rem',
                background: 'rgba(18, 21, 27, 0.85)',
                border: '1px solid rgba(255,255,255,0.1)',
                backdropFilter: 'blur(8px)',
                borderRadius: '6px',
                padding: '6px 12px',
                fontSize: '0.75rem',
                fontWeight: 800,
                color: isPlaying ? '#4ade80' : '#cbd5e1',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                boxShadow: '0 4px 16px rgba(0,0,0,0.6)',
                zIndex: 10
              }}>
                <span style={{
                  display: 'inline-block',
                  width: '7px',
                  height: '7px',
                  borderRadius: '50%',
                  background: isPlaying ? '#22c55e' : '#64748b',
                  boxShadow: isPlaying ? '0 0 8px #22c55e' : 'none'
                }} />
                <span>{displayFps.toUpperCase()}</span>
                {isPlaying && (
                  <span style={{ fontSize: '0.65rem', background: 'rgba(34, 197, 94, 0.2)', color: '#4ade80', padding: '1px 5px', borderRadius: '3px', fontWeight: 900 }}>
                    LIVE
                  </span>
                )}
              </div>

              {/* Transcode Progress HUD Overlay (Studio Edition) */}
              {transcodingProxy && (
                <div style={{
                  position: 'absolute',
                  inset: 0,
                  background: 'rgba(4, 5, 7, 0.78)',
                  backdropFilter: 'blur(8px)',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  zIndex: 50,
                  gap: '16px'
                }}>
                  <div style={{
                    background: 'rgba(18, 21, 27, 0.95)',
                    border: '1px solid rgba(56, 189, 248, 0.4)',
                    boxShadow: '0 0 32px rgba(56, 189, 248, 0.25), 0 20px 40px rgba(0,0,0,0.8)',
                    borderRadius: '12px',
                    padding: '24px 32px',
                    width: '420px',
                    maxWidth: '90%',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: '12px'
                  }}>
                    <div style={{
                      width: '40px',
                      height: '40px',
                      borderRadius: '50%',
                      border: '3px solid rgba(56, 189, 248, 0.2)',
                      borderTopColor: '#38bdf8',
                      animation: 'spin 0.8s linear infinite'
                    }} />

                    <div style={{ fontSize: '0.9rem', fontWeight: 800, color: '#f8fafc', letterSpacing: '0.05em', textTransform: 'uppercase' }}>
                      GENERATING PREVIEW PROXY
                    </div>

                    <div style={{ fontSize: '0.75rem', color: '#94a3b8', textAlign: 'center', minHeight: '18px' }}>
                      {transcodeProgress.desc || 'Decoding RAW frames to Apple ProRes...'}
                    </div>

                    <div style={{
                      width: '100%',
                      height: '8px',
                      background: '#12151b',
                      borderRadius: '4px',
                      overflow: 'hidden',
                      border: '1px solid #334155',
                      marginTop: '4px'
                    }}>
                      <div style={{
                        width: `${transcodeProgress.pct}%`,
                        height: '100%',
                        background: 'linear-gradient(90deg, #38bdf8, #3b82f6)',
                        boxShadow: '0 0 12px rgba(56, 189, 248, 0.6)',
                        transition: 'width 0.3s ease'
                      }} />
                    </div>

                    <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', fontSize: '0.72rem', color: '#64748b' }}>
                      <span>1080p ProRes Proxy</span>
                      <strong style={{ color: '#38bdf8', fontFamily: 'monospace' }}>{transcodeProgress.pct}%</strong>
                    </div>
                  </div>
                </div>
              )}

              {/* In-Canvas Zebra Mode Switcher when Zebra is active */}
              {viewMode === 'zebra' && (
                <div style={{
                  position: 'absolute',
                  top: '1.25rem',
                  right: '1.25rem',
                  background: 'rgba(18, 21, 27, 0.9)',
                  border: '1px solid rgba(236, 72, 153, 0.4)',
                  backdropFilter: 'blur(8px)',
                  borderRadius: '6px',
                  padding: '4px',
                  display: 'flex',
                  gap: '4px',
                  boxShadow: '0 4px 16px rgba(0,0,0,0.6)'
                }}>
                  {[
                    { id: 'highlights', label: '≥95% Clipping' },
                    { id: 'skin',       label: '70% Skin Tone' },
                    { id: 'gray',       label: '40% Gray Card' },
                  ].map(z => (
                    <button
                      key={z.id}
                      onClick={() => setZebraMode(z.id)}
                      style={{
                        padding: '3px 8px',
                        fontSize: '0.7rem',
                        fontWeight: 700,
                        borderRadius: '4px',
                        border: 'none',
                        cursor: 'pointer',
                        background: zebraMode === z.id ? '#ec4899' : 'transparent',
                        color: zebraMode === z.id ? '#fff' : '#94a3b8'
                      }}
                    >
                      {z.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* ─── Split-Screen Reference Panel (Dual Video WebGL + Session Looks) ─── */}
            {splitScreenMode && (
              <div style={{
                width: '50%',
                height: '100%',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                borderLeft: '1px solid rgba(255, 255, 255, 0.15)',
                background: '#06080c',
                position: 'relative',
                flexShrink: 0
              }}>
                {/* Reference HTML5 Video element for WebGL Realtime Texture Pipeline (Full size in layout for AVPlayerLayer GPU frame decode) */}
                <video
                  key={refVideoUrl || 'ref-video-empty'}
                  ref={(el) => {
                    refVideoRef.current = el;
                    if (el) {
                      el.muted = true;
                      el.volume = 0;
                      el.playsInline = true;
                      el.loop = true;
                    }
                  }}
                  src={refVideoUrl || undefined}
                  crossOrigin="anonymous"
                  playsInline
                  muted
                  loop
                  preload="auto"
                  style={{
                    position: 'absolute',
                    top: 0,
                    left: 0,
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    pointerEvents: 'none',
                    zIndex: 0,
                    opacity: 0.01
                  }}
                  onLoadedData={() => {
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onCanPlay={() => {
                    isRefSeekingRef.current = false;
                    if (pendingRefSeekTargetRef.current !== null) {
                      const nextTarget = pendingRefSeekTargetRef.current;
                      pendingRefSeekTargetRef.current = null;
                      try {
                        if (refVideoRef.current) refVideoRef.current.currentTime = nextTarget;
                      } catch (_) {}
                    }
                    if (isRefPlayingRef.current && refVideoRef.current && refVideoRef.current.paused) {
                      refVideoRef.current.play().catch(() => {});
                    }
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onLoadedMetadata={(e) => {
                    const dur = e.target.duration;
                    if (dur && isFinite(dur) && dur > 0) {
                      setRefDuration(dur);
                      refDurationRef.current = dur;
                    }
                    isRefSeekingRef.current = false;
                    const targetTime = (pendingRefSeekTargetRef.current !== null)
                      ? pendingRefSeekTargetRef.current
                      : 0;
                    pendingRefSeekTargetRef.current = null;
                    try { e.target.currentTime = targetTime; } catch (_) {}
                    updateRefProgressBar(targetTime);
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onSeeked={() => {
                    isRefSeekingRef.current = false;
                    if (pendingRefSeekTargetRef.current !== null) {
                      const nextTarget = pendingRefSeekTargetRef.current;
                      pendingRefSeekTargetRef.current = null;
                      isRefSeekingRef.current = true;
                      try {
                        if (refVideoRef.current) refVideoRef.current.currentTime = nextTarget;
                      } catch (_) {
                        isRefSeekingRef.current = false;
                      }
                    }
                    if (isRefPlayingRef.current && refVideoRef.current && refVideoRef.current.paused) {
                      refVideoRef.current.play().catch(() => {});
                    }
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onError={(e) => {
                    isRefSeekingRef.current = false;
                    pendingRefSeekTargetRef.current = null;
                    console.warn('[RefVideo] Error loading reference video candidate', refCandidateIdx, ':', e.target.error, refVideoUrl);
                    if (refCandidateIdx < refVideoCandidates.length - 1) {
                      console.log('[RefVideo] Falling back to candidate', refCandidateIdx + 1, refVideoCandidates[refCandidateIdx + 1]?.label);
                      setRefCandidateIdx(prev => prev + 1);
                    }
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onEnded={() => {
                    if (refVideoRef.current) {
                      refVideoRef.current.currentTime = 0;
                      if (isRefPlayingRef.current) {
                        refVideoRef.current.play().catch(() => {});
                      } else {
                        setIsRefPlaying(false);
                        isRefPlayingRef.current = false;
                      }
                      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                    }
                  }}
                />

                {/* WebGL Canvas for Reference Clip with applied Session Look & 3D LUT */}
                <canvas
                  ref={refCanvasRef}
                  width={1920}
                  height={1080}
                  style={{
                    position: 'relative',
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    display: refClip ? 'block' : 'none',
                    background: 'transparent',
                    zIndex: 1
                  }}
                />

                {/* Notice when selected reference clip has neither playable video nor still thumbnail */}
                {refClip && !refHasVideo && !refStillUrl && (
                  <div style={{
                    position: 'absolute',
                    top: '50%',
                    left: '50%',
                    transform: 'translate(-50%, -50%)',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: '10px',
                    color: '#94a3b8',
                    background: 'rgba(15, 18, 23, 0.92)',
                    padding: '18px 24px',
                    borderRadius: '8px',
                    border: '1px solid rgba(255, 255, 255, 0.15)',
                    textAlign: 'center',
                    zIndex: 5,
                    backdropFilter: 'blur(8px)'
                  }}>
                    <span style={{ fontSize: '1.8rem' }}>⚠️</span>
                    <div style={{ fontWeight: 600, color: '#e2e8f0', fontSize: '0.85rem' }}>No Proxy or Still Available</div>
                    <div style={{ fontSize: '0.72rem', color: '#94a3b8', maxWidth: '240px', lineHeight: 1.4 }}>
                      This reference clip does not have an ingested proxy or still frame.
                    </div>
                  </div>
                )}

                {/* Placeholder when no reference clip is selected */}
                {!refClip && (
                  <div style={{
                    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '10px',
                    color: '#64748b', fontSize: '0.85rem', textAlign: 'center', padding: '2rem'
                  }}>
                    <span style={{ fontSize: '2rem', opacity: 0.7 }}>🔀</span>
                    <div style={{ fontWeight: 600, color: '#e2e8f0', fontSize: '0.9rem' }}>Select a Reference Clip</div>
                    <div style={{ fontSize: '0.75rem', color: '#94a3b8' }}>Compare grades side-by-side with synchronized playback</div>
                  </div>
                )}

                {/* Top Header Badge Overlay */}
                <div style={{
                  position: 'absolute',
                  top: '12px',
                  left: '12px',
                  right: '12px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  pointerEvents: 'none',
                  zIndex: 10
                }}>
                  <div style={{
                    background: 'rgba(15, 18, 23, 0.85)',
                    border: '1px solid rgba(255, 255, 255, 0.12)',
                    borderRadius: '5px',
                    padding: '3px 8px',
                    fontSize: '0.68rem',
                    fontWeight: 700,
                    color: '#e2e8f0',
                    letterSpacing: '0.5px',
                    backdropFilter: 'blur(6px)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px'
                  }}>
                    <span>REFERENCE ▶</span>
                    {refClip && (
                      <span style={{ color: '#94a3b8', fontWeight: 500 }}>
                        {refClip.name}
                      </span>
                    )}
                  </div>

                  {refClip && (
                    <div style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '6px'
                    }}>
                      {/* Look indicator badge */}
                      <div style={{
                        background: 'rgba(15, 18, 23, 0.85)',
                        border: '1px solid rgba(255, 255, 255, 0.12)',
                        borderRadius: '5px',
                        padding: '3px 8px',
                        fontSize: '0.65rem',
                        fontWeight: 600,
                        color: refSessionLook?.isGraded ? '#34d399' : '#94a3b8',
                        backdropFilter: 'blur(6px)',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '4px'
                      }}>
                        <span>{refSessionLook?.isGraded ? '🎨' : '⚪'}</span>
                        <span>
                          {refSessionLook?.isGraded
                            ? (refHasCustomLut ? 'Session Look (CDL + LUT)' : 'Session Look (CDL)')
                            : 'Rec.709 Baseline'}
                        </span>
                      </div>

                      {/* Media type badge */}
                      <div style={{
                        background: 'rgba(15, 18, 23, 0.85)',
                        border: '1px solid rgba(255, 255, 255, 0.12)',
                        borderRadius: '5px',
                        padding: '3px 8px',
                        fontSize: '0.65rem',
                        fontWeight: 600,
                        color: '#cbd5e1',
                        backdropFilter: 'blur(6px)'
                      }}>
                        {refHasVideo ? '🎞️ PROXY' : '📷 STILL'}
                      </div>
                    </div>
                  )}
                </div>

                {/* Bottom Reference Controls & Sync Toolbar Overlay */}
                <div style={{
                  position: 'absolute',
                  bottom: '10px',
                  left: '8px',
                  right: '8px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px',
                  zIndex: 10
                }}>
                  {/* Sync Transport, Scrubber & Slip Bar (Only when reference has video) */}
                  {refClip && refHasVideo && (
                    <div style={{
                      background: 'rgba(15, 18, 23, 0.94)',
                      border: '1px solid rgba(255, 255, 255, 0.14)',
                      backdropFilter: 'blur(10px)',
                      borderRadius: '6px',
                      padding: '6px 8px 5px 8px',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '5px',
                      boxShadow: '0 4px 16px rgba(0, 0, 0, 0.5)'
                    }}>
                      {/* Row 1: Dedicated Full-Duration Timeline Scrubber Track for Reference Clip */}
                      <div style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '6px',
                        width: '100%',
                        position: 'relative',
                        userSelect: 'none'
                      }}>
                        {/* Track Label Badge */}
                        <div style={{
                          fontSize: '0.62rem',
                          fontWeight: 700,
                          fontFamily: 'monospace',
                          color: isRefSyncLocked ? '#34d399' : '#fbbf24',
                          background: isRefSyncLocked ? 'rgba(52, 211, 153, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                          padding: '1px 5px',
                          borderRadius: '3px',
                          border: isRefSyncLocked ? '1px solid rgba(52, 211, 153, 0.3)' : '1px solid rgba(245, 158, 11, 0.3)',
                          flexShrink: 0
                        }}>
                          {isRefSyncLocked ? (isRefPlaying ? 'REF DUAL PLAY' : 'REF SYNC') : 'REF PARKED'}
                        </div>

                        {/* Interactive Scrubber Track Bar */}
                        <div
                          style={{
                            position: 'relative',
                            flex: 1,
                            height: '18px',
                            display: 'flex',
                            alignItems: 'center',
                            cursor: 'pointer'
                          }}
                        >
                          {/* Track Background Groove */}
                          <div style={{
                            position: 'absolute',
                            left: 0,
                            right: 0,
                            height: '5px',
                            background: 'rgba(255, 255, 255, 0.12)',
                            borderRadius: '3px',
                            overflow: 'hidden'
                          }}>
                            {/* Progress Fill Bar */}
                            <div
                              ref={refProgressBarFillRef}
                              style={{
                                width: `${(effectiveRefDuration > 0) ? Math.min(100, Math.max(0, (refCurrentTime / effectiveRefDuration) * 100)) : 0}%`,
                                height: '100%',
                                background: 'linear-gradient(90deg, #0284c7, #38bdf8)',
                                borderRadius: '3px',
                                transition: 'none'
                              }}
                            />
                          </div>

                          {/* Playhead Thumb Indicator */}
                          <div
                            ref={refPlayheadThumbRef}
                            style={{
                              position: 'absolute',
                              left: `${(effectiveRefDuration > 0) ? Math.min(100, Math.max(0, (refCurrentTime / effectiveRefDuration) * 100)) : 0}%`,
                              top: '50%',
                              transform: 'translate(-50%, -50%)',
                              width: '11px',
                              height: '11px',
                              borderRadius: '50%',
                              background: '#ffffff',
                              border: '2px solid #38bdf8',
                              boxShadow: '0 0 5px rgba(0,0,0,0.6)',
                              pointerEvents: 'none',
                              zIndex: 2
                            }}
                          />

                          {/* Invisible Drag / Hit Surface */}
                          <div
                            ref={refScrubTrackRef}
                            onPointerDown={handleRefScrubPointerDown}
                            title="Drag or click to scrub Reference Clip freely"
                            style={{
                              position: 'absolute',
                              left: 0,
                              right: 0,
                              top: 0,
                              bottom: 0,
                              zIndex: 5,
                              cursor: 'pointer',
                              touchAction: 'none'
                            }}
                          />
                        </div>
                      </div>

                      {/* Row 2: Controls, Steppers & Timecode Readout */}
                      <div style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '6px'
                      }}>
                        {/* Left Side: Dual Play Lock, Play/Pause, Loop & Frame Steppers */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                          {/* Sync Lock: Dual Play vs Parked */}
                          <button
                            type="button"
                            onClick={() => {
                              setIsRefSyncLocked(prev => {
                                const next = !prev;
                                isRefSyncLockedRef.current = next;
                                if (!next && refVideoRef.current) {
                                  refVideoRef.current.pause();
                                  setIsRefPlaying(false);
                                  isRefPlayingRef.current = false;
                                } else if (next && isPlayingRef.current) {
                                  const mainTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
                                  syncRefPlayback(mainTime, false);
                                }
                                return next;
                              });
                            }}
                            title={isRefSyncLocked
                              ? "Dual Play Active: Reference plays in sync with Main timeline. Click to PARK on current frame."
                              : "Parked: Reference clip is held frozen on this frame. Click to enable Dual Play."}
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '3px',
                              padding: '2px 7px',
                              borderRadius: '4px',
                              border: isRefSyncLocked ? '1px solid #10b981' : '1px solid #f59e0b',
                              background: isRefSyncLocked ? 'rgba(16, 185, 129, 0.2)' : 'rgba(245, 158, 11, 0.2)',
                              color: isRefSyncLocked ? '#34d399' : '#fbbf24',
                              fontSize: '0.64rem',
                              fontWeight: 700,
                              cursor: 'pointer',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            <span>{isRefSyncLocked ? '▶️ DUAL PLAY' : '⏸️ PARKED'}</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => {
                              if (refVideoRef.current) {
                                if (isRefPlaying) {
                                  refVideoRef.current.pause();
                                  setIsRefPlaying(false);
                                  isRefPlayingRef.current = false;
                                } else {
                                  refVideoRef.current.play().then(() => {
                                    setIsRefPlaying(true);
                                    isRefPlayingRef.current = true;
                                  }).catch(() => {});
                                }
                              }
                            }}
                            title="Play / Pause Reference Video (Shift+Space)"
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '4px',
                              padding: '2px 7px',
                              borderRadius: '4px',
                              border: isRefPlaying ? '1px solid #38bdf8' : '1px solid #334155',
                              background: isRefPlaying ? '#0284c7' : '#181d26',
                              color: '#ffffff',
                              fontSize: '0.64rem',
                              fontWeight: 700,
                              cursor: 'pointer',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            <span>{isRefPlaying ? '⏸' : '▶'}</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => {
                              setIsRefLooping(prev => {
                                const next = !prev;
                                if (refVideoRef.current) refVideoRef.current.loop = next;
                                return next;
                              });
                            }}
                            title="Toggle Reference Auto-Loop"
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '3px',
                              padding: '2px 6px',
                              borderRadius: '3px',
                              border: isRefLooping ? '1px solid rgba(52, 211, 153, 0.4)' : '1px solid rgba(255, 255, 255, 0.15)',
                              background: isRefLooping ? 'rgba(52, 211, 153, 0.15)' : 'rgba(255, 255, 255, 0.06)',
                              color: isRefLooping ? '#34d399' : '#94a3b8',
                              fontSize: '0.64rem',
                              fontWeight: 700,
                              cursor: 'pointer',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            <span>🔁 LOOP</span>
                          </button>

                          {/* Reset Slip Offset (if reference has slipped) */}
                          {refTimeOffset !== 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                refTimeOffsetRef.current = 0;
                                setRefTimeOffset(0);
                                const mainTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
                                syncRefPlayback(mainTime, true);
                              }}
                              title={`Reference timeline slipped by ${refTimeOffset > 0 ? `+${refTimeOffset.toFixed(2)}` : refTimeOffset.toFixed(2)}s. Click to re-sync 1:1 with Main.`}
                              style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: '2px',
                                padding: '2px 5px',
                                borderRadius: '3px',
                                border: '1px solid rgba(168, 85, 247, 0.4)',
                                background: 'rgba(168, 85, 247, 0.15)',
                                color: '#c084fc',
                                fontSize: '0.62rem',
                                fontWeight: 700,
                                cursor: 'pointer'
                              }}
                            >
                              <span>⟲ 0s</span>
                            </button>
                          )}

                          {/* Slip Steppers */}
                          <div style={{ display: 'flex', alignItems: 'center', gap: '2px' }}>
                            {[-5, -1, 1, 5].map((delta) => (
                              <button
                                key={delta}
                                type="button"
                                onClick={() => stepRefFrame(delta)}
                                title={`Slip Reference ${delta > 0 ? `+${delta}` : delta} frame${Math.abs(delta) > 1 ? 's' : ''}`}
                                style={{
                                  background: 'transparent',
                                  border: '1px solid rgba(255, 255, 255, 0.08)',
                                  borderRadius: '3px',
                                  color: '#94a3b8',
                                  padding: '2px 5px',
                                  fontSize: '0.64rem',
                                  cursor: 'pointer',
                                  fontFamily: 'monospace'
                                }}
                                onMouseEnter={e => { e.currentTarget.style.color = '#fff'; e.currentTarget.style.background = 'rgba(255,255,255,0.08)'; }}
                                onMouseLeave={e => { e.currentTarget.style.color = '#94a3b8'; e.currentTarget.style.background = 'transparent'; }}
                              >
                                {delta > 0 ? `+${delta}f` : `${delta}f`}
                              </button>
                            ))}
                          </div>
                        </div>

                        {/* Right Side: Fallback Notice, Timecode / Duration Readout */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.67rem', fontFamily: 'monospace' }}>
                          {refVideoFallbackNotice && (
                            <div
                              title={refVideoFallbackNotice}
                              style={{
                                fontSize: '0.58rem',
                                color: '#38bdf8',
                                background: 'rgba(56, 189, 248, 0.12)',
                                border: '1px solid rgba(56, 189, 248, 0.3)',
                                borderRadius: '3px',
                                padding: '1px 5px',
                                cursor: 'help'
                              }}
                            >
                              ⚡ Web Fallback
                            </div>
                          )}
                          <span ref={refTimecodeDisplayRef} style={{ color: '#f1f5f9', fontWeight: 600 }}>
                            {formatTimecode(refCurrentTime, refClip?.start_tc, refClipFps)}
                          </span>
                          <span style={{ color: '#475569' }}>/</span>
                          <span style={{ color: '#94a3b8' }}>
                            {formatDuration(effectiveRefDuration)}
                          </span>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Match result badge */}
                  {matchResult && (
                    <div style={{
                      background: matchResult.ok ? 'rgba(34,197,94,0.15)' : 'rgba(239,68,68,0.15)',
                      border: `1px solid ${matchResult.ok ? 'rgba(34,197,94,0.4)' : 'rgba(239,68,68,0.4)'}`,
                      borderRadius: '5px', padding: '3px 8px',
                      fontSize: '0.72rem', fontWeight: 700,
                      color: matchResult.ok ? '#4ade80' : '#f87171'
                    }}>{matchResult.msg}</div>
                  )}

                  {/* Selector dropdown & Match button row */}
                  <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                    <select
                      value={refClip?.id || refClip?.name || ''}
                      onChange={e => {
                        const found = allClips.find(c => (c.id || c.name) === e.target.value);
                        setMatchResult(null);
                        setIsRefPlaying(false);
                        isRefPlayingRef.current = false;
                        if (refVideoRef.current && !refVideoRef.current.paused) {
                          try { refVideoRef.current.pause(); } catch (_) {}
                        }
                        isRefSeekingRef.current = false;
                        pendingRefSeekTargetRef.current = null;
                        lastUploadedRefTimeRef.current = -1;
                        refHasTextureRef.current = false;
                        refImageElementRef.current = null;

                        setRefClip(found || null);
                        if (found) {
                          const fps = parseClipFps(found);
                          const foundDur = parseClipDuration(found, fps) || 0;
                          setRefDuration(foundDur);
                          refDurationRef.current = foundDur;
                          setRefCurrentTime(0);
                          updateRefProgressBar(0);
                          if (refTimecodeDisplayRef.current) {
                            refTimecodeDisplayRef.current.textContent = formatTimecode(0, found.start_tc, fps);
                          }
                          if (refVideoRef.current && refVideoRef.current.readyState >= 1) {
                            try { refVideoRef.current.currentTime = 0; } catch (_) {}
                          }
                        } else {
                          setRefDuration(0);
                          refDurationRef.current = 0;
                          setRefCurrentTime(0);
                          updateRefProgressBar(0);
                        }
                        if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                      }}
                      style={{
                        flex: 1,
                        padding: '5px 8px',
                        fontSize: '0.75rem',
                        background: 'rgba(15, 18, 23, 0.95)',
                        color: '#e2e8f0',
                        border: '1px solid rgba(255, 255, 255, 0.15)',
                        borderRadius: '5px',
                        cursor: 'pointer',
                        outline: 'none'
                      }}
                    >
                      <option value="">— Select Reference Clip —</option>
                      {allClips.map(c => (
                        <option key={c.id || c.name} value={c.id || c.name}>
                          {c.name} {c.camera_model ? `[${c.camera_model}]` : ''} {c.scene ? `Sc${c.scene}` : ''}
                        </option>
                      ))}
                    </select>

                    {refClip && (
                      <button
                        type="button"
                        onClick={handleMatchShot}
                        disabled={matchLoading}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '4px',
                          padding: '5px 10px',
                          fontSize: '0.72rem',
                          fontWeight: 700,
                          background: 'rgba(255, 255, 255, 0.08)',
                          border: '1px solid rgba(255, 255, 255, 0.2)',
                          borderRadius: '5px',
                          color: '#ffffff',
                          cursor: matchLoading ? 'wait' : 'pointer',
                          whiteSpace: 'nowrap',
                          transition: 'all 0.15s ease'
                        }}
                        onMouseEnter={e => { if (!matchLoading) e.currentTarget.style.background = 'rgba(255,255,255,0.15)'; }}
                        onMouseLeave={e => { if (!matchLoading) e.currentTarget.style.background = 'rgba(255,255,255,0.08)'; }}
                      >
                        <span>{matchLoading ? '⏳' : '⚡'}</span>
                        <span>MATCH [X]</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* ─── Silverstack Transport Scrubber Bar / Live Hardware Status Strip ─── */}
          <div style={{
            background: '#0b0e14',
            borderTop: '1px solid var(--border-color)',
            padding: '6px 16px',
            display: 'flex',
            alignItems: 'center',
            gap: '12px'
          }}>
            {isLiveMode ? (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', padding: '2px 0' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <div style={{
                    display: 'inline-flex', alignItems: 'center', gap: '6px',
                    background: 'rgba(239, 68, 68, 0.15)', border: '1px solid rgba(239, 68, 68, 0.4)',
                    padding: '3px 8px', borderRadius: '4px', color: '#ef4444', fontSize: '0.72rem', fontWeight: 800
                  }}>
                    <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#ef4444', boxShadow: '0 0 6px #ef4444' }}></span>
                    <span>LIVE HARDWARE IN</span>
                  </div>
                  <span style={{ fontSize: '0.72rem', color: '#94a3b8' }}>
                    Resolution: <strong style={{ color: '#f8fafc' }}>1920x1080 Full-HD</strong> · Shading: <strong style={{ color: '#4ade80' }}>WebGL2 GPU 60 FPS</strong>
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span style={{ fontSize: '0.72rem', color: '#64748b' }}>
                    Click <strong style={{ color: 'var(--accent)' }}>📸 GRAB LOOK STILL</strong> in top bar to save look & snapshot to session
                  </span>
                </div>
              </div>
            ) : hasVideo ? (
              <>
                {/* Transport & 3-Point Marking Buttons */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                  <button
                    onClick={handleFirstFrame}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="First Frame [Home / H / ⌘← / ↑]"
                  >
                    ⏮
                  </button>
                  <button
                    onClick={() => stepFrame(-1)}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="Step 1 Frame Back [Left Arrow / K+J] · Hold J for Reverse Shuttle"
                  >
                    ◀
                  </button>
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); triggerFeedback('play'); togglePlayPause(); }}
                    style={{
                      background: isPlaying ? '#2563eb' : (activeFeedbackBtn === 'play' ? '#0284c7' : '#222b38'),
                      border: activeFeedbackBtn === 'play' ? '1px solid #38bdf8' : (isPlaying ? '1px solid #3b82f6' : '1px solid #334155'),
                      color: '#ffffff',
                      borderRadius: '4px',
                      padding: '4px 14px',
                      cursor: 'pointer',
                      fontSize: '12px',
                      fontWeight: 700,
                      boxShadow: (isPlaying || activeFeedbackBtn === 'play') ? '0 0 10px rgba(37, 99, 235, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                    title="Play / Pause [Spacebar] · Shuttle Playback [J - K - L]"
                  >
                    {isPlaying ? '⏸ PAUSE' : '▶ PLAY'}
                  </button>
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); stepFrame(1); }}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="Step 1 Frame Forward [Right Arrow / K+L] · Press L for Forward Shuttle (1x-8x)"
                  >
                    ▶
                  </button>
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleLastFrame(); }}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="Last Frame [End / ⌘→ / ↓]"
                  >
                    ⏭
                  </button>
                  <button
                    onClick={(e) => {
                      e.currentTarget?.blur();
                      setIsLooping(prev => {
                        const next = !prev;
                        setPlaybackToast(next ? '🔁 Loop: ON' : '➡️ Loop: OFF');
                        setTimeout(() => setPlaybackToast(null), 1200);
                        if (nativeStreamRef.current && isPlayingRef.current) {
                          const curTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
                          nativeStreamRef.current.sendPlay(next, curTime, shuttleSpeedRef.current || 1.0);
                        }
                        return next;
                      });
                    }}
                    style={{
                      background: isLooping ? 'rgba(52, 211, 153, 0.2)' : '#181d26',
                      border: isLooping ? '1px solid #34d399' : '1px solid #334155',
                      color: isLooping ? '#34d399' : '#94a3b8',
                      boxShadow: isLooping ? '0 0 10px rgba(52, 211, 153, 0.4)' : 'none',
                      borderRadius: '4px',
                      padding: '4px 8px',
                      cursor: 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      transition: 'all 0.15s ease'
                    }}
                    title="Toggle Playback Loop [Ctrl+L / /]"
                  >
                    🔁 LOOP
                  </button>

                  <div style={{ width: '1px', height: '16px', background: '#334155', margin: '0 2px' }} />

                  {/* ─── Mark In Button ─── */}
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleSetMarkIn(); }}
                    style={{
                      background: activeFeedbackBtn === 'in' ? 'rgba(56, 189, 248, 0.25)' : (markIn !== null ? '#222b38' : '#181d26'),
                      border: activeFeedbackBtn === 'in' ? '1px solid #38bdf8' : (markIn !== null ? '1px solid #475569' : '1px solid #334155'),
                      color: activeFeedbackBtn === 'in' ? '#38bdf8' : (markIn !== null ? '#f8fafc' : '#cbd5e1'),
                      boxShadow: activeFeedbackBtn === 'in' ? '0 0 10px rgba(56, 189, 248, 0.5)' : 'none',
                      borderRadius: '4px',
                      padding: '4px 8px',
                      cursor: 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      transition: 'all 0.15s ease'
                    }}
                    title="Mark In-point at Current Frame [I] · Alt+I to Clear · Q to Jump"
                  >
                    [ IN
                  </button>

                  {/* ─── Mark Out Button ─── */}
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleSetMarkOut(); }}
                    style={{
                      background: activeFeedbackBtn === 'out' ? 'rgba(56, 189, 248, 0.25)' : (markOut !== null ? '#222b38' : '#181d26'),
                      border: activeFeedbackBtn === 'out' ? '1px solid #38bdf8' : (markOut !== null ? '1px solid #475569' : '1px solid #334155'),
                      color: activeFeedbackBtn === 'out' ? '#38bdf8' : (markOut !== null ? '#f8fafc' : '#cbd5e1'),
                      boxShadow: activeFeedbackBtn === 'out' ? '0 0 10px rgba(56, 189, 248, 0.5)' : 'none',
                      borderRadius: '4px',
                      padding: '4px 8px',
                      cursor: 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      transition: 'all 0.15s ease'
                    }}
                    title="Mark Out-point at Current Frame [O] · Alt+O to Clear · W to Jump"
                  >
                    OUT ]
                  </button>

                  {/* ─── Clear In/Out Button ─── */}
                  {(markIn !== null || markOut !== null) && (
                    <button
                      onClick={(e) => { e.currentTarget?.blur(); handleClearMarks(); }}
                      style={{
                        background: '#181d26',
                        border: '1px solid #334155',
                        color: '#94a3b8',
                        borderRadius: '4px',
                        padding: '4px 6px',
                        cursor: 'pointer',
                        fontSize: '11px',
                        fontWeight: 700,
                        transition: 'all 0.15s ease'
                      }}
                      title="Clear Both In & Out Points [Alt+X]"
                    >
                      ⌧
                    </button>
                  )}

                  <div style={{ width: '1px', height: '16px', background: '#334155', margin: '0 2px' }} />

                  {/* ─── Set Poster / Thumbnail Button ─── */}
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleSetThumbnailPoster(); }}
                    disabled={isSettingThumb}
                    style={{
                      background: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? 'rgba(234, 179, 8, 0.25)' : '#181d26',
                      border: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? '1px solid #eab308' : '1px solid #334155',
                      color: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? '#facc15' : '#e2e8f0',
                      borderRadius: '4px',
                      padding: '4px 9px',
                      cursor: isSettingThumb ? 'not-allowed' : 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px',
                      boxShadow: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? '0 0 10px rgba(234, 179, 8, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                    title="Set Current Frame as Clip Poster / Thumbnail for Shoot List, Gallery & Reports [P / Shift+T]"
                  >
                    <span>📌</span>
                    <span>{isSettingThumb ? 'Updating...' : 'Set Thumb'}</span>
                  </button>

                  {/* ─── SpeedFlow 3-Frame Grab Button ─── */}
                  <button
                    onClick={handleExtractSpeedFlowStills}
                    disabled={isExtractingSf}
                    style={{
                      background: (activeFeedbackBtn === 'sf' || isExtractingSf) ? 'rgba(168, 85, 247, 0.25)' : '#181d26',
                      border: (activeFeedbackBtn === 'sf' || isExtractingSf) ? '1px solid #a855f7' : '1px solid #334155',
                      color: (activeFeedbackBtn === 'sf' || isExtractingSf) ? '#c084fc' : '#e2e8f0',
                      borderRadius: '4px',
                      padding: '4px 9px',
                      cursor: isExtractingSf ? 'not-allowed' : 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px',
                      boxShadow: (activeFeedbackBtn === 'sf' || isExtractingSf) ? '0 0 10px rgba(168, 85, 247, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                    title="Extract SpeedFlow 3-Point Rough Cut Reference Stills (Clapper, In, Out) [Shift+S]"
                  >
                    <span>⚡</span>
                    <span>{isExtractingSf ? 'Grabbing...' : 'SF Grab'}</span>
                  </button>
                </div>

                {/* Scrubber Progress Track with Visual In-to-Out Region & Thumbnail Marker */}
                <div style={{ flex: 1, position: 'relative', display: 'flex', alignItems: 'center', height: '32px' }}>
                  {/* Visual Base Track & Playback Progress */}
                  {maxTrackDur > 0 && (
                    <div style={{
                      position: 'absolute',
                      left: 0,
                      right: 0,
                      top: '50%',
                      transform: 'translateY(-50%)',
                      height: '8px',
                      borderRadius: '4px',
                      background: '#1a202c',
                      overflow: 'hidden',
                      pointerEvents: 'none'
                    }}>
                      {/* True Playback Progress Bar (100% synchronized with playhead / current time) */}
                      <div
                        ref={progressBarFillRef}
                        style={{
                          position: 'absolute',
                          left: `${(markIn !== null && maxTrackDur > 0) ? (markIn / maxTrackDur) * 100 : 0}%`,
                          top: 0,
                          bottom: 0,
                          width: `${(() => {
                            if (maxTrackDur <= 0) return 0;
                            if (markIn !== null || markOut !== null) {
                              const effIn = markIn !== null ? markIn : 0;
                              const effOut = markOut !== null ? markOut : maxTrackDur;
                              const rangeLen = Math.max(0, effOut - effIn);
                              if (rangeLen <= 0) return 0;
                              const posInRange = Math.min(1, Math.max(0, (currentTime - effIn) / rangeLen));
                              return posInRange * (rangeLen / maxTrackDur) * 100;
                            }
                            return Math.min(100, Math.max(0, (currentTime / maxTrackDur) * 100));
                          })()}%`,
                          background: 'linear-gradient(to right, #0284c7, #38bdf8)',
                          borderRadius: '4px',
                          pointerEvents: 'none'
                        }}
                      />

                      {/* Highlighted In-to-Out Range */}
                      {markIn !== null && maxTrackDur > 0 && (
                        <div style={{
                          position: 'absolute',
                          left: `${(markIn / maxTrackDur) * 100}%`,
                          width: `${Math.max(0, (((markOut !== null ? markOut : maxTrackDur) - markIn) / maxTrackDur) * 100)}%`,
                          height: '100%',
                          background: 'rgba(148, 163, 184, 0.22)',
                          borderLeft: '2px solid #94a3b8',
                          borderRight: markOut !== null ? '2px solid #94a3b8' : 'none',
                          pointerEvents: 'none'
                        }} />
                      )}
                    </div>
                  )}

                  {/* Visual In Point Marker '[' on Track (interactive jump) */}
                  {maxTrackDur > 0 && markIn !== null && markIn >= 0 && markIn <= maxTrackDur && (
                    <div
                      style={{
                        position: 'absolute',
                        left: `${(markIn / maxTrackDur) * 100}%`,
                        top: '-13px',
                        transform: 'translateX(-50%)',
                        zIndex: 15,
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center'
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        seekTo(markIn, false);
                        setPlaybackToast(`Go to [ IN (${formatTimecode(markIn, clip?.start_tc, clipFps)})`);
                        setTimeout(() => setPlaybackToast(null), 2000);
                      }}
                      title={`[ IN Point at ${formatTimecode(markIn, clip?.start_tc, clipFps)} (Click to jump)`}
                    >
                      <span style={{ fontSize: '11px', fontWeight: 800, color: '#e2e8f0' }}>[</span>
                      <div style={{ width: '2px', height: '14px', background: '#94a3b8', borderRadius: '1px' }} />
                    </div>
                  )}

                  {/* Visual Out Point Marker ']' on Track (interactive jump) */}
                  {maxTrackDur > 0 && markOut !== null && markOut >= 0 && markOut <= maxTrackDur && (
                    <div
                      style={{
                        position: 'absolute',
                        left: `${(markOut / maxTrackDur) * 100}%`,
                        top: '-13px',
                        transform: 'translateX(-50%)',
                        zIndex: 15,
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center'
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        seekTo(markOut, false);
                        setPlaybackToast(`Go to OUT ] (${formatTimecode(markOut, clip?.start_tc, clipFps)})`);
                        setTimeout(() => setPlaybackToast(null), 2000);
                      }}
                      title={`OUT ] Point at ${formatTimecode(markOut, clip?.start_tc, clipFps)} (Click to jump)`}
                    >
                      <span style={{ fontSize: '11px', fontWeight: 800, color: '#e2e8f0' }}>]</span>
                      <div style={{ width: '2px', height: '14px', background: '#94a3b8', borderRadius: '1px' }} />
                    </div>
                  )}

                  {/* Visual Thumbnail Pin Marker on Track (interactive) */}
                  {maxTrackDur > 0 && thumbnailTime !== null && thumbnailTime >= 0 && thumbnailTime <= maxTrackDur && (
                    <div 
                      style={{
                        position: 'absolute',
                        left: `${(thumbnailTime / maxTrackDur) * 100}%`,
                        top: '-12px',
                        transform: 'translateX(-50%)',
                        zIndex: 15,
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center'
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        seekTo(thumbnailTime, false);
                        setPlaybackToast(`Go to 📌 Poster Thumbnail (${formatTimecode(thumbnailTime, clip?.start_tc, clipFps)})`);
                        setTimeout(() => setPlaybackToast(null), 2000);
                      }}
                      title={`📌 Poster Thumbnail at ${formatTimecode(thumbnailTime, clip?.start_tc, clipFps)} (Click to jump)`}
                    >
                      <span style={{ fontSize: '10px', filter: 'drop-shadow(0 0 4px rgba(234, 179, 8, 0.9))' }}>📌</span>
                      <div style={{ width: '2px', height: '14px', background: '#eab308', borderRadius: '1px' }} />
                    </div>
                  )}

                  {/* Custom Playhead Thumb — moved via playheadThumbRef.style.left, immune to WebKit snap */}
                  <div
                    ref={playheadThumbRef}
                    style={{
                      position: 'absolute',
                      left: `${maxTrackDur > 0 ? Math.min(100, Math.max(0, (currentTime / maxTrackDur) * 100)) : 0}%`,
                      top: '50%',
                      transform: 'translate(-50%, -50%)',
                      width: '14px',
                      height: '14px',
                      borderRadius: '50%',
                      background: '#e2e8f0',
                      border: '2px solid #94a3b8',
                      boxShadow: '0 0 6px rgba(0,0,0,0.4)',
                      zIndex: 5,
                      pointerEvents: 'none',
                    }}
                  />

                  {/* ── Custom Scrub Zone (100% native-input-free, zero WebKit side-effects) ── */}
                  <div
                    ref={scrubTrackRef}
                    style={{
                      position: 'absolute',
                      left: 0,
                      right: 0,
                      top: 0,
                      bottom: 0,
                      height: '32px',
                      zIndex: 10,
                      cursor: 'pointer',
                      touchAction: 'none'
                    }}
                    onPointerDown={handleScrubPointerDown}
                    onKeyDown={e => {
                      if (
                        e.key === 'Home' || e.key === 'h' || e.key === 'H' ||
                        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowLeft') ||
                        e.key === 'ArrowUp'
                      ) {
                        e.preventDefault(); e.stopPropagation(); handleFirstFrame();
                      } else if (
                        e.key === 'End' ||
                        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowRight') ||
                        e.key === 'ArrowDown'
                      ) {
                        e.preventDefault(); e.stopPropagation(); handleLastFrame();
                      } else if (e.key === ' ' || e.code === 'Space') {
                        e.preventDefault(); e.stopPropagation(); togglePlayPause();
                      }
                    }}
                    tabIndex={0}
                  />
                  {/* Legacy hidden input kept only for keyboard focus compatibility (no onChange) */}
                  <input
                    ref={scrubberInputRef}
                    type="range"
                    min={0}
                    max={duration || 100}
                    step={1 / clipFps}
                    readOnly
                    style={{ position: 'absolute', opacity: 0, pointerEvents: 'none', width: '100%', height: '1px', zIndex: -1 }}
                    tabIndex={-1}
                  />

                </div>

                {/* Timecode & In/Out Readout */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontFamily: 'monospace', fontSize: '11px' }}>
                  <span ref={timecodeDisplayRef} style={{ color: '#f8fafc', fontWeight: 700, background: '#12151b', padding: '3px 8px', borderRadius: '4px', border: '1px solid #334155' }}>
                    {formatTimecode(currentTime, clip?.start_tc, clipFps)}
                  </span>
                  <span style={{ color: '#64748b' }}>/</span>
                  <span style={{ color: '#94a3b8' }}>
                    {formatDuration(duration)}
                  </span>

                  {/* In-to-Out Duration Badge */}
                  {(markIn !== null || markOut !== null) && (
                    <span style={{
                      color: '#e2e8f0',
                      fontWeight: 600,
                      background: '#181d26',
                      border: '1px solid #334155',
                      padding: '2px 6px',
                      borderRadius: '4px',
                      fontSize: '10px',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px'
                    }}>
                      <span>[IN/OUT]</span>
                      <span>{formatDuration(Math.max(0, (markOut !== null ? markOut : duration) - (markIn !== null ? markIn : 0)))}</span>
                    </span>
                  )}
                </div>
              </>
            ) : (
              <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '2px 0' }}>
                <span style={{ fontSize: '0.75rem', color: '#94a3b8', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span>📷</span>
                  <span><strong>RAW Still Mode</strong> (Klip master ini belum di-transcode ke proxy video)</span>
                </span>

                <button
                  onClick={handleQuickTranscode}
                  disabled={transcodingProxy}
                  style={{
                    padding: '4px 14px',
                    fontSize: '0.75rem',
                    fontWeight: 800,
                    borderRadius: '5px',
                    border: '1px solid #38bdf8',
                    background: 'rgba(56, 189, 248, 0.2)',
                    color: '#38bdf8',
                    cursor: transcodingProxy ? 'not-allowed' : 'pointer',
                    boxShadow: '0 0 10px rgba(56, 189, 248, 0.3)',
                    transition: 'all 0.15s'
                  }}
                >
                  {transcodingProxy ? '⏳ Generating Preview Proxy...' : '⚡ Generate Proxy for Live Playback'}
                </button>
              </div>
            )}
          </div>

          {/* ─── Bottom EV Telemetry Panel ─── */}
          <div style={{
            background: '#0e1117',
            borderTop: '1px solid var(--border-color)',
            padding: '10px 18px',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '1rem' }}>
              {/* Camera Log Format Selector */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontSize: '0.75rem', fontWeight: 700, color: '#94a3b8' }}>Camera Log Curve:</span>
                <select
                  value={logFormat}
                  onChange={e => {
                    setLogFormat(e.target.value);
                    setAnalysis(null);
                    setAnalyzeError(null);
                    runAnalysis(e.target.value);
                  }}
                  style={{
                    fontSize: '0.78rem',
                    padding: '3px 8px',
                    background: '#161b22',
                    color: '#f8fafc',
                    border: '1px solid #334155',
                    borderRadius: '4px',
                    outline: 'none',
                    fontWeight: 600
                  }}
                >
                  <option value="">— Select Log Format —</option>
                  {formats.map(f => (
                    <option key={f.id} value={f.id}>{f.label}</option>
                  ))}
                </select>
                {logFormatDetected && (
                  <span style={{ fontSize: '0.68rem', color: '#94a3b8', fontWeight: 600, background: '#161b22', border: '1px solid #334155', padding: '2px 6px', borderRadius: '4px' }}>
                    ✓ Auto-Detected
                  </span>
                )}
                <button
                  onClick={() => runAnalysis(logFormat)}
                  disabled={analyzing}
                  title={!logFormat ? "Click to auto-detect Camera Log format & analyze" : "Run EV exposure analysis"}
                  style={{
                    padding: '3px 10px',
                    fontSize: '0.72rem',
                    fontWeight: 600,
                    borderRadius: '4px',
                    border: analyzing ? '1px solid #38bdf8' : '1px solid #334155',
                    background: analyzing ? 'rgba(56, 189, 248, 0.2)' : '#161b22',
                    color: analyzing ? '#38bdf8' : '#e2e8f0',
                    cursor: analyzing ? 'not-allowed' : 'pointer',
                    opacity: analyzing ? 0.5 : 1,
                    transition: 'all 0.15s ease'
                  }}
                >
                  {analyzing ? '⏳ Analyzing...' : '▶ Re-Analyze'}
                </button>
              </div>

              {/* EV Metrics readout */}
              {analysis && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  {analysis.warning_overexposed && (
                    <span style={{ fontSize: '0.7rem', background: 'rgba(239, 68, 68, 0.25)', color: '#fca5a5', border: '1px solid #ef4444', padding: '2px 6px', borderRadius: '4px', fontWeight: 800 }}>
                      ⚠️ OVER
                    </span>
                  )}
                  {analysis.warning_underexposed && (
                    <span style={{ fontSize: '0.7rem', background: 'rgba(108, 52, 131, 0.3)', color: '#d8b4fe', border: '1px solid #a855f7', padding: '2px 6px', borderRadius: '4px', fontWeight: 800 }}>
                      ⚠️ CRUSH
                    </span>
                  )}
                  <div style={{ fontSize: '0.75rem', color: '#94a3b8', display: 'flex', gap: '8px' }}>
                    <span>Avg: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.avg_ev > 0 ? '+' : ''}{analysis.avg_ev} EV</strong></span>
                    <span>Peak: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.peak_ev > 0 ? '+' : ''}{analysis.peak_ev} EV</strong></span>
                    <span>Shadow: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.shadow_ev > 0 ? '+' : ''}{analysis.shadow_ev} EV</strong></span>
                  </div>
                </div>
              )}
            </div>

            {analyzeError && (
              <div style={{ fontSize: '0.75rem', color: '#f87171', background: 'rgba(239, 68, 68, 0.1)', padding: '4px 8px', borderRadius: '4px', border: '1px solid rgba(239, 68, 68, 0.3)' }}>
                ⚠️ {analyzeError}
              </div>
            )}

            {/* 15-Zone False Color Bar Chart */}
            {analysis && analysis.zone_breakdown && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                <div style={{ display: 'flex', gap: '3px', alignItems: 'flex-end', height: '36px' }}>
                  {analysis.zone_breakdown.map((zone, i) => (
                    <div
                      key={i}
                      title={`${zone.label}: ${zone.pct}%`}
                      style={{
                        flex: 1,
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        height: '100%',
                        justifyContent: 'flex-end'
                      }}
                    >
                      <div
                        style={{
                          width: '100%',
                          height: `${Math.max(zone.pct * 3.0, zone.pct > 0 ? 2 : 0)}px`,
                          maxHeight: '36px',
                          background: zone.hex,
                          border: zone.hex === '#FFFFFF' ? '1px solid #666' : 'none',
                          borderRadius: '2px 2px 0 0',
                          transition: 'height 0.3s ease'
                        }}
                      />
                    </div>
                  ))}
                </div>

                <div style={{ display: 'flex', gap: '3px' }}>
                  {analysis.zone_breakdown.map((zone, i) => (
                    <div key={i} style={{ flex: 1, textAlign: 'center' }}>
                      <div style={{
                        width: '100%',
                        height: '6px',
                        background: zone.hex,
                        border: zone.hex === '#FFFFFF' ? '1px solid #555' : 'none',
                        borderRadius: '2px'
                      }} />
                      <div style={{ fontSize: '0.62rem', color: '#94a3b8', marginTop: '1px', fontWeight: 600 }}>
                        {zone.pct}%
                      </div>
                      <div style={{ fontSize: '0.58rem', color: '#64748b', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {zone.label}
                      </div>
                    </div>
                  ))}
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.62rem', color: '#64748b', marginTop: '1px', fontWeight: 700 }}>
                  <span>◀ −6 EV (Clip Black)</span>
                  <span style={{ color: '#94a3b8' }}>0 EV (18% Neutral Gray Anchor)</span>
                  <span>+6 EV (Clip White) ▶</span>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* ─── Right Console Area (~36% Width, 430px) ─── */}
        <div style={{
          flex: '0 0 430px',
          width: '430px',
          background: 'var(--panel-bg)',
          display: 'flex',
          flexDirection: 'column',
          padding: '1.2rem',
          overflowY: 'auto',
          gap: '10px'
        }}>
          {/* Header & Mode Tabs */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: '1px solid var(--border-color)', paddingBottom: '0.5rem' }}>
            <div style={{ display: 'flex', gap: '4px', background: '#12151b', padding: '2px', borderRadius: '6px', border: '1px solid var(--border-color)' }}>
              <button
                onClick={() => setGradeTab('wheels')}
                style={{
                  padding: '4px 10px',
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: gradeTab === 'wheels' ? 'var(--accent)' : 'transparent',
                  color: gradeTab === 'wheels' ? '#fff' : 'var(--text-muted)'
                }}
              >
                🎛️ Color Wheels
              </button>
              <button
                onClick={() => setGradeTab('primaries')}
                style={{
                  padding: '4px 10px',
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: gradeTab === 'primaries' ? 'var(--accent)' : 'transparent',
                  color: gradeTab === 'primaries' ? '#fff' : 'var(--text-muted)'
                }}
              >
                🎚️ Primaries
              </button>
              <button
                onClick={() => setGradeTab('numbers')}
                style={{
                  padding: '4px 10px',
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: gradeTab === 'numbers' ? 'var(--accent)' : 'transparent',
                  color: gradeTab === 'numbers' ? '#fff' : 'var(--text-muted)'
                }}
              >
                📊 RGB Numbers
              </button>
              <button
                onClick={() => setGradeTab('curves')}
                style={{
                  padding: '4px 10px',
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: gradeTab === 'curves' ? 'var(--accent)' : 'transparent',
                  color: gradeTab === 'curves' ? '#fff' : 'var(--text-muted)'
                }}
              >
                📈 Curves
              </button>
            </div>

            <button
              onClick={resetAllNeutral}
              style={{
                fontSize: '0.72rem',
                padding: '4px 8px',
                background: '#1e2430',
                border: '1px solid var(--border-color)',
                borderRadius: '4px',
                color: 'var(--text-muted)',
                cursor: 'pointer'
              }}
              title="Reset all grading adjustments & loaded LUT to default"
            >
              ↺ Reset All
            </button>
          </div>

          {/* ─── SECTION 1: PRIMARY EXPOSURE & WHITE BALANCE (Always accessible) ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#fbbf24', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '2px' }}>
              EXPOSURE &amp; WHITE BALANCE
            </div>

            <PrimarySlider
              label="☀️ Exposure"
              value={exposure}
              min={-4.0}
              max={4.0}
              step={0.01}
              defaultValue={0.0}
              unit="EV"
              color="#fbbf24"
              onChange={v => { setExposure(v); markDirty(); }}
              onReset={() => { setExposure(0.0); markDirty(); }}
            />

            <PrimarySlider
              label="🌡️ Temperature"
              value={temperature}
              min={-1.0}
              max={1.0}
              step={0.01}
              defaultValue={0.0}
              unit="K"
              displayValue={Math.round(5600 + temperature * 3000)}
              onDisplayChange={k => {
                const newT = Math.max(-1.0, Math.min(1.0, (k - 5600) / 3000));
                setTemperature(newT);
                markDirty();
              }}
              trackGradient="linear-gradient(to right, #38bdf8 0%, #cbd5e1 50%, #f97316 100%)"
              onChange={v => { setTemperature(v); markDirty(); }}
              onReset={() => { setTemperature(0.0); markDirty(); }}
            />

            <PrimarySlider
              label="🎨 Tint"
              value={tint}
              min={-1.0}
              max={1.0}
              step={0.01}
              defaultValue={0.0}
              unit="CC"
              displayValue={Math.round(tint * 100)}
              onDisplayChange={cc => {
                const newTint = Math.max(-1.0, Math.min(1.0, cc / 100));
                setTint(newTint);
                markDirty();
              }}
              trackGradient="linear-gradient(to right, #22c55e 0%, #cbd5e1 50%, #ec4899 100%)"
              onChange={v => { setTint(v); markDirty(); }}
              onReset={() => { setTint(0.0); markDirty(); }}
            />

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', marginTop: '2px' }}>
              <PrimarySlider
                label="🌓 Contrast"
                value={contrast}
                min={0.0}
                max={2.0}
                step={0.01}
                defaultValue={1.0}
                color="#38bdf8"
                onChange={v => { setContrast(v); markDirty(); }}
                onReset={() => { setContrast(1.0); markDirty(); }}
              />

              <PrimarySlider
                label="⚖️ Pivot"
                value={pivot}
                min={0.0}
                max={1.0}
                step={0.01}
                defaultValue={0.18}
                color="#94a3b8"
                onChange={v => { setPivot(v); markDirty(); }}
                onReset={() => { setPivot(0.18); markDirty(); }}
              />
            </div>
          </div>

          {/* ─── TAB 1: 3-WAY COLOR WHEELS (Lift / Gamma / Gain) ─── */}
          {gradeTab === 'wheels' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ display: 'flex', gap: '8px', justifyContent: 'space-between' }}>
                <ColorWheel
                  label="🌑 Lift"
                  color="#60a5fa"
                  rgb={offset.map(v => v + 1.0)}
                  master={(offset[0] + offset[1] + offset[2]) / 3.0}
                  minMaster={-0.5}
                  maxMaster={0.5}
                  stepMaster={0.005}
                  onRGBChange={newRGB => {
                    setOffset([newRGB[0] - 1.0, newRGB[1] - 1.0, newRGB[2] - 1.0]);
                    markDirty();
                  }}
                  onMasterChange={newM => {
                    const diff = newM - ((offset[0] + offset[1] + offset[2]) / 3.0);
                    setOffset([offset[0] + diff, offset[1] + diff, offset[2] + diff]);
                    markDirty();
                  }}
                  onReset={() => { setOffset([0.0, 0.0, 0.0]); markDirty(); }}
                />

                <ColorWheel
                  label="🌗 Gamma"
                  color="#4ade80"
                  rgb={power}
                  master={(power[0] + power[1] + power[2]) / 3.0}
                  minMaster={0.2}
                  maxMaster={2.5}
                  stepMaster={0.01}
                  onRGBChange={newRGB => { setPower(newRGB); markDirty(); }}
                  onMasterChange={newM => {
                    const diff = newM - ((power[0] + power[1] + power[2]) / 3.0);
                    setPower([Math.max(0.01, power[0] + diff), Math.max(0.01, power[1] + diff), Math.max(0.01, power[2] + diff)]);
                    markDirty();
                  }}
                  onReset={() => { setPower([1.0, 1.0, 1.0]); markDirty(); }}
                />

                <ColorWheel
                  label="🌕 Gain"
                  color="#facc15"
                  rgb={slope}
                  master={(slope[0] + slope[1] + slope[2]) / 3.0}
                  minMaster={0.0}
                  maxMaster={2.5}
                  stepMaster={0.01}
                  onRGBChange={newRGB => { setSlope(newRGB); markDirty(); }}
                  onMasterChange={newM => {
                    const diff = newM - ((slope[0] + slope[1] + slope[2]) / 3.0);
                    setSlope([Math.max(0.0, slope[0] + diff), Math.max(0.0, slope[1] + diff), Math.max(0.0, slope[2] + diff)]);
                    markDirty();
                  }}
                  onReset={() => { setSlope([1.0, 1.0, 1.0]); markDirty(); }}
                />
              </div>
            </div>
          )}

          {/* ─── TAB 2: PRIMARY TONAL RANGES SLIDERS ─── */}
          {gradeTab === 'primaries' && (
            <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '4px' }}>
                TONAL RANGES &amp; FINE TUNING
              </div>

              <PrimarySlider
                label="💡 Highlights Rolloff"
                value={highlights}
                min={-1.0}
                max={1.0}
                step={0.01}
                defaultValue={0.0}
                color="#fef08a"
                onChange={v => { setHighlights(v); markDirty(); }}
                onReset={() => { setHighlights(0.0); markDirty(); }}
              />

              <PrimarySlider
                label="🌑 Shadows Lift / Recovery"
                value={shadows}
                min={-1.0}
                max={1.0}
                step={0.01}
                defaultValue={0.0}
                color="#6366f1"
                onChange={v => { setShadows(v); markDirty(); }}
                onReset={() => { setShadows(0.0); markDirty(); }}
              />

              <PrimarySlider
                label="🌈 Saturation"
                value={saturation}
                min={0.0}
                max={2.0}
                step={0.01}
                defaultValue={1.0}
                color="#c084fc"
                onChange={v => { setSaturation(v); markDirty(); }}
                onReset={() => { setSaturation(1.0); markDirty(); }}
              />
            </div>
          )}

          {/* ─── TAB 3: EXACT ASC CDL RGB SLIDERS ─── */}
          {gradeTab === 'numbers' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  SLOPE (Gain / Highlights)
                </div>
                {['R', 'G', 'B'].map((ch, i) => (
                  <PrimarySlider
                    key={`slope-${ch}`}
                    label={`Slope ${ch}`}
                    value={slope[i]}
                    min={0.0} max={3.0} step={0.001}
                    defaultValue={1.0}
                    color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                    onChange={v => { const a = [...slope]; a[i] = v; setSlope(a); markDirty(); }}
                    onReset={() => { const a = [...slope]; a[i] = 1.0; setSlope(a); markDirty(); }}
                  />
                ))}
              </div>

              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  OFFSET (Lift / Blacks)
                </div>
                {['R', 'G', 'B'].map((ch, i) => (
                  <PrimarySlider
                    key={`offset-${ch}`}
                    label={`Offset ${ch}`}
                    value={offset[i]}
                    min={-0.5} max={0.5} step={0.001}
                    defaultValue={0.0}
                    color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                    onChange={v => { const a = [...offset]; a[i] = v; setOffset(a); markDirty(); }}
                    onReset={() => { const a = [...offset]; a[i] = 0.0; setOffset(a); markDirty(); }}
                  />
                ))}
              </div>

              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  POWER (Gamma / Midtones)
                </div>
                {['R', 'G', 'B'].map((ch, i) => (
                  <PrimarySlider
                    key={`power-${ch}`}
                    label={`Power ${ch}`}
                    value={power[i]}
                    min={0.1} max={3.0} step={0.001}
                    defaultValue={1.0}
                    color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                    onChange={v => { const a = [...power]; a[i] = v; setPower(a); markDirty(); }}
                    onReset={() => { const a = [...power]; a[i] = 1.0; setPower(a); markDirty(); }}
                  />
                ))}
              </div>
            </div>
          )}

          {/* ─── TAB 4: MASTER & RGB COLOR CURVES ─── */}
          {gradeTab === 'curves' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#38bdf8', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
                  📈 MASTER &amp; RGB COLOR CURVES
                </div>
                <ColorCurveEditor
                  curves={curves}
                  onChange={(newCurves) => {
                    setCurves(newCurves);
                    curvesRef.current = newCurves;
                    markDirty();
                    if (glContextRef.current) {
                      uploadCurveTexture(glContextRef.current, newCurves);
                    }
                    renderWebGL(true);
                  }}
                />
              </div>
            </div>
          )}

          {/* ─── Global Saturation (visible under wheels) ─── */}
          {gradeTab === 'wheels' && (
            <div style={{ background: 'var(--card-bg)', padding: '8px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
              <PrimarySlider
                label="🌈 Saturation"
                value={saturation}
                min={0.0}
                max={2.0}
                step={0.01}
                defaultValue={1.0}
                color="#c084fc"
                onChange={v => { setSaturation(v); markDirty(); }}
                onReset={() => { setSaturation(1.0); markDirty(); }}
              />
            </div>
          )}

          {/* ─── SECTION: 3D LUT (SAME AS TRANSCODE: LIBRARY SELECTOR + BROWSE .CUBE + UNLOAD) ─── */}
          <div style={{
            background: 'var(--card-bg)',
            padding: '10px 12px',
            borderRadius: '8px',
            border: customLutEnabled ? '1px solid rgba(56, 189, 248, 0.4)' : '1px solid var(--border-color)',
            boxShadow: customLutEnabled ? '0 0 14px rgba(56, 189, 248, 0.15)' : 'none',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '4px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ fontSize: '0.7rem', fontWeight: 800, color: customLutEnabled ? '#38bdf8' : '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
                  🎞️ 3D LUT LOOK (.CUBE)
                </span>
                {customLutEnabled && (
                  <span style={{ fontSize: '0.62rem', background: 'rgba(52, 211, 153, 0.2)', color: '#34d399', border: '1px solid rgba(52, 211, 153, 0.4)', padding: '1px 5px', borderRadius: '3px', fontWeight: 800 }}>
                    ACTIVE ({customLutSize}pt)
                  </span>
                )}
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                <button
                  type="button"
                  onClick={handleOpenLutFolder}
                  style={{
                    fontSize: '0.62rem',
                    padding: '2px 6px',
                    background: 'rgba(56, 189, 248, 0.1)',
                    border: '1px solid rgba(56, 189, 248, 0.3)',
                    borderRadius: '4px',
                    color: '#38bdf8',
                    cursor: 'pointer',
                    fontWeight: 600,
                    display: 'flex',
                    alignItems: 'center',
                    gap: '3px'
                  }}
                  title={`Open default LUT folder (${lutLibraryDir || (navigator.userAgent.indexOf('Mac') > -1 ? '~/Movies/LoaderFlow_LUTs' : '~/Videos/LoaderFlow_LUTs')})`}
                >
                  📁 Open Folder
                </button>
                <button
                  type="button"
                  onClick={() => fetchLuts(true)}
                  disabled={isLutRefreshing}
                  style={{
                    fontSize: '0.62rem',
                    padding: '2px 6px',
                    background: 'rgba(255, 255, 255, 0.06)',
                    border: '1px solid #334155',
                    borderRadius: '4px',
                    color: '#cbd5e1',
                    cursor: 'pointer',
                    fontWeight: 600,
                    display: 'flex',
                    alignItems: 'center',
                    gap: '3px'
                  }}
                  title="Rescan LUT folder immediately"
                >
                  <span style={{ display: 'inline-block', transform: isLutRefreshing ? 'rotate(360deg)' : 'none', transition: 'transform 0.5s ease' }}>🔄</span>
                  {isLutRefreshing ? 'Rescanning...' : 'Rescan'}
                </button>
                {customLutEnabled && (
                  <button
                    onClick={handleUnloadCube}
                    style={{
                      fontSize: '0.62rem',
                      padding: '2px 6px',
                      background: 'rgba(239, 68, 68, 0.15)',
                      border: '1px solid rgba(239, 68, 68, 0.4)',
                      borderRadius: '4px',
                      color: '#f87171',
                      cursor: 'pointer',
                      fontWeight: 700,
                      transition: 'all 0.15s'
                    }}
                    title="Unload / remove active 3D LUT"
                  >
                    ✕ Unload
                  </button>
                )}
              </div>
            </div>

            {/* LUT Dropdown & FilePicker Controls (Identical to Stills / Transcode template) */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {/* 1-Click Auto Camera Technical IDT Shortcut */}
              {(() => {
                if (!availableLuts || availableLuts.length === 0) return null;
                const fmt = logFormat || '';
                const clipCam = `${clip?.camera_brand || ''} ${clip?.camera_model || ''} ${clip?.camera || ''} ${clip?.name || ''} ${clip?.card || ''} ${clip?.original_path || ''}`.toUpperCase();
                const match = findFactoryLutMatch(fmt, availableLuts, clipCam);
                if (!match) return null;
                const isCurrentMatch = customLutEnabled && customLutPath === match.path;
                const sourceDeveloped = hasDevelopedSource(safeClip);
                return (
                  <button
                    type="button"
                    onClick={() => handleSelectLutPath(match.path)}
                    disabled={sourceDeveloped}
                    style={{
                      padding: '4px 8px',
                      fontSize: '0.68rem',
                      fontWeight: 700,
                      borderRadius: '5px',
                      border: isCurrentMatch ? '1px solid #10b981' : '1px solid rgba(56, 189, 248, 0.4)',
                      background: isCurrentMatch ? 'rgba(16, 185, 129, 0.15)' : 'rgba(56, 189, 248, 0.12)',
                      color: sourceDeveloped ? '#94a3b8' : (isCurrentMatch ? '#34d399' : '#38bdf8'),
                      cursor: sourceDeveloped ? 'not-allowed' : 'pointer',
                      opacity: sourceDeveloped ? 0.6 : 1,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      transition: 'all 0.15s ease'
                    }}
                    title={sourceDeveloped
                      ? 'Proxy is already display-referred (Rec.709). Applying a camera IDT would double-transform it.'
                      : `1-Click auto-detect and apply official Rec.709 IDT for ${fmt.toUpperCase()}`}
                  >
                    <span>⚡ Auto IDT ({fmt.toUpperCase()} ➔ Rec.709)</span>
                    <span style={{ fontSize: '0.6rem', opacity: 0.85 }}>{sourceDeveloped ? 'Proxy Rec.709' : (isCurrentMatch ? '✓ ACTIVE' : 'Apply')}</span>
                  </button>
                );
              })()}

              <select
                value={customLutPath && !availableLuts.find(l => l.path === customLutPath) ? 'custom_file' : (customLutEnabled ? (customLutPath || 'none') : 'none')}
                onChange={e => {
                  const val = e.target.value;
                  if (val === 'none' || val === '') {
                    handleUnloadCube();
                  } else if (val === 'custom_file' || val === 'custom') {
                    setCustomLutMode('custom');
                    setFilePickerOpen(true);
                  } else {
                    handleSelectLutPath(val);
                  }
                }}
                style={{
                  width: '100%',
                  padding: '0.45rem 0.65rem',
                  borderRadius: '8px',
                  background: '#12151b',
                  color: customLutEnabled ? '#38bdf8' : '#f8fafc',
                  border: '1px solid #334155',
                  fontSize: '0.78rem',
                  fontWeight: customLutEnabled ? 700 : 500,
                  outline: 'none'
                }}
              >
                <option value="none">None (Optional)</option>
                {(() => {
                  const groups = {};
                  availableLuts.forEach(l => {
                    const b = l.brand || 'Custom';
                    if (!groups[b]) groups[b] = [];
                    groups[b].push(l);
                  });
                  return Object.entries(groups).map(([groupName, luts]) => (
                    <optgroup key={groupName} label={groupName.toUpperCase() === 'CUSTOM' ? '📁 CUSTOM / SHOW LOOKS' : `🎬 ${groupName.toUpperCase()} TECHNICAL IDTs`}>
                      {luts.map((l, i) => (
                        <option key={i} value={l.path}>{l.name.includes('/') ? l.name.split('/').slice(1).join('/') : l.name}</option>
                      ))}
                    </optgroup>
                  ));
                })()}
                <option value="custom_file">Custom LUT File...</option>
              </select>


              {customLutPath && !availableLuts.find(l => l.path === customLutPath) && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.25rem' }}>
                  <input 
                    type="text" 
                    autoComplete="off" 
                    spellCheck="false" 
                    value={customLutPath} 
                    readOnly 
                    style={{ flex: 1, fontSize: '0.75rem', padding: '0.35rem 0.5rem', borderRadius: '6px', background: '#09090b', border: '1px solid #334155', color: '#cbd5e1' }} 
                  />
                  <button 
                    type="button"
                    className="btn btn-secondary" 
                    style={{ padding: '0.35rem 0.65rem', fontSize: '0.72rem', borderRadius: '6px' }} 
                    onClick={() => setFilePickerOpen(true)}
                  >
                    Browse
                  </button>
                  <button 
                    type="button"
                    className="btn btn-secondary" 
                    style={{ padding: '0.35rem 0.65rem', fontSize: '0.72rem', borderRadius: '6px', color: '#f87171' }} 
                    onClick={handleUnloadCube}
                  >
                    Clear
                  </button>
                </div>
              )}

              {customLutEnabled && (
                <div style={{ marginTop: '4px' }}>
                  <PrimarySlider
                    label="🎚️ LUT Mix / Opacity"
                    value={customLutMix}
                    min={0.0}
                    max={1.0}
                    step={0.01}
                    defaultValue={1.0}
                    unit="%"
                    color="#38bdf8"
                    onChange={v => { setCustomLutMix(v); markDirty(); }}
                    onReset={() => { setCustomLutMix(1.0); markDirty(); }}
                  />
                </div>
              )}
            </div>
          </div>

          {/* ─── SECTION 2: REAL-TIME VIDEO SCOPES (Waveform / RGB Parade / Vectorscope / Histogram) ─── */}
          <VideoScopes
            renderSource={
              (String(selectedInputDeviceId).startsWith('ip_camera_dahua')
                  ? (ipCamImgRef.current && ipCamImgRef.current.naturalWidth > 0 ? ipCamImgRef.current : (testChartCanvasRef.current || getTestChartCanvas()))
                  : (canvasRef.current || (hasVideo && videoRef.current && videoRef.current.readyState >= 2 ? videoRef.current : (isLiveMode ? (testChartCanvasRef.current || getTestChartCanvas()) : loadedImageElement))))
            }
            fallbackSource={
              canvasRef.current || (String(selectedInputDeviceId).startsWith('ip_camera_dahua') ? (testChartCanvasRef.current || getTestChartCanvas()) : (isLiveMode ? (testChartCanvasRef.current || getTestChartCanvas()) : loadedImageElement))
            }
            canvasElement={canvasRef.current}
            videoElement={String(selectedInputDeviceId).startsWith('ip_camera_dahua') ? null : videoRef.current}
            useNativeEngine={isNativeActive}
            isDeckLinkActive={deckLinkActive}
            isLiveMode={isLiveMode}
            exposure={exposure}
            contrast={contrast}
            pivot={pivot}
            temperature={temperature}
            tint={tint}
            highlights={highlights}
            shadows={shadows}
            slope={slope}
            offset={offset}
            power={power}
            saturation={saturation}
            bypass={bypass}
            triggerKey={scopeTrigger}
            clip={clip}
            isPlaying={isPlaying || isLiveMode || Boolean(videoRef.current && !videoRef.current.paused)}
            updateScopesRef={updateScopesRef}
            isScrubbingRef={isScrubbingRef}
          />

          {/* ─── SECTION 3: COLORIST / DIT NOTES (Positioned at bottom) ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', marginTop: 'auto' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
              COLORIST / DIT NOTES
            </div>
            <textarea
              value={notes}
              rows={2}
              onChange={e => { setNotes(e.target.value); markDirty(); }}
              placeholder="e.g. Day ext sunny, warmed up skin tone +0.02 slope red"
              style={{
                width: '100%',
                background: '#12151b',
                color: '#f8fafc',
                border: '1px solid #334155',
                borderRadius: '4px',
                padding: '6px 8px',
                fontSize: '0.75rem',
                resize: 'vertical',
                outline: 'none',
                fontFamily: 'inherit'
              }}
            />
          </div>
        </div>
      </div>

      {/* ─── SESSION LOOK BANK (Live On-Set Staging & Recall Strip) ─── */}
      {sessionLooks.length > 0 && (
        <div style={{
          background: '#07090c',
          borderTop: '1px solid rgba(255, 255, 255, 0.08)',
          padding: '4px 16px',
          display: 'flex',
          flexDirection: 'column',
          gap: '4px',
          flexShrink: 0
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ fontSize: '0.7rem', fontWeight: 800, color: 'var(--accent)', letterSpacing: '0.5px' }}>
                SESSION LOOK BANK ({sessionLooks.length})
              </span>
              <span style={{ fontSize: '0.65rem', color: '#64748b' }}>
                • Click card to recall look to {isLiveMode ? 'live camera' : 'active clip'}
              </span>
            </div>
          </div>
          <div style={{ display: 'flex', gap: '8px', overflowX: 'auto', padding: '2px 0 6px 0', alignItems: 'center' }}>
            {sessionLooks.map(look => (
              <div
                key={look.id}
                onClick={() => handleRecallLook(look)}
                style={{
                  minWidth: '120px',
                  height: '64px',
                  background: '#12151b',
                  borderRadius: '4px',
                  border: '1px solid rgba(255, 255, 255, 0.1)',
                  cursor: 'pointer',
                  overflow: 'hidden',
                  display: 'flex',
                  flexDirection: 'column',
                  position: 'relative'
                }}
                onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--accent)'; }}
                onMouseLeave={e => { e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.1)'; }}
                title={`Recall look: SC ${look.scene || '-'} / SH ${look.shot || '-'} / TK ${look.take || '-'}`}
              >
                <div style={{ flex: 1, background: '#000', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  {look.still_file ? (
                    <img
                      src={fileUrl((destDir || '') + '/session_looks/' + look.still_file)}
                      alt="Still"
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      onError={e => { e.currentTarget.style.display = 'none'; }}
                    />
                  ) : (
                    <span style={{ fontSize: '0.65rem', color: '#64748b' }}>📷 STILL</span>
                  )}
                </div>
                <div style={{ padding: '2px 6px', background: '#0a0d12', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '0.62rem', fontWeight: 800, color: 'var(--accent)' }}>
                    SC {look.scene || '1'}/SH {look.shot || '1'}/TK {look.take || '1'}
                  </span>
                  <button
                    onClick={e => { e.stopPropagation(); handleDeleteLook(look.id); }}
                    style={{ background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', padding: 0, fontSize: '0.65rem' }}
                    title="Delete look from bank"
                  >
                    ✕
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ─── Bottom Action Bar / Footer ─── */}
      <div
        style={{
          padding: '0.75rem 1.5rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: 'rgba(18, 21, 27, 0.95)',
          borderTop: '1px solid var(--border-color)',
          zIndex: 10,
          gap: '1rem'
        }}
      >
        {/* Left: Status / Toast notification */}
        <div style={{ flex: 1, minWidth: 0 }}>
          {playbackToast && (
            <span style={{ fontSize: '0.8rem', fontWeight: 700, color: '#38bdf8' }}>
              {playbackToast}
            </span>
          )}
          {saveResult && !playbackToast && (
            <span style={{ fontSize: '0.8rem', fontWeight: 700, color: saveResult.ok ? '#34d399' : '#f87171' }}>
              {saveResult.ok ? '✅ ' : '❌ '}{saveResult.msg}
            </span>
          )}
          {exportResult && !playbackToast && !saveResult && (
            <span style={{ fontSize: '0.8rem', fontWeight: 700, color: exportResult.ok ? '#34d399' : '#f87171' }}>
              {exportResult.ok ? '✅ ' : '❌ '}{exportResult.msg}
            </span>
          )}
          {!saveResult && !exportResult && !playbackToast && (
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              {isLiveMode ? (
                <span>🔴 Live Video In Mode · Press <strong>📸 GRAB LOOK STILL</strong> to stage on-set snapshot · CDL XML & session looks sync with Ingest</span>
              ) : (
                <span>Shortcuts: <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>Space</kbd> Play/Pause · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>←</kbd><kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>→</kbd> Step Frame · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>I</kbd><kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>O</kbd> In/Out · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>P</kbd> Set Thumb · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>1..6</kbd> Assists · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>B</kbd> Bypass</span>
              )}
            </span>
          )}
        </div>

        {/* Right: Export & Save Buttons */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {isLiveMode && (
            <button
              onClick={handleGrabLiveLook}
              disabled={isGrabbingStill}
              style={{
                padding: '0.5rem 1rem',
                fontSize: '0.8rem',
                fontWeight: 800,
                borderRadius: '6px',
                border: 'none',
                background: 'var(--accent)',
                color: '#000',
                cursor: isGrabbingStill ? 'not-allowed' : 'pointer',
                boxShadow: '0 0 14px rgba(232, 106, 37, 0.4)',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px'
              }}
            >
              <span>📸</span>
              <span>{isGrabbingStill ? 'CAPTURING...' : 'GRAB LOOK STILL'}</span>
            </button>
          )}

          {isBraw && (
            <button
              onClick={handleExportSidecar}
              disabled={!!exporting}
              style={{
                padding: '0.5rem 1rem',
                fontSize: '0.8rem',
                fontWeight: 700,
                borderRadius: '6px',
                border: lastExported === 'sidecar' ? '1px solid #34d399' : (exporting === 'sidecar' ? '1px solid #f97316' : '1px solid #334155'),
                background: lastExported === 'sidecar' ? 'rgba(52, 211, 153, 0.25)' : (exporting === 'sidecar' ? 'rgba(249, 115, 22, 0.25)' : '#1e2430'),
                color: lastExported === 'sidecar' ? '#34d399' : (exporting === 'sidecar' ? '#fb923c' : '#f8fafc'),
                cursor: exporting ? 'not-allowed' : 'pointer',
                opacity: exporting === 'sidecar' ? 0.6 : 1,
                transition: 'all 0.15s ease',
                boxShadow: lastExported === 'sidecar' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none'
              }}
              title="Generate Blackmagic RAW .sidecar metadata file beside RAW master for DaVinci Resolve auto-conforming"
            >
              {exporting === 'sidecar' ? '⏳ Exporting...' : (lastExported === 'sidecar' ? '✅ Exported .sidecar!' : '🎥 Export .sidecar')}
            </button>
          )}

          <button
            onClick={() => openExportModal('cdl')}
            disabled={!!exporting}
            style={{
              padding: '0.5rem 1rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: lastExported === 'cdl' ? '1px solid #34d399' : '1px solid #334155',
              background: lastExported === 'cdl' ? 'rgba(52, 211, 153, 0.25)' : '#1e2430',
              color: lastExported === 'cdl' ? '#34d399' : '#f8fafc',
              cursor: exporting ? 'not-allowed' : 'pointer',
              opacity: exporting === 'cdl' ? 0.6 : 1,
              boxShadow: lastExported === 'cdl' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none',
              transition: 'all 0.15s ease'
            }}
          >
            {exporting === 'cdl' ? '⏳ Exporting...' : (lastExported === 'cdl' ? '✅ Exported .cdl!' : '📄 Export .cdl')}
          </button>

          <button
            onClick={() => openExportModal('cube33')}
            disabled={!!exporting}
            style={{
              padding: '0.5rem 1rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: lastExported === 'cube33' ? '1px solid #34d399' : '1px solid #334155',
              background: lastExported === 'cube33' ? 'rgba(52, 211, 153, 0.25)' : '#1e2430',
              color: lastExported === 'cube33' ? '#34d399' : '#f8fafc',
              cursor: exporting ? 'not-allowed' : 'pointer',
              opacity: exporting === 'cube33' ? 0.6 : 1,
              boxShadow: lastExported === 'cube33' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none',
              transition: 'all 0.15s ease'
            }}
          >
            {exporting === 'cube33' ? '⏳ Exporting...' : (lastExported === 'cube33' ? '✅ Exported 33x33!' : '🎞️ Export .cube 33x33')}
          </button>

          <button
            onClick={() => openExportModal('cube65')}
            disabled={!!exporting}
            style={{
              padding: '0.5rem 1rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: lastExported === 'cube65' ? '1px solid #34d399' : '1px solid #334155',
              background: lastExported === 'cube65' ? 'rgba(52, 211, 153, 0.25)' : '#1e2430',
              color: lastExported === 'cube65' ? '#34d399' : '#f8fafc',
              cursor: exporting ? 'not-allowed' : 'pointer',
              opacity: exporting === 'cube65' ? 0.6 : 1,
              boxShadow: lastExported === 'cube65' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none',
              transition: 'all 0.15s ease'
            }}
          >
            {exporting === 'cube65' ? '⏳ Exporting...' : (lastExported === 'cube65' ? '✅ Exported 65x65!' : '🎞️ .cube 65x65')}
          </button>

          <button
            onClick={handleSave}
            disabled={saving}
            style={{
              padding: '0.5rem 1.25rem',
              fontSize: '0.85rem',
              fontWeight: 800,
              borderRadius: '6px',
              border: 'none',
              background: 'var(--accent)',
              color: '#fff',
              cursor: saving ? 'not-allowed' : 'pointer',
              opacity: saving ? 0.6 : 1,
              boxShadow: '0 0 16px var(--studio-glow)',
              transition: 'all 0.15s'
            }}
          >
            {saving ? '⏳ Saving...' : '💾 Save to Session'}
          </button>
        </div>
      </div>

      {/* ─── CUSTOM NAME EXPORT MODAL ─── */}
      <ExportCustomNameModal
        isOpen={exportModal.open}
        type={exportModal.type}
        initialName={exportModal.initialName}
        notes={notes}
        onClose={() => setExportModal(prev => ({ ...prev, open: false }))}
        onConfirm={(customName) => {
          if (exportModal.type === 'cdl') {
            handleExportCDL(customName);
          } else if (exportModal.type === 'cube65') {
            handleExportCube(65, customName);
          } else {
            handleExportCube(33, customName);
          }
        }}
        isExporting={Boolean(exporting)}
      />
    </div>
  );
}

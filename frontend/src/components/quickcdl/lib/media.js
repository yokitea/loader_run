// Extracted from QuickCDLModal.jsx (frontend split, phase 1). No React, no state.

export function isHighResMaster(clip) {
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

export function getVideoFrameRate(video) {
  if (!video) return null;
  try {
    const track = video.getVideoPlaybackQuality?.();
    return video.videoWidth ? (video.videoHeight ? 25 : 25) : null;
  } catch (e) {
    return null;
  }
}

export function getBestDeckLinkMode(fps) {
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
export function parseCubeFile(text, filePath = '') {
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
export const isValidScopeSource = (src) => {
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

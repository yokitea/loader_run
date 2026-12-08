// Extracted from QuickCDLModal.jsx (frontend split, phase 1). No React, no state.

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

// ─── Timecode & Duration Math Helpers ───

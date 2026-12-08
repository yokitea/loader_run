// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useAbsolutePathResolutionHelper from './useAbsolutePathResolutionHelper';
import { useCallback, useMemo } from 'react';

export default function useAbsolutePathResolutionHelper2({ destDir }) {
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
  const { effectiveRefDuration, getSafeRefTargetTime, refCandidateIdx, refClipFps, refCurrentTime,
    refDuration, refHasVideo, refVideoCandidates, refVideoFallbackNotice, refVideoUrl, setRefCandidateIdx,
    setRefCurrentTime, setRefDuration, syncRefPlayback, updateRefProgressBar } = useAbsolutePathResolutionHelper(
    { destDir }
  );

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

  return { effectiveRefDuration, refCandidateIdx, refClipFps, refCurrentTime, refHasVideo, refSessionLook, refVideoCandidates, refVideoFallbackNotice, refVideoUrl, resolveAbsPath, setRefCandidateIdx, setRefCurrentTime, setRefDuration, syncRefPlayback, updateRefProgressBar };
}

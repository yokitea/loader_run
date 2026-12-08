// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { useCallback } from 'react';

export default function useAutoColorMatchCurrentClipReferenceClip({ clip, destDir }) {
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

  return { handleMatchShot };
}

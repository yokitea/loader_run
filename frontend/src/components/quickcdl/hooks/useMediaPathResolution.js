// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { fileUrl, resolvePlayableMedia, videoFileUrl } from '../../../services/tauriBridge';
import { useCallback, useEffect, useMemo, useRef } from 'react';

export default function useMediaPathResolution({ destDir }) {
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

  return { activeMainCandidate, clipId, hasVideo, isBraw, isRawOrLog, logStillPath, preparingProxyToastRef, stillPath, videoPath, videoUrl };
}

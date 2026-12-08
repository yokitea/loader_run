// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { isCameraIdtLut } from '../lib/lut';
import { parseCubeFile } from '../lib/media';
import { formatTimecode, parseClipDuration } from '../lib/timecode';
import { useCallback, useEffect } from 'react';

export default function useReferenceClipSecondaryWebGL2PipelineDualVideoSplitScreen() {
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

  return { handleRefScrub, stepRefFrame };
}

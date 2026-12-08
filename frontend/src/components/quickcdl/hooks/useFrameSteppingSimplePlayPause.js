// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { formatTimecode } from '../lib/timecode';
import { useCallback, useEffect } from 'react';

export default function useFrameSteppingSimplePlayPause() {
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

  return { handleShuttlePause, stepFrame };
}

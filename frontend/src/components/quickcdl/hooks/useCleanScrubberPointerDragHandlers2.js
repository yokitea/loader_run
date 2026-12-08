// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback } from 'react';

export default function useCleanScrubberPointerDragHandlers2() {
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

  return { handleScrubPointerDown };
}

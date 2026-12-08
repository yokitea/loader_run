// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { formatTimecode } from '../lib/timecode';
import { useCallback } from 'react';

export default function useTransportControlsShortcutsDirectWebGL2GPUStream() {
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

  return { seekTo };
}

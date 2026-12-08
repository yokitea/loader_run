// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import useReferenceClipScrubberPointerDragHandlers from './useReferenceClipScrubberPointerDragHandlers';
import { ENABLE_ENGINE_PREVIEW, ENGINE_PUSHES_PREVIEW } from '../lib/constants';
import { parseClipDuration } from '../lib/timecode';
import { useCallback } from 'react';

export default function useReferenceClipScrubberPointerDragHandlers2() {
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

  useReferenceClipScrubberPointerDragHandlers(
  );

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

  return { handleRefScrubPointerDown, togglePlayPause };
}

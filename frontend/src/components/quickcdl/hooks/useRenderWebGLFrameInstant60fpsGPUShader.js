// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, isTauri } from '../../../services/tauriBridge';
import { useEffect } from 'react';

export default function useRenderWebGLFrameInstant60fpsGPUShader({ clip }) {
  useEffect(() => {
    if (deckLinkActive) {
      renderWebGL();
      const t1 = setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 100);
      const t2 = setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 350);
      const t3 = setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 700);
      return () => { clearTimeout(t1); clearTimeout(t2); clearTimeout(t3); };
    }
  }, [deckLinkActive, clip, renderWebGL, pushFrameToDeckLink]);

  const handleToggleDeckLink = async () => {
    if (deckLinkLoading) return;
    setDeckLinkLoading(true);

    const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
    const resolvedVideo = hasVideo && videoPath ? (resolveAbsPath(videoPath) || videoPath) : null;
    const isCurrentlyPlaying = isPlayingRef.current || (videoRef.current && !videoRef.current.paused);
    const currentPos = isNativeActiveRef.current
      ? (nativeCurrentTimeRef.current ?? 0)
      : (videoRef.current ? videoRef.current.currentTime : 0);

    if (deckLinkActive) {
      try {
        if (isTauri() && isMac && hasVideo && resolvedVideo) {
          const payload = {
            device_index: -1,
            display_mode: selectedDeckLinkMode,
            video_path: resolvedVideo,
            still_path: (activeStill ? (resolveAbsPath(activeStill) || activeStill) : null),
            loop: isLooping,
            start_time: currentPos,
            is_paused: false,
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
            lut_path: (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null,
            lut_mix: customLutMix,
            curves: curves,
            bgra_native: true,
            sync_offset_frames: sdiSyncOffset,
          };
          const res = await apiFetch('/api/decklink/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
          });
          const data = await res.json();
          if (data.ok) {
            setDeckLinkActive(false);
            setNativeEngineRunning(true);
            setDeckLinkMode(data.mode || 'ffmpeg_native');
            setPlaybackToast('📺 DeckLink SDI Output: OFF (Virtual Viewport Active)');
          } else {
            throw new Error(data.detail || data.error);
          }
        } else {
          // Fire-and-forget through the native bridge (never await: UI must not hang
          // on engine teardown). NOTE: do NOT pass an AbortSignal — tauriBridge routes
          // any request carrying a signal straight to the FastAPI sidecar, which would
          // leave the Rust SDI session running and can surface a sidecar 500.
          apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});
          sdiStartedKeyRef.current = null;
          setDeckLinkActive(false);
          setNativeEngineRunning(false);
          setDeckLinkMode(null);
          setPlaybackToast('📺 DeckLink SDI Output: STOPPED');
        }
        setTimeout(() => {
          renderWebGL();
        }, 80);
      } catch (e) {
        setPlaybackToast(`❌ DeckLink error: ${e.message}`);
      } finally {
        setDeckLinkLoading(false);
        setTimeout(() => setPlaybackToast(null), 3000);
      }
    } else {
      try {
        if (deckLinkDevices.length === 0) {
          setPlaybackToast('ℹ️ No Blackmagic DeckLink hardware detected. Running in Apple Metal GPU Virtual Viewport mode.');
          setDeckLinkLoading(false);
          setTimeout(() => setPlaybackToast(null), 3500);
          return;
        }

        const targetDev = (typeof selectedDeckLinkIndex === 'number' && selectedDeckLinkIndex >= 0)
          ? selectedDeckLinkIndex
          : (deckLinkDevices[0]?.index ?? 0);

        setSelectedDeckLinkIndex(targetDev);
        try { localStorage.setItem('loaderflow_selected_decklink_index', String(targetDev)); } catch (_) {}

        const resolvedStill = activeStill ? (resolveAbsPath(activeStill) || activeStill) : null;
        // A start with neither video nor still is the websocket_push probe: the bridge
        // would stop the Rust engine and hand ownership to the Python sidecar, killing
        // SDI. Refuse to issue a media-less start from the toggle.
        if (!resolvedVideo && !resolvedStill) {
          setPlaybackToast('ℹ️ SDI needs a proxy or still — generate proxy first.');
          setDeckLinkLoading(false);
          setTimeout(() => setPlaybackToast(null), 3500);
          return;
        }

        const payload = {
          device_index: targetDev,
          display_mode: selectedDeckLinkMode,
          video_path: resolvedVideo,
          still_path: resolvedStill,
          loop: isLooping,
          start_time: currentPos,
          is_paused: !(isPlayingRef.current || (videoRef.current && !videoRef.current.paused)),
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
          lut_path: (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null,
          lut_mix: customLutMix,
          curves: curves,
          bgra_native: true,
          sync_offset_frames: sdiSyncOffset,
        };

        const res = await apiFetch('/api/decklink/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (data.ok) {
          // Remember this video+device was started so the auto-start effect skips its re-fire.
          sdiStartedKeyRef.current = `${resolvedVideo}|${targetDev}`;
          setDeckLinkActive(true);
          setNativeEngineRunning(true);
          const mode = data.mode || 'ffmpeg_native';
          setDeckLinkMode(mode);
          const dev = deckLinkDevices.find(d => d.index === targetDev);
          const modeLabel = mode === 'ffmpeg_native' ? '🎬 FFmpeg Native' : '🌐 WebSocket Live';
          setPlaybackToast(`📺 DeckLink SDI LIVE: ${dev?.name || 'Port ' + targetDev} • ${selectedDeckLinkMode} • ${modeLabel}`);
          if (mode === 'ffmpeg_native') {
            setTimeout(() => {
              renderWebGL();
              nativeStreamRef.current?.sendCommand({ cmd: 'request_frame' });
            }, 100);
          } else {
            setTimeout(() => { renderWebGL(); pushFrameToDeckLink(true); }, 150);
          }
        } else {
          setPlaybackToast(`❌ Failed to start SDI: ${data.detail || data.error}`);
        }
      } catch (e) {
        setPlaybackToast(`❌ DeckLink start error: ${e.message}`);
      } finally {
        setDeckLinkLoading(false);
        setTimeout(() => setPlaybackToast(null), 4000);
      }
    }
  };

  return { handleToggleDeckLink };
}

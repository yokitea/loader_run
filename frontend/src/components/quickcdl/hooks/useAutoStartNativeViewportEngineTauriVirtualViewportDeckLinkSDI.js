// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, isTauri } from '../../../services/tauriBridge';
import { useEffect } from 'react';

export default function useAutoStartNativeViewportEngineTauriVirtualViewportDeckLinkSDI({  }) {
  useEffect(() => {
    if (!isTauri() || !hasVideo || !videoPath) return;

    // On Windows/Linux, there is no CAMetalLayer virtual viewport.
    // Only send decklink/start with video_path if an actual SDI hardware card is confirmed active.
    // NOTE: we intentionally include deckLinkActive + selectedDeckLinkIndex in deps so this
    // effect re-fires once probeDeckLink() finishes its async query and sets deckLinkActive=true.
    // Without this, the effect would fire once (when the modal mounts) before the probe resolves,
    // see deckLinkActive=false, bail out early, and never update st.video_path in the Rust state —
    // leaving the engine permanently stuck showing the initial still thumbnail.
    if (!isMac && (!deckLinkActive || selectedDeckLinkIndex < 0)) return;

    let cancelled = false;

    const startNative = async () => {
      try {
        const resolvedVideo = resolveAbsPath(videoPath) || videoPath;
        const activeStill = activeStillPath ? (resolveAbsPath(activeStillPath) || activeStillPath) : null;
        const targetDevIndex = deckLinkActive ? selectedDeckLinkIndex : -1;

        const startKey = `${resolvedVideo}|${targetDevIndex}`;
        // If toggle already started this exact video+device, skip the re-fire that
        // would clobber with is_paused:true@0 (the original "stuck still" bug).
        if (sdiStartedKeyRef.current === startKey) {
          console.log('[Native Viewport] Skip re-fire; start already issued for:', startKey);
          return;
        }

        // This effect re-fires when deckLinkActive flips true (after probe, or after
        // handleToggleDeckLink already issued its own /start). A blind second /start
        // with is_paused:true + start_time:0.0 forces the engine back onto the still
        // thumbnail — the "SDI stuck after first call" bug. If a live session already
        // serves this same video, adopt it instead of restarting.
        try {
          const stRes = await apiFetch('/api/decklink/status');
          const stData = await stRes.json();
          if (stData && stData.ok && stData.is_streaming && stData.video_path) {
            const norm = (p) => String(p).replace(/\\/g, '/').toLowerCase();
            if (norm(stData.video_path) === norm(resolvedVideo)) {
              sdiStartedKeyRef.current = startKey;
              setNativeEngineRunning(true);
              setDeckLinkMode(stData.mode || 'ffmpeg_native');
              console.log('[Native Viewport] Adopting live SDI session (no restart)');
              return;
            }
          }
        } catch (_) { /* status unavailable → fall through to start */ }

        const payload = {
          device_index: targetDevIndex,
          display_mode: selectedDeckLinkMode || '1080p25',
          video_path: resolvedVideo,
          still_path: activeStill,
          loop: isLooping,
          start_time: 0.0,
          is_paused: true,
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
        if (cancelled) return;

        if (data.ok) {
          setNativeEngineRunning(true);
          setDeckLinkMode(data.mode || 'ffmpeg_native');
          console.log('[Native Viewport] C++ engine active (device_index:', targetDevIndex, ')');
        }
      } catch (err) {
        console.warn('[Native Viewport] Engine auto-start error:', err);
      }
    };

    startNative();

    return () => {
      cancelled = true;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [videoPath, hasVideo, deckLinkActive, selectedDeckLinkIndex]);
}

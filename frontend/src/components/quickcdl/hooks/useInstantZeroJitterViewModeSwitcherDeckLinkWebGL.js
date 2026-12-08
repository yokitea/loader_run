// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { useCallback } from 'react';

export default function useInstantZeroJitterViewModeSwitcherDeckLinkWebGL() {
  const handleSwitchViewMode = useCallback((newMode) => {
    setViewMode(newMode);
    if (deckLinkSyncPendingTimerRef.current) {
      clearTimeout(deckLinkSyncPendingTimerRef.current);
      deckLinkSyncPendingTimerRef.current = null;
    }
    if (deckLinkActive || isNativeActiveRef.current) {
      lastDeckLinkSyncTimeRef.current = performance.now();
      const absLut = (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null;
      const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
      const video = videoRef.current;
      const currTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (video ? video.currentTime : 0);
      const currFrame = Math.round(currTime * (clipFps || 24));

      const payload = {
        time: currTime,
        frame: currFrame,
        view_mode: newMode,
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
        curves: curvesRef.current || curves,
        still_path: (activeStill ? (resolveAbsPath(activeStill) || activeStill) : null),
        video_path: (videoPath ? (resolveAbsPath(videoPath) || videoPath) : null),
        sync_offset_frames: sdiSyncOffset,
        loop: isLooping,
      };
      apiFetch('/api/decklink/update_grade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(() => {});
    }
  }, [deckLinkActive, customLutEnabled, customLutPath, resolveAbsPath, isRawOrLog, logStillPath, stillPath, clipFps, bypass, zebraMode, logFormat, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, customLutMix, curves, videoPath, sdiSyncOffset, isLooping]);

  return { handleSwitchViewMode };
}

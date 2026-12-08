// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import useAutomaticNativeCEngineHardwareIntegrationSpeedFlowCAMetalLay from './useAutomaticNativeCEngineHardwareIntegrationSpeedFlowCAMetalLay';
import { useCallback, useRef } from 'react';

export default function useAutomaticNativeCEngineHardwareIntegrationSpeedFlowCAMetalLay2() {
  const { isLinux, isMac, isNativeActive, isNativeActiveRef, isNativeViewportActive,
    isNativeViewportActiveRef, nativeCurrentTimeRef, nativeEngineRunning, nativeStreamRef } = useAutomaticNativeCEngineHardwareIntegrationSpeedFlowCAMetalLay(
  );
  // ── #1: Single-Command Transport Gate ──
  // The engine (Rust GLOBAL_DECKLINK_STATE + C++ SDI output) is the single master
  // clock. The GUI mirrors it via timeupdate/revHIT WS telemetry and must send each
  // transport intent EXACTLY ONCE — over the live WS bridge when it is open, falling
  // back to the /api/decklink/* HTTP path only while the socket is down. This kills
  // the historical double-delivery (WS + HTTP both → same Rust play()) that made the
  // engine re-enter play twice per keypress and patah the SDI output.
  const sendNativeOnce = useCallback((cmd, httpFallback) => {
    if (!isNativeActiveRef.current) return;
    const live = nativeStreamRef.current?.isWsOpen?.();
    if (live) {
      try { nativeStreamRef.current.sendCommand(cmd); } catch (_) {}
    } else if (httpFallback) {
      httpFallback();
    }
  }, []);
  const phonePlay = useCallback((payload) => {
    apiFetch('/api/decklink/play', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).catch(() => {});
  }, []);
  const videoPathRef = useRef(null);
  const phonePause = useCallback((time) => {
    apiFetch('/api/decklink/pause', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ time, video_path: videoPathRef.current, still_path: null }),
    }).catch(() => {});
  }, []);
  const phoneSpeed = useCallback((speed) => {
    apiFetch('/api/decklink/speed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ speed }),
    }).catch(() => {});
  }, []);
  const nativePendingSeekTimeRef = useRef(null);
  const nativeSeekTimeoutRef = useRef(null);

  const setNativePendingSeek = useCallback((targetTime) => {
    nativePendingSeekTimeRef.current = targetTime;
    if (nativeSeekTimeoutRef.current) clearTimeout(nativeSeekTimeoutRef.current);
    nativeSeekTimeoutRef.current = setTimeout(() => {
      nativePendingSeekTimeRef.current = null;
    }, 400);
  }, []);

  return { isLinux, isNativeActive, isNativeActiveRef, isNativeViewportActive, isNativeViewportActiveRef, nativeCurrentTimeRef, nativeEngineRunning, nativeStreamRef, setNativePendingSeek };
}

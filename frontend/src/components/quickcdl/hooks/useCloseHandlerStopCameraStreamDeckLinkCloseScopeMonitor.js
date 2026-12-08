// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, appShell, hideNativeViewport } from '../../../services/tauriBridge';
import { useCallback } from 'react';

export default function useCloseHandlerStopCameraStreamDeckLinkCloseScopeMonitor({ onClose }) {
  const handleClose = useCallback(() => {
    // 0. Stop live webcam / capture card tracks & IP camera
    if (ipCamImgRef.current) {
      try { ipCamImgRef.current.src = ''; } catch (e) {}
    }
    if (liveStreamRef.current) {
      try {
        liveStreamRef.current.getTracks().forEach(t => t.stop());
      } catch (e) {}
      liveStreamRef.current = null;
    }
    if (videoRef.current) {
      try {
        if (videoRef.current.srcObject) {
          videoRef.current.srcObject.getTracks().forEach(t => t.stop());
          videoRef.current.srcObject = null;
        }
        videoRef.current.pause();
      } catch (e) {}
    }
    if (refVideoRef.current) {
      try {
        refVideoRef.current.pause();
        refVideoRef.current.src = '';
      } catch (e) {}
    }

    // 1. Stop DeckLink engine in background (non-blocking, fire-and-forget)
    apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});

    // 2. Close external scope monitor window (2nd monitor)
    try {
      appShell.close_scopes_external();
    } catch (e) { /* silent */ }

    // 3. Hide Native Metal Viewport
    try {
      hideNativeViewport();
    } catch (e) { /* silent */ }

    // 4. Close modal immediately
    onClose();
  }, [onClose]);

  return { handleClose };
}

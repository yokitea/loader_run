// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { getBestDeckLinkMode } from '../lib/media';
import { parseClipDuration, parseClipFps } from '../lib/timecode';
import { useEffect } from 'react';

export default function useAutoMatchDeckLinkOutputFramerateSyncDurationActiveClip({ clip }) {
  useEffect(() => {
    const fps = parseClipFps(clip);
    if (fps) {
      const bestMode = getBestDeckLinkMode(fps);
      setSelectedDeckLinkMode(bestMode);
    }
    const dur = parseClipDuration(clip, fps || 24);
    if (dur > 0) {
      setDuration(dur);
    }
  }, [clip]);

  // Maintain persistent low-latency WebSocket connection for DeckLink SDI stream
  useEffect(() => {
    if (!deckLinkActive) {
      if (deckLinkWsRef.current) {
        try { deckLinkWsRef.current.close(); } catch (e) {}
        deckLinkWsRef.current = null;
      }
      return;
    }

    let ws = null;
    let isDisposed = false;
    const connectDeckLinkWs = () => {
      if (isDisposed || !deckLinkActive) return;
      try {
        const ws = new WebSocket('ws://127.0.0.1:8000/api/decklink/ws');
        ws.binaryType = 'arraybuffer';
        deckLinkWsRef.current = ws;
        ws.onopen = () => {
          console.log('[DeckLink] WebSocket stream connected');
          deckLinkInFlightRef.current = 0;
        };
        ws.onmessage = (msg) => {
          if (msg.data === 'ACK') {
            deckLinkInFlightRef.current = Math.max(0, deckLinkInFlightRef.current - 1);
          }
        };
        ws.onclose = () => {
          deckLinkWsRef.current = null;
          deckLinkInFlightRef.current = 0;
          if (!isDisposed && deckLinkActive) {
            setTimeout(connectDeckLinkWs, 1000);
          }
        };
        ws.onerror = () => {
          try { ws.close(); } catch (e) {}
        };
      } catch (e) {
        if (!isDisposed && deckLinkActive) {
          setTimeout(connectDeckLinkWs, 1000);
        }
      }
    };
    connectDeckLinkWs();

    return () => {
      isDisposed = true;
      if (deckLinkWsRef.current) {
        try { deckLinkWsRef.current.close(); } catch (e) {}
        deckLinkWsRef.current = null;
      }
    };
  }, [deckLinkActive]);

  // Reset PBO state saat DeckLink nonaktif
  useEffect(() => {
    if (!deckLinkActive) {
      pboReadyRef.current = false;
      pboFlipRef.current = false;
    }
  }, [deckLinkActive]);
}

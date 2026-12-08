// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback, useRef } from 'react';

export default function useDirectVideoFramePushDeckLinkSDIReversePlaybackJKLShuttlingSc() {
  const offscreenCanvasRef = useRef(null);
  const offscreenCtxRef = useRef(null);
  const bgraBufferRef = useRef(null);
  const isPushingFrameRef = useRef(false);

  const pushVideoFrameToDeckLink = useCallback(() => {
    if (!deckLinkActive) return;
    if (deckLinkModeRef.current === 'ffmpeg_native') return;
    const ws = deckLinkWsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (ws.bufferedAmount > 0) return;
    if (isPushingFrameRef.current) return;

    const video = videoRef.current;
    if (!video || video.readyState < 2) return;

    isPushingFrameRef.current = true;
    try {
      if (!offscreenCanvasRef.current) {
        const c = document.createElement('canvas');
        c.width = 1920;
        c.height = 1080;
        offscreenCanvasRef.current = c;
        offscreenCtxRef.current = c.getContext('2d', { willReadFrequently: true });
        bgraBufferRef.current = new Uint8Array(1920 * 1080 * 4);
      }

      const ctx = offscreenCtxRef.current;
      if (!ctx) {
        isPushingFrameRef.current = false;
        return;
      }

      ctx.drawImage(video, 0, 0, 1920, 1080);
      const imgData = ctx.getImageData(0, 0, 1920, 1080);
      const rgba = imgData.data;
      const len = rgba.length;
      if (len !== 1920 * 1080 * 4) {
        isPushingFrameRef.current = false;
        return;
      }

      if (!bgraBufferRef.current || bgraBufferRef.current.length !== len) {
        bgraBufferRef.current = new Uint8Array(len);
      }
      const bgra = bgraBufferRef.current;

      // Fast 32-bit swap RGBA -> BGRA (takes < 0.15ms on CPU)
      const src32 = new Uint32Array(rgba.buffer);
      const dst32 = new Uint32Array(bgra.buffer);
      const totalPixels = 1920 * 1080;
      for (let i = 0; i < totalPixels; i++) {
        const p = src32[i];
        dst32[i] = ((p & 0x00FF0000) >> 16) | ((p & 0x000000FF) << 16) | (p & 0xFF00FF00);
      }

      ws.send(bgra.buffer);
    } catch (err) {
      // Ignore frame grab exceptions during rapid seek
    } finally {
      isPushingFrameRef.current = false;
    }
  }, [deckLinkActive]);

  return { pushVideoFrameToDeckLink };
}

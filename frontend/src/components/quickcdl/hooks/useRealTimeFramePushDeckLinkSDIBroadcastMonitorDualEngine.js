// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback } from 'react';

export default function useRealTimeFramePushDeckLinkSDIBroadcastMonitorDualEngine() {
  const pushFrameToDeckLink = useCallback((forceSync = false) => {
    if (!deckLinkActive) return;
    // IN FFMPEG NATIVE MODE: do NOT send raw WebGL frames over WebSocket!
    // The C++ engine is running with --noflip --bgra for FFmpeg. WebGL produces bottom-up RGBA,
    // which would appear upside down and corrupt the pipeline.
    if (deckLinkModeRef.current === 'ffmpeg_native') return;

    const gl = glContextRef.current;
    if (!gl) return;

    const ws = deckLinkWsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;

    // Strict zero-backlog drop policy: If socket has unread buffer data in flight, drop the frame to prevent latency build-up
    if (!forceSync && ws.bufferedAmount > 0) return;

    // Broadcast SDI Rate Pacing (Throttle to target broadcast fps, e.g. 25fps ~38ms, max 30fps)
    const now = performance.now();
    const targetIntervalMs = 1000 / (clipFps || 25) - 3;
    if (!forceSync && (now - lastDeckLinkPushTimeRef.current < targetIntervalMs)) {
      return;
    }
    lastDeckLinkPushTimeRef.current = now;

    const FRAME_BYTES = 1920 * 1080 * 4;

    // Mode 1: Still frame / Force Sync (for instant still on modal open & slider changes)
    if (forceSync || !gl.PIXEL_PACK_BUFFER) {
      if (!deckLinkBufferRef.current) {
        deckLinkBufferRef.current = new Uint8Array(FRAME_BYTES);
      }
      const pixelBuffer = deckLinkBufferRef.current;
      gl.readPixels(0, 0, 1920, 1080, gl.RGBA, gl.UNSIGNED_BYTE, pixelBuffer);
      deckLinkInFlightRef.current++;
      ws.send(pixelBuffer.buffer);
      return;
    }

    // Mode 2: Live Video Playback (WebGL2 Async PBO DMA — 0ms GPU pipeline stall)
    if (!pbo0Ref.current) {
      pbo0Ref.current = gl.createBuffer();
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, pbo0Ref.current);
      gl.bufferData(gl.PIXEL_PACK_BUFFER, FRAME_BYTES, gl.STREAM_READ);

      pbo1Ref.current = gl.createBuffer();
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, pbo1Ref.current);
      gl.bufferData(gl.PIXEL_PACK_BUFFER, FRAME_BYTES, gl.STREAM_READ);

      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
      deckLinkPboBuf0Ref.current = new Uint8Array(FRAME_BYTES);
      deckLinkPboBuf1Ref.current = new Uint8Array(FRAME_BYTES);
    }

    const WRITE_PBO = pboFlipRef.current ? pbo1Ref.current : pbo0Ref.current;
    const READ_PBO  = pboFlipRef.current ? pbo0Ref.current : pbo1Ref.current;
    const TARGET_BUF = pboFlipRef.current ? deckLinkPboBuf0Ref.current : deckLinkPboBuf1Ref.current;
    pboFlipRef.current = !pboFlipRef.current;

    // 1. Asynchronous non-blocking GPU DMA into WRITE_PBO (0.05ms)
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, WRITE_PBO);
    gl.readPixels(0, 0, 1920, 1080, gl.RGBA, gl.UNSIGNED_BYTE, 0);
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);

    // 2. Read previous ready frame from READ_PBO and stream to SDI
    if (pboReadyRef.current && TARGET_BUF) {
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, READ_PBO);
      gl.getBufferSubData(gl.PIXEL_PACK_BUFFER, 0, TARGET_BUF);
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);

      deckLinkInFlightRef.current++;
      ws.send(TARGET_BUF.buffer);
    }
    pboReadyRef.current = true;
  }, [deckLinkActive]);
}

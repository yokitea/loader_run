import { useEffect, useRef, useCallback } from 'react';

export function useDeckLinkCanvasStream(canvasRef, isEnabled = true, wsUrl = 'ws://127.0.0.1:8765') {
  const wsRef = useRef(null);
  const isPlayingRef = useRef(false);
  const reconnectTimerRef = useRef(null);
  const ctxRef = useRef(null);

  // Leaky bucket throttle control for scrub/commands
  const lastSentTime = useRef(0);
  const pendingCommand = useRef(null);
  const throttleInterval = 16; // ~60fps
  const throttleTimer = useRef(null);

  const frameSeqRef = useRef(0);
  const pendingFrameRef = useRef(null);
  const animFrameIdRef = useRef(null);
  const lastRenderedSeqRef = useRef(-1);

  useEffect(() => {
    if (!isEnabled || !canvasRef.current) {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (animFrameIdRef.current) {
        cancelAnimationFrame(animFrameIdRef.current);
        animFrameIdRef.current = null;
      }
      return;
    }

    let isLoopActive = true;

    // ─── High-Performance Hardware VSync Render Loop ───
    const renderLoop = () => {
      if (!isLoopActive) return;

      const frame = pendingFrameRef.current;
      if (frame && frame.seq !== lastRenderedSeqRef.current) {
        lastRenderedSeqRef.current = frame.seq;
        const { arrayBuffer, width, height, playbackTime } = frame;
        const canvas = canvasRef.current;
        if (canvas) {
          if (canvas.width !== width) canvas.width = width;
          if (canvas.height !== height) canvas.height = height;

          let ctx = ctxRef.current;
          if (!ctx || ctx.canvas !== canvas) {
            ctx = canvas.getContext('2d', { alpha: false, desynchronized: true });
            ctxRef.current = ctx;
          }
          if (ctx) {
            const pixelU8Clamped = new Uint8ClampedArray(arrayBuffer, 24, width * height * 4);
            const imageData = new ImageData(pixelU8Clamped, width, height);
            createImageBitmap(imageData, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' })
              .then((bitmap) => {
                if (ctxRef.current && isLoopActive) {
                  ctxRef.current.drawImage(bitmap, 0, 0);
                }
                bitmap.close();
              })
              .catch(() => {
                if (ctxRef.current && isLoopActive) {
                  ctxRef.current.putImageData(imageData, 0, 0);
                }
              });
          }
        }

        // Dispatch time sync event aligned with display VSync
        window.dispatchEvent(new CustomEvent('decklink_timeupdate', { detail: playbackTime }));
      }

      animFrameIdRef.current = requestAnimationFrame(renderLoop);
    };

    animFrameIdRef.current = requestAnimationFrame(renderLoop);

    const connect = () => {
      const ws = new WebSocket(wsUrl);
      ws.binaryType = 'arraybuffer';

      ws.onopen = () => {
        console.log('[DeckLinkStream] Connected to C++ Engine on port 8765');
        wsRef.current = ws;
        // Request the current held frame immediately to prevent initial black screen
        ws.send(JSON.stringify({ cmd: "request_frame" }));
        setTimeout(() => {
          if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ cmd: "request_frame" }));
          }
        }, 100);
      };

      ws.onmessage = (event) => {
        if (typeof event.data === 'string') {
          try {
            const data = JSON.parse(event.data);
            if (data.event === 'ended' || data.event === 'paused') {
              window.dispatchEvent(new CustomEvent('decklink_playback_ended'));
            } else if (data.event === 'seek_ack') {
              window.dispatchEvent(new CustomEvent('decklink_seek_ack', { detail: data.time }));
            }
          } catch (_) {}
          return;
        }

        if (!canvasRef.current || !(event.data instanceof ArrayBuffer)) return;

        const arrayBuffer = event.data;

        // Minimal header size: 8 (timestamp) + 4 (width) + 4 (height) + 8 (playbackTime) = 24 bytes
        if (arrayBuffer.byteLength <= 24) {
            console.error('[DeckLinkStream] Invalid tiny buffer:', arrayBuffer.byteLength);
            return;
        }

        try {
          const dataView = new DataView(arrayBuffer, 0, 24);
          const t0_engine = dataView.getFloat64(0, true);
          const width = dataView.getInt32(8, true);
          const height = dataView.getInt32(12, true);
          const playbackTime = dataView.getFloat64(16, true);

          if (width <= 0 || height <= 0 || width > 4096 || height > 4096) return;

          const expectedSize = width * height * 4 + 24;
          if (arrayBuffer.byteLength !== expectedSize) {
              console.error(`[DeckLinkStream] Size mismatch! Got ${arrayBuffer.byteLength}, Expected ${expectedSize}`);
              return;
          }

          // Instant decoupled ingest: save incoming frame to ref without blocking TCP or JS main thread
          pendingFrameRef.current = {
            arrayBuffer,
            width,
            height,
            playbackTime,
            seq: ++frameSeqRef.current
          };
        } catch (err) {
          console.error('[DeckLinkStream] Frame receive error:', err);
        }
      };

      ws.onclose = () => {
        wsRef.current = null;
        if (isEnabled) {
          reconnectTimerRef.current = setTimeout(connect, 2000);
        }
      };
    };

    connect();

    return () => {
      isLoopActive = false;
      ctxRef.current = null;
      if (wsRef.current) wsRef.current.close();
      if (throttleTimer.current) clearTimeout(throttleTimer.current);
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (animFrameIdRef.current) {
        cancelAnimationFrame(animFrameIdRef.current);
        animFrameIdRef.current = null;
      }
    };
  }, [isEnabled, wsUrl, canvasRef]);

  const sendCommand = useCallback((cmdObj) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;

    // Transport commands like play, pause, request_frame, immediate commands, or frame 0 seek must NOT be throttled or delayed!
    if (cmdObj.cmd === 'play' || cmdObj.cmd === 'pause' || cmdObj.cmd === 'request_frame' || cmdObj.immediate || (cmdObj.cmd === 'scrub' && cmdObj.frame === 0)) {
      try {
        wsRef.current.send(JSON.stringify(cmdObj));
        lastSentTime.current = performance.now();
        if (throttleTimer.current) {
          clearTimeout(throttleTimer.current);
          throttleTimer.current = null;
        }
        pendingCommand.current = null;
      } catch (err) {}
      return;
    }

    const now = performance.now();
    const timeSinceLastSend = now - lastSentTime.current;

    if (timeSinceLastSend >= throttleInterval) {
      wsRef.current.send(JSON.stringify(cmdObj));
      lastSentTime.current = now;
      if (throttleTimer.current) {
        clearTimeout(throttleTimer.current);
        throttleTimer.current = null;
      }
      pendingCommand.current = null;
    } else {
      pendingCommand.current = cmdObj;
      if (!throttleTimer.current) {
        throttleTimer.current = setTimeout(() => {
          if (pendingCommand.current && wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify(pendingCommand.current));
            lastSentTime.current = performance.now();
            pendingCommand.current = null;
          }
          throttleTimer.current = null;
        }, throttleInterval - timeSinceLastSend);
      }
    }
  }, []);

  const sendScrub = useCallback((frameIndex, immediate = false) => {
    sendCommand({ cmd: 'scrub', frame: Math.round(frameIndex), immediate: !!immediate });
  }, [sendCommand]);

  const sendPlay = useCallback((loop = true) => {
    isPlayingRef.current = true;
    sendCommand({ cmd: 'play', loop: !!loop });
  }, [sendCommand]);

  const sendPause = useCallback(() => {
    isPlayingRef.current = false;
    sendCommand({ cmd: 'pause' });
  }, [sendCommand]);

  return { sendScrub, sendPlay, sendPause, sendCommand, isConnected: !!wsRef.current };
}

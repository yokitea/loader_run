import { useEffect, useRef, useCallback } from 'react';

/**
 * useDeckLinkCanvasStream (Transport & Timeline Sync Hook)
 * Communicates with the C++ DeckLink output engine on port 8765.
 * Handles lightweight JSON commands (play, pause, scrub) and timeupdate events.
 * Viewport video rendering is handled zero-copy by CAMetalLayer via IOSurface.
 */
export function useDeckLinkCanvasStream(_unusedCanvasRef = null, isEnabled = true, wsUrl = 'ws://127.0.0.1:8765') {
  const wsRef = useRef(null);
  const isPlayingRef = useRef(false);

  // Single In-Flight Seek & Coalescing Control (NLE Leaky Bucket)
  const isSeekInFlightRef = useRef(false);
  const pendingScrubRef = useRef(null);
  const seekWatchdogTimerRef = useRef(null);

  const flushScrub = useCallback(() => {
    if (pendingScrubRef.current === null) return;
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;

    const { frame, time } = pendingScrubRef.current;
    pendingScrubRef.current = null;
    isSeekInFlightRef.current = true;

    // Safety watchdog: auto-release in-flight lock after 160ms if packet or ack is dropped
    if (seekWatchdogTimerRef.current) clearTimeout(seekWatchdogTimerRef.current);
    seekWatchdogTimerRef.current = setTimeout(() => {
      isSeekInFlightRef.current = false;
      if (pendingScrubRef.current !== null) {
        flushScrub();
      }
    }, 160);

    try {
      wsRef.current.send(JSON.stringify({
        cmd: 'scrub',
        action: 'scrub',
        frame: Math.round(frame),
        time: (typeof time === 'number' && isFinite(time)) ? time : (frame / 25.0)
      }));
    } catch (_) {
      isSeekInFlightRef.current = false;
    }
  }, []);

  const sendScrub = useCallback((frameIndex, time = null, immediate = false) => {
    pendingScrubRef.current = { frame: frameIndex, time };

    // If a seek is already in flight and this is not immediate, wait for seek_ack!
    if (isSeekInFlightRef.current && !immediate) {
      return;
    }

    flushScrub();
  }, [flushScrub]);

  useEffect(() => {
    if (!isEnabled) {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      return;
    }

    // `cancelled` + a run-local timer prevent the stale-closure reconnect loop:
    // previously ws.onclose kept a reference to the old `isEnabled === true`, so
    // disabling the stream (or unmounting) left a socket reconnecting forever.
    let cancelled = false;
    let reconnectTimer = null;
    let retryCount = 0;

    const connect = () => {
      if (cancelled) return;
      const ws = new WebSocket(wsUrl);

      ws.binaryType = 'arraybuffer';

      ws.onopen = () => {
        if (cancelled) return;
        wsRef.current = ws;
        retryCount = 0;
      };

      ws.onmessage = (event) => {
        // Binary frame: 24-byte header + raw BGRA pixels from C++ DeckLink engine
        if (event.data instanceof ArrayBuffer) {
          const buf = event.data;
          if (buf.byteLength < 24) return;
          const view = new DataView(buf);
          const time      = view.getFloat64(0, true);  // little-endian
          const w         = view.getUint32(8, true);
          const h         = view.getUint32(12, true);
          const format    = view.getUint32(16, true);   // 0 = BGRA
          const frameIdx  = view.getUint32(20, true);
          const pixels    = new Uint8Array(buf, 24);
          window.dispatchEvent(new CustomEvent('decklink_binary_frame', {
            detail: { time, width: w, height: h, format, frameIndex: frameIdx, pixels }
          }));
          return;
        }
        // JSON text messages (timeupdate, seek_ack, ended)
        if (typeof event.data !== 'string') return;
        try {
          const data = JSON.parse(event.data);
          if (data.event === 'timeupdate') {
            window.dispatchEvent(new CustomEvent('decklink_timeupdate', { detail: data.time }));
          } else if (data.event === 'ended' || data.event === 'paused') {
            window.dispatchEvent(new CustomEvent('decklink_playback_ended'));
          } else if (data.event === 'seek_ack' || data.type === 'seek_ack') {
            if (seekWatchdogTimerRef.current) {
              clearTimeout(seekWatchdogTimerRef.current);
              seekWatchdogTimerRef.current = null;
            }
            isSeekInFlightRef.current = false;
            window.dispatchEvent(new CustomEvent('decklink_seek_ack', { detail: data.time }));

            if (pendingScrubRef.current !== null) {
              flushScrub();
            }
          }
        } catch (_) {}
      };

      ws.onclose = () => {
        if (wsRef.current === ws) wsRef.current = null;
        if (!cancelled) {
          const delay = retryCount < 6 ? 200 : 1500;
          retryCount++;
          reconnectTimer = setTimeout(connect, delay);
        }
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (seekWatchdogTimerRef.current) {
        clearTimeout(seekWatchdogTimerRef.current);
        seekWatchdogTimerRef.current = null;
      }
    };
  }, [isEnabled, wsUrl, flushScrub]);

  const sendCommand = useCallback((cmdObj) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    try {
      wsRef.current.send(JSON.stringify(cmdObj));
    } catch (_) {}
  }, []);

  const sendPlay = useCallback((loop = true, time = null, speed = 1.0, markIn = null, markOut = null) => {
    isPlayingRef.current = true;
    const payload = { cmd: 'play', loop: !!loop, speed: (typeof speed === 'number' ? speed : 1.0) };
    if (typeof time === 'number' && isFinite(time) && time >= 0) {
      payload.time = time;
    }
    if (typeof markIn === 'number' && isFinite(markIn) && markIn >= 0) {
      payload.mark_in = markIn;
    }
    if (typeof markOut === 'number' && isFinite(markOut) && markOut >= 0) {
      payload.mark_out = markOut;
    }
    sendCommand(payload);
  }, [sendCommand]);

  const sendPause = useCallback((time) => {
    isPlayingRef.current = false;
    const payload = { cmd: 'pause' };
    if (typeof time === 'number' && isFinite(time) && time >= 0) {
      payload.time = time;
    }
    sendCommand(payload);
  }, [sendCommand]);

  const sendSpeed = useCallback((speed = 1.0) => {
    sendCommand({ cmd: 'speed', action: 'speed', speed });
  }, [sendCommand]);

  return { sendScrub, sendPlay, sendPause, sendSpeed, sendCommand, isConnected: !!wsRef.current, hasReceivedFrame: true };
}

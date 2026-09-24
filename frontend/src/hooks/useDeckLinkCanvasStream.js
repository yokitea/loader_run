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
  // Option B: latest preview frame pushed by the C++ engine (binary LFPV packet).
  const latestFrameRef = useRef(null);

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
      latestFrameRef.current = null;
      return;
    }

    // `cancelled` + a run-local timer prevent the stale-closure reconnect loop:
    // previously ws.onclose kept a reference to the old `isEnabled === true`, so
    // disabling the stream (or unmounting) left a socket reconnecting forever.
    let cancelled = false;
    let reconnectTimer = null;
    let retryCount = 0;
    // Socket of the CURRENT connect() attempt, assigned the moment the WebSocket is
    // constructed — wsRef.current is only set on open, so cleanup needs this handle
    // to close a socket that is still CONNECTING (otherwise it survives the effect
    // teardown, reconnects forever and dispatches stale decklink_* events into the
    // next run).
    let activeSocket = null;

    const connect = () => {
      if (cancelled) return;
      const ws = new WebSocket(wsUrl);
      ws.binaryType = 'arraybuffer';
      activeSocket = ws;

      ws.onopen = () => {
        if (cancelled) {
          try { ws.close(); } catch (_) {}
          return;
        }
        wsRef.current = ws;
        retryCount = 0;
      };

      ws.onmessage = (event) => {
        if (cancelled) return;
        const raw = event.data;

        // ── Binary preview frame (Option B: engine → GUI, header 'LFPV') ──
        if (raw instanceof ArrayBuffer) {
          if (raw.byteLength < 16) return;
          const dv = new DataView(raw);
          if (dv.getUint8(0) !== 0x4C || dv.getUint8(1) !== 0x46 ||
              dv.getUint8(2) !== 0x50 || dv.getUint8(3) !== 0x56) return;
          const format = dv.getUint8(5);
          const flip = (dv.getUint8(6) & 1) === 1;
          const width = dv.getUint16(8, true);
          const height = dv.getUint16(10, true);
          const ptsMs = dv.getInt32(12, true);
          if (width <= 0 || height <= 0 || raw.byteLength < 16 + width * height * 4) return;
          const prevSeq = latestFrameRef.current ? latestFrameRef.current.seq : 0;
          latestFrameRef.current = {
            width, height, format, flip, ptsMs,
            data: new Uint8Array(raw, 16, width * height * 4),
            seq: prevSeq + 1,
          };
          return;
        }

        // JSON text messages (timeupdate, seek_ack, ended, paused)
        if (typeof raw !== 'string') return;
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
        if (activeSocket === ws) activeSocket = null;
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
      // Close the in-flight socket too: previously only wsRef.current was closed,
      // and that is only assigned on open — a still-CONNECTING socket at teardown
      // was orphaned with live handlers.
      if (activeSocket) {
        try { activeSocket.close(); } catch (_) {}
        activeSocket = null;
      }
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

  // Live socket check (isConnected above is a render-time snapshot; this read
  // reflects the *current* readyState so command gates never double-send).
  const isWsOpen = () => Boolean(wsRef.current && wsRef.current.readyState === WebSocket.OPEN);

  return { sendScrub, sendPlay, sendPause, sendSpeed, sendCommand, isConnected: !!wsRef.current, isWsOpen, hasReceivedFrame: true, getLatestFrame: () => latestFrameRef.current };
}

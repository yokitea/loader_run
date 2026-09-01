/**
 * useFlowPlayer.js
 * ================
 * React hook untuk Native Flow Video Player Engine.
 * Menggantikan DOM <video> tag dengan WebGL canvas + C++ engine streaming.
 *
 * API:
 *   openFile(path)   — buka file proxy di engine
 *   play()           — mulai playback
 *   pause()          — pause
 *   seek(time)       — jump ke posisi (< 2ms)
 *   setSpeed(rate)   — J-K-L: -8/-4/-2/-1/0/1/2/4/8
 *   sendGrade(params)— update color grade < 0.05ms
 *   canvasRef        — attach ke <canvas> element
 *   state            — { playing, time, duration, fps, width, height, status }
 */

import { useRef, useEffect, useCallback, useState } from 'react';

const FLOW_WS_URL = 'ws://127.0.0.1:8000/api/flow/ws';
const RECONNECT_MS = 2000;

export function useFlowPlayer() {
  const canvasRef = useRef(null);
  const wsRef     = useRef(null);
  const glRef     = useRef(null);
  const texRef    = useRef(null);
  const progRef   = useRef(null);
  const reconnT   = useRef(null);
  const dimRef    = useRef({ w: 1920, h: 1080 });

  const [state, setState] = useState({
    playing: false, time: 0, duration: 0,
    fps: 25, width: 1920, height: 1080,
    connected: false, status: 'disconnected',
  });

  // ── WebGL Init ─────────────────────────────────────────────────────────────
  const initGL = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return false;
    const gl = canvas.getContext('webgl2', { preserveDrawingBuffer: false })
            || canvas.getContext('webgl',  { preserveDrawingBuffer: false });
    if (!gl) return false;
    glRef.current = gl;

    const mkShader = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s); return s;
    };
    const vs = mkShader(gl.VERTEX_SHADER, `
      attribute vec2 a; varying vec2 v;
      void main() { v = vec2(a.x*.5+.5, .5-a.y*.5); gl_Position=vec4(a,0,1); }
    `);
    const fs = mkShader(gl.FRAGMENT_SHADER, `
      precision mediump float;
      uniform sampler2D u; varying vec2 v;
      void main() { gl_FragColor = texture2D(u,v); }
    `);
    const prog = gl.createProgram();
    gl.attachShader(prog, vs); gl.attachShader(prog, fs);
    gl.linkProgram(prog); progRef.current = prog;

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 1,-1, -1,1, 1,1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, 'a');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    texRef.current = tex;
    return true;
  }, []);

  // ── Upload BGRA frame → WebGL ──────────────────────────────────────────────
  const uploadFrame = useCallback((buf) => {
    const gl = glRef.current;
    const tex = texRef.current;
    const prog = progRef.current;
    if (!gl || !tex || !prog) return;

    const { w, h } = dimRef.current;
    const u8 = new Uint8Array(buf);
    // BGRA→RGBA swap inline (engine always outputs BGRA for DeckLink compat)
    const rgba = new Uint8Array(u8.length);
    for (let i = 0; i < u8.length; i += 4) {
      rgba[i]   = u8[i+2]; // R
      rgba[i+1] = u8[i+1]; // G
      rgba[i+2] = u8[i];   // B
      rgba[i+3] = 255;      // A
    }

    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, rgba);
    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);
    gl.useProgram(prog);
    gl.uniform1i(gl.getUniformLocation(prog, 'u'), 0);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }, []);

  // ── WebSocket connect ──────────────────────────────────────────────────────
  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;
    setState(s => ({ ...s, status: 'connecting', connected: false }));
    const ws = new WebSocket(FLOW_WS_URL);
    ws.binaryType = 'arraybuffer';
    wsRef.current = ws;

    ws.onopen = () => setState(s => ({ ...s, connected: true, status: 'ready' }));

    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        uploadFrame(ev.data);
      } else {
        try {
          const m = JSON.parse(ev.data);
          if (m.type === 'loaded') {
            dimRef.current = { w: m.width, h: m.height };
            setState(s => ({ ...s, width: m.width, height: m.height, fps: m.fps, duration: m.duration }));
          } else if (m.type === 'timecode') {
            setState(s => ({ ...s, time: m.time, playing: true }));
          }
        } catch (_) {}
      }
    };

    ws.onerror = () => setState(s => ({ ...s, status: 'error' }));
    ws.onclose = () => {
      setState(s => ({ ...s, connected: false, status: 'disconnected' }));
      reconnT.current = setTimeout(connect, RECONNECT_MS);
    };
  }, [uploadFrame]);

  useEffect(() => {
    initGL();
    connect();
    return () => { clearTimeout(reconnT.current); wsRef.current?.close(); };
  }, []); // eslint-disable-line

  // ── Commands ───────────────────────────────────────────────────────────────
  const send = useCallback((data) => {
    if (wsRef.current?.readyState === WebSocket.OPEN)
      wsRef.current.send(JSON.stringify(data));
  }, []);

  const openFile  = useCallback((path)  => send({ cmd: 'open',      path }),                 [send]);
  const play      = useCallback(()       => { send({ cmd: 'play'  }); setState(s=>({...s,playing:true})); },  [send]);
  const pause     = useCallback(()       => { send({ cmd: 'pause' }); setState(s=>({...s,playing:false})); }, [send]);
  const seek      = useCallback((t)      => { send({ cmd: 'seek', time: t }); setState(s=>({...s,time:t})); }, [send]);
  const setSpeed  = useCallback((rate)   => { send({ cmd: 'set_speed', rate }); setState(s=>({...s,playing:Math.abs(rate)>0.01})); }, [send]);
  const sendGrade = useCallback((params) => send({ cmd: 'grade', ...params }), [send]);

  return { canvasRef, state, openFile, play, pause, seek, setSpeed, sendGrade, isConnected: state.connected };
}

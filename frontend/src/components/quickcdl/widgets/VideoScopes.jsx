// Extracted from QuickCDLModal.jsx (frontend split, phase 2).
import { appShell, isTauri, getActiveTelemetryFrame } from '../../../services/tauriBridge';
import { useState, useEffect, useRef } from 'react';
import { isValidScopeSource } from '../lib/media';

export default function VideoScopes({ renderSource, fallbackSource, canvasElement, isLiveMode, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, bypass, triggerKey, clip, isPlaying, videoElement, useNativeEngine, updateScopesRef, isScrubbingRef, isDeckLinkActive = false }) {
  const [scopeMode, setScopeMode] = useState('waveform');
  const [scopeZoom, setScopeZoom] = useState(1); // 1 | 2 | 4 (for Vectorscope)
  const [isExpanded, setIsExpanded] = useState(false); // false (140px) | true (260px)
  const [isFloating, setIsFloating] = useState(false); // floating detached window
  const [isExtMonitorOpen, setIsExtMonitorOpen] = useState(false); // external OS window on 2nd monitor
  const isExtMonitorOpenRef = useRef(false);
  const [floatSize, setFloatSize]   = useState({ w: 400, h: 400 }); // float window canvas size
  const [floatPos, setFloatPos]     = useState({ x: null, y: null }); // null = auto-center on first open
  const scopeCanvasRef  = useRef(null);
  const sampleCanvasRef = useRef(null);
  const floatDragRef    = useRef(null); // { startX, startY, origX, origY }
  const floatResizeRef  = useRef(null); // resize drag
  const floatWindowRef  = useRef(null);
  const scopesChannelRef = useRef(null);
  const scopesSocketRef  = useRef(null);
  const lastScopeBroadcastRef = useRef(0);
  const drawRef = useRef(null);
  const gradedRRef = useRef(null);
  const gradedGRef = useRef(null);
  const gradedBRef = useRef(null);

  useEffect(() => {
    isExtMonitorOpenRef.current = isExtMonitorOpen;
  }, [isExtMonitorOpen]);

  // Sync external window closed event (e.g. from Mac traffic light close button)
  useEffect(() => {
    const handleExtClosed = () => {
      setIsExtMonitorOpen(false);
      isExtMonitorOpenRef.current = false;
    };
    window.addEventListener('scopes_external_closed', handleExtClosed);
    return () => window.removeEventListener('scopes_external_closed', handleExtClosed);
  }, []);

  // Initialize WebSocket & BroadcastChannel for 2nd monitor window
  useEffect(() => {
    try {
      scopesChannelRef.current = new BroadcastChannel('loaderflow_scopes_channel');
    } catch (e) {
      scopesChannelRef.current = null;
    }

    let ws = null;
    let reconnectTimer = null;
    let isUnmounted = false;

    const connectWs = () => {
      if (isUnmounted) return;
      try {
        const wsHost = (window.location.hostname === 'localhost' || window.location.hostname.includes('localhost') || !window.location.hostname) ? '127.0.0.1' : window.location.hostname;
        const port = '8000';
        ws = new WebSocket(`ws://${wsHost}:${port}/ws/scopes`);
        scopesSocketRef.current = ws;
        ws.onopen = () => {
          console.log('[QuickCDL] Connected to /ws/scopes WebSocket hub');
          if (drawRef.current) drawRef.current();
        };
        ws.onclose = () => {
          scopesSocketRef.current = null;
          if (!isUnmounted) {
            reconnectTimer = setTimeout(connectWs, 2000);
          }
        };
        ws.onerror = () => {
          try { ws.close(); } catch (e) {}
        };
      } catch (e) {
        if (!isUnmounted) {
          reconnectTimer = setTimeout(connectWs, 2000);
        }
      }
    };
    connectWs();

    return () => {
      isUnmounted = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (scopesChannelRef.current) {
        scopesChannelRef.current.close();
        scopesChannelRef.current = null;
      }
      if (scopesSocketRef.current) {
        try { scopesSocketRef.current.close(); } catch (e) {}
        scopesSocketRef.current = null;
      }
      try {
        appShell.close_scopes_external();
      } catch (e) {}
    };
  }, []);

  const toggleExternalMonitor = () => {
    if (isExtMonitorOpen) {
      appShell.close_scopes_external();
      setIsExtMonitorOpen(false);
      isExtMonitorOpenRef.current = false;
    } else {
      appShell.open_scopes_external();
      setIsExtMonitorOpen(true);
      isExtMonitorOpenRef.current = true;
      setTimeout(() => { if (drawRef.current) drawRef.current(); }, 50);
      setTimeout(() => { if (drawRef.current) drawRef.current(); }, 250);
      setTimeout(() => { if (drawRef.current) drawRef.current(); }, 600);
    }
  };

  // Centre float window on first open
  const openFloat = () => {
    if (floatPos.x === null) {
      const cx = Math.round((window.innerWidth  - floatSize.w - 24) / 2);
      const cy = Math.round((window.innerHeight - floatSize.h - 40) / 2);
      setFloatPos({ x: Math.max(8, cx), y: Math.max(8, cy) });
    }
    setIsFloating(true);
  };

  // Drag title-bar
  const onTitleMouseDown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const el = floatWindowRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    floatDragRef.current = { startX: e.clientX, startY: e.clientY, origX: rect.left, origY: rect.top };
    const onMove = (ev) => {
      const d = floatDragRef.current;
      if (!d) return;
      const nx = Math.max(0, Math.min(window.innerWidth  - 80, d.origX + ev.clientX - d.startX));
      const ny = Math.max(0, Math.min(window.innerHeight - 40, d.origY + ev.clientY - d.startY));
      setFloatPos({ x: nx, y: ny });
    };
    const onUp = () => {
      floatDragRef.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  // Resize handle (bottom-right corner)
  const onResizeMouseDown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const startX = e.clientX, startY = e.clientY;
    const origW = floatSize.w, origH = floatSize.h;
    const onMove = (ev) => {
      const nw = Math.max(220, origW + ev.clientX - startX);
      const nh = Math.max(220, origH + ev.clientY - startY);
      setFloatSize({ w: nw, h: nh });
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  useEffect(() => {
    let animId = null;
    let isDisposed = false;

    let lastDrawTime = 0;
    let isDrawing = false;
    const renderLoop = async () => {
      if (isDisposed) return;

      const now = performance.now();
      // When user is actively dragging the playhead, throttle scopes to ~100ms instead of full freeze
      if (isScrubbingRef && isScrubbingRef.current) {
        if (now - lastDrawTime < 100) {
          animId = requestAnimationFrame(renderLoop);
          return;
        }
      }
      // Decoupled presentation:
      // Active playback: ~80ms (12 FPS) for smooth visual response with <0.1ms overhead
      // Paused / grading / scrubbing: 33ms (30 FPS) for crisp, instantaneous response
      const isActivelyPlaying = Boolean(
        isPlaying ||
        isLiveMode ||
        (videoElement && !videoElement.paused && !videoElement.ended) ||
        (useNativeEngine && isPlaying)
      );
      const scopeInterval = isActivelyPlaying ? 80 : 33;
      if (now - lastDrawTime >= scopeInterval && !isDrawing) {
        lastDrawTime = now;
        isDrawing = true;
        try {
          await draw();
        } catch (_) {
        } finally {
          isDrawing = false;
        }
      }

      animId = requestAnimationFrame(renderLoop);
    };

    const draw = async () => {
      const isActivelyPlaying = Boolean(
        isPlaying ||
        isLiveMode ||
        (videoElement && !videoElement.paused && !videoElement.ended) ||
        (useNativeEngine && isPlaying)
      );
      const isPlayingVideo = isActivelyPlaying;
      // Lightweight during active Playback (48x27), Full-Resolution during Still / Pause / Scrubbing (240x135)
      const sW = isActivelyPlaying ? 48 : 240;
      const sH = isActivelyPlaying ? 27 : 135;
      const w = sW;
      const h = sH;
      const len = w * h;

      if (!gradedRRef.current || gradedRRef.current.length !== len) {
        gradedRRef.current = new Float32Array(len);
        gradedGRef.current = new Float32Array(len);
        gradedBRef.current = new Float32Array(len);
      }
      const gradedR = gradedRRef.current;
      const gradedG = gradedGRef.current;
      const gradedB = gradedBRef.current;

      let hasFrameData = false;

      // 1. Hardware Native Viewport Pipeline (Pull decoded Metal frame from IOSurface shared memory)
      if (useNativeEngine && isTauri()) {
        try {
          const nativeData = await getActiveTelemetryFrame(sW, sH);
          if (nativeData && nativeData.rgb && Array.isArray(nativeData.rgb) && nativeData.rgb.length === len * 3) {
            const rgb = nativeData.rgb;
            for (let i = 0; i < len; i++) {
              gradedR[i] = rgb[i * 3] / 255.0;
              gradedG[i] = rgb[i * 3 + 1] / 255.0;
              gradedB[i] = rgb[i * 3 + 2] / 255.0;
            }
            hasFrameData = true;
          }
        } catch (_) {}
      }

      // 2. WebGL / Canvas / Video / Image Fallback Pipeline
      if (!hasFrameData) {
        let source = null;
        if (canvasElement && isValidScopeSource(canvasElement)) {
          source = canvasElement;
        } else if (videoElement && isValidScopeSource(videoElement)) {
          source = videoElement;
        } else if (renderSource && isValidScopeSource(renderSource)) {
          source = renderSource;
        } else if (fallbackSource && isValidScopeSource(fallbackSource)) {
          source = fallbackSource;
        }
        if (!source) return;

        let sampleCanvas = sampleCanvasRef.current;
        if (!sampleCanvas) {
          sampleCanvas = document.createElement('canvas');
          sampleCanvas.width = sW;
          sampleCanvas.height = sH;
          sampleCanvasRef.current = sampleCanvas;
        } else if (sampleCanvas.width !== sW || sampleCanvas.height !== sH) {
          sampleCanvas.width = sW;
          sampleCanvas.height = sH;
        }

        const sCtx = sampleCanvas.getContext('2d', { willReadFrequently: true });
        if (!sCtx) return;
        let imgData = null;
        try {
          sCtx.drawImage(source, 0, 0, sW, sH);
          imgData = sCtx.getImageData(0, 0, sW, sH);
        } catch (e) {
          if (fallbackSource && fallbackSource !== source && isValidScopeSource(fallbackSource)) {
            try {
              sCtx.drawImage(fallbackSource, 0, 0, sW, sH);
              imgData = sCtx.getImageData(0, 0, sW, sH);
            } catch (err2) {}
          }
        }
        if (!imgData) return;
        let data = imgData.data;

        // Resilience check: if WebGL canvas is sampled before initial frame is rendered, fall back to video/image
        let hasNonZero = false;
        if (data[0] !== 0 || data[1] !== 0 || data[2] !== 0 || data[len * 2] !== 0) {
          hasNonZero = true;
        } else {
          for (let k = 0; k < Math.min(len * 4, 160); k += 4) {
            if (data[k] !== 0 || data[k + 1] !== 0 || data[k + 2] !== 0) {
              hasNonZero = true;
              break;
            }
          }
        }

        let isPostGradedCanvas = (source && source.tagName === 'CANVAS');

        if (!hasNonZero && (videoElement || renderSource || fallbackSource)) {
          const altSource = (videoElement && isValidScopeSource(videoElement)) ? videoElement
            : (renderSource && isValidScopeSource(renderSource)) ? renderSource
            : (fallbackSource && isValidScopeSource(fallbackSource)) ? fallbackSource : null;
          if (altSource && altSource !== source) {
            try {
              sCtx.drawImage(altSource, 0, 0, sW, sH);
              const altData = sCtx.getImageData(0, 0, sW, sH);
              if (altData) {
                imgData = altData;
                data = altData.data;
                isPostGradedCanvas = (altSource.tagName === 'CANVAS');
              }
            } catch (_) {}
          }
        }

        for (let i = 0; i < len; i++) {
          let r = data[i * 4] / 255.0;
          let g = data[i * 4 + 1] / 255.0;
          let b = data[i * 4 + 2] / 255.0;

          // Only perform CPU math approximation if source was NOT the WebGL post-grade canvas
          if (!isPostGradedCanvas && !bypass) {
            if (temperature !== 0 || tint !== 0) {
              r *= (1.0 + temperature * 0.4 + tint * 0.2);
              g *= (1.0 - tint * 0.4);
              b *= (1.0 - temperature * 0.4 + tint * 0.2);
              r = Math.max(0, Math.min(1, r));
              g = Math.max(0, Math.min(1, g));
              b = Math.max(0, Math.min(1, b));
            }

            if (exposure !== 0) {
              const expMult = Math.pow(2.0, exposure);
              r *= expMult;
              g *= expMult;
              b *= expMult;
            }

            r = Math.max(0, r * slope[0] + offset[0]);
            g = Math.max(0, g * slope[1] + offset[1]);
            b = Math.max(0, b * slope[2] + offset[2]);

            if (contrast !== 1.0) {
              r = Math.max(0, (r - pivot) * contrast + pivot);
              g = Math.max(0, (g - pivot) * contrast + pivot);
              b = Math.max(0, (g - pivot) * contrast + pivot);
            }

            if (power[0] !== 1.0 && r > 0) r = Math.pow(r, power[0]);
            if (power[1] !== 1.0 && g > 0) g = Math.pow(g, power[1]);
            if (power[2] !== 1.0 && b > 0) b = Math.pow(b, power[2]);

            const avgLuma = (r + g + b) / 3.0;
            if (shadows !== 0) {
              const sToe = Math.max(0, Math.min(1, 1.0 - avgLuma * 1.6));
              const sCurve = sToe * sToe * (3.0 - 2.0 * sToe);
              const sAdj = shadows * 0.45 * sCurve;
              r += sAdj * (1.0 - r * 0.4);
              g += sAdj * (1.0 - g * 0.4);
              b += sAdj * (1.0 - b * 0.4);
            }
            if (highlights !== 0) {
              const hShoulder = Math.max(0, Math.min(1, (avgLuma - 0.35) * 1.54));
              const hCurve = hShoulder * hShoulder * (3.0 - 2.0 * hShoulder);
              const hAdj = highlights * 0.45 * hCurve;
              r -= hAdj * r;
              g -= hAdj * g;
              b -= hAdj * b;
            }

            r = Math.max(0, Math.min(1, r));
            g = Math.max(0, Math.min(1, g));
            b = Math.max(0, Math.min(1, b));

            if (saturation !== 1.0) {
              const luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
              r = Math.max(0, Math.min(1, luma + saturation * (r - luma)));
              g = Math.max(0, Math.min(1, luma + saturation * (g - luma)));
              b = Math.max(0, Math.min(1, luma + saturation * (b - luma)));
            }
          }

          gradedR[i] = r;
          gradedG[i] = g;
          gradedB[i] = b;
        }
      }

      // Broadcast frame data to external monitor scopes window via BroadcastChannel & WebSocket
      const shouldBroadcast = Boolean(isExtMonitorOpenRef.current || (scopesSocketRef.current && scopesSocketRef.current.readyState === WebSocket.OPEN));
      if (shouldBroadcast) {
        const now = performance.now();
        if (now - lastScopeBroadcastRef.current >= 40) {
          lastScopeBroadcastRef.current = now;

          const isHalf = isActivelyPlaying;
          const sourceLabel = isDeckLinkActive ? 'SDI_HARDWARE' : (useNativeEngine ? 'GPU_METAL' : 'GPU_WEBGL');

          // 1. BroadcastChannel (Ultra-fast structured clone with TypedArray, < 0.05ms overhead)
          if (scopesChannelRef.current) {
            try {
              scopesChannelRef.current.postMessage({
                type: 'FRAME_DATA',
                source: sourceLabel,
                isDeckLink: Boolean(isDeckLinkActive),
                isHalfRes: isHalf,
                clipName: clip?.name || '',
                timecode: clip?.start_tc || '',
                resolution: clip?.resolution || '',
                width: w,
                height: h,
                r: gradedR,
                g: gradedG,
                b: gradedB
              });
            } catch (err) {}
          }

          // 2. WebSocket (Compact binary RGB stream via Base64 for 2nd monitor window)
          if (scopesSocketRef.current && scopesSocketRef.current.readyState === WebSocket.OPEN) {
            try {
              const rgbBytes = new Uint8Array(len * 3);
              for (let i = 0; i < len; i++) {
                rgbBytes[i * 3]     = Math.min(255, Math.max(0, (gradedR[i] * 255) | 0));
                rgbBytes[i * 3 + 1] = Math.min(255, Math.max(0, (gradedG[i] * 255) | 0));
                rgbBytes[i * 3 + 2] = Math.min(255, Math.max(0, (gradedB[i] * 255) | 0));
              }
              let binStr = '';
              const chunk = 8192;
              for (let i = 0; i < rgbBytes.length; i += chunk) {
                binStr += String.fromCharCode.apply(null, rgbBytes.subarray(i, i + chunk));
              }
              scopesSocketRef.current.send(JSON.stringify({
                type: 'FRAME_DATA_COMPACT',
                source: sourceLabel,
                isDeckLink: Boolean(isDeckLinkActive),
                isHalfRes: isHalf,
                clipName: clip?.name || '',
                timecode: clip?.start_tc || '',
                resolution: clip?.resolution || '',
                width: w,
                height: h,
                raw: btoa(binStr)
              }));
            } catch (err) {}
          }
        }
      }

      const canvas = scopeCanvasRef.current;
      if (!canvas) return;
    const ctx = canvas.getContext('2d', { desynchronized: false }) || canvas.getContext('2d');
    const cW = canvas.width;
    const cH = canvas.height;

    ctx.fillStyle = '#06080c';
    ctx.fillRect(0, 0, cW, cH);

    if (scopeMode === 'waveform') {
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      [0, 0.2, 0.4, 0.6, 0.7, 0.8, 1.0].forEach(ire => {
        const y = cH - 10 - ire * (cH - 20);
        ctx.beginPath();
        ctx.moveTo(30, y);
        ctx.lineTo(cW - 10, y);
        ctx.stroke();
      });

      ctx.fillStyle = '#64748b';
      ctx.font = '8px monospace';
      ctx.fillText('100', 6, cH - 10 - 1.0 * (cH - 20) + 3);
      ctx.fillText(' 70', 6, cH - 10 - 0.7 * (cH - 20) + 3);
      ctx.fillText(' 40', 6, cH - 10 - 0.4 * (cH - 20) + 3);
      ctx.fillText('  0', 6, cH - 10 - 0.0 * (cH - 20) + 3);

      ctx.fillStyle = 'rgba(56, 189, 248, 0.4)';
      const plotW = cW - 40;
      const xStep = isPlayingVideo ? 2 : 1;
      const yStep = isPlayingVideo ? 2 : 1;
      const dotW = Math.max(1.5, (plotW / (w / xStep)) * 1.15);
      for (let x = 0; x < w; x += xStep) {
        const screenX = 30 + (x / w) * plotW;
        for (let y = 0; y < h; y += yStep) {
          const idx = y * w + x;
          const luma = 0.2126 * gradedR[idx] + 0.7152 * gradedG[idx] + 0.0722 * gradedB[idx];
          const screenY = cH - 10 - Math.max(0, Math.min(1, luma)) * (cH - 20);
          ctx.fillRect(screenX, screenY, dotW, isExpanded ? 2.0 : 1.5);
        }
      }
    } else if (scopeMode === 'parade') {
      const colW = (cW - 30) / 3;
      const xStep = isPlayingVideo ? 2 : 1;
      const yStep = isPlayingVideo ? 2 : 1;
      const paradeDotW = Math.max(1.2, ((colW - 8) / (w / xStep)) * 1.15);

      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      [0, 0.5, 1.0].forEach(ire => {
        const y = cH - 10 - ire * (cH - 20);
        ctx.beginPath();
        ctx.moveTo(10, y);
        ctx.lineTo(cW - 10, y);
        ctx.stroke();
      });

      ctx.strokeStyle = 'rgba(255,255,255,0.15)';
      [1, 2].forEach(colIdx => {
        ctx.beginPath();
        ctx.moveTo(10 + colIdx * colW, 4);
        ctx.lineTo(10 + colIdx * colW, cH - 4);
        ctx.stroke();
      });

      ctx.font = 'bold 9px monospace';
      ctx.fillStyle = '#f87171';
      ctx.fillText('RED', 10 + colW * 0.4, 14);
      ctx.fillStyle = '#4ade80';
      ctx.fillText('GREEN', 10 + colW * 1.35, 14);
      ctx.fillStyle = '#60a5fa';
      ctx.fillText('BLUE', 10 + colW * 2.4, 14);

      for (let x = 0; x < w; x += xStep) {
        for (let y = 0; y < h; y += yStep) {
          const idx = y * w + x;

          ctx.fillStyle = 'rgba(248, 113, 113, 0.4)';
          const rx = 10 + (x / w) * (colW - 8);
          const ry = cH - 10 - Math.max(0, Math.min(1, gradedR[idx])) * (cH - 24);
          ctx.fillRect(rx, ry, paradeDotW, isExpanded ? 1.8 : 1.4);

          ctx.fillStyle = 'rgba(74, 222, 128, 0.4)';
          const gx = 10 + colW + (x / w) * (colW - 8);
          const gy = cH - 10 - Math.max(0, Math.min(1, gradedG[idx])) * (cH - 24);
          ctx.fillRect(gx, gy, paradeDotW, isExpanded ? 1.8 : 1.4);

          ctx.fillStyle = 'rgba(96, 165, 250, 0.4)';
          const bx = 10 + colW * 2 + (x / w) * (colW - 8);
          const by = cH - 10 - Math.max(0, Math.min(1, gradedB[idx])) * (cH - 24);
          ctx.fillRect(bx, by, paradeDotW, isExpanded ? 1.8 : 1.4);
        }
      }
    } else if (scopeMode === 'vectorscope') {
      const cX = cW / 2;
      const cY = cH / 2;
      const baseRadius = Math.min(cW, cH) * 0.44;
      const radius = baseRadius * scopeZoom;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, cW, cH);
      ctx.clip();

      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      ctx.lineWidth = 1;
      [0.25, 0.5, 0.75, 1.0].forEach(rRatio => {
        ctx.beginPath();
        ctx.arc(cX, cY, radius * rRatio, 0, Math.PI * 2);
        ctx.stroke();
      });

      ctx.beginPath();
      ctx.moveTo(cX - radius, cY); ctx.lineTo(cX + radius, cY);
      ctx.moveTo(cX, cY - radius); ctx.lineTo(cX, cY + radius);
      ctx.stroke();

      const skinAngle = 123 * (Math.PI / 180);
      ctx.strokeStyle = 'rgba(245, 158, 11, 0.6)';
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(cX, cY);
      ctx.lineTo(cX - Math.cos(skinAngle - Math.PI/2) * radius, cY - Math.sin(skinAngle - Math.PI/2) * radius);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = '#f59e0b';
      ctx.font = 'bold 8px monospace';
      const skinLabelX = cX - Math.cos(skinAngle - Math.PI/2) * radius * 0.7;
      const skinLabelY = cY - Math.sin(skinAngle - Math.PI/2) * radius * 0.7;
      if (skinLabelX >= 5 && skinLabelX <= cW - 25 && skinLabelY >= 10 && skinLabelY <= cH - 5) {
        ctx.fillText('SKIN', skinLabelX, skinLabelY);
      }

      const targets = [
        { name: 'R',  angle: 104, col: '#f87171' },
        { name: 'Mg', angle: 61,  col: '#ec4899' },
        { name: 'B',  angle: 347, col: '#60a5fa' },
        { name: 'Cy', angle: 284, col: '#06b6d4' },
        { name: 'G',  angle: 241, col: '#4ade80' },
        { name: 'Yl', angle: 167, col: '#facc15' },
      ];

      targets.forEach(t => {
        const aRad = t.angle * (Math.PI / 180);
        const tx = cX + Math.cos(aRad) * (radius * 0.75);
        const ty = cY - Math.sin(aRad) * (radius * 0.75);

        if (tx >= 6 && tx <= cW - 6 && ty >= 6 && ty <= cH - 6) {
          ctx.strokeStyle = t.col;
          ctx.strokeRect(tx - 3, ty - 3, 6, 6);
          ctx.fillStyle = t.col;
          ctx.fillText(t.name, tx + 5, ty + 3);
        }
      });

      for (let i = 0; i < len; i += 2) {
        const r = gradedR[i];
        const g = gradedG[i];
        const b = gradedB[i];

        const u = -0.14713 * r - 0.28886 * g + 0.436 * b;
        const v =  0.615   * r - 0.51499 * g - 0.10001 * b;

        const px = cX + u * radius * 3.6;
        const py = cY - v * radius * 3.6;

        if (px >= 0 && px < cW && py >= 0 && py < cH) {
          ctx.fillStyle = `rgba(${Math.round(r*255)}, ${Math.round(g*255)}, ${Math.round(b*255)}, 0.45)`;
          ctx.fillRect(px, py, isExpanded ? 1.8 : 1.2, isExpanded ? 1.8 : 1.2);
        }
      }

      if (scopeZoom > 1) {
        ctx.fillStyle = '#38bdf8';
        ctx.font = 'bold 8px monospace';
        ctx.fillText(`ZOOM: ${scopeZoom}X`, 8, 14);
      }

      ctx.restore();
    } else if (scopeMode === 'histogram') {
      const binsR = new Uint32Array(128);
      const binsG = new Uint32Array(128);
      const binsB = new Uint32Array(128);

      for (let i = 0; i < len; i++) {
        binsR[Math.min(127, Math.floor(gradedR[i] * 128))]++;
        binsG[Math.min(127, Math.floor(gradedG[i] * 128))]++;
        binsB[Math.min(127, Math.floor(gradedB[i] * 128))]++;
      }

      let maxCount = 1;
      for (let i = 0; i < 128; i++) {
        maxCount = Math.max(maxCount, binsR[i], binsG[i], binsB[i]);
      }

      const stepX = (cW - 20) / 128;
      const plotH = cH - 24;

      const drawHistChannel = (bins, strokeStyle) => {
        ctx.strokeStyle = strokeStyle;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (let i = 0; i < 128; i++) {
          const x = 10 + i * stepX;
          const y = cH - 10 - (bins[i] / maxCount) * plotH;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      };

      drawHistChannel(binsR, 'rgba(248, 113, 113, 0.85)');
      drawHistChannel(binsG, 'rgba(74, 222, 128, 0.85)');
      drawHistChannel(binsB, 'rgba(96, 165, 250, 0.85)');

      ctx.fillStyle = '#64748b';
      ctx.font = '8px monospace';
      ctx.fillText('0 (Black)', 10, cH - 2);
      ctx.fillText('128 (Mid)', cW / 2 - 18, cH - 2);
      ctx.fillText('255 (White)', cW - 55, cH - 2);
    }
    }; // end draw()

    drawRef.current = draw;
    if (updateScopesRef) {
      updateScopesRef.current = draw;
    }

    // Explicit repaint kick immediately on mount or dependency update (pause, seek, grading, etc.)
    draw();

    animId = requestAnimationFrame(renderLoop);
    return () => {
      isDisposed = true;
      if (animId) cancelAnimationFrame(animId);
    };
  }, [renderSource, fallbackSource, canvasElement, isLiveMode, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, bypass, scopeMode, scopeZoom, isExpanded, isFloating, floatSize, triggerKey, isPlaying, isExtMonitorOpen, clip, useNativeEngine, updateScopesRef, isDeckLinkActive]);

  // ─── Canvas height: float uses floatSize, else compact/expanded ───
  const effectiveH = isFloating ? floatSize.h : (isExpanded ? 260 : 140);
  const effectiveW = isFloating ? floatSize.w : 380;

  // ─── Shared toolbar content ───
  const toolbarJSX = (
    <div style={{ display: 'flex', gap: '3px', background: '#0c0f14', padding: '2px', borderRadius: '4px', border: '1px solid var(--border-color)', alignItems: 'center', flexWrap: 'wrap' }}>
      {[
        { id: 'waveform',    label: '📈 Wave' },
        { id: 'parade',      label: '🚦 Parade' },
        { id: 'vectorscope', label: '🎯 Vector' },
        { id: 'histogram',   label: '📊 Hist' },
      ].map(tab => (
        <button
          key={tab.id}
          onClick={() => setScopeMode(tab.id)}
          style={{
            padding: '2px 6px',
            fontSize: '0.65rem',
            fontWeight: 700,
            borderRadius: '3px',
            border: 'none',
            cursor: 'pointer',
            background: scopeMode === tab.id ? '#38bdf8' : 'transparent',
            color: scopeMode === tab.id ? '#000' : 'var(--text-muted)'
          }}
        >
          {tab.label}
        </button>
      ))}

      {/* Vectorscope Zoom Toggle (1x, 2x, 4x) */}
      {scopeMode === 'vectorscope' && (
        <button
          onClick={() => setScopeZoom(prev => prev === 1 ? 2 : prev === 2 ? 4 : 1)}
          style={{
            marginLeft: '4px',
            padding: '2px 6px',
            fontSize: '0.65rem',
            fontWeight: 800,
            borderRadius: '3px',
            border: '1px solid #38bdf8',
            background: scopeZoom > 1 ? 'rgba(56, 189, 248, 0.25)' : 'transparent',
            color: scopeZoom > 1 ? '#38bdf8' : 'var(--text-muted)',
            cursor: 'pointer'
          }}
          title="Toggle Vectorscope Zoom (1x, 2x, 4x)"
        >
          🔍 {scopeZoom}x
        </button>
      )}

      {/* Expand / Compact (only in docked mode) */}
      {!isFloating && (
        <button
          onClick={() => setIsExpanded(prev => !prev)}
          style={{
            marginLeft: '2px',
            padding: '2px 6px',
            fontSize: '0.65rem',
            fontWeight: 800,
            borderRadius: '3px',
            border: isExpanded ? '1px solid #f59e0b' : '1px solid #334155',
            background: isExpanded ? 'rgba(245, 158, 11, 0.2)' : 'transparent',
            color: isExpanded ? '#fbbf24' : 'var(--text-muted)',
            cursor: 'pointer'
          }}
          title={isExpanded ? 'Switch to Compact Scope (140px)' : 'Expand Scope to Large View (260px)'}
        >
          {isExpanded ? '⤡ Compact' : '⤢ Expand'}
        </button>
      )}

      {/* Pop-out / Dock button */}
      <button
        onClick={() => isFloating ? setIsFloating(false) : openFloat()}
        style={{
          marginLeft: '2px',
          padding: '2px 6px',
          fontSize: '0.65rem',
          fontWeight: 800,
          borderRadius: '3px',
          border: isFloating ? '1px solid #a78bfa' : '1px solid #334155',
          background: isFloating ? 'rgba(167, 139, 250, 0.2)' : 'transparent',
          color: isFloating ? '#a78bfa' : 'var(--text-muted)',
          cursor: 'pointer'
        }}
        title={isFloating ? 'Dock scope back (F)' : 'Pop out as floating window (F)'}
      >
        {isFloating ? '📌 Dock' : '⧉ Float'}
      </button>

      {/* External 2nd Monitor Pop-out Button */}
      <button
        onClick={toggleExternalMonitor}
        style={{
          marginLeft: '2px',
          padding: '2px 6px',
          fontSize: '0.65rem',
          fontWeight: 800,
          borderRadius: '3px',
          border: isExtMonitorOpen ? '1px solid #22c55e' : '1px solid #334155',
          background: isExtMonitorOpen ? 'rgba(34, 197, 94, 0.25)' : 'transparent',
          color: isExtMonitorOpen ? '#22c55e' : 'var(--text-muted)',
          cursor: 'pointer'
        }}
        title="Open Scopes in dedicated window on 2nd / External Monitor"
      >
        {isExtMonitorOpen ? '🖥️ 2nd Screen ON' : '🖥️ 2nd Screen'}
      </button>
    </div>
  );

  const canvasJSX = (
    <canvas
      ref={scopeCanvasRef}
      width={effectiveW}
      height={effectiveH}
      style={{
        width: '100%',
        height: `${effectiveH}px`,
        background: '#06080c',
        borderRadius: '4px',
        border: '1px solid rgba(255,255,255,0.06)',
        display: 'block',
        willChange: 'transform',
        transform: 'translateZ(0)',
        transition: isFloating ? 'none' : 'height 0.2s ease'
      }}
    />
  );

  // ─── Floating window ───
  if (isFloating) {
    return (
      <>
        {/* Docked placeholder (shows label + toolbar only, no canvas) */}
        <div style={{
          background: 'var(--card-bg)',
          padding: '10px 12px',
          borderRadius: '8px',
          border: '1px dashed #334155',
          display: 'flex',
          flexDirection: 'column',
          gap: '8px',
          opacity: 0.6
        }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span style={{ fontSize: '0.7rem', fontWeight: 800, color: '#a78bfa', letterSpacing: '0.08em' }}>
              VIDEO SCOPES ⧉ FLOATING
            </span>
            {toolbarJSX}
          </div>
          <div style={{ textAlign: 'center', color: '#334155', fontSize: '0.68rem', padding: '12px 0', fontStyle: 'italic' }}>
            Scope floating — klik 📌 Dock untuk kembalikan
          </div>
        </div>

        {/* Floating window — rendered via portal-like fixed positioning */}
        <div
          ref={floatWindowRef}
          style={{
            position: 'fixed',
            left: `${floatPos.x}px`,
            top:  `${floatPos.y}px`,
            width: `${floatSize.w + 24}px`,
            zIndex: 99999,
            background: '#0c0f14',
            borderRadius: '10px',
            border: '1px solid #a78bfa',
            boxShadow: '0 8px 40px rgba(0,0,0,0.85), 0 0 0 1px rgba(167,139,250,0.2)',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            userSelect: 'none',
          }}
        >
          {/* Title bar — drag handle */}
          <div
            onMouseDown={onTitleMouseDown}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '6px 10px',
              background: '#161923',
              borderBottom: '1px solid #1e2433',
              cursor: 'grab',
              gap: '8px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ fontSize: '0.65rem', fontWeight: 800, color: '#a78bfa', letterSpacing: '0.1em' }}>⧉ VIDEO SCOPES</span>
              <span style={{ fontSize: '0.6rem', color: '#475569', fontWeight: 600 }}>— {scopeMode.toUpperCase()}</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
              {toolbarJSX}
              <button
                onMouseDown={e => e.stopPropagation()}
                onClick={() => setIsFloating(false)}
                style={{
                  marginLeft: '4px',
                  width: '18px', height: '18px',
                  borderRadius: '50%',
                  border: 'none',
                  background: '#ef4444',
                  color: '#fff',
                  fontSize: '0.6rem',
                  cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  fontWeight: 900,
                  lineHeight: 1,
                  flexShrink: 0,
                }}
                title="Dock scope (ESC)"
              >✕</button>
            </div>
          </div>

          {/* Canvas area */}
          <div style={{ padding: '8px', position: 'relative' }}>
            {canvasJSX}
            {/* Resize grip */}
            <div
              onMouseDown={onResizeMouseDown}
              style={{
                position: 'absolute',
                right: 2,
                bottom: 2,
                width: 16,
                height: 16,
                cursor: 'nwse-resize',
                opacity: 0.5,
                display: 'flex',
                alignItems: 'flex-end',
                justifyContent: 'flex-end',
                fontSize: '12px',
                color: '#a78bfa',
                userSelect: 'none',
              }}
            >⌟</div>
          </div>
        </div>
      </>
    );
  }

  // ─── External 2nd Monitor Mode (Docked placeholder, hides canvas from GUI) ───
  if (isExtMonitorOpen) {
    return (
      <div style={{
        background: 'var(--card-bg)',
        padding: '10px 12px',
        borderRadius: '8px',
        border: '1px dashed rgba(34, 197, 94, 0.4)',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <span style={{ fontSize: '0.7rem', fontWeight: 800, color: '#22c55e', letterSpacing: '0.08em', display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span style={{ display: 'inline-block', width: '7px', height: '7px', borderRadius: '50%', background: '#22c55e', boxShadow: '0 0 6px #22c55e' }}></span>
            VIDEO SCOPES 🖥️ 2ND SCREEN ACTIVE
          </span>
          {toolbarJSX}
        </div>
        <div style={{
          textAlign: 'center',
          color: '#94a3b8',
          fontSize: '0.68rem',
          padding: '10px 8px',
          background: 'rgba(34, 197, 94, 0.05)',
          borderRadius: '6px',
          border: '1px solid rgba(34, 197, 94, 0.15)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '6px'
        }}>
          <span>🖥️ Video Scopes Routed to Secondary Display</span>
        </div>
      </div>
    );
  }

  // ─── Docked (normal) mode ───
  return (
    <div style={{
      background: 'var(--card-bg)',
      padding: '10px 12px',
      borderRadius: '8px',
      border: '1px solid var(--border-color)',
      display: 'flex',
      flexDirection: 'column',
      gap: '8px'
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontSize: '0.7rem', fontWeight: 800, color: '#38bdf8', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
          VIDEO SCOPES
        </span>
        {toolbarJSX}
      </div>
      {canvasJSX}
    </div>
  );
}

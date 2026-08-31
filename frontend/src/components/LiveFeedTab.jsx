import React, { useState, useEffect, useRef } from 'react';
import { 
  Camera, Play, Square, Eye, Sliders, RefreshCw, 
  Folder, Trash2, Check, Download, Layers, Activity, 
  Tv, Sparkles, Shield, AlertCircle, Monitor
} from 'lucide-react';

export default function LiveFeedTab({ 
  projectPath, 
  projectTitle, 
  onNotify, 
  isStudio = true 
}) {
  // ─── Live Feed Connection State ───
  const [devices, setDevices] = useState([]);
  const [inputDevice, setInputDevice] = useState(0);
  const [outputDevice, setOutputDevice] = useState(-1); // -1 = None (Preview only)
  const [displayMode, setDisplayMode] = useState('1080p25');
  const [isLiveActive, setIsLiveActive] = useState(false);
  const [isExtBroadcastOpen, setIsExtBroadcastOpen] = useState(false);
  const [isLoadingDevices, setIsLoadingDevices] = useState(false);

  // ─── Camera & Slate Metadata ───
  const [scene, setScene] = useState('1');
  const [shot, setShot] = useState('1');
  const [take, setTake] = useState('1');
  const [cameraLabel, setCameraLabel] = useState('CAM A');
  const [slateNotes, setSlateNotes] = useState('');
  const [currentTc, setCurrentTc] = useState('00:00:00:00');

  // ─── Color Grading & Look Parameters ───
  const [logFormat, setLogFormat] = useState('sony_slog3');
  const [viewMode, setViewMode] = useState('lut1'); // 'lut1' | 'log' | 'false_color' | 'zebra' | 'mono'
  const [exposure, setExposure] = useState(0.0);
  const [contrast, setContrast] = useState(1.0);
  const [pivot, setPivot] = useState(0.18);
  const [temperature, setTemperature] = useState(0.0);
  const [tint, setTint] = useState(0.0);
  const [highlights, setHighlights] = useState(0.0);
  const [shadows, setShadows] = useState(0.0);
  const [slopeR, setSlopeR] = useState(1.0);
  const [slopeG, setSlopeG] = useState(1.0);
  const [slopeB, setSlopeB] = useState(1.0);
  const [offsetR, setOffsetR] = useState(0.0);
  const [offsetG, setOffsetG] = useState(0.0);
  const [offsetB, setOffsetB] = useState(0.0);
  const [powerR, setPowerR] = useState(1.0);
  const [powerG, setPowerG] = useState(1.0);
  const [powerB, setPowerB] = useState(1.0);
  const [saturation, setSaturation] = useState(1.0);
  const [cdlSubMode, setCdlSubMode] = useState('slope'); // 'slope' | 'offset' | 'power'
  const [customLut, setCustomLut] = useState('');
  const [customLutMix, setCustomLutMix] = useState(1.0);
  const [lutsList, setLutsList] = useState([]);

  // ─── Session Look Bank State ───
  const [sessionLooks, setSessionLooks] = useState([]);
  const [isGrabbingStill, setIsGrabbingStill] = useState(false);
  const [selectedLook, setSelectedLook] = useState(null);

  // ─── Canvas & Preview Refs ───
  const previewCanvasRef = useRef(null);
  const webcamVideoRef = useRef(null);
  const animationFrameRef = useRef(null);
  const broadcastChannelRef = useRef(null);
  const isExtBroadcastOpenRef = useRef(false);
  const deckLinkWsRef = useRef(null);
  const outCanvasRef = useRef(null);
  const lastDeckLinkPushTimeRef = useRef(0);
  const lastExtPushTimeRef = useRef(0);

  useEffect(() => {
    try {
      broadcastChannelRef.current = new BroadcastChannel('loaderflow_live_feed_ext');
    } catch (e) {}
    return () => {
      if (broadcastChannelRef.current) {
        try { broadcastChannelRef.current.close(); } catch (e) {}
      }
    };
  }, []);

  // ─── DeckLink Hardware SDI Out WebSocket Streamer ───
  useEffect(() => {
    if (!outCanvasRef.current) {
      const c = document.createElement('canvas');
      c.width = 1920;
      c.height = 1080;
      outCanvasRef.current = c;
    }
  }, []);

  useEffect(() => {
    if (!isLiveActive || outputDevice < 0) {
      if (deckLinkWsRef.current) {
        try { deckLinkWsRef.current.close(); } catch (e) {}
        deckLinkWsRef.current = null;
      }
      return;
    }

    let ws = null;
    let isDisposed = false;
    const connectDeckLink = () => {
      if (isDisposed || !isLiveActive || outputDevice < 0) return;
      try {
        ws = new WebSocket('ws://127.0.0.1:8000/api/decklink/ws');
        ws.binaryType = 'arraybuffer';
        deckLinkWsRef.current = ws;
        ws.onopen = () => {
          console.log('[LiveFeed] DeckLink Hardware SDI WebSocket Connected');
        };
        ws.onclose = () => {
          deckLinkWsRef.current = null;
          if (!isDisposed && isLiveActive && outputDevice >= 0) {
            setTimeout(connectDeckLink, 1000);
          }
        };
        ws.onerror = () => {
          try { ws.close(); } catch (e) {}
        };
      } catch (e) {
        if (!isDisposed && isLiveActive && outputDevice >= 0) {
          setTimeout(connectDeckLink, 1000);
        }
      }
    };

    connectDeckLink();

    return () => {
      isDisposed = true;
      if (deckLinkWsRef.current) {
        try { deckLinkWsRef.current.close(); } catch (e) {}
        deckLinkWsRef.current = null;
      }
    };
  }, [isLiveActive, outputDevice]);

  // 1. Fetch available DeckLink devices & Webcams / Virtual Dummies on mount
  const fetchDevices = async () => {
    setIsLoadingDevices(true);
    let allDevices = [];

    // Check Browser / System Webcams for Dummy Testing
    if (typeof navigator !== 'undefined' && navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
      try {
        const mediaDevs = await navigator.mediaDevices.enumerateDevices();
        const videoInputs = mediaDevs.filter(d => d.kind === 'videoinput');
        const webcamItems = videoInputs.map((d, idx) => ({
          index: -(idx + 1),
          deviceId: d.deviceId,
          name: d.label ? `📷 ${d.label}` : `📷 Webcam / USB Camera ${idx + 1}`,
          can_input: true,
          is_webcam: true
        }));
        if (webcamItems.length > 0) {
          allDevices = [...webcamItems];
        } else {
          allDevices.push({
            index: -1,
            name: '📷 Built-in Webcam (Virtual Dummy)',
            can_input: true,
            is_webcam: true
          });
        }
      } catch (e) {
        allDevices.push({
          index: -1,
          name: '📷 Built-in Webcam (Virtual Dummy)',
          can_input: true,
          is_webcam: true
        });
      }
    } else {
      allDevices.push({
        index: -1,
        name: '📷 Built-in Webcam (Virtual Dummy)',
        can_input: true,
        is_webcam: true
      });
    }

    // Check DeckLink Hardware SDI Devices
    try {
      const res = await fetch('http://127.0.0.1:8000/api/decklink/devices');
      const data = await res.json();
      if (data.ok && Array.isArray(data.devices)) {
        allDevices = [...allDevices, ...data.devices];
      }
    } catch (e) {
      console.error('[LiveFeed] Failed to query DeckLink devices:', e);
    } finally {
      setDevices(allDevices);
      const firstIn = allDevices.find(d => d.can_input);
      if (firstIn) setInputDevice(firstIn.index);
      setIsLoadingDevices(false);
    }
  };

  const fetchLuts = async () => {
    try {
      const res = await fetch('http://127.0.0.1:8000/api/luts');
      const data = await res.json();
      if (data && Array.isArray(data.luts)) {
        setLutsList(data.luts);
      }
    } catch (e) {}
  };

  const fetchSessionBank = async () => {
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/decklink/live/session_bank?project_path=${encodeURIComponent(projectPath || '')}`);
      const data = await res.json();
      if (data.ok && Array.isArray(data.looks)) {
        setSessionLooks(data.looks);
      }
    } catch (e) {}
  };

  useEffect(() => {
    fetchDevices();
    fetchLuts();
    fetchSessionBank();
  }, [projectPath]);

  // 2. Real-time Canvas Render Loop (Webcam Stream + Grade Shaders or Synthetic Cinema Standby)
  useEffect(() => {
    const canvas = previewCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');

    let t = 0;
    const render = () => {
      t += 0.03;
      const w = canvas.width;
      const h = canvas.height;

      if (!isLiveActive) {
        // Standby Screen
        ctx.fillStyle = '#0a0d12';
        ctx.fillRect(0, 0, w, h);

        // Subtle cinema grid
        ctx.strokeStyle = 'rgba(255,255,255,0.03)';
        ctx.lineWidth = 1;
        for (let x = 0; x < w; x += 40) {
          ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
        }
        for (let y = 0; y < h; y += 40) {
          ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
        }

        ctx.fillStyle = '#4b5563';
        ctx.font = '600 16px Inter, sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText('🔴 LIVE FEED STANDBY', w / 2, h / 2 - 10);
        ctx.font = '12px Inter, sans-serif';
        ctx.fillStyle = '#374151';
        ctx.fillText('Select SDI In or Webcam Dummy & Press "START LIVE FEED" to monitor', w / 2, h / 2 + 15);
      } else {
        const videoEl = webcamVideoRef.current;
        const hasActiveWebcam = videoEl && videoEl.srcObject && (videoEl.readyState >= 1 || videoEl.videoWidth > 0);

        if (hasActiveWebcam && videoEl.videoWidth > 0) {
          ctx.save();
          const expMult = Math.pow(2, exposure);
          const tempShift = temperature * 25;
          let filterStr = `brightness(${expMult * slopeR}) contrast(${contrast}) saturate(${saturation})`;
          if (tempShift !== 0) filterStr += ` hue-rotate(${tempShift}deg)`;
          if (viewMode === 'mono') filterStr += ' grayscale(100%)';
          
          try {
            ctx.filter = filterStr;
          } catch(e) {
            ctx.filter = 'none';
          }

          const vW = videoEl.videoWidth || 1280;
          const vH = videoEl.videoHeight || 720;
          const hRatio = w / vW;
          const vRatio = h / vH;
          const ratio = Math.min(hRatio, vRatio);
          const centerShiftX = (w - vW * ratio) / 2;
          const centerShiftY = (h - vH * ratio) / 2;

          ctx.fillStyle = '#000000';
          ctx.fillRect(0, 0, w, h);
          ctx.drawImage(videoEl, 0, 0, vW, vH, centerShiftX, centerShiftY, vW * ratio, vH * ratio);
          ctx.restore();
        } else {
          // Active Live Feed Simulation / Rendering with CDL Math
          const grad = ctx.createLinearGradient(0, 0, w, h);
          const expMult = Math.pow(2, exposure);
          const rVal = Math.min(255, Math.max(0, (30 * expMult * slopeR + offsetR * 255) | 0));
          const gVal = Math.min(255, Math.max(0, (50 * expMult * slopeG + offsetG * 255) | 0));
          const bVal = Math.min(255, Math.max(0, (80 * expMult * slopeB + offsetB * 255) | 0));

          grad.addColorStop(0, `rgb(${rVal}, ${gVal}, ${bVal})`);
          grad.addColorStop(1, '#0c1017');
          ctx.fillStyle = grad;
          ctx.fillRect(0, 0, w, h);

          // Animate dynamic waveform waves in center
          ctx.strokeStyle = `rgba(232, 106, 37, ${Math.min(1.0, 0.4 * contrast)})`;
          ctx.lineWidth = 2;
          ctx.beginPath();
          for (let x = 0; x < w; x += 10) {
            const y = h / 2 + Math.sin(x * 0.02 + t) * 40 * saturation + Math.cos(x * 0.01 + t * 0.5) * 20;
            if (x === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
          }
          ctx.stroke();
        }

        // Crosshairs & Safe Area
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.15)';
        ctx.lineWidth = 1;
        // 90% Action Safe
        ctx.strokeRect(w * 0.05, h * 0.05, w * 0.9, h * 0.9);
        // Center cross
        ctx.beginPath();
        ctx.moveTo(w / 2 - 15, h / 2); ctx.lineTo(w / 2 + 15, h / 2);
        ctx.moveTo(w / 2, h / 2 - 15); ctx.lineTo(w / 2, h / 2 + 15);
        ctx.stroke();

        // OSD Overlays
        ctx.fillStyle = 'rgba(0, 0, 0, 0.6)';
        ctx.fillRect(16, 16, 260, 48);
        ctx.fillStyle = '#22c55e';
        ctx.beginPath(); ctx.arc(32, 40, 5, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#f3f4f6';
        ctx.font = '700 14px "JetBrains Mono", monospace';
        ctx.textAlign = 'left';
        ctx.fillText(`${hasActiveWebcam ? 'LIVE WEBCAM' : 'LIVE SDI'} • ${cameraLabel}`, 45, 36);
        ctx.font = '11px "JetBrains Mono", monospace';
        ctx.fillStyle = '#9ca3af';
        ctx.fillText(`SC ${scene} | SH ${shot} | TK ${take}`, 45, 52);

        // Top Right: Look Badge
        ctx.fillStyle = 'rgba(0, 0, 0, 0.6)';
        ctx.fillRect(w - 200, 16, 184, 48);
        ctx.fillStyle = '#e86a25';
        ctx.font = '700 12px Inter, sans-serif';
        ctx.textAlign = 'right';
        ctx.fillText(customLut ? `LUT: ${customLut.slice(0, 16)}` : 'LOOK: CLEAN REC.709', w - 28, 36);
        ctx.font = '10px Inter, sans-serif';
        const now = performance.now();

        // ── Broadcast to Secondary External Monitor Window (Throttled to 15 FPS to prevent memory spike) ──
        if (isLiveActive && isExtBroadcastOpenRef.current && broadcastChannelRef.current) {
          if (now - lastExtPushTimeRef.current >= 66) { // ~15 FPS
            lastExtPushTimeRef.current = now;
            try {
              broadcastChannelRef.current.postMessage({
                type: 'LIVE_FRAME',
                image: canvas.toDataURL('image/jpeg', 0.6),
                hud: {
                  camera: cameraLabel,
                  scene,
                  shot,
                  take,
                  look: customLut ? `LUT: ${customLut.split(/[\\/]/).pop().slice(0, 16)}` : 'LOOK: CLEAN REC.709',
                  cst: `CST: ${logFormat.toUpperCase()}`
                }
              });
            } catch (e) {}
          }
        }

        // ── Push Raw 1920x1080 Graded Frame to DeckLink SDI Hardware Output via WebSocket (Zero Latency / No Backlog) ──
        if (isLiveActive && outputDevice >= 0 && deckLinkWsRef.current && deckLinkWsRef.current.readyState === WebSocket.OPEN && deckLinkWsRef.current.bufferedAmount === 0) {
          if (now - lastDeckLinkPushTimeRef.current >= 40) { // ~25 FPS
            lastDeckLinkPushTimeRef.current = now;
            try {
              const outCanvas = outCanvasRef.current;
              if (outCanvas) {
                const outCtx = outCanvas.getContext('2d', { willReadFrequently: true });
                // Vertically invert so the raw buffer matches standard bottom-up raster expected by DeckLink engine
                outCtx.save();
                outCtx.translate(0, 1080);
                outCtx.scale(1, -1);
                outCtx.drawImage(canvas, 0, 0, 1920, 1080);
                outCtx.restore();

                const imgData = outCtx.getImageData(0, 0, 1920, 1080);
                const u32 = new Uint32Array(imgData.data.buffer);
                // Fast in-place RGBA -> BGRA byte swap for DeckLink Hardware (bmdFormat8BitBGRA)
                for (let i = 0; i < u32.length; i++) {
                  const px = u32[i];
                  u32[i] = (px & 0xFF00FF00) | ((px & 0x00FF0000) >> 16) | ((px & 0x000000FF) << 16);
                }
                deckLinkWsRef.current.send(u32.buffer);
              }
            } catch (e) {}
          }
        }
      }

      animationFrameRef.current = requestAnimationFrame(render);
    };

    animationFrameRef.current = requestAnimationFrame(render);
    return () => {
      if (animationFrameRef.current) cancelAnimationFrame(animationFrameRef.current);
    };
  }, [isLiveActive, outputDevice, scene, shot, take, cameraLabel, exposure, contrast, slopeR, slopeG, slopeB, offsetR, offsetG, offsetB, powerR, powerG, powerB, saturation, temperature, tint, customLut, customLutMix, logFormat, viewMode]);

  // 3. Real-time UDP IPC Sync when color parameters change
  useEffect(() => {
    if (!isLiveActive) return;
    const sendGrade = async () => {
      try {
        await fetch('http://127.0.0.1:8000/api/decklink/update_grade', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            view_mode: viewMode,
            exposure,
            contrast,
            pivot,
            temperature,
            tint,
            highlights,
            shadows,
            slope_r: slopeR,
            slope_g: slopeG,
            slope_b: slopeB,
            offset_r: offsetR,
            offset_g: offsetG,
            offset_b: offsetB,
            power_r: powerR,
            power_g: powerG,
            power_b: powerB,
            saturation,
            lut_path: customLut,
            lut_mix: customLutMix,
            log_format: logFormat
          })
        });
      } catch (e) {}
    };
    sendGrade();
  }, [isLiveActive, viewMode, exposure, contrast, pivot, temperature, tint, highlights, shadows, slopeR, slopeG, slopeB, offsetR, offsetG, offsetB, powerR, powerG, powerB, saturation, customLut, customLutMix, logFormat]);

  // 4. Start / Stop Live Feed Handlers
  const handleToggleLiveFeed = async () => {
    if (isLiveActive) {
      if (webcamVideoRef.current && webcamVideoRef.current.srcObject) {
        try {
          const tracks = webcamVideoRef.current.srcObject.getTracks();
          tracks.forEach(track => track.stop());
          webcamVideoRef.current.srcObject = null;
        } catch (e) {}
      }
      try {
        await fetch('http://127.0.0.1:8000/api/decklink/live/stop', { method: 'POST' });
      } catch (e) {}
      setIsLiveActive(false);
      if (onNotify) onNotify('Live Feed stopped.', 'info');
    } else {
      const selectedDev = devices.find(d => d.index === inputDevice);
      if (selectedDev?.is_webcam || inputDevice < 0) {
        try {
          const constraints = {
            video: selectedDev?.deviceId ? { deviceId: { exact: selectedDev.deviceId } } : true,
            audio: false
          };
          const stream = await navigator.mediaDevices.getUserMedia(constraints);
          if (webcamVideoRef.current) {
            webcamVideoRef.current.srcObject = stream;
            webcamVideoRef.current.onloadedmetadata = () => {
              webcamVideoRef.current.play().catch(() => {});
            };
            try {
              await webcamVideoRef.current.play();
            } catch (e) {}
          }
          setIsLiveActive(true);

          // If DeckLink SDI Out is selected, launch backend DeckLink SDI output engine
          if (outputDevice >= 0) {
            try {
              await fetch('http://127.0.0.1:8000/api/decklink/live/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  input_device_index: inputDevice,
                  output_device_index: outputDevice,
                  display_mode: displayMode,
                  log_format: logFormat,
                  view_mode: viewMode,
                  custom_lut_path: customLut,
                  custom_lut_mix: customLutMix
                })
              });
              if (onNotify) onNotify(`Live Webcam Active & Outputting to DeckLink SDI #${outputDevice}`, 'success');
            } catch (e) {
              if (onNotify) onNotify(`Live Webcam Active (DeckLink SDI output initializing...)`, 'info');
            }
          } else {
            if (onNotify) onNotify(`Live Webcam Test Feed Active (${selectedDev?.name || 'Webcam'})`, 'success');
          }
        } catch (err) {
          console.error('[Webcam] Access error:', err);
          if (onNotify) onNotify('Webcam access error: ' + (err.message || 'Permission denied'), 'error');
        }
      } else {
        try {
          const res = await fetch('http://127.0.0.1:8000/api/decklink/live/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              input_device_index: inputDevice,
              output_device_index: outputDevice,
              display_mode: displayMode,
              log_format: logFormat,
              view_mode: viewMode,
              custom_lut_path: customLut,
              custom_lut_mix: customLutMix
            })
          });
          const data = await res.json();
          if (data.ok) {
            setIsLiveActive(true);
            if (onNotify) onNotify(`Live SDI Feed Active on ${displayMode}`, 'success');
          } else {
            if (onNotify) onNotify(data.error || 'Failed to start Live Feed', 'error');
          }
        } catch (e) {
          if (onNotify) onNotify('Failed to communicate with DeckLink engine', 'error');
        }
      }
    }
  };

  // 4b. Toggle External Monitor Window (Secondary Screen)
  const handleToggleExtBroadcast = () => {
    if (isExtBroadcastOpen) {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.close_live_broadcast_monitor) {
        window.pywebview.api.close_live_broadcast_monitor();
      }
      setIsExtBroadcastOpen(false);
      isExtBroadcastOpenRef.current = false;
      if (onNotify) onNotify('External Monitor closed', 'info');
    } else {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.open_live_broadcast_monitor) {
        window.pywebview.api.open_live_broadcast_monitor();
      } else {
        window.open('/?live_monitor=true', '_blank', 'width=1920,height=1080');
      }
      setIsExtBroadcastOpen(true);
      isExtBroadcastOpenRef.current = true;
      if (onNotify) onNotify('External Monitor opened (Press ESC or click ✕ to close)', 'success');
    }
  };

  // 5. Grab Still & Save Look to Session Bank
  const handleGrabStill = async () => {
    setIsGrabbingStill(true);
    try {
      const canvas = previewCanvasRef.current;
      const b64 = canvas ? canvas.toDataURL('image/jpeg', 0.95) : null;

      const res = await fetch('http://127.0.0.1:8000/api/decklink/live/grab_still', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_path: projectPath,
          scene,
          shot,
          take,
          camera_label: cameraLabel,
          notes: slateNotes,
          exposure,
          contrast,
          pivot,
          temperature,
          tint,
          highlights,
          shadows,
          slope_r: slopeR,
          slope_g: slopeG,
          slope_b: slopeB,
          offset_r: offsetR,
          offset_g: offsetG,
          offset_b: offsetB,
          power_r: powerR,
          power_g: powerG,
          power_b: powerB,
          saturation,
          lut_name: customLut ? customLut.split(/[\\/]/).pop() : '',
          lut_path: customLut,
          lut_mix: customLutMix,
          log_format: logFormat,
          image_base64: b64
        })
      });
      const data = await res.json();
      if (data.ok) {
        if (onNotify) onNotify(`Saved Look: SC ${scene} / SH ${shot} / TK ${take}`, 'success');
        // Increment take automatically
        const nextTake = parseInt(take, 10);
        if (!isNaN(nextTake)) setTake(String(nextTake + 1));
        fetchSessionBank();
      } else {
        if (onNotify) onNotify(data.error || 'Failed to save look', 'error');
      }
    } catch (e) {
      if (onNotify) onNotify('Error saving look snapshot', 'error');
    } finally {
      setIsGrabbingStill(false);
    }
  };

  // 6. Recall Look from Session Bank
  const handleRecallLook = (look) => {
    if (!look || !look.cdl) return;
    const c = look.cdl;
    setExposure(c.exposure ?? 0.0);
    setContrast(c.contrast ?? 1.0);
    setPivot(c.pivot ?? 0.18);
    setTemperature(c.temperature ?? 0.0);
    setTint(c.tint ?? 0.0);
    setHighlights(c.highlights ?? 0.0);
    setShadows(c.shadows ?? 0.0);
    setSlopeR(c.slope_r ?? 1.0);
    setSlopeG(c.slope_g ?? 1.0);
    setSlopeB(c.slope_b ?? 1.0);
    setOffsetR(c.offset_r ?? 0.0);
    setOffsetG(c.offset_g ?? 0.0);
    setOffsetB(c.offset_b ?? 0.0);
    setPowerR(c.power_r ?? 1.0);
    setPowerG(c.power_g ?? 1.0);
    setPowerB(c.power_b ?? 1.0);
    setSaturation(c.saturation ?? 1.0);
    if (look.lut_path) setCustomLut(look.lut_path);
    if (look.lut_mix !== undefined) setCustomLutMix(look.lut_mix);
    if (look.log_format) setLogFormat(look.log_format);
    if (onNotify) onNotify(`Recalled look for SC ${look.scene} / SH ${look.shot} / TK ${look.take}`, 'info');
  };

  // 7. Delete Look from Session Bank
  const handleDeleteLook = async (lookId) => {
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/decklink/live/session_bank/${lookId}?project_path=${encodeURIComponent(projectPath || '')}`, {
        method: 'DELETE'
      });
      const data = await res.json();
      if (data.ok) {
        setSessionLooks(prev => prev.filter(l => l.id !== lookId));
        if (onNotify) onNotify('Look removed from session bank', 'info');
      }
    } catch (e) {}
  };

  // 8. Reset Color Grading to Unity
  const handleResetGrade = () => {
    setExposure(0.0);
    setContrast(1.0);
    setPivot(0.18);
    setTemperature(0.0);
    setTint(0.0);
    setHighlights(0.0);
    setShadows(0.0);
    setSlopeR(1.0); setSlopeG(1.0); setSlopeB(1.0);
    setOffsetR(0.0); setOffsetG(0.0); setOffsetB(0.0);
    setPowerR(1.0); setPowerG(1.0); setPowerB(1.0);
    setSaturation(1.0);
    setCustomLut('');
    setCustomLutMix(1.0);
  };

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', width: '100%', height: '100%', minHeight: 0, overflow: 'hidden', background: '#080a0e', color: '#f3f4f6', userSelect: 'none' }}>
      
      {/* ─── Top Control Bar: Header matching QuickCDLModal ─── */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '0 1rem',
        height: '46px',
        background: '#0e1218',
        borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
        gap: '0.75rem',
        flexShrink: 0,
        zIndex: 10
      }}>
        
        {/* Left: Badge & Live Indicator */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
          <div style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '5px',
            height: '26px',
            padding: '0 8px',
            borderRadius: '4px',
            background: 'rgba(232, 106, 37, 0.12)',
            border: '1px solid rgba(232, 106, 37, 0.3)',
            color: '#f97316',
            fontSize: '0.7rem',
            fontWeight: 700,
            letterSpacing: '0.4px'
          }}>
            <span>🎨</span>
            <span>LIVE COLOR INSPECTOR</span>
          </div>
        </div>

        {/* Center: View Switcher Tabs (Segmented Monitor Controller) */}
        <div style={{
          display: 'inline-flex',
          background: '#07090c',
          padding: '2px',
          borderRadius: '6px',
          border: '1px solid rgba(255, 255, 255, 0.1)',
          gap: '2px',
          alignItems: 'center',
          height: '28px'
        }}>
          {[
            { id: 'lut1', label: 'LUT 1', key: '1' },
            { id: 'log', label: 'LOG', key: '2' },
            { id: 'false_color', label: 'FALSE COLOR', key: '3' },
            { id: 'zebra', label: 'ZEBRA', key: '4' },
            { id: 'blue_only', label: 'BLUE ONLY', key: '5' },
            { id: 'mono', label: 'MONO', key: '6' }
          ].map(tab => {
            const isActive = viewMode === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setViewMode(tab.id)}
                style={{
                  height: '24px',
                  padding: '0 8px',
                  fontSize: '0.7rem',
                  fontWeight: isActive ? 700 : 500,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: isActive ? 'rgba(255, 255, 255, 0.12)' : 'transparent',
                  color: isActive ? '#ffffff' : '#64748b',
                  boxShadow: isActive ? '0 1px 2px rgba(0, 0, 0, 0.4)' : 'none',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '3px',
                  transition: 'all 0.12s ease'
                }}
              >
                <span>{tab.label}</span>
                <span style={{ fontSize: '0.6rem', opacity: isActive ? 0.8 : 0.4 }}>[{tab.key}]</span>
              </button>
            );
          })}
        </div>

        {/* Right: SDI IN / OUT, External Monitor & Start Live */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          
          {/* SDI IN */}
          <div style={{
            display: 'inline-flex',
            alignItems: 'center',
            height: '28px',
            gap: '4px',
            background: '#07090c',
            padding: '2px 6px',
            borderRadius: '6px',
            border: '1px solid rgba(255, 255, 255, 0.08)'
          }}>
            <span style={{ fontSize: '0.65rem', fontWeight: 700, color: '#94a3b8' }}>IN:</span>
            <select
              value={inputDevice}
              onChange={e => setInputDevice(Number(e.target.value))}
              disabled={isLiveActive}
              style={{
                height: '22px',
                fontSize: '0.68rem',
                padding: '0 6px',
                background: '#14171d',
                color: '#cbd5e1',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '3px',
                cursor: isLiveActive ? 'not-allowed' : 'pointer'
              }}
              title="Select Input Video Source (Webcam Dummy or DeckLink SDI In)"
            >
              {devices.filter(d => d.can_input).length > 0 ? (
                devices.filter(d => d.can_input).map(d => (
                  <option key={d.index} value={d.index}>
                    {d.is_webcam || d.index < 0 ? d.name : `DeckLink #${d.index}: ${d.name}`}
                  </option>
                ))
              ) : (
                <option value={0}>DeckLink Port 1 (SDI In)</option>
              )}
            </select>
          </div>

          {/* SDI OUT & MODE */}
          <div style={{
            display: 'inline-flex',
            alignItems: 'center',
            height: '28px',
            gap: '4px',
            background: '#07090c',
            padding: '2px 6px',
            borderRadius: '6px',
            border: outputDevice >= 0 ? '1px solid rgba(34, 197, 94, 0.4)' : '1px solid rgba(255, 255, 255, 0.08)'
          }}>
            <span style={{ fontSize: '0.65rem', fontWeight: 700, color: outputDevice >= 0 ? '#22c55e' : '#94a3b8' }}>OUT:</span>
            <select
              value={outputDevice}
              onChange={e => setOutputDevice(Number(e.target.value))}
              disabled={isLiveActive}
              style={{
                height: '22px',
                fontSize: '0.68rem',
                padding: '0 6px',
                background: '#14171d',
                color: '#cbd5e1',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '3px',
                cursor: isLiveActive ? 'not-allowed' : 'pointer'
              }}
              title="Select Blackmagic DeckLink SDI Out Port"
            >
              <option value={-1}>Preview Only (No SDI)</option>
              {devices.filter(d => d.can_output).map(d => (
                <option key={d.index} value={d.index}>DeckLink #{d.index}: {d.name}</option>
              ))}
            </select>

            <select
              value={displayMode}
              onChange={e => setDisplayMode(e.target.value)}
              disabled={isLiveActive}
              style={{
                height: '22px',
                fontSize: '0.68rem',
                padding: '0 6px',
                background: '#14171d',
                color: '#cbd5e1',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                borderRadius: '3px',
                cursor: isLiveActive ? 'not-allowed' : 'pointer'
              }}
              title="Select SDI Broadcast Resolution & Framerate"
            >
              <option value="1080p2398">1080p 23.98</option>
              <option value="1080p24">1080p 24</option>
              <option value="1080p25">1080p 25</option>
              <option value="1080p2997">1080p 29.97</option>
              <option value="1080p30">1080p 30</option>
              <option value="1080p50">1080p 50</option>
              <option value="1080p60">1080p 60</option>
            </select>
          </div>

          {/* EXTERNAL MONITOR */}
          <button
            onClick={handleToggleExtBroadcast}
            style={{
              height: '28px',
              padding: '0 10px',
              fontSize: '0.7rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: isExtBroadcastOpen ? '1px solid #38bdf8' : '1px solid rgba(255, 255, 255, 0.1)',
              background: isExtBroadcastOpen ? 'rgba(56, 189, 248, 0.15)' : '#07090c',
              color: isExtBroadcastOpen ? '#38bdf8' : '#94a3b8',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              transition: 'all 0.12s'
            }}
            title="Open Clean Fullscreen Live Feed on Secondary Computer Display (HDMI/DisplayPort)"
          >
            <Monitor size={13} />
            <span>{isExtBroadcastOpen ? 'EXT ACTIVE' : 'EXTERNAL MONITOR'}</span>
          </button>

          {/* START / STOP LIVE FEED */}
          <button
            onClick={handleToggleLiveFeed}
            style={{
              height: '28px',
              padding: '0 12px',
              fontSize: '0.72rem',
              fontWeight: 800,
              borderRadius: '6px',
              border: 'none',
              cursor: 'pointer',
              background: isLiveActive ? '#ef4444' : '#22c55e',
              color: '#ffffff',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              boxShadow: isLiveActive ? '0 0 10px rgba(239, 68, 68, 0.4)' : '0 0 10px rgba(34, 197, 94, 0.3)',
              transition: 'all 0.15s'
            }}
          >
            {isLiveActive ? <Square size={12} fill="#fff" /> : <Play size={12} fill="#fff" />}
            <span>{isLiveActive ? 'STOP LIVE FEED' : 'START LIVE FEED'}</span>
          </button>

        </div>

      </div>

      {/* ─── Slate Sub-Toolbar ─── */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '0 1.25rem',
        height: '32px',
        background: '#0a0d12',
        borderBottom: '1px solid rgba(255, 255, 255, 0.06)',
        flexShrink: 0
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{ fontSize: '0.65rem', fontWeight: 800, color: 'var(--accent)', letterSpacing: '0.5px' }}>SLATE:</span>
          
          <input 
            type="text" 
            value={cameraLabel} 
            onChange={e => setCameraLabel(e.target.value)}
            placeholder="CAM A"
            style={{ width: '60px', height: '20px', background: '#14171d', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', padding: '0 4px', fontSize: '0.7rem', fontWeight: 700, borderRadius: '3px', textAlign: 'center' }}
          />

          <span style={{ fontSize: '0.65rem', color: '#64748b' }}>SC</span>
          <input 
            type="text" 
            value={scene} 
            onChange={e => setScene(e.target.value)}
            style={{ width: '40px', height: '20px', background: '#14171d', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', padding: '0 4px', fontSize: '0.7rem', fontWeight: 700, borderRadius: '3px', textAlign: 'center' }}
          />

          <span style={{ fontSize: '0.65rem', color: '#64748b' }}>SH</span>
          <input 
            type="text" 
            value={shot} 
            onChange={e => setShot(e.target.value)}
            style={{ width: '40px', height: '20px', background: '#14171d', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', padding: '0 4px', fontSize: '0.7rem', fontWeight: 700, borderRadius: '3px', textAlign: 'center' }}
          />

          <span style={{ fontSize: '0.65rem', color: '#64748b' }}>TK</span>
          <input 
            type="text" 
            value={take} 
            onChange={e => setTake(e.target.value)}
            style={{ width: '40px', height: '20px', background: '#14171d', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', padding: '0 4px', fontSize: '0.7rem', fontWeight: 700, borderRadius: '3px', textAlign: 'center' }}
          />
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{ fontSize: '0.68rem', fontFamily: 'monospace', color: isLiveActive ? '#22c55e' : '#64748b' }}>
            {isLiveActive ? `● LIVE [${displayMode}]` : '○ STANDBY'}
          </span>
        </div>
      </div>

      {/* ─── Main Workspace Area: Preview Canvas + Color Inspector ─── */}
      <div style={{ flex: 1, display: 'flex', minHeight: 0, overflow: 'hidden' }}>
        
        {/* Left / Center: Live Viewport Canvas */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', padding: '0.75rem', background: '#080a0e', position: 'relative', minWidth: 0 }}>
          
          <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', position: 'relative', background: '#000', borderRadius: '6px', overflow: 'hidden', border: '1px solid rgba(255, 255, 255, 0.08)' }}>
            <canvas 
              ref={previewCanvasRef} 
              width={960} 
              height={540} 
              style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }}
            />
            <video 
              ref={webcamVideoRef} 
              autoPlay 
              playsInline 
              muted 
              style={{ position: 'absolute', top: -9999, left: -9999, width: '320px', height: '240px', opacity: 0, pointerEvents: 'none' }} 
            />
          </div>

        </div>

        {/* Right Panel: Live Color Grading Suite (Matching QuickCDLModal) ─── */}
        <div style={{ width: '360px', display: 'flex', flexDirection: 'column', background: '#0c0f14', borderLeft: '1px solid rgba(255, 255, 255, 0.08)', overflowY: 'auto', flexShrink: 0 }}>
          
          <div style={{ padding: '0.65rem 1rem', borderBottom: '1px solid rgba(255, 255, 255, 0.08)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: '#0e1218' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <Sliders size={14} color="var(--accent)" />
              <span style={{ fontWeight: 800, fontSize: '0.75rem', letterSpacing: '0.5px' }}>LIVE LOOK & CDL ENGINE</span>
            </div>
            <button 
              onClick={handleResetGrade}
              style={{ background: 'transparent', border: 'none', color: '#94a3b8', fontSize: '0.68rem', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '3px' }}
            >
              <RefreshCw size={10} /> Reset
            </button>
          </div>

          <div style={{ padding: '0.85rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
            
            {/* 1. Camera CST Selector */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
              <label style={{ fontSize: '0.68rem', fontWeight: 700, color: '#94a3b8' }}>CAMERA LOG COLORSPACE (CST)</label>
              <select 
                value={logFormat} 
                onChange={e => setLogFormat(e.target.value)}
                style={{ background: '#14171d', color: '#cbd5e1', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '4px', padding: '3px 8px', fontSize: '0.72rem', fontWeight: 600 }}
              >
                <option value="arri_logc4">ARRI ALEXA 35 (LogC4)</option>
                <option value="arri_logc3">ARRI ALEXA Mini / LF (LogC3)</option>
                <option value="sony_slog3">Sony FX9 / FX6 / Venice (S-Log3)</option>
                <option value="red_log3g10">RED V-Raptor / Monstro (Log3G10)</option>
                <option value="bmd_gen5">Blackmagic Design Film (Gen 5)</option>
                <option value="canon_clog2">Canon Cinema (C-Log2)</option>
                <option value="canon_clog3">Canon Cinema (C-Log3)</option>
              </select>
            </div>

            {/* 2. 3D LUT Look (.cube) */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <label style={{ fontSize: '0.68rem', fontWeight: 700, color: '#94a3b8' }}>3D LUT LOOK (.CUBE)</label>
                <button onClick={fetchLuts} style={{ background: 'transparent', border: 'none', color: '#94a3b8', fontSize: '0.62rem', cursor: 'pointer' }}>🔄 Rescan</button>
              </div>
              <select 
                value={customLut} 
                onChange={e => setCustomLut(e.target.value)}
                style={{ background: '#14171d', color: '#cbd5e1', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '4px', padding: '3px 8px', fontSize: '0.72rem', fontWeight: 600 }}
              >
                <option value="">Clean Rec.709 Baseline (No Artistic LUT)</option>
                {lutsList.map((lut, idx) => (
                  <option key={idx} value={lut.path || lut.name}>{lut.name}</option>
                ))}
              </select>
              {customLut && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '2px' }}>
                  <span style={{ fontSize: '0.62rem', color: '#94a3b8', width: '45px' }}>Mix: {(customLutMix * 100).toFixed(0)}%</span>
                  <input 
                    type="range" min="0" max="1" step="0.05" 
                    value={customLutMix} 
                    onChange={e => setCustomLutMix(parseFloat(e.target.value))}
                    style={{ flex: 1 }}
                  />
                </div>
              )}
            </div>

            {/* 3. Exposure & Contrast */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', background: 'rgba(0,0,0,0.3)', padding: '6px 8px', borderRadius: '5px', border: '1px solid rgba(255,255,255,0.04)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#fb923c' }}>Exposure (EV Stops)</span>
                <span style={{ fontSize: '0.68rem', fontFamily: 'monospace', color: '#f3f4f6' }}>{exposure > 0 ? `+${exposure.toFixed(2)}` : exposure.toFixed(2)} EV</span>
              </div>
              <input 
                type="range" min="-4" max="4" step="0.05" 
                value={exposure} 
                onChange={e => setExposure(parseFloat(e.target.value))}
              />

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '3px' }}>
                <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#94a3b8' }}>Contrast</span>
                <span style={{ fontSize: '0.68rem', fontFamily: 'monospace', color: '#f3f4f6' }}>{contrast.toFixed(2)}</span>
              </div>
              <input 
                type="range" min="0.5" max="2.0" step="0.02" 
                value={contrast} 
                onChange={e => setContrast(parseFloat(e.target.value))}
              />

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '3px' }}>
                <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#94a3b8' }}>Saturation</span>
                <span style={{ fontSize: '0.68rem', fontFamily: 'monospace', color: '#f3f4f6' }}>{saturation.toFixed(2)}</span>
              </div>
              <input 
                type="range" min="0.0" max="2.0" step="0.02" 
                value={saturation} 
                onChange={e => setSaturation(parseFloat(e.target.value))}
              />
            </div>

            {/* 4. White Balance: Temp & Tint */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', background: 'rgba(0,0,0,0.3)', padding: '6px 8px', borderRadius: '5px', border: '1px solid rgba(255,255,255,0.04)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#94a3b8' }}>Temperature</span>
                <span style={{ fontSize: '0.68rem', fontFamily: 'monospace', color: '#f3f4f6' }}>{temperature > 0 ? `+${temperature.toFixed(2)}` : temperature.toFixed(2)}</span>
              </div>
              <input 
                type="range" min="-1.0" max="1.0" step="0.02" 
                value={temperature} 
                onChange={e => setTemperature(parseFloat(e.target.value))}
              />

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '3px' }}>
                <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#94a3b8' }}>Tint</span>
                <span style={{ fontSize: '0.68rem', fontFamily: 'monospace', color: '#f3f4f6' }}>{tint > 0 ? `+${tint.toFixed(2)}` : tint.toFixed(2)}</span>
              </div>
              <input 
                type="range" min="-1.0" max="1.0" step="0.02" 
                value={tint} 
                onChange={e => setTint(parseFloat(e.target.value))}
              />
            </div>

            {/* 5. ASC CDL (Slope, Offset, Power) */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', background: 'rgba(0,0,0,0.3)', padding: '6px 8px', borderRadius: '5px', border: '1px solid rgba(255,255,255,0.04)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2px' }}>
                <span style={{ fontSize: '0.68rem', fontWeight: 700, color: '#fb923c' }}>ASC CDL (SOP)</span>
                <div style={{ display: 'flex', gap: '2px' }}>
                  {['slope', 'offset', 'power'].map(m => (
                    <button
                      key={m}
                      onClick={() => setCdlSubMode(m)}
                      style={{
                        padding: '1px 5px',
                        fontSize: '0.6rem',
                        fontWeight: 700,
                        textTransform: 'uppercase',
                        borderRadius: '3px',
                        border: 'none',
                        cursor: 'pointer',
                        background: cdlSubMode === m ? 'var(--accent)' : 'rgba(255,255,255,0.08)',
                        color: cdlSubMode === m ? '#000' : '#94a3b8'
                      }}
                    >
                      {m}
                    </button>
                  ))}
                </div>
              </div>

              {cdlSubMode === 'slope' && (
                <>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#ef4444' }}>Slope R:</span>
                    <input type="range" min="0" max="2" step="0.02" value={slopeR} onChange={e => setSlopeR(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{slopeR.toFixed(2)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#22c55e' }}>Slope G:</span>
                    <input type="range" min="0" max="2" step="0.02" value={slopeG} onChange={e => setSlopeG(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{slopeG.toFixed(2)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#3b82f6' }}>Slope B:</span>
                    <input type="range" min="0" max="2" step="0.02" value={slopeB} onChange={e => setSlopeB(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{slopeB.toFixed(2)}</span>
                  </div>
                </>
              )}

              {cdlSubMode === 'offset' && (
                <>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#ef4444' }}>Offset R:</span>
                    <input type="range" min="-0.5" max="0.5" step="0.01" value={offsetR} onChange={e => setOffsetR(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{offsetR > 0 ? `+${offsetR.toFixed(2)}` : offsetR.toFixed(2)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#22c55e' }}>Offset G:</span>
                    <input type="range" min="-0.5" max="0.5" step="0.01" value={offsetG} onChange={e => setOffsetG(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{offsetG > 0 ? `+${offsetG.toFixed(2)}` : offsetG.toFixed(2)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#3b82f6' }}>Offset B:</span>
                    <input type="range" min="-0.5" max="0.5" step="0.01" value={offsetB} onChange={e => setOffsetB(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{offsetB > 0 ? `+${offsetB.toFixed(2)}` : offsetB.toFixed(2)}</span>
                  </div>
                </>
              )}

              {cdlSubMode === 'power' && (
                <>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#ef4444' }}>Power R:</span>
                    <input type="range" min="0.2" max="2.0" step="0.02" value={powerR} onChange={e => setPowerR(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{powerR.toFixed(2)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#22c55e' }}>Power G:</span>
                    <input type="range" min="0.2" max="2.0" step="0.02" value={powerG} onChange={e => setPowerG(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{powerG.toFixed(2)}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ fontSize: '0.65rem', width: '45px', color: '#3b82f6' }}>Power B:</span>
                    <input type="range" min="0.2" max="2.0" step="0.02" value={powerB} onChange={e => setPowerB(parseFloat(e.target.value))} style={{ flex: 1 }} />
                    <span style={{ fontSize: '0.65rem', fontFamily: 'monospace', width: '28px' }}>{powerB.toFixed(2)}</span>
                  </div>
                </>
              )}
            </div>

          </div>

        </div>

      </div>

      {/* ─── Bottom Panel: Grab Still & Session Look Bank ─── */}
      <div style={{
        height: '110px',
        background: '#0a0d12',
        borderTop: '1px solid rgba(255, 255, 255, 0.08)',
        display: 'flex',
        flexDirection: 'column',
        flexShrink: 0
      }}>
        
        <div style={{
          padding: '0.3rem 1rem',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          background: '#0e1218',
          borderBottom: '1px solid rgba(255, 255, 255, 0.04)'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Layers size={13} color="var(--accent)" />
            <span style={{ fontSize: '0.72rem', fontWeight: 800, letterSpacing: '0.4px' }}>SESSION LOOK BANK ({sessionLooks.length})</span>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <span style={{ fontSize: '0.65rem', color: '#64748b' }}>Click card to recall look to live SDI feed</span>
            
            {/* Grab Still & Save Look Button */}
            <button 
              onClick={handleGrabStill}
              disabled={isGrabbingStill}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.4rem',
                padding: '3px 12px',
                borderRadius: '4px',
                fontWeight: 800,
                fontSize: '0.72rem',
                cursor: isGrabbingStill ? 'not-allowed' : 'pointer',
                background: 'var(--accent)',
                color: '#000',
                border: 'none',
                boxShadow: '0 0 8px rgba(232, 106, 37, 0.3)'
              }}
            >
              <Camera size={13} />
              <span>{isGrabbingStill ? 'CAPTURING...' : '📸 GRAB STILL & SAVE LOOK'}</span>
            </button>
          </div>
        </div>

        <div style={{
          flex: 1,
          overflowX: 'auto',
          display: 'flex',
          gap: '0.65rem',
          padding: '0.4rem 1rem',
          alignItems: 'center'
        }}>
          {sessionLooks.length === 0 ? (
            <div style={{ color: '#475569', fontSize: '0.72rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
              <Sparkles size={13} /> No looks captured in this session yet. Click "📸 GRAB STILL & SAVE LOOK" to build your session look bank.
            </div>
          ) : (
            sessionLooks.map((look) => (
              <div 
                key={look.id}
                onClick={() => handleRecallLook(look)}
                style={{
                  minWidth: '130px',
                  height: '68px',
                  background: '#14171d',
                  borderRadius: '4px',
                  border: '1px solid rgba(255, 255, 255, 0.08)',
                  cursor: 'pointer',
                  position: 'relative',
                  display: 'flex',
                  flexDirection: 'column',
                  overflow: 'hidden',
                  transition: 'transform 0.12s ease, border-color 0.12s ease'
                }}
                onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--accent)'; e.currentTarget.style.transform = 'translateY(-1px)'; }}
                onMouseLeave={e => { e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.08)'; e.currentTarget.style.transform = 'translateY(0)'; }}
              >
                <div style={{ flex: 1, background: '#000', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  {look.still_file ? (
                    <img 
                      src={`http://127.0.0.1:8000/api/proxy_file?path=${encodeURIComponent((projectPath || '') + '/session_looks/' + look.still_file)}`} 
                      alt="Still" 
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      onError={e => { e.currentTarget.style.display = 'none'; }}
                    />
                  ) : (
                    <Camera size={16} color="#475569" />
                  )}
                </div>
                
                <div style={{ padding: '2px 5px', background: '#0e1218', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '0.62rem', fontWeight: 800, color: 'var(--accent)' }}>
                    SC {look.scene} / SH {look.shot} / TK {look.take}
                  </span>
                  <button 
                    onClick={(e) => { e.stopPropagation(); handleDeleteLook(look.id); }}
                    style={{ background: 'transparent', border: 'none', color: '#475569', cursor: 'pointer', padding: 0 }}
                  >
                    <Trash2 size={9} />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

      </div>

    </div>
  );
}

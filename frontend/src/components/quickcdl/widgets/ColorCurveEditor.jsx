// Extracted from QuickCDLModal.jsx (frontend split, phase 2).
import { useState, useRef, useCallback, useMemo } from 'react';
import { DEFAULT_CURVES, evaluateCurveSpline } from '../lib/curves';

export default function ColorCurveEditor({ curves, onChange }) {
  const [activeChannel, setActiveChannel] = useState('master');
  const [draggingIdx, setDraggingIdx] = useState(null);
  const [hoveredIdx, setHoveredIdx] = useState(null);
  const [localDragPts, setLocalDragPts] = useState(null);
  const rafRef = useRef(null);
  const svgRef = useRef(null);
  // Use refs for values needed inside PointerMove closure to avoid stale state
  const draggingIdxRef = useRef(null);
  const localDragPtsRef = useRef(null);
  const activeChannelRef = useRef('master');
  activeChannelRef.current = activeChannel;
  const curvesPropRef = useRef(curves);
  curvesPropRef.current = curves;

  const channels = {
    master: { label: '⚪ Master (RGB)', color: '#f8fafc', glow: 'rgba(255,255,255,0.4)', bg: '#ffffff15' },
    red:    { label: '🔴 Red', color: '#ef4444', glow: 'rgba(239,68,68,0.5)', bg: '#ef444420' },
    green:  { label: '🟢 Green', color: '#22c55e', glow: 'rgba(34,197,94,0.5)', bg: '#22c55e20' },
    blue:   { label: '🔵 Blue', color: '#3b82f6', glow: 'rgba(59,130,246,0.5)', bg: '#3b82f620' }
  };

  const channelPts = curves?.[activeChannel] || DEFAULT_CURVES[activeChannel];
  const currentPts = (draggingIdx !== null && localDragPts) ? localDragPts : channelPts;

  const generatePath = useCallback((pts, samples = 50) => {
    let d = '';
    for (let i = 0; i <= samples; i++) {
      const xNorm = i / samples;
      const yNorm = evaluateCurveSpline(xNorm, pts);
      const svgX = xNorm * 100;
      const svgY = (1.0 - yNorm) * 100;
      d += (i === 0 ? `M ${svgX.toFixed(2)} ${svgY.toFixed(2)}` : ` L ${svgX.toFixed(2)} ${svgY.toFixed(2)}`);
    }
    return d;
  }, []);

  // Precompute ghost paths for inactive channels so they NEVER recalculate during drag!
  const activePathD = useMemo(() => generatePath(currentPts, 50), [currentPts, generatePath]);

  const ghostCurves = useMemo(() => {
    const list = [];
    for (const [chKey, chMeta] of Object.entries(channels)) {
      if (chKey === activeChannel) continue;
      const pts = curves?.[chKey] || DEFAULT_CURVES[chKey];
      list.push({
        chKey,
        color: chMeta.color,
        d: generatePath(pts, 36)
      });
    }
    return list;
  }, [curves, activeChannel, generatePath]);

  const handlePointerDown = (e, index) => {
    e.preventDefault();
    e.stopPropagation();
    const pts = curves?.[activeChannelRef.current] || DEFAULT_CURVES[activeChannelRef.current];
    draggingIdxRef.current = index;
    localDragPtsRef.current = pts;
    setDraggingIdx(index);
    setLocalDragPts(pts);
    setHoveredIdx(null); // Clear hover immediately — prevents ghost attraction during drag
    // Capture pointer on the SVG container so move events don't leak to other g elements
    if (svgRef.current && svgRef.current.setPointerCapture) {
      try { svgRef.current.setPointerCapture(e.pointerId); } catch (_) {}
    }
  };

  const handlePointerMove = (e) => {
    // Read from refs — NOT from state — to avoid stale closure values during drag
    const dIdx = draggingIdxRef.current;
    if (dIdx === null || !svgRef.current) return;
    const pts = localDragPtsRef.current;
    if (!pts) return;

    const rect = svgRef.current.getBoundingClientRect();
    const rawX = (e.clientX - rect.left) / rect.width;
    const rawY = 1.0 - ((e.clientY - rect.top) / rect.height);

    const clampedY = Math.max(0.0, Math.min(1.0, rawY));
    let clampedX = Math.max(0.0, Math.min(1.0, rawX));

    if (dIdx === 0) clampedX = 0.0;
    else if (dIdx === pts.length - 1) clampedX = 1.0;
    else {
      const minX = (pts[dIdx - 1]?.x ?? 0) + 0.03;
      const maxX = (pts[dIdx + 1]?.x ?? 1) - 0.03;
      clampedX = Math.max(minX, Math.min(maxX, clampedX));
    }

    const updatedPts = pts.map((p, idx) => {
      if (idx === dIdx) {
        return { x: parseFloat(clampedX.toFixed(3)), y: parseFloat(clampedY.toFixed(3)) };
      }
      return p;
    });

    // Update ref immediately — next PointerMove will use fresh data, no stale closure
    localDragPtsRef.current = updatedPts;

    // 1. Instantly update local state for 120Hz/60Hz zero-latency SVG drag response
    setLocalDragPts(updatedPts);

    // 2. Throttle parent state update & WebGL render to screen refresh rate (rAF)
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = requestAnimationFrame(() => {
      const currentCurves = curvesPropRef.current || curves;
      onChange({
        ...currentCurves,
        [activeChannelRef.current]: updatedPts
      });
      rafRef.current = null;
    });
  };

  const handlePointerUp = (e) => {
    const dIdx = draggingIdxRef.current;
    if (dIdx !== null) {
      if (rafRef.current) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      const finalPts = localDragPtsRef.current;
      if (finalPts) {
        const currentCurves = curvesPropRef.current || curves;
        onChange({
          ...currentCurves,
          [activeChannelRef.current]: finalPts
        });
      }
      if (svgRef.current && svgRef.current.releasePointerCapture) {
        try { svgRef.current.releasePointerCapture(e.pointerId); } catch (_) {}
      }
      draggingIdxRef.current = null;
      localDragPtsRef.current = null;
      setDraggingIdx(null);
      setLocalDragPts(null);
    }
  };

  const applyPreset = (presetKey) => {
    let newCurves = { ...curves };
    if (presetKey === 'flat') {
      newCurves[activeChannel] = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }
      ];
    } else if (presetKey === 'scurve') {
      newCurves.master = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.18 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.82 }, { x: 1.0, y: 1.0 }
      ];
    } else if (presetKey === 'strong_scurve') {
      newCurves.master = [
        { x: 0.0, y: 0.04 }, { x: 0.25, y: 0.18 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.82 }, { x: 1.0, y: 0.96 }
      ];
    } else if (presetKey === 'highlight_knee') {
      newCurves.master = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.70 }, { x: 1.0, y: 0.88 }
      ];
    } else if (presetKey === 'shadow_lift') {
      newCurves.master = [
        { x: 0.0, y: 0.08 }, { x: 0.25, y: 0.30 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }
      ];
    } else if (presetKey === 'film_warmth') {
      newCurves.red = [
        { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.26 }, { x: 0.50, y: 0.52 }, { x: 0.75, y: 0.77 }, { x: 1.0, y: 1.0 }
      ];
      newCurves.blue = [
        { x: 0.0, y: 0.05 }, { x: 0.25, y: 0.24 }, { x: 0.50, y: 0.48 }, { x: 0.75, y: 0.73 }, { x: 1.0, y: 0.95 }
      ];
    }
    onChange(newCurves);
  };

  const activePt = (draggingIdx !== null) ? currentPts[draggingIdx] : (hoveredIdx !== null ? currentPts[hoveredIdx] : null);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', background: '#0b0e14', padding: '10px', borderRadius: '8px', border: '1px solid #1e293b' }}>
      {/* Header Channel Switcher */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', gap: '4px' }}>
          {Object.entries(channels).map(([chKey, chMeta]) => (
            <button
              key={chKey}
              onClick={() => setActiveChannel(chKey)}
              style={{
                padding: '4px 8px',
                fontSize: '0.68rem',
                fontWeight: 700,
                borderRadius: '4px',
                border: `1px solid ${activeChannel === chKey ? chMeta.color : '#334155'}`,
                background: activeChannel === chKey ? chMeta.bg : 'transparent',
                color: activeChannel === chKey ? chMeta.color : '#94a3b8',
                cursor: 'pointer',
                transition: 'all 0.15s'
              }}
            >
              {chMeta.label}
            </button>
          ))}
        </div>

        {/* Readout Indicator */}
        <div style={{ fontSize: '0.66rem', fontFamily: 'monospace', color: activePt ? channels[activeChannel].color : '#64748b', fontWeight: 600 }}>
          {activePt ? `In: ${(activePt.x * 100).toFixed(0)}% Out: ${(activePt.y * 100).toFixed(0)}%` : 'In: -- Out: --'}
        </div>
      </div>

      {/* Interactive SVG Curve Canvas */}
      <div
        style={{
          position: 'relative',
          width: '100%',
          height: '210px',
          background: '#06080d',
          borderRadius: '6px',
          border: '1px solid #1e2430',
          overflow: 'hidden',
          touchAction: 'none'
        }}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
      >
        <svg
          ref={svgRef}
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          style={{ width: '100%', height: '100%', cursor: draggingIdx !== null ? 'grabbing' : 'default' }}
        >
          {/* Grid lines (25, 50, 75 IRE) */}
          <line x1="0" y1="25" x2="100" y2="25" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />
          <line x1="0" y1="50" x2="100" y2="50" stroke="#334155" strokeWidth="0.6" strokeDasharray="2 2" />
          <line x1="0" y1="75" x2="100" y2="75" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />
          <line x1="25" y1="0" x2="25" y2="100" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />
          <line x1="50" y1="0" x2="50" y2="100" stroke="#334155" strokeWidth="0.6" strokeDasharray="2 2" />
          <line x1="75" y1="0" x2="75" y2="100" stroke="#1e293b" strokeWidth="0.5" strokeDasharray="1 1" />

          {/* Neutral Diagonal Reference Line */}
          <line x1="0" y1="100" x2="100" y2="0" stroke="#475569" strokeWidth="0.6" strokeDasharray="1.5 1.5" />

          {/* Ghost Curves for Other Inactive Channels (Memoized!) */}
          {ghostCurves.map((gc) => (
            <path
              key={gc.chKey}
              d={gc.d}
              fill="none"
              stroke={gc.color}
              strokeWidth="1"
              opacity="0.35"
            />
          ))}

          {/* Active Channel Glow & Stroke Path */}
          <path
            d={activePathD}
            fill="none"
            stroke={channels[activeChannel].color}
            strokeWidth="2.4"
            style={{
              filter: `drop-shadow(0 0 4px ${channels[activeChannel].glow})`,
              // No laggy d transition
            }}
          />

          {/* Draggable Control Point Handles */}
          {currentPts.map((p, idx) => {
            const cx = p.x * 100;
            const cy = (1.0 - p.y) * 100;
            const isDragging = draggingIdx === idx;
            const isHovered = draggingIdx === null && hoveredIdx === idx;

            return (
              <g
                key={idx}
                onPointerDown={(e) => handlePointerDown(e, idx)}
                onPointerEnter={draggingIdx === null ? () => setHoveredIdx(idx) : undefined}
                onPointerLeave={draggingIdx === null ? () => setHoveredIdx(null) : undefined}
                style={{ cursor: isDragging ? 'grabbing' : 'grab', pointerEvents: (draggingIdx !== null && !isDragging) ? 'none' : 'auto' }}
              >
                {/* Permanent Fixed-Radius Hit Area - Stops Hover Vibration Loop */}
                <circle
                  cx={cx}
                  cy={cy}
                  r={8.5}
                  fill="transparent"
                  pointerEvents="all"
                />
                {/* Outer Glow Ring on Hover / Drag */}
                {(isDragging || isHovered) && (
                  <circle
                    cx={cx}
                    cy={cy}
                    r={5.5}
                    fill="none"
                    stroke={channels[activeChannel].color}
                    strokeWidth="1"
                    opacity="0.85"
                    pointerEvents="none"
                  />
                )}
                {/* Core Control Point */}
                <circle
                  cx={cx}
                  cy={cy}
                  r={isDragging ? 4.0 : 3.2}
                  fill={channels[activeChannel].color}
                  stroke="#0f172a"
                  strokeWidth="1.2"
                  pointerEvents="none"
                />
              </g>
            );
          })}
        </svg>
      </div>

      {/* Presets & Reset Row */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '4px' }}>
        <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
          <button
            onClick={() => applyPreset('flat')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#94a3b8', cursor: 'pointer' }}
            title="Reset current channel to flat linear"
          >
            ⚡ Flat
          </button>
          <button
            onClick={() => applyPreset('scurve')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Punchy S-Curve Contrast"
          >
            🎬 S-Curve
          </button>
          <button
            onClick={() => applyPreset('strong_scurve')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Strong Film Contrast"
          >
            🔥 Film S
          </button>
          <button
            onClick={() => applyPreset('highlight_knee')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Soft Highlight Roll-off Knee"
          >
            ☀️ Roll-Off
          </button>
          <button
            onClick={() => applyPreset('shadow_lift')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Shadow Lift / Matte Blacks"
          >
            🌑 Lift
          </button>
          <button
            onClick={() => applyPreset('film_warmth')}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#1e2430', border: '1px solid #334155', borderRadius: '3px', color: '#f8fafc', cursor: 'pointer' }}
            title="Warm Golden Highlights + Teal Shadows"
          >
            🎨 Warm Teal
          </button>
        </div>

        <div style={{ display: 'flex', gap: '4px' }}>
          <button
            onClick={() => {
              onChange({
                ...curves,
                [activeChannel]: [
                  { x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }
                ]
              });
            }}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: 'transparent', border: '1px solid #334155', borderRadius: '3px', color: '#94a3b8', cursor: 'pointer' }}
            title="Reset active channel"
          >
            ↺ Reset {channels[activeChannel].label.split(' ')[1]}
          </button>
          <button
            onClick={() => onChange(DEFAULT_CURVES)}
            style={{ fontSize: '0.65rem', padding: '3px 6px', background: '#3b1c1c', border: '1px solid #ef4444', borderRadius: '3px', color: '#fca5a5', cursor: 'pointer' }}
            title="Reset all 4 curve channels to linear"
          >
            ↺ All Curves
          </button>
        </div>
      </div>
    </div>
  );
}

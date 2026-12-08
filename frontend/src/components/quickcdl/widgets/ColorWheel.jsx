// Extracted from QuickCDLModal.jsx (frontend split, phase 2).
import { useRef } from 'react';

export default function ColorWheel({ label, color, rgb, master, minMaster, maxMaster, stepMaster, onRGBChange, onMasterChange, onReset }) {
  const wheelRef = useRef(null);
  const isDragging = useRef(false);

  const r = rgb[0] - 1.0;
  const g = rgb[1] - 1.0;
  const b = rgb[2] - 1.0;

  const posX = Math.max(-1, Math.min(1, (g - r) * 1.8));
  const posY = Math.max(-1, Math.min(1, (b - (r + g) * 0.5) * 1.8));

  const handlePointerDown = (e) => {
    isDragging.current = true;
    updatePuckFromEvent(e);
    window.addEventListener('pointermove', updatePuckFromEvent);
    window.addEventListener('pointerup', handlePointerUp);
  };

  const handlePointerUp = () => {
    isDragging.current = false;
    window.removeEventListener('pointermove', updatePuckFromEvent);
    window.removeEventListener('pointerup', handlePointerUp);
  };

  const updatePuckFromEvent = (e) => {
    if (!wheelRef.current) return;
    const rect = wheelRef.current.getBoundingClientRect();
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    const radius = rect.width / 2;

    let dx = (e.clientX - centerX) / radius;
    let dy = (e.clientY - centerY) / radius;
    const dist = Math.sqrt(dx * dx + dy * dy);

    if (dist > 1.0) {
      dx /= dist;
      dy /= dist;
    }

    const intensity = Math.min(1.0, dist) * 0.35;
    const shiftR = -dx * 0.5 - dy * 0.5;
    const shiftG =  dx * 0.5 - dy * 0.5;
    const shiftB =  dy * 0.8;

    const baseMaster = (rgb[0] + rgb[1] + rgb[2]) / 3.0;
    const newR = Math.max(0, parseFloat((baseMaster + shiftR * intensity).toFixed(3)));
    const newG = Math.max(0, parseFloat((baseMaster + shiftG * intensity).toFixed(3)));
    const newB = Math.max(0, parseFloat((baseMaster + shiftB * intensity).toFixed(3)));

    onRGBChange([newR, newG, newB]);
  };

  return (
    <div style={{
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      background: 'var(--card-bg)',
      padding: '10px 8px',
      borderRadius: '8px',
      border: '1px solid var(--border-color)',
      flex: 1,
      minWidth: '100px'
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', marginBottom: '6px' }}>
        <span style={{ fontSize: '0.72rem', fontWeight: 800, color, letterSpacing: '0.05em', textTransform: 'uppercase' }}>
          {label}
        </span>
        <button
          onClick={onReset}
          style={{ fontSize: '0.65rem', background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', padding: 0 }}
          title="Reset this wheel to default"
        >
          ↺
        </button>
      </div>

      <div
        ref={wheelRef}
        onPointerDown={handlePointerDown}
        onDoubleClick={onReset}
        style={{
          width: '90px',
          height: '90px',
          borderRadius: '50%',
          background: 'radial-gradient(circle at center, #181d26 20%, transparent 68%), conic-gradient(from 90deg, #ff3b30, #ffcc00, #34c759, #00c7be, #007aff, #af52de, #ff2d55, #ff3b30)',
          position: 'relative',
          cursor: 'crosshair',
          border: '1px solid rgba(255,255,255,0.12)',
          boxShadow: 'inset 0 0 12px rgba(0,0,0,0.8), 0 4px 12px rgba(0,0,0,0.5)',
          marginBottom: '8px'
        }}
      >
        <div style={{ position: 'absolute', top: '50%', left: '15%', right: '15%', height: '1px', background: 'rgba(255,255,255,0.15)', pointerEvents: 'none' }} />
        <div style={{ position: 'absolute', left: '50%', top: '15%', bottom: '15%', width: '1px', background: 'rgba(255,255,255,0.15)', pointerEvents: 'none' }} />
        <div style={{ position: 'absolute', top: '50%', left: '50%', width: '4px', height: '4px', background: 'rgba(255,255,255,0.3)', borderRadius: '50%', transform: 'translate(-50%, -50%)', pointerEvents: 'none' }} />

        <div
          style={{
            position: 'absolute',
            top: `${50 + posY * 42}%`,
            left: `${50 + posX * 42}%`,
            width: '10px',
            height: '10px',
            borderRadius: '50%',
            background: color,
            border: '2px solid #ffffff',
            boxShadow: '0 0 6px rgba(0,0,0,0.9), 0 0 4px ' + color,
            transform: 'translate(-50%, -50%)',
            pointerEvents: 'none'
          }}
        />
      </div>

      <div style={{ width: '100%', marginTop: '2px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: '#64748b', marginBottom: '2px' }}>
          <span>Master</span>
          <span style={{ fontFamily: 'monospace', color: '#cbd5e1' }}>{Number(master).toFixed(2)}</span>
        </div>
        <input
          type="range"
          min={minMaster}
          max={maxMaster}
          step={stepMaster}
          value={master}
          onChange={e => onMasterChange(parseFloat(e.target.value))}
          style={{
            width: '100%',
            height: '4px',
            appearance: 'none',
            background: '#2b3342',
            borderRadius: '2px',
            cursor: 'pointer',
            outline: 'none',
            border: 'none'
          }}
        />
      </div>
    </div>
  );
}

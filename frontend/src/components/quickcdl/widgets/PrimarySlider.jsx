// Extracted from QuickCDLModal.jsx (frontend split, phase 2).
export default function PrimarySlider({ label, value, min, max, step, defaultValue = 0, unit = '', color = 'var(--accent)', trackGradient = null, displayValue = null, onDisplayChange = null, onChange, onReset }) {
  const currentDisplay = displayValue !== null ? displayValue : value;
  const pct = Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100));
  const bgStyle = trackGradient 
    ? trackGradient
    : `linear-gradient(to right, ${color} 0%, ${color} ${pct}%, #2b3342 ${pct}%, #2b3342 100%)`;

  return (
    <div style={{ marginBottom: '8px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>
        <span style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: '4px' }}>
          {label}
          {value !== defaultValue && (
            <button
              onClick={onReset}
              style={{ fontSize: '9px', background: 'none', border: 'none', color: 'var(--accent)', cursor: 'pointer', padding: 0 }}
              title="Reset to default"
            >
              ↺
            </button>
          )}
        </span>
        <div style={{ display: 'flex', alignItems: 'center', gap: '2px' }}>
          <input
            type="number"
            min={displayValue !== null ? undefined : min}
            max={displayValue !== null ? undefined : max}
            step={displayValue !== null ? (unit === 'K' ? 50 : 1) : step}
            value={currentDisplay}
            onChange={e => {
              const v = parseFloat(e.target.value);
              if (!isNaN(v)) {
                if (onDisplayChange) {
                  onDisplayChange(v);
                } else {
                  onChange(v);
                }
              }
            }}
            style={{
              width: unit === 'K' ? '64px' : '56px',
              padding: '1px 4px',
              fontSize: '11px',
              fontFamily: 'monospace',
              textAlign: 'right',
              background: '#12151b',
              border: '1px solid #334155',
              borderRadius: '3px',
              color: '#f8fafc',
              outline: 'none'
            }}
          />
          {unit && <span style={{ fontSize: '10px', color: '#94a3b8', fontWeight: 600 }}>{unit}</span>}
        </div>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={e => onChange(parseFloat(e.target.value))}
        style={{
          width: '100%',
          height: '5px',
          appearance: 'none',
          background: bgStyle,
          borderRadius: '3px',
          cursor: 'pointer',
          outline: 'none',
          border: 'none'
        }}
      />
    </div>
  );
}

// Extracted from QuickCDLModal.jsx (frontend split, phase 2).
import { useState, useEffect } from 'react';

export default function ExportCustomNameModal({ isOpen, type, initialName, notes, onClose, onConfirm, isExporting }) {
  const [customName, setCustomName] = useState(initialName || '');

  useEffect(() => {
    if (isOpen) {
      setCustomName(initialName || '');
    }
  }, [isOpen, initialName]);

  if (!isOpen) return null;

  const isCDL = type === 'cdl';
  const size = type === 'cube65' ? 65 : 33;
  const extLabel = isCDL ? '.cdl (ASC CDL v1.2 XML)' : `.cube (${size}x${size}x${size} 3D Lattice)`;

  const handleSubmit = (e) => {
    e.preventDefault();
    if (customName.trim()) {
      onConfirm(customName.trim());
    }
  };

  return (
    <div style={{
      position: 'fixed',
      top: 0,
      left: 0,
      right: 0,
      bottom: 0,
      backgroundColor: 'rgba(0, 0, 0, 0.75)',
      backdropFilter: 'blur(4px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      zIndex: 99999,
    }}>
      <div style={{
        background: '#121620',
        border: '1px solid #334155',
        borderRadius: '10px',
        padding: '20px',
        width: '460px',
        boxShadow: '0 20px 40px rgba(0,0,0,0.8), 0 0 20px rgba(99, 102, 241, 0.2)',
        color: '#f8fafc',
        display: 'flex',
        flexDirection: 'column',
        gap: '14px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #1e293b', paddingBottom: '10px' }}>
          <div style={{ fontWeight: 800, fontSize: '0.95rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
            <span>{isCDL ? '📄 Export ASC CDL' : `🎞️ Export 3D LUT (${size}pt)`}</span>
          </div>
          <button
            onClick={onClose}
            style={{ background: 'none', border: 'none', color: '#94a3b8', fontSize: '1.2rem', cursor: 'pointer' }}
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div>
            <label style={{ fontSize: '0.75rem', color: '#94a3b8', fontWeight: 600, display: 'block', marginBottom: '4px' }}>
              Custom LUT / CDL Name:
            </label>
            <input
              type="text"
              autoFocus
              value={customName}
              onChange={(e) => setCustomName(e.target.value)}
              placeholder="e.g. C0006_Sunset_Warm_Look"
              style={{
                width: '100%',
                padding: '8px 10px',
                fontSize: '0.85rem',
                fontFamily: 'monospace',
                background: '#0a0d14',
                border: '1px solid var(--accent)',
                borderRadius: '6px',
                color: '#fff',
                outline: 'none',
                boxSizing: 'border-box'
              }}
            />
          </div>

          <div style={{ background: '#0a0d14', padding: '8px 10px', borderRadius: '6px', border: '1px solid #1e2430', fontSize: '0.72rem', color: '#94a3b8', display: 'flex', flexDirection: 'column', gap: '4px' }}>
            <div><strong>Format:</strong> <span style={{ color: '#38bdf8' }}>{extLabel}</span></div>
            {notes && <div><strong>DIT Notes:</strong> <span style={{ color: '#e2e8f0' }}>{notes}</span></div>}
            <div><strong>Saved to:</strong> <span style={{ color: '#cbd5e1' }}>Project / cdl_exports &amp; User_Graded Library</span></div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '6px' }}>
            <button
              type="button"
              onClick={onClose}
              disabled={isExporting}
              style={{
                padding: '6px 14px',
                fontSize: '0.8rem',
                fontWeight: 600,
                background: '#1e2430',
                border: '1px solid #334155',
                borderRadius: '6px',
                color: '#cbd5e1',
                cursor: 'pointer'
              }}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isExporting || !customName.trim()}
              style={{
                padding: '6px 16px',
                fontSize: '0.8rem',
                fontWeight: 700,
                background: 'var(--accent)',
                border: 'none',
                borderRadius: '6px',
                color: '#fff',
                cursor: (isExporting || !customName.trim()) ? 'not-allowed' : 'pointer',
                opacity: (isExporting || !customName.trim()) ? 0.6 : 1,
                boxShadow: '0 0 12px var(--studio-glow)'
              }}
            >
              {isExporting ? '⏳ Exporting...' : '💾 Export & Save'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

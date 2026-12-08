// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import React from 'react';
import { useGradeContext } from '../../model/GradeContext';
import PrimarySlider from '../../widgets/PrimarySlider';

export default function PrimariesTab() {
  const { gradeTab, highlights, markDirty, saturation, setHighlights, setSaturation, setShadows, shadows } = useGradeContext();
  return (
    <>
          {/* ─── TAB 2: PRIMARY TONAL RANGES SLIDERS ─── */}
          {gradeTab === 'primaries' && (
            <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '4px' }}>
                TONAL RANGES &amp; FINE TUNING
              </div>

              <PrimarySlider
                label="💡 Highlights Rolloff"
                value={highlights}
                min={-1.0}
                max={1.0}
                step={0.01}
                defaultValue={0.0}
                color="#fef08a"
                onChange={v => { setHighlights(v); markDirty(); }}
                onReset={() => { setHighlights(0.0); markDirty(); }}
              />

              <PrimarySlider
                label="🌑 Shadows Lift / Recovery"
                value={shadows}
                min={-1.0}
                max={1.0}
                step={0.01}
                defaultValue={0.0}
                color="#6366f1"
                onChange={v => { setShadows(v); markDirty(); }}
                onReset={() => { setShadows(0.0); markDirty(); }}
              />

              <PrimarySlider
                label="🌈 Saturation"
                value={saturation}
                min={0.0}
                max={2.0}
                step={0.01}
                defaultValue={1.0}
                color="#c084fc"
                onChange={v => { setSaturation(v); markDirty(); }}
                onReset={() => { setSaturation(1.0); markDirty(); }}
              />
            </div>
          )}
    </>
  );
}

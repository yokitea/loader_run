// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import React from 'react';
import { useGradeContext } from '../../model/GradeContext';
import PrimarySlider from '../../widgets/PrimarySlider';

export default function NumbersTab() {
  const { gradeTab, markDirty, offset, power, setOffset, setPower, setSlope, slope } = useGradeContext();
  return (
    <>
          {/* ─── TAB 3: EXACT ASC CDL RGB SLIDERS ─── */}
          {gradeTab === 'numbers' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  SLOPE (Gain / Highlights)
                </div>
                {['R', 'G', 'B'].map((ch, i) => (
                  <PrimarySlider
                    key={`slope-${ch}`}
                    label={`Slope ${ch}`}
                    value={slope[i]}
                    min={0.0} max={3.0} step={0.001}
                    defaultValue={1.0}
                    color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                    onChange={v => { const a = [...slope]; a[i] = v; setSlope(a); markDirty(); }}
                    onReset={() => { const a = [...slope]; a[i] = 1.0; setSlope(a); markDirty(); }}
                  />
                ))}
              </div>

              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  OFFSET (Lift / Blacks)
                </div>
                {['R', 'G', 'B'].map((ch, i) => (
                  <PrimarySlider
                    key={`offset-${ch}`}
                    label={`Offset ${ch}`}
                    value={offset[i]}
                    min={-0.5} max={0.5} step={0.001}
                    defaultValue={0.0}
                    color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                    onChange={v => { const a = [...offset]; a[i] = v; setOffset(a); markDirty(); }}
                    onReset={() => { const a = [...offset]; a[i] = 0.0; setOffset(a); markDirty(); }}
                  />
                ))}
              </div>

              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  POWER (Gamma / Midtones)
                </div>
                {['R', 'G', 'B'].map((ch, i) => (
                  <PrimarySlider
                    key={`power-${ch}`}
                    label={`Power ${ch}`}
                    value={power[i]}
                    min={0.1} max={3.0} step={0.001}
                    defaultValue={1.0}
                    color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                    onChange={v => { const a = [...power]; a[i] = v; setPower(a); markDirty(); }}
                    onReset={() => { const a = [...power]; a[i] = 1.0; setPower(a); markDirty(); }}
                  />
                ))}
              </div>
            </div>
          )}
    </>
  );
}

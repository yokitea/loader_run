// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import React from 'react';
import { useGradeContext } from '../../model/GradeContext';
import PrimarySlider from '../../widgets/PrimarySlider';

export default function GlobalSaturation() {
  const { gradeTab, markDirty, saturation, setSaturation } = useGradeContext();
  return (
    <>
          {/* ─── Global Saturation (visible under wheels) ─── */}
          {gradeTab === 'wheels' && (
            <div style={{ background: 'var(--card-bg)', padding: '8px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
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

// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import React from 'react';
import { useGradeContext } from '../../model/GradeContext';
import ColorCurveEditor from '../../widgets/ColorCurveEditor';

export default function CurvesTab() {
  const { curves, curvesRef, glContextRef, gradeTab, markDirty, renderWebGL, setCurves, uploadCurveTexture } = useGradeContext();
  return (
    <>
          {/* ─── TAB 4: MASTER & RGB COLOR CURVES ─── */}
          {gradeTab === 'curves' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#38bdf8', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
                  📈 MASTER &amp; RGB COLOR CURVES
                </div>
                <ColorCurveEditor
                  curves={curves}
                  onChange={(newCurves) => {
                    setCurves(newCurves);
                    curvesRef.current = newCurves;
                    markDirty();
                    if (glContextRef.current) {
                      uploadCurveTexture(glContextRef.current, newCurves);
                    }
                    renderWebGL(true);
                  }}
                />
              </div>
            </div>
          )}
    </>
  );
}

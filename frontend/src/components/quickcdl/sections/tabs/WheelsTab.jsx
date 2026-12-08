// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import React from 'react';
import { useGradeContext } from '../../model/GradeContext';
import ColorWheel from '../../widgets/ColorWheel';

export default function WheelsTab() {
  const { gradeTab, markDirty, offset, power, setOffset, setPower, setSlope, slope } = useGradeContext();
  return (
    <>
          {/* ─── TAB 1: 3-WAY COLOR WHEELS (Lift / Gamma / Gain) ─── */}
          {gradeTab === 'wheels' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ display: 'flex', gap: '8px', justifyContent: 'space-between' }}>
                <ColorWheel
                  label="🌑 Lift"
                  color="#60a5fa"
                  rgb={offset.map(v => v + 1.0)}
                  master={(offset[0] + offset[1] + offset[2]) / 3.0}
                  minMaster={-0.5}
                  maxMaster={0.5}
                  stepMaster={0.005}
                  onRGBChange={newRGB => {
                    setOffset([newRGB[0] - 1.0, newRGB[1] - 1.0, newRGB[2] - 1.0]);
                    markDirty();
                  }}
                  onMasterChange={newM => {
                    const diff = newM - ((offset[0] + offset[1] + offset[2]) / 3.0);
                    setOffset([offset[0] + diff, offset[1] + diff, offset[2] + diff]);
                    markDirty();
                  }}
                  onReset={() => { setOffset([0.0, 0.0, 0.0]); markDirty(); }}
                />

                <ColorWheel
                  label="🌗 Gamma"
                  color="#4ade80"
                  rgb={power}
                  master={(power[0] + power[1] + power[2]) / 3.0}
                  minMaster={0.2}
                  maxMaster={2.5}
                  stepMaster={0.01}
                  onRGBChange={newRGB => { setPower(newRGB); markDirty(); }}
                  onMasterChange={newM => {
                    const diff = newM - ((power[0] + power[1] + power[2]) / 3.0);
                    setPower([Math.max(0.01, power[0] + diff), Math.max(0.01, power[1] + diff), Math.max(0.01, power[2] + diff)]);
                    markDirty();
                  }}
                  onReset={() => { setPower([1.0, 1.0, 1.0]); markDirty(); }}
                />

                <ColorWheel
                  label="🌕 Gain"
                  color="#facc15"
                  rgb={slope}
                  master={(slope[0] + slope[1] + slope[2]) / 3.0}
                  minMaster={0.0}
                  maxMaster={2.5}
                  stepMaster={0.01}
                  onRGBChange={newRGB => { setSlope(newRGB); markDirty(); }}
                  onMasterChange={newM => {
                    const diff = newM - ((slope[0] + slope[1] + slope[2]) / 3.0);
                    setSlope([Math.max(0.0, slope[0] + diff), Math.max(0.0, slope[1] + diff), Math.max(0.0, slope[2] + diff)]);
                    markDirty();
                  }}
                  onReset={() => { setSlope([1.0, 1.0, 1.0]); markDirty(); }}
                />
              </div>
            </div>
          )}
    </>
  );
}

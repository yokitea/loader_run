// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import React from 'react';
import { GradeContext } from '../model/GradeContext';
import WheelsTab from './tabs/WheelsTab';
import PrimariesTab from './tabs/PrimariesTab';
import NumbersTab from './tabs/NumbersTab';
import CurvesTab from './tabs/CurvesTab';
import GlobalSaturation from './tabs/GlobalSaturation';

export default function GradeConsole({ grade }) {
  return (
    <GradeContext.Provider value={grade}>
      <WheelsTab />
      <PrimariesTab />
      <NumbersTab />
      <CurvesTab />
      <GlobalSaturation />
    </GradeContext.Provider>
  );
}

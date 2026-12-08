// Extracted from QuickCDLModal.jsx (frontend split, phase 4).
import { createContext, useContext } from 'react';

export const GradeContext = createContext(null);

export function useGradeContext() {
  const ctx = useContext(GradeContext);
  if (!ctx) throw new Error('useGradeContext must be used inside <GradeContext.Provider>');
  return ctx;
}

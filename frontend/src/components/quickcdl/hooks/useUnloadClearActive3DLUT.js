// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback } from 'react';

export default function useUnloadClearActive3DLUT() {
  const handleUnloadCube = useCallback(() => {
    userExplicitlyUnloadedLutRef.current = true;
    setCustomLutName(null);
    setCustomLutPath(null);
    setCustomLutSize(0);
    setCustomLutEnabled(false);
    setCustomLutMode('none');
    setCustomLutMix(1.0);
    cachedLutDataRef.current = null;
    markDirty();
    setScopeTrigger(prev => prev + 1);
  }, [markDirty]);

  return { handleUnloadCube };
}

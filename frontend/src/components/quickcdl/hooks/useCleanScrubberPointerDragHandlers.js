// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect } from 'react';

export default function useCleanScrubberPointerDragHandlers() {
  useEffect(() => {
    const handleBlur = () => {
      if (isScrubbingRef.current) {
        isScrubbingRef.current = false;
        window.removeEventListener('pointermove', handleGlobalPointerMove);
        window.removeEventListener('pointerup', handleGlobalPointerUp);
        window.removeEventListener('pointercancel', handleGlobalPointerUp);
      }
    };
    window.addEventListener('blur', handleBlur);
    return () => {
      window.removeEventListener('blur', handleBlur);
      window.removeEventListener('pointermove', handleGlobalPointerMove);
      window.removeEventListener('pointerup', handleGlobalPointerUp);
      window.removeEventListener('pointercancel', handleGlobalPointerUp);
    };
  }, [handleGlobalPointerMove, handleGlobalPointerUp]);
}

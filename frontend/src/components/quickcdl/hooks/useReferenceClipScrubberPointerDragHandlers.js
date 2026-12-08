// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect } from 'react';

export default function useReferenceClipScrubberPointerDragHandlers() {
  useEffect(() => {
    const handleBlur = () => {
      if (isRefScrubbingRef.current) {
        isRefScrubbingRef.current = false;
        window.removeEventListener('pointermove', handleRefGlobalPointerMove);
        window.removeEventListener('pointerup', handleRefGlobalPointerUp);
        window.removeEventListener('pointercancel', handleRefGlobalPointerUp);
      }
    };
    window.addEventListener('blur', handleBlur);
    return () => {
      window.removeEventListener('blur', handleBlur);
      window.removeEventListener('pointermove', handleRefGlobalPointerMove);
      window.removeEventListener('pointerup', handleRefGlobalPointerUp);
      window.removeEventListener('pointercancel', handleRefGlobalPointerUp);
    };
  }, [handleRefGlobalPointerMove, handleRefGlobalPointerUp]);
}

// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { drawCinemaTestPattern } from '../lib/test-pattern';
import { useCallback } from 'react';

export default function useCanvasTestChartPatternAccessor() {
  const getTestChartCanvas = useCallback(() => {
    if (typeof document === 'undefined') return null;
    if (!testChartCanvasRef.current) {
      const c = document.createElement('canvas');
      c.width = 1920;
      c.height = 1080;
      testChartCanvasRef.current = c;
    }
    const c = testChartCanvasRef.current;
    if (c) {
      const ctx = c.getContext('2d');
      if (ctx) {
        drawCinemaTestPattern(ctx, 1920, 1080, { cam: slateCam, scene: slateScene, shot: slateShot, take: slateTake });
      }
    }
    return c;
  }, [slateCam, slateScene, slateShot, slateTake]);

  return { getTestChartCanvas };
}

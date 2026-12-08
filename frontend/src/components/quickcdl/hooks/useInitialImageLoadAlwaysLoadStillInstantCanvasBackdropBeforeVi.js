// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect } from 'react';

export default function useInitialImageLoadAlwaysLoadStillInstantCanvasBackdropBeforeVi({  }) {
  useEffect(() => {
    if (!displayStillUrl) return;

    isImageLoadedRef.current = false;
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => {
      setLoadedImageElement(img);
      isImageLoadedRef.current = true;

      const canvas = canvasRef.current;
      if (canvas) {
        canvas.width = 1920;
        canvas.height = 1080;
      }

      if (!glContextRef.current) {
        initWebGL();
      }

      const gl = glContextRef.current;
      if (gl && glTextureRef.current && (!hasVideo || !hasUploadedVideoRef.current)) {
        uploadSourceTexture(gl, img, false);
        renderWebGL();
      }
      setScopeTrigger(prev => prev + 1);
    };
    img.onerror = (e) => {
      console.warn('[QuickCDL] Still image load failed:', displayStillUrl, e);
    };
    img.src = displayStillUrl;
  }, [displayStillUrl, hasVideo, initWebGL]);
}

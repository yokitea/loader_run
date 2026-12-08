// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback } from 'react';

export default function useDimensionAwareDirectWebGLTextureUploaderSpeedFlowZeroCopyTex() {
  const uploadSourceTexture = useCallback((gl, source, isPlayback = false, targetTex = null) => {
    const tex = targetTex || glTextureRef.current;
    if (!gl || !source || !tex) return false;
    try {
      // Guard against uploading during seek or pipeline flush (prevents blank/black frames)
      if (source.tagName === 'VIDEO' && ((isPlayback && source.seeking) || source.readyState < 2 || source.videoWidth <= 0)) return false;
      if (source.tagName === 'IMG' && source.naturalWidth === 0 && source.width === 0) return false;
      const w = source.videoWidth || source.naturalWidth || source.width || 0;
      const h = source.videoHeight || source.naturalHeight || source.height || 0;
      if (w <= 0 || h <= 0) return false;

      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      if (!targetTex) {
        isCurrentTextureBGRA.current = false;
      }
      const widthChanged = (targetTex ? false : (glTextureWidthRef.current !== w || glTextureHeightRef.current !== h));
      if (widthChanged || !isPlayback) {
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
        if (!targetTex) {
          glTextureWidthRef.current = w;
          glTextureHeightRef.current = h;
        }
      } else {
        try {
          gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, source);
        } catch (_) {
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
        }
      }
      return true;
    } catch (err) {
      console.warn('uploadSourceTexture error:', err);
      return false;
    }
  }, []);

  return { uploadSourceTexture };
}

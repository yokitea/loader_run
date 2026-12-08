// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback } from 'react';

export default function useOptionBUploadRawPreviewFrameReceivedCEngineWS8765() {
  const uploadNativeFrameTexture = useCallback((gl, frame) => {
    const tex = glTextureRef.current;
    if (!gl || !tex || !frame || !frame.data) return false;
    const { width: w, height: h, data, flip, format } = frame;
    if (!w || !h) return false;
    try {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, !!flip);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
      glTextureWidthRef.current = w;
      glTextureHeightRef.current = h;
      isCurrentTextureBGRA.current = format === 1;
      return true;
    } catch (err) {
      console.warn('uploadNativeFrameTexture error:', err);
      return false;
    }
  }, []);
}

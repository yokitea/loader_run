// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback } from 'react';

export default function useLutTextureUpload() {
  const uploadLutTexture = useCallback((gl, lutData, targetLutTex = null) => {
    if (!gl || !lutData) return;
    try {
      let tex = targetLutTex || glLutTextureRef.current;
      if (!tex) {
        tex = gl.createTexture();
        if (!targetLutTex) glLutTextureRef.current = tex;
      }
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_3D, tex);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage3D(
        gl.TEXTURE_3D,
        0,
        gl.RGBA,
        lutData.size,
        lutData.size,
        lutData.size,
        0,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        lutData.raw3DData
      );
      gl.activeTexture(gl.TEXTURE0);
    } catch (e) {
      console.warn('uploadLutTexture error:', e);
    }
  }, []);

  return { uploadLutTexture };
}

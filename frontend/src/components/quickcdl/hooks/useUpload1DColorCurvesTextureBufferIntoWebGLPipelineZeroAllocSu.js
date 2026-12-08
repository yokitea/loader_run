// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { DEFAULT_CURVES, buildSplineLUT } from '../lib/curves';
import { useCallback } from 'react';

export default function useUpload1DColorCurvesTextureBufferIntoWebGLPipelineZeroAllocSu() {
  const uploadCurveTexture = useCallback((gl, c = null, targetCurveTex = null) => {
    if (!gl) return;
    try {
      let tex = targetCurveTex || glCurveTextureRef.current;
      if (!tex) {
        tex = gl.createTexture();
        if (!targetCurveTex) glCurveTextureRef.current = tex;
      }
      const targetCurves = c || curvesRef.current || DEFAULT_CURVES;
      const lutR = buildSplineLUT(targetCurves.red);
      const lutG = buildSplineLUT(targetCurves.green);
      const lutB = buildSplineLUT(targetCurves.blue);
      const lutM = buildSplineLUT(targetCurves.master);

      const texData = curveTexDataRef.current || new Uint8Array(256 * 4);
      curveTexDataRef.current = texData;

      for (let i = 0; i < 256; i++) {
        texData[i * 4 + 0] = Math.round(lutR[i] * 255.0);
        texData[i * 4 + 1] = Math.round(lutG[i] * 255.0);
        texData[i * 4 + 2] = Math.round(lutB[i] * 255.0);
        texData[i * 4 + 3] = Math.round(lutM[i] * 255.0);
      }
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, texData);
      gl.activeTexture(gl.TEXTURE0);
    } catch (e) {
      console.warn('uploadCurveTexture error:', e);
    }
  }, []);

  return { uploadCurveTexture };
}

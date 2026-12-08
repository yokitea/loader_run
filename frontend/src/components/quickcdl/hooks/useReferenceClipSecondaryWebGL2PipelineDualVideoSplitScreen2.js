// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useReferenceClipSecondaryWebGL2PipelineDualVideoSplitScreen from './useReferenceClipSecondaryWebGL2PipelineDualVideoSplitScreen';
import { FS_SOURCE, LOG_FORMAT_INDEX, VS_SOURCE } from '../lib/constants';
import { DEFAULT_CURVES } from '../lib/curves';
import { useCallback, useRef } from 'react';

export default function useReferenceClipSecondaryWebGL2PipelineDualVideoSplitScreen2() {
  const initRefWebGL = useCallback(() => {
    const canvas = refCanvasRef.current;
    if (!canvas) return false;

    const glAttribs = {
      preserveDrawingBuffer: true,
      powerPreference: 'high-performance',
      desynchronized: false,
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false
    };

    let gl = canvas.getContext('webgl2', glAttribs);
    if (!gl) gl = canvas.getContext('webgl', glAttribs);
    if (!gl) return false;

    refGlContextRef.current = gl;

    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, VS_SOURCE);
    gl.compileShader(vs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS)) return false;

    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, FS_SOURCE);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) return false;

    const program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return false;

    gl.useProgram(program);
    refGlProgramRef.current = program;

    const positionBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, positionBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1.0, -1.0,
       1.0, -1.0,
      -1.0,  1.0,
      -1.0,  1.0,
       1.0, -1.0,
       1.0,  1.0,
    ]), gl.STATIC_DRAW);

    const aPos = gl.getAttribLocation(program, 'a_position');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    const texCoordBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, texCoordBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      0.0, 0.0,
      1.0, 0.0,
      0.0, 1.0,
      0.0, 1.0,
      1.0, 0.0,
      1.0, 1.0,
    ]), gl.STATIC_DRAW);

    const aTex = gl.getAttribLocation(program, 'a_texCoord');
    gl.enableVertexAttribArray(aTex);
    gl.vertexAttribPointer(aTex, 2, gl.FLOAT, false, 0, 0);

    const texture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([10, 12, 16, 255]));
    refGlTextureRef.current = texture;

    const lutTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_3D, lutTexture);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA, 1, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0,0,0,255]));
    refGlLutTextureRef.current = lutTexture;

    const curveTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, curveTexture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    uploadCurveTexture(gl, DEFAULT_CURVES, curveTexture);
    gl.activeTexture(gl.TEXTURE0);
    refGlCurveTextureRef.current = curveTexture;

    refUniformLocsRef.current = {
      image: gl.getUniformLocation(program, 'u_image'),
      lut3D: gl.getUniformLocation(program, 'u_lut3D'),
      lutEnabled: gl.getUniformLocation(program, 'u_lutEnabled'),
      lutMix: gl.getUniformLocation(program, 'u_lutMix'),
      curveTexture: gl.getUniformLocation(program, 'u_curveTexture'),
      curveEnabled: gl.getUniformLocation(program, 'u_curveEnabled'),
      exposure: gl.getUniformLocation(program, 'u_exposure'),
      contrast: gl.getUniformLocation(program, 'u_contrast'),
      pivot: gl.getUniformLocation(program, 'u_pivot'),
      temperature: gl.getUniformLocation(program, 'u_temperature'),
      tint: gl.getUniformLocation(program, 'u_tint'),
      highlights: gl.getUniformLocation(program, 'u_highlights'),
      shadows: gl.getUniformLocation(program, 'u_shadows'),
      slope: gl.getUniformLocation(program, 'u_slope'),
      offset: gl.getUniformLocation(program, 'u_offset'),
      power: gl.getUniformLocation(program, 'u_power'),
      saturation: gl.getUniformLocation(program, 'u_saturation'),
      viewMode: gl.getUniformLocation(program, 'u_viewMode'),
      logFormat: gl.getUniformLocation(program, 'u_logFormat'),
      bypass: gl.getUniformLocation(program, 'u_bypass'),
      zebraMin: gl.getUniformLocation(program, 'u_zebraMin'),
      zebraMax: gl.getUniformLocation(program, 'u_zebraMax')
    };

    return true;
  }, [uploadCurveTexture]);

  const renderRefWebGL = useCallback(() => {
    if (!splitScreenMode || !refClip) return;
    let gl = refGlContextRef.current;
    if (!gl) {
      initRefWebGL();
      gl = refGlContextRef.current;
    }
    const prog = refGlProgramRef.current;
    const locs = refUniformLocsRef.current;
    if (!gl || !prog || !locs) return;

    const refVid = refVideoRef.current;
    const refImg = refImageElementRef.current;

    // Multi-tier source upload: Priority 1 is video (if ready and has decoded frames), Priority 2 is still image fallback
    let uploaded = false;
    if (refVid && refVid.readyState >= 2 && refVid.videoWidth > 0 && refVid.videoHeight > 0) {
      const curT = refVid.currentTime;
      if (Math.abs(curT - lastUploadedRefTimeRef.current) > 0.005 || !refHasTextureRef.current || !refSourceIsVideoRef.current) {
        lastUploadedRefTimeRef.current = curT;
        uploaded = uploadSourceTexture(gl, refVid, false, refGlTextureRef.current);
        if (uploaded) {
          refHasTextureRef.current = true;
          refSourceIsVideoRef.current = true;
        }
      } else {
        uploaded = true; // Texture already current for this frame
      }
    }
    if (!uploaded && !refSourceIsVideoRef.current && refImg && (refImg.naturalWidth > 0 || refImg.width > 0)) {
      uploaded = uploadSourceTexture(gl, refImg, false, refGlTextureRef.current);
      if (uploaded) refHasTextureRef.current = true;
    }

    // Absolute Safety: If no valid texture has ever been uploaded yet, DO NOT clear or draw an empty/black rectangle!
    if (!uploaded && !refHasTextureRef.current) {
      return;
    }

    gl.useProgram(prog);
    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);

    const look = refSessionLook || {};
    const slope = look.slope || [1.0, 1.0, 1.0];
    const offset = look.offset || [0.0, 0.0, 0.0];
    const power = look.power || [1.0, 1.0, 1.0];
    const sat = typeof look.saturation === 'number' ? look.saturation : 1.0;
    const exp = typeof look.exposure === 'number' ? look.exposure : 0.0;
    const con = typeof look.contrast === 'number' ? look.contrast : 1.0;
    const piv = typeof look.pivot === 'number' ? look.pivot : 0.18;
    const temp = typeof look.temperature === 'number' ? look.temperature : 0.0;
    const tint = typeof look.tint === 'number' ? look.tint : 0.0;
    const hl = typeof look.highlights === 'number' ? look.highlights : 0.0;
    const sh = typeof look.shadows === 'number' ? look.shadows : 0.0;

    if (locs.image) gl.uniform1i(locs.image, 0);
    if (locs.lut3D) gl.uniform1i(locs.lut3D, 1);
    if (locs.curveTexture) gl.uniform1i(locs.curveTexture, 2);
    if (locs.lutEnabled) gl.uniform1i(locs.lutEnabled, refHasCustomLut ? 1 : 0);
    if (locs.lutMix) gl.uniform1f(locs.lutMix, look.custom_lut_mix !== undefined ? look.custom_lut_mix : 1.0);
    if (locs.curveEnabled) gl.uniform1i(locs.curveEnabled, 0);

    if (locs.exposure) gl.uniform1f(locs.exposure, exp);
    if (locs.contrast) gl.uniform1f(locs.contrast, con);
    if (locs.pivot) gl.uniform1f(locs.pivot, piv);
    if (locs.temperature) gl.uniform1f(locs.temperature, temp);
    if (locs.tint) gl.uniform1f(locs.tint, tint);
    if (locs.highlights) gl.uniform1f(locs.highlights, hl);
    if (locs.shadows) gl.uniform1f(locs.shadows, sh);

    if (locs.slope) gl.uniform3f(locs.slope, slope[0], slope[1], slope[2]);
    if (locs.offset) gl.uniform3f(locs.offset, offset[0], offset[1], offset[2]);
    if (locs.power) gl.uniform3f(locs.power, power[0], power[1], power[2]);
    if (locs.saturation) gl.uniform1f(locs.saturation, sat);

    if (locs.viewMode) gl.uniform1i(locs.viewMode, 0);
    if (locs.logFormat) gl.uniform1i(locs.logFormat, LOG_FORMAT_INDEX[look.log_format] ?? 3);
    if (locs.bypass) gl.uniform1i(locs.bypass, 0);
    if (locs.zebraMin) gl.uniform1f(locs.zebraMin, 0.95);
    if (locs.zebraMax) gl.uniform1f(locs.zebraMax, 1.05);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, refGlTextureRef.current);
    if (refHasCustomLut && refGlLutTextureRef.current) {
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_3D, refGlLutTextureRef.current);
    }
    if (refGlCurveTextureRef.current) {
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, refGlCurveTextureRef.current);
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }, [splitScreenMode, refClip, refSessionLook, initRefWebGL, uploadSourceTexture, refHasCustomLut]);

  const renderRefWebGLRef = useRef(null);
  const { handleRefScrub, stepRefFrame } = useReferenceClipSecondaryWebGL2PipelineDualVideoSplitScreen(
  );

  return { renderRefWebGLRef, stepRefFrame };
}

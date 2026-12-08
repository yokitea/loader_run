// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { LOG_FORMAT_INDEX } from '../lib/constants';
import { hasActiveCurves } from '../lib/curves';
import { useCallback } from 'react';

export default function useRenderWebGLFrameInstant60fpsGPUShader2() {
  const renderWebGL = useCallback((skipTextureUpload = false) => {
    const gl = glContextRef.current;
    const program = glProgramRef.current;
    if (!gl || !program) return;

    if (!skipTextureUpload) {
      // Sample from IP Camera, live video, or test chart pattern fallback
      const video = videoRef.current;
      const isVideoReady = video && !video.seeking && video.readyState >= 2 && video.videoWidth > 0;

      if (String(selectedInputDeviceId).startsWith('ip_camera_dahua')) {
        const img = ipCamImgRef.current;
        if (img && (img.naturalWidth > 0 || img.width > 0)) {
          uploadSourceTexture(gl, img);
        } else {
          const tcCanvas = getTestChartCanvas();
          if (tcCanvas) uploadSourceTexture(gl, tcCanvas);
        }
      } else if (isVideoReady) {
        if (uploadSourceTexture(gl, video)) {
          hasUploadedVideoRef.current = true;
        }
      } else if (loadedImageElement && !hasVideo) {
        uploadSourceTexture(gl, loadedImageElement);
      } else if (isLiveMode) {
        try {
          const tcCanvas = getTestChartCanvas();
          if (tcCanvas) {
            uploadSourceTexture(gl, tcCanvas);
          }
        } catch (err) {}
      }
    }

    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);
    gl.useProgram(program);

    const locs = uniformLocsRef.current;
    if (locs) {
      gl.uniform1i(locs.bypass, bypass ? 1 : 0);
    }

    if (vaoRef.current && gl.bindVertexArray) {
      gl.bindVertexArray(vaoRef.current);
    } else {
      if (posBufferRef.current) {
        gl.bindBuffer(gl.ARRAY_BUFFER, posBufferRef.current);
        const aPos = uniformLocsRef.current?.aPos ?? gl.getAttribLocation(program, 'a_position');
        gl.enableVertexAttribArray(aPos);
        gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
      }
      if (texBufferRef.current) {
        gl.bindBuffer(gl.ARRAY_BUFFER, texBufferRef.current);
        const aTex = uniformLocsRef.current?.aTex ?? gl.getAttribLocation(program, 'a_texCoord');
        gl.enableVertexAttribArray(aTex);
        gl.vertexAttribPointer(aTex, 2, gl.FLOAT, false, 0, 0);
      }
    }

    if (uniformsDirtyRef.current) {
      if (locs) {
        gl.uniform1i(locs.image, 0);
        gl.uniform1i(locs.lut3D, 1);
        gl.uniform1i(locs.lutEnabled, customLutEnabled ? 1 : 0);
        gl.uniform1f(locs.lutMix, customLutMix);

        // Curves Texture & Uniform
        gl.uniform1i(locs.curveTexture, 2);
        const isCurveActive = hasActiveCurves(curvesRef.current || curves);
        gl.uniform1i(locs.curveEnabled, isCurveActive ? 1 : 0);
        if (isCurveActive && glContextRef.current) {
          uploadCurveTexture(glContextRef.current, curvesRef.current || curves);
        }

        gl.uniform1f(locs.exposure, exposure);
        gl.uniform1f(locs.contrast, contrast);
        gl.uniform1f(locs.pivot, pivot);
        gl.uniform1f(locs.temperature, temperature);
        gl.uniform1f(locs.tint, tint);
        gl.uniform1f(locs.highlights, highlights);
        gl.uniform1f(locs.shadows, shadows);

        gl.uniform3f(locs.slope, slope[0], slope[1], slope[2]);
        gl.uniform3f(locs.offset, offset[0], offset[1], offset[2]);
        gl.uniform3f(locs.power, power[0], power[1], power[2]);
        gl.uniform1f(locs.saturation, saturation);

        let modeCode = 0;
        if (viewMode === 'log') modeCode = 1;
        else if (viewMode === 'false_color') modeCode = 2;
        else if (viewMode === 'zebra') modeCode = 3;
        else if (viewMode === 'blue_only') modeCode = 4;
        else if (viewMode === 'mono') modeCode = 5;

        gl.uniform1i(locs.viewMode, modeCode);
        gl.uniform1i(locs.logFormat, LOG_FORMAT_INDEX[logFormat] ?? 3);

        let zMin = 0.95, zMax = 1.05;
        if (zebraMode === 'skin') {
          zMin = 0.68; zMax = 0.76;
        } else if (zebraMode === 'gray') {
          zMin = 0.38; zMax = 0.44;
        }
        gl.uniform1f(locs.zebraMin, zMin);
        gl.uniform1f(locs.zebraMax, zMax);
      } else {
        gl.uniform1i(gl.getUniformLocation(program, 'u_image'), 0);
        gl.uniform1i(gl.getUniformLocation(program, 'u_lut3D'), 1);
        gl.uniform1i(gl.getUniformLocation(program, 'u_lutEnabled'), (customLutEnabled && customLutSize > 1) ? 1 : 0);
        gl.uniform1f(gl.getUniformLocation(program, 'u_lutMix'), customLutMix);
        gl.uniform1i(gl.getUniformLocation(program, 'u_bypass'), bypass ? 1 : 0);

        gl.uniform1i(gl.getUniformLocation(program, 'u_curveTexture'), 2);
        const isCurveActive = hasActiveCurves(curvesRef.current || curves);
        gl.uniform1i(gl.getUniformLocation(program, 'u_curveEnabled'), isCurveActive ? 1 : 0);
        if (isCurveActive && glContextRef.current) {
          uploadCurveTexture(glContextRef.current, curvesRef.current || curves);
        }

        gl.uniform1f(gl.getUniformLocation(program, 'u_exposure'), exposure);
        gl.uniform1f(gl.getUniformLocation(program, 'u_contrast'), contrast);
        gl.uniform1f(gl.getUniformLocation(program, 'u_pivot'), pivot);
        gl.uniform1f(gl.getUniformLocation(program, 'u_temperature'), temperature);
        gl.uniform1f(gl.getUniformLocation(program, 'u_tint'), tint);
        gl.uniform1f(gl.getUniformLocation(program, 'u_highlights'), highlights);
        gl.uniform1f(gl.getUniformLocation(program, 'u_shadows'), shadows);

        gl.uniform3f(gl.getUniformLocation(program, 'u_slope'), slope[0], slope[1], slope[2]);
        gl.uniform3f(gl.getUniformLocation(program, 'u_offset'), offset[0], offset[1], offset[2]);
        gl.uniform3f(gl.getUniformLocation(program, 'u_power'), power[0], power[1], power[2]);
        gl.uniform1f(gl.getUniformLocation(program, 'u_saturation'), saturation);

        let modeCode = 0;
        if (viewMode === 'log') modeCode = 1;
        else if (viewMode === 'false_color') modeCode = 2;
        else if (viewMode === 'zebra') modeCode = 3;
        else if (viewMode === 'blue_only') modeCode = 4;
        else if (viewMode === 'mono') modeCode = 5;

        gl.uniform1i(gl.getUniformLocation(program, 'u_viewMode'), modeCode);
        gl.uniform1i(gl.getUniformLocation(program, 'u_logFormat'), LOG_FORMAT_INDEX[logFormat] ?? 3);

        let zMin = 0.95, zMax = 1.05;
        if (zebraMode === 'skin') {
          zMin = 0.68; zMax = 0.76;
        } else if (zebraMode === 'gray') {
          zMin = 0.38; zMax = 0.44;
        }
        gl.uniform1f(gl.getUniformLocation(program, 'u_zebraMin'), zMin);
        gl.uniform1f(gl.getUniformLocation(program, 'u_zebraMax'), zMax);
      }
      uniformsDirtyRef.current = false;
    }

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, glTextureRef.current);
    if (customLutEnabled && glLutTextureRef.current) {
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_3D, glLutTextureRef.current);
    }
    if (glCurveTextureRef.current) {
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, glCurveTextureRef.current);
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);

    if (splitScreenMode && renderRefWebGLRef.current) {
      renderRefWebGLRef.current();
    }
  }, [exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, curves, viewMode, zebraMode, logFormat, bypass, customLutEnabled, customLutSize, customLutMix, splitScreenMode]);

  return { renderWebGL };
}

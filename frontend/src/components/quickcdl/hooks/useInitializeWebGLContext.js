// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { FS_SOURCE, VS_SOURCE } from '../lib/constants';
import { useCallback } from 'react';

export default function useInitializeWebGLContext() {
  const initWebGL = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return false;

    canvas.width = 1920;
    canvas.height = 1080;

    // WebGL2 Context with high-performance buffer preservation for real-time scopes & poster grab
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
    if (!gl) {
      gl = canvas.getContext('webgl', glAttribs);
    }
    if (!gl) {
      gl = canvas.getContext('experimental-webgl', glAttribs);
    }
    if (!gl) return false;

    glContextRef.current = gl;

    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, VS_SOURCE);
    gl.compileShader(vs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS)) {
      console.error('VS compile failed:', gl.getShaderInfoLog(vs));
      return false;
    }

    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, FS_SOURCE);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) {
      console.error('FS compile failed:', gl.getShaderInfoLog(fs));
      return false;
    }

    const program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      console.error('Program link failed:', gl.getProgramInfoLog(program));
      return false;
    }

    gl.useProgram(program);
    glProgramRef.current = program;

    // Fast GPU Vertex Array Object (VAO) to eliminate per-frame driver state parsing
    let vao = null;
    if (gl.createVertexArray) {
      vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      vaoRef.current = vao;
    }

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
    posBufferRef.current = positionBuffer;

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
    texBufferRef.current = texCoordBuffer;

    const aTex = gl.getAttribLocation(program, 'a_texCoord');
    gl.enableVertexAttribArray(aTex);
    gl.vertexAttribPointer(aTex, 2, gl.FLOAT, false, 0, 0);

    if (vao && gl.bindVertexArray) {
      gl.bindVertexArray(null);
    }

    // Texture Unit 0: Video/Still Frame
    const texture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([10, 12, 16, 255]));
    glTextureRef.current = texture;
    glTextureWidthRef.current = 1;
    glTextureHeightRef.current = 1;

    // Texture Unit 1: Native Hardware 3D LUT Texture (3D Trilinear Filtered)
    const lutTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_3D, lutTexture);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA, 1, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0,0,0,255]));
    glLutTextureRef.current = lutTexture;

    // Texture Unit 2: 1D 256x1 RGBA Curves Texture
    const curveTexture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, curveTexture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    glCurveTextureRef.current = curveTexture;
    uploadCurveTexture(gl, curvesRef.current);
    gl.activeTexture(gl.TEXTURE0);

    // Cache all uniform locations once on compile (eliminates 1500 driver string lookups/sec at 60fps)
    uniformLocsRef.current = {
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
      zebraMax: gl.getUniformLocation(program, 'u_zebraMax'),
      aPos: aPos,
      aTex: aTex
    };

    return true;
  }, [uploadCurveTexture, uploadLutTexture]);

  return { initWebGL };
}

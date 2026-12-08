// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useRef } from 'react';

export default function usePrimaryDOMHardwareRefsDeclaredTopPreventTDZReferenceErrors() {
  const liveStreamRef = useRef(null);
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const viewportContainerRef = useRef(null);
  const testChartCanvasRef = useRef(null);
  const glContextRef = useRef(null);
  const glProgramRef = useRef(null);
  const glTextureRef = useRef(null);
  const glTextureWidthRef = useRef(0);
  const glTextureHeightRef = useRef(0);
  const isCurrentTextureBGRA = useRef(false);
  const lastNativeFrameSeqRef = useRef(0);
  const posBufferRef = useRef(null);
  const texBufferRef = useRef(null);
  const glLutTextureRef = useRef(null);
  const cachedLutDataRef = useRef(null);
  const glCurveTextureRef = useRef(null);
  const vaoRef = useRef(null);
  const lastSeekStartTimeRef = useRef(0);
  const lastDeckLinkPlayAttemptRef = useRef(0);

  return { cachedLutDataRef, canvasRef, glContextRef, glCurveTextureRef, glLutTextureRef, glProgramRef, glTextureHeightRef, glTextureRef, glTextureWidthRef, isCurrentTextureBGRA, lastSeekStartTimeRef, liveStreamRef, posBufferRef, testChartCanvasRef, texBufferRef, vaoRef, videoRef, viewportContainerRef };
}

// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useRenderLoop from './useRenderLoop';
import { useRef } from 'react';

export default function useRenderLoop2({ clip }) {
  const initialVideoFramePaintedRef = useRef(false);
  const lastRenderedVideoTimeRef = useRef(-1);
  const lastRenderedFrameNumRef = useRef(-1);
  const renderWebGLRef = useRef(renderWebGL);
  const { hasUploadedVideoRef, updateScopesRef, vDirtyRef } = useRenderLoop(
    { clip }
  );

  return { hasUploadedVideoRef, renderWebGLRef, updateScopesRef, vDirtyRef };
}

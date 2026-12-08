// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useSpeedFlowSingleMasterWebGLRenderLoopArchitecture from './useSpeedFlowSingleMasterWebGLRenderLoopArchitecture';
import { useRef } from 'react';

export default function useSpeedFlowSingleMasterWebGLRenderLoopArchitecture2({ clip }) {
  const initialVideoFramePaintedRef = useRef(false);
  const lastRenderedVideoTimeRef = useRef(-1);
  const lastRenderedFrameNumRef = useRef(-1);
  const renderWebGLRef = useRef(renderWebGL);
  const { hasUploadedVideoRef, updateScopesRef, vDirtyRef } = useSpeedFlowSingleMasterWebGLRenderLoopArchitecture(
    { clip }
  );

  return { hasUploadedVideoRef, renderWebGLRef, updateScopesRef, vDirtyRef };
}
